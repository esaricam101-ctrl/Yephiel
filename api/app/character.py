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
