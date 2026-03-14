import asyncio
import secrets
import logging
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates

from config import WEB_USER, WEB_PASS
from app.db import init_db, get_all_items, add_item, delete_item, set_item_active, get_config, update_config
from app.checker import checker_loop

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    task = asyncio.create_task(checker_loop())
    log.info("Checker background task started")
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


app = FastAPI(lifespan=lifespan)
templates = Jinja2Templates(directory="app/templates")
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
    check_interval: int = Form(...),
    ntfy_topic: str = Form(""),
):
    if check_interval < 10:
        return _redirect("Check interval must be at least 10 seconds", "err")
    update_config("check_interval", str(check_interval))
    update_config("ntfy_topic", ntfy_topic.strip())
    return _redirect("Config saved")
