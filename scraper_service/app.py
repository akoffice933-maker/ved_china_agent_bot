"""Self-hosted микросервис парсинга 1688 / Alibaba / Taobao / Made-in-China.

Стек (коммерчески безопасные лицензии — Apache-2.0 / BSD-3-Clause):
  - Tier 1: `curl_cffi` (Apache-2.0) — TLS/JA3 + HTTP/2/3 impersonation Chrome
  - Tier 2: `patchright` (Apache-2.0) — пропатченный Playwright без утечки CDP Runtime.enable
            + опциональный persistent `storage_state.json` для сохранённой сессии 1688/Taobao
  - Extractor: `extruct` (BSD-3-Clause) — JSON-LD / Microdata / OpenGraph

Совместим с контрактом Tier 4 `core/product_parser.py`:
  GET  /scrape?url=...&api_key=...&render_js=true   -> HTML (text/html)
  POST /scrape  {"url": "...", "render_js": false}  -> JSON {engine, status, html, structured}
  GET  /health                                       -> {"status": "ok", ...}
"""
from __future__ import annotations

import asyncio
import hmac
import ipaddress
import logging
import os
import socket
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Awaitable
from urllib.parse import urljoin, urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

logger = logging.getLogger("ved_scraper_service")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())

AUTH_TOKEN = os.getenv("SCRAPER_SERVICE_TOKEN", "").strip()
STORAGE_STATE_PATH = os.getenv("PLAYWRIGHT_STORAGE_STATE", "/data/storage_state.json").strip()
RATE_LIMIT_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MIN", "30"))
MAX_BYTES = 2 * 1024 * 1024
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_ANTIBOT_MARKERS = (
    "baxia-dialog", "x5sec", "punish", "sec.1688.com", "login.taobao.com",
    "captcha", "cf-browser-verification", "just a moment...", "请拖动滑块", "验证码",
)
_RATE_BUCKETS: dict[str, list[float]] = defaultdict(list)

app = FastAPI(title="VED China Scraper Service (curl_cffi + Patchright + extruct)", version="1.0.0")


class ScrapeRequest(BaseModel):
    url: str
    render_js: bool = False
    timeout_sec: float = 20.0
    wait_selector: str | None = None


def _is_forbidden_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_target_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError("Разрешены только http:// и https://")
    host = parsed.hostname
    if not host:
        raise ValueError("Некорректный хост")
    low = host.lower()
    if low in ("localhost", "localhost.localdomain") or low.endswith((".local", ".internal")):
        raise ValueError("Внутренние хосты запрещены (SSRF-защита)")
    try:
        if _is_forbidden_ip(host):
            raise ValueError("Приватные/loopback IP запрещены (SSRF-защита)")
    except ValueError as exc:
        if "SSRF" in str(exc):
            raise
        try:
            for info in socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM):
                if _is_forbidden_ip(str(info[4][0])):
                    raise ValueError(f"Хост {host} указывает на внутренний IP (SSRF-защита)")
        except OSError:
            pass
    return url.strip()


def _check_auth(request: Request, query_key: str = "") -> None:
    if not AUTH_TOKEN:
        return
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else (query_key or request.headers.get("x-api-key", ""))
    if not hmac.compare_digest(token, AUTH_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid or missing SCRAPER_SERVICE_TOKEN")


def _check_rate_limit(domain: str) -> None:
    now = time.monotonic()
    # Ограничиваем размер таблицы доменов (защита от утечки памяти при переборе случайных хостов)
    if len(_RATE_BUCKETS) > 2048:
        stale = [k for k, v in _RATE_BUCKETS.items() if not v or now - v[-1] >= 60.0]
        for k in stale:
            _RATE_BUCKETS.pop(k, None)
    bucket = [t for t in _RATE_BUCKETS[domain] if now - t < 60.0]
    if len(bucket) >= RATE_LIMIT_PER_MIN:
        raise HTTPException(status_code=429, detail=f"Rate limit exceeded for {domain}")
    bucket.append(now)
    _RATE_BUCKETS[domain] = bucket


def _looks_blocked(status: int, html: str) -> bool:
    if status in (403, 429, 503):
        return True
    low = html[:50000].lower()
    return any(m in low for m in _ANTIBOT_MARKERS)


def _extract_structured(html: str, url: str) -> dict[str, Any]:
    try:
        import extruct  # type: ignore
        return extruct.extract(html, base_url=url, syntaxes=["json-ld", "microdata", "opengraph"], errors="ignore")
    except Exception:
        return {}


async def _tier1_curl_cffi(url: str, timeout_sec: float) -> tuple[int, str, str]:
    cur_url = validate_target_url(url)
    try:
        from curl_cffi.requests import AsyncSession  # type: ignore
        async with AsyncSession(impersonate="chrome", timeout=timeout_sec) as s:
            for _ in range(6):
                r = await s.get(cur_url, allow_redirects=False)
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    cur_url = validate_target_url(urljoin(cur_url, str(r.headers["location"])))
                    continue
                return r.status_code, r.text[:MAX_BYTES], "curl_cffi"
            return 310, "", "curl_cffi"
    except ImportError:
        import httpx
        async with httpx.AsyncClient(timeout=timeout_sec, follow_redirects=False, headers={"User-Agent": USER_AGENT}) as c:
            for _ in range(6):
                r = await c.get(cur_url)
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    cur_url = validate_target_url(urljoin(cur_url, str(r.headers["location"])))
                    continue
                return r.status_code, r.text[:MAX_BYTES], "httpx"
            return 310, "", "httpx"


async def _tier2_patchright(url: str, timeout_sec: float, wait_selector: str | None = None) -> tuple[int, str, str]:
    try:
        from patchright.async_api import async_playwright  # type: ignore
        engine_name = "patchright"
    except ImportError:
        from playwright.async_api import async_playwright  # type: ignore
        engine_name = "playwright"

    state_file = Path(STORAGE_STATE_PATH)
    ctx_kwargs: dict[str, Any] = {
        "user_agent": USER_AGENT,
        "viewport": {"width": 1366, "height": 900},
        "locale": "zh-CN",
    }
    if await asyncio.to_thread(state_file.exists):
        ctx_kwargs["storage_state"] = str(state_file)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            ctx = await browser.new_context(**ctx_kwargs)
            page = await ctx.new_page()

            async def _ssrf_and_media_guard(route: Any) -> None:
                req_url = route.request.url
                if req_url.lower().endswith((".mp4", ".webm", ".woff2", ".ttf")):
                    await route.abort()
                    return
                try:
                    validate_target_url(req_url)
                except ValueError:
                    await route.abort()
                    return
                await route.continue_()

            await page.route("**/*", _ssrf_and_media_guard)
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=int(timeout_sec * 1000))
            if wait_selector:
                try:
                    await page.wait_for_selector(wait_selector, timeout=4000)
                except Exception as exc:
                    logger.debug("wait_selector timeout for %s: %s", wait_selector, exc)
            await asyncio.sleep(1.2)
            html_out = (await page.content())[:MAX_BYTES]
            status = resp.status if resp else 200
            return status, html_out, engine_name
        finally:
            await browser.close()


