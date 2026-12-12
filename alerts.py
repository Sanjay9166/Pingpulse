"""Alert delivery. Configure with environment variables:

TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID   -> Telegram message
ALERT_WEBHOOK_URL                       -> JSON POST (works with Slack/Discord-style webhooks)

With nothing configured, alerts are only written to the log.
"""
import logging
import os

import requests

log = logging.getLogger("pingpulse.alerts")


def notify(message: str) -> None:
    log.warning("ALERT: %s", message)

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if token and chat_id:
        try:
            requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": message},
                timeout=10,
            )
        except requests.RequestException as exc:
            log.error("Telegram alert failed: %s", exc)

    webhook = os.environ.get("ALERT_WEBHOOK_URL")
    if webhook:
        try:
            requests.post(webhook, json={"text": message}, timeout=10)
        except requests.RequestException as exc:
            log.error("Webhook alert failed: %s", exc)
