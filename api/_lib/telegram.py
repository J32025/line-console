"""แจ้งเตือนแอดมินผ่าน Telegram Bot API"""
import httpx

from .config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_IDS

_MAX = 4096


def configured() -> bool:
    return bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_IDS)


async def send(text: str) -> tuple[int, list[str]]:
    """ส่งข้อความธรรมดาหาทุก chat -> (จำนวนที่สำเร็จ, ข้อผิดพลาด) · ไม่ raise
    ข้อผิดพลาดต้องไม่มี URL เพราะ URL มี bot token อยู่"""
    if not configured():
        return 0, ["ยังไม่ได้ตั้ง TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID"]
    sent, errors = 0, []
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            for chat in TELEGRAM_CHAT_IDS:
                try:
                    r = await c.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                                     json={"chat_id": chat, "text": text[:_MAX],
                                           "disable_web_page_preview": True})
                    if r.status_code == 200:
                        sent += 1
                    else:
                        errors.append(f"HTTP {r.status_code} {r.text[:150]}")
                except Exception as e:  # noqa: BLE001
                    errors.append(type(e).__name__)
    except Exception as e:  # noqa: BLE001
        errors.append(type(e).__name__)
    if errors:
        print("telegram send error:", errors[:3])
    return sent, errors
