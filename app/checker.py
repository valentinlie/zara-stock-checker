import re
import asyncio
import logging

import httpx

from app.db import get_active_items, update_item_status, get_config

log = logging.getLogger(__name__)

PRODUCT_ID_RE = re.compile(r"p(\d{8})")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:137.0) Gecko/20100101 Firefox/137.0",
    "Accept": "application/json",
}


async def check_item(client: httpx.AsyncClient, item: dict) -> None:
    url = item["url"].split("?")[0]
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
        await send_notification(item, product_name, target_size, status)


async def send_notification(item: dict, product_name: str, size: str, status: str) -> None:
    config = get_config()
    topic = config.get("ntfy_topic", "").strip()
    if not topic:
        return

    title = f"{product_name} - Size {size} is available!"
    body = f"Status: {status}\n{item['url']}"

    try:
        async with httpx.AsyncClient() as client:
            await client.post(
                f"https://ntfy.sh/{topic}",
                content=body.encode(),
                headers={"Title": title},
            )
        log.info("Notification sent for item %d", item["id"])
    except Exception as e:
        log.warning("Failed to send notification: %s", e)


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
