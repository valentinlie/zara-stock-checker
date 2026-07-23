# Zara Stock Checker

Monitors Zara product pages for size availability and sends notifications via the `hermes` agent (XMPP) when an item comes back in stock — and again when it sells out.

- Uses Zara's JSON API directly via `httpx`
- Checks run as a short-lived, scale-to-zero systemd timer (nothing resident between polls)
- Socket-activated web UI to manage items and configuration (starts on first hit, shuts down when idle)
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
uv run python src/cli.py install   # write the systemd --user units
uv run python src/cli.py enable     # start the check timer + web socket
```

The web UI is then reachable at `http://localhost:8000` (default login:
`admin` / `password`) — the first request starts it on demand, and it shuts down
again after 10 min idle (`ZARA_WEB_IDLE_TIMEOUT` seconds).

Enable lingering so the timer keeps polling when you are not logged in:

```bash
sudo loginctl enable-linger "$USER"
```

To run the UI by hand without systemd:

```bash
uv run python src/cli.py web        # serves on 0.0.0.0:8000, no idle-shutdown
```

### CLI

The `zara` CLI (`uv run python src/cli.py <command>`) manages items, the check
cadence, and the service:

```bash
uv run python src/cli.py list
uv run python src/cli.py add "<zara-url>" M
uv run python src/cli.py set-interval 5   # minutes; rewrites the timer
uv run python src/cli.py check             # run one poll now and exit
uv run python src/cli.py status            # timer + web-UI status
uv run python src/cli.py logs -f           # tail check + web logs
```

Running it by script path puts `src/` on `sys.path` automatically, so no
`--app-dir` or `PYTHONPATH` is needed. `cli.py --help` lists everything,
including `install`/`sync`/`enable`/`disable` for the systemd units.

## Usage

1. Open the web UI
2. Paste a Zara product URL and enter the size to monitor (e.g. `M`, `XL`, `38`)
3. The `zara-check.timer` polls each active item on its interval and updates stock status
4. Configure the check interval in the settings section (this rewrites the timer)
5. When a size comes back in stock, you get one notification via the `hermes` agent (XMPP); you get a second one when it sells out again, including how long it was available

Notifications are edge-triggered: exactly one message per stock transition, not one per check. Requires the `hermes` CLI to be installed and on `PATH`.
