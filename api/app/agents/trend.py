"""Trend ajanı: gündemdeki konuları toplar, karaktere uyanları seçer ve plana fikir olarak verir.

Kaynaklar (hepsi ücretsiz, şifre/kazıma yok):
  1) Senin girdiğin trendler: Telegram'da /trend <konu> veya panelde (7 gün geçerli). En güvenilir kaynak.
  2) Google Trends "Şu anda trend olanlar" herkese açık RSS akışı (Türkiye). GOOGLE_TRENDS=0 ile kapanır.
  3) YouTube Data API (resmi) "Türkiye'de popüler videolar" listesi: YOUTUBE_API_KEY ya da bağlı YouTube
     hesabı varsa (günlük ücretsiz kotanın binde biri kadar harcar).
Ham liste ücretsiz metin modeline verilir; karakterin "asla" listesine (siyaset, sağlık tavsiyesi...)
takılanlar ve karaktere uymayanlar elenir, kalanlar için Yephiel'e uygun bir "açı" yazılır.
Model yoksa sadece senin girdiğin trendler kullanılır (otomatik kaynaklar denetimsiz plana girmez).
"""
from __future__ import annotations

import html
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..publish import accounts
from ..visual import service as vs
from .common import ask_json, clamp, free_cost

log = logging.getLogger("yephiel.trend")
MANUAL_DAYS = 7
MAX_RAW = 30
GOOGLE_RSS = "https://trends.google.com/trending/rss?geo={geo}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------- elle girilen ----------
def manual(db: Session, cid: str) -> list[dict]:
    items = (vs.get_state(db, cid, "trends_manual") or {}).get("items", [])
    limit = _now() - timedelta(days=MANUAL_DAYS)
    return [i for i in items if datetime.fromisoformat(i["at"]) >= limit]


def add_manual(db: Session, cid: str, text: str, actor: str) -> list[dict]:
    text = " ".join((text or "").split())[:200]
    if not text:
        raise vs.VisualError("Trend boş olamaz")
    items = [i for i in manual(db, cid) if i["text"].lower() != text.lower()]
    items.append({"text": text, "at": vs.now_iso(), "by": actor})
    vs.set_state(db, cid, "trends_manual", {"items": items[-30:]})
    vs.event(db, cid, "trend_added", text, actor=actor)
    db.commit()
    return items


def clear_manual(db: Session, cid: str, actor: str) -> None:
    vs.set_state(db, cid, "trends_manual", {"items": []})
    vs.event(db, cid, "trend_cleared", "", actor=actor)
    db.commit()


