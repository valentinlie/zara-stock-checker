"""Web Push: tells the subscribed browsers when an item is back in stock."""

import json
import logging

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid
from py_vapid.utils import b64urlencode
from pywebpush import webpush

import db
from config import ORIGIN

log = logging.getLogger(__name__)


def public_key() -> str:
    """The key a browser needs to subscribe."""
    key = Vapid.from_string(db.get_config()["vapid_private_key"]).public_key
    return b64urlencode(key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))


def send(subscription: dict, message: str, url: str) -> None:
    """Send to one browser. Raises if the push service does not accept it."""
    webpush(
        subscription,
        json.dumps({"message": message, "url": url}),
        vapid_private_key=db.get_config()["vapid_private_key"],
        vapid_claims={"sub": ORIGIN},
        timeout=30,
        ttl=24 * 3600,  # the default of 0 drops the message if the phone is offline
        headers={"Urgency": "high"},  # deliver while the phone is dozing
    )


def send_all(message: str, url: str) -> None:
    """Send to every browser. Raises only if none got it, so a retry sends no duplicates."""
    delivered, error = 0, None
    for subscription in db.get_push_subscriptions():
        try:
            send(subscription, message, url)
            delivered += 1
        except Exception as e:
            response = getattr(e, "response", None)
            if response is not None and response.status_code in (404, 410):
                log.info("Removing expired push subscription")
                db.delete_push_subscription(subscription["endpoint"])
            else:
                log.warning("Push failed: %s", e)
                error = e
    if error and not delivered:
        raise error
    if not delivered:
        log.warning("No device has notifications enabled, nothing was pushed")
