# 🛍️ Zara Stock Checker Bot

This Python script checks product stock and sends you a Telegram message and sound notification when your desired size becomes available.

---

## Features

- Headless Selenium Chrome scraping
- Telegram alerting (optional)
- Sound notifications using `pygame`
- Configurable URL list, sizes, and sleep delay
- Foolproof `.env` handling

---

## Requirements

- Python 3.8+
- Google Chrome

---

## How to Use

### 1. Clone the repository or download as zip

### 2. Install the required packages

Run `pip install -r requirements.txt` in your terminal

### 3. Set up your desired links in the config file

```json
{
  "urls": [
    {
      "store": "zara",
      "url": "https://www.zara.com/tr/tr/godeli-halter-yaka-kisa-elbise-p02858777.html?v1=459502627&v2=2420896"
    },
    {
      "store": "zara",
      "url": "https://www.zara.com/tr/tr/godeli-halter-yaka-kisa-elbise-p02858777.html?v1=459502627&v2=2420896"
    }
  ],
  "sizes_to_check": ["XS"],
  "sleep_min_seconds": 12,
  "sleep_max_seconds": 22
}
```

Add your desired links in the url field and your desired sizes in the sizes_to_check field. You can add as many stores and URLs as you want.

## 4. Run the bot!

Simply run `python main.py`

## 5. Optional: Telegram Message Bot Setup

- Open Telegram -> Select BotFather and use the /newbot command.
- Give your bot a name. After naming it, BotFather will send you the HTTP API key and chat ID.
- Create a file named .env and add these two variables in the following format:

```env
BOT_API=your_telegram_bot_api_key
CHAT_ID=your_chat_id
```

- That's it! ^\_^

## Disclaimer!

This repository is made for educational and entertainment purposes only. It is absolutely not intended for any commercial use!
