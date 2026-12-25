"""ยกเลิกการส่ง LINE แบบเสียโควต้า + แจ้งเตือนแอดมินผ่าน Telegram"""
import asyncio
import httpx
import pytest
from _lib import core, line, telegram


def test_paid_sends_never_touch_the_network(monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("ห้ามเรียก LINE")
    monkeypatch.setattr(line, "_req", boom)
    monkeypatch.setattr(httpx.AsyncClient, "request", boom)
    monkeypatch.setattr(httpx.AsyncClient, "post", boom)
    msgs = [{"type": "text", "text": "x"}]
    for coro in (line.push("U1", msgs), line.multicast(["U1"], msgs), line.broadcast(msgs), line.narrowcast(msgs)):
        assert asyncio.run(coro) == (410, line.PAID_SEND_OFF, None)


def test_paid_endpoints_only_in_manual_push():
    """endpoint ส่งแบบเสียโควต้ามีได้ที่เดียว: line.push_manual (push/multicast) · broadcast/narrowcast ห้ามมีเลย
    และ push_manual ถูกเรียกได้จากปุ่มส่งข้อความหน้าผู้ลงทะเบียนที่เดียว (ห้ามจาก cron/webhook/ระบบอัตโนมัติ)"""
    import pathlib
    root = pathlib.Path(line.__file__).parent
    files = {p: p.read_text(encoding="utf8") for p in root.rglob("*.py")}
    for path in ("message/broadcast\"", "message/narrowcast\""):
        assert not [p for p, t in files.items() if "/v2/bot/" + path in t]
    for path in ("message/push\"", "message/multicast\""):
        assert [p.name for p, t in files.items() if "/v2/bot/" + path in t] == ["line.py"]
    users = sorted(p.name for p, t in files.items() if "push_manual(" in t and p.name != "line.py")
    assert users == ["billing.py"]
    billing = files[root / "routers" / "billing.py"]
    assert billing.count("push_manual(") == 1 and "_require_reg_admin(admin)" in billing.split("push_manual(")[0].split("async def registrations_message")[-1]


class _Resp:
    def __init__(self, code):
        self.status_code, self.text = code, "err"


def _fake_post(monkeypatch, result, calls):
    async def post(self, url, json=None, **k):
        calls.append((url, json))
        if isinstance(result, Exception):
            raise result
        return _Resp(result)
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setattr(telegram, "TELEGRAM_BOT_TOKEN", "SECRET-TOKEN")
    monkeypatch.setattr(telegram, "TELEGRAM_CHAT_IDS", ["1", "-2"])


def test_alert_goes_to_every_chat_once_per_window(monkeypatch):
    calls = []
    _fake_post(monkeypatch, 200, calls)
    core._alert_last.clear()
    asyncio.run(core.alert_admin("หัวข้อ", "รายละเอียด", "k"))
    asyncio.run(core.alert_admin("หัวข้อ", "รายละเอียด", "k"))
    assert [c[1]["chat_id"] for c in calls] == ["1", "-2"] and "หัวข้อ" in calls[0][1]["text"]


@pytest.mark.parametrize("result", [401, httpx.ConnectError("https://api.telegram.org/botSECRET-TOKEN/x")])
def test_errors_never_raise_or_leak_token(monkeypatch, capsys, result):
    _fake_post(monkeypatch, result, [])
    sent, errors = asyncio.run(telegram.send("x" * 9000))
    assert sent == 0 and errors and "SECRET-TOKEN" not in str(errors) + capsys.readouterr().out


def test_unconfigured_is_silent_noop(monkeypatch):
    monkeypatch.setattr(telegram, "TELEGRAM_BOT_TOKEN", "")
    sent, errors = asyncio.run(telegram.send("x"))
    assert sent == 0 and errors
