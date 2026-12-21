"""Auth for routes called by Google Cloud Scheduler, not by a logged-in user (decision 0017).

The caller must send a Google-signed OIDC ID token (Cloud Scheduler `--oidc-service-account-email`)
whose `aud` claim is INTERNAL_JOB_AUDIENCE and whose verified `email` is listed in
INTERNAL_JOB_SERVICE_ACCOUNTS (comma-separated). Missing configuration refuses every call (503).

Env vars (names only; set them on the Cloud Run service):
  INTERNAL_JOB_AUDIENCE           expected audience, e.g. the backend's Cloud Run URL
  INTERNAL_JOB_SERVICE_ACCOUNTS   allowlisted caller service-account emails

This is the only auth path that is not `require_roles` / `get_current_user`. The old Registry drain
variables (INTERNAL_SYNC_AUDIENCE, SYNC_ALLOWED_SERVICE_ACCOUNTS) are not read.
"""
import asyncio
import logging
import os
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False)


def _allowed_service_accounts() -> set:
    raw = os.environ.get("INTERNAL_JOB_SERVICE_ACCOUNTS", "")
    return {email.strip() for email in raw.split(",") if email.strip()}


def _verify_token(token: str, audience: str) -> dict:
    """Verify a Google ID token (blocking: fetches Google's signing certificates)."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token as google_id_token
    return google_id_token.verify_oauth2_token(token, google_requests.Request(), audience=audience)


async def require_scheduler_service_account(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> str:
    """Returns the caller's service-account email, or raises 401 / 403 / 503."""
    allowed = _allowed_service_accounts()
    audience = os.environ.get("INTERNAL_JOB_AUDIENCE", "").strip()
    if not allowed or not audience:
        logger.error("Internal job auth is not configured (INTERNAL_JOB_AUDIENCE / INTERNAL_JOB_SERVICE_ACCOUNTS)")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Internal jobs are not configured")
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
    try:
        claims = await asyncio.to_thread(_verify_token, credentials.credentials, audience)
    except Exception as exc:  # any verification failure is a bad token
        logger.warning("Rejected internal job call: invalid ID token (%s)", type(exc).__name__)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid ID token")
    email = claims.get("email")
    if not claims.get("email_verified") or email not in allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Service account not allowed")
    return email
