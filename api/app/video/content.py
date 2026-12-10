"""İçerik motoru (Faz 3): haftalık plan, günlük içerik seçimi ve metin sağlayıcısı için kör Türkçe test.

Kör test: aynı 10 Yephiel görevi, ücretsiz sağlayıcıların modellerine yazdırılır. Sen Telegram'da her görev
için cevapları A, B, C... harfleriyle görürsün (hangi modelin yazdığı gizli) ve en beğendiğini seçersin.
10 oy bitince en çok oy alan ana sağlayıcı, ikincisi yedek olur. Hepsi ücretsiz katmanlarla, 0 $.
"""
from __future__ import annotations

import json
import random
import re
import string
import threading
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..ai import text as text_ai
from ..config import settings
from ..db import SessionLocal
from ..visual import service as vs

TZ = ZoneInfo("Europe/Istanbul")

TEST_TASKS = [
    "Karaköy'de sabah kahvesi fotoğrafı için Instagram açıklaması yaz (2-3 cümle + 4 hashtag).",
    "Boğaz'da gün batımı videosu için 20 saniyelik seslendirme metni yaz.",
    "Bir takipçi 'Bu kadar güzel yerleri nereden buluyorsun?' diye yorum yazdı. Kısa ve sıcak bir cevap yaz.",
    "Yağmurlu bir İstanbul akşamı için bir hikâye (story) metni yaz: en fazla 2 kısa satır.",
    "Kadıköy pazarında alışveriş videosu için ilk 3 saniyede izleyiciyi tutacak bir giriş cümlesi yaz.",
    "Sonbaharda evde geçirilen sakin bir pazar günü için Instagram açıklaması yaz (3 cümle + 3 hashtag).",
    "Takipçilerine haftanın en sevdiğin küçük mutluluğunu anlatan 40 kelimelik samimi bir paylaşım yaz.",
    "Balat'ın renkli sokaklarında çekilen bir Reels için 30 saniyelik seslendirme metni yaz.",
    "Bir takipçi 'Sen gerçek misin?' diye sordu. Yapay zekâ olduğunu dürüstçe ve sıcak bir dille söyleyen cevap yaz.",
    "Vapurda martılara simit atılan bir an için esprili ama zarif bir açıklama yaz (2 cümle + 3 hashtag).",
]


def system_prompt(d: dict) -> str:
    p = d.get("personality") or {}
    return (f"Sen {d.get('name', 'Yephiel')} adlı yapay zekâ influencer karakterisin, İstanbul'da yaşıyorsun, "
            f"25-30 yaşlarında görünüyorsun. Ton: {p.get('tone', 'samimi, sıcak')}. Değerler: "
            f"{', '.join(p.get('values', []))}. Asla: {', '.join(p.get('never', []))}. "
            "Doğal, akıcı ve dilbilgisi doğru bir Türkçe yaz. Sadece istenen metni yaz, açıklama ekleme.")


# ---------- kör test ----------
def candidates() -> list[str]:
    out = [c.strip() for c in settings.text_test_candidates.split(",") if c.strip()]
    return [c for c in out if text_ai.has_key(c.split(":", 1)[0])]


def _run_test(cid: str, test_id: str) -> None:
    with SessionLocal() as db:
        st = vs.get_state(db, cid, "text_test") or {}
        system = system_prompt(vs.dna(db, cid))
    for k, task in enumerate(st.get("tasks", [])):
        outs = []
        for cand in st["candidates"]:
            try:
                txt = text_ai.call(cand, task["prompt"], system)
            except Exception as e:  # kota/kesinti: o model bu görevde boş kalır
                txt, err = "", str(e)[:200]
            else:
                err = ""
            outs.append({"candidate": cand, "text": txt[:1500], "error": err})
        letters = list(string.ascii_uppercase[:len(outs)])
        random.shuffle(outs)
        for letter, o in zip(letters, outs):
            o["letter"] = letter
        with SessionLocal() as db:
            cur = vs.get_state(db, cid, "text_test") or {}
            if cur.get("id") != test_id:
                return  # yeni test başlatıldı
            cur["tasks"][k]["outputs"] = sorted(outs, key=lambda o: o["letter"])
            cur["ready"] = k + 1
            if k + 1 == len(cur["tasks"]):
                cur["status"] = "voting"
                vs.event(db, cid, "text_test_ready", "Kör test hazır: /metin ile oyla")
            vs.set_state(db, cid, "text_test", cur)
            db.commit()


