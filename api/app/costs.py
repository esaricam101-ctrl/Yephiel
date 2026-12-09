from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models
from .config import settings


class BudgetExceeded(RuntimeError):
    pass


def month_cost(db: Session, character_id: str | None = None) -> float:
    start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    q = select(func.coalesce(func.sum(models.CostEntry.usd), 0.0)).where(
        models.CostEntry.created_at >= start)
    if character_id:
        q = q.where(models.CostEntry.character_id == character_id)
    return float(db.scalar(q) or 0.0)


def ensure_budget(db: Session, next_usd: float) -> None:
    """Ücretli bir çağrıdan ÖNCE çağrılır. Aylık sınır aşılacaksa durdurur."""
    spent = month_cost(db)
    if spent + next_usd > settings.monthly_budget_usd:
        raise BudgetExceeded(
            f"Aylık bütçe sınırı: {spent:.2f} $ harcandı, sınır {settings.monthly_budget_usd:.0f} $")


def record(db: Session, character_id: str, provider: str, usd: float, detail: str) -> None:
    db.add(models.CostEntry(character_id=character_id, provider=provider, usd=usd, detail=detail))
