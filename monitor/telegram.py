from __future__ import annotations

import html
import os

import requests

from monitor.config import TelegramConfig

_REDACTED = "<redacted>"


class TelegramNotifier:
    def __init__(self, config: TelegramConfig) -> None:
        self.config = config
        self.bot_token = os.getenv(config.bot_token_env, "")
        self.chat_id = os.getenv(config.chat_id_env, "")

    @property
    def configured(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    def _redact(self, text: str) -> str:
        if self.bot_token:
            text = text.replace(self.bot_token, _REDACTED)
        return text

    def send(self, message: str) -> None:
        if not self.configured:
            raise RuntimeError(
                f"Telegram is not configured. Set {self.config.bot_token_env} and "
                f"{self.config.chat_id_env}."
            )

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        try:
            response = requests.post(
                url,
                json={
                    "chat_id": self.chat_id,
                    "text": message,
                    "parse_mode": "HTML",
                    "disable_notification": self.config.disable_notifications,
                },
                timeout=10,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            # Telegram embeds the bot token in the request URL, which requests echoes
            # back in its exception messages. Redact it and drop the original cause
            # (via `from None`) so the secret can never reach the logs.
            raise RuntimeError(f"Telegram request failed: {self._redact(str(exc))}") from None


def format_alert(server_name: str, title: str, detail: str, recovered: bool = False) -> str:
    icon = "RECOVERED" if recovered else "ALERT"
    safe_server = html.escape(server_name)
    safe_title = html.escape(title)
    safe_detail = html.escape(detail)
    return f"<b>{icon}: {safe_server}</b>\n{safe_title}\n<code>{safe_detail}</code>"
