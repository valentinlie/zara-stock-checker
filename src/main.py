import asyncio
import os
import secrets
import signal
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates

from config import WEB_USER, WEB_PASS
from db import init_db, get_all_items, add_item, delete_item, set_item_active, get_config, update_config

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


@asynccontextmanager
async def lifespan(app: FastAPI):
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


@app.middleware("http")
async def _track_activity(request: Request, call_next):
    request.app.state.last_request = time.monotonic()
    return await call_next(request)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
security = HTTPBasic()


def require_auth(credentials: Annotated[HTTPBasicCredentials, Depends(security)]):
    valid = secrets.compare_digest(credentials.username.encode(), WEB_USER.encode()) and \
            secrets.compare_digest(credentials.password.encode(), WEB_PASS.encode())
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"WWW-Authenticate": "Basic"},
        )


Auth = Annotated[None, Depends(require_auth)]


def _redirect(msg: str = "", t: str = "ok"):
    url = f"/?msg={msg}&t={t}" if msg else "/"
    return RedirectResponse(url, status_code=303)


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def index(request: Request, _: Auth, msg: str = "", t: str = "ok"):
    return templates.TemplateResponse("index.html", {
        "request": request,
        "items": get_all_items(),
        "config": get_config(),
        "msg": msg,
        "msg_type": t,
    })


@app.post("/items")
def create_item(
    _: Auth,
    url: str = Form(...),
    size_to_check: str = Form(...),
):
    url = url.strip()
    if not url:
        return _redirect("URL is required", "err")
    if "zara.com" not in url:
        return _redirect("Only Zara URLs are supported", "err")
    if not size_to_check.strip():
        return _redirect("Size is required", "err")
    add_item(url, size_to_check.strip())
    return _redirect("Item added")


@app.post("/items/{item_id}/delete")
def remove_item(_: Auth, item_id: int):
    delete_item(item_id)
    return _redirect("Item deleted")


@app.post("/items/{item_id}/toggle")
def toggle_item(_: Auth, item_id: int, active: str = Form("0")):
    set_item_active(item_id, active == "1")
    return _redirect()


@app.post("/config")
def save_config(
    _: Auth,
    check_interval_minutes: int = Form(...),
):
    if check_interval_minutes < 1:
        return _redirect("Check interval must be at least 1 minute", "err")
    update_config("check_interval", str(check_interval_minutes * 60))
    try:
        from systemd import sync_timer
        sync_timer()
    except Exception:
        log.exception("Failed to sync systemd timer after config change")
    return _redirect("Config saved")
