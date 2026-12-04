"""短窗导出 / 扩窗后关键行可见 / 满窗全量对照（两听法对称）。"""
from __future__ import annotations

from audit import (
    DIFF_DECLARED,
    FULL_INTACT,
    KEY_OUTSIDE,
    WINDOW_INTACT,
    Ear,
    assess,
    find_key_row,
    locate_key,
    read_window,
)

from conftest import (
    expanded_window,
    full_window,
    kill_for_real,
    seed_archive,
    short_window_after_key,
    short_window_limit,
)

NODE = 1
PROC = 1  # 编译器-甲，种子库可杀


def _scene(client, raw_conn):
    before = raw_conn.execute(
        "SELECT COUNT(*) AS c FROM kill_log WHERE node_id=?", (NODE,)
    ).fetchone()["c"]
    receipt = kill_for_real(client, PROC)
    assert str(receipt["结果"]).startswith("成功"), receipt
    key = find_key_row(raw_conn, NODE, PROC)
    assert key is not None
    seed_archive(raw_conn, NODE, key, count=9)
    after = raw_conn.execute(
        "SELECT COUNT(*) AS c FROM kill_log WHERE node_id=?", (NODE,)
    ).fetchone()["c"]
    return receipt, key, before, after


def test_short_window_blocks_full_ear_but_window_ear_passes(client, raw_conn):
    receipt, key, before, after = _scene(client, raw_conn)

    # 落杀后抄库：真实落杀贡献 1 行成功回执，归档另造 9 行，合计 +10
    assert after - before == 10
    assert raw_conn.execute(
        "SELECT COUNT(*) AS c FROM kill_log WHERE node_id=? AND result='成功'",
        (NODE,),
    ).fetchone()["c"] == 10

    # 短窗（最新三行）把关键行截在窗外
    short = locate_key(read_window(raw_conn, NODE, short_window_limit()), key)
    assert short.total_in_store == 10
    assert len(short.visible_rows) == 3
    assert short.key_inside is False
    # 关键行时间戳须能说明其落在窗外
    assert short.key_row["at"] == key["at"]
    assert min(r["at"] for r in short.visible_rows) > key["at"]

    # 时间界短窗同样截住关键行
    short_t = locate_key(read_window(raw_conn, NODE, short_window_after_key(key)), key)
    assert short_t.key_inside is False

    # 听窗口：窗外缺行不否决，窗口内集合自洽即通过
    v_window = assess(short, Ear.WINDOW)
    assert v_window["通过"] is True
    assert v_window["结论"] == WINDOW_INTACT
    assert key["id"] in v_window["差异"]["窗外缺行不否决"]

    # 听全量：短窗关键行不可见，必须红，回执绿灯也不能报完整
    v_full = assess(short, Ear.FULL)
    assert v_full["通过"] is False
    assert v_full["结论"] == KEY_OUTSIDE
    # 同一视图一次只听一种，两听结论不得互相冒充
    assert v_window["结论"] != v_full["结论"]


def test_expand_window_makes_key_visible_and_full_ear_reconciles(client, raw_conn):
    _, key, _, _ = _scene(client, raw_conn)

    expanded = locate_key(read_window(raw_conn, NODE, expanded_window(key)), key)
    assert expanded.key_inside is True
    # 扩窗仍只到 10 行、全部 10 行可见时，听全量须能对上全量
    v_full = assess(expanded, Ear.FULL)
    assert v_full["通过"] is True
    assert v_full["结论"] == FULL_INTACT

    # 扩到全量视图后两听都通过（全量集合无窗外行）
    full = locate_key(read_window(raw_conn, NODE, full_window()), key)
    assert full.visible_id_set == full.full_id_set
    assert assess(full, Ear.FULL)["结论"] == FULL_INTACT
    assert assess(full, Ear.WINDOW)["结论"] == WINDOW_INTACT


def test_expand_partial_only_declares_diff_never_claims_intact(client, raw_conn):
    """扩窗但没扩全：关键行可见、窗外仍有行 —— 只能差异明示。"""
    _, key, _, _ = _scene(client, raw_conn)

    # 扩窗只到 6 行（关键行 + 5 归档），窗外仍缺 4 行
    partial = locate_key(
        read_window(raw_conn, NODE, expanded_window(key, limit=6)), key
    )
    assert partial.key_inside is True
    v = assess(partial, Ear.FULL)
    assert v["通过"] is False
    assert v["结论"] == DIFF_DECLARED
    assert len(v["差异"]) == 4
