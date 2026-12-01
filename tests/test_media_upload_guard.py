"""The season media upload checks access before it reads the request body."""

from itertools import repeat

import pytest
from test_admin_console import admin_login
from test_online import client as client  # noqa: PLC0414
from test_online import settings as settings  # noqa: PLC0414

from app.modules.admin.dependencies import SESSION_COOKIE
from app.modules.story.controllers.upload_guard import MAX_UPLOAD_BODY

PATH = "/api/v1/admin/season-media"
CHUNK = bytes(1024 * 1024)
FILE_PART = (
    b'--edge\r\nContent-Disposition: form-data; name="file"; filename="a.glb"\r\n'
    b"Content-Type: model/gltf-binary\r\n\r\n"
)


def upload(client, headers):
    """POST an endless chunked body; return the status and the bytes read."""
    chunks = iter([FILE_PART])
    endless = repeat(CHUNK)
    read, sent = [], []

    async def receive():
        chunk = next(chunks, None) or next(endless)
        read.append(len(chunk))
        assert sum(read) < 4 * MAX_UPLOAD_BODY, "the body is not bounded"
        return {"type": "http.request", "body": chunk, "more_body": True}

    async def send(message):
        sent.append(message)

    headers = {"content-type": "multipart/form-data; boundary=edge", **headers}
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": PATH,
        "raw_path": PATH.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 443),
    }
    client.portal.call(client.app, scope, receive, send)
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    return status, sum(read)


@pytest.mark.integration
def test_upload_is_refused_before_its_body_is_read(client, settings):
    assert upload(client, {}) == (401, 0)
    admin_login(client, settings)
    session = {"cookie": f"{SESSION_COOKIE}={client.cookies[SESSION_COOKIE]}"}
    assert upload(client, session) == (403, 0)  # no CSRF token
    _, viewer = admin_login(client, settings, "viewer")
    viewing = {"cookie": f"{SESSION_COOKIE}={client.cookies[SESSION_COOKIE]}"}
    assert upload(client, {**viewing, **viewer}) == (403, 0)


@pytest.mark.integration
def test_upload_body_is_bounded(client, settings):
    _, csrf = admin_login(client, settings)
    session = {
        "cookie": f"{SESSION_COOKIE}={client.cookies[SESSION_COOKIE]}",
        **csrf,
    }
    declared = {**session, "content-length": str(MAX_UPLOAD_BODY + 1)}
    assert upload(client, declared) == (413, 0)
    # Without a declared length, reading stops just past the limit.
    status, read = upload(client, session)
    assert status == 413
    assert MAX_UPLOAD_BODY < read <= MAX_UPLOAD_BODY + len(CHUNK)
