"""
LINE Messaging API でメッセージを送信
"""
import logging
import requests

logger = logging.getLogger(__name__)

LINE_API_URL = "https://api.line.me/v2/bot/message/push"


def send_message(channel_access_token: str, user_id: str, text: str) -> bool:
    """
    LINE にテキストメッセージを送信する。
    Returns True on success.
    """
    if not channel_access_token or not user_id:
        logger.warning("LINE_CHANNEL_ACCESS_TOKEN または LINE_USER_ID が未設定です")
        return False

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {channel_access_token}",
    }
    payload = {
        "to": user_id,
        "messages": [{"type": "text", "text": text}],
    }

    try:
        resp = requests.post(LINE_API_URL, json=payload, headers=headers, timeout=10)
        resp.raise_for_status()
        logger.info("LINE送信完了")
        return True
    except Exception as e:
        logger.error(f"LINE送信失敗: {e}")
        return False
