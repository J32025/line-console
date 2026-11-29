"""แอดมินตัดสินสลิป: ลูกค้าได้แค่เมนูใหม่ ไม่มีข้อความ · แอดมินได้ Telegram"""
import asyncio
import pytest
from _lib import core, line, supa, telegram
from _lib.routers import billing

UID = "U" + "c" * 32


class Req:
    def __init__(self, body):
        self.body = body

    async def json(self):
        return self.body


@pytest.fixture
def env(monkeypatch):
    state = {"status": "review", "menu": {"ok": True}, "links": [], "tg": [], "line_msgs": [],
             "regs": [{"course": "FC", "paid": False}], "others": [], "rmap": {"FC": "rm-fc", "IC": "rm-ic"},
             "member": False, "member_ids": set(), "broken": False, "link_ok": (True, 200),
             "course_links": [], "history": []}

    async def sel(table, params=None, **k):
        if table == "registrations":
            if state["broken"]:
                raise RuntimeError("db down")
            return state["regs"]
        if table == "slips" and "line_user_id" in (params or {}):
            assert params["id"] == "neq.5"
            return state["others"]
        if table == "slips":
            return [{"status": state["status"], "line_user_id": UID, "expected_course": "FC", "amount": 1499}]
        return [{"display_name": "สมชาย"}]

    async def noop(*a, **k):
        return []

    async def link(uid, source="slip", actor="system"):
        state["links"].append((uid, source))
        return state["menu"]

    async def tg(text):
        state["tg"].append(text)
        return 1, []

    async def sent_to_line(*a, **k):
        state["line_msgs"].append(a)
        return 200, "", None

    async def member_ids():
        return state["member_ids"]

    async def is_member(uid):
        return state["member"]

    async def setting(key, default=None):
        return state["rmap"] if key == "reg_richmenu_map" else default

    async def course_link(uid, rid):
        if state["link_ok"][0]:
            state["course_links"].append((uid, rid))
        return state["link_ok"]

    async def current_map(uids):
        return {}

    async def history(old, rows, source, actor):
        state["history"].append(source)

    monkeypatch.setattr(core, "_member_menu_ids", member_ids)
    monkeypatch.setattr(core, "_is_member_menu_user", is_member)
    monkeypatch.setattr(core, "_get_setting", setting)
    monkeypatch.setattr(core, "_fetch_current_menu_map", current_map)
    monkeypatch.setattr(core, "_log_richmenu_diffs", history)
    monkeypatch.setattr(line, "user_richmenu_link", course_link)
    monkeypatch.setattr(supa, "upsert", noop)
    monkeypatch.setattr(supa, "select", sel)
    monkeypatch.setattr(supa, "update", noop)
    monkeypatch.setattr(core, "_link_slip_menu", link)
    monkeypatch.setattr(telegram, "send", tg)
    for fn in ("reply", "push", "multicast", "broadcast"):
        monkeypatch.setattr(line, fn, sent_to_line)
    for fn in ("_enroll_automations", "_mark_registration_paid"):
        monkeypatch.setattr(billing, fn, noop)
    return state


def decide(status):
    return asyncio.run(billing.update_slip(5, Req({"status": status}), {"userId": "Uadmin", "name": "แอดมินเอ"}))


def test_verified_changes_menu_only_and_tells_admin(env):
    assert decide("verified") == {"ok": True, "menu": "changed", "telegram": True}
    assert env["links"] == [(UID, "slip_admin")] and not env["line_msgs"]
    assert all(x in env["tg"][0] for x in ("#5", "ผ่าน", "สมชาย", "1499", "แอดมินเอ", "เปลี่ยนแล้ว"))


def test_rejected_returns_to_registered_course_menu(env):
    assert decide("rejected")["menu"] == "course"
    assert env["course_links"] == [(UID, "rm-fc")] and env["history"] == ["slip_rejected"]
    assert not env["links"] and not env["line_msgs"]
    assert "ไม่ผ่าน" in env["tg"][0] and "เมนูหลักสูตร FC" in env["tg"][0]


def test_rejected_prefers_course_on_the_slip(env):
    env["regs"] = [{"course": "IC", "paid": False}, {"course": "FC", "paid": False}]
    decide("rejected")
    assert env["course_links"] == [(UID, "rm-fc")]


@pytest.mark.parametrize("change,want", [
    ({"regs": [{"course": "FC", "paid": True}]}, "paid"),
    ({"others": [{"status": "verified"}]}, "paid"),
    ({"others": [{"status": "review"}]}, "other_slip"),
    ({"regs": []}, "no_registration"),
    ({"rmap": {}}, "no_mapping"),
    ({"member": True}, "member_menu"),
    ({"member_ids": None}, "check_failed"),
    ({"broken": True}, "check_failed"),
])
def test_rejected_never_moves_when_unsure_or_entitled(env, change, want):
    env.update(change)
    assert decide("rejected")["menu"] == want
    assert not env["course_links"] and not env["line_msgs"] and env["tg"]


def test_rejected_line_failure_is_reported(env):
    env["link_ok"] = (False, 404)
    assert decide("rejected")["menu"] == "line 404"
    assert "ไม่สำเร็จ" in env["tg"][0] and not env["history"]


@pytest.mark.parametrize("reason,shown", [("member_menu", "สมาชิก/VIP"), ("line 404", "ไม่สำเร็จ")])
def test_menu_result_is_reported(env, reason, shown):
    env["menu"] = {"ok": False, "reason": reason}
    assert decide("verified")["menu"] == reason and shown in env["tg"][0]


def test_same_decision_twice_is_silent(env):
    env["status"] = "verified"
    assert decide("verified") == {"ok": True}
    assert not env["links"] and not env["tg"]
