"""Faz 4 uçları: hesap bağlama, yayın sırası, analitik + platform başvurularında istenen herkese açık sayfalar."""
from __future__ import annotations

import html
import logging
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..character import active_ids
from ..config import settings
from ..db import SessionLocal, get_db
from ..visual import service as vs
from . import accounts, analytics, service
from .http import PublishError, RetryLater

log = logging.getLogger("yephiel.publish")
router = APIRouter(prefix="/api")      # giriş anahtarı ister
public = APIRouter(include_in_schema=False)  # platform girişi dönüşleri ve yasal sayfalar


def _job(db: Session, job_id: int) -> models.ContentJob:
    job = db.get(models.ContentJob, job_id)
    if job is None:
        raise HTTPException(404, "İş bulunamadı")
    return job


# ---------- arka plan: her dakika yayın sırası, birkaç saatte bir istatistik ----------
_last = {"msg": "", "metrics": 0.0}
AFTER_MINUTE: list = []  # Faz 5: her dakika çağrılan ek adımlar (bekçi)


def tick_once(character_id: str = "yephiel") -> dict:
    with SessionLocal() as db:
        try:
            r = service.tick(db, character_id)
            _last["msg"] = ""
            return r
        except Exception as e:
            db.rollback()
            msg = str(e)[:500]
            log.warning("yayın sırası: %s", msg)
            if msg != _last["msg"]:
                _last["msg"] = msg
                vs.event(db, character_id, "publish_error", f"Yayın sırası: {msg}")
                db.commit()
            return {"state": "error", "error": msg}


def metrics_once(character_id: str = "yephiel") -> dict:
    with SessionLocal() as db:
        try:
            return analytics.collect(db, character_id)
        except Exception as e:
            log.warning("istatistik: %s", e)
            return {"error": str(e)[:300]}


def start_worker() -> None:
    if not settings.publish_worker:
        return

    def loop():
        while True:
            time.sleep(60)
            ids = active_ids()  # Faz 6: her aktif karakter için
            for cid in ids:
                tick_once(cid)
            if time.time() - _last["metrics"] > settings.metrics_every_hours * 3600:
                _last["metrics"] = time.time()
                for cid in ids:
                    metrics_once(cid)
            for fn in AFTER_MINUTE:  # Faz 5: oto pilot bekçisi
                fn(ids)

    _last["metrics"] = time.time() - settings.metrics_every_hours * 3600 + 600  # ilk ölçüm 10 dk sonra
    threading.Thread(target=loop, name="publisher", daemon=True).start()


# ---------- hesaplar ----------
@router.get("/accounts")
def list_accounts(character_id: str = "yephiel", db: Session = Depends(get_db)):
    return accounts.status(db, character_id)


@router.delete("/accounts/{provider}")
def disconnect(provider: str, character_id: str = "yephiel", db: Session = Depends(get_db)):
    ok = accounts.disconnect(db, character_id, provider)
    if ok:
        vs.event(db, character_id, "account_disconnected", accounts.PROVIDER_TR.get(provider, provider))
    db.commit()
    return {"ok": ok}


# ---------- yayın ----------
@router.get("/publish/status")
def publish_status(character_id: str = "yephiel", db: Session = Depends(get_db)):
    return service.overview(db, character_id)


@router.get("/posts")
def list_posts(job_id: int | None = None, status: str | None = None, character_id: str = "yephiel",
               limit: int = Query(50, le=200), db: Session = Depends(get_db)):
    q = select(models.Post).where(models.Post.character_id == character_id)
    if job_id is not None:
        q = q.where(models.Post.job_id == job_id)
    if status:
        q = q.where(models.Post.status == status)
    return [service.post_dict(p) for p in db.scalars(q.order_by(models.Post.id.desc()).limit(limit))]


class Actor(BaseModel):
    actor: str = "panel"


@router.post("/jobs/{job_id}/publish")
def publish_job(job_id: int, body: Actor = Actor(), db: Session = Depends(get_db)):
    """Onaylı içeriği hemen yayınlar; hata almış yayınları yeniden dener."""
    job = _job(db, job_id)
    try:
        posts = service.publish_now(db, job, body.actor)
    except PublishError as e:
        raise HTTPException(409, str(e)) from e
    if not posts:
        db.commit()
        raise HTTPException(409, job.note or "Yayınlanacak bir şey yok")
    db.commit()
    tick_once(job.character_id)  # beklemeden ilk adımı at
    return {"job_id": job.id, "posts": [service.post_dict(p) for p in db.scalars(
        select(models.Post).where(models.Post.job_id == job.id))]}


@router.post("/jobs/{job_id}/unschedule")
def unschedule(job_id: int, body: Actor = Actor(), db: Session = Depends(get_db)):
    job = _job(db, job_id)
    n = service.cancel(db, job, body.actor)
    db.commit()
    return {"cancelled": n, "status": job.status}


@router.post("/publish/tick")
def publish_tick(character_id: str = "yephiel"):
    return tick_once(character_id)


