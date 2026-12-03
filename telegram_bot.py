"""
Telegram notifications for Steady Pomodoro.

Sends asynchronous messages via the official Telegram Bot API using Python's
built-in urllib so Anki's UI never freezes and no external packages are needed.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from aqt import mw

API_BASE = "https://api.telegram.org/bot"
TIMEOUT = 10


def _call_api(token: str, method: str, params: dict | None = None) -> tuple[bool, dict | str]:
    token = (token or "").strip()
    if not token:
        return False, "Bot token is empty."
    url = f"{API_BASE}{token}/{method}"
    data = None
    headers = {}
    if params:
        data = json.dumps(params).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            payload = json.loads(raw)
            if payload.get("ok"):
                return True, payload
            return False, payload.get("description") or "Telegram API error."
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8", errors="replace"))
            desc = body.get("description")
            if desc:
                return False, desc
        except Exception:
            pass
        return False, f"HTTP {e.code}: {e.reason}"
    except Exception as e:
        return False, str(e)


def send_message_sync(token: str, chat_id: str, text: str) -> tuple[bool, str]:
    token = (token or "").strip()
    chat_id = str(chat_id or "").strip()
    text = (text or "").strip()
    if not token:
        return False, "Missing bot token."
    if not chat_id:
        return False, "Missing Chat ID."
    if not text:
        return False, "Message is empty."
    ok, res = _call_api(token, "sendMessage", {"chat_id": chat_id, "text": text})
    if ok:
        return True, "Message sent!"
    return False, str(res)


def send_message_async(
    token: str,
    chat_id: str,
    text: str,
    on_done: Callable[[bool, str], None] | None = None,
) -> None:
    def worker() -> None:
        ok, msg = send_message_sync(token, chat_id, text)
        if on_done is not None and mw is not None:
            mw.taskman.run_on_main(lambda: on_done(ok, msg))

    threading.Thread(target=worker, daemon=True).start()


def detect_chat_id_async(
    token: str,
    on_done: Callable[[bool, str, str], None],
) -> None:
    """Calls getUpdates and returns (ok, chat_id, info_or_error) on the main thread."""

    def worker() -> None:
        ok, res = _call_api(token, "getUpdates", {"limit": 20, "timeout": 0})
        if not ok or not isinstance(res, dict):
            err = str(res)
            mw.taskman.run_on_main(lambda: on_done(False, "", err))
            return
        results = res.get("result") or []
        for item in reversed(results):
            msg = (
                item.get("message")
                or item.get("edited_message")
                or item.get("channel_post")
                or item.get("my_chat_member")
                or {}
            )
            chat = msg.get("chat") or {}
            cid = chat.get("id")
            if cid is not None:
                name = (
                    chat.get("first_name")
                    or chat.get("title")
                    or chat.get("username")
                    or "chat"
                )
                mw.taskman.run_on_main(lambda: on_done(True, str(cid), f"Detected {name} ({cid})"))
                return
        mw.taskman.run_on_main(
            lambda: on_done(
                False,
                "",
                "No messages found yet. Open Telegram, send /start to your bot, then click Detect again.",
            )
        )

    threading.Thread(target=worker, daemon=True).start()


def format_message(template: str, context: dict) -> str:
    text = (template or "").strip()
    if not text:
        return ""
    for key, val in context.items():
        text = text.replace("{" + key + "}", str(val))
    return text
