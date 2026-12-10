from pathlib import Path

import yaml

from .config import settings


def load_characters() -> list[dict]:
    """character/*.yaml dosyalarını okur."""
    out = []
    for p in sorted(Path(settings.character_dir).glob("*.yaml")):
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        if data.get("id"):
            out.append(data)
    return out


def active_ids() -> list[str]:
    """Otomatik işlerin döneceği aktif karakterler (ilk sırada yephiel)."""
    from sqlalchemy import select

    from . import models
    from .db import SessionLocal
    with SessionLocal() as db:
        ids = list(db.scalars(select(models.Character.id).where(models.Character.active.is_(True))))
    return sorted(ids, key=lambda c: (c != "yephiel", c))
