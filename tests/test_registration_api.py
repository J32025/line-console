"""ทดสอบ endpoint ทะเบียน (PATCH / history / duplicates / sort) ด้วย Supabase จำลองในหน่วยความจำ"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from _lib import supa
from _lib.auth import current_admin
from _lib.routers import billing


class FakeDB:
    def __init__(self):
        self.regs = {1: {"id": 1, "line_user_id": "Ua", "name": "สมชาย", "tel": "0811111111", "email": None, "org": "กอง ก",
                         "job": None, "course": "FC70", "course_raw": "FC", "paid": False, "approved": None, "note": None},
                     2: {"id": 2, "line_user_id": "Ua", "name": "สมชาย", "tel": "0811111111", "email": None, "org": "กอง ก",
                         "job": None, "course": "IC70", "course_raw": "IC", "paid": False, "approved": None, "note": None},
                     3: {"id": 3, "line_user_id": "Ub", "name": "สมหญิง", "tel": "0822222222", "email": None, "org": None,
                         "job": None, "course": "FC70", "course_raw": "FC", "paid": False, "approved": None, "note": None}}
        self.ops, self.queries, self.other_updates = [], [], []

    @staticmethod
    def _eq(v):
        return v.split(".", 1)[1] if isinstance(v, str) and "." in v else v

    async def select(self, table, params=None, **kw):
        params = params or {}
        self.queries.append((table, dict(params)))
        if table == "registrations":
            rows = list(self.regs.values())
            for k in ("id", "line_user_id", "course"):
                if k in params and params[k].startswith("eq."):
                    rows = [r for r in rows if str(r[k]) == self._eq(params[k])]
                if k in params and params[k].startswith("neq."):
                    rows = [r for r in rows if str(r[k]) != self._eq(params[k])]
            return rows
        if table == "operations":
            want = self._eq(params.get("params->>id", "eq."))
            return [o for o in self.ops if str(o["params"].get("id")) == want]
        return []  # line_users / ฯลฯ

    async def select_all(self, table, params=None, **kw):
        return await self.select(table, params)

    async def count(self, table, params=None):
        return len(self.regs)

    async def update(self, table, patch, filt):
        if table != "registrations":       # line_users (tag จ่ายแล้ว) ฯลฯ — เก็บไว้ตรวจ ไม่ต้องจำลองข้อมูล
            self.other_updates.append((table, patch, filt))
            return []
        rid = int(self._eq(filt["id"]))
        self.regs[rid].update(patch)
        return [self.regs[rid]]

    async def log_operation(self, actor, action, params=None, result=None, status="ok"):
        self.ops.append({"id": len(self.ops) + 1, "actor": actor, "action": action, "params": params, "result": result,
                         "created_at": "2026-11-17T00:00:00Z"})


@pytest.fixture
def env(monkeypatch):
    db = FakeDB()
    for name in ("select", "select_all", "count", "update", "log_operation"):
        monkeypatch.setattr(supa, name, getattr(db, name))

    async def fake_retag():
        db.retagged = True
        return {}
    db.retagged = False
    monkeypatch.setattr(billing, "_retag_from_registrations", fake_retag)
    app = FastAPI()
    app.include_router(billing.router)
    app.dependency_overrides[current_admin] = lambda: {"userId": "Uadmin", "name": "แอดมิน", "is_admin": True}
    return TestClient(app), db


def test_patch_logs_only_real_changes(env):
    c, db = env
    r = c.patch("/api/registrations/1", json={"name": "สมชาย", "tel": " 0899999999 ", "org": ""})
    assert r.status_code == 200
    assert db.regs[1]["tel"] == "0899999999" and db.regs[1]["org"] is None
    assert len(db.ops) == 1 and db.ops[0]["action"] == "registration.update"
    assert db.ops[0]["actor"] == "แอดมิน"
    assert db.ops[0]["result"]["changes"] == {"tel": {"from": "0811111111", "to": "0899999999"},
                                              "org": {"from": "กอง ก", "to": None}}


def test_patch_without_change_writes_no_log(env):
    c, db = env
    assert c.patch("/api/registrations/1", json={"name": "สมชาย"}).status_code == 200
    assert db.ops == []


def test_patch_paid_is_audited(env):
    c, db = env
    c.patch("/api/registrations/3", json={"paid": True})
    assert db.ops[0]["result"]["changes"] == {"paid": {"from": False, "to": True}}
    assert db.other_updates and db.other_updates[0][0] == "line_users"     # ติด tag จ่ายแล้วด้วย


def test_patch_rejects_bad_email_and_logs_nothing(env):
    c, db = env
    r = c.patch("/api/registrations/1", json={"email": "ไม่ใช่อีเมล"})
    assert r.status_code == 400 and db.ops == [] and db.regs[1]["email"] is None


def test_patch_course_normalizes_and_retags(env):
    c, db = env
    assert c.patch("/api/registrations/3", json={"course": "PC รุ่น 2"}).status_code == 200
    assert (db.regs[3]["course"], db.regs[3]["course_raw"]) == ("PC70-2", "PC รุ่น 2")
    assert db.retagged is True
    ch = db.ops[0]["result"]["changes"]
    assert ch["course"] == {"from": "FC70", "to": "PC70-2"}


def test_patch_course_conflict_409(env):
    c, db = env
    r = c.patch("/api/registrations/2", json={"course": "FC"})   # Ua มี FC70 อยู่แล้ว (แถว 1)
    assert r.status_code == 409 and db.regs[2]["course"] == "IC70" and db.ops == []


def test_patch_empty_course_400_and_unknown_id_404(env):
    c, _ = env
    assert c.patch("/api/registrations/1", json={"course": "  "}).status_code == 400
    assert c.patch("/api/registrations/999", json={"name": "x"}).status_code == 404


def test_patch_ignores_fields_outside_whitelist(env):
    c, db = env
    c.patch("/api/registrations/1", json={"line_user_id": "Uhack", "id": 77, "name": "ใหม่"})
    assert db.regs[1]["line_user_id"] == "Ua" and db.regs[1]["id"] == 1


def test_history_returns_logged_changes(env):
    c, db = env
    c.patch("/api/registrations/1", json={"note": "โทรแล้ว"})
    c.patch("/api/registrations/3", json={"note": "คนอื่น"})
    h = c.get("/api/registrations/1/history").json()["history"]
    assert len(h) == 1 and h[0]["result"]["changes"]["note"]["to"] == "โทรแล้ว"


def test_list_passes_whitelisted_sort(env):
    c, db = env
    orders = lambda: [q[1]["order"] for q in db.queries if q[0] == "registrations" and "order" in q[1]]
    c.get("/api/registrations?sort=name&dir=desc")
    assert orders()[-1] == "name.desc.nullslast,id.desc"
    c.get("/api/registrations?sort=line_user_id;--")
    assert orders()[-1] == "created_at.desc,id.desc"


def test_duplicates_endpoint_does_not_flag_multi_course_single_account(env):
    c, db = env
    assert c.get("/api/registrations/duplicates").json() == {"groups": [], "total": 0}
    db.regs[3]["tel"] = "081-111-1111"      # Ub ใช้เบอร์เดียวกับ Ua -> ซ้ำ, และ FC70 ซ้ำข้ามบัญชี = conflict
    g = c.get("/api/registrations/duplicates").json()
    assert g["total"] == 1 and g["groups"][0]["conflict"] is True


@pytest.fixture
def admin_env(env, monkeypatch):
    c, db = env
    db.tags = {"Ua": {"ลงทะเบียน", "FC70", "IC70", "VIP"}, "Ub": {"ลงทะเบียน", "FC70", "จ่ายแล้ว"}}
    db.fail_insert = False
    c.app.dependency_overrides[current_admin] = lambda: {"userId": "Uadmin", "name": "แอดมิน", "role": "admin"}

    async def insert(table, row, **kw):
        if db.fail_insert:
            raise RuntimeError("insert failed")
        db.ops.append(dict(row, id=len(db.ops) + 1))

    async def delete(table, params):
        del db.regs[int(db._eq(params["id"]))]

    async def update(table, patch, filt):
        db.tags[db._eq(filt["line_user_id"])] = set(patch["tags"])

    async def user_tags(uid):
        return sorted(db.tags[uid]) if uid in db.tags else None

    async def set_flag(uid, on):
        db.tags[uid] = (db.tags[uid] | {billing._REREG_TAG}) if on else (db.tags[uid] - {billing._REREG_TAG})

    monkeypatch.setattr(supa, "insert", insert)
    monkeypatch.setattr(supa, "delete", delete)
    monkeypatch.setattr(supa, "update", update)
    monkeypatch.setattr(billing, "_user_tags", user_tags)
    monkeypatch.setattr(billing, "_set_rereg_flag", set_flag)
    return c, db


def test_delete_keeps_copy_and_other_course_tags(admin_env):
    c, db = admin_env
    assert c.delete("/api/registrations/1").status_code == 200
    assert 1 not in db.regs and 2 in db.regs
    assert db.tags["Ua"] == {"ลงทะเบียน", "IC70", "VIP"}
    assert db.ops[0]["action"] == "registration.delete" and db.ops[0]["result"]["deleted"]["tel"] == "0811111111"


def test_delete_last_registration_removes_registration_tags(admin_env):
    c, db = admin_env
    db.regs[3]["paid"] = True
    db.tags["Ub"].add(billing._REREG_TAG)
    assert c.delete("/api/registrations/3").status_code == 200
    assert db.tags["Ub"] == set()


def test_delete_aborts_when_copy_cannot_be_saved(admin_env):
    c, db = admin_env
    db.fail_insert = True
    with pytest.raises(RuntimeError):
        c.delete("/api/registrations/1")
    assert 1 in db.regs


def test_delete_and_rereg_need_admin_role(admin_env):
    c, db = admin_env
    c.app.dependency_overrides[current_admin] = lambda: {"userId": "Ux", "role": "viewer"}
    assert c.delete("/api/registrations/1").status_code == 403
    assert c.post("/api/registrations/1/rereg", json={"on": True}).status_code == 403
    assert 1 in db.regs and billing._REREG_TAG not in db.tags["Ua"]


def test_delete_missing_404(admin_env):
    c, db = admin_env
    assert c.delete("/api/registrations/99").status_code == 404 and db.ops == []


def test_rereg_on_off_is_audited_and_keeps_row(admin_env):
    c, db = admin_env
    before = dict(db.regs[3])
    assert c.post("/api/registrations/3/rereg", json={"on": True}).json()["rereg"] is True
    assert billing._REREG_TAG in db.tags["Ub"] and db.regs[3] == before
    assert c.post("/api/registrations/3/rereg", json={"on": False}).status_code == 200
    assert billing._REREG_TAG not in db.tags["Ub"]
    assert [o["action"] for o in db.ops] == ["registration.rereg"] * 2


def test_export_endpoint_filters_audits_and_needs_role(admin_env):
    c, db = admin_env
    r = c.get("/api/registrations/export?format=csv&course=FC70")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"] and r.content.startswith(b"\xef\xbb\xbf")
    assert [o["action"] for o in db.ops] == ["registration.export"]
    assert c.get("/api/registrations/export").headers["content-type"].startswith("application/vnd.openxmlformats")
    assert c.get("/api/registrations/export?format=pdf").status_code == 400
    c.app.dependency_overrides[current_admin] = lambda: {"userId": "Ux", "role": "viewer"}
    assert c.get("/api/registrations/export").status_code == 403


def test_slip_summary_and_export(admin_env, monkeypatch):
    c, db = admin_env
    slips = [{"id": 7, "line_user_id": "Ua", "status": "verified", "amount": 1299, "created_at": "2026-12-01T00:00:00+00:00"}]

    async def select_all(table, params=None, **kw):
        return {"slips": slips, "line_users": [], "registrations": list(db.regs.values())}[table]

    async def select(table, params=None, **kw):
        return []

    async def menus():
        return []
    monkeypatch.setattr(supa, "select_all", select_all)
    monkeypatch.setattr(supa, "select", select)
    monkeypatch.setattr(billing.line, "richmenu_list", menus)
    assert c.get("/api/slips/summary").json()["rows"][0]["name"] == "สมชาย"
    r = c.post("/api/slips/summary/export", json={"format": "csv", "ids": [7, 999]})
    assert r.status_code == 200 and len(r.content.decode("utf-8").strip().splitlines()) == 2
    assert db.ops[-1]["action"] == "slips.export"
    c.app.dependency_overrides[current_admin] = lambda: {"userId": "Ux", "role": "viewer"}
    assert c.post("/api/slips/summary/export", json={"format": "csv", "ids": [7]}).status_code == 403


def test_registration_userids_filtered_distinct_and_admin_only(admin_env, monkeypatch):
    c, db = admin_env
    seen = {}

    async def select_all(table, params=None, **kw):
        seen.update(params)
        return [{"line_user_id": "Ua", "paid": True}, {"line_user_id": "Ua", "paid": False},
                {"line_user_id": "Ub", "paid": False}, {"line_user_id": None, "paid": False}]
    monkeypatch.setattr(supa, "select_all", select_all)
    d = c.get("/api/registrations/userids?q=รามา").json()
    assert d["userIds"] == ["Ua", "Ub"] and d["count"] == 2 and d["without_user_id"] == 1 and d["paid"] == 1
    assert "org.ilike.*รามา*" in seen["or"]
    c.app.dependency_overrides[current_admin] = lambda: {"userId": "Ux", "role": "viewer"}
    assert c.get("/api/registrations/userids").status_code == 403


@pytest.fixture
def push_env(admin_env, monkeypatch):
    c, db = admin_env
    db.sent, db.msgs = [], []
    db.quota = {"quota": {"type": "limited", "value": 200}, "totalUsage": 150}

    async def select_all(table, params=None, **kw):
        if table == "registrations":
            return [{"line_user_id": "Ua"}, {"line_user_id": "Ub"}, {"line_user_id": "Uc"}, {"line_user_id": None}]
        return [{"line_user_id": "Uc", "is_following": False}, {"line_user_id": "Ua", "is_following": True}]

    async def insert(table, rows, **kw):
        if table == "messages":
            db.msgs.extend(rows)
        else:
            db.ops.append(dict(rows, id=len(db.ops) + 1))

    async def push_manual(to, messages):
        db.sent.append((list(to), messages))
        return {"sent": len(to), "failed": 0, "errors": []}

    async def quota():
        return db.quota
    monkeypatch.setattr(supa, "select_all", select_all)
    monkeypatch.setattr(supa, "insert", insert)
    monkeypatch.setattr(billing.line, "push_manual", push_manual)
    monkeypatch.setattr(billing.line, "message_quota", quota)
    return c, db


def test_push_preview_skips_unfollowed_and_shows_quota(push_env):
    c, db = push_env
    d = c.post("/api/registrations/push/preview", json={"q": "x"}).json()
    assert d["count"] == 2 and d["not_following"] == 1 and d["without_user_id"] == 1
    assert d["quota"]["remaining"] == 50


def test_push_sends_logs_and_writes_chat(push_env):
    c, db = push_env
    r = c.post("/api/registrations/message", json={"text": " สวัสดี ", "expected_count": 2})
    assert r.status_code == 200 and r.json()["sent"] == 2
    assert db.sent == [(["Ua", "Ub"], [{"type": "text", "text": "สวัสดี"}])]
    assert [o["action"] for o in db.ops] == ["registration.push"] and db.ops[0]["params"]["recipients"] == 2
    assert [m["line_user_id"] for m in db.msgs] == ["Ua", "Ub"] and db.msgs[0]["by"] == "admin_push"


@pytest.mark.parametrize("body,code", [
    ({"text": "", "expected_count": 2}, 400),
    ({"text": "x" * 2001, "expected_count": 2}, 400),
    ({"text": "hi", "expected_count": 5}, 409),     # ตัวกรองเปลี่ยนไประหว่างดูตัวอย่าง
    ({"text": "hi"}, 409),
])
def test_push_rejects_bad_requests_without_sending(push_env, body, code):
    c, db = push_env
    assert c.post("/api/registrations/message", json=body).status_code == code
    assert db.sent == [] and db.ops == []


def test_push_blocked_by_quota_and_role(push_env):
    c, db = push_env
    db.quota = {"quota": {"type": "limited", "value": 200}, "totalUsage": 199}
    assert c.post("/api/registrations/message", json={"text": "hi", "expected_count": 2}).status_code == 400
    assert db.sent == []
    db.quota = {"quota": {"type": "none"}, "totalUsage": 5}
    c.app.dependency_overrides[current_admin] = lambda: {"userId": "Ux", "role": "viewer"}
    assert c.post("/api/registrations/message", json={"text": "hi", "expected_count": 2}).status_code == 403
    assert db.sent == []


def test_push_only_to_picked_registrants(push_env):
    c, db = push_env
    # Ub ติ๊กเลือก · Uc เลิกติดตาม (ถูกตัด) · Uz ไม่ใช่ผู้ลงทะเบียน (ถูกตัด) · ค่าที่ไม่ใช่ข้อความถูกข้าม
    picked = ["Ub", "Uc", "Uz", 5]
    pv = c.post("/api/registrations/push/preview", json={"userIds": picked}).json()
    assert pv["count"] == 1 and pv["not_following"] == 1
    r = c.post("/api/registrations/message", json={"text": "เฉพาะคุณ", "userIds": picked, "expected_count": 1})
    assert r.status_code == 200 and db.sent[0][0] == ["Ub"]
    assert db.ops[0]["params"]["picked"] is True and db.ops[0]["params"]["user_ids"] == ["Ub"]
    # เลือกว่างเปล่า = ไม่ส่งใครเลย (ไม่ตกไปใช้ตัวกรองทั้งหมด)
    db.sent.clear()
    assert c.post("/api/registrations/message", json={"text": "x", "userIds": [], "expected_count": 0}).status_code == 400
    assert db.sent == []
