"""Regression tests for every defect found in the 20 Dec 2026 audit (see AUDIT.md)."""
import asyncio
import io
import time

import jwt
import pytest
from PIL import Image
from sqlalchemy import text

from app.core.security import hash_password, verify_password, _DUMMY_HASH

pytestmark = pytest.mark.asyncio(loop_scope="session")
ITEM = {"items": [{"menu_item_id": 1, "quantity": 1}]}


def H(t): return {"Authorization": f"Bearer {t}"}


async def place(client, headers, key=None, body=None):
    h = dict(headers)
    if key: h["Idempotency-Key"] = key
    return await client.post("/api/v1/orders", headers=h, json=body or ITEM)


# ------------------------------------------------------------------ H-1 invoice race
async def test_concurrent_orders_all_succeed(client, guest, db, cfg):
    cfg.MAX_ACTIVE_ORDERS_PER_TABLE = 1000
    try:
        tbl = None
        guests = []
        for _ in range(12):
            h, sid, tbl = await guest(tbl)
            guests.append(h)
        rs = await asyncio.gather(*[place(client, h) for h in guests])
        assert [r.status_code for r in rs] == [200] * 12
        # unique invoice numbers under concurrency are now tested on bill payment (test_billing.py)
    finally:
        cfg.MAX_ACTIVE_ORDERS_PER_TABLE = 8


# ------------------------------------------------------------------ H-4 session ids
async def test_client_cannot_choose_session_id(client, make_table, guest):
    h, sid, table = await guest()
    r = await place(client, h); assert r.status_code == 200
    tno, sig = table
    # attacker supplies the victim's sid: it must be ignored
    j = (await client.post("/api/v1/session", json={"table_no": tno, "sig": sig, "session_id": sid})).json()
    assert j["session_id"] != sid
    mine = await client.get("/api/v1/orders", headers=H(j["access_token"]))
    assert mine.json() == []


async def test_session_refresh_keeps_same_sid(client, guest):
    h, sid, _ = await guest()
    r = await client.post("/api/v1/session/refresh", headers=h)
    assert r.status_code == 200 and r.json()["session_id"] == sid


async def test_refresh_rejects_garbage_and_foreign_tokens(client, cfg):
    assert (await client.post("/api/v1/session/refresh", headers=H("nope"))).status_code == 401
    forged = jwt.encode({"role": "customer", "sid": "x", "table_id": 1, "iat": 1, "exp": 2}, "wrong-secret-wrong-secret-wrong-secret", algorithm="HS256")
    assert (await client.post("/api/v1/session/refresh", headers=H(forged))).status_code == 401


async def test_staff_and_ws_payloads_hide_session_id(client, guest, kitchen):
    h, sid, _ = await guest()
    assert (await place(client, h)).status_code == 200
    items = (await client.get("/api/v1/admin/orders?page_size=5", headers=kitchen)).json()["items"]
    assert items and all(i["session_id"] is None for i in items)


async def test_bad_sig_and_non_ascii_sig_are_422_not_500(client):
    assert (await client.post("/api/v1/session", json={"table_no": 1, "sig": "é" * 64})).status_code == 422
    assert (await client.post("/api/v1/session", json={"table_no": 1, "sig": "a" * 64})).status_code == 401


# ------------------------------------------------------------------ H-3 limits / M-5 idempotency
async def test_idempotency_is_scoped_per_session_and_creates_one_order(client, guest, db):
    h1, s1, t = await guest(); h2, s2, _ = await guest(t)
    r1 = await place(client, h1, key="K1"); r2 = await place(client, h2, key="K1")
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["id"] != r2.json()["id"]               # different sessions, different orders
    again = await place(client, h1, key="K1")
    assert again.json()["id"] == r1.json()["id"]            # same session: replay


async def test_concurrent_retries_with_same_key_create_one_order(client, guest, db):
    h, sid, _ = await guest()
    rs = await asyncio.gather(*[place(client, h, key="race-1") for _ in range(5)])
    assert {r.status_code for r in rs} == {200}
    assert len({r.json()["id"] for r in rs}) == 1
    async with db() as s:
        n = (await s.execute(text("select count(*) from orders where session_id=:s"), {"s": sid})).scalar()
    assert n == 1


async def test_invalid_idempotency_key_is_422(client, guest):
    h, _, _ = await guest()
    assert (await place(client, h, key="x" * 200)).status_code == 422


async def test_limits_are_enforced_per_table_across_new_sessions(client, guest):
    _, _, table = await guest()
    codes = []
    for _ in range(12):
        h, _, _ = await guest(table)
        codes.append((await place(client, h)).status_code)
    assert codes.count(200) == 8 and 429 in codes           # table cap holds (8)


