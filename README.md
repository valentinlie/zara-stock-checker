# Zara Stock Checker

Monitors Zara product pages for size availability and sends notifications via [ntfy.sh](https://ntfy.sh) when an item comes back in stock.

- Uses Zara's JSON API directly via `httpx`
- Background checker runs automatically on app startup
- Web UI to manage items and configuration
- PostgreSQL for persistence

## Setup

### Requirements

- Python 3.13+
- PostgreSQL
- [uv](https://docs.astral.sh/uv/)

### Database

```bash
createdb zara_stock_checker
```

### Configuration

Copy the example config and edit it with your values:

```bash
cp config.py.example config.py
```

See [config.py.example](config.py.example) for all available options.

### Install & Run

```bash
uv sync
uv run uvicorn app.main:app --host 0.0.0.0
```

The web UI is available at `http://localhost:8000` (default login: `admin` / `password`).

## Usage

1. Open the web UI
2. Paste a Zara product URL and enter the size to monitor (e.g. `M`, `XL`, `38`)
3. The checker runs automatically in the background and updates stock status
4. Configure the check interval and ntfy topic in the settings section
5. When a size comes back in stock, you get a push notification via ntfy
