import asyncio
import os
import signal
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

import db
import push
from auth import (
    NotAuthenticated,
    authentication_options,
    complete_enrolment,
    is_authenticated,
    logout,
    not_authenticated_handler,
    registration_allowed,
    registration_options,
    require_auth,
    unlock_enrolment,
    verify_authentication,
    verify_registration,
)
from checker import find_store
from config import AUTH_ENABLED, ORIGIN, SESSION_MAX_AGE, SESSION_SECRET
from db import init_db, get_all_items, add_item, delete_item, set_item_active, get_config, update_config
from systemd import update_timer

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)

# The web UI is socket-activated; shut it back down once nobody is using it so
# it does not sit resident. 0 disables the watchdog (e.g. when run by hand).
IDLE_TIMEOUT = int(os.environ.get("ZARA_WEB_IDLE_TIMEOUT", "600"))


async def _idle_watchdog(app: FastAPI) -> None:
    while True:
        await asyncio.sleep(30)
        idle = time.monotonic() - app.state.last_request
        if idle >= IDLE_TIMEOUT:
            log.info("Web UI idle for %.0fs, shutting down (socket stays active)", idle)
            os.kill(os.getpid(), signal.SIGTERM)
            return


def _check_auth_config() -> None:
    if not AUTH_ENABLED:
        log.warning("AUTH_ENABLED is False — the dashboard is served with NO authentication. "
                    "Only do this when it is unreachable from the network.")
    elif SESSION_SECRET in ("", "change_me"):
        raise RuntimeError("SESSION_SECRET in config.py is empty or still the placeholder, so "
                           "anyone could forge a login cookie. Set it to a random value.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    _check_auth_config()
    init_db()
    app.state.last_request = time.monotonic()
    watchdog = asyncio.create_task(_idle_watchdog(app)) if IDLE_TIMEOUT > 0 else None
    yield
    if watchdog:
        watchdog.cancel()
        try:
            await watchdog
        except asyncio.CancelledError:
            pass


app = FastAPI(lifespan=lifespan)

# Holds the passkey challenge mid-ceremony and the logged-in flag afterwards.
# https_only is safe here: WebAuthn only works on a secure origin anyway.
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    max_age=SESSION_MAX_AGE,
    same_site="lax",
    https_only=True,
)
app.add_exception_handler(NotAuthenticated, not_authenticated_handler)


@app.middleware("http")
async def _track_activity(request: Request, call_next):
    request.app.state.last_request = time.monotonic()
    return await call_next(request)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

Auth = Annotated[str, Depends(require_auth)]


def _redirect(request: Request, msg: str = "", t: str = "ok"):
    """Back to the dashboard, which shows the message once."""
    if msg:
        request.session["flash"] = [msg, t]
    return RedirectResponse("/", status_code=303)


def _auth_off():
    return HTTPException(status_code=404, detail="Authentication is disabled.")


def _fail(exc: Exception):
    """WebAuthn failures are all "it didn't verify" as far as the browser cares."""
    log.warning("WebAuthn ceremony failed: %s", exc)
    return JSONResponse({"error": str(exc)}, status_code=400)


# ── Passkey login ─────────────────────────────────────────────────────────────

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if not AUTH_ENABLED:
        return RedirectResponse("/", status_code=303)
    if is_authenticated(request):
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse("login.html", {
        "request": request,
        "has_credentials": bool(db.get_credentials()),
    })


@app.post("/auth/login/options")
def login_options(request: Request):
    if not AUTH_ENABLED:
        raise _auth_off()
    if not db.get_credentials():
        raise HTTPException(status_code=400, detail="No passkey registered yet.")
    return authentication_options(request)


@app.post("/auth/login/verify")
async def login_verify(request: Request):
    if not AUTH_ENABLED:
        raise _auth_off()
    try:
        verify_authentication(request, await request.json())
    except Exception as exc:
        return _fail(exc)
    return {"ok": True}


@app.post("/logout")
def logout_route(request: Request):
    if not AUTH_ENABLED:
        return RedirectResponse("/", status_code=303)
    logout(request)
    return RedirectResponse("/login", status_code=303)


@app.get("/passkeys", response_class=HTMLResponse)
def passkeys_page(request: Request, token: str | None = None):
    if not AUTH_ENABLED:
        return RedirectResponse("/", status_code=303)
    if token is not None:
        # Bounce to a clean URL either way so the token leaves the address bar.
        unlock_enrolment(request, token)
        return RedirectResponse("/passkeys", status_code=303)
    if not registration_allowed(request):
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse("passkeys.html", {
        "request": request,
        "credentials": db.get_credentials(),
        "authenticated": is_authenticated(request),
    })


@app.post("/auth/register/options")
def register_options(request: Request):
    if not AUTH_ENABLED:
        raise _auth_off()
    if not registration_allowed(request):
        raise HTTPException(status_code=403, detail="A passkey is already registered.")
    return registration_options(request)


