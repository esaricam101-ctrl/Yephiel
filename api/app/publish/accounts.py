"""Platform hesaplarını bağlama (resmi OAuth girişleri) ve anahtarların yenilenmesi.

Akış (telefondan): bot sana bir bağlantı verir (/baglan) -> platformun kendi giriş sayfasında izin verirsin ->
platform seni sunucuya geri yollar -> sunucu anahtarı veritabanına yazar. Şifren hiçbir yerde tutulmaz.

  meta    : tek girişle Instagram (profesyonel hesap) + Facebook sayfası. Sayfa anahtarı süresizdir.
  youtube : Google girişi. Yenileme anahtarıyla erişim anahtarı her saat kendiliğinden yenilenir.
  tiktok  : TikTok girişi. Erişim anahtarı 24 saatte bir kendiliğinden yenilenir (yenileme anahtarı 1 yıl).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from . import http
from .http import PublishError

PROVIDERS = ("meta", "youtube", "tiktok")
PLATFORM_PROVIDER = {"instagram": "meta", "facebook": "meta", "youtube": "youtube", "tiktok": "tiktok"}
PROVIDER_TR = {"meta": "Instagram + Facebook", "youtube": "YouTube", "tiktok": "TikTok"}

META_SCOPES = ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "read_insights",
               "instagram_basic", "instagram_content_publish", "instagram_manage_insights",
               "business_management"]
GOOGLE_SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
                 "https://www.googleapis.com/auth/youtube.readonly"]
TIKTOK_API = "https://open.tiktokapis.com"


def graph(path: str = "") -> str:
    return f"https://graph.facebook.com/{settings.graph_version}/{path.lstrip('/')}"


def tiktok_scopes() -> list[str]:
    post = "video.publish" if settings.tiktok_mode == "direct" else "video.upload"
    return ["user.info.basic", "user.info.stats", "video.list", post]


def configured(provider: str) -> bool:
    return {
        "meta": bool(settings.meta_app_id and settings.meta_app_secret),
        "youtube": bool(settings.google_client_id and settings.google_client_secret),
        "tiktok": bool(settings.tiktok_client_key and settings.tiktok_client_secret),
    }.get(provider, False)


# ---------- imzalı bağlantı (sadece sahibi başlatabilsin) ----------
def _mac(msg: str) -> str:
    return hmac.new(settings.admin_token.encode(), msg.encode(), hashlib.sha256).hexdigest()[:32]


def sign(provider: str, cid: str, ttl: int = 3600) -> str:
    msg = f"{provider}|{cid}|{int(time.time()) + ttl}"
    return base64.urlsafe_b64encode(msg.encode()).decode().rstrip("=") + "." + _mac(msg)


def verify(token: str) -> tuple[str, str]:
    try:
        body, mac = token.rsplit(".", 1)
        msg = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode()
        provider, cid, exp = msg.split("|")
    except (ValueError, UnicodeDecodeError) as e:
        raise PublishError("Bağlantı geçersiz") from e
    if not hmac.compare_digest(mac, _mac(msg)):
        raise PublishError("Bağlantı geçersiz")
    if int(exp) < time.time():
        raise PublishError("Bağlantının süresi doldu; botta /baglan yazıp yenisini al")
    return provider, cid


def redirect_uri(provider: str) -> str:
    return f"{settings.public_url}/oauth/{provider}/callback"


def connect_url(provider: str, cid: str) -> str:
    return f"{settings.public_url}/connect/{provider}?t={sign(provider, cid)}"


def authorize_url(provider: str, state: str) -> str:
    if not configured(provider):
        raise PublishError(f"{PROVIDER_TR.get(provider, provider)} uygulama anahtarları girilmemiş (docs/FAZ4.md)")
    if provider == "meta":
        q = {"client_id": settings.meta_app_id, "redirect_uri": redirect_uri("meta"), "state": state,
             "response_type": "code", "scope": ",".join(META_SCOPES)}
        return f"https://www.facebook.com/{settings.graph_version}/dialog/oauth?{urlencode(q)}"
    if provider == "youtube":
        q = {"client_id": settings.google_client_id, "redirect_uri": redirect_uri("youtube"), "state": state,
             "response_type": "code", "scope": " ".join(GOOGLE_SCOPES), "access_type": "offline",
             "prompt": "consent", "include_granted_scopes": "true"}
        return f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(q)}"
    if provider == "tiktok":
        q = {"client_key": settings.tiktok_client_key, "redirect_uri": redirect_uri("tiktok"), "state": state,
             "response_type": "code", "scope": ",".join(tiktok_scopes())}
        return f"https://www.tiktok.com/v2/auth/authorize/?{urlencode(q)}"
    raise PublishError("Bilinmeyen platform")


# ---------- kayıt ----------
def get(db: Session, cid: str, provider: str) -> models.Account | None:
    return db.scalar(select(models.Account).where(models.Account.character_id == cid,
                                                  models.Account.provider == provider))


def save(db: Session, cid: str, provider: str, name: str, data: dict) -> models.Account:
    acc = get(db, cid, provider)
    if acc is None:
        acc = models.Account(character_id=cid, provider=provider, name=name, data=data)
        db.add(acc)
    else:
        acc.name, acc.data = name, data
        acc.connected_at = datetime.now(timezone.utc)
    db.flush()
    return acc


def update_data(acc: models.Account, **changes) -> None:
    acc.data = {**(acc.data or {}), **changes}


def status(db: Session, cid: str) -> list[dict]:
    out = []
    for p in PROVIDERS:
        acc = get(db, cid, p)
        d = (acc.data or {}) if acc else {}
        out.append({
            "provider": p, "label": PROVIDER_TR[p], "configured": configured(p), "connected": acc is not None,
            "name": acc.name if acc else "", "problem": d.get("problem", ""),
            "connected_at": acc.connected_at.isoformat() if acc else None,
            "connect_url": connect_url(p, cid) if configured(p) else None,
            "redirect_uri": redirect_uri(p),
        })
    return out


def disconnect(db: Session, cid: str, provider: str) -> bool:
    acc = get(db, cid, provider)
    if acc is None:
        return False
    db.delete(acc)
    return True


# ---------- girişi tamamla ----------
def finish(db: Session, provider: str, cid: str, code: str) -> models.Account:
    if provider == "meta":
        return _finish_meta(db, cid, code)
    if provider == "youtube":
        return _finish_youtube(db, cid, code)
    if provider == "tiktok":
        return _finish_tiktok(db, cid, code)
    raise PublishError("Bilinmeyen platform")


def _finish_meta(db: Session, cid: str, code: str) -> models.Account:
    with http.client() as c:
        short = http.meta_json(c.get(graph("oauth/access_token"), params={
            "client_id": settings.meta_app_id, "client_secret": settings.meta_app_secret,
            "redirect_uri": redirect_uri("meta"), "code": code}))["access_token"]
        long_user = http.meta_json(c.get(graph("oauth/access_token"), params={
            "grant_type": "fb_exchange_token", "client_id": settings.meta_app_id,
            "client_secret": settings.meta_app_secret, "fb_exchange_token": short}))["access_token"]
        # Uzun ömürlü kullanıcı anahtarından alınan sayfa anahtarlarının süresi dolmaz.
        pages = http.meta_json(c.get(graph("me/accounts"), params={
            "fields": "id,name,access_token,instagram_business_account{id,username}", "limit": 100,
            "access_token": long_user})).get("data", [])
    if not pages:
        raise PublishError("Facebook sayfası bulunamadı. Girişte Yephiel'in sayfasını seçtiğinden emin ol.")
    page = next((p for p in pages if p["id"] == settings.meta_page_id), None)
    page = page or next((p for p in pages if p.get("instagram_business_account")), pages[0])
    ig = page.get("instagram_business_account") or {}
    data = {"page_id": page["id"], "page_name": page.get("name", ""), "page_token": page["access_token"],
            "ig_id": ig.get("id", ""), "ig_username": ig.get("username", ""),
            "pages": [{"id": p["id"], "name": p.get("name", "")} for p in pages]}
    name = (f"Instagram @{data['ig_username']} · " if data["ig_id"] else "Instagram bağlı değil · ") + \
        f"Facebook: {data['page_name']}"
    return save(db, cid, "meta", name, data)


def _finish_youtube(db: Session, cid: str, code: str) -> models.Account:
    with http.client() as c:
        tok = http.google_json(c.post("https://oauth2.googleapis.com/token", data={
            "code": code, "client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
            "redirect_uri": redirect_uri("youtube"), "grant_type": "authorization_code"}))
        if not tok.get("refresh_token"):
            raise PublishError("Google yenileme anahtarı vermedi. myaccount.google.com/permissions'tan uygulamayı "
                               "kaldırıp tekrar bağlan.")
        ch = http.google_json(c.get("https://www.googleapis.com/youtube/v3/channels", params={
            "part": "snippet", "mine": "true"}, headers={"Authorization": f"Bearer {tok['access_token']}"}))
    items = ch.get("items") or []
    if not items:
        raise PublishError("Bu Google hesabında YouTube kanalı yok. Önce YouTube uygulamasından kanal oluştur.")
    data = {"access_token": tok["access_token"], "refresh_token": tok["refresh_token"],
            "expires_at": time.time() + int(tok.get("expires_in", 3600)) - 120,
            "channel_id": items[0]["id"], "channel_title": items[0]["snippet"].get("title", "")}
    return save(db, cid, "youtube", f"YouTube: {data['channel_title']}", data)


def _finish_tiktok(db: Session, cid: str, code: str) -> models.Account:
    with http.client() as c:
        tok = http.tiktok_json(c.post(f"{TIKTOK_API}/v2/oauth/token/", data={
            "client_key": settings.tiktok_client_key, "client_secret": settings.tiktok_client_secret,
            "code": code, "grant_type": "authorization_code", "redirect_uri": redirect_uri("tiktok")}))
        info = http.tiktok_json(c.get(f"{TIKTOK_API}/v2/user/info/", params={
            "fields": "open_id,display_name,username"},
            headers={"Authorization": f"Bearer {tok['access_token']}"}))
    user = (info.get("data") or {}).get("user") or {}
    data = {"access_token": tok["access_token"], "refresh_token": tok.get("refresh_token", ""),
            "expires_at": time.time() + int(tok.get("expires_in", 86400)) - 300,
            "open_id": tok.get("open_id", user.get("open_id", "")), "scope": tok.get("scope", ""),
            "username": user.get("username", ""), "display_name": user.get("display_name", "")}
    label = f"@{data['username']}" if data["username"] else data["display_name"]
    return save(db, cid, "tiktok", f"TikTok: {label}", data)


# ---------- anahtar yenileme ----------
def youtube_token(acc: models.Account) -> str:
    d = acc.data or {}
    if d.get("access_token") and d.get("expires_at", 0) > time.time():
        return d["access_token"]
    with http.client() as c:
        tok = http.google_json(c.post("https://oauth2.googleapis.com/token", data={
            "client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
            "refresh_token": d.get("refresh_token", ""), "grant_type": "refresh_token"}))
    update_data(acc, access_token=tok["access_token"], problem="",
                expires_at=time.time() + int(tok.get("expires_in", 3600)) - 120)
    return tok["access_token"]


def tiktok_token(acc: models.Account) -> str:
    d = acc.data or {}
    if d.get("access_token") and d.get("expires_at", 0) > time.time():
        return d["access_token"]
    with http.client() as c:
        tok = http.tiktok_json(c.post(f"{TIKTOK_API}/v2/oauth/token/", data={
            "client_key": settings.tiktok_client_key, "client_secret": settings.tiktok_client_secret,
            "grant_type": "refresh_token", "refresh_token": d.get("refresh_token", "")}))
    update_data(acc, access_token=tok["access_token"], problem="",
                refresh_token=tok.get("refresh_token", d.get("refresh_token", "")),
                expires_at=time.time() + int(tok.get("expires_in", 86400)) - 300)
    return tok["access_token"]
