"""对读存活态跟听法、候选可杀标志跟存活（短窗验收通过不得仍标可杀）。"""
from __future__ import annotations

from audit import (
    KEY_OUTSIDE,
    WINDOW_INTACT,
    Ear,
    assess,
    find_key_row,
    liveness,
    locate_key,
    read_window,
)

from conftest import kill_for_real, seed_archive, short_window_limit

NODE = 1
PROC = 1  # 编译器-甲


def test_liveness_follows_dead_truth_under_either_ear(client, raw_conn):
    receipt = kill_for_real(client, PROC)
    assert str(receipt["结果"]).startswith("成功")
    key = find_key_row(raw_conn, NODE, PROC)
    seed_archive(raw_conn, NODE, key, count=9)

    short = locate_key(read_window(raw_conn, NODE, short_window_limit()), key)
    v_window = assess(short, Ear.WINDOW)
    v_full = assess(short, Ear.FULL)
    # 两听法对窗口结论可以相反，但存活态只认真源，不随听法翻
    assert v_window["结论"] == WINDOW_INTACT
    assert v_full["结论"] == KEY_OUTSIDE

    for ear in (Ear.WINDOW, Ear.FULL):
        live = liveness(raw_conn, NODE, PROC)
        assert live["存在"] is True
        assert live["存活"] == "否"  # 听窗口侧：已死即按已死，不得改回可杀
        assert live["可杀"] == "否"

    # 产品候选接口同源：已死进程根本不应再出现在候选队列
    cands = client.get("/api/候选").json()["候选"]
    assert all(int(c["id"]) != PROC for c in cands)


def test_candidate_killable_flag_tracks_liveness_before_and_after(client, raw_conn):
    before = {c["id"]: c for c in client.get("/api/候选").json()["候选"]}
    assert before[PROC]["alive"] == "是"
    assert before[PROC]["可杀"] == "是"

    kill_for_real(client, PROC)
    after = {c["id"]: c for c in client.get("/api/候选").json()["候选"]}
    # 候选只列存活；即便未来把已死行漏进列表，可杀标志也必须为否
    assert PROC not in after or after[PROC]["可杀"] == "否"
    assert liveness(raw_conn, NODE, PROC)["可杀"] == "否"


def test_repeated_kill_on_dead_returns_failed_receipt_not_new_success(client, raw_conn):
    kill_for_real(client, PROC)
    again = client.post("/api/处决", json={"proc_id": PROC}).json()
    assert again["结果"] == "失败:已死"
    # 失败回执不产生新的成功关键行，听全量仍只认最初那一条
    key = find_key_row(raw_conn, NODE, PROC)
    assert key is not None
    succ = raw_conn.execute(
        "SELECT COUNT(*) AS c FROM kill_log WHERE node_id=? AND proc_id=? AND result='成功'",
        (NODE, PROC),
    ).fetchone()["c"]
    assert succ == 1
