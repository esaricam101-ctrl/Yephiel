"""Analitik: platformların resmi istatistiklerini toplar, panelde gösterir, haftalık yorumlu rapor yazar.

Toplanan sayılar (platform uygulamasında gördüğün sayılarla aynı kaynaktan):
  Instagram : görüntülenme (views), erişim, beğeni, yorum, paylaşım, kaydetme; takipçi sayısı
  Facebook  : Reels oynatma + erişim, beğeni/tepki, yorum, paylaşım; sayfa takipçisi
  YouTube   : görüntülenme, beğeni, yorum; abone sayısı
  TikTok    : görüntülenme, beğeni, yorum, paylaşım; takipçi sayısı
Her ölçüm ayrı satır olarak saklanır; böylece zaman içindeki değişim görülebilir.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..ai import text as text_ai
from ..video import content as video_content
from ..visual import service as vs
from . import accounts, http
from .accounts import TIKTOK_API, graph
from .service import PLATFORM_TR, aware, utcnow

log = logging.getLogger("yephiel.analytics")
FIELDS = ("views", "reach", "likes", "comments", "shares", "saves")
TRACK_DAYS = 60  # bu kadar günden eski gönderilerin sayıları artık güncellenmez


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _add(db: Session, cid: str, platform: str, kind: str, post: models.Post | None, ext: str,
         raw: dict, **vals) -> None:
    db.add(models.Metric(character_id=cid, platform=platform, kind=kind, post_id=post.id if post else None,
                         external_id=ext, raw=raw, **{k: _int(v) for k, v in vals.items()}))


def _insights(data: dict) -> dict:
    out = {}
    for m in data.get("data", []):
        vals = m.get("values") or []
        v = (m.get("total_value") or {}).get("value")
        if v is None and vals:
            v = vals[-1].get("value")
        out[m.get("name")] = v
    return out


# ---------- platform başına ----------
def _meta(db: Session, cid: str, acc: models.Account, posts: list[models.Post]) -> int:
    d = acc.data or {}
    token, n = d.get("page_token"), 0
    with http.client() as c:
        for p in posts:
            try:
                if p.platform == "instagram":
                    ins = _insights(http.meta_json(c.get(graph(f"{p.external_id}/insights"), params={
                        "metric": "views,reach,likes,comments,shares,saved", "access_token": token})))
                    _add(db, cid, "instagram", "post", p, p.external_id, ins, views=ins.get("views"),
                         reach=ins.get("reach"), likes=ins.get("likes"), comments=ins.get("comments"),
                         shares=ins.get("shares"), saves=ins.get("saved"))
                else:
                    _facebook_post(db, cid, c, token, p)
                n += 1
            except (http.PublishError, http.RetryLater, KeyError) as e:
                log.info("meta istatistik %s: %s", p.external_id, e)
        if d.get("ig_id"):
            r = http.meta_json(c.get(graph(d["ig_id"]), params={"fields": "followers_count,media_count",
                                                                "access_token": token}))
            _add(db, cid, "instagram", "account", None, d["ig_id"], r, followers=r.get("followers_count"))
        r = http.meta_json(c.get(graph(d["page_id"]), params={"fields": "followers_count,fan_count",
                                                              "access_token": token}))
        _add(db, cid, "facebook", "account", None, d["page_id"], r,
             followers=r.get("followers_count", r.get("fan_count")))
    return n


def _facebook_post(db: Session, cid: str, c, token: str, p: models.Post) -> None:
    summ = "likes.summary(true).limit(0),comments.summary(true).limit(0)"
    is_video = bool((p.state or {}).get("video_id"))
    fields = summ if is_video else "reactions.summary(true).limit(0),comments.summary(true).limit(0),shares"
    r = http.meta_json(c.get(graph(p.external_id), params={"fields": fields, "access_token": token}))
    likes = ((r.get("likes") or r.get("reactions") or {}).get("summary") or {}).get("total_count")
    comments = ((r.get("comments") or {}).get("summary") or {}).get("total_count")
    shares = (r.get("shares") or {}).get("count")
    views = reach = None
    if is_video:
        try:
            ins = _insights(http.meta_json(c.get(graph(f"{p.external_id}/video_insights"), params={
                "metric": "blue_reels_play_count,post_impressions_unique", "access_token": token})))
            views, reach = ins.get("blue_reels_play_count"), ins.get("post_impressions_unique")
            r["insights"] = ins
        except (http.PublishError, http.RetryLater) as e:
            r["insights_error"] = str(e)[:200]
    _add(db, cid, "facebook", "post", p, p.external_id, r, views=views, reach=reach, likes=likes,
         comments=comments, shares=shares)


def _youtube(db: Session, cid: str, acc: models.Account, posts: list[models.Post]) -> int:
    token = accounts.youtube_token(acc)
    H = {"Authorization": f"Bearer {token}"}
    by = {p.external_id: p for p in posts}
    n = 0
    with http.client() as c:
        ids = list(by)
        for i in range(0, len(ids), 50):
            r = http.google_json(c.get("https://www.googleapis.com/youtube/v3/videos", headers=H, params={
                "part": "statistics", "id": ",".join(ids[i:i + 50])}))
            for it in r.get("items", []):
                s = it.get("statistics") or {}
                _add(db, cid, "youtube", "post", by.get(it["id"]), it["id"], s, views=s.get("viewCount"),
                     likes=s.get("likeCount"), comments=s.get("commentCount"))
                n += 1
        r = http.google_json(c.get("https://www.googleapis.com/youtube/v3/channels", headers=H, params={
            "part": "statistics", "mine": "true"}))
        for it in r.get("items", [])[:1]:
            s = it.get("statistics") or {}
            _add(db, cid, "youtube", "account", None, it["id"], s, followers=s.get("subscriberCount"),
                 views=s.get("viewCount"))
    return n


def _tiktok(db: Session, cid: str, acc: models.Account, posts: list[models.Post]) -> int:
    token = accounts.tiktok_token(acc)
    H = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}
    by = {p.external_id: p for p in posts if p.external_id}
    pending = [p for p in posts if not p.external_id]  # taslak olarak gönderilip sonra paylaşılanlar
    n = 0
    with http.client() as c:
        r = http.tiktok_json(c.post(f"{TIKTOK_API}/v2/video/list/", headers=H, params={
            "fields": "id,title,create_time,share_url,view_count,like_count,comment_count,share_count"},
            json={"max_count": 20}))
        for v in (r.get("data") or {}).get("videos", []):
            vid = str(v["id"])
            post = by.get(vid) or _match_tiktok(pending, v)
            if post is not None and not post.external_id:
                post.external_id, post.url, post.status = vid, v.get("share_url", ""), "published"
                pending.remove(post)
            _add(db, cid, "tiktok", "post", post, vid, v, views=v.get("view_count"), likes=v.get("like_count"),
                 comments=v.get("comment_count"), shares=v.get("share_count"))
            n += 1
        u = http.tiktok_json(c.get(f"{TIKTOK_API}/v2/user/info/", headers=H, params={
            "fields": "follower_count,likes_count,video_count"}))
        user = (u.get("data") or {}).get("user") or {}
        _add(db, cid, "tiktok", "account", None, (acc.data or {}).get("open_id", ""), user,
             followers=user.get("follower_count"), likes=user.get("likes_count"))
    return n


def _match_tiktok(pending: list[models.Post], v: dict) -> models.Post | None:
    """Taslaktan paylaşılan videoyu, gönderdiğimiz yayınla eşleştirir (zaman + açıklamanın başı)."""
    created = datetime.fromtimestamp(int(v.get("create_time") or 0), timezone.utc)
    title = " ".join(str(v.get("title") or "").split())[:40].lower()
    near = []
    for p in pending:
        sent = aware(p.published_at) or aware(p.created_at)
        if sent and sent - timedelta(minutes=5) <= created <= sent + timedelta(days=3):
            cap = " ".join(str((p.state or {}).get("caption_head", "")).split())[:20].lower()
            if cap and cap in title:
                return p
            near.append(p)
    return near[0] if len(near) == 1 else None


COLLECTORS = {"meta": _meta, "youtube": _youtube, "tiktok": _tiktok}


def collect(db: Session, cid: str = "yephiel") -> dict:
    since = utcnow() - timedelta(days=TRACK_DAYS)
    posts = [p for p in db.scalars(select(models.Post).where(
        models.Post.character_id == cid, models.Post.status.in_(("published", "private", "inbox")))).all()
        if (aware(p.published_at) or aware(p.created_at)) >= since]
    result: dict = {}
    for provider, fn in COLLECTORS.items():
        acc = accounts.get(db, cid, provider)
        if acc is None:
            continue
        plats = [k for k, v in accounts.PLATFORM_PROVIDER.items() if v == provider]
        mine = [p for p in posts if p.platform in plats and (p.external_id or p.platform == "tiktok")]
        try:
            result[provider] = fn(db, cid, acc, mine)
            db.commit()
        except Exception as e:  # bir platformun hatası diğerlerini durdurmasın
            db.rollback()
            result[provider] = f"hata: {str(e)[:200]}"
            log.warning("istatistik %s: %s", provider, e)
    vs.set_state(db, cid, "metrics_collected", {"at": vs.now_iso(), "result": result})
    db.commit()
    return result


# ---------- özet ----------
def latest_per_post(db: Session, cid: str) -> dict[int, models.Metric]:
    rows = db.scalars(select(models.Metric).where(models.Metric.character_id == cid,
                                                  models.Metric.kind == "post",
                                                  models.Metric.post_id.is_not(None))
                      .order_by(models.Metric.id)).all()
    return {m.post_id: m for m in rows}


def followers(db: Session, cid: str, days: int) -> dict:
    out = {}
    since = utcnow() - timedelta(days=days)
    rows = db.scalars(select(models.Metric).where(models.Metric.character_id == cid,
                                                  models.Metric.kind == "account")
                      .order_by(models.Metric.id)).all()
    for plat in PLATFORM_TR:
        mine = [m for m in rows if m.platform == plat and m.followers is not None]
        if not mine:
            continue
        old = next((m for m in mine if aware(m.collected_at) >= since), mine[0])
        out[plat] = {"now": mine[-1].followers, "change": mine[-1].followers - old.followers,
                     "at": aware(mine[-1].collected_at).isoformat()}
    return out


def overview(db: Session, cid: str = "yephiel", days: int = 30) -> dict:
    since = utcnow() - timedelta(days=days)
    latest = latest_per_post(db, cid)
    posts = [p for p in db.scalars(select(models.Post).where(models.Post.character_id == cid)).all()
             if p.published_at and aware(p.published_at) >= since]
    jobs = {j.id: j for j in db.scalars(select(models.ContentJob).where(
        models.ContentJob.id.in_({p.job_id for p in posts} or {0})))}
    totals: dict = {}
    items = []
    for p in posts:
        m = latest.get(p.id)
        t = totals.setdefault(p.platform, {"posts": 0, **{f: 0 for f in FIELDS}})
        t["posts"] += 1
        vals = {f: getattr(m, f) if m else None for f in FIELDS}
        for f in FIELDS:
            t[f] += vals[f] or 0
        j = jobs.get(p.job_id)
        items.append({"post_id": p.id, "job_id": p.job_id, "platform": p.platform, "status": p.status,
                      "url": p.url, "topic": j.topic if j else "", "format": j.format if j else "",
                      "published_at": aware(p.published_at).isoformat(), **vals})
    items.sort(key=lambda x: -(x["views"] or 0))
    fmt: dict = {}
    for x in items:
        f = fmt.setdefault(x["format"] or "?", {"posts": 0, "views": 0})
        f["posts"] += 1
        f["views"] += x["views"] or 0
    for f in fmt.values():
        f["avg_views"] = round(f["views"] / f["posts"]) if f["posts"] else 0
    last = vs.get_state(db, cid, "metrics_collected") or {}
    return {"days": days, "totals": totals, "followers": followers(db, cid, days), "by_format": fmt,
            "top": items[:5], "posts": items, "collected_at": last.get("at"),
            "report": vs.get_state(db, cid, "analytics_report")}


def _numbers_text(ov: dict) -> str:
    lines = [f"Son {ov['days']} gün:"]
    for plat, t in ov["totals"].items():
        lines.append(f"- {PLATFORM_TR.get(plat, plat)}: {t['posts']} gönderi, {t['views']} görüntülenme, "
                     f"{t['likes']} beğeni, {t['comments']} yorum, {t['shares']} paylaşım, {t['saves']} kaydetme")
    for plat, f in ov["followers"].items():
        lines.append(f"- {PLATFORM_TR.get(plat, plat)} takipçi: {f['now']} ({f['change']:+d})")
    for fmt, f in ov["by_format"].items():
        lines.append(f"- Format {fmt}: {f['posts']} gönderi, ortalama {f['avg_views']} görüntülenme")
    if ov["top"]:
        lines.append("En iyi gönderiler:")
        for x in ov["top"]:
            lines.append(f"  · {PLATFORM_TR.get(x['platform'], x['platform'])} #{x['job_id']} "
                         f"\"{x['topic'][:60]}\": {x['views'] or 0} görüntülenme, {x['likes'] or 0} beğeni")
    worst = [x for x in ov["posts"] if x["views"] is not None][-3:]
    if len(ov["posts"]) > 5 and worst:
        lines.append("En zayıf gönderiler:")
        for x in worst:
            lines.append(f"  · #{x['job_id']} \"{x['topic'][:60]}\": {x['views'] or 0} görüntülenme")
    return "\n".join(lines)


def weekly_report(db: Session, cid: str, actor: str = "system") -> dict:
    """Analitik ajanı: son 7 günün sayılarını ücretsiz metin modeline yorumlatır."""
    ov = overview(db, cid, 7)
    numbers = _numbers_text(ov)
    if not ov["totals"]:
        text, provider = "Son 7 günde yayınlanan ve istatistiği toplanan gönderi yok.", ""
    else:
        prompt = (f"{numbers}\n\nBir sosyal medya analisti olarak bu sayıları Türkçe ve sade yorumla: "
                  "1) 3 maddede bu hafta ne iyi gitti, ne zayıf kaldı; 2) gelecek hafta için 3 somut öneri "
                  "(konu, format, saat). Sayı uydurma, sadece verilenleri kullan. En fazla 150 kelime.")
        try:
            text, provider = text_ai.generate(prompt, video_content.system_prompt(vs.dna(db, cid)).split(
                "Doğal, akıcı")[0] + "Şu an analist olarak konuşuyorsun.")
        except text_ai.NoProviderError:
            text, provider = "(Metin yapay zekâsı yok; sadece sayılar.)", ""
    rep = {"at": vs.now_iso(), "numbers": numbers, "text": text.strip(), "provider": provider}
    vs.set_state(db, cid, "analytics_report", rep)
    if provider:
        db.add(models.CostEntry(character_id=cid, provider=provider, usd=0.0, detail="weekly analytics"))
    vs.event(db, cid, "analytics_report", f"{numbers}\n\n{rep['text']}"[:1900], actor=actor)
    db.commit()
    return rep

