# Zara Stock Checker

Monitors Zara product pages for size availability and sends a push notification to your phone when an item comes back in stock.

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

The web UI is then reachable behind your HTTPS reverse proxy at the host you set
as `ORIGIN` — the first request starts it on demand, and it shuts down again
after 10 min idle (`ZARA_WEB_IDLE_TIMEOUT` seconds).

The dashboard is locked with a **passkey**. To enrol the first key, set
`REGISTRATION_TOKEN` in `config.py` and open
`https://zara.valentinl.de/passkeys?token=<token>` — register there (Touch ID,
Windows Hello, phone, hardware key) and you are signed in. From then on `/login`
is the way in, and you stay signed in for 30 days (`SESSION_MAX_AGE`).

There is no anonymous enrolment, so the dashboard is never up for grabs, even
before the first key exists. See [Passkeys](#passkeys).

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
uv run python src/cli.py add "<zara-url>" M --color Marineblau
uv run python src/cli.py add "<zara-url>"        # no size, e.g. a bag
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
2. Paste a Zara product URL and enter the size to monitor (e.g. `M`, `XL`, `38`; empty for products without sizes, like bags), plus optionally the color exactly as Zara names it (empty = any color)
3. The `zara-check.timer` polls each active item on its interval and updates stock status. Adding or enabling an item checks right away; with no active items and no watched sale price the timer is stopped
4. Configure the check interval in the settings section (this rewrites the timer)
5. When a size comes back in stock, you get a push notification. That, and when it sells out again, is also logged (`cli.py logs`)

### Store delivery

To hear when Zara delivers to a store again, paste the store's page link (from Zara's store finder, ending in `-s1234`) under *Store delivery*. One store can be watched. It is checked along with the items, so only while at least one item is active. The status applies to the store as a whole, not to a specific item.

### Sale waves

To hear when Zara starts the next round of reductions, paste the link of one sale article under *Sale waves*. You get a push notification each time its price drops; the first check only records the current price. If the article has several colors, the cheapest counts. This also runs with no active items. If the article sells out and its page disappears, the dashboard shows the price as *Overdue*: pick another article then.

Messages are edge-triggered: one per change, not one per check. A failed check leaves the last known state alone.

## Notifications

Open the dashboard in Firefox on your phone and tap **Enable** under *Notifications*. A test notification arrives right away; tapping a stock notification opens the product page. It uses standard Web Push, needs HTTPS and does not work in private tabs. Only tested with Firefox.

To turn it off, block notifications for the site in Firefox; the server drops the subscription the next time it tries to send.

The signing key is created on first start and stored in `zara_config`. If you lose it, tap **Enable** again after clearing the site data in Firefox.

## Tests

```bash
uv run python -m unittest discover tests
```

## Passkeys

The dashboard authenticates with WebAuthn ([py_webauthn](https://github.com/duo-labs/py_webauthn)) — no password anywhere. Keys live in the `zara_credentials` table.

**Turning auth off.** For a purely local run, set `AUTH_ENABLED = False` in `config.py`. The dashboard is then served with no login at all: `/login` and `/passkeys` redirect to the dashboard, the ceremony endpoints return 404, and the Passkeys/Log out controls disappear. Your registered keys stay in the database untouched, so flipping it back to `True` restores exactly where you left off. The app logs a warning on every start while it is off — only do this when the dashboard is not reachable from the network.

**Requirements.** WebAuthn only runs in a secure context, so the dashboard must be served over **HTTPS** (the sole exception browsers make is `localhost`). `RP_ID` must equal the hostname exactly — `zara.example.de`, not `https://zara.example.de` and not `zara.example.de:8000`. A passkey is cryptographically bound to `RP_ID`, so if you later move the dashboard to a different hostname you must register a new one.

**Enrolling a key.** There is no anonymous enrolment — a fresh deployment is never up for grabs. Registering requires either an already signed-in session or the `REGISTRATION_TOKEN` from `config.py`, passed as `https://zara.valentinl.de/passkeys?token=<token>`. The token is validated once, remembered in the session, then dropped from the URL by a redirect; registering spends the unlock and signs you in. A wrong token is logged and changes nothing. The token is **single-use**: registering with it records its SHA-256 in `zara_consumed_tokens` and the link stops working, so it cannot be replayed out of your browser history or the reverse proxy's access log. Adding further keys while signed in does not spend it. To enrol again, put a new value in `config.py`.

**Managing keys.** Once signed in, `/passkeys` lists the registered keys and lets you add or remove them — no token needed while signed in. Adding a second one (e.g. your phone as well as your laptop) is worth doing. Removing a key also signs out every session opened with it, so that is what to do with a lost device.

**Locked out?** Set a fresh `REGISTRATION_TOKEN` in `config.py`, restart, and enrol again via `/passkeys?token=...`. Only if you also want to clear the old keys:

```bash
psql -d zara_stock_checker -c "DELETE FROM zara_credentials"
```
