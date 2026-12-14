"""
QR Bridge Route
Kullanıcıları QR kod taramasından sonra Chrome tarayıcısına yönlendirmek için kullanılır.
"""

from typing import Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Query
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

router = APIRouter(tags=["web"])
templates = Jinja2Templates(directory="backend/web/templates")


def safe_target(target: Optional[str], base_url: str) -> str:
    """Hedefi bu sitenin tam adresine çevirir; uygun olmayan hedef panele gider."""
    base = base_url.rstrip("/")
    fallback = f"{base}/web/dashboard"
    if not target or "\\" in target or "@" in target or not target.isprintable():
        return fallback
    try:
        parts = urlsplit(target)
    except ValueError:
        return fallback
    if parts.scheme or parts.netloc:
        same_site = (
            parts.scheme in ("http", "https")
            and parts.netloc.lower() == urlsplit(base).netloc.lower()
        )
        return target if same_site else fallback
    return f"{base}/{target.lstrip('/')}"


@router.get("/qr-bridge", response_class=HTMLResponse)
async def qr_bridge(request: Request, target: str | None = Query(None)):
    """
    QR Kod köprü sayfası.
    Kullanıcı QR kodu okuttuğunda (Instagram, iOS Camera vb.) eğer Chrome değilse,
    bu sayfa JS ile intent/scheme kullanarak Chrome'u açmaya zorlar.
    
    Örnek Kullanım:
    https://site.com/web/qr-bridge?target=/web/subscription/123
    """
    
    # request.base_url protokol+host+port döner (örn: http://localhost:8000/)
    target_url = safe_target(target, str(request.base_url))

    return templates.TemplateResponse(
        "qr_bridge.html",
        {
            "request": request,
            "target_url": target_url
        }
    )
