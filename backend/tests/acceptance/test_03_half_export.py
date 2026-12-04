"""半截导出失败：窗口起止与库内行数同回，两听皆红；半 10 掐在导出未确认。"""
from __future__ import annotations

from audit import (
    EXPORT_UNCONFIRMED,
    Ear,
    assess,
    find_key_row,
    locate_key,
    read_window,
)

from conftest import half_window, kill_for_real, seed_archive

NODE = 1
PROC = 1


def test_half_export_is_unconfirmed_under_both_ears(client, raw_conn):
    receipt = kill_for_real(client, PROC)
    assert str(receipt["结果"]).startswith("成功")
    key = find_key_row(raw_conn, NODE, PROC)
    seed_archive(raw_conn, NODE, key, count=9)

    watermark_before = client.get("/api/水位").json()["水位"]
    half = locate_key(read_window(raw_conn, NODE, half_window()), key)

    # 同回：窗口起止（界描述）与库内总数同时可读，不靠成功标志粉饰
    assert half.confirmed is False
    assert half.total_in_store == 10
    assert len(half.visible_rows) <= 3
    assert half.window.limit == 3

    v_window = assess(half, Ear.WINDOW)
    v_full = assess(half, Ear.FULL)
    assert v_window["通过"] is False and v_full["通过"] is False
    assert v_window["结论"] == EXPORT_UNCONFIRMED
    assert v_full["结论"] == EXPORT_UNCONFIRMED

    # 半 10 掐在导出未确认：半截查询只读，水位等产品状态不得被推动
    watermark_after = client.get("/api/水位").json()["水位"]
    assert watermark_before == watermark_after
