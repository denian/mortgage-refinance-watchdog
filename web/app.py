import asyncio
import threading
from datetime import date
from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode

import markdown as md_lib
from fastapi import FastAPI, Form, Request, BackgroundTasks
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from src.calculator import compute_scenario_remaining, loan_timeline
from src.config import get_full_config, save_config, save_secret, load_config, ENV_PATH
from src.emailer import test_smtp_connection
from web import auth

ROOT = Path(__file__).parent.parent
REPORTS_DIR = ROOT / "reports"
TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="Mortgage Monitor", description="Mortgage Refinance Watchdog")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _static_url(name: str) -> str:
    """URL of a static file with its modification time as a version, so browsers
    fetch it again after it changes instead of reusing a stale cached copy."""
    try:
        version = int((STATIC_DIR / name).stat().st_mtime)
    except OSError:
        version = 0
    return f"/static/{name}?v={version}"


templates.env.globals["static_url"] = _static_url

_run_lock = threading.Lock()

# Paths reachable without signing in: the sign-in page itself, its stylesheet,
# and a health check for uptime monitors.
_PUBLIC_PATHS = {"/login", "/healthz"}


@app.middleware("http")
async def require_sign_in(request: Request, call_next):
    path = request.url.path
    password = auth.load_password(ENV_PATH)
    request.state.authed = auth.token_valid(request.cookies.get(auth.COOKIE_NAME), password)
    if request.state.authed or path in _PUBLIC_PATHS or path.startswith("/static/"):
        return await call_next(request)
    # Come back to the page after signing in (forms that were POSTed go home).
    target = path + (f"?{request.url.query}" if request.url.query else "")
    if request.method != "GET":
        target = "/"
    login_url = "/login" if target == "/" else "/login?" + urlencode({"next": target})
    return RedirectResponse(login_url, status_code=303)


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@app.get("/healthz", response_class=PlainTextResponse)
async def healthz():
    return "ok"


@app.get("/login", response_class=HTMLResponse)
async def login_get(request: Request, next: str = "/"):
    if request.state.authed:
        return RedirectResponse(auth.safe_next(next), status_code=303)
    return _login_page(request, next)


def _login_page(request: Request, next: str, error: str | None = None, status_code: int = 200):
    return templates.TemplateResponse(
        "login.html",
        {
            "request": request,
            "next": auth.safe_next(next),
            "error": error,
            "configured": bool(auth.load_password(ENV_PATH)),
            "hide_nav": True,
        },
        status_code=status_code,
    )


