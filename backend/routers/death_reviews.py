"""Death reviews. Read: any role. Write: admin only. Decision 0020.

Static paths (/death-reviews/summary) come before /death-reviews/{review_id}.
"""
import logging
import os
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from auth import require_roles
from database import get_db
from models import DeathReviewAction, DeathReviewDeath, DeathReviewFile, User, UserRole
from schemas.death_reviews import ActionCreate, ActionUpdate, DeathReviewCreate, DeathReviewUpdate
from services.common import _ANY_ROLE
from services.death_reviews import (
    FILE_KINDS, _log, add_action, create_review, delete_review, list_reviews, load_review, review_detail,
    review_summary, serialize_reviews, submit_review, treatment_prefill, update_action, update_review,
)
from services.gcs_storage import _GCSUnavailable, _gcs_delete, _gcs_sign_urls, _gcs_upload, _sniff_document_ext

logger = logging.getLogger(__name__)
router = APIRouter()
ADMIN = require_roles(UserRole.ADMIN)
ALLOWED_FILE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
MAX_FILE_BYTES = 10 * 1024 * 1024


async def _detail(db, review_id: int) -> dict:
    review = await load_review(db, review_id)
    data = await review_detail(db, review)
    paths = {f.id: f.gcs_path for f in review.files}
    if paths and os.environ.get("GCS_BUCKET_NAME"):
        try:
            urls = await run_in_threadpool(_gcs_sign_urls, list(paths.values()))
        except Exception as exc:
            logger.warning("Review file URL signing failed: %s", type(exc).__name__)
            urls = {}
        for f in data['files']:
            f['url'] = urls.get(paths[f['id']])
    return data


@router.get('/death-reviews/summary')
async def death_review_summary(db: AsyncSession = Depends(get_db),
                               current_user: User = Depends(require_roles(*_ANY_ROLE))):
    return await review_summary(db)


@router.get('/death-reviews')
async def list_death_reviews(
    status: Optional[str] = None, cycle_id: Optional[int] = None,
    db: AsyncSession = Depends(get_db), current_user: User = Depends(require_roles(*_ANY_ROLE)),
):
    """status: pending | draft | overdue | submitted. cycle_id: the review of one stillbirth/abortion."""
    if cycle_id is not None:
        link = await db.scalar(select(DeathReviewDeath).where(DeathReviewDeath.cycle_id == cycle_id))
        if link is None:
            return []
        return await serialize_reviews(db, [await load_review(db, link.review_id)])
    return await list_reviews(db, status)


@router.post('/death-reviews')
async def create_death_review(data: DeathReviewCreate, db: AsyncSession = Depends(get_db),
                              current_user: User = Depends(ADMIN)):
    """Open a review by hand: several deaths (group review), one older death, or one birth loss."""
    review = await create_review(db, current_user, [d.model_dump() for d in data.deaths], data.cycle_id)
    await db.commit()
    return await _detail(db, review.id)


@router.get('/death-reviews/{review_id}')
async def get_death_review(review_id: int, db: AsyncSession = Depends(get_db),
                           current_user: User = Depends(require_roles(*_ANY_ROLE))):
    return await _detail(db, review_id)


@router.get('/death-reviews/{review_id}/treatment-prefill')
async def get_treatment_prefill(review_id: int, db: AsyncSession = Depends(get_db),
                                current_user: User = Depends(ADMIN)):
    return await treatment_prefill(db, await load_review(db, review_id))


@router.put('/death-reviews/{review_id}')
async def save_death_review(review_id: int, data: DeathReviewUpdate, db: AsyncSession = Depends(get_db),
                            current_user: User = Depends(ADMIN)):
    review = await load_review(db, review_id)
    values = data.model_dump(exclude_unset=True)
    reason = values.pop('reason', None)
    await update_review(db, review, values, current_user, reason)
    await db.commit()
    return await _detail(db, review_id)


@router.post('/death-reviews/{review_id}/submit')
async def submit_death_review(review_id: int, db: AsyncSession = Depends(get_db),
                              current_user: User = Depends(ADMIN)):
    await submit_review(db, await load_review(db, review_id), current_user)
    await db.commit()
    return await _detail(db, review_id)


