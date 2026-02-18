import sys
import signal
import secrets
import subprocess
from pathlib import Path
from typing import Annotated, Optional

from fastapi import Depends, FastAPI, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates

sys.path.insert(0, str(Path(__file__).parent.parent))
from config import WEB_USER, WEB_PASS
from db import init_db, get_all_items, add_item, delete_item, set_item_active, get_config, update_config

init_db()

app = FastAPI()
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

# ── Bot process ───────────────────────────────────────────────────────────────

PROJECT_ROOT = str(Path(__file__).parent.parent)
bot_process: Optional[subprocess.Popen] = None


def _is_running() -> bool:
    return bot_process is not None and bot_process.poll() is None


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
        "bot_running": _is_running(),
        "bot_pid": bot_process.pid if _is_running() else None,
        "msg": msg,
        "msg_type": t,
    })


@app.post("/bot/start")
def start_bot(_: Auth):
    global bot_process
    if not _is_running():
        bot_process = subprocess.Popen(
            [sys.executable, "-m", "bot.runner"],
            cwd=PROJECT_ROOT,
        )
    return _redirect("Bot started")


@app.post("/bot/stop")
def stop_bot(_: Auth):
    global bot_process
    if _is_running():
        bot_process.send_signal(signal.SIGTERM)
        try:
            bot_process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            bot_process.kill()
    return _redirect("Bot stopped")


@app.post("/items")
def create_item(
    _: Auth,
    url: str = Form(...),
    store: str = Form(...),
    size_to_check: str = Form(""),
):
    if not url.strip():
        return _redirect("URL is required", "err")
    add_item(url.strip(), store.strip(), size_to_check.strip())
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
    sleep_min: int = Form(...),
    sleep_max: int = Form(...),
    ntfy_topic: str = Form(""),
):
    if sleep_min >= sleep_max:
        return _redirect("Min sleep must be less than max", "err")
    update_config("sleep_min_seconds", str(sleep_min))
    update_config("sleep_max_seconds", str(sleep_max))
    update_config("ntfy_topic", ntfy_topic.strip())
    return _redirect("Config saved")