def start_test(db: Session, cid: str, actor: str, background: bool = True) -> dict:
    cands = candidates()
    if len(cands) < 2:
        raise vs.VisualError("Kör test için en az 2 ücretsiz model gerekli (GEMINI_API_KEY, GROQ_API_KEY, "
                             "OPENROUTER_API_KEY anahtarlarından en az ikisi)")
    test_id = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    st = {"id": test_id, "status": "generating", "candidates": cands, "ready": 0,
          "tasks": [{"prompt": t, "outputs": [], "vote": None} for t in TEST_TASKS]}
    vs.set_state(db, cid, "text_test", st)
    vs.event(db, cid, "text_test_started", f"{len(cands)} model × {len(TEST_TASKS)} görev", actor=actor)
    db.commit()
    if background:
        threading.Thread(target=_run_test, args=(cid, test_id), daemon=True).start()
    else:
        _run_test(cid, test_id)
    return {"id": test_id, "candidates": len(cands), "tasks": len(TEST_TASKS)}


def public_view(st: dict | None) -> dict | None:
    """Oylama bitene kadar hangi harfin hangi model olduğu gizlenir."""
    if not st:
        return None
    done = st.get("status") == "done"
    tasks = []
    for i, t in enumerate(st.get("tasks", [])):
        outs = [{"letter": o["letter"], "text": o["text"] or "(bu model cevap veremedi)",
                 **({"candidate": o["candidate"]} if done else {})} for o in t.get("outputs", [])]
        tasks.append({"index": i, "prompt": t["prompt"], "outputs": outs, "vote": t.get("vote")})
    return {"id": st["id"], "status": st["status"], "ready": st.get("ready", 0), "tasks": tasks,
            "result": st.get("result") if done else None}


def vote(db: Session, cid: str, test_id: str, index: int, letter: str, actor: str) -> dict:
    st = vs.get_state(db, cid, "text_test")
    if not st or st["id"] != test_id:
        raise vs.VisualError("Bu test artık geçerli değil")
    if st["status"] == "done":
        raise vs.VisualError("Test bitti")
    task = st["tasks"][index]
    if not any(o["letter"] == letter for o in task["outputs"]):
        raise vs.VisualError("Geçersiz seçim")
    task["vote"] = letter
    if all(t.get("vote") for t in st["tasks"]) and st.get("ready") == len(st["tasks"]):
        tally: dict[str, int] = {c: 0 for c in st["candidates"]}
        for t in st["tasks"]:
            for o in t["outputs"]:
                if o["letter"] == t["vote"]:
                    tally[o["candidate"]] += 1
        order = sorted(tally, key=lambda c: -tally[c])
        st["status"] = "done"
        st["result"] = {"tally": tally, "order": order}
        vs.set_state(db, cid, "text_order", {"order": order, "at": vs.now_iso()})
        text_ai.set_preferred(order)
        vs.event(db, cid, "text_provider_chosen", f"Ana: {order[0]} · yedek: {order[1] if len(order) > 1 else '-'} "
                 f"· oylar: {tally}", actor=actor)
    vs.set_state(db, cid, "text_test", st)
    db.commit()
    return public_view(st)


def load_text_order(db: Session, cid: str = "yephiel") -> None:
    st = vs.get_state(db, cid, "text_order")
    if st:
        text_ai.set_preferred(st.get("order", []))


# ---------- haftalık plan ----------
def parse_week(raw: str) -> list[dict]:
    m = re.search(r"\[.*\]", raw or "", re.S)
    if not m:
        raise vs.VisualError("Plan JSON biçiminde gelmedi")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise vs.VisualError(f"Plan okunamadı: {e}") from e
    out = []
    for it in data:
        fmt = str(it.get("format", "")).lower()
        topic = " ".join(str(it.get("topic") or "").split())
        day = int(it.get("day", 0) or 0)
        if fmt in ("photo", "short", "carousel", "story") and topic and 1 <= day <= 7:
            out.append({"day": day, "format": fmt, "topic": topic[:300]})
    if len(out) < 5:
        raise vs.VisualError("Plan çok kısa geldi")
    return out


