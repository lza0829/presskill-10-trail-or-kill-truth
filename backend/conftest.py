"""验收夹具：每测一库、真实 HTTP 落杀、有界窗视图、进程重开模拟。"""
from __future__ import annotations

import importlib
import os
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

# 必须在 import app.config 之前钉死测试库路径
DB_FILE = Path(tempfile.gettempdir()) / "presskill_acceptance.db"
if DB_FILE.exists():
    DB_FILE.unlink()
for suffix in ("-wal", "-shm"):
    side = Path(str(DB_FILE) + suffix)
    if side.exists():
        side.unlink()
os.environ["PRESSKILL_DB"] = str(DB_FILE)

BACKEND_DIR = Path(__file__).resolve().parent
import sys

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

TS_FMT = "%Y-%m-%dT%H:%M:%SZ"


def ts_at(dt: datetime) -> str:
    return dt.strftime(TS_FMT)


def parse_ts(text: str) -> datetime:
    return datetime.strptime(text, TS_FMT).replace(tzinfo=timezone.utc)


@pytest.fixture
def raw_conn():
    conn = sqlite3.connect(str(DB_FILE), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    yield conn
    conn.close()


@pytest.fixture
def client():
    """每测清空重种，返回真实 ASGI 测试客户端（走完整路由层）。"""
    from app.seed import seed_if_empty

    conn = sqlite3.connect(str(DB_FILE), timeout=30)
    tables = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    ]
    for table in tables:
        conn.execute(f"DELETE FROM {table}")
    conn.commit()
    conn.close()
    seed_if_empty()

    from app.main import app
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        yield c


@pytest.fixture
def reload_client():
    """返回工厂：重开进程（重新导入 app.main，文件库数据须持久）。"""

    def _make():
        import app.main as main_mod

        importlib.reload(main_mod)
        from fastapi.testclient import TestClient

        return TestClient(main_mod.app)

    return _make


def kill_for_real(client, proc_id: int) -> dict:
    """走产品接口真实落杀，返回收据原文。"""
    res = client.post("/api/处决", json={"proc_id": proc_id})
    assert res.status_code == 200, res.text
    return res.json()


def seed_archive(conn, node_id: int, key_row: dict, count: int = 9) -> list[int]:
    """在关键行之后造 count 条归档杀迹，时刻逐秒推后。

    造完后关键行是全袋最旧行：短窗（最新 3 行 / 关键行时刻之后）必把它截在窗外，
    扩窗到 10 行或时刻下界提前一秒即可见。归档行只插 kill_log，不动 procs。
    """
    base = parse_ts(key_row["at"])
    ids = []
    for i in range(1, count + 1):
        ts = ts_at(base + timedelta(seconds=i))
        cur = conn.execute(
            "INSERT INTO kill_log(node_id, proc_id, proc_name, result, score_seen, at) "
            "VALUES (?,?,?,?,?,?)",
            (node_id, 900 + i, f"归档-{i}", "成功", 80.0 + i, ts),
        )
        ids.append(cur.lastrowid)
    conn.commit()
    return ids


def short_window_limit() -> "Window":
    from audit import Window

    return Window(name="短窗-最新三行", limit=3)


def short_window_after_key(key_row: dict) -> "Window":
    """时间界短窗：下界取关键行时刻（开区间），关键行必在窗外。"""
    from audit import Window

    return Window(name="短窗-关键行时刻之后", start_at=key_row["at"])


def expanded_window(key_row: dict, limit: int = 10) -> "Window":
    from audit import Window

    start = ts_at(parse_ts(key_row["at"]) - timedelta(seconds=1))
    # 扩窗从窗口起点（关键行一侧）取最旧 N 行，保证关键行进窗
    return Window(
        name=f"扩窗-关键行前一秒起-{limit}行",
        start_at=start,
        limit=limit,
        head=True,
    )


def full_window() -> "Window":
    from audit import Window

    return Window(name="全量视图")


def half_window() -> "Window":
    from audit import Window

    return Window(name="半截导出-未确认", limit=3, confirmed=False)


def gray_bag_window() -> "Window":
    from audit import Window

    return Window(name="满窗10甲另袋", limit=10, gray=True)
