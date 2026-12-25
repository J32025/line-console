"""LINE Messaging API client"""
import asyncio

import httpx

from .config import LINE_API, LINE_DATA_API, LINE_CHANNEL_ACCESS_TOKEN


def _auth() -> dict:
    if not LINE_CHANNEL_ACCESS_TOKEN:
        raise RuntimeError("ยังไม่ได้ตั้ง LINE_CHANNEL_ACCESS_TOKEN")
    return {"Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}"}


async def _req(method: str, path: str, *, base=LINE_API, json=None, params=None, retries=3):
    url = f"{base}{path}"
    async with httpx.AsyncClient(timeout=30) as c:
        for attempt in range(retries):
            r = await c.request(method, url, headers=_auth(), json=json, params=params)
            if r.status_code == 429:
                await asyncio.sleep(2 ** attempt)
                continue
            return r
        return r


# ---------- bot / quota / insight ----------
async def bot_info():
    r = await _req("GET", "/v2/bot/info")
    r.raise_for_status()
    return r.json()


async def message_quota():
    r = await _req("GET", "/v2/bot/message/quota")
    q = r.json() if r.status_code == 200 else {}
    r2 = await _req("GET", "/v2/bot/message/quota/consumption")
    used = r2.json().get("totalUsage") if r2.status_code == 200 else None
    return {"quota": q, "totalUsage": used}

async def insight_followers(date: str):
    r = await _req("GET", "/v2/bot/insight/followers", params={"date": date})
    return r.json()

async def insight_demographic():
    r = await _req("GET", "/v2/bot/insight/demographic")
    return r.json()

async def insight_message_delivery(date: str):
    r = await _req("GET", "/v2/bot/insight/message/delivery", params={"date": date})
    return r.json()


# ---------- profile / followers ----------
async def get_message_content(message_id: str):
    """ดาวน์โหลดไฟล์รูป/วิดีโอที่ user ส่งมา (คืน bytes, content_type)"""
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{LINE_DATA_API}/v2/bot/message/{message_id}/content", headers=_auth())
        if r.status_code != 200:
            return None, None
        return r.content, r.headers.get("content-type", "image/jpeg")


async def get_profile(user_id: str):
    r = await _req("GET", f"/v2/bot/profile/{user_id}")
    if r.status_code == 200:
        return r.json()
    return None

async def fetch_profile(user_id: str) -> tuple[str, dict | None]:
    """ดึงโปรไฟล์แบบบอกสาเหตุ: ('ok', profile) · ('gone', None) = LINE ตอบ 404 (บล็อก/ไม่ใช่เพื่อน)
    · ('unknown', None) = 429/5xx/timeout ฯลฯ — ผู้เรียกต้องไม่เปลี่ยนสถานะผู้ใช้จากกรณีนี้"""
    try:
        r = await _req("GET", f"/v2/bot/profile/{user_id}", retries=2)
        if r.status_code == 200:
            return "ok", r.json()
        if r.status_code == 404:
            return "gone", None
    except Exception:
        pass
    return "unknown", None


async def is_friend(user_id: str):
    """เป็นเพื่อนกับบัญชีนี้อยู่ไหม — เช็คกับ LINE ตรง ๆ (ไม่พึ่งค่าใน DB ที่อาจคลาดเคลื่อนจาก import/webhook ตกหล่น)
    True = เป็นเพื่อน (ดึงโปรไฟล์ได้) · False = ไม่ได้เป็นเพื่อน/บล็อกอยู่ (LINE ตอบ 404)
    None = ไม่แน่ใจ (timeout/5xx/429) — ผู้เรียกต้องไม่ถือว่า 'ไม่ใช่เพื่อน' (อย่าบล็อกคนเพราะระบบเราเอง/LINE มีปัญหา)"""
    try:
        r = await _req("GET", f"/v2/bot/profile/{user_id}", retries=2)
    except Exception:
        return None
    if r.status_code == 200:
        return True
    if r.status_code == 404:
        return False
    return None


async def followers_ids(limit=1000, start=None):
    params = {"limit": limit}
    if start:
        params["start"] = start
    r = await _req("GET", "/v2/bot/followers/ids", params=params)
    r.raise_for_status()
    return r.json()


# ---------- rich menu ----------
async def richmenu_list():
    r = await _req("GET", "/v2/bot/richmenu/list")
    r.raise_for_status()
    return r.json().get("richmenus", [])

async def richmenu_get(rid: str):
    r = await _req("GET", f"/v2/bot/richmenu/{rid}")
    return r.json() if r.status_code == 200 else None

async def richmenu_create(payload: dict):
    r = await _req("POST", "/v2/bot/richmenu", json=payload)
    r.raise_for_status()
    return r.json()

async def richmenu_delete(rid: str):
    r = await _req("DELETE", f"/v2/bot/richmenu/{rid}")
    return r.status_code == 200

async def richmenu_upload_image(rid: str, content: bytes, content_type: str):
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(
            f"{LINE_DATA_API}/v2/bot/richmenu/{rid}/content",
            headers={**_auth(), "Content-Type": content_type},
            content=content,
        )
    return r.status_code == 200, r.text

async def richmenu_get_default():
    r = await _req("GET", "/v2/bot/user/all/richmenu")
    return r.json().get("richMenuId") if r.status_code == 200 else None

async def richmenu_set_default(rid: str):
    r = await _req("POST", f"/v2/bot/user/all/richmenu/{rid}")
    return r.status_code == 200, r.text

async def richmenu_clear_default():
    r = await _req("DELETE", "/v2/bot/user/all/richmenu")
    return r.status_code == 200

