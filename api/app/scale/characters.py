"""Yeni karakter ekleme (telefondan): kimlik + ad + birkaç cümlelik tarif yeter.

Ücretsiz metin modeli tariften karakter DNA'sını doldurur (kişilik, görünüş tarifi, mekânlar, ses tarifi).
Sabit kurallar her karakterde aynıdır: yapay zekâ etiketi açık, "asla" listesi (siyaset, sağlık tavsiyesi,
sahte ürün iddiası, başka bir kişiyi taklit), resmi API'lerle yayın. Sonra:
  1) Yüz referansları: Telegram'da karakteri seç (/karakter <kimlik>) ve fotoğrafı "ref" açıklamasıyla gönder
     (ya da panelden yükle). En az 5, ideali 15-25 görsel. Gerçek bir kişinin fotoğrafı kullanılmaz.
  2) /aday ile aday görseller, /lora egit ile karakterin kendi LoRA'sı (Yephiel'le aynı ücretsiz yol).
  3) /ses aday ile kendi sesi. 4) /baglan ile kendi hesapları (her karakterin hesabı ayrıdır).
Her karakterin verisi character_id ile ayrıdır; Kaggle'da da ayrı veri seti ve GPU işi kullanır.
"""
from __future__ import annotations

import copy
import re

from sqlalchemy.orm import Session

from .. import models
from ..agents.common import ask_json, free_cost
from ..ai import face_gate
from ..visual import service as vs

ID_RE = re.compile(r"^[a-z][a-z0-9-]{2,30}$")
NEVER = ["siyaset", "sağlık tavsiyesi", "sahte ürün iddiası", "başka bir kişiyi taklit"]
MIN_REFS = 5


def template(cid: str, name: str, base: dict | None) -> dict:
    b = copy.deepcopy(base or {})
    d = {
        "id": cid, "name": name, "age_range": "25-30", "location": "İstanbul", "languages": ["tr", "en"],
        "look": {"references_dir": f"character/{cid}/references", "face_similarity_min": 0.62,
                 "training_exclude": [], "edit_references": [], "trigger": f"{cid[:4]}k person",
                 "prompt_en": "", "settings": []},
        "voice": {"language": "tr", "character": "sıcak, sakin ses", "provider": "voxcpm2",
                  "sample_text": f"Merhaba, ben {name}. Bugün sana İstanbul'dan güzel bir an göstereceğim."},
        "personality": {"tone": "samimi, sıcak", "values": [], "never": list(NEVER)},
        "disclosure": {"ai_label": True},
        "platforms": b.get("platforms") or {"instagram": {"auto_publish": True}, "facebook": {"auto_publish": True},
                                            "youtube": {"auto_publish": True}, "tiktok": {"auto_publish": True}},
        "content": b.get("content") or {"short_length_seconds": 60, "daily_posts": 1,
                                        "formats": ["photo", "carousel", "short", "story"]},
    }
    return d


def _s(v, n: int = 300) -> str:
    return " ".join(str(v or "").split())[:n]


def fill_from_description(d: dict, description: str) -> str:
    """Tarifi ücretsiz modele DNA alanlarına çevirtir. Sağlayıcıyı döner ("" = model yok, şablon kaldı)."""
    prompt = (
        f"Bir yapay zekâ sosyal medya karakteri tasarlıyoruz. Ad: {d['name']}. Tarif: {description}\n"
        "Bu tarife sadık kal, gerçek ve tanınmış bir kişiye benzetme. Sadece JSON döndür:\n"
        '{"gender_word": "woman|man|person", "age_range": "25-30", "location": "şehir/semt", '
        '"tone": "kısa ton tarifi", "values": ["3-4 değer"], "extra_never": ["karaktere özel kaçınılacak konu"], '
        '"prompt_en": "one English sentence describing the face and hair in detail for image generation", '
        '"hair": "Türkçe", "eyes": "Türkçe", "skin": "Türkçe", "style": "Türkçe giyim tarzı", '
        '"settings": ["3-5 tipik mekan"], "voice": "Türkçe ses tarifi", "sample_text": "2 cümle tanıtım, Türkçe"}')
    data, provider = ask_json(prompt, "Karakter tasarımcısısın. Türkçe yaz (prompt_en hariç).")
    if not isinstance(data, dict):
        d["personality"]["tone"] = _s(description, 200) or d["personality"]["tone"]
        return ""
    gw = _s(data.get("gender_word"), 10).lower()
    gw = gw if gw in ("woman", "man", "person") else "person"
    look = d["look"]
    look["trigger"] = f"{d['id'][:4]}k {gw}"
    look["prompt_en"] = _s(data.get("prompt_en"), 400)
    for k in ("hair", "eyes", "skin", "style"):
        if data.get(k):
            look[k] = _s(data[k], 120)
    look["settings"] = [_s(x, 60) for x in (data.get("settings") or [])][:5]
    d["age_range"] = _s(data.get("age_range"), 10) or d["age_range"]
    d["location"] = _s(data.get("location"), 60) or d["location"]
    d["personality"]["tone"] = _s(data.get("tone"), 120) or d["personality"]["tone"]
    d["personality"]["values"] = [_s(x, 40) for x in (data.get("values") or [])][:4]
    d["personality"]["never"] = list(NEVER) + [_s(x, 60) for x in (data.get("extra_never") or [])][:3]
    if data.get("voice"):
        d["voice"]["character"] = _s(data["voice"], 160)
    if data.get("sample_text"):
        d["voice"]["sample_text"] = _s(data["sample_text"], 300)
    d["description"] = _s(description, 600)
    return provider


