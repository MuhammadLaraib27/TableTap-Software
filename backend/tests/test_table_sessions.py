"""Table sessions: a guest can only order while staff has the table open (fixes audit H-2)."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.asyncio(loop_scope="session")
ITEM = {"items": [{"menu_item_id": 1, "quantity": 1}]}


def H(t): return {"Authorization": f"Bearer {t}"}


async def scan(client, table):
    tno, sig = table
    return await client.post("/api/v1/session", json={"table_no": tno, "sig": sig})


async def test_qr_alone_is_not_enough_until_staff_opens_the_table(client, make_table, waiter):
    table = await make_table(open_session=False)
    r = await scan(client, table)
    assert r.status_code == 409 and r.json()["code"] == "TABLE_NOT_OPEN"
    assert (await client.post(f"/api/v1/staff/tables/{table[0]}/open", headers=waiter)).status_code == 201
    r = await scan(client, table)
    assert r.status_code == 200 and r.json()["access_token"]


async def test_opening_twice_is_409_and_concurrent_opens_create_one_session(client, make_table, waiter, db):
    table = await make_table(open_session=False)
    rs = await asyncio.gather(*[client.post(f"/api/v1/staff/tables/{table[0]}/open", headers=waiter) for _ in range(4)])
    codes = sorted(r.status_code for r in rs)
    assert codes == [201, 409, 409, 409]
    async with db() as s:
        n = (await s.execute(text("select count(*) from table_sessions ts join tables t on t.id=ts.table_id where t.table_no=:n and ts.status='open'"), {"n": table[0]})).scalar()
    assert n == 1


async def test_closing_the_table_kills_every_guest_token_immediately(client, make_table, waiter):
    table = await make_table(open_session=False)
    await client.post(f"/api/v1/staff/tables/{table[0]}/open", headers=waiter)
    tok = (await scan(client, table)).json()["access_token"]
    assert (await client.post("/api/v1/orders", headers=H(tok), json=ITEM)).status_code == 200
    # kitchen not done yet -> a waiter cannot close
    r = await client.post(f"/api/v1/staff/tables/{table[0]}/close", headers=waiter)
    assert r.status_code == 409 and r.json()["code"] == "ACTIVE_ORDERS"
    # waiters cannot force; admin can
    assert (await client.post(f"/api/v1/staff/tables/{table[0]}/close", headers=waiter, json={"force": True})).status_code == 403


async def test_after_close_guest_gets_table_closed_and_cannot_refresh(client, make_table, waiter, admin):
    table = await make_table(open_session=False)
    await client.post(f"/api/v1/staff/tables/{table[0]}/open", headers=waiter)
    tok = (await scan(client, table)).json()["access_token"]
    r = await client.post(f"/api/v1/staff/tables/{table[0]}/close", headers=admin, json={"force": True})
    assert r.status_code == 200 and r.json()["is_open"] is False
    for call in (client.get("/api/v1/menu", headers=H(tok)), client.post("/api/v1/orders", headers=H(tok), json=ITEM),
                 client.post("/api/v1/session/refresh", headers=H(tok))):
        resp = await call
        assert resp.status_code == 401 and resp.json()["code"] == "TABLE_CLOSED"
    # QR photo is useless now; reseating works with a fresh session
    assert (await scan(client, table)).status_code == 409
    await client.post(f"/api/v1/staff/tables/{table[0]}/open", headers=waiter)
    assert (await scan(client, table)).status_code == 200


async def test_old_token_does_not_work_in_a_new_sitting(client, make_table, waiter, admin):
    table = await make_table(open_session=False)
    await client.post(f"/api/v1/staff/tables/{table[0]}/open", headers=waiter)
    old = (await scan(client, table)).json()["access_token"]
    await client.post(f"/api/v1/staff/tables/{table[0]}/close", headers=admin, json={"force": True})
    await client.post(f"/api/v1/staff/tables/{table[0]}/open", headers=waiter)
    assert (await client.get("/api/v1/menu", headers=H(old))).status_code == 401


async def test_session_times_out(client, make_table, db):
    table = await make_table()
    tok = (await scan(client, table)).json()["access_token"]
    async with db() as s:
        await s.execute(text("update table_sessions set opened_at = :t where table_id=(select id from tables where table_no=:n)"),
                        {"t": datetime.now(timezone.utc) - timedelta(hours=9), "n": table[0]})
        await s.commit()
    assert (await client.get("/api/v1/menu", headers=H(tok))).json()["code"] == "TABLE_CLOSED"
    async with db() as s:
        reason = (await s.execute(text("select close_reason from table_sessions where table_id=(select id from tables where table_no=:n)"), {"n": table[0]})).scalar()
    assert reason == "timeout"


async def test_table_cap_is_per_sitting_not_forever(client, make_table, waiter, admin, cfg):
    cfg.MAX_ACTIVE_ORDERS_PER_TABLE = 2; cfg.MAX_ACTIVE_ORDERS_PER_SESSION = 10
    try:
        table = await make_table(open_session=False)
        await client.post(f"/api/v1/staff/tables/{table[0]}/open", headers=waiter)
        codes = []
        for _ in range(3):
            tok = (await scan(client, table)).json()["access_token"]
            codes.append((await client.post("/api/v1/orders", headers=H(tok), json=ITEM)).status_code)
        assert codes == [200, 200, 429]
        await client.post(f"/api/v1/staff/tables/{table[0]}/close", headers=admin, json={"force": True})   # stuck orders from the old sitting
        await client.post(f"/api/v1/staff/tables/{table[0]}/open", headers=waiter)
        tok = (await scan(client, table)).json()["access_token"]
        assert (await client.post("/api/v1/orders", headers=H(tok), json=ITEM)).status_code == 200   # new guests are not blocked by them
    finally:
        cfg.MAX_ACTIVE_ORDERS_PER_TABLE = 8; cfg.MAX_ACTIVE_ORDERS_PER_SESSION = 3


async def test_open_qr_mode_keeps_old_behaviour(client, make_table, cfg):
    cfg.TABLE_ACCESS_MODE = "open_qr"
    try:
        table = await make_table(open_session=False)
        assert (await scan(client, table)).status_code == 200
        assert (await scan(client, table)).status_code == 200      # second guest joins the same sitting
    finally:
        cfg.TABLE_ACCESS_MODE = "staff_open"


async def test_floor_view_and_roles(client, make_table, waiter, kitchen, guest):
    h, sid, table = await guest()
    await client.post("/api/v1/orders", headers=h, json=ITEM)
    r = await client.get(f"/api/v1/staff/tables/{table[0]}", headers=kitchen)     # kitchen may look
    j = r.json()
    assert r.status_code == 200 and j["is_open"] and j["active_orders"] == 1 and j["order_count"] == 1 and float(j["running_total"]) > 0
    assert (await client.post(f"/api/v1/staff/tables/{table[0]}/close", headers=kitchen)).status_code == 403   # kitchen cannot open/close
    assert any(t["table_no"] == table[0] for t in (await client.get("/api/v1/staff/tables", headers=waiter)).json())
    assert (await client.get("/api/v1/staff/tables/9999", headers=waiter)).status_code == 404


async def test_waiter_can_serve_orders_but_not_edit_menu(client, waiter, guest):
    h, _, _ = await guest()
    oid = (await client.post("/api/v1/orders", headers=h, json=ITEM)).json()["id"]
    assert (await client.patch(f"/api/v1/admin/orders/{oid}/status", headers=waiter, json={"status": "preparing"})).status_code == 200
    assert (await client.patch("/api/v1/admin/items/1", headers=waiter, json={"price": 1})).status_code == 403