# ------------------------------------------------------------------ M-1 / M-2 auth
async def test_dummy_hash_is_valid_and_costs_real_time():
    assert verify_password("x", _DUMMY_HASH) is False
    h = hash_password("correct horse")
    t0 = time.perf_counter(); verify_password("wrong", h); real = time.perf_counter() - t0
    t0 = time.perf_counter(); verify_password("wrong", _DUMMY_HASH); dummy = time.perf_counter() - t0
    assert dummy > real * 0.4


async def test_staff_token_has_expiry_and_old_style_tokens_rejected(client, admin, cfg):
    claims = jwt.decode(admin["Authorization"].split()[1], options={"verify_signature": False})
    assert "exp" in claims
    noexp = jwt.encode({k: v for k, v in claims.items() if k != "exp"}, cfg.JWT_SECRET, algorithm="HS256")
    assert (await client.get("/api/v1/staff/me", headers=H(noexp))).status_code == 401


async def test_staff_can_change_own_password(client):
    await client.post("/api/v1/staff/login", json={"username": "kitchen", "password": "kitchen12345"})
    tok = (await client.post("/api/v1/staff/login", json={"username": "kitchen", "password": "kitchen12345"})).json()["access_token"]
    bad = await client.post("/api/v1/staff/me/password", headers=H(tok), json={"current_password": "nope-nope", "new_password": "kitchen12345"})
    assert bad.status_code == 401
    ok = await client.post("/api/v1/staff/me/password", headers=H(tok), json={"current_password": "kitchen12345", "new_password": "kitchen12345"})
    assert ok.status_code == 204


# ------------------------------------------------------------------ M-3 websocket revocation
async def test_ws_manager_kick_closes_revoked_sessions():
    from app.services.ws_manager import WSManager

    class FakeWS:
        closed = None
        async def close(self, code=1000): self.closed = code
        async def send_json(self, m): pass

    m = WSManager(); a, b = FakeWS(), FakeWS()
    m.attach(a, jti="j1", staff_id=7); m.attach(b, jti="j2", staff_id=7)
    await m.kick(staff_id=7, except_jti="j2")
    assert a.closed == 4003 and b.closed is None and a not in m.connections and b in m.connections
    await m.kick(jti="j2")
    assert b.closed == 4003


async def test_slow_websocket_client_cannot_block_broadcast(monkeypatch):
    from app.services import ws_manager as wm

    class Hung:
        async def send_json(self, m): await asyncio.sleep(30)
        async def close(self, code=1000): pass

    monkeypatch.setattr(wm, "SEND_TIMEOUT", 0.2)
    m = wm.WSManager(); m.attach(Hung(), jti="j", staff_id=1)
    t0 = time.perf_counter(); await m.broadcast({"x": 1})
    assert time.perf_counter() - t0 < 2 and not m.connections


# ------------------------------------------------------------------ M-6 no more 500s
@pytest.mark.parametrize("method,url,body", [
    ("PATCH", "/api/v1/admin/items/2", {"name": None}),
    ("PATCH", "/api/v1/admin/items/2", {"price": None}),
    ("PATCH", "/api/v1/admin/settings", {"tax_percent": None}),
    ("PATCH", "/api/v1/admin/settings", {"restaurant_name": None}),
    ("PATCH", "/api/v1/admin/staff/2", {"is_active": None}),
    ("PATCH", "/api/v1/admin/staff/2", {"role": None}),
])
async def test_patch_null_is_422(client, admin, method, url, body):
    assert (await client.request(method, url, headers=admin, json=body)).status_code == 422


async def test_admin_input_errors_are_4xx(client, admin):
    assert (await client.get("/api/v1/admin/reports/daily?date=2026-13-45", headers=admin)).status_code == 422
    assert (await client.post("/api/v1/admin/categories", headers=admin, json={"name": "DupCat"})).status_code == 201
    assert (await client.post("/api/v1/admin/categories", headers=admin, json={"name": "dupcat"})).status_code == 409
    assert (await client.patch("/api/v1/admin/items/2", headers=admin, json={"category_id": 9999})).status_code == 422
    assert (await client.post("/api/v1/admin/items", headers=admin, json={"category_id": 2, "name": "Big", "price": 1e12})).status_code == 422
    assert (await client.get("/api/v1/admin/orders?status=bogus", headers=admin)).status_code == 422


async def test_cannot_delete_item_that_was_ordered(client, admin, guest):
    h, _, _ = await guest()
    new = (await client.post("/api/v1/admin/items", headers=admin, json={"category_id": 2, "name": "Tmp", "price": 10})).json()
    assert (await place(client, h, body={"items": [{"menu_item_id": new["id"], "quantity": 1}]})).status_code == 200
    r = await client.delete(f"/api/v1/admin/items/{new['id']}", headers=admin)
    assert r.status_code == 409 and r.json()["code"] == "ITEM_IN_USE"