def create(db: Session, cid: str, name: str, description: str, actor: str) -> dict:
    cid = (cid or "").strip().lower()
    if not ID_RE.match(cid):
        raise vs.VisualError("Kimlik 3-31 karakter olmalı: küçük harf, rakam, tire; harfle başlamalı (ör. mira)")
    if db.get(models.Character, cid) is not None:
        raise vs.VisualError("Bu kimlikte bir karakter zaten var")
    name = _s(name, 60) or cid.capitalize()
    base = db.get(models.Character, "yephiel")
    d = template(cid, name, base.dna if base else None)
    provider = fill_from_description(d, description or "")
    db.add(models.Character(id=cid, name=name, dna=d, active=True))
    free_cost(db, cid, provider, "character design")
    vs.event(db, cid, "character_created", f"{name} ({cid}) · {d['personality']['tone']}", actor=actor)
    db.commit()
    return d


def set_active(db: Session, cid: str, active: bool, actor: str) -> models.Character:
    c = db.get(models.Character, cid)
    if c is None:
        raise vs.VisualError("Bilinmeyen karakter")
    c.active = active
    vs.event(db, cid, "character_active" if active else "character_paused", "", actor=actor)
    db.commit()
    return c


def update_dna(db: Session, cid: str, changes: dict, actor: str) -> dict:
    """Panelden basit alan düzeltmeleri (ör. personality.tone, look.prompt_en). Kimlik değişmez."""
    c = db.get(models.Character, cid)
    if c is None:
        raise vs.VisualError("Bilinmeyen karakter")
    d = copy.deepcopy(c.dna or {})
    for path, value in (changes or {}).items():
        keys = [k for k in str(path).split(".") if k]
        if not keys or keys[0] in ("id", "disclosure"):
            raise vs.VisualError(f"Bu alan değiştirilemez: {path}")
        cur = d
        for k in keys[:-1]:
            cur = cur.setdefault(k, {})
            if not isinstance(cur, dict):
                raise vs.VisualError(f"Geçersiz alan: {path}")
        cur[keys[-1]] = value
    never = d.setdefault("personality", {}).setdefault("never", [])
    for n in NEVER:  # sabit kurallar silinemez
        if n not in never:
            never.append(n)
    c.dna = d
    if "name" in (changes or {}):
        c.name = _s(changes["name"], 60) or c.name
    vs.event(db, cid, "dna_updated", ", ".join(changes or {}), actor=actor)
    db.commit()
    return d


def add_reference(db: Session, cid: str, data: bytes, actor: str) -> dict:
    """Yüz referansı ekler. Tek, net bir yüz olmalı; mevcut referanslara çok benzemiyorsa uyarır."""
    if db.get(models.Character, cid) is None:
        raise vs.VisualError("Bilinmeyen karakter")
    if not data:
        raise vs.VisualError("Görsel yok")
    score = None
    if face_gate.models_available():
        feat, faces = face_gate.embed(data)
        if feat is None:
            raise vs.VisualError("Bu fotoğrafta yüz bulunamadı")
        if faces > 1:
            raise vs.VisualError("Fotoğrafta birden fazla yüz var; tek kişilik, yüzü net bir görsel gönder")
        refs = vs.gate_reference_paths(db, cid)
        if refs:
            score = face_gate.score_against(feat, face_gate.reference_matrix(refs))
    url = vs.save_media(cid, "references", data)
    a = models.Asset(character_id=cid, kind="reference", url=url,
                     meta={"status": "approved", "source": "upload", "face_score": score})
    db.add(a)
    db.flush()
    total = len(vs.gate_reference_paths(db, cid))
    warn = ""
    if score is not None and score < vs.CANDIDATE_FLOOR:
        warn = (f"Bu yüz diğer referanslara pek benzemiyor (%{score * 100:.0f}). Yanlışsa panelden/Telegram'dan "
                "sil.")
    vs.event(db, cid, "reference_added", f"toplam {total} referans" + (f" · {warn}" if warn else ""), actor=actor)
    db.commit()
    return {"asset_id": a.id, "url": url, "face_score": score, "total": total, "warning": warn,
            "ready": total >= MIN_REFS}


def overview(db: Session) -> list[dict]:
    from sqlalchemy import func, select
    out = []
    counts = dict(db.execute(select(models.ContentJob.character_id, func.count())
                             .group_by(models.ContentJob.character_id)).all())
    for c in db.scalars(select(models.Character).order_by(models.Character.created_at)).all():
        refs = len(vs.gate_reference_paths(db, c.id))
        out.append({"id": c.id, "name": c.name, "active": c.active, "jobs": counts.get(c.id, 0),
                    "references": refs, "lora": bool(vs.get_state(db, c.id, "lora")),
                    "tone": ((c.dna or {}).get("personality") or {}).get("tone", "")})
    return out
