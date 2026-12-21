from __future__ import annotations

import asyncio

from app.request_limits import UploadBodyLimitMiddleware


def _run_request(path, chunks, *, headers=(), attachment_limit=10, profile_image_limit=5):
    sent = []
    messages = [
        {"type": "http.request", "body": chunk, "more_body": index < len(chunks) - 1}
        for index, chunk in enumerate(chunks)
    ]
    called = {"value": False}

    async def receive():
        if messages:
            return messages.pop(0)
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    async def downstream(scope, receive, send):
        # Model multipart parsing before the endpoint handler: the handler is
        # reached only after the complete request body has been consumed.
        while True:
            message = await receive()
            if message.get("type") == "http.disconnect":
                return
            if message.get("type") == "http.request" and not message.get("more_body", False):
                break
        called["value"] = True
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    scope = {"type": "http", "method": "POST", "path": path, "headers": list(headers)}
    middleware = UploadBodyLimitMiddleware(
        downstream, attachment_limit=attachment_limit, profile_image_limit=profile_image_limit
    )
    asyncio.run(middleware(scope, receive, send))
    status = next(message["status"] for message in sent if message["type"] == "http.response.start")
    return status, called["value"]


def test_chunked_attachment_body_is_rejected_before_route_runs():
    status, called = _run_request("/api/pets/7/attachments", [b"123456", b"78901"])
    assert status == 413
    assert called is False


def test_declared_oversized_attachment_is_rejected_before_body_is_read():
    status, called = _run_request(
        "/api/pets/7/attachments", [], headers=[(b"content-length", b"11")]
    )
    assert status == 413
    assert called is False


def test_profile_photo_uses_its_smaller_request_limit():
    status, _ = _run_request("/api/pets/7/photo", [b"123456"])
    assert status == 413


def test_upload_limit_does_not_block_small_or_non_upload_requests():
    allowed_upload, _ = _run_request("/api/pets/7/attachments", [b"1234567890"])
    ordinary_api, _ = _run_request("/api/pets/7", [b"x" * 100])
    assert allowed_upload == 200
    assert ordinary_api == 200
