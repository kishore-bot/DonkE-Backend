"""Google Cloud Storage, authenticated with Application Default Credentials.

On a GCP VM that is the VM's service account, so no key file is needed. A
service account with no private key (any VM or Cloud Run identity) cannot sign
URLs itself; reads are then signed through the IAM signBlob API, which needs
the account to hold roles/iam.serviceAccountTokenCreator on itself.
"""

import threading
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any

from anyio import to_thread
from google.api_core.exceptions import NotFound

from app.core.config import Settings

SIGNED_URL_SECONDS = 300
SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]


class GcsStore:
    """The client is thread-safe; it blocks, so calls run in worker threads."""

    def __init__(self, settings: Settings, client: Any = None, credentials: Any = None):
        assert settings.season_media_bucket
        if client is None:
            from google.auth import default  # noqa: PLC0415 - loads on use
            from google.cloud.storage import Client  # noqa: PLC0415

            credentials, project = default(scopes=SCOPES)
            client = Client(
                project=settings.gcp_project_id or project, credentials=credentials
            )
        self.client = client
        self.credentials = credentials
        self.location = settings.season_media_region
        self.bucket = client.bucket(settings.season_media_bucket)
        self._refresh = threading.Lock()

    async def upload(self, key: str, data: bytes, content_type: str) -> None:
        await to_thread.run_sync(self._upload, key, data, content_type)

    def _upload(self, key: str, data: bytes, content_type: str) -> None:
        self.bucket.blob(key).upload_from_string(
            data, content_type=content_type, timeout=30
        )

    async def delete(self, key: str) -> None:
        await to_thread.run_sync(self._delete, key)

    def _delete(self, key: str) -> bool:
        """Deleting a missing object succeeds, as on S3."""
        try:
            self.bucket.blob(key).delete(timeout=10)
        except NotFound:
            pass
        except Exception:
            return False
        return True

    async def delete_many(self, keys: list[str]) -> list[str]:
        return await to_thread.run_sync(self._delete_many, keys)

    def _delete_many(self, keys: list[str]) -> list[str]:
        return [key for key in keys if not self._delete(key)]

    async def key_pages_before(
        self, prefix: str, before: datetime
    ) -> AsyncIterator[list[str]]:
        listing = self.client.list_blobs(self.bucket, prefix=prefix, page_size=1000)
        pages = iter(listing.pages)
        while (page := await to_thread.run_sync(next, pages, None)) is not None:
            keys = [blob.name for blob in page if blob.updated < before]
            if keys:
                yield keys

    async def url(self, key: str) -> str:
        return await to_thread.run_sync(self._url, key)

    def _url(self, key: str) -> str:
        blob = self.bucket.blob(key)
        options: dict[str, Any] = {
            "version": "v4",
            "method": "GET",
            "expiration": timedelta(seconds=SIGNED_URL_SECONDS),
        }
        if not _can_sign(self.credentials):
            options |= self._iam_signing()
        return blob.generate_signed_url(**options)

    def _iam_signing(self) -> dict[str, str]:
        credentials = self.credentials
        with self._refresh:
            if not credentials.valid:
                from google.auth.transport.requests import Request  # noqa: PLC0415

                credentials.refresh(Request())
            return {
                "service_account_email": credentials.service_account_email,
                "access_token": credentials.token,
            }

    async def prepare(self, cors_origins: list[str]) -> None:
        await to_thread.run_sync(self._prepare, cors_origins)

    def _prepare(self, cors_origins: list[str]) -> None:
        bucket = self.client.lookup_bucket(self.bucket.name)
        if bucket is None:
            bucket = self.bucket
            bucket.iam_configuration.uniform_bucket_level_access_enabled = True
            bucket.iam_configuration.public_access_prevention = "enforced"
            bucket = self.client.create_bucket(bucket, location=self.location)
        if cors_origins:
            bucket.cors = [
                {
                    "origin": cors_origins,
                    "method": ["GET", "HEAD"],
                    "responseHeader": ["*"],
                    "maxAgeSeconds": 3600,
                }
            ]
            bucket.patch()


def _can_sign(credentials: Any) -> bool:
    """True for credentials holding a private key, such as a key file."""
    from google.auth.credentials import Signing  # noqa: PLC0415

    return credentials is None or isinstance(credentials, Signing)
