"""Google Cloud Storage helpers shared by animal photos and death review files.

All functions are sync (run them in a thread). google.cloud.storage is imported lazily on purpose.
"""
import os
from datetime import timedelta
from typing import List, Optional


class _GCSUnavailable(Exception):
    """GCS_BUCKET_NAME unset or google-cloud-storage not installed."""


def _gcs_bucket():
    """Sync (run in a thread). google.cloud.storage is imported lazily on purpose."""
    bucket_name = os.environ.get("GCS_BUCKET_NAME")
    if not bucket_name:
        raise _GCSUnavailable("GCS_BUCKET_NAME is not set")
    try:
        from google.cloud import storage
    except ImportError as exc:
        raise _GCSUnavailable("google-cloud-storage is not installed") from exc
    return storage.Client().bucket(bucket_name)


def _gcs_upload(path: str, data: bytes, content_type: str) -> None:
    _gcs_bucket().blob(path).upload_from_string(data, content_type=content_type)


def _gcs_delete(path: str) -> None:
    bucket = _gcs_bucket()
    from google.api_core.exceptions import NotFound
    try:
        bucket.blob(path).delete()
    except NotFound:
        pass  # already gone: the DB row can still be removed


def _gcs_sign_urls(paths: List[str]) -> dict:
    """1-hour v4 signed GET URLs. Falls back to IAM signing when the credentials have no private key."""
    bucket = _gcs_bucket()
    expiry = timedelta(hours=1)
    iam_args = None
    urls = {}
    for path in paths:
        blob = bucket.blob(path)
        try:
            urls[path] = blob.generate_signed_url(version="v4", expiration=expiry, method="GET")
        except Exception:
            if iam_args is None:
                import google.auth
                from google.auth.transport.requests import Request
                creds, _ = google.auth.default()
                creds.refresh(Request())
                iam_args = {"service_account_email": creds.service_account_email, "access_token": creds.token}
            urls[path] = blob.generate_signed_url(version="v4", expiration=expiry, method="GET", **iam_args)
    return urls


def _sniff_image_ext(data: bytes) -> Optional[str]:
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def _sniff_document_ext(data: bytes) -> Optional[str]:
    """Images, or PDF (vet and lab reports)."""
    if data[:5] == b"%PDF-":
        return "pdf"
    return _sniff_image_ext(data)
