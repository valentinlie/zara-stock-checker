#!/usr/bin/env python3
"""CLI for the Zara Stock Checker."""

import argparse
import subprocess
import sys

from db import (
    get_all_items,
    add_item,
    delete_item,
    set_item_active,
    get_config,
    update_config,
)

SERVICE = "zara-stock-checker"


def _systemctl(*args: str) -> int:
    return subprocess.run(["systemctl", "--user", *args]).returncode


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
        print(f"{item['id']:>4}  {item['size_to_check']:<6} {stock:<8} {active:<7} {name}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    item_id = add_item(args.url, args.size)
    print(f"Added item {item_id} (size {args.size})")
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    if not delete_item(args.id):
        print(f"ERROR: No item with id {args.id}", file=sys.stderr)
        return 1
    print(f"Removed item {args.id}")
    return 0


def cmd_pause(args: argparse.Namespace) -> int:
    if not set_item_active(args.id, False):
        print(f"ERROR: No item with id {args.id}", file=sys.stderr)
        return 1
    print(f"Paused item {args.id}")
    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    if not set_item_active(args.id, True):
        print(f"ERROR: No item with id {args.id}", file=sys.stderr)
        return 1
    print(f"Resumed item {args.id}")
    return 0


def cmd_config(_: argparse.Namespace) -> int:
    config = get_config()
    interval = int(config.get("check_interval", "60"))
    print(f"check_interval: {interval}s ({interval // 60} min)")
    return 0


def cmd_set_interval(args: argparse.Namespace) -> int:
    if args.minutes < 1:
        print("ERROR: Interval must be at least 1 minute", file=sys.stderr)
        return 1
    update_config("check_interval", str(args.minutes * 60))
    print(f"Check interval set to {args.minutes} min (restart to apply)")
    return 0


def cmd_logs(args: argparse.Namespace) -> int:
    cmd = ["journalctl", "--user", "-u", SERVICE, "-n", str(args.lines)]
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
    p_add.add_argument("size", help="Size to watch (e.g. M, XL, 38)")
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

    p_interval = sub.add_parser("set-interval", help="Set the check interval")
    p_interval.add_argument("minutes", type=int, help="Interval in minutes")
    p_interval.set_defaults(func=cmd_set_interval)

    p_logs = sub.add_parser("logs", help="Show service logs")
    p_logs.add_argument("-n", "--lines", type=int, default=50, help="Lines to show")
    p_logs.add_argument("-f", "--follow", action="store_true", help="Follow the log")
    p_logs.set_defaults(func=cmd_logs)

    # Service control passed straight through to systemd.
    for name in ("start", "stop", "restart", "status", "enable", "disable"):
        p = sub.add_parser(name, help=f"{name} the service")
        p.set_defaults(func=lambda _, action=name: _systemctl(action, SERVICE))

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