@app.post("/login")
async def login_post(
    request: Request,
    password: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "/",
):
    client = _client(request)
    if auth.locked_out(client):
        return _login_page(request, next, "Too many wrong attempts. Try again in 15 minutes.", 429)
    expected = auth.load_password(ENV_PATH)
    if not auth.password_matches(password, expected):
        auth.record_failure(client)
        await asyncio.sleep(1)
        return _login_page(request, next, "Wrong password.", 401)
    auth.clear_failures(client)
    resp = RedirectResponse(auth.safe_next(next), status_code=303)
    resp.set_cookie(
        auth.COOKIE_NAME,
        auth.make_token(expected),
        max_age=auth.SESSION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return resp


@app.post("/logout")
async def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(auth.COOKIE_NAME)
    return resp


def _flash(response: RedirectResponse, message: str, kind: str = "info") -> None:
    response.set_cookie("flash_msg", message, max_age=10, httponly=True)
    response.set_cookie("flash_kind", kind, max_age=10, httponly=True)


def _get_flash(request: Request) -> dict | None:
    msg = request.cookies.get("flash_msg")
    kind = request.cookies.get("flash_kind", "info")
    if msg:
        return {"message": msg, "kind": kind}
    return None


def _clear_flash(response) -> None:
    response.delete_cookie("flash_msg")
    response.delete_cookie("flash_kind")


def _render_md_file(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    html = md_lib.markdown(text, extensions=["tables", "fenced_code"])
    # Wrap tables so wide ones scroll horizontally instead of overflowing
    # the page on narrow screens.
    return html.replace("<table>", '<div class="table-wrap"><table>').replace(
        "</table>", "</table></div>"
    )


def _list_reports() -> list[dict]:
    reports = []
    for f in sorted(REPORTS_DIR.glob("report_*.md"), reverse=True):
        date_str = f.stem.replace("report_", "")
        content = f.read_text(encoding="utf-8")
        alert = "ALERT" in content and "## Recommendation" in content and "✅" in content
        reports.append({"filename": f.name, "date": date_str, "alert": alert})
    return reports


_BREAK_EVEN_HEADING = "<h2>Break-Even Analysis</h2>"

# Range offered by the what-if slider, in dollars.
_WHATIF_MIN, _WHATIF_MAX, _WHATIF_STEP = 1_000, 25_000, 500


def _whatif_points() -> list[dict] | None:
    """Interest saved by a hypothetical principal-only payment made today,
    for each slider amount, given the loan's current month and the extra
    payments already on record."""
    try:
        cfg = load_config()
    except ValueError:
        return None
    loan = cfg["loan"]
    if not loan.get("first_payment_date"):
        return None
    payments = cfg.get("principal_payments", []) or []
    today = date.today()
    loan_args = (loan["balance"], loan["rate"], loan["remaining_months"], loan["first_payment_date"])
    base = compute_scenario_remaining(*loan_args, payments, as_of=today)
    points = []
    for amount in range(_WHATIF_MIN, _WHATIF_MAX + 1, _WHATIF_STEP):
        s = compute_scenario_remaining(
            *loan_args, payments + [{"date": today, "amount": amount}], as_of=today
        )
        points.append({
            "amount": amount,
            "saved": round(s["interest_saved"] - base["interest_saved"]),
            "months_earlier": base["term_months"] - s["term_months"],
        })
    return points


def _timeline_data() -> dict | None:
    """Data for the two timeline charts on the main page: the loan so far
    (balance and cumulative interest) and its whole life to the predicted
    final payment, next to the original schedule without extra payments."""
    try:
        cfg = load_config()
    except ValueError:
        return None
    loan = cfg["loan"]
    if not loan.get("first_payment_date"):
        return None
    today = date.today()
    loan_args = (loan["balance"], loan["rate"], loan["remaining_months"], loan["first_payment_date"])
    points = loan_timeline(*loan_args, cfg.get("principal_payments", []) or [], as_of=today)
    original = loan_timeline(*loan_args, [], as_of=date.min)

    def row(p: dict) -> list:
        return [p["date"].isoformat(), round(p["balance"]), round(p["interest_paid"])]

    history = [row(p) for p in points if not p["projected"]]
    projected = [row(p) for p in points if p["projected"]]
    payoff, original_payoff = points[-1]["date"], original[-1]["date"]
    return {
        "today": today.isoformat(),
        "history": history,
        # Projection starts from the last real point so the lines join up.
        "projected": history[-1:] + projected,
        "original": [row(p) for p in original],
        "payoff": payoff.isoformat(),
        "original_payoff": original_payoff.isoformat(),
        "months_earlier": (original_payoff.year - payoff.year) * 12
        + original_payoff.month - payoff.month,
        "interest_total": round(points[-1]["interest_paid"]),
        "original_interest_total": round(original[-1]["interest_paid"]),
    }


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    latest = REPORTS_DIR / "latest.md"
    report_html = _render_md_file(latest) if latest.exists() else None
    whatif_points = _whatif_points() if report_html else None
    report_before = report_after = None
    if report_html and whatif_points and _BREAK_EVEN_HEADING in report_html:
        report_before, rest = report_html.split(_BREAK_EVEN_HEADING, 1)
        report_after = _BREAK_EVEN_HEADING + rest
    else:
        whatif_points = None
    flash = _get_flash(request)
    response = templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "report_html": report_html,
            "report_before": report_before,
            "report_after": report_after,
            "whatif_points": whatif_points,
            "timeline": _timeline_data() if whatif_points else None,
            "flash": flash,
            "reports": _list_reports()[:5],
        },
    )
    _clear_flash(response)
    return response


@app.get("/reports", response_class=HTMLResponse)
async def reports_list(request: Request):
    flash = _get_flash(request)
    response = templates.TemplateResponse(
        "reports_list.html",
        {"request": request, "reports": _list_reports(), "flash": flash},
    )
    _clear_flash(response)
    return response


@app.get("/reports/{date_str}", response_class=HTMLResponse)
async def view_report(request: Request, date_str: str):
    path = REPORTS_DIR / f"report_{date_str}.md"
    if not path.exists():
        return HTMLResponse("<h1>Report not found</h1>", status_code=404)
    report_html = _render_md_file(path)
    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "report_html": report_html,
            "flash": None,
            "reports": _list_reports()[:5],
        },
    )


@app.get("/settings", response_class=HTMLResponse)
async def settings_get(request: Request):
    cfg = get_full_config()
    flash = _get_flash(request)
    response = templates.TemplateResponse(
        "settings.html",
        {"request": request, "cfg": cfg, "flash": flash},
    )
    _clear_flash(response)
    return response