async def run_scrape_pipeline(
    url: str,
    *,
    render_js: bool = False,
    timeout_sec: float = 20.0,
    wait_selector: str | None = None,
    tier1_fn: Callable[[str, float], Awaitable[tuple[int, str, str]]] | None = None,
    tier2_fn: Callable[[str, float, str | None], Awaitable[tuple[int, str, str]]] | None = None,
) -> dict[str, Any]:
    clean_url = validate_target_url(url)
    t1 = tier1_fn or _tier1_curl_cffi
    t2 = tier2_fn or _tier2_patchright

    status, html, engine = 0, "", "none"
    if not render_js:
        try:
            status, html, engine = await t1(clean_url, timeout_sec)
        except Exception as exc:
            logger.warning("Tier 1 error for %s: %s", clean_url, exc)

    blocked = (not html) or _looks_blocked(status, html)
    if render_js or blocked:
        try:
            s2, h2, e2 = await t2(clean_url, timeout_sec, wait_selector)
            if h2 and (not _looks_blocked(s2, h2) or not html):
                status, html, engine = s2, h2, e2
                blocked = _looks_blocked(status, html)
        except Exception as exc:
            logger.warning("Tier 2 browser error for %s: %s", clean_url, exc)

    return {
        "url": clean_url,
        "status": status or 502,
        "engine": engine,
        "blocked": blocked,
        "html": html,
        "structured": _extract_structured(html, clean_url) if html else {},
    }


def _has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "engines": {
            "curl_cffi": _has_module("curl_cffi"),
            "patchright": _has_module("patchright"),
            "playwright": _has_module("playwright"),
            "extruct": _has_module("extruct"),
        },
        "storage_state_loaded": await asyncio.to_thread(Path(STORAGE_STATE_PATH).exists),
    }


@app.get("/scrape", response_class=HTMLResponse)
async def scrape_get(
    request: Request,
    url: str = Query(..., min_length=8),
    api_key: str = Query(""),
    render_js: bool = Query(False),
) -> HTMLResponse:
    """Совместимость с контрактом Tier 4 бота (SCRAPER_API_URL + SCRAPER_API_KEY)."""
    _check_auth(request, api_key)
    try:
        clean_url = validate_target_url(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _check_rate_limit(urlparse(clean_url).hostname or "unknown")
    res = await run_scrape_pipeline(clean_url, render_js=render_js)
    return HTMLResponse(
        content=res["html"],
        status_code=200 if not res["blocked"] else (res["status"] if res["status"] >= 400 else 429),
        headers={"X-Scraper-Engine": res["engine"], "X-Scraper-Blocked": str(res["blocked"]).lower()},
    )


@app.post("/scrape")
async def scrape_post(request: Request, body: ScrapeRequest) -> JSONResponse:
    _check_auth(request)
    try:
        clean_url = validate_target_url(body.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _check_rate_limit(urlparse(clean_url).hostname or "unknown")
    res = await run_scrape_pipeline(
        clean_url,
        render_js=body.render_js,
        timeout_sec=body.timeout_sec,
        wait_selector=body.wait_selector,
    )
    return JSONResponse(content=res)


class RfCompareRequest(BaseModel):
    query: str
    limit: int = 12


@app.post("/rf-compare")
async def rf_compare_endpoint(request: Request, body: RfCompareRequest) -> JSONResponse:
    """RU VPS воркер для обхода антибота WB/Ozon (собирает карточки через curl_cffi / Patchright)."""
    _check_auth(request)
    _check_rate_limit("rf-compare")
    import sys
    parent = str(Path(__file__).resolve().parent.parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)
    from core.price_compare_rf import compare_rf_marketplaces

    report = await compare_rf_marketplaces(body.query, limit_per_mp=min(max(1, body.limit), 25), use_cache=False)
    return JSONResponse(content=report)
