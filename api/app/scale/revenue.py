"""Gelir takibi: sponsorluk, ortaklık (affiliate), platform ödemeleri... Telegram'da /gelir ile girilir.

Döviz çevrilmez (ücretli kur servisi yok, yanlış kur riski yok): her para birimi ayrı toplanır. Gider tarafı
maliyet defterinden (cost_ledger, $) gelir; sistem 0 $ çalıştığı için çoğunlukla 0'dır.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..costs import month_cost
from ..visual import service as vs

SOURCES = {"sponsor": "Sponsorluk", "ortaklik": "Ortaklık (affiliate)", "platform": "Platform ödemesi",
           "urun": "Ürün satışı", "diger": "Diğer"}
CURRENCY = {"tl": "TRY", "try": "TRY", "₺": "TRY", "usd": "USD", "$": "USD", "dolar": "USD", "eur": "EUR",
            "€": "EUR", "euro": "EUR", "gbp": "GBP", "£": "GBP"}
SOURCE_WORDS = {"sponsor": "sponsor", "sponsorluk": "sponsor", "ortaklık": "ortaklik", "ortaklik": "ortaklik",
                "affiliate": "ortaklik", "platform": "platform", "youtube": "platform", "tiktok": "platform",
                "instagram": "platform", "facebook": "platform", "ürün": "urun", "urun": "urun", "satış": "urun"}


def parse(text: str) -> dict:
    """'1500 TL sponsor Kahve markası' -> {amount, currency, source, note}."""
    t = " ".join((text or "").split())
    m = re.match(r"^([0-9]+(?:[.,][0-9]{1,2})?)\s*([^\s0-9]*)\s*(.*)$", t)
    if not m:
        raise vs.VisualError("Kullanım: /gelir 1500 TL sponsor Kahve markası")
    amount = float(m.group(1).replace(",", "."))
    cur_word, rest = m.group(2).lower(), m.group(3)
    currency = CURRENCY.get(cur_word)
    if currency is None:
        currency, rest = "TRY", f"{m.group(2)} {rest}".strip()
    words = rest.split(" ", 1) if rest else []
    source = SOURCE_WORDS.get(words[0].lower()) if words else None
    note = (words[1] if len(words) > 1 else "") if source else rest
    return {"amount": amount, "currency": currency, "source": source or "diger", "note": note[:300]}


def add(db: Session, cid: str, amount: float, currency: str = "TRY", source: str = "diger", note: str = "",
        job_id: int | None = None, received_at: datetime | None = None, actor: str = "panel") -> models.Revenue:
    if amount <= 0:
        raise vs.VisualError("Tutar 0'dan büyük olmalı")
    currency = CURRENCY.get(currency.lower(), currency.upper())[:8]
    source = source if source in SOURCES else "diger"
    r = models.Revenue(character_id=cid, amount=round(amount, 2), currency=currency, source=source,
                       note=note[:300], job_id=job_id, received_at=received_at or datetime.now(timezone.utc))
    db.add(r)
    db.flush()
    vs.event(db, cid, "revenue_added", f"{r.amount:g} {currency} · {SOURCES[source]}" + (f" · {note}" if note else ""),
             job_id, actor)
    db.commit()
    return r


def remove(db: Session, rid: int, actor: str) -> None:
    r = db.get(models.Revenue, rid)
    if r is None:
        raise vs.VisualError("Kayıt bulunamadı")
    vs.event(db, r.character_id, "revenue_removed", f"{r.amount:g} {r.currency}", r.job_id, actor)
    db.delete(r)
    db.commit()


def row(r: models.Revenue) -> dict:
    return {"id": r.id, "amount": r.amount, "currency": r.currency, "source": r.source,
            "source_tr": SOURCES.get(r.source, r.source), "note": r.note, "job_id": r.job_id,
            "received_at": r.received_at.isoformat() if r.received_at else None}


def summary(db: Session, cid: str | None = None) -> dict:
    """Bu ay ve tüm zamanlar; para birimi ve kaynak başına. cid boşsa tüm karakterler."""
    q = select(models.Revenue)
    if cid:
        q = q.where(models.Revenue.character_id == cid)
    rows = db.scalars(q.order_by(models.Revenue.received_at.desc())).all()
    start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    def total(items):
        out: dict = {}
        for r in items:
            c = out.setdefault(r.currency, {"total": 0.0, "by_source": {}})
            c["total"] = round(c["total"] + r.amount, 2)
            c["by_source"][r.source] = round(c["by_source"].get(r.source, 0.0) + r.amount, 2)
        return out

    def aware(dt):
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    month = [r for r in rows if aware(r.received_at) >= start]
    per_char: dict = {}
    for r in rows:
        per_char.setdefault(r.character_id, []).append(r)
    return {"month": total(month), "all_time": total(rows), "month_cost_usd": round(month_cost(db, cid), 2),
            "by_character": {c: total(v) for c, v in per_char.items()} if not cid else None,
            "recent": [row(r) for r in rows[:20]]}


def text(s: dict) -> str:
    def fmt(block):
        if not block:
            return "  (kayıt yok)"
        lines = []
        for cur, v in block.items():
            src = ", ".join(f"{SOURCES.get(k, k)} {a:g}" for k, a in v["by_source"].items())
            lines.append(f"  {v['total']:g} {cur} ({src})")
        return "\n".join(lines)
    return (f"<b>Bu ay gelir</b>\n{fmt(s['month'])}\n<b>Tüm zamanlar</b>\n{fmt(s['all_time'])}\n"
            f"Bu ay gider: {s['month_cost_usd']} $")