# ---------- analitik ----------
@router.get("/analytics")
def analytics_view(days: int = Query(30, ge=1, le=365), character_id: str = "yephiel",
                   db: Session = Depends(get_db)):
    return analytics.overview(db, character_id, days)


@router.post("/analytics/collect")
def analytics_collect(character_id: str = "yephiel"):
    return metrics_once(character_id)


@router.post("/analytics/report")
def analytics_report(body: Actor = Actor(actor="n8n"), character_id: str = "yephiel",
                     db: Session = Depends(get_db)):
    metrics_once(character_id)
    return analytics.weekly_report(db, character_id, body.actor)


@router.get("/analytics/report")
def analytics_last_report(character_id: str = "yephiel", db: Session = Depends(get_db)):
    return vs.get_state(db, character_id, "analytics_report") or {"text": "", "at": None}


# ---------- herkese açık: giriş akışı ----------
def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    doc = f"""<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<style>body{{font:17px/1.5 system-ui,sans-serif;max-width:640px;margin:0 auto;padding:24px;background:#f6efe6;
color:#2b2220}}h1{{font:600 24px Georgia,serif;color:#7a2e3a}}</style></head>
<body><h1>{html.escape(title)}</h1>{body}</body></html>"""
    return HTMLResponse(doc, status_code=status)


@public.get("/connect/{provider}")
def connect(provider: str, t: str = ""):
    try:
        p, _cid = accounts.verify(t)
        if p != provider:
            raise PublishError("Bağlantı geçersiz")
        return RedirectResponse(accounts.authorize_url(provider, t), status_code=302)
    except PublishError as e:
        return page("Bağlanamadı", f"<p>{html.escape(str(e))}</p>", 400)


@public.get("/oauth/{provider}/callback")
def oauth_callback(provider: str, code: str = "", state: str = "", error: str = "",
                   error_description: str = "", db: Session = Depends(get_db)):
    try:
        p, cid = accounts.verify(state)
        if p != provider:
            raise PublishError("Bağlantı geçersiz")
        if error or not code:
            raise PublishError(f"İzin verilmedi ({error_description or error or 'kod yok'})")
        acc = accounts.finish(db, provider, cid, code)
        vs.event(db, cid, "account_connected", acc.name)
        db.commit()
    except (PublishError, RetryLater) as e:
        db.rollback()
        return page("Bağlanamadı", f"<p>{html.escape(str(e))}</p><p>Telegram'da /baglan yazıp tekrar dene.</p>",
                    400)
    return page("Bağlandı ✅", f"<p><b>{html.escape(acc.name)}</b></p><p>Bu sayfayı kapatabilirsin. "
                               "Onayladığın içerikler artık buraya otomatik yayınlanacak.</p>")


# ---------- herkese açık: platform başvurularında istenen sayfalar ----------
@public.get("/gizlilik")
def privacy():
    return page("Gizlilik politikası", """
<p>Bu uygulama yalnızca Yephiel adlı yapay zekâ karakterinin kendi sosyal medya hesaplarını yönetmek için
kullanılır. Hesap sahibi tek kişidir; başka kullanıcıya hizmet verilmez.</p>
<p><b>Toplanan veriler:</b> bağlanan hesabın adı, sayfa/kanal numarası, platformun verdiği erişim anahtarları ve
gönderilerin herkese açık istatistikleri (görüntülenme, beğeni, yorum sayısı vb.). Takipçilerin kişisel
verileri toplanmaz, saklanmaz, satılmaz ve kimseyle paylaşılmaz.</p>
<p><b>Saklama:</b> veriler yalnızca hesap sahibinin sunucusunda tutulur. Bağlantı kaldırıldığında anahtarlar
silinir.</p>
<p><b>Silme:</b> verilerinin silinmesi için <a href="/veri-silme">veri silme</a> sayfasına bak.</p>""")


@public.get("/kosullar")
def terms():
    return page("Kullanım koşulları", """
<p>Bu uygulama, sahibinin kendi hesaplarında, kendi onayıyla içerik yayınlaması ve istatistiklerini görmesi
için yazılmış özel bir araçtır. Herkese açık bir hizmet değildir. İçerikler yapay zekâ ile üretilir ve bu
açıkça belirtilir. Platformların kullanım koşullarına ve topluluk kurallarına uyulur.</p>""")


@public.get("/veri-silme")
def data_deletion():
    return page("Veri silme", """
<p>Uygulamanın tuttuğu tek kişisel veri, hesap sahibinin bağladığı hesapların erişim anahtarlarıdır.
Silmek için: Facebook'ta Ayarlar ve gizlilik → Ayarlar → Uygulamalar ve internet siteleri bölümünden,
Google'da myaccount.google.com/permissions adresinden, TikTok'ta Ayarlar → Güvenlik → İzinler bölümünden
uygulamanın erişimini kaldır. Sunucudaki anahtarlar ve istatistikler de hesap sahibinin talebiyle hemen
silinir.</p>""")