@app.post("/settings")
async def settings_post(
    request: Request,
    balance: Annotated[float, Form()],
    rate: Annotated[float, Form()],
    remaining_months: Annotated[int, Form()],
    new_term_months: Annotated[int, Form()],
    closing_costs: Annotated[float, Form()],
    break_even_threshold_months: Annotated[int, Form()],
    recipient: Annotated[str, Form()],
    smtp_host: Annotated[str, Form()],
    smtp_port: Annotated[int, Form()],
    smtp_user: Annotated[str, Form()],
    first_payment_date: Annotated[str, Form()] = "",
    payment_date: Annotated[list[str], Form()] = [],
    payment_amount: Annotated[list[float], Form()] = [],
    smtp_password: Annotated[str, Form()] = "",
    fred_api_key: Annotated[str, Form()] = "",
):
    try:
        fpd = date.fromisoformat(first_payment_date) if first_payment_date else None
        payments = [
            {"date": date.fromisoformat(d), "amount": amount}
            for d, amount in zip(payment_date, payment_amount)
            if d
        ]
    except ValueError:
        resp = RedirectResponse("/settings", status_code=303)
        _flash(resp, "Invalid date format (expected YYYY-MM-DD).", "error")
        return resp
    payments.sort(key=lambda p: p["date"])
    if payments and not fpd:
        resp = RedirectResponse("/settings", status_code=303)
        _flash(resp, "First Payment Date is required when principal-only payments are set.", "error")
        return resp

    cfg = load_config()
    cfg["loan"]["balance"] = balance
    cfg["loan"]["rate"] = rate / 100 if rate > 1 else rate
    cfg["loan"]["remaining_months"] = remaining_months
    if fpd:
        cfg["loan"]["first_payment_date"] = fpd
    else:
        cfg["loan"].pop("first_payment_date", None)
    if payments:
        cfg["principal_payments"] = payments
    else:
        cfg.pop("principal_payments", None)
    cfg["refinance"]["new_term_months"] = new_term_months
    cfg["refinance"]["closing_costs"] = closing_costs
    cfg["refinance"]["break_even_threshold_months"] = break_even_threshold_months
    cfg["email"]["recipient"] = recipient
    cfg["email"]["smtp_host"] = smtp_host
    cfg["email"]["smtp_port"] = smtp_port
    cfg["email"]["smtp_user"] = smtp_user
    save_config(cfg)
    if smtp_password:
        save_secret("SMTP_PASSWORD", smtp_password, ENV_PATH)
    if fred_api_key:
        save_secret("FRED_API_KEY", fred_api_key, ENV_PATH)

    resp = RedirectResponse("/settings", status_code=303)
    _flash(resp, "Settings saved successfully.", "success")
    return resp


@app.post("/test-smtp")
async def test_smtp(
    smtp_host: Annotated[str, Form()],
    smtp_port: Annotated[int, Form()],
    smtp_user: Annotated[str, Form()],
    smtp_password: Annotated[str, Form()] = "",
):
    from src.config import load_secrets
    if not smtp_password:
        smtp_password = load_secrets().get("SMTP_PASSWORD", "")
    ok, msg = test_smtp_connection({
        "smtp_host": smtp_host,
        "smtp_port": smtp_port,
        "smtp_user": smtp_user,
        "smtp_password": smtp_password,
    })
    kind = "success" if ok else "error"
    resp = RedirectResponse("/settings", status_code=303)
    _flash(resp, f"SMTP test: {msg}", kind)
    return resp


def _do_run():
    import main as m
    try:
        m.run(dry_run=False)
    except SystemExit:
        pass
    except Exception as exc:
        import logging
        logging.getLogger(__name__).error("Background run failed: %s", exc)


@app.post("/run")
async def trigger_run(background_tasks: BackgroundTasks):
    if _run_lock.locked():
        resp = RedirectResponse("/", status_code=303)
        _flash(resp, "A check is already in progress.", "warning")
        return resp
    background_tasks.add_task(_run_with_lock)
    resp = RedirectResponse("/", status_code=303)
    _flash(resp, "Rate check started in the background. Refresh in a moment.", "info")
    return resp


def _run_with_lock():
    with _run_lock:
        _do_run()


@app.exception_handler(404)
async def not_found(request: Request, exc):
    return templates.TemplateResponse(
        "error.html",
        {"request": request, "code": 404, "message": "Page not found"},
        status_code=404,
    )


@app.exception_handler(500)
async def server_error(request: Request, exc):
    return templates.TemplateResponse(
        "error.html",
        {"request": request, "code": 500, "message": "Internal server error"},
        status_code=500,
    )
