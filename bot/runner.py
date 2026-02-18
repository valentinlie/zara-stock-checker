import os
import sys
import signal
import requests
import time
import random

from selenium import webdriver
from selenium.webdriver.firefox.service import Service
from selenium.webdriver.firefox.options import Options

from bot.scrapers import check_stock_zara, check_stock_bershka, check_stock_mango
from db import init_db, get_active_items, get_config

init_db()

cart_status = {}
running = True


def handle_stop(signum, frame):
    global running
    print("Received stop signal, shutting down...")
    running = False


signal.signal(signal.SIGTERM, handle_stop)
signal.signal(signal.SIGINT, handle_stop)


def send_ntfy_message(message, ntfy_topic):
    if not ntfy_topic:
        print("Ntfy message skipped (missing NTFY_TOPIC).")
        return
    try:
        response = requests.post(
            f"https://ntfy.sh/{ntfy_topic}",
            data=message,
            headers={"Title": "Stock Alert"},
            timeout=10,
        )
        response.raise_for_status()
        print("Ntfy message sent.")
    except requests.exceptions.RequestException as e:
        print(f"Failed to send ntfy message: {e}")


while running:
    config = get_config()
    items_to_check = get_active_items()
    sleep_min_seconds = int(config.get("sleep_min_seconds", 12))
    sleep_max_seconds = int(config.get("sleep_max_seconds", 22))
    ntfy_topic = config.get("ntfy_topic", "")

    if not items_to_check:
        print("No items to check. Waiting 30 seconds...")
        for _ in range(30):
            if not running:
                break
            time.sleep(1)
        continue

    for item in items_to_check:
        if item["url"] not in cart_status:
            cart_status[item["url"]] = False

    firefox_options = Options()
    firefox_options.binary_location = os.path.expanduser("~/ZaraStockChecker/firefox/firefox")
    firefox_options.add_argument("--headless=new")
    firefox_options.add_argument("--window-size=1920,1080")
    firefox_options.add_argument("--disable-gpu")
    firefox_options.add_argument("--no-sandbox")
    firefox_options.add_argument("--disable-dev-shm-usage")
    firefox_options.add_argument(
        "--user-agent=Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0"
    )

    service = Service(executable_path=os.path.expanduser("~/bin/geckodriver"))
    driver = webdriver.Firefox(service=service, options=firefox_options)

    try:
        for item in items_to_check:
            if not running:
                break
            url = item.get("url")
            try:
                if cart_status.get(url, False):
                    print("Item already in cart, skipping...")
                    continue

                store = item.get("store")
                driver.get(url)
                print("--------------------------------")
                print(f"Checking URL: {url}")

                if store == "zara":
                    size_in_stock = check_stock_zara(driver, item["size_to_check"])
                    if size_in_stock:
                        message = f"🛍️{size_in_stock} size is in stock!!!!\nLink: {url}"
                        print(f"ALERT: {message}")
                        send_ntfy_message(message, ntfy_topic)
                    else:
                        print(f"{url} checked - no stock found.")
                elif store == "bershka":
                    size_in_stock = check_stock_bershka(driver, item["size_to_check"])
                    if size_in_stock:
                        message = f"🛍️{size_in_stock} size is in stock!!!!\nLink: {url}"
                        print(f"ALERT: {message}")
                        send_ntfy_message(message, ntfy_topic)
                    else:
                        print(f"{url} checked - no stock found.")
                elif store == "mango":
                    size_in_stock = check_stock_mango(driver, item["size_to_check"])
                    if size_in_stock:
                        message = f"🛍️{size_in_stock} size is in stock!!!!\nLink: {url}"
                        print(f"ALERT: {message}")
                        send_ntfy_message(message, ntfy_topic)
                    else:
                        print(f"{url} checked - no stock found.")
                else:
                    print("Unknown store type")
            except Exception as e:
                print(f"An error occurred with URL {url}: {e}")
    finally:
        print("Closing browser...")
        driver.quit()

    if running:
        sleep_time = random.randint(sleep_min_seconds, sleep_max_seconds)
        print(f"Sleeping for {sleep_time // 60} minutes and {sleep_time % 60} seconds...")
        for _ in range(sleep_time):
            if not running:
                break
            time.sleep(1)

print("Bot stopped.")
sys.exit(0)
