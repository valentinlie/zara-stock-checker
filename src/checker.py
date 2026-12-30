import re
import asyncio
import logging
from datetime import datetime, timedelta, timezone

import httpx

import push
from db import (
    get_active_items,
    get_price_watch,
    get_store,
    set_item_error,
    update_item_status,
    update_price,
    update_store_status,
)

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


async def fetch_product(client: httpx.AsyncClient, url: str) -> dict:
    url = normalize_zara_url(url.split("?")[0])
    resp = await client.get(url + "?ajax=true", headers=HEADERS, follow_redirects=True)
    resp.raise_for_status()
    product = resp.json().get("product")
    if not product:
        raise ValueError("no product data")
    return product


async def check_item(client: httpx.AsyncClient, item: dict) -> None:
    """Check one item and report a stock change. Raises if the check fails."""
    product = await fetch_product(client, item["url"])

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


def find_store(url: str) -> dict:
    """Look up a store by its page on zara.com. Raises if there is no such store."""
    url = normalize_zara_url(url.split("?")[0])
    if not re.fullmatch(r"https://www\.zara\.com/[a-z]{2}/[a-z]{2}/stores-locator/[^/#]+-s\d+", url):
        raise ValueError("not a Zara store link")
    resp = httpx.get(url + "?ajax=true", headers=HEADERS, follow_redirects=True, timeout=30)
    resp.raise_for_status()
    details = resp.json()["physicalStoreExtendedDetails"]
    return {
        "id": int(details["id"]),
        # Some stores have no name of their own, only a city.
        "name": " ".join(filter(None, (details["city"], details["name"]))),
        "url": url,
        "latitude": details["coordinates"]["latitude"],
        "longitude": details["coordinates"]["longitude"],
    }


async def check_store(client: httpx.AsyncClient, store: dict) -> None:
    """Check if the store accepts deliveries and report a change. Raises if the check fails."""
    # The store's own page lacks isPickupAllowed; only the search by location has it.
    resp = await client.get(
        store["url"].split("/stores-locator/")[0] + "/stores-locator/search",
        params={"lat": store["latitude"], "lng": store["longitude"], "ajax": "true"},
        headers=HEADERS, follow_redirects=True)
    resp.raise_for_status()
    allowed = next((s["isPickupAllowed"] for s in resp.json() if s["id"] == store["id"]), None)
    if allowed is None:
        raise ValueError("store is missing from the search results")

    if allowed and store["pickup_allowed"] is False:
        notify(f"Lieferung an {store['name']} wieder möglich", store["url"], push_it=True)
    elif not allowed and store["pickup_allowed"]:
        notify(f"Lieferung an {store['name']} nicht mehr möglich", store["url"])

    # Saved last, so a failed notification is retried, as in check_item.
    update_store_status(store["id"], allowed)


async def check_price(client: httpx.AsyncClient, watch: dict) -> None:
    """Check the watched article's price and report a drop. Raises if the check fails."""
    product = await fetch_product(client, watch["url"])
    # Colors can be reduced separately; the cheapest one counts.
    color = min((c for c in product["detail"]["colors"] if c.get("price")),
                key=lambda c: c["price"], default=None)
    if not color:
        raise ValueError("no price")

    name, price = product.get("name") or "", color["price"]
    if watch["price"] and price < watch["price"]:
        percent = color.get("displayDiscountPercentage")
        notify(f"Neue Sale-Welle: {name} von {format_price(watch['price'])} auf {format_price(price)}"
               + (f" (-{percent} %)" if percent else ""), watch["url"], push_it=True)

    # Saved last, so a failed notification is retried, as in check_item.
    update_price(watch["url"], name, price)


def format_price(cents: int) -> str:
    # shortcut: assumes euros, read pricing.price.currency when watching a non-euro country.
    return f"{cents / 100:.2f} €".replace(".", ",")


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
    """Run a single polling pass over all active items and the watched price, then return.

    Cadence is owned by the systemd timer (``zara-check.timer``), so this does
    exactly one pass and exits — nothing stays resident between checks.
    """
    items = get_active_items()
    price_watch = get_price_watch()
    if not items and not price_watch:
        log.info("Nothing to check")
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

        try:
            if items and (store := get_store()):
                await check_store(client, store)
        except Exception as e:
            log.warning("Store check failed: %s", e)

        try:
            if price_watch:
                await check_price(client, price_watch)
        except Exception as e:
            log.warning("Price check failed (%s): %s", price_watch["url"], e)

    log.info("Checked %d item(s)", len(items))
