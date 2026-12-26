import asyncio
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from pywebpush import WebPushException

# config.py is not in git; the tests never open a database connection.
sys.modules["config"] = types.SimpleNamespace(
    DB_HOST="", DB_PORT=0, DB_USER="", DB_PASSWORD="", DB_NAME="", ORIGIN="https://zara.example.de"
)
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import checker  # noqa: E402
import push  # noqa: E402


def make_item(item_id=1, size="M", color=None):
    return {"id": item_id, "url": f"https://www.zara.com/de/de/x-p{item_id}.html",
            "size_to_check": size, "color": color,
            "in_stock": False, "in_stock_since": None, "last_status": None}


def product(**availability_by_color):
    return httpx.Response(200, json={"product": {"name": "Pulli", "detail": {"colors": [
        {"name": color, "sizes": [{"name": "M", "availability": availability}]}
        for color, availability in availability_by_color.items()
    ]}}})


class CheckerTest(unittest.TestCase):
    def poll(self, items, respond, notify_error=None):
        """Run one pass; returns the messages that were sent."""
        by_id = {i["id"]: i for i in items}

        def save(item_id, name, in_stock, status):
            by_id[item_id].update(in_stock=in_stock, last_status=status)

        def save_error(item_id, error):
            by_id[item_id].update(last_status=error)

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with (patch.object(checker, "get_active_items", lambda: items),
              patch.object(checker, "update_item_status", save),
              patch.object(checker, "set_item_error", save_error),
              patch.object(checker, "notify", side_effect=notify_error) as notify,
              patch.object(checker.httpx, "AsyncClient", lambda **_: client),
              patch.object(checker.asyncio, "sleep", AsyncMock())):
            asyncio.run(checker.run_once())
        return [call.args[0] for call in notify.call_args_list]

    def test_failed_check_is_not_a_stock_change(self):
        item = make_item()
        self.assertEqual(len(self.poll([item], lambda _: product(Rot="in_stock"))), 1)
        self.assertEqual(self.poll([item], lambda _: httpx.Response(503)), [])
        self.assertEqual(item["last_status"], "error: HTTP 503")
        self.assertEqual(self.poll([item], lambda _: product(Rot="in_stock")), [])
        self.poll([item], lambda _: httpx.Response(503))
        [message] = self.poll([item], lambda _: product(Rot="out_of_stock"))
        self.assertIn("ausverkauft", message)

    def test_dead_link_does_not_stop_later_items(self):
        dead, alive = make_item(1), make_item(2)
        self.poll([dead, alive], lambda request: httpx.Response(410) if "p1.html" in str(request.url)
                  else product(Rot="in_stock"))
        self.assertEqual(dead["last_status"], "error: HTTP 410")
        self.assertTrue(alive["in_stock"])

    def test_color(self):
        stock = lambda _: product(Rot="out_of_stock", Blau="low_on_stock")
        self.assertEqual(self.poll([make_item(color="rot")], stock), [])
        [message] = self.poll([make_item()], stock)
        self.assertIn("Blau", message)
        self.assertNotIn("Rot", message)

    def test_typos_are_visible(self):
        size, color = make_item(1, size="MM"), make_item(2, color="Rott")
        self.poll([size, color], lambda _: product(Rot="in_stock"))
        self.assertEqual(size["last_status"], "size_not_found")
        self.assertEqual(color["last_status"], "color_not_found")

    def test_product_without_sizes(self):
        def bag(availability, *sizes):
            return lambda _: httpx.Response(200, json={"product": {"name": "Tasche", "detail": {"colors": [
                {"name": "Blau", "sizes": [{"name": s, "availability": availability} for s in sizes]}]}}})

        item = make_item(size="")
        [message] = self.poll([item], bag("in_stock", "EINHEITSGRÖSSE"))
        self.assertIn("Tasche (Blau) verfügbar", message)
        [message] = self.poll([item], bag("out_of_stock", "EINHEITSGRÖSSE"))
        self.assertIn("Tasche wieder ausverkauft", message)

        forgotten = make_item(size="")
        self.assertEqual(self.poll([forgotten], bag("in_stock", "S", "M")), [])
        self.assertEqual(forgotten["last_status"], "size_not_found")

    def test_failed_notification_is_retried(self):
        item = make_item()
        self.poll([item], lambda _: product(Rot="in_stock"), notify_error=OSError("down"))
        self.assertFalse(item["in_stock"])
        self.assertEqual(len(self.poll([item], lambda _: product(Rot="in_stock"))), 1)


class PushTest(unittest.TestCase):
    def send_all(self, **status_by_name):
        """Push to one browser per status; returns the endpoints that were removed."""
        subs = [{"endpoint": name, "keys": {}} for name in status_by_name]
        removed = []

        def webpush(subscription, *_, **__):
            status = status_by_name[subscription["endpoint"]]
            if status != 201:
                raise WebPushException("no", response=types.SimpleNamespace(status_code=status, text=""))

        with (patch.object(push.db, "get_push_subscriptions", lambda: subs),
              patch.object(push.db, "get_config", lambda: {"vapid_private_key": ""}),
              patch.object(push.db, "delete_push_subscription", removed.append),
              patch.object(push, "webpush", webpush)):
            push.send_all("Pulli verfügbar", "https://www.zara.com/x")
        return removed

    def test_only_expired_subscriptions_are_removed(self):
        self.assertEqual(self.send_all(ok=201, gone=410, down=503), ["gone"])

    def test_raises_only_if_nobody_got_it(self):
        self.send_all(gone=410)
        with self.assertRaises(WebPushException):
            self.send_all(gone=410, down=503)


if __name__ == "__main__":
    unittest.main()
