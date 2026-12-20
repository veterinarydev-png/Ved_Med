from __future__ import annotations


class _UploadBodyLimitExceeded(Exception):
    pass


class UploadBodyLimitMiddleware:
    """Bound multipart upload request bodies before Starlette spools files to disk."""

    def __init__(
        self,
        app,
        *,
        attachment_limit: int = 26 * 1024 * 1024,
        profile_image_limit: int = 6 * 1024 * 1024,
    ):
        self.app = app
        self.attachment_limit = attachment_limit
        self.profile_image_limit = profile_image_limit

    def _limit_for(self, scope) -> int | None:
        if scope.get("type") != "http" or scope.get("method", "").upper() != "POST":
            return None
        path = scope.get("path", "")
        if path.startswith("/api/pets/") and path.endswith("/attachments"):
            return self.attachment_limit
        if path.startswith("/api/") and path.endswith("/photo"):
            return self.profile_image_limit
        return None

    @staticmethod
    async def _reject(send) -> None:
        body = b'{"detail":"Upload request body exceeds the allowed size"}'
        await send({
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"connection", b"close"),
            ],
        })
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        limit = self._limit_for(scope)
        if limit is None:
            await self.app(scope, receive, send)
            return

        content_length = next(
            (value for key, value in scope.get("headers", []) if key.lower() == b"content-length"),
            None,
        )
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except (TypeError, ValueError):
                declared_length = None
            if declared_length is not None and declared_length > limit:
                await self._reject(send)
                return

        bytes_received = 0
        response_started = False

        async def limited_receive():
            nonlocal bytes_received
            message = await receive()
            if message.get("type") == "http.request":
                bytes_received += len(message.get("body", b""))
                if bytes_received > limit:
                    raise _UploadBodyLimitExceeded
            return message

        async def tracked_send(message):
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _UploadBodyLimitExceeded:
            if not response_started:
                await self._reject(send)
