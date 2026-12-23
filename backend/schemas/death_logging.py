"""Nullable storage and input fields; business rules live in services.death_logging."""
from datetime import date
from typing import Optional
from pydantic import BaseModel


class DeathFields(BaseModel):
    death_type: Optional[str] = None
    last_seen_healthy: Optional[date] = None
    sick_since: Optional[date] = None
    predator: Optional[str] = None
    slaughter_reason: Optional[str] = None


class AnimalDeathCreate(DeathFields):
    death_date: Optional[date] = None
    cause_of_death: Optional[str] = None
    cause_of_death_id: Optional[int] = None
    notes: Optional[str] = None