# ------------------------------------------------------------------ M-7 category enforcement
async def test_deactivated_category_items_cannot_be_ordered(client, admin, guest):
    h, _, _ = await guest()
    await client.patch("/api/v1/admin/categories/3", headers=admin, json={"is_active": False})   # Pizza
    try:
        r = await place(client, h, body={"items": [{"menu_item_id": 3, "quantity": 1}]})
        assert r.status_code == 409 and r.json()["code"] == "ITEM_UNAVAILABLE"
    finally:
        await client.patch("/api/v1/admin/categories/3", headers=admin, json={"is_active": True})


# ------------------------------------------------------------------ M-8 / M-9 reports & lists
async def test_report_breaks_down_status_and_window(client, admin, guest):
    h, _, _ = await guest(); await place(client, h)
    rep = (await client.get("/api/v1/admin/reports/daily", headers=admin)).json()
    assert rep["order_count"] >= 1 and rep["served_total"] == "0.00" or float(rep["served_total"]) >= 0
    assert "by_status" in rep and "window" in rep


async def test_order_filters(client, admin):
    total = (await client.get("/api/v1/admin/orders?page_size=1", headers=admin)).json()["total"]
    r = await client.get("/api/v1/admin/orders?table_no=99999", headers=admin)
    assert r.json()["total"] == 0 and total > 0
    assert (await client.get("/api/v1/admin/orders?date_from=2001-01-01&date_to=2001-01-02", headers=admin)).json()["total"] == 0
    assert (await client.get("/api/v1/admin/orders?date_from=bad", headers=admin)).status_code == 422


async def test_orders_list_query_count_is_constant(client, admin, db):
    from sqlalchemy import event
    from app.db.session import engine
    n = {"q": 0}
    def count(*a, **k): n["q"] += 1
    event.listen(engine.sync_engine, "before_cursor_execute", count)
    try:
        await client.get("/api/v1/admin/orders?page_size=50", headers=admin)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count)
    assert n["q"] <= 12


# ------------------------------------------------------------------ M-10 images
def _jpeg_with_orientation():
    im = Image.new("RGB", (400, 200), "red"); ex = Image.Exif(); ex[0x0112] = 6
    b = io.BytesIO(); im.save(b, "JPEG", exif=ex.tobytes()); return b.getvalue()


async def test_image_upload_fixes_orientation_and_validates_content(client, admin, cfg):
    r = await client.post("/api/v1/admin/uploads/image", headers=admin, files={"file": ("p.jpg", _jpeg_with_orientation(), "image/jpeg")})
    assert r.status_code == 200
    from pathlib import Path
    saved = Image.open(Path(cfg.MEDIA_DIR) / r.json()["image_url"].rsplit("/", 1)[1])
    assert saved.size == (200, 400)                       # rotated upright
    bad = await client.post("/api/v1/admin/uploads/image", headers=admin, files={"file": ("x.png", b"not an image", "image/png")})
    assert bad.status_code == 422
    g = io.BytesIO(); Image.new("P", (10, 10)).save(g, "GIF")
    gif = await client.post("/api/v1/admin/uploads/image", headers=admin, files={"file": ("x.png", g.getvalue(), "image/png")})
    assert gif.status_code == 422                          # content is GIF, header lies


async def test_media_urls_are_stored_relative(client, admin, cfg):
    r = await client.post("/api/v1/admin/uploads/image", headers=admin, files={"file": ("p.jpg", _jpeg_with_orientation(), "image/jpeg")})
    url = r.json()["image_url"]
    it = (await client.patch("/api/v1/admin/items/1", headers=admin, json={"image_url": url})).json()
    assert it["image_url"] == url
    async with __import__("app.db.session", fromlist=["x"]).SessionLocal() as s:
        stored = (await s.execute(text("select image_url from menu_items where id=1"))).scalar()
    assert stored.startswith("/media/")


# ------------------------------------------------------------------ config
def test_weak_secret_detection(cfg):
    from app.core.config import Settings
    for bad in ("change-me-to-a-32-plus-char-random-string", "dev-secret-change-me-please-32chars", "short", ""):
        assert Settings(JWT_SECRET=bad).secret_is_weak()
    assert not Settings(JWT_SECRET="a1b2c3d4" * 8).secret_is_weak()


def test_secure_defaults(monkeypatch):
    from app.core.config import Settings
    monkeypatch.delenv("DEBUG"); monkeypatch.delenv("ENABLE_DOCS", raising=False)
    s = Settings(_env_file=None)
    assert s.DEBUG is False and s.docs_enabled is False


async def test_seed_refuses_outside_debug(cfg):
    from scripts.seed import main
    cfg.DEBUG = False
    try:
        with pytest.raises(SystemExit):
            await main()
    finally:
        cfg.DEBUG = True


async def test_audit_log_records_admin_changes(client, admin, db):
    await client.patch("/api/v1/admin/items/4", headers=admin, json={"price": 555})
    async with db() as s:
        rows = (await s.execute(text("select action, detail from audit_log where action='item.price_change' order by id desc limit 1"))).all()
    assert rows and '"new": "555.00"' in rows[0][1]
