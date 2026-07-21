import re
import asyncio
import logging
from datetime import timedelta

import httpx

from db import (
    get_active_items,
    update_item_status,
    get_config,
    mark_in_stock_since,
    clear_in_stock_since,
)

log = logging.getLogger(__name__)

PRODUCT_ID_RE = re.compile(r"p(\d{8})")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:137.0) Gecko/20100101 Firefox/137.0",
    "Accept": "application/json",
}


def normalize_zara_url(url: str) -> str:
    """Zara's ajax API 404s/redirect-stubs on uppercase locale segments
    (e.g. /DE/de/...) — the path must be all lowercase, e.g. /de/de/...
    """
    m = re.match(r"^(https?://[^/]+)(/.*)$", url)
    if not m:
        return url
    domain, path = m.groups()
    return domain + path.lower()


async def check_item(client: httpx.AsyncClient, item: dict) -> None:
    url = normalize_zara_url(item["url"].split("?")[0])
    url += "?ajax=true"

    try:
        resp = await client.get(url, headers=HEADERS, follow_redirects=True)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        log.warning("Failed to fetch %s: %s", item["url"], e)
        update_item_status(item["id"], None, False, f"error: {e}")
        return

    product = data.get("product")
    if not product:
        update_item_status(item["id"], None, False, "error: no product data")
        return

    product_name = product.get("name", "")
    target_size = item["size_to_check"].strip().upper()
    found_stock = False
    status = "out_of_stock"

    for color in product.get("detail", {}).get("colors", []):
        for size in color.get("sizes", []):
            size_name = size.get("name", "").strip().upper()
            availability = size.get("availability", "out_of_stock")
            if size_name == target_size:
                if availability in ("in_stock", "low_on_stock"):
                    found_stock = True
                    status = availability
                elif not found_stock:
                    status = availability

    was_in_stock = item["in_stock"]
    update_item_status(item["id"], product_name, found_stock, status)

    if found_stock and not was_in_stock:
        # rising edge: just became available
        mark_in_stock_since(item["id"])
        await send_notification(item, product_name, target_size, status, event="available")
    elif not found_stock and was_in_stock:
        # falling edge: just sold out again
        duration = clear_in_stock_since(item["id"])
        await send_notification(item, product_name, target_size, status,
                                event="gone", duration=duration)


def format_duration(duration: timedelta | None) -> str:
    if duration is None:
        return "unbekannt"
    total = int(duration.total_seconds())
    hours, rem = divmod(total, 3600)
    minutes = rem // 60
    if hours:
        return f"{hours} Std {minutes} Min"
    return f"{minutes} Min"


async def send_notification(
    item: dict,
    product_name: str,
    size: str,
    status: str,
    event: str = "available",
    duration: timedelta | None = None,
) -> None:
    if event == "available":
        title = f"🛍️ {product_name} — Größe {size} verfügbar!"
        body = (
            f"{title}\n\n"
            f"Status: `{status}`\n"
            f"[Zum Artikel]({item['url']})"
        )
    else:  # gone
        title = f"⚫ {product_name} — Größe {size} wieder ausverkauft"
        body = (
            f"{title}\n\n"
            f"War {format_duration(duration)} verfügbar\n"
            f"[Zum Artikel]({item['url']})"
        )

    try:
        proc = await asyncio.create_subprocess_exec(
            "hermes", "send", "--to", "xmpp", body,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode == 0:
            log.info("XMPP notification sent for item %d (%s)", item["id"], event)
        else:
            log.warning("hermes send failed (rc=%d): %s", proc.returncode, stderr.decode())
    except Exception as e:
        log.warning("Failed to send XMPP notification: %s", e)


async def checker_loop() -> None:
    log.info("Checker loop started")
    while True:
        try:
            items = get_active_items()
            if items:
                async with httpx.AsyncClient(timeout=30) as client:
                    for item in items:
                        await check_item(client, item)
                        await asyncio.sleep(2)

            config = get_config()
            interval = int(config.get("check_interval", "60"))
        except Exception:
            log.exception("Error in checker loop")
            interval = 60

        await asyncio.sleep(interval)
