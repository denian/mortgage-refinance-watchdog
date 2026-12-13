"""Phone alerts through Home Assistant, used when the weekly check can't do its job.

POSTs {"title", "message"} to HA_WEBHOOK_URL from .env.
Does nothing if the URL isn't set. Never raises: a failed alert must not hide the original error.
"""
import logging
import time

import requests

log = logging.getLogger(__name__)
_ATTEMPTS = 3
_RETRY_SECONDS = 10


def send_alert(webhook_url: str, title: str, message: str) -> bool:
    if not webhook_url:
        log.info("No HA_WEBHOOK_URL in .env; skipping phone alert.")
        return False
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            resp = requests.post(webhook_url, json={"title": title, "message": message}, timeout=10)
            resp.raise_for_status()
            log.info("Phone alert sent.")
            return True
        except Exception as exc:
            log.warning("Phone alert attempt %d failed: %s", attempt, type(exc).__name__)
            if attempt < _ATTEMPTS:
                time.sleep(_RETRY_SECONDS)
    return False
