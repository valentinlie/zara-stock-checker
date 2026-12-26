import re
import asyncio
import logging
from datetime import datetime, timedelta, timezone

import httpx

import push
from db import get_active_items, set_item_error, update_item_status

log = logging.getLogger(__name__)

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
    """Check one item and report a stock change. Raises if the check fails."""
    url = normalize_zara_url(item["url"].split("?")[0])
    resp = await client.get(url + "?ajax=true", headers=HEADERS, follow_redirects=True)
    resp.raise_for_status()
    product = resp.json().get("product")
    if not product:
        raise ValueError("no product data")

    target_size = item["size_to_check"].strip().upper()
    target_color = (item["color"] or "").strip().upper()
    colors = [
        c for c in product["detail"]["colors"]
        if not target_color or (c.get("name") or "").strip().upper() == target_color
    ]
    sizes = [
        (c.get("name") or "", s["availability"])
        for c in colors for s in c["sizes"]
        # Zara lists products without sizes under one localized name, e.g. "EINHEITSGRÖSSE".
        if (s["name"].strip().upper() == target_size if target_size else len(c["sizes"]) == 1)
    ]
    available = [(c, a) for c, a in sizes if a in ("in_stock", "low_on_stock")]

    if sizes:
        status = (available or sizes)[0][1]
    elif target_color and not colors:
        status = "color_not_found"
    else:
        status = "size_not_found"

    name = product.get("name") or ""
    size_label = f", Größe {target_size}" if target_size else ""
    if available and not item["in_stock"]:
        in_colors = ", ".join(dict.fromkeys(c for c, _ in available))
        notify(f"{name} ({in_colors}){size_label} verfügbar", item["url"], push_it=True)
    elif item["in_stock"] and not available:
        since = item["in_stock_since"]
        duration = format_duration(since and datetime.now(timezone.utc) - since)
        label = f"{name} ({item['color']})" if item["color"] else name
        notify(f"{label}{size_label} wieder ausverkauft, "
               f"war {duration} verfügbar", item["url"])

    # Saved last: if notify() raises, the next pass sees the same change and retries.
    update_item_status(item["id"], name, bool(available), status)


def format_duration(duration: timedelta | None) -> str:
    if duration is None:
        return "unbekannt"
    total = int(duration.total_seconds())
    hours, rem = divmod(total, 3600)
    minutes = rem // 60
    if hours:
        return f"{hours} Std {minutes} Min"
    return f"{minutes} Min"


def notify(message: str, url: str, push_it: bool = False) -> None:
    if push_it:
        push.send_all(message, url)
    log.info("%s: %s", message, url)


async def run_once() -> None:
    """Run a single polling pass over all active items, then return.

    Cadence is owned by the systemd timer (``zara-check.timer``), so this does
    exactly one pass and exits — nothing stays resident between checks.
    """
    items = get_active_items()
    if not items:
        log.info("No active items to check")
        return

    async with httpx.AsyncClient(timeout=30) as client:
        for item in items:
            try:
                await check_item(client, item)
            except Exception as e:
                log.warning("Check failed for item %d (%s): %s", item["id"], item["url"], e)
                reason = (f"HTTP {e.response.status_code}"
                          if isinstance(e, httpx.HTTPStatusError) else type(e).__name__)
                set_item_error(item["id"], f"error: {reason}")
            await asyncio.sleep(2)

    log.info("Checked %d item(s)", len(items))
