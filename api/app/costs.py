from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models


def month_cost(db: Session, character_id: str | None = None) -> float:
    start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    q = select(func.coalesce(func.sum(models.CostEntry.usd), 0.0)).where(
        models.CostEntry.created_at >= start)
    if character_id:
        q = q.where(models.CostEntry.character_id == character_id)
    return float(db.scalar(q) or 0.0)
