"""Notification channels. Only Telegram for now; add others behind `Notifier`."""

from __future__ import annotations

from typing import Protocol

import requests

from .config import Config

TELEGRAM_LIMIT = 4000  # the API allows 4096 characters per message


class NotifyError(RuntimeError):
    """Delivery failed. The message never contains the bot token."""


class Notifier(Protocol):
    def send(self, text: str) -> None:
        """Deliver `text` (Telegram HTML) or raise NotifyError."""


def split_message(text: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    """Split at line breaks so a long report becomes several messages."""
    chunks: list[str] = []
    current = ""
    for line in text.split("\n"):
        while len(line) > limit:  # a single absurdly long line
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


class TelegramNotifier:
    def __init__(self, cfg: Config, session: requests.Session | None = None):
        self._url = f"{cfg.telegram_api_url}/bot{cfg.telegram_token}/sendMessage"
        self._chat_id = cfg.telegram_chat_id
        self._session = session or requests.Session()

    def send(self, text: str) -> None:
        for chunk in split_message(text):
            self._post(chunk)

    def _post(self, text: str) -> None:
        try:
            response = self._session.post(
                self._url,
                json={
                    "chat_id": self._chat_id,
                    "text": text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
                timeout=15,
            )
        except requests.RequestException as exc:
            # Do not chain the original error: its text contains the URL,
            # and the URL contains the bot token.
            raise NotifyError(f"Telegram request failed ({type(exc).__name__})") from None
        if response.status_code != 200:
            try:
                reason = response.json().get("description", "")
            except ValueError:
                reason = ""
            raise NotifyError(f"Telegram answered HTTP {response.status_code}: {reason}".rstrip(": "))
