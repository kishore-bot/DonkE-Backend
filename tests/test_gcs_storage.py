import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from google.api_core.exceptions import Forbidden, NotFound
from google.auth.credentials import AnonymousCredentials
from google.cloud.storage import Client

from app.core.config import Settings
from app.core.gcs_storage import GcsStore
from app.core.storage import build_storage


def settings(**overrides) -> Settings:
    values = {
        "storage_provider": "gcs",
        "season_media_bucket": "private-donke",
        "season_media_region": "asia-south1",
    }
    return Settings(_env_file=None, **(values | overrides))


class FakeBlob:
    def __init__(self, bucket: FakeBucket, name: str):
        self.bucket, self.name = bucket, name

    def upload_from_string(self, data, content_type, timeout):
        self.bucket.objects[self.name] = content_type, data

    def delete(self, timeout):
        if self.name in self.bucket.denied:
            raise Forbidden("denied")
        if self.bucket.objects.pop(self.name, None) is None:
            raise NotFound("missing")

    def generate_signed_url(self, **options):
        self.bucket.signed.append(options)
        return f"https://storage.googleapis.com/{self.bucket.name}/{self.name}"


class FakeBucket:
    def __init__(self, name: str):
        self.name = name
        self.objects: dict[str, tuple[str, bytes]] = {}
        self.denied: set[str] = set()
        self.signed: list[dict] = []
        self.cors: list[dict] = []
        self.patched = False
        self.iam_configuration = SimpleNamespace()

    def blob(self, name: str) -> FakeBlob:
        return FakeBlob(self, name)

    def patch(self):
        self.patched = True


class FakeClient:
    def __init__(self, exists: bool = True):
        self.exists = exists
        self.created: list[tuple[str, str | None]] = []
        self.pages: list[list[SimpleNamespace]] = []
        self.buckets: dict[str, FakeBucket] = {}

    def bucket(self, name: str) -> FakeBucket:
        return self.buckets.setdefault(name, FakeBucket(name))

    def lookup_bucket(self, name: str):
        return self.buckets[name] if self.exists else None

    def create_bucket(self, bucket, location):
        self.created.append((bucket.name, location))
        return bucket

    def list_blobs(self, bucket, prefix, page_size):
        assert (bucket.name, prefix, page_size) == ("private-donke", "seasons/", 1000)
        return SimpleNamespace(pages=iter(self.pages))


class VmCredentials:
    """Like Compute Engine credentials: a token, but no private key."""

    def __init__(self):
        self.valid = False
        self.service_account_email = "donke@project.iam.gserviceaccount.com"
        self.token = None

    def refresh(self, request):
        self.valid, self.token = True, "access-token"


def test_upload_delete_and_missing_objects():
    client = FakeClient()
    store = GcsStore(settings(), client=client)
    asyncio.run(store.upload("seasons/a.wav", b"audio", "audio/wav"))
    assert client.bucket("private-donke").objects == {
        "seasons/a.wav": ("audio/wav", b"audio")
    }
    asyncio.run(store.delete("seasons/a.wav"))
    asyncio.run(store.delete("seasons/a.wav"))  # already gone: not an error
    assert client.bucket("private-donke").objects == {}


def test_delete_many_reports_only_real_failures():
    client = FakeClient()
    bucket = client.bucket("private-donke")
    bucket.objects = {"a": ("t", b""), "b": ("t", b"")}
    bucket.denied = {"b"}
    store = GcsStore(settings(), client=client)
    assert asyncio.run(store.delete_many(["a", "b", "gone"])) == ["b"]


def test_listing_keeps_only_objects_older_than_the_cutoff():
    client = FakeClient()
    cutoff = datetime(2026, 1, 1, tzinfo=UTC)
    client.pages = [
        [
            SimpleNamespace(name="seasons/a.glb", updated=cutoff - timedelta(hours=2)),
            SimpleNamespace(name="seasons/b.glb", updated=cutoff + timedelta(hours=1)),
        ],
        [SimpleNamespace(name="seasons/c.glb", updated=cutoff + timedelta(hours=1))],
        [SimpleNamespace(name="seasons/d.glb", updated=cutoff - timedelta(days=1))],
    ]
    store = GcsStore(settings(), client=client)

    async def collect():
        return [page async for page in store.key_pages_before("seasons/", cutoff)]

    assert asyncio.run(collect()) == [["seasons/a.glb"], ["seasons/d.glb"]]


def test_vm_credentials_sign_reads_through_iam():
    client = FakeClient()
    credentials = VmCredentials()
    store = GcsStore(settings(), client=client, credentials=credentials)
    url = asyncio.run(store.url("seasons/a.glb"))
    assert url == "https://storage.googleapis.com/private-donke/seasons/a.glb"
    assert client.bucket("private-donke").signed == [
        {
            "version": "v4",
            "method": "GET",
            "expiration": timedelta(seconds=300),
            "service_account_email": "donke@project.iam.gserviceaccount.com",
            "access_token": "access-token",
        }
    ]


def test_key_credentials_sign_locally():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from google.oauth2.service_account import Credentials

    pem = (
        rsa.generate_private_key(public_exponent=65537, key_size=2048)
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode()
    )
    credentials = Credentials.from_service_account_info(
        {
            "type": "service_account",
            "client_email": "donke@project.iam.gserviceaccount.com",
            "private_key": pem,
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    )
    client = Client(project="project", credentials=credentials)
    store = GcsStore(settings(), client=client, credentials=credentials)
    url = urlsplit(asyncio.run(store.url("seasons/a b.glb")))
    params = parse_qs(url.query)
    assert url.hostname == "storage.googleapis.com"
    assert url.path == "/private-donke/seasons/a%20b.glb"
    assert params["X-Goog-Expires"] == ["300"]
    assert "X-Goog-Signature" in params


def test_prepare_creates_a_private_bucket_and_sets_cors():
    client = FakeClient(exists=False)
    store = GcsStore(settings(), client=client)
    asyncio.run(store.prepare(["https://play.example"]))
    bucket = client.bucket("private-donke")
    assert client.created == [("private-donke", "asia-south1")]
    assert bucket.iam_configuration.public_access_prevention == "enforced"
    assert bucket.cors[0]["origin"] == ["https://play.example"]
    assert bucket.patched


def test_prepare_keeps_an_existing_bucket():
    client = FakeClient()
    asyncio.run(GcsStore(settings(), client=client).prepare([]))
    assert client.created == []
    assert not client.bucket("private-donke").patched


def test_registry_builds_gcs_from_application_default_credentials(monkeypatch):
    import google.auth

    monkeypatch.setattr(
        google.auth, "default", lambda scopes: (AnonymousCredentials(), "adc-project")
    )
    store = build_storage(settings(gcp_project_id="donke-prod"))
    assert isinstance(store, GcsStore)
    assert store.client.project == "donke-prod"
    assert build_storage(settings(season_media_bucket=None)) is None


@pytest.mark.parametrize("value", ["", None])
def test_blank_project_means_the_credentials_project(value):
    assert settings(gcp_project_id=value).gcp_project_id is None