async def user_richmenu_get(user_id: str):
    r = await _req("GET", f"/v2/bot/user/{user_id}/richmenu")
    if r.status_code == 200:
        return r.json().get("richMenuId", "")
    if r.status_code == 404:
        return None
    r.raise_for_status()

async def user_richmenu_link(user_id: str, rid: str):
    r = await _req("POST", f"/v2/bot/user/{user_id}/richmenu/{rid}")
    return r.status_code == 200, r.status_code

async def user_richmenu_unlink(user_id: str):
    r = await _req("DELETE", f"/v2/bot/user/{user_id}/richmenu")
    return r.status_code == 200

async def richmenu_bulk_link(user_ids: list[str], rid: str):
    r = await _req("POST", "/v2/bot/richmenu/bulk/link",
                   json={"richMenuId": rid, "userIds": user_ids})
    return r.status_code == 202, r.text

async def richmenu_bulk_unlink(user_ids: list[str]):
    r = await _req("POST", "/v2/bot/richmenu/bulk/unlink", json={"userIds": user_ids})
    return r.status_code == 202, r.text

# rich menu alias
async def richmenu_alias_list():
    r = await _req("GET", "/v2/bot/richmenu/alias/list")
    return r.json().get("aliases", []) if r.status_code == 200 else []

async def richmenu_alias_create(alias_id: str, rid: str):
    r = await _req("POST", "/v2/bot/richmenu/alias",
                   json={"richMenuAliasId": alias_id, "richMenuId": rid})
    return r.status_code == 200, r.text

async def richmenu_alias_delete(alias_id: str):
    r = await _req("DELETE", f"/v2/bot/richmenu/alias/{alias_id}")
    return r.status_code == 200


# ---------- messaging ----------
async def start_loading(user_id: str, seconds: int = 20):
    """แสดงจุดกระพริบ (กำลังพิมพ์…) ในแชตของ user"""
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            await c.post(f"{LINE_API}/v2/bot/chat/loading/start", headers=_auth(),
                         json={"chatId": user_id, "loadingSeconds": max(5, min(seconds, 60))})
    except Exception:
        pass


async def reply(reply_token: str, messages: list):
    # reply token หมดอายุเร็ว — ไม่ต้อง retry, timeout สั้น
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(f"{LINE_API}/v2/bot/message/reply", headers=_auth(),
                             json={"replyToken": reply_token, "messages": messages})
        return r.status_code, r.text
    except Exception as e:
        return 0, str(e)


# ---------- ส่งแบบเสียโควต้า: ยกเลิกแล้ว ----------
# ระบบนี้ส่งหา LINE ได้ทาง reply (ฟรี) เท่านั้น · แจ้งเตือนแอดมินย้ายไป Telegram (_lib/telegram.py)
# คงฟังก์ชันไว้ให้คืน 410 เพื่อให้จุดเรียกรู้ว่า "ไม่ได้ส่ง" — ห้ามใส่การเรียก LINE กลับเข้ามา
PAID_SEND_OFF = ("ยกเลิกการส่งข้อความแบบเสียโควต้าแล้ว (push/multicast/broadcast/narrowcast) "
                 "— ตอบลูกค้าได้เฉพาะ reply หลังลูกค้าทักเข้ามา")


async def push(to: str, messages: list, notification_disabled=False):
    return 410, PAID_SEND_OFF, None


async def multicast(to: list[str], messages: list, notification_disabled=False):
    return 410, PAID_SEND_OFF, None


async def broadcast(messages: list):
    return 410, PAID_SEND_OFF, None


async def narrowcast(messages: list, recipient=None, filter_=None, limit=None):
    return 410, PAID_SEND_OFF, None


async def push_manual(to: list[str], messages: list) -> dict:
    """ส่ง push/multicast จริง (เสียโควต้า) — เรียกได้จากปุ่ม "ส่งข้อความ" ที่แอดมินกดเองเท่านั้น
    ห้ามเรียกจากระบบอัตโนมัติ/cron/webhook (push อื่น ๆ ทั้งหมดยังปิดอยู่ ดู push() ด้านบน)
    แบ่งชุดละ 500 · ใช้ retry key เดียวกันตอนลองซ้ำ LINE จึงไม่ส่งซ้ำ · คืน {sent, failed, errors}
    sent = จำนวนคนที่คำสั่งสำเร็จ (LINE ข้ามคนที่บล็อกเองและไม่คิดโควต้าให้คนนั้น)"""
    import uuid
    out = {"sent": 0, "failed": 0, "errors": []}
    for i in range(0, len(to), 500):
        chunk = to[i:i + 500]
        key = str(uuid.uuid4())
        path, body = (("/v2/bot/message/push", {"to": chunk[0], "messages": messages}) if len(chunk) == 1
                      else ("/v2/bot/message/multicast", {"to": chunk, "messages": messages}))
        code, text = 0, ""
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=30) as c:
                    r = await c.post(f"{LINE_API}{path}", headers={**_auth(), "X-Line-Retry-Key": key}, json=body)
                code, text = r.status_code, r.text[:200]
            except Exception as e:  # noqa: BLE001
                code, text = 0, repr(e)[:200]
            if code in (200, 409) or (code != 0 and code < 500 and code != 429):
                break
            await asyncio.sleep(2 ** attempt)
        if code in (200, 409):     # 409 = retry key ซ้ำ แปลว่าชุดนี้ส่งสำเร็จไปแล้ว
            out["sent"] += len(chunk)
        else:
            out["failed"] += len(chunk)
            if len(out["errors"]) < 5:
                out["errors"].append({"code": code, "detail": text, "first_user": chunk[0][:8]})
    return out


async def validate_messages(messages: list):
    r = await _req("POST", "/v2/bot/message/validate/push", json={"messages": messages})
    return r.status_code == 200, r.text
