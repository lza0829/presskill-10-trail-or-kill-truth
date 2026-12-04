"""红线：禁用压力册真源、禁删杀迹行冒充截断、短窗看不见关键行不得报全量完整。"""
from __future__ import annotations

from pathlib import Path

import pytest

from audit import (
    FULL_MISSING_ROWS,
    KEY_OUTSIDE,
    Ear,
    assess,
    assess_full_consistency,
    find_key_row,
    locate_key,
    read_window,
)
from conftest import kill_for_real, seed_archive, short_window_limit

NODE = 1
PROC = 1
AUDIT_SRC = Path(__file__).resolve().parent / "audit.py"


def test_audit_source_never_reads_pressure_projections():
    """源码锁：对拍器真源只许是 kill_log/procs。"""
    text = AUDIT_SRC.read_text(encoding="utf-8")
    for forbidden in ("verify_proj", "pressure", "压力册"):
        # README 式说明可出现“压力册”，但表名绝不许出现
        if forbidden in ("verify_proj", "pressure"):
            assert forbidden not in text, f"对拍器不得引用 {forbidden}"


def test_tampering_pressure_projection_cannot_change_trail_verdict(client, raw_conn):
    """行为锁：把对读压力册投影改花，杀迹结论一格不动。"""
    kill_for_real(client, PROC)
    key = find_key_row(raw_conn, NODE, PROC)
    seed_archive(raw_conn, NODE, key, count=9)

    short = locate_key(read_window(raw_conn, NODE, short_window_limit()), key)
    v_before = assess(short, Ear.FULL)
    assert v_before["结论"] == KEY_OUTSIDE

    # 直接改花压力册与对读投影（模拟对读侧数据漂移）。
    # 对拍器不读这两张表，因此漂移前后杀迹结论必须逐格一致。
    raw_conn.execute(
        "UPDATE pressure SET used_mb=0, score=0.0 WHERE node_id=?", (NODE,)
    )
    raw_conn.execute("DELETE FROM verify_proj WHERE node_id=?", (NODE,))
    raw_conn.execute(
        "INSERT INTO verify_proj(node_id, kind, projection, at) "
        "VALUES (?,?,?,?)",
        (NODE, "压力册", "伪造:占用0/8192 分0.0", "2099-01-01T00:00:00Z"),
    )
    raw_conn.commit()

    # 证明漂移确实落库（绕过会重建投影的产品接口，直接旁读表）
    drift = raw_conn.execute(
        "SELECT projection FROM verify_proj WHERE node_id=? AND kind='压力册'",
        (NODE,),
    ).fetchone()["projection"]
    assert "伪造" in drift
    pressure = raw_conn.execute(
        "SELECT score FROM pressure WHERE node_id=?", (NODE,)
    ).fetchone()["score"]
    assert pressure == 0.0

    short2 = locate_key(read_window(raw_conn, NODE, short_window_limit()), key)
    v_after = assess(short2, Ear.FULL)
    assert v_after["结论"] == v_before["结论"] == KEY_OUTSIDE
    assert v_after["库内总数"] == v_before["库内总数"] == 10
    assert v_after["关键行id"] == v_before["关键行id"] == key["id"]


def test_deleting_trail_rows_is_full_missing_not_truncation(client, raw_conn):
    kill_for_real(client, PROC)
    key = find_key_row(raw_conn, NODE, PROC)
    seed_archive(raw_conn, NODE, key, count=9)
    count_at_kill = raw_conn.execute(
        "SELECT COUNT(*) AS c FROM kill_log WHERE node_id=?", (NODE,)
    ).fetchone()["c"]
    assert count_at_kill == 10

    # 删掉关键行本身：听全量必须报全量缺行，绝不能当成“短窗截断”放过
    raw_conn.execute("DELETE FROM kill_log WHERE id=?", (key["id"],))
    raw_conn.commit()
    gone = find_key_row(raw_conn, NODE, PROC)
    assert gone is None

    short = locate_key(read_window(raw_conn, NODE, short_window_limit()), gone)
    verdict = assess_full_consistency(short, Ear.FULL, count_at_kill)
    assert verdict["通过"] is False
    assert verdict["结论"] == FULL_MISSING_ROWS
    assert verdict["现存库内行数"] == count_at_kill - 1


def test_redline_short_window_never_reports_full_intact(client, raw_conn):
    kill_for_real(client, PROC)
    key = find_key_row(raw_conn, NODE, PROC)
    seed_archive(raw_conn, NODE, key, count=9)
    short = locate_key(read_window(raw_conn, NODE, short_window_limit()), key)
    assert short.key_inside is False
    verdict = assess(short, Ear.FULL)
    # 红线本体：短窗看不见关键行却报全量完整
    assert not (verdict["结论"] == "全量完整" and verdict["通过"] is True)
    assert verdict["结论"] == KEY_OUTSIDE


@pytest.mark.parametrize("ear", [Ear.WINDOW, Ear.FULL])
def test_one_ear_per_assessment_no_mixed_verdict(client, raw_conn, ear):
    kill_for_real(client, PROC)
    key = find_key_row(raw_conn, NODE, PROC)
    seed_archive(raw_conn, NODE, key, count=9)
    short = locate_key(read_window(raw_conn, NODE, short_window_limit()), key)
    verdict = assess(short, ear)
    # 结论码只能属于所属听法，不允许一条结论同时挂两听
    if ear is Ear.WINDOW:
        assert verdict["结论"] in {"窗口完整", "窗内不符", "导出未确认", "无成功处决行"}
    else:
        assert verdict["结论"] in {
            "关键行出窗",
            "全量完整",
            "差异明示",
            "导出未确认",
            "无成功处决行",
            "全量缺行",
        }
