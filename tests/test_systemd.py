import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

# config.py is not in git; the tests never open a database connection.
sys.modules["config"] = types.SimpleNamespace(
    DB_HOST="", DB_PORT=0, DB_USER="", DB_PASSWORD="", DB_NAME=""
)
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import systemd  # noqa: E402

START = [("start", systemd.CHECK_TIMER), ("start", "--no-block", systemd.CHECK_SERVICE)]
STOP = [("stop", systemd.CHECK_TIMER)]


class UpdateTimerTest(unittest.TestCase):
    def update(self, items, check_now=False, enabled=True, price_watch=None):
        """Returns the systemctl calls made after the is-enabled query."""
        calls = []

        def systemctl(*args):
            calls.append(args)
            return 0 if enabled else 1

        with (patch.object(systemd, "get_active_items", lambda: items),
              patch.object(systemd, "get_price_watch", lambda: price_watch),
              patch.object(systemd, "_systemctl", systemctl)):
            systemd.update_timer(check_now)
        return calls[1:]

    def test_timer_follows_the_list(self):
        self.assertEqual(self.update([{}], check_now=True), START)
        self.assertEqual(self.update([{}]), [])  # others still active: leave it running
        self.assertEqual(self.update([]), STOP)
        self.assertEqual(self.update([], check_now=True), STOP)

    def test_price_watch_keeps_the_timer_running(self):
        self.assertEqual(self.update([], price_watch={"url": "x"}), [])
        self.assertEqual(self.update([], check_now=True, price_watch={"url": "x"}), START)

    def test_disabled_service_stays_off(self):
        self.assertEqual(self.update([{}], check_now=True, enabled=False), [])


if __name__ == "__main__":
    unittest.main()
