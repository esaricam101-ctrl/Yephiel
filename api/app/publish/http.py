"""Platform API'leri için ortak HTTP yardımcıları ve hata türleri."""
from __future__ import annotations

import httpx

transport: httpx.BaseTransport | None = None  # testler sahte bir aktarım koyar


def client(timeout: float = 60) -> httpx.Client:
    return httpx.Client(timeout=timeout, transport=transport, follow_redirects=True)


class PublishError(RuntimeError):
    """Kalıcı hata: tekrar denemek işe yaramaz (ör. bağlantı düştü, dosya uygun değil)."""


class RetryLater(RuntimeError):
    """Geçici hata: biraz sonra tekrar denenir (en fazla 3 kez)."""


class NotConnected(RuntimeError):
    """Hesap bağlı değil: dosya sana gelir, elle yüklersin."""


META_RETRY_CODES = {1, 2, 4, 17, 32, 341, 368, 613, 9007}


def meta_json(r: httpx.Response) -> dict:
    try:
        data = r.json()
    except ValueError:
        data = {}
    err = data.get("error") if isinstance(data, dict) else None
    if err or r.status_code >= 400:
        err = err or {}
        msg = err.get("error_user_msg") or err.get("message") or r.text[:300]
        code = err.get("code")
        if code == 190:
            raise PublishError(f"Meta bağlantısının süresi doldu, /baglan ile yeniden bağlan ({msg})")
        if code in META_RETRY_CODES or err.get("is_transient") or r.status_code >= 500:
            raise RetryLater(f"Meta: {msg}")
        raise PublishError(f"Meta: {msg}")
    return data


def google_json(r: httpx.Response) -> dict:
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400:
        err = (data.get("error") or {}) if isinstance(data, dict) else {}
        msg = err.get("message") if isinstance(err, dict) else str(err)
        msg = msg or r.text[:300]
        if r.status_code in (429, 500, 502, 503, 504) or "quota" in msg.lower():
            raise RetryLater(f"YouTube: {msg}")
        if r.status_code == 401 or data.get("error") == "invalid_grant":
            raise PublishError(f"YouTube bağlantısı düştü, /baglan ile yeniden bağlan ({msg})")
        raise PublishError(f"YouTube: {msg}")
    return data


def tiktok_json(r: httpx.Response) -> dict:
    try:
        data = r.json()
    except ValueError:
        data = {}
    err = data.get("error") or {}
    code = err.get("code", "ok") if isinstance(err, dict) else "ok"
    if r.status_code >= 400 or code not in ("ok", "", None):
        msg = (err.get("message") if isinstance(err, dict) else "") or r.text[:300]
        if r.status_code == 429 or code in ("rate_limit_exceeded", "internal_error") or r.status_code >= 500:
            raise RetryLater(f"TikTok: {code} {msg}")
        if code in ("access_token_invalid", "scope_not_authorized"):
            raise PublishError(f"TikTok bağlantısı yetersiz, /baglan ile yeniden bağlan ({code})")
        raise PublishError(f"TikTok: {code} {msg}")
    return data
