"""Sudden-death cluster alerts (decision 0021): list, acknowledge, nightly scan."""
import logging
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from auth import require_roles
from database import get_db
from internal_auth import require_scheduler_service_account
from models import User, UserRole
from services.common import _ANY_ROLE
from services.herd_opening import eat_today
from services.mortality_alerts import acknowledge, list_alerts, scan_recent

router = APIRouter()
logger = logging.getLogger(__name__)


class AcknowledgeBody(BaseModel):
    note: str = Field(..., max_length=2000)


@router.get("/mortality-alerts")
async def get_mortality_alerts(
    status: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    return await list_alerts(db, status)


@router.post("/mortality-alerts/{alert_id}/acknowledge")
async def acknowledge_mortality_alert(
    alert_id: int, body: AcknowledgeBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
):
    return await acknowledge(db, alert_id, body.note, current_user)


@router.post("/internal/mortality-alerts/scan")
async def scan_mortality_alerts_job(
    db: AsyncSession = Depends(get_db),
    caller: str = Depends(require_scheduler_service_account),
):
    """Cloud Scheduler, nightly (decision 0021): look for sudden-death clusters in the last 30 days.
    Deaths already in an alert are skipped, so retries are harmless."""
    touched = await scan_recent(db, eat_today())
    logger.info("mortality-alert scan by %s: %s alerts created or extended", caller, touched)
    return {"alerts_touched": touched}
