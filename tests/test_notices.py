"""ข้อความรอส่ง: ส่งครั้งเดียว, 1:1 เท่านั้น, พังแล้ว reply ปกติต้องยังไปได้"""
import asyncio
import datetime as dt
import pytest
from _lib import core, line, notices, supa

UID = "U" + "b" * 32
MAIN = {"type": "text", "text": "MAIN"}


class FakeDB:
    """จำลอง PostgREST เฉพาะเงื่อนไขที่ notices ใช้"""
    def __init__(self):
        self.rows, self.logged, self.paused, self.broken = [], [], False, False

    @staticmethod
    def _match(r, params):
        for k, v in params.items():
            if k in ("select", "order", "limit", "or", "created_at"):
                continue
            op, val = v.split(".", 1)
            if op == "eq" and str(r.get(k)) != val:
                return False
            if op == "in" and str(r.get(k)) not in val.strip("()").split(","):
                return False
        if "or" in params:   # pending หรือ sending ที่ค้าง
            cut = params["or"].split("claimed_at.lt.")[1].rstrip(")")
            return r["status"] == "pending" or (r["status"] == "sending" and r["claimed_at"] < cut)
        return True

    async def select(self, table, params=None, **k):
        if table == "line_users":
            return [{"auto_reply_paused": self.paused}]
        if self.broken:
            raise RuntimeError("relation does not exist")
        out = [dict(r) for r in self.rows if self._match(r, params)]
        if params.get("order") == "id.desc":
            out.reverse()
        return out[:int(params.get("limit", 1000))]

    async def update(self, table, patch, params):
        hit = [r for r in self.rows if self._match(r, params)]
        for r in hit:
            r.update(patch)
        return [dict(r) for r in hit]

    async def insert(self, table, row):
        if table == "messages":
            self.logged += row
            return []
        if self.broken:
            raise RuntimeError("relation does not exist")
        self.rows.append({"id": len(self.rows) + 1, "status": "pending", "claimed_at": None, **row})
        return [self.rows[-1]]


@pytest.fixture
def env(monkeypatch):
    db, sent = FakeDB(), []
    codes = []
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supa, name, getattr(db, name))
    async def send(tok, msgs):
        sent.append((tok, msgs))
        return (codes.pop(0) if codes else 200), ""
    monkeypatch.setattr(line, "_send_reply", send)
    notices._bound.clear()
    notices._off_until = 0.0
    return db, sent, codes


def ev(tok="t1", source="user", mtype="text", etype="message"):
    e = {"type": etype, "replyToken": tok, "source": {"type": source, "userId": UID}}
    if etype == "message":
        e["message"] = {"type": mtype, "text": "hi"}
    return e


def q(text="NOTICE", key="slip:1", kind="slip_verified"):
    return asyncio.run(notices.queue(UID, key, kind, {"type": "text", "text": text}))


def reply(tok="t1", msgs=None):
    return asyncio.run(line.reply(tok, [MAIN] if msgs is None else msgs))


def texts(call):
    return [m["text"] for m in call[1]]


def test_piggyback_once_and_before_main_message(env):
    db, sent, _ = env
    q()
    notices.bind([ev("t1"), ev("t2")])
    reply("t1")
    reply("t2")
    assert texts(sent[0]) == ["NOTICE", "MAIN"] and texts(sent[1]) == ["MAIN"]
    assert db.rows[0]["status"] == "sent" and db.logged[0]["by"] == "notice"


@pytest.mark.parametrize("source", ["group", "room"])
def test_never_leaks_into_group(env, source):
    db, sent, _ = env
    q()
    notices.bind([ev("t1", source=source)])
    reply()
    assert texts(sent[0]) == ["MAIN"] and db.rows[0]["status"] == "pending"
    assert asyncio.run(notices.flush([ev("t1", source=source)], line.reply)) == 0


def test_invalid_notice_does_not_break_normal_reply(env):
    db, sent, codes = env
    q()
    codes.append(400)
    notices.bind([ev()])
    assert reply()[0] == 200
    assert texts(sent[1]) == ["MAIN"] and db.rows[0]["status"] == "pending"


@pytest.mark.parametrize("code", [0, 500])
def test_unknown_failure_keeps_notice_and_does_not_resend_main(env, code):
    db, sent, codes = env
    q()
    codes.append(code)
    notices.bind([ev()])
    assert reply()[0] == code and len(sent) == 1 and db.rows[0]["status"] == "pending"


def test_limit_five_messages(env):
    db, sent, _ = env
    for i in range(4):
        q(f"N{i}", key=f"slip:{i}")
    notices.bind([ev()])
    reply(msgs=[MAIN] * 3)
    assert len(sent[0][1]) == 5 and [r["status"] for r in db.rows] == ["sent", "sent", "pending", "pending"]


def test_active_claim_is_skipped_but_stale_claim_recovers(env):
    db, sent, _ = env
    q()
    db.rows[0].update(status="sending", claimed_at=dt.datetime.now(dt.timezone.utc).isoformat())
    notices.bind([ev("t1")])
    reply("t1")
    assert texts(sent[0]) == ["MAIN"]
    db.rows[0]["claimed_at"] = "2000-01-01T00:00:00+00:00"
    notices.bind([ev("t2")])
    reply("t2")
    assert texts(sent[1]) == ["NOTICE", "MAIN"]


def test_missing_table_never_blocks_reply(env):
    db, sent, _ = env
    db.broken = True
    assert q() == "unavailable"
    notices.bind([ev()])
    assert reply()[0] == 200 and texts(sent[0]) == ["MAIN"]


def test_same_result_not_requeued_and_changed_result_replaces(env):
    db, _, _ = env
    assert q() == "queued" and q() == "same"
    assert q("REJ", kind="slip_rejected") == "queued"
    assert [r["status"] for r in db.rows] == ["cancelled", "pending"]


@pytest.mark.parametrize("event", [ev(mtype="sticker"), ev(etype="postback"), ev()])
def test_flush_uses_unused_token(env, event):
    db, sent, _ = env
    q()
    notices.bind([event])
    assert asyncio.run(notices.flush([event], line.reply)) == 1 and texts(sent[0]) == ["NOTICE"]


def test_flush_skips_used_image_and_paused(env):
    db, sent, _ = env
    notices.bind([ev("t1"), ev("img", mtype="image"), ev("t3")])
    reply("t1")
    q()
    assert asyncio.run(notices.flush([ev("t1"), ev("img", mtype="image")], line.reply)) == 0
    db.paused = True
    assert asyncio.run(notices.flush([ev("t3")], line.reply)) == 0
    assert len(sent) == 1 and db.rows[0]["status"] == "pending"


def test_flush_without_notice_sends_nothing(env):
    _db, sent, _ = env
    notices.bind([ev()])
    assert asyncio.run(notices.flush([ev()], line.reply)) == 0 and not sent


@pytest.mark.parametrize("status,receipt,text,kind", [
    ("verified", True, None, "template"), ("verified", False, None, "text"),
    ("rejected", True, None, "text"), ("verified", True, "ย" * 200, "text")])
def test_slip_notice_shape(env, monkeypatch, status, receipt, text, kind):
    db, _, _ = env
    async def gs(key, default=None):
        return receipt
    monkeypatch.setattr(core, "_get_setting", gs)
    assert asyncio.run(core._queue_slip_notice(9, UID, status, "admin", text)) == "queued"
    msg = db.rows[0]["message"]
    assert msg["type"] == kind and db.rows[0]["dedupe_key"] == "slip:9"
    if kind == "template":
        assert len(msg["template"]["text"]) <= 160
