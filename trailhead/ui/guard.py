"""Checks on API requests that Gradio leaves to the app."""

from __future__ import annotations

import json
from typing import Any

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Event data only: GPX files go through the upload route, which has its own limit.
MAX_BODY_BYTES = 2 * 1024 * 1024


class RequestGuard:
    """Refuses oversized event data, and file inputs given as a web address.

    Gradio would download such an address to this server without a size limit.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or _is_upload(scope):
            await self.app(scope, receive, send)
            return
        body = b""
        more = True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > MAX_BODY_BYTES:
                await PlainTextResponse("Request too large", 413)(scope, receive, send)
                return
        if _has_remote_file(body):
            await PlainTextResponse("Files must be uploaded", 400)(scope, receive, send)
            return

        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)


def _is_upload(scope: Scope) -> bool:
    return scope["path"].rstrip("/").endswith("/upload")


def _has_remote_file(body: bytes) -> bool:
    try:
        pending: list[Any] = [json.loads(body)]
    except RecursionError:
        return True
    except ValueError:
        return False  # not JSON, so Gradio will not read a file from it either
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            path = value.get("path")
            if isinstance(path, str) and path.strip().lower().startswith(("http:", "https:")):
                return True
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    return False
