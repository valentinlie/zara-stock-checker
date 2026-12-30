"""Manage the systemd --user units for the checker timer and the on-demand web UI.

The design is scale-to-zero:

- ``zara-check.timer`` fires ``zara-check.service`` (a ``oneshot`` that runs
  ``cli.py check`` and exits). Nothing stays resident between polls.
- ``zara-web.socket`` socket-activates ``zara-web.service`` on the first HTTP
  hit; the web app shuts itself down again after being idle (see ``main.py``).

The check cadence lives in the DB (``check_interval``); :func:`sync_timer`
projects that value onto the timer unit and reloads systemd. The timer only runs
while there are active items or a watched price; :func:`update_timer` starts and
stops it.
"""

import logging
import shutil
import subprocess
from pathlib import Path

import config
from db import get_active_items, get_config, get_price_watch

log = logging.getLogger(__name__)

UNIT_DIR = Path.home() / ".config" / "systemd" / "user"
PROJECT_DIR = Path(__file__).resolve().parent.parent  # repo root
UV = shutil.which("uv") or "uv"
WEB_HOST = getattr(config, "HOST", "0.0.0.0")
WEB_PORT = getattr(config, "PORT", 8000)

CHECK_SERVICE = "zara-check.service"
CHECK_TIMER = "zara-check.timer"
WEB_SOCKET = "zara-web.socket"
WEB_SERVICE = "zara-web.service"

# systemd wants IPv6 addresses in brackets.
LISTEN = f"[{WEB_HOST}]:{WEB_PORT}" if ":" in WEB_HOST else f"{WEB_HOST}:{WEB_PORT}"

CONTROL_UNITS = [CHECK_TIMER, WEB_SOCKET]


def _systemctl(*args: str) -> int:
    try:
        return subprocess.run(["systemctl", "--user", *args]).returncode
    except FileNotFoundError:
        log.warning("systemctl not found; skipping: %s", " ".join(args))
        return 1


def _write(name: str, content: str) -> None:
    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    (UNIT_DIR / name).write_text(content)


def interval_seconds() -> int:
    return int(get_config().get("check_interval", "600"))


def _timer_unit() -> str:
    return f"""[Unit]
Description=Run the Zara stock check periodically

[Timer]
OnBootSec=2min
OnUnitActiveSec={interval_seconds()}s
AccuracySec=15s

[Install]
WantedBy=timers.target
"""


def install() -> None:
    """Write every unit and reload systemd. Idempotent."""
    _write(CHECK_SERVICE, f"""[Unit]
Description=Zara stock check (single pass)

[Service]
Type=oneshot
WorkingDirectory={PROJECT_DIR}
ExecStart={UV} run python src/cli.py check
""")
    _write(CHECK_TIMER, _timer_unit())
    _write(WEB_SOCKET, f"""[Unit]
Description=Zara web UI socket (on-demand)

[Socket]
ListenStream={LISTEN}

[Install]
WantedBy=sockets.target
""")
    _write(WEB_SERVICE, f"""[Unit]
Description=Zara web UI
Requires={WEB_SOCKET}
After={WEB_SOCKET}

[Service]
WorkingDirectory={PROJECT_DIR}
ExecStart={UV} run python src/cli.py web --fd 3
# The idle watchdog stops the UI with SIGTERM (exit 143) — treat that as clean.
SuccessExitStatus=143
""")
    _systemctl("daemon-reload")


def sync_timer() -> None:
    """Rewrite the check timer from the current DB interval and reload.

    Called after the interval changes (CLI ``set-interval`` or the web config
    form). Safe to call when systemd is unavailable — it just no-ops.
    """
    _write(CHECK_TIMER, _timer_unit())
    _systemctl("daemon-reload")
    _systemctl("try-restart", CHECK_TIMER)


def update_timer(check_now: bool = False) -> None:
    """Stop the timer when there is nothing to check; with ``check_now``, start it and check.

    Only starts/stops, never enables: ``zara enable``/``disable`` stays the master
    switch, so adding an item does not revive a service the user turned off.
    """
    if _systemctl("is-enabled", "--quiet", CHECK_TIMER) != 0:
        return
    if not get_active_items() and not get_price_watch():
        _systemctl("stop", CHECK_TIMER)
    elif check_now:
        _systemctl("start", CHECK_TIMER)
        # Starting the timer alone only checks once the interval since the last run is over.
        _systemctl("start", "--no-block", CHECK_SERVICE)
