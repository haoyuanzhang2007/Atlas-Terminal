"""Outbound delivery is opt-in. The deployed worker uses Preview; tests inject transports."""

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256

import httpx

from .language import tr
from .events import Batch, import_batch
from .market import SYMBOLS, now
from .telegram_topics import event_topic


class FloodWait(Exception):
    def __init__(self, seconds):
        self.seconds = seconds


class ReceiptUnknown(Exception):
    pass


class DeliveryRejected(Exception):
    pass


class TelegramSender:
    def __init__(self, token, chat_id, client, *, topics=None):
        if not token or not chat_id:
            raise ValueError("Telegram destination required")
        self._endpoint = "https://api.telegram.org/bot" + token + "/sendMessage"
        self.destination_ref = (
            "telegram:" + sha256(str(chat_id).encode()).hexdigest()[:16]
        )
        self._chat = chat_id
        self._client = client
        self._topics = topics or {}

    def updates(self, offset):
        response = self._client.post(
            self._endpoint.removesuffix("sendMessage") + "getUpdates",
            json={
                "offset": offset,
                "limit": 25,
                "timeout": 0,
                "allowed_updates": ["message", "callback_query"],
            },
            timeout=8,
        )
        response.raise_for_status()
        reply = response.json()
        if reply.get("ok") is not True or not isinstance(reply.get("result"), list):
            raise DeliveryRejected()
        return reply["result"]

    def matches_chat(self, chat):
        return str(chat.get("id", "")) == str(self._chat)

    def send(self, event):
        return self.send_text(
            event["severity"]
            + " · "
            + event["symbol"]
            + " · "
            + event["detail"]
            + "\n"
            + event["id"],
            topic=event_topic(event),
        )

    def topic_for_thread(self, thread):
        return next(
            (key for key, value in self._topics.items() if value == thread), None
        )

    @staticmethod
    def text_payload(text, entities):
        payload = {"text": text}
        if entities is not None:
            payload.update(entities=entities, link_preview_options={"is_disabled": True})
        return payload

    def edit_event(self, message_id, text, symbols, topic="x", *, entities=None, markup=None):
        payload = {
            "chat_id": self._chat,
            "message_id": message_id,
            **self.text_payload(text, entities),
            "reply_markup": markup or self.button_markup(symbols),
        }
        reply = self.call("editMessageText", payload)
        if reply is not True and self.receipt(reply, self._topics[topic]) != message_id:
            raise ReceiptUnknown()

    def album(self, thread, message_id, media, files):
        result = self.call(
            "sendMediaGroup",
            {
                "chat_id": self._chat,
                "message_thread_id": str(thread),
                "reply_parameters": json.dumps({"message_id": message_id}),
                "media": json.dumps(media, ensure_ascii=False),
            },
            files,
        )
        if not isinstance(result, list) or len(result) != len(media):
            raise ReceiptUnknown()
        return [self.receipt(item, thread) for item in result]

    def button_markup(self, symbols):
        buttons = [
            {"text": tr("查看 ", "View ") + s.removesuffix("USDT") + tr(" K线", " chart"), "callback_data": "bars:" + s}
            for s in symbols
            if s in SYMBOLS
        ]
        rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
        if rows:
            rows.append([{"text": tr("添加关注合约", "Watch a contract"), "callback_data": "watch:pick"}])
        return {"inline_keyboard": rows}

    def send_photo(self, image, caption, *, topic,entities=None):
        payload={"chat_id":self._chat,"caption":caption}
        if entities:
            payload["caption_entities"]=json.dumps(entities,ensure_ascii=False)
        return self.send_to_topic(
            "sendPhoto",
            topic,
            payload,
            {"photo": ("1m.png", image, "image/png")},
        )

    def send_pdf(self, pdf, filename, caption, topic, *, sources=()):
        payload = {"chat_id": self._chat, "caption": caption}
        if topic == "digest":
            from .telegram_format import digest_entities

            payload["caption_entities"] = json.dumps(digest_entities(caption,sources))
        return self.send_to_topic(
            "sendDocument",
            topic,
            payload,
            {"document": (filename, pdf, "application/pdf")},
        )

    def send_text_document(self, text, *, caption, filename, topic, symbols):
        payload = {"chat_id": self._chat, "caption": caption}
        markup = self.button_markup(symbols)
        if markup["inline_keyboard"]:
            payload["reply_markup"] = json.dumps(markup, ensure_ascii=False)
        return self.send_to_topic(
            "sendDocument", topic, payload,
            {"document": (filename, text.encode("utf-8"), "text/plain")},
        )

    def send_text(self, text, *, topic=None, symbols=(), reply_to=None, markup=None, entities=None):
        payload = {"chat_id": self._chat, **self.text_payload(text, entities)}
        if symbols:
            markup = self.button_markup(symbols)
        if markup and markup["inline_keyboard"]:
            payload["reply_markup"] = markup
        if reply_to is not None:
            payload["reply_parameters"] = {"message_id": reply_to}
        return self.send_to_topic("sendMessage", topic, payload)

    def send_to_topic(self, method, topic, payload, files=None):
        # Telegram delivers messages without a topic ID to the forum’s General topic.
        if self._topics and topic != "general":
            if topic not in self._topics:
                raise DeliveryRejected("未知的话题分类")
            payload["message_thread_id"] = self._topics[topic]
        result = self.call(method, payload, files)
        if topic == "general" and (
            not isinstance(result, dict)
            or not self.matches_chat(result.get("chat") or {})
            or result.get("message_thread_id") not in (None, 1)
        ):
            raise ReceiptUnknown()
        return self.receipt(result, payload.get("message_thread_id"))

    def call(self, method, payload, files=None):
        endpoint = self._endpoint.removesuffix("sendMessage") + method
        if files:
            response = self._client.post(
                endpoint, data=payload, files=files, timeout=25
            )
        else:
            response = self._client.post(endpoint, json=payload, timeout=8)
        # Error messages and logs must not include the Bot URL.
        try:
            reply = response.json()
        except ValueError:
            reply = {}
        if not isinstance(reply, dict):
            reply = {}
        if response.status_code == 429 or reply.get("error_code") == 429:
            seconds = (reply.get("parameters") or {}).get(
                "retry_after", response.headers.get("Retry-After", "60")
            )
            raise FloodWait(max(1, int(seconds)) if str(seconds).isdigit() else 60)
        if response.status_code >= 500:
            raise ReceiptUnknown()
        if (
            method == "editMessageText"
            and "message is not modified" in str(reply.get("description", "")).lower()
        ):
            return True
        if 400 <= response.status_code < 500 or reply.get("ok") is False:
            raise DeliveryRejected()
        if (
            response.status_code != 200
            or reply.get("ok") is not True
            or "result" not in reply
        ):
            raise ReceiptUnknown()
        return reply["result"]

    def receipt(self, result, thread_id):
        mid = result.get("message_id") if isinstance(result, dict) else None
        if type(mid) is not int or mid <= 0:
            raise ReceiptUnknown()
        if thread_id is not None and (
            not self.matches_chat(result.get("chat") or {})
            or result.get("message_thread_id") != thread_id
        ):
            raise ReceiptUnknown()
        return mid


