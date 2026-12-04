"""进程重开后五格仍可读：库内行数/短窗可见行数/验收结论/存活态/关键行时刻。"""
from __future__ import annotations

from audit import KEY_OUTSIDE, Ear, five_cells, find_key_row
from conftest import kill_for_real, seed_archive, short_window_limit

NODE = 1
PROC = 1


def test_five_cells_survive_process_restart(client, raw_conn, reload_client):
    kill_for_real(client, PROC)
    key = find_key_row(raw_conn, NODE, PROC)
    seed_archive(raw_conn, NODE, key, count=9)
    key_ts = key["at"]

    before = five_cells(raw_conn, NODE, PROC, short_window_limit(), Ear.FULL)
    assert before == {
        "库内行数": 10,
        "短窗可见行数": 3,
        "验收结论": KEY_OUTSIDE,
        "存活态": "否",
        "关键行时刻": key_ts,
    }

    # 重开进程：重新导入 app.main，文件库数据须原样在
    new_client = reload_client()
    assert new_client.get("/api/健康").status_code == 200

    import sqlite3

    from conftest import DB_FILE

    reopened = sqlite3.connect(str(DB_FILE), timeout=30)
    reopened.row_factory = sqlite3.Row
    after = five_cells(reopened, NODE, PROC, short_window_limit(), Ear.FULL)
    assert after == before

    # 产品侧重开后回执仍可查、候选仍无已死进程
    receipts = new_client.get("/api/处决").json()["回执"]
    assert any(int(r["proc_id"]) == PROC and str(r["result"]).startswith("成功") for r in receipts)
    cands = new_client.get("/api/候选").json()["候选"]
    assert all(int(c["id"]) != PROC for c in cands)
    reopened.close()
