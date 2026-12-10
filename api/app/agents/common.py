"""Ajanların ortak yardımcıları."""
from __future__ import annotations

import json
import re
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from .. import models
from ..ai import text as text_ai

TZ = ZoneInfo("Europe/Istanbul")


class AgentError(RuntimeError):
    pass


def parse_json(raw: str, kind: str = "object"):
    """Model cevabındaki ilk JSON nesnesini/dizisini okur; yoksa None."""
    pat = r"\{.*\}" if kind == "object" else r"\[.*\]"
    m = re.search(pat, raw or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def ask_json(prompt: str, system: str = "", kind: str = "object"):
    """Ücretsiz metin modeline sorar, JSON döner: (veri, sağlayıcı). Model yoksa / JSON gelmezse (None, "")."""
    if not text_ai.providers():
        return None, ""
    try:
        raw, provider = text_ai.generate(prompt, system)
    except text_ai.NoProviderError:
        return None, ""
    data = parse_json(raw, kind)
    if data is None:
        try:
            raw, provider = text_ai.generate(prompt + "\n\nDİKKAT: Yalnızca geçerli JSON döndür.", system)
        except text_ai.NoProviderError:
            return None, ""
        data = parse_json(raw, kind)
    return data, (provider if data is not None else "")


def free_cost(db: Session, cid: str, provider: str, detail: str) -> None:
    """Ücretsiz çağrıyı da deftere yazar (kaç çağrı yapıldığı görünsün)."""
    if provider:
        db.add(models.CostEntry(character_id=cid, provider=provider, usd=0.0, detail=detail))


def clamp(v, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default
