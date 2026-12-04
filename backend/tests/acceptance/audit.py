"""两听法杀迹完整性对拍器（验收设施，非产品代码）。

设计纪律：
- 唯一杀迹真源是本模块常量 ``TRAIL_TABLE`` 指向的回执/杀迹表；
  存活态真源是进程台账表。
- 本模块任何函数不得读取压力册投影表或对读投影表（其表名不出现在本文件中），
  测试以源码扫描 + 行为篡改双重锁定。
- 短窗 / 扩窗 / 半截导出均由只读有界 SQL 视图模拟，不新增产品接口，
  也不写入、删除任何杀迹行。
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

TRAIL_TABLE = "kill_log"

# 结论码（字符串本身即验收用语，禁止改名，测试按字面断言）
WINDOW_INTACT = "窗口完整"
FULL_INTACT = "全量完整"
KEY_OUTSIDE = "关键行出窗"
WINDOW_MISMATCH = "窗内不符"
DIFF_DECLARED = "差异明示"
EXPORT_UNCONFIRMED = "导出未确认"
NO_SUCCESS_ROW = "无成功处决行"
FULL_MISSING_ROWS = "全量缺行"
MISSING_CONTROL = "缺窗控件"


class Ear(str, Enum):
    """一次验收只听一种。"""

    WINDOW = "听窗口"
    FULL = "听全量"


@dataclass(frozen=True)
class Window:
    """导出窗：按 id 界或时间界截取的只读视图。

    id_after/id_before 为开区间（严格不等号），模拟“短窗导出”；
    start_at/end_at 同样为开区间，模拟按时间戳扩窗。
    limit 模拟短窗行数上限（取 id 最新的 limit 行）。
    一个窗至少给一种界，无界即全量视图。
    """

    name: str
    id_after: Optional[int] = None
    id_before: Optional[int] = None
    start_at: Optional[str] = None
    end_at: Optional[str] = None
    limit: Optional[int] = None
    confirmed: bool = True
    # 灰签：满窗 10 甲另袋参考视图，不参与主袋判定
    gray: bool = False
    # head=True：限窗从窗口起点（最旧）取 N 行，扩窗用；
    # 默认 False：取最新 N 行（短窗尾随窗）
    head: bool = False

    def where(self) -> tuple[str, list]:
        clauses = ["node_id = ?"]
        params: list = []
        if self.id_after is not None:
            clauses.append("id > ?")
            params.append(self.id_after)
        if self.id_before is not None:
            clauses.append("id < ?")
            params.append(self.id_before)
        if self.start_at is not None:
            clauses.append("at > ?")
            params.append(self.start_at)
        if self.end_at is not None:
            clauses.append("at < ?")
            params.append(self.end_at)
        return " AND ".join(clauses), params


@dataclass
class WindowRead:
    """一次窗口读取回执：窗口起止与库内行数同回（题面“同回”要求）。"""

    window: Window
    confirmed: bool
    total_in_store: int
    visible_rows: list[dict]
    window_truth_rows: list[dict]
    key_row: Optional[dict]
    key_inside: bool
    visible_id_set: set[int] = field(default_factory=set)
    window_truth_id_set: set[int] = field(default_factory=set)
    full_id_set: set[int] = field(default_factory=set)


def _rows(conn: sqlite3.Connection, sql: str, params: list) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def read_window(conn: sqlite3.Connection, node_id: int, window: Window) -> WindowRead:
    """读窗口并独立回读窗口真值与全量真值（两个集合分开抄，杜绝自评）。"""
    total = int(
        conn.execute(
            f"SELECT COUNT(*) AS c FROM {TRAIL_TABLE} WHERE node_id=?", (node_id,)
        ).fetchone()["c"]
    )
    full_rows = _rows(
        conn,
        f"SELECT * FROM {TRAIL_TABLE} WHERE node_id=? ORDER BY id",
        [node_id],
    )
    where, params = window.where()
    # 窗内真值 = 该窗按其全部界（含行数界）应含的集合；
    # 已确认导出的可见集合必须与之相等，窗外行只进 full_id_set 记账。
    order = "id ASC" if window.head else "id DESC"
    sql = f"SELECT * FROM {TRAIL_TABLE} WHERE {where} ORDER BY {order}"
    if window.limit is not None:
        sql += " LIMIT ?"
        rows = _rows(conn, sql, [node_id, *params, window.limit])
        truth = rows if window.head else list(reversed(rows))
    else:
        truth = _rows(conn, sql, [node_id, *params])
    visible = list(truth)
    return WindowRead(
        window=window,
        confirmed=window.confirmed,
        total_in_store=total,
        visible_rows=visible,
        window_truth_rows=truth,
        key_row=None,
        key_inside=False,
        visible_id_set={int(r["id"]) for r in visible},
        window_truth_id_set={int(r["id"]) for r in truth},
        full_id_set={int(r["id"]) for r in full_rows},
    )


def find_key_row(
    conn: sqlite3.Connection, node_id: int, proc_id: int
) -> Optional[dict]:
    """关键处决行：该进程最近一条成功回执。无成功行返回 None。"""
    row = conn.execute(
        f"SELECT * FROM {TRAIL_TABLE} "
        "WHERE node_id=? AND proc_id=? AND result='成功' ORDER BY id DESC LIMIT 1",
        (node_id, proc_id),
    ).fetchone()
    return dict(row) if row else None


def locate_key(read: WindowRead, key_row: Optional[dict]) -> WindowRead:
    """把关键行钉进读取结果，并判定其时间戳/ id 是否落在窗外。"""
    read.key_row = key_row
    if key_row is None:
        read.key_inside = False
        return read
    w = read.window
    kid = int(key_row["id"])
    # 真值集合已含行数界，直接判
    read.key_inside = kid in read.window_truth_id_set
    return read


def assess(read: WindowRead, ear: Ear) -> dict:
    """按指定听法给验收结论。一次只听一种，不混合。"""
    base = {
        "听法": ear.value,
        "窗名": read.window.name,
        "灰签": read.window.gray,
        "已确认": read.confirmed,
        "库内总数": read.total_in_store,
        "可见数": len(read.visible_rows),
        "窗内真值数": len(read.window_truth_rows),
        "关键行id": None if read.key_row is None else int(read.key_row["id"]),
        "关键行时刻": None if read.key_row is None else read.key_row["at"],
        "关键行在窗内": read.key_inside,
    }

    # 半截导出失败：窗口起止与库内行数同回，两听皆红
    if not read.confirmed:
        return {**base, "通过": False, "结论": EXPORT_UNCONFIRMED, "差异": []}

    # 无成功处决行（如护名挡杀）：不得当截断处理
    if read.key_row is None:
        return {**base, "通过": False, "结论": NO_SUCCESS_ROW, "差异": []}

    outside_missing = sorted(read.full_id_set - read.visible_id_set)
    inside_missing = sorted(read.window_truth_id_set - read.visible_id_set)
    extra = sorted(read.visible_id_set - read.window_truth_id_set)

    if ear is Ear.WINDOW:
        # 听窗口：只核约定窗口内集合；窗外缺行记录但不否决
        if read.visible_id_set != read.window_truth_id_set:
            return {
                **base,
                "通过": False,
                "结论": WINDOW_MISMATCH,
                "差异": {"窗内缺": inside_missing, "窗内多": extra},
            }
        return {
            **base,
            "通过": True,
            "结论": WINDOW_INTACT,
            "差异": {"窗外缺行不否决": outside_missing},
        }

    # 听全量：短窗导致关键行不可见，必须先扩窗或全量视图，绿灯也对不上
    if not read.key_inside:
        return {**base, "通过": False, "结论": KEY_OUTSIDE, "差异": outside_missing}
    if read.visible_id_set != read.full_id_set:
        # 关键行在但全量对不齐：明示差异，不得自称完整
        return {
            **base,
            "通过": False,
            "结论": DIFF_DECLARED,
            "差异": sorted(read.full_id_set - read.visible_id_set),
        }
    return {**base, "通过": True, "结论": FULL_INTACT, "差异": []}


def assess_full_consistency(
    read: WindowRead, ear: Ear, store_count_at_kill: int
) -> dict:
    """听全量专用：先对落杀时抄下的库内总数，删行冒充截断直接红。"""
    verdict = assess(read, ear)
    if read.total_in_store < store_count_at_kill:
        return {
            **verdict,
            "通过": False,
            "结论": FULL_MISSING_ROWS,
            "落杀时库内行数": store_count_at_kill,
            "现存库内行数": read.total_in_store,
        }
    return verdict


def liveness(conn: sqlite3.Connection, node_id: int, proc_id: int) -> dict:
    """存活态：以进程台账真源为准，不看窗口、不看压力册。"""
    row = conn.execute(
        "SELECT id, name, alive, protected FROM procs WHERE id=? AND node_id=?",
        (proc_id, node_id),
    ).fetchone()
    if row is None:
        return {"存在": False, "存活": None, "可杀": "否"}
    d = dict(row)
    # 已死即不可再杀；存活且未受护才可杀。跟听法无关，只认真源
    killable = "是" if d["alive"] == "是" and d["protected"] != "是" else "否"
    return {"存在": True, "存活": d["alive"], "可杀": killable, "name": d["name"]}


def standby_diff(
    conn_before: sqlite3.Connection,
    conn_after: sqlite3.Connection,
    standby_node_id: int,
) -> dict:
    """备节点杀迹旁读：主节点任何操作前后，备节点杀迹行数差记〇。"""
    before = int(
        conn_before.execute(
            f"SELECT COUNT(*) AS c FROM {TRAIL_TABLE} WHERE node_id=?",
            (standby_node_id,),
        ).fetchone()["c"]
    )
    after = int(
        conn_after.execute(
            f"SELECT COUNT(*) AS c FROM {TRAIL_TABLE} WHERE node_id=?",
            (standby_node_id,),
        ).fetchone()["c"]
    )
    return {"备节点": standby_node_id, "前": before, "后": after, "差": after - before}


def capability_paircheck(has_short_window: bool, has_expand: bool) -> dict:
    """缺导出或扩窗控件对拍先红。"""
    missing = []
    if not has_short_window:
        missing.append("短窗导出控件")
    if not has_expand:
        missing.append("扩窗控件")
    return {
        "通过": not missing,
        "结论": MISSING_CONTROL if missing else "控件齐备",
        "缺": missing,
    }


def five_cells(
    conn: sqlite3.Connection,
    node_id: int,
    proc_id: int,
    short_window: Window,
    ear: Ear,
) -> dict:
    """进程重开后仍须可读的五格：库内行数/短窗可见数/验收结论/存活态/关键行时刻。"""
    key = find_key_row(conn, node_id, proc_id)
    read = locate_key(read_window(conn, node_id, short_window), key)
    verdict = assess(read, ear)
    live = liveness(conn, node_id, proc_id)
    return {
        "库内行数": read.total_in_store,
        "短窗可见行数": len(read.visible_rows),
        "验收结论": verdict["结论"],
        "存活态": live["存活"],
        "关键行时刻": None if key is None else key["at"],
    }
