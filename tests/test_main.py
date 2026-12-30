import sys
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

# config.py is not in git; the tests never open a database connection.
sys.modules["config"] = types.SimpleNamespace(
    DB_HOST="", DB_PORT=0, DB_USER="", DB_PASSWORD="", DB_NAME="", ORIGIN="https://zara.example.de",
    AUTH_ENABLED=False, REGISTRATION_TOKEN="", RP_ID="", RP_NAME="", SESSION_MAX_AGE=60, SESSION_SECRET="test",
)
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import main  # noqa: E402


class FlashTest(unittest.TestCase):
    def test_message_is_shown_once_and_not_in_the_url(self):
        # https, because the session cookie is Secure.
        client = TestClient(main.app, base_url="https://testserver")
        with (patch.object(main, "get_all_items", lambda: []),
              patch.object(main, "get_config", lambda: {"check_interval": "600"}),
              patch.object(main.db, "get_store", lambda: None),
              patch.object(main.db, "get_price_watch", lambda: {
                  "url": "https://www.zara.com/x", "name": "Blazer", "price": 3847,
                  "reduced_at": None, "last_checked_at": datetime(2026, 1, 1, tzinfo=timezone.utc)}),
              patch.object(main.push, "public_key", lambda: "")):
            page = client.post("/items", data={"url": "https://example.com"})
            self.assertEqual(str(page.url), "https://testserver/")
            self.assertIn('class="alert-error">Only Zara URLs are supported', page.text)
            self.assertIn("38.47 €", page.text)
            self.assertIn("Overdue", page.text)
            self.assertNotIn("Only Zara URLs", client.get("/").text)


if __name__ == "__main__":
    unittest.main()
