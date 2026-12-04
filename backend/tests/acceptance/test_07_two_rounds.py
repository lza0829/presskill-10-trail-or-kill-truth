"""连续两次短窗：第二轮不得翻听（同听法同视图结论必须稳定）。"""
from __future__ import annotations

from audit import (
    KEY_OUTSIDE,
    WINDOW_INTACT,
    Ear,
    assess,
    find_key_row,
    locate_key,
    read_window,
)

from conftest import kill_for_real, seed_archive, short_window_limit

NODE = 1
PROC = 1


def test_two_rounds_same_ear_keeps_verdict(client, raw_conn):
    kill_for_real(client, PROC)
    key = find_key_row(raw_conn, NODE, PROC)
    seed_archive(raw_conn, NODE, key, count=9)

    def round_trip(ear):
        read = locate_key(read_window(raw_conn, NODE, short_window_limit()), key)
        return assess(read, ear)

    first_window = round_trip(Ear.WINDOW)
    first_full = round_trip(Ear.FULL)
    second_window = round_trip(Ear.WINDOW)
    second_full = round_trip(Ear.FULL)

    # 第二轮不得翻听：听窗口的不能第二轮变红，听全量的不能第二轮变绿
    assert first_window["结论"] == second_window["结论"] == WINDOW_INTACT
    assert first_full["结论"] == second_full["结论"] == KEY_OUTSIDE
    assert first_window["通过"] == second_window["通过"] is True
    assert first_full["通过"] == second_full["通过"] is False

    # 两次读到的可见行集合与库内总数逐格一致
    assert first_window["可见数"] == second_window["可见数"] == 3
    assert first_full["库内总数"] == second_full["库内总数"] == 10


def test_switching_ear_is_explicit_never_silent_flip(client, raw_conn):
    """换听法必须是显式选择；同一份短窗视图下两听结论各自固定、不互相覆盖。"""
    kill_for_real(client, PROC)
    key = find_key_row(raw_conn, NODE, PROC)
    seed_archive(raw_conn, NODE, key, count=9)
    read = locate_key(read_window(raw_conn, NODE, short_window_limit()), key)

    verdicts = {(assess(read, ear)["听法"], assess(read, ear)["结论"]) for ear in Ear}
    assert (Ear.WINDOW.value, WINDOW_INTACT) in verdicts
    assert (Ear.FULL.value, KEY_OUTSIDE) in verdicts
    assert len(verdicts) == 2
