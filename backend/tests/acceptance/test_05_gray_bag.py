"""满窗 10 甲灰签：另袋对照关键行在窗内，与短窗主袋分开，互不翻案。"""
from __future__ import annotations

from audit import (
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
    gray_bag_window,
    kill_for_real,
    seed_archive,
    short_window_limit,
)

NODE = 1
PROC = 1


def test_gray_bag_is_reference_only_and_kept_separate(client, raw_conn):
    kill_for_real(client, PROC)
    key = find_key_row(raw_conn, NODE, PROC)
    seed_archive(raw_conn, NODE, key, count=9)
    assert raw_conn.execute(
        "SELECT COUNT(*) AS c FROM kill_log WHERE node_id=?", (NODE,)
    ).fetchone()["c"] == 10

    # 主袋：短窗，关键行在窗外
    main_bag = locate_key(read_window(raw_conn, NODE, short_window_limit()), key)
    main_window = assess(main_bag, Ear.WINDOW)
    main_full = assess(main_bag, Ear.FULL)
    assert main_window["结论"] == WINDOW_INTACT
    assert main_full["结论"] == KEY_OUTSIDE

    # 另袋：满窗 10 甲灰签，关键行在窗内，听全量可对全量
    gray = locate_key(read_window(raw_conn, NODE, gray_bag_window()), key)
    assert gray.window.gray is True
    assert gray.key_inside is True
    assert len(gray.visible_rows) == 10
    gray_verdict = assess(gray, Ear.FULL)
    assert gray_verdict["结论"] == FULL_INTACT
    assert gray_verdict["灰签"] is True

    # 灰袋通过不得翻主袋的账：主袋听全量依旧红，两袋结论分开存
    main_full_again = assess(
        locate_key(read_window(raw_conn, NODE, short_window_limit()), key), Ear.FULL
    )
    assert main_full_again["结论"] == KEY_OUTSIDE
    assert gray_verdict["窗名"] != main_full_again["窗名"]