@app.post("/auth/register/verify")
async def register_verify(request: Request):
    if not AUTH_ENABLED:
        raise _auth_off()
    if not registration_allowed(request):
        raise HTTPException(status_code=403, detail="A passkey is already registered.")
    body = await request.json()
    try:
        credential_id = verify_registration(request, body.get("credential", {}), body.get("label"))
    except Exception as exc:
        return _fail(exc)
    complete_enrolment(request, credential_id)
    return {"ok": True}


@app.post("/passkeys/{credential_id}/delete")
def delete_passkey(_: Auth, credential_id: str):
    db.delete_credential(credential_id)
    return RedirectResponse("/passkeys", status_code=303)


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def index(request: Request, _: Auth):
    msg, msg_type = request.session.pop("flash", ("", "ok"))
    items = get_all_items()
    config = get_config()
    active = [i for i in items if i["active"]]
    last_ok = max((i["last_checked_at"] for i in active if i["last_checked_at"]), default=None)
    # Two missed intervals, plus slack for boot delay and a slow pass.
    stale_before = datetime.now(timezone.utc) - timedelta(seconds=2 * int(config["check_interval"]) + 120)
    return templates.TemplateResponse("index.html", {
        "request": request,
        "items": items,
        "config": config,
        "store": db.get_store(),
        "price_watch": db.get_price_watch(),
        "stale_before": stale_before,
        "has_active": bool(active),
        "last_ok": last_ok,
        "overdue": last_ok is None or last_ok < stale_before,
        "msg": msg,
        "msg_type": msg_type,
        "auth_enabled": AUTH_ENABLED,
        "push_key": push.public_key(),
    })


# No login: the browser re-fetches this in the background, also after the session expired.
@app.get("/sw.js")
def service_worker(request: Request):
    return templates.TemplateResponse(
        "sw.js", {"request": request, "push_key": push.public_key()}, media_type="text/javascript")


class PushSubscription(BaseModel):
    endpoint: str = Field(pattern="^https://")
    keys: dict[str, str]


@app.post("/push/subscribe")
def push_subscribe(_: Auth, body: PushSubscription):
    """Store a browser's subscription. A new one gets a test message first."""
    subscription = body.model_dump()
    if subscription not in db.get_push_subscriptions():
        try:
            push.send(subscription, "Benachrichtigungen sind aktiv", ORIGIN)
        except Exception as exc:
            log.warning("Test push failed: %s", exc)
            return JSONResponse({"error": "The test notification could not be sent."}, status_code=502)
        db.add_push_subscription(subscription)
    return {"ok": True}


@app.post("/items")
def create_item(
    request: Request,
    _: Auth,
    url: str = Form(...),
    size_to_check: str = Form(""),
    color: str = Form(""),
):
    url = url.strip()
    if not url:
        return _redirect(request, "URL is required", "err")
    if "zara.com" not in url:
        return _redirect(request, "Only Zara URLs are supported", "err")
    add_item(url, size_to_check.strip(), color.strip() or None)
    update_timer(check_now=True)
    return _redirect(request, "Item added")


@app.post("/items/{item_id}/delete")
def remove_item(request: Request, _: Auth, item_id: int):
    delete_item(item_id)
    update_timer()
    return _redirect(request, "Item deleted")


@app.post("/items/{item_id}/toggle")
def toggle_item(request: Request, _: Auth, item_id: int, active: str = Form("0")):
    set_item_active(item_id, active == "1")
    update_timer(check_now=active == "1")
    return _redirect(request)


@app.post("/store")
def save_store(request: Request, _: Auth, url: str = Form(...)):
    try:
        store = find_store(url.strip())
    except Exception as exc:
        log.warning("Store lookup failed for %s: %s", url, exc)
        return _redirect(request, "Store not found. Paste the link of a store page on zara.com.", "err")
    db.set_store(store)
    update_timer(check_now=True)
    return _redirect(request, f"Watching {store['name']}")


@app.post("/store/delete")
def remove_store(request: Request, _: Auth):
    db.delete_store()
    return _redirect(request, "Store removed")


@app.post("/price-watch")
def save_price_watch(request: Request, _: Auth, url: str = Form(...)):
    url = url.strip().split("?")[0]
    if not url.startswith("https://www.zara.com/"):
        return _redirect(request, "Paste the link of a product page on www.zara.com", "err")
    db.set_price_watch(url)
    update_timer(check_now=True)
    return _redirect(request, "Watching the price")


@app.post("/price-watch/delete")
def remove_price_watch(request: Request, _: Auth):
    db.delete_price_watch()
    update_timer()
    return _redirect(request, "Price watch removed")


@app.post("/config")
def save_config(
    request: Request,
    _: Auth,
    check_interval_minutes: int = Form(...),
):
    if check_interval_minutes < 1:
        return _redirect(request, "Check interval must be at least 1 minute", "err")
    update_config("check_interval", str(check_interval_minutes * 60))
    try:
        from systemd import sync_timer
        sync_timer()
    except Exception:
        log.exception("Failed to sync systemd timer after config change")
    return _redirect(request, "Config saved")
