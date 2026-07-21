# Zara Stock Checker

Monitors Zara product pages for size availability and sends notifications via the `hermes` agent (XMPP) when an item comes back in stock — and again when it sells out.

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
cp src/config.py.example src/config.py
```

See [src/config.py.example](src/config.py.example) for all available options.

The config sits at the top of `src/` and is imported as a plain `config` module.
`--app-dir src` puts that directory on `sys.path`, which is what makes the import
resolve — so the flag is required when starting the app.

### Install & Run

```bash
uv sync
uv run uvicorn main:app --app-dir src --host 0.0.0.0
```

The web UI is available at `http://localhost:8000` (default login: `admin` / `password`).

### CLI

```bash
uv run python src/cli.py list
uv run python src/cli.py add "<zara-url>" M
uv run python src/cli.py set-interval 5
```

Running it by script path puts `src/` on `sys.path` automatically, so no
`--app-dir` or `PYTHONPATH` is needed. `cli.py --help` lists all commands,
including `start`/`stop`/`restart`/`status`/`logs` for the systemd service.

## Usage

1. Open the web UI
2. Paste a Zara product URL and enter the size to monitor (e.g. `M`, `XL`, `38`)
3. The checker runs automatically in the background and updates stock status
4. Configure the check interval in the settings section
5. When a size comes back in stock, you get one notification via the `hermes` agent (XMPP); you get a second one when it sells out again, including how long it was available

Notifications are edge-triggered: exactly one message per stock transition, not one per check. Requires the `hermes` CLI to be installed and on `PATH`.
