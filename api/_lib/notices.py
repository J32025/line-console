"""ข้อความรอส่ง: เก็บไว้แล้วแนบไปกับ reply ครั้งถัดไปของลูกค้า (แทน push ที่ยกเลิกแล้ว)

กติกา: แนบเฉพาะแชต 1:1 · จองรายการก่อนส่ง (กันส่งซ้ำ) · พังตรงไหนต้องไม่กระทบ reply ปกติ"""
import asyncio
import datetime as dt
import time

from _lib import supa

TABLE = "pending_notices"
MAX_REPLY = 5            # LINE รับสูงสุด 5 ข้อความต่อ reply
EXPIRE_DAYS = 30         # เก่ากว่านี้ไม่ส่งแล้ว
STALE_CLAIM_SEC = 300    # จองค้าง (ฟังก์ชันถูกตัดกลางคัน) เกินนี้ให้หยิบใหม่ได้

_bound: dict[str, str] = {}      # reply token -> userId (เฉพาะ 1:1) ที่ยังไม่ถูกใช้
_off_until = 0.0                 # อ่านตารางไม่ได้ (เช่นยังไม่รัน migration 0026) พักไว้ ไม่ถ่วงทุก reply


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def bind_token(token: str | None, uid: str | None) -> None:
    if token and uid:
        _bound[token] = uid
        while len(_bound) > 1000:
            _bound.pop(next(iter(_bound)))


def bind(events: list) -> None:
    for e in events:
        src = e.get("source") or {}
        if src.get("type") == "user":      # ห้ามผูก token ของกลุ่ม/ห้อง ข้อมูลส่วนตัวจะหลุด
            bind_token(e.get("replyToken"), src.get("userId"))


async def queue(uid: str, key: str, kind: str, message: dict, actor: str = "system") -> str:
    """-> queued | same (เรื่องนี้ผลเดิมรอส่ง/ส่งแล้ว) | unavailable"""
    global _off_until
    try:
        last = await supa.select(TABLE, params={
            "select": "kind,message,status", "dedupe_key": f"eq.{key}", "order": "id.desc", "limit": "1"})
        if last and last[0]["status"] != "cancelled" and last[0]["kind"] == kind and last[0]["message"] == message:
            return "same"
        await cancel(key)
        await supa.insert(TABLE, {"line_user_id": uid, "dedupe_key": key, "kind": kind,
                                  "message": message, "created_by": actor})
        _off_until = 0.0
        return "queued"
    except Exception as ex:  # noqa: BLE001
        print("notice queue error:", repr(ex)[:160])
        return "unavailable"


async def cancel(key: str) -> None:
    """ยกเลิกรายการที่ยังไม่ส่งของเรื่องนี้"""
    try:
        await supa.update(TABLE, {"status": "cancelled"}, {"dedupe_key": f"eq.{key}", "status": "eq.pending"})
    except Exception as ex:  # noqa: BLE001
        print("notice cancel error:", repr(ex)[:160])


async def latest_by_key(keys: list[str]) -> dict[str, dict]:
    if not keys:
        return {}
    try:
        rows = await supa.select(TABLE, params={
            "select": "dedupe_key,status,sent_at,created_at",
            "dedupe_key": f"in.({','.join(keys)})", "order": "id.asc", "limit": "1000"})
    except Exception as ex:  # noqa: BLE001
        print("notice list error:", repr(ex)[:160])
        return {}
    return {r["dedupe_key"]: r for r in rows}     # ตัวหลังสุดชนะ


