import os
import requests
import json
import time
import random
from selenium import webdriver
from selenium.webdriver.firefox.service import Service
from selenium.webdriver.firefox.options import Options
from scraperHelpers import check_stock_zara, check_stock_bershka, check_stock_mango

with open("config.json", "r") as config_file:
    config = json.load(config_file)

items_to_check = config["items"]
sleep_min_seconds = config["sleep_min_seconds"]
sleep_max_seconds = config["sleep_max_seconds"]

cart_status = {item["url"]: False for item in items_to_check}

NTFY_ENABLED = bool(config["NTFY_TOPIC"])
NTFY_TOPIC = config["NTFY_TOPIC"]

def send_ntfy_message(message):
    if not NTFY_ENABLED:
        print("Ntfy message skipped (missing NTFY_TOPIC).")
        return
    try:
        response = requests.post(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=message,
            headers={"Title": "Stock Alert"},
            timeout=10
        )
        response.raise_for_status()
        print("Ntfy message sent.")
    except requests.exceptions.RequestException as e:
        print(f"Failed to send ntfy message: {e}")

while True:
    # Crate service & initialize
    firefox_options = Options()
    firefox_options.binary_location = os.path.expanduser('~/ZaraStockChecker/firefox/firefox')

    firefox_options.add_argument("--headless=new")  # modern headless mode
    firefox_options.add_argument("--window-size=1920,1080")
    firefox_options.add_argument("--disable-gpu")
    firefox_options.add_argument("--no-sandbox")
    firefox_options.add_argument("--disable-dev-shm-usage")
    firefox_options.add_argument(
        "--user-agent=Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0"
    )

    service = Service(executable_path=os.path.expanduser('~/bin/geckodriver'))
    driver = webdriver.Firefox(service=service, options=firefox_options)

    try:
        for item in items_to_check:
            try:
                if cart_status[item["url"]]:
                    print("Item already in cart, skipping...")
                    continue
                else:
                    url = item.get("url")
                    store = item.get("store")
                    driver.get(url)
                    print("--------------------------------")
                    print(f"Checking URL: {url}")
                    if store == "zara":
                        # Check stock for the specified sizes
                        size_in_stock = check_stock_zara(driver, item["size_to_check"])
                        if size_in_stock:
                            message = f"🛍️{size_in_stock} size is in stock!!!!\nLink: {url}"
                            print(f"ALERT: {message}")
                            send_ntfy_message(message)
                        else:
                            print(f"{url} checked - no stock found.")
                    elif store == "bershka":
                        size_in_stock = check_stock_bershka(driver, item["size_to_check"])
                        if size_in_stock:
                            message = f"🛍️{size_in_stock} size is in stock!!!!\nLink: {url}"
                            print(f"ALERT: {message}")
                            send_ntfy_message(message)
                        else:
                            print(f"{url} checked - no stock found.")
                    elif store == "mango":
                        size_in_stock = check_stock_mango(driver, item["size_to_check"])
                        if size_in_stock:
                            message = f"🛍️{size_in_stock} size is in stock!!!!\nLink: {url}"
                            print(f"ALERT: {message}")
                            send_ntfy_message(message)
                        else:
                            print(f"{url} checked - no stock found.")
                    else:
                        print("Unknown store type")
            except Exception as e:
                print(f"An error occurred with URL {url}: {e}")
    finally:
        print("Closing browser...")
        driver.quit()

        # Sleep for a random time between the specified min and max seconds before the next check
        sleep_time = random.randint(sleep_min_seconds, sleep_max_seconds)
        print(f"Sleeping for {sleep_time // 60} minutes and {sleep_time % 60} seconds...")
        time.sleep(sleep_time)