# ---------- otomatik kaynaklar ----------
def fetch_google(client: httpx.Client, geo: str) -> list[str]:
    r = client.get(GOOGLE_RSS.format(geo=geo), timeout=20)
    r.raise_for_status()
    titles = re.findall(r"<item>.*?<title>(.*?)</title>", r.text, re.S)
    return [html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", t)).strip() for t in titles if t.strip()][:20]


def fetch_youtube(client: httpx.Client, db: Session, cid: str, region: str) -> list[str]:
    params = {"part": "snippet", "chart": "mostPopular", "regionCode": region, "maxResults": 20}
    headers = {}
    if settings.youtube_api_key:
        params["key"] = settings.youtube_api_key
    else:
        acc = accounts.get(db, cid, "youtube")
        if acc is None:
            return []
        headers["Authorization"] = f"Bearer {accounts.youtube_token(acc)}"
    r = client.get("https://www.googleapis.com/youtube/v3/videos", params=params, headers=headers, timeout=20)
    r.raise_for_status()
    return [it["snippet"]["title"] for it in r.json().get("items", []) if it.get("snippet", {}).get("title")]


def gather(db: Session, cid: str, client: httpx.Client | None = None) -> tuple[list[dict], dict]:
    """Ham trend listesi: [{"text", "source"}], kaynak durumları."""
    raw = [{"text": i["text"], "source": "sen"} for i in manual(db, cid)]
    status: dict = {"sen": len(raw)}
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    try:
        if settings.google_trends:
            try:
                g = fetch_google(client, settings.trend_region)
                raw += [{"text": t, "source": "google"} for t in g]
                status["google"] = len(g)
            except Exception as e:  # kaynak düşerse diğerleri devam etsin
                status["google"] = f"hata: {str(e)[:120]}"
        try:
            y = fetch_youtube(client, db, cid, settings.trend_region)
            raw += [{"text": t, "source": "youtube"} for t in y]
            status["youtube"] = len(y) if (y or settings.youtube_api_key) else "kapalı (anahtar/hesap yok)"
        except Exception as e:
            status["youtube"] = f"hata: {str(e)[:120]}"
    finally:
        if own:
            client.close()
    seen, out = set(), []
    for r in raw:
        k = r["text"].lower()
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out[:MAX_RAW], status


# ---------- seçme ----------
def _system(d: dict) -> str:
    p = d.get("personality") or {}
    return (f"Sen {d.get('name', 'Yephiel')} adlı yapay zekâ influencer'ın içerik editörüsün. Karakter: "
            f"{d.get('location', 'İstanbul')}, ton {p.get('tone', 'samimi')}, değerler "
            f"{', '.join(p.get('values', []))}. Asla dokunulmayacak konular: {', '.join(p.get('never', []))}.")


def refresh(db: Session, cid: str, actor: str = "system", client: httpx.Client | None = None) -> dict:
    raw, status = gather(db, cid, client)
    d = vs.dna(db, cid)
    items: list[dict] = []
    provider = ""
    if raw:
        listing = "\n".join(f"{i + 1}. [{r['source']}] {r['text']}" for i, r in enumerate(raw))
        prompt = (f"Gündemdeki konular:\n{listing}\n\nBunlardan bu karakterin hesabında doğal duracak en fazla 6 "
                  "tanesini seç. Siyaset, şiddet, felaket, ölüm, hastalık, kişiler hakkında dedikodu, marka "
                  "kavgası ve 'asla' listesindekileri ELE. [sen] kaynaklıları uygunsa tercih et. Her seçilen için "
                  "karaktere uygun, gündelik ve estetik bir içerik açısı yaz. Sadece JSON dizi döndür: "
                  '[{"n": 1, "topic": "kısa konu", "angle": "Yephiel nasıl ele alır (1 cümle)", '
                  '"format": "short|photo", "fit": 1-10}]')
        data, provider = ask_json(prompt, _system(d), kind="array")
        for it in data or []:
            if not isinstance(it, dict):
                continue
            n = clamp(it.get("n"), 1, len(raw), 0)
            fit = clamp(it.get("fit"), 0, 10, 0)
            topic = " ".join(str(it.get("topic") or "").split())[:120]
            if not n or fit < 6 or not topic:
                continue
            fmt = str(it.get("format", "short")).lower()
            items.append({"topic": topic, "angle": " ".join(str(it.get("angle") or "").split())[:240],
                          "format": fmt if fmt in ("short", "photo") else "short", "fit": fit,
                          "source": raw[n - 1]["source"], "raw": raw[n - 1]["text"]})
        if data is None:  # model yok/cevap bozuk: sadece senin girdiklerin
            items = [{"topic": r["text"], "angle": "", "format": "short", "fit": 7, "source": "sen",
                      "raw": r["text"]} for r in raw if r["source"] == "sen"]
    result = {"at": vs.now_iso(), "items": items[:6], "sources": status, "raw_count": len(raw),
              "provider": provider}
    vs.set_state(db, cid, "trends", result)
    free_cost(db, cid, provider, "trend selection")
    vs.event(db, cid, "trends_ready", f"{len(raw)} ham konu → {len(result['items'])} uygun: "
             + "; ".join(i["topic"] for i in result["items"]), actor=actor)
    db.commit()
    return result


def current(db: Session, cid: str) -> list[dict]:
    return (vs.get_state(db, cid, "trends") or {}).get("items", [])
