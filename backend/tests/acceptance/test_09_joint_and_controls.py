"""缺导出/扩窗控件对拍先红；联调：处决→杀迹短窗→扩窗→对读→候选全链。"""
from __future__ import annotations

from pathlib import Path

from audit import (
    FULL_INTACT,
    KEY_OUTSIDE,
    MISSING_CONTROL,
    WINDOW_INTACT,
    Ear,
    assess,
    capability_paircheck,
    find_key_row,
    liveness,
    locate_key,
    read_window,
)
from conftest import (
    expanded_window,
    full_window,
    kill_for_real,
    seed_archive,
    short_window_limit,
)

NODE = 1
PROC = 1
TRAIL_PAGE = Path(__file__).resolve().parents[3] / "frontend" / "src" / "pages" / "Trail.jsx"


def test_missing_controls_paircheck_red_first(client):
    # 产品现状：杀迹页只有刷新，没有短窗导出/扩窗控件 —— 对拍先红
    page = TRAIL_PAGE.read_text(encoding="utf-8")
    has_short = "短窗" in page or "导出" in page
    has_expand = "扩窗" in page
    verdict = capability_paircheck(has_short, has_expand)
    assert verdict["通过"] is False
    assert verdict["结论"] == MISSING_CONTROL
    assert set(verdict["缺"]) == {"短窗导出控件", "扩窗控件"}

    # 后端同样没有导出接口（题面：导出实现不写）
    assert client.post("/api/杀迹/导出", json={"窗口": "短窗"}).status_code == 404
    assert client.post("/api/杀迹/扩窗", json={}).status_code == 404

    # 控件齐备（验收设施具备两窗能力）时对拍放行
    ok = capability_paircheck(True, True)
    assert ok["通过"] is True and ok["结论"] == "控件齐备"


def test_joint_flow_kill_trail_short_expand_verify_candidate(client, raw_conn):
    # 0. 落杀前抄库内行数
    count_before = raw_conn.execute(
        "SELECT COUNT(*) AS c FROM kill_log WHERE node_id=?", (NODE,)
    ).fetchone()["c"]

    # 1. 处决（真实接口）并回收回执原文
    receipt = kill_for_real(client, PROC)
    assert str(receipt["结果"]).startswith("成功")
    key = find_key_row(raw_conn, NODE, PROC)
    assert key is not None and key["proc_id"] == PROC
    seed_archive(raw_conn, NODE, key, count=9)

    count_after = raw_conn.execute(
        "SELECT COUNT(*) AS c FROM kill_log WHERE node_id=?", (NODE,)
    ).fetchone()["c"]
    # 落杀前后行数差值可抄：本测差 1（归档为独立造数，单独计数）
    assert count_after - count_before == 10

    # 2. 杀迹短窗：听窗口绿、听全量红（关键行出窗）
    short = locate_key(read_window(raw_conn, NODE, short_window_limit()), key)
    assert assess(short, Ear.WINDOW)["结论"] == WINDOW_INTACT
    assert assess(short, Ear.FULL)["结论"] == KEY_OUTSIDE

    # 3. 扩窗：关键行可见，听全量对上全量
    expanded = locate_key(read_window(raw_conn, NODE, expanded_window(key)), key)
    assert expanded.key_inside is True
    assert assess(expanded, Ear.FULL)["结论"] == FULL_INTACT
    full = locate_key(read_window(raw_conn, NODE, full_window()), key)
    assert assess(full, Ear.FULL)["结论"] == FULL_INTACT

    # 4. 对读：只作旁证，压力册投影不得替代杀迹结论；结论仍由杀迹对拍给出
    verify = client.get("/api/对读").json()
    kinds = {p["kind"] for p in verify["投影"]}
    assert kinds == {"压力册", "进程台账", "限流态"}
    # 对读台账里已死数 +1，与杀迹侧存活态同源同边
    ledger = next(p["projection"] for p in verify["投影"] if p["kind"] == "进程台账")
    assert "已死1" in ledger

    # 5. 候选：已死进程下榜，可杀标志与存活态同侧
    live = liveness(raw_conn, NODE, PROC)
    assert live["存活"] == "否" and live["可杀"] == "否"
    cands = client.get("/api/候选").json()["候选"]
    assert all(int(c["id"]) != PROC for c in cands)

    # 回执原文与库内关键行逐字段对得上
    assert receipt["进程"] == key["proc_name"]
    assert receipt["压感分"] == key["score_seen"]
