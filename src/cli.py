#!/usr/bin/env python3
"""CLI for the Zara Stock Checker.

Commands fall into three groups:

- **items**   list / add / remove / pause / resume / config / set-interval
- **worker**  check (one polling pass), web (serve the UI)
- **service** install / sync / enable / disable / status / logs — the
  systemd --user timer + socket-activated web UI
"""

import argparse
import logging
import subprocess
import sys

from db import (
    get_all_items,
    add_item,
    delete_item,
    set_item_active,
    get_config,
    init_db,
    update_config,
)
from systemd import (
    CHECK_SERVICE,
    CHECK_TIMER,
    WEB_SOCKET,
    WEB_SERVICE,
    CONTROL_UNITS,
    WEB_HOST,
    WEB_PORT,
    install as install_units,
    sync_timer,
    update_timer,
)


def _systemctl(*args: str) -> int:
    return subprocess.run(["systemctl", "--user", *args]).returncode


# ── items ─────────────────────────────────────────────────────────────────────

def cmd_list(_: argparse.Namespace) -> int:
    items = get_all_items()
    if not items:
        print("No items.")
        return 0

    print(f"{'ID':>4}  {'SIZE':<6} {'STOCK':<8} {'ACTIVE':<7} NAME")
    for item in items:
        stock = "in stock" if item["in_stock"] else "-"
        active = "yes" if item["active"] else "paused"
        name = item["name"] or item["url"]
        print(f"{item['id']:>4}  {item['size_to_check'] or '-':<6} {stock:<8} {active:<7} {name}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    item_id = add_item(args.url, args.size, args.color)
    print(f"Added item {item_id} (size {args.size or '-'})")
    update_timer(check_now=True)
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    if not delete_item(args.id):
        print(f"ERROR: No item with id {args.id}", file=sys.stderr)
        return 1
    print(f"Removed item {args.id}")
    update_timer()
    return 0


def cmd_pause(args: argparse.Namespace) -> int:
    if not set_item_active(args.id, False):
        print(f"ERROR: No item with id {args.id}", file=sys.stderr)
        return 1
    print(f"Paused item {args.id}")
    update_timer()
    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    if not set_item_active(args.id, True):
        print(f"ERROR: No item with id {args.id}", file=sys.stderr)
        return 1
    print(f"Resumed item {args.id}")
    update_timer(check_now=True)
    return 0


def cmd_config(_: argparse.Namespace) -> int:
    config = get_config()
    interval = int(config.get("check_interval", "600"))
    print(f"check_interval: {interval}s ({interval // 60} min)")
    return 0


def cmd_set_interval(args: argparse.Namespace) -> int:
    if args.minutes < 1:
        print("ERROR: Interval must be at least 1 minute", file=sys.stderr)
        return 1
    update_config("check_interval", str(args.minutes * 60))
    sync_timer()
    print(f"Check interval set to {args.minutes} min (timer updated)")
    return 0


# ── worker ────────────────────────────────────────────────────────────────────

def cmd_check(_: argparse.Namespace) -> int:
    """Run one polling pass and exit — this is what the timer fires."""
    import asyncio

    from checker import run_once

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(run_once())
    update_timer()  # boot and `zara enable` start the timer even with nothing to check
    return 0


def cmd_web(args: argparse.Namespace) -> int:
    """Serve the web UI. With --fd it accepts a socket passed by systemd."""
    import os

    if args.fd is None:
        # Manual run: keep the server up (the socket-activated unit passes --fd).
        os.environ.setdefault("ZARA_WEB_IDLE_TIMEOUT", "0")

    import uvicorn

    if args.fd is not None:
        uvicorn.run("main:app", fd=args.fd)
    else:
        uvicorn.run("main:app", host=WEB_HOST, port=WEB_PORT)
    return 0


# ── service ───────────────────────────────────────────────────────────────────

def cmd_install(_: argparse.Namespace) -> int:
    install_units()
    print("Installed systemd --user units. Enable them with:  zara enable")
    return 0


def cmd_sync(_: argparse.Namespace) -> int:
    install_units()
    print("Units re-synced.")
    return 0


def cmd_enable(_: argparse.Namespace) -> int:
    return _systemctl("enable", "--now", *CONTROL_UNITS)


def cmd_disable(_: argparse.Namespace) -> int:
    return _systemctl("disable", "--now", *CONTROL_UNITS)


def cmd_status(_: argparse.Namespace) -> int:
    _systemctl("list-timers", CHECK_TIMER, "--all")
    return _systemctl("status", "--no-pager", CHECK_TIMER, WEB_SOCKET, WEB_SERVICE)


def cmd_logs(args: argparse.Namespace) -> int:
    cmd = ["journalctl", "--user", "-n", str(args.lines),
           "-u", CHECK_SERVICE, "-u", WEB_SERVICE]
    if args.follow:
        cmd.append("-f")
    return subprocess.run(cmd).returncode


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="zara", description="CLI for the Zara Stock Checker"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="List all monitored items").set_defaults(func=cmd_list)

    p_add = sub.add_parser("add", help="Add an item to monitor")
    p_add.add_argument("url", help="Zara product URL")
    p_add.add_argument("size", nargs="?", default="",
                       help="Size to watch (e.g. M, XL, 38); omit for products without sizes")
    p_add.add_argument("--color", help="Color name as shown on the product page (default: any)")
    p_add.set_defaults(func=cmd_add)

    for name, help_text, func in [
        ("remove", "Delete an item", cmd_remove),
        ("pause", "Stop checking an item", cmd_pause),
        ("resume", "Resume checking an item", cmd_resume),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("id", type=int, help="Item ID (see `zara list`)")
        p.set_defaults(func=func)

    sub.add_parser("config", help="Show current settings").set_defaults(func=cmd_config)

    p_interval = sub.add_parser("set-interval", help="Set the check interval (updates the timer)")
    p_interval.add_argument("minutes", type=int, help="Interval in minutes")
    p_interval.set_defaults(func=cmd_set_interval)

    # worker commands (usually invoked by systemd, but handy by hand too)
    sub.add_parser("check", help="Run a single stock-check pass and exit").set_defaults(func=cmd_check)

    p_web = sub.add_parser("web", help="Serve the web UI")
    p_web.add_argument("--fd", type=int, default=None,
                       help="Serve on a socket passed by systemd (fd 3)")
    p_web.set_defaults(func=cmd_web)

    # service management
    sub.add_parser("install", help="Write the systemd --user units").set_defaults(func=cmd_install)
    sub.add_parser("sync", help="Rewrite the units after code/interval changes").set_defaults(func=cmd_sync)
    sub.add_parser("enable", help="Enable + start the timer and web socket").set_defaults(func=cmd_enable)
    sub.add_parser("disable", help="Disable + stop the timer and web socket").set_defaults(func=cmd_disable)
    sub.add_parser("status", help="Show timer and web-UI status").set_defaults(func=cmd_status)

    p_logs = sub.add_parser("logs", help="Show service logs")
    p_logs.add_argument("-n", "--lines", type=int, default=50, help="Lines to show")
    p_logs.add_argument("-f", "--follow", action="store_true", help="Follow the log")
    p_logs.set_defaults(func=cmd_logs)

    args = parser.parse_args()
    # The service commands must keep working while the database is down.
    if args.func not in (cmd_enable, cmd_disable, cmd_status, cmd_logs):
        init_db()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