@router.delete('/death-reviews/{review_id}')
async def delete_death_review(review_id: int, reason: Optional[str] = None, db: AsyncSession = Depends(get_db),
                              current_user: User = Depends(ADMIN)):
    """Frees the review's deaths so they can be undone. Draft/submitted reviews need a reason."""
    paths = await delete_review(db, await load_review(db, review_id), current_user, reason)
    await db.commit()
    for path in paths:  # best effort after commit: an orphaned object is harmless, a lost row is not
        try:
            await run_in_threadpool(_gcs_delete, path)
        except Exception as exc:
            logger.warning("Review file delete failed: %s", type(exc).__name__)
    return {"message": "Review deleted"}


@router.post('/death-reviews/{review_id}/actions')
async def create_review_action(review_id: int, data: ActionCreate, db: AsyncSession = Depends(get_db),
                               current_user: User = Depends(ADMIN)):
    await add_action(db, await load_review(db, review_id), data.model_dump(), current_user)
    await db.commit()
    return await _detail(db, review_id)


@router.put('/death-reviews/{review_id}/actions/{action_id}')
async def update_review_action(review_id: int, action_id: int, data: ActionUpdate,
                               db: AsyncSession = Depends(get_db), current_user: User = Depends(ADMIN)):
    review = await load_review(db, review_id)
    action = await db.get(DeathReviewAction, action_id)
    if action is None or action.review_id != review_id:
        raise HTTPException(status_code=404, detail='Action not found')
    await update_action(db, review, action, data.model_dump(exclude_unset=True), current_user)
    await db.commit()
    return await _detail(db, review_id)


@router.post('/death-reviews/{review_id}/files')
async def upload_review_file(
    review_id: int, file: UploadFile = File(...), kind: str = Form('PHOTO'), caption: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db), current_user: User = Depends(ADMIN),
):
    """Photos, vet reports and lab results (JPEG, PNG, WebP or PDF, up to 10 MB). Allowed after submit."""
    review = await load_review(db, review_id)
    if kind not in FILE_KINDS:
        raise HTTPException(status_code=422, detail='kind must be PHOTO, VET_REPORT or LAB.')
    if not os.environ.get("GCS_BUCKET_NAME"):
        raise HTTPException(status_code=503, detail="File storage is not configured")
    content_type = (file.content_type or "").lower()
    declared = ALLOWED_FILE_TYPES.get(content_type)
    if declared is None:
        raise HTTPException(status_code=415, detail="Only JPEG, PNG, WebP images and PDF files are accepted")
    data = await file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds the 10 MB limit")
    if _sniff_document_ext(data) != declared:
        raise HTTPException(status_code=415, detail="File content does not match its type")
    path = f"death-reviews/{review_id}/{uuid.uuid4()}.{declared}"
    try:
        await run_in_threadpool(_gcs_upload, path, data, content_type)
    except _GCSUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"File storage is unavailable: {exc}")
    except Exception as exc:
        logger.warning("Review file upload failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="File upload to storage failed")
    row = DeathReviewFile(review_id=review.id, kind=kind, gcs_path=path, content_type=content_type,
                          caption=(caption or '').strip()[:255] or None, uploaded_by=current_user.id)
    db.add(row)
    await db.flush()
    _log(db, review.id, current_user.id, 'FILE', after=dict(id=row.id, kind=kind, caption=row.caption))
    await db.commit()
    return await _detail(db, review_id)


@router.delete('/death-reviews/{review_id}/files/{file_id}')
async def delete_review_file(review_id: int, file_id: int, db: AsyncSession = Depends(get_db),
                             current_user: User = Depends(ADMIN)):
    row = await db.get(DeathReviewFile, file_id)
    if row is None or row.review_id != review_id:
        raise HTTPException(status_code=404, detail='File not found')
    try:
        await run_in_threadpool(_gcs_delete, row.gcs_path)
    except _GCSUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"File storage is unavailable: {exc}")
    except Exception as exc:
        logger.warning("Review file delete failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="File delete from storage failed")
    _log(db, review_id, current_user.id, 'FILE', before=dict(id=row.id, kind=row.kind, caption=row.caption))
    await db.delete(row)
    await db.commit()
    return await _detail(db, review_id)