async def _open_rows(uid: str, limit: int) -> list:
    global _off_until
    if _off_until > time.time() or limit <= 0:
        return []
    stale = (_now() - dt.timedelta(seconds=STALE_CLAIM_SEC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    oldest = (_now() - dt.timedelta(days=EXPIRE_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        return await supa.select(TABLE, params={
            "select": "id,message,status,claimed_at", "line_user_id": f"eq.{uid}",
            "or": f"(status.eq.pending,and(status.eq.sending,claimed_at.lt.{stale}))",
            "created_at": f"gte.{oldest}", "order": "created_at.asc", "limit": str(limit)})
    except Exception as ex:  # noqa: BLE001
        print("notice read error:", repr(ex)[:160])
        _off_until = time.time() + 300
        return []


async def _claim(uid: str, room: int) -> list:
    won = []
    for r in await _open_rows(uid, room):
        cond = {"id": f"eq.{r['id']}", "status": f"eq.{r['status']}"}
        if r["status"] == "sending":
            cond["claimed_at"] = f"eq.{r['claimed_at']}"
        try:
            # PATCH แบบมีเงื่อนไข: ใครเปลี่ยนสถานะได้ก่อนเป็นคนส่ง คนอื่นได้แถวว่าง
            if await supa.update(TABLE, {"status": "sending", "claimed_at": _now().isoformat()}, cond):
                won.append(r)
        except Exception as ex:  # noqa: BLE001
            print("notice claim error:", repr(ex)[:160])
    return won


async def _mark(rows: list, patch: dict) -> None:
    ids = ",".join(str(r["id"]) for r in rows)
    for _ in range(2):
        try:
            await supa.update(TABLE, patch, {"id": f"in.({ids})", "status": "eq.sending"})
            return
        except Exception as ex:  # noqa: BLE001
            print("notice mark error:", repr(ex)[:160])


async def reply_with_notices(token: str, messages: list, send) -> tuple[int, str]:
    """send(token, messages) คือการเรียก reply จริง · ข้อความรอส่งอยู่ข้างหน้า
    เพื่อให้ quick reply ของคำตอบหลัก (ซึ่ง LINE แสดงเฉพาะข้อความสุดท้าย) ยังอยู่"""
    uid = _bound.get(token)
    rows = []
    if uid:
        try:
            rows = await asyncio.wait_for(_claim(uid, MAX_REPLY - len(messages)), timeout=3)
        except Exception as ex:  # noqa: BLE001
            print("notice claim timeout:", repr(ex)[:160])
    if not rows:
        if not messages:
            return 0, "no notice"
        code, text = await send(token, messages)
        if code == 200:
            _bound.pop(token, None)
        return code, text

    code, text = await send(token, [r["message"] for r in rows] + messages)
    if code == 200:
        _bound.pop(token, None)
        await _mark(rows, {"status": "sent", "sent_at": _now().isoformat()})
        try:
            await supa.insert("messages", [{
                "line_user_id": uid, "direction": "out", "by": "notice", "msg_type": r["message"].get("type"),
                "text": r["message"].get("text") or r["message"].get("altText"), "payload": r["message"]}
                for r in rows])
        except Exception as ex:  # noqa: BLE001
            print("notice log error:", repr(ex)[:160])
        return code, text
    await _mark(rows, {"status": "pending", "claimed_at": None})
    if code == 400 and messages:      # ข้อความรอส่งอาจทำให้ทั้งชุดไม่ผ่าน -> ส่งคำตอบหลักอย่างเดียว
        code, text = await send(token, messages)
        if code == 200:
            _bound.pop(token, None)
    return code, text


async def flush(events: list, reply) -> int:
    """หลังตัวตอบอื่นทำงานครบ: event 1:1 ที่ reply token ยังว่าง ใช้ส่งข้อความรอส่ง
    ข้ามรูป/ไฟล์ (คิวตรวจสลิปจะใช้ token เอง) และข้ามคนที่แอดมินคุยเอง (เก็บ token ไว้ให้ Inbox)"""
    sent = 0
    for e in events:
        tok = e.get("replyToken")
        uid = _bound.get(tok) if tok else None
        if not uid or (e.get("message") or {}).get("type") in ("image", "file"):
            continue
        if not await _open_rows(uid, 1):
            continue
        try:
            u = await supa.select("line_users", params={
                "select": "auto_reply_paused", "line_user_id": f"eq.{uid}", "limit": "1"})
        except Exception:  # noqa: BLE001
            u = []
        if u and u[0].get("auto_reply_paused"):
            continue
        code, _ = await reply(tok, [])
        sent += code == 200
    return sent