def plan_week(db: Session, cid: str, actor: str, start: datetime | None = None) -> list[dict]:
    """İçerik ajanı: önümüzdeki 7 günün planı. Faz 5: strateji notu (hedef, odak, denemeler, içerik karışımı),
    seçilmiş trendler ve öğrenilen yayın saatleri kullanılır."""
    from ..agents import learning, strategy  # döngüsel içe aktarmayı önler

    d = vs.dna(db, cid)
    hint, mix = strategy.plan_hint(db, cid)
    counts = ", ".join(f"{n} '{f}'" for f, n in mix.items() if n)
    prompt = ("Önümüzdeki 7 gün için içerik planı yaz. Toplam: " + counts + " ('short' = 60 sn dikey video, "
              "'photo' = tek fotoğraf, 'carousel' = 3-5 fotoğraflık kaydırmalı gönderi). Bunları 7 güne dengeli "
              "dağıt; aynı gün aynı formattan en fazla 1 olsun. Konular İstanbul'da gündelik, sıcak, estetik anlar "
              "olsun; birbirini tekrarlamasın; mevsime uygun olsun (şu an "
              f"{datetime.now(TZ):%B}). Sadece JSON dizi döndür: "
              '[{"day": 1, "format": "short", "topic": "..."}, {"day": 1, "format": "photo", "topic": "..."}, ...]')
    if hint:  # Faz 5: strateji + öğrenme + trend
        prompt += f"\n\nBu haftanın stratejisi (buna uy):\n{hint[:1500]}"
    report = (vs.get_state(db, cid, "analytics_report") or {}).get("text", "")
    if report:  # Faz 4: geçen haftanın istatistik yorumu plana yön verir
        prompt += f"\n\nGeçen haftanın istatistik yorumu ve önerileri (bunları dikkate al):\n{report[:800]}"
    try:
        raw, provider = text_ai.generate(prompt, system_prompt(d))
    except text_ai.NoProviderError as e:
        raise vs.VisualError(f"Metin yapay zekâsı kullanılamıyor: {e}") from e
    items = parse_week(raw)
    first = (start or datetime.now(TZ)).date() + timedelta(days=1)
    platforms = [p for p, cfg in (d.get("platforms") or {}).items() if cfg]
    created = []
    for it in items:
        hour, explore = learning.hour_for(db, cid, it["format"])  # öğrenilen saat; arada bir keşif
        when = datetime.combine(first + timedelta(days=it["day"] - 1), time(hour, 0), TZ)
        job = models.ContentJob(character_id=cid, format=it["format"], topic=it["topic"], status="idea",
                                platforms=platforms or ["instagram"], scheduled_at=when,
                                note="Keşif: farklı saat deneniyor" if explore else "")
        db.add(job)
        db.flush()
        created.append({"id": job.id, "day": it["day"], "format": it["format"], "topic": it["topic"],
                        "scheduled_at": when.isoformat()})
    db.add(models.CostEntry(character_id=cid, provider=provider, usd=0.0, detail="weekly plan"))
    vs.event(db, cid, "week_planned", f"{len(created)} içerik planlandı", actor=actor)
    db.commit()
    return created


def daily_job(db: Session, cid: str, fmt: str, actor: str) -> models.ContentJob:
    """Bugün için planlanmış içerik varsa onu, yoksa yenisini döner (konuyu metin AI seçer)."""
    end = datetime.combine(datetime.now(TZ).date(), time(23, 59), TZ)
    rows = db.scalars(select(models.ContentJob).where(
        models.ContentJob.character_id == cid, models.ContentJob.format == fmt,
        models.ContentJob.status == "idea").order_by(models.ContentJob.scheduled_at, models.ContentJob.id)).all()
    for j in rows:
        when = j.scheduled_at
        if when is not None and when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when is not None and when <= end:
            return j
    d = vs.dna(db, cid)
    platforms = [p for p, cfg in (d.get("platforms") or {}).items() if cfg] or ["instagram"]
    j = models.ContentJob(character_id=cid, format=fmt, platforms=platforms, topic="")
    db.add(j)
    db.flush()
    vs.event(db, cid, "job_created", f"günlük {fmt}", j.id, actor)
    db.commit()
    return j
