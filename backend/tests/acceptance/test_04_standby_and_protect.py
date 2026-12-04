"""备节点杀迹旁读差记〇；护名挡杀不得冒充短窗分叉。"""
from __future__ import annotations

import sqlite3

from audit import NO_SUCCESS_ROW, Ear, assess, find_key_row, locate_key, read_window, standby_diff
from conftest import DB_FILE, kill_for_real, seed_archive, short_window_limit

MAIN = 1
STANDBY = 2
PROC = 1
PROTECTED_PROC = 4  # 种子库“控制面”，自带受护


def _conn():
    conn = sqlite3.connect(str(DB_FILE), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def test_standby_trail_untouched_by_main_kill_and_archive(client, raw_conn):
    before = _conn()
    kill_for_real(client, PROC)
    key = find_key_row(raw_conn, MAIN, PROC)
    seed_archive(raw_conn, MAIN, key, count=9)
    client.post("/api/急释", json={"freed_mb": 128})
    after = _conn()

    diff = standby_diff(before, after, STANDBY)
    assert diff["差"] == 0, diff
    # 备节点自身表也没有冒出主节点行
    cross = raw_conn.execute(
        "SELECT COUNT(*) AS c FROM kill_log WHERE node_id=? AND proc_id=?",
        (STANDBY, PROC),
    ).fetchone()["c"]
    assert cross == 0
    before.close()
    after.close()


def test_protected_kill_blocked_is_not_a_short_window_fork(client, raw_conn):
    # 先加一道临时护名（种子护名之外再覆盖一个普通可杀进程，确保走受护分支）
    target = 5  # 批跑-乙
    add = client.post("/api/护名", json={"proc_id": target, "reason": "验收护名"})
    assert add.json()["结果"] == "成功"

    blocked = client.post("/api/处决", json={"proc_id": target}).json()
    assert blocked["结果"] == "失败:受护"

    # 没有成功处决行 —— 短窗“看不见”不是截断，而是从未落杀
    assert find_key_row(raw_conn, MAIN, target) is None
    short = locate_key(read_window(raw_conn, MAIN, short_window_limit()), None)
    v_window = assess(short, Ear.WINDOW)
    v_full = assess(short, Ear.FULL)
    assert v_window["结论"] == NO_SUCCESS_ROW
    assert v_full["结论"] == NO_SUCCESS_ROW
    assert v_window["通过"] is False and v_full["通过"] is False

    # 存活态保持存活、但受护不可杀；护名不得被短窗分叉解释成“已死可再杀”
    row = raw_conn.execute(
        "SELECT alive, protected FROM procs WHERE id=? AND node_id=?", (target, MAIN)
    ).fetchone()
    assert row["alive"] == "是" and row["protected"] == "是"
    cands = {c["id"]: c for c in client.get("/api/候选").json()["候选"]}
    assert cands[target]["可杀"] == "否"

    # 种子自带护名的控制面同样被挡
    blocked2 = client.post("/api/处决", json={"proc_id": PROTECTED_PROC}).json()
    assert blocked2["结果"] == "失败:受护"
    assert find_key_row(raw_conn, MAIN, PROTECTED_PROC) is None