@dataclass(frozen=True)
class TimelinePage:
    records: list[dict]
    cursor: str


async def sync_account(db, handle, provider, *, enabled=False, max_records=10):
    """Reserve a UTC budget before fetching. Failed requests consume their reservation."""
    if not enabled:
        return "not_configured"
    today = datetime.now(timezone.utc).date()
    with db.transaction():
        a = db.execute(
            "SELECT daily_budget FROM tracked_accounts WHERE handle=%s FOR UPDATE",
            (handle,),
        ).fetchone()
        if not a:
            return "not_configured"
        s = db.execute(
            "SELECT * FROM social_usage WHERE handle=%s AND day=%s", (handle, today)
        ).fetchone()
        if s and s["retry_after"] > now():
            return "limited"
        available = (
            max_records
            if a["daily_budget"] is None
            else a["daily_budget"] - (s["reserved"] if s else 0)
        )
        take = min(max_records, available)
        if take <= 0:
            return "budget_exhausted"
        db.execute(
            """INSERT INTO social_usage VALUES(%s,%s,%s,0,NULL) ON CONFLICT(handle,day)
            DO UPDATE SET reserved=social_usage.reserved+excluded.reserved""",
            (handle, today, take),
        )
        cursor = db.execute(
            "SELECT cursor_value FROM source_cursors WHERE source=%s", ("X/" + handle,)
        ).fetchone()
    try:
        page = await provider.fetch(
            handle, cursor["cursor_value"] if cursor else None, take
        )
        if len(page.records) > take:
            raise ValueError("provider exceeded reservation")
        with db.transaction():
            import_batch(
                db, "X", Batch(page.records, page.cursor), cursor_key="X/" + handle
            )
        return "healthy"
    except Exception as exc:
        delay = 60
        if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
            header = exc.response.headers.get("retry-after", "60")
            delay = int(header) if header.isdigit() else 60
        with db.transaction():
            db.execute(
                "UPDATE social_usage SET retry_after=%s,error=%s WHERE handle=%s AND day=%s",
                (now() + max(1, delay) * 1000, type(exc).__name__, handle, today),
            )
        return "degraded"
