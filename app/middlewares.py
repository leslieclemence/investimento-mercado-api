"""Middlewares HTTP compartilhados pela aplicação Mercado API.
"""

from __future__ import annotations

from collections.abc import Awaitable, Mapping

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

BODY_SIZE_LIMIT_BYTES = 10 * 1024 * 1024  # 10 MB para cotações/indicadores é mais que suficiente

SECURITY_HEADERS: dict[str, str] = {
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "img-src 'self' data: https://fastapi.tiangolo.com; "
        "font-src 'self' https://cdn.jsdelivr.net; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'"
    ),
    "Permissions-Policy": (
        "accelerometer=(), camera=(), geolocation=(), gyroscope=(), "
        "magnetometer=(), microphone=(), payment=(), usb=()"
    ),
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains; preload",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


class BodyTooLargeError(Exception):
    """Sinaliza que a requisição excedeu o limite configurado."""


class SecurityHeadersMiddleware:
    """Adiciona headers de segurança customizados em todas as respostas HTTP."""

    def __init__(
        self,
        app: ASGIApp,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self.app = app
        self.headers = dict(headers or SECURITY_HEADERS)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                for name, value in self.headers.items():
                    response_headers[name] = value
            await send(message)

        await self.app(scope, receive, send_with_security_headers)


class BodySizeLimitMiddleware:
    """Rejeita requisições HTTP cujo body ultrapasse o limite configurado."""

    def __init__(self, app: ASGIApp, max_body_size: int = BODY_SIZE_LIMIT_BYTES) -> None:
        self.app = app
        self.max_body_size = max_body_size

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        content_length = self._content_length(scope)
        if content_length is not None and content_length > self.max_body_size:
            await self._send_limit_response(scope, receive, send)
            return

        response_started = False

        async def send_with_state(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        receive_limited = self._limited_receive(receive)
        try:
            await self.app(scope, receive_limited, send_with_state)
        except BodyTooLargeError:
            if response_started:
                raise
            await self._send_limit_response(scope, receive, send)

    def _limited_receive(self, receive: Receive) -> Receive:
        received = 0

        async def receive_limited() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body_size:
                    raise BodyTooLargeError
            return message

        return receive_limited

    @staticmethod
    def _content_length(scope: Scope) -> int | None:
        headers = MutableHeaders(scope=scope)
        value = headers.get("content-length")
        if value is None:
            return None
        try:
            return int(value)
        except ValueError:
            return None

    def _send_limit_response(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> Awaitable[None]:
        response = JSONResponse(
            status_code=413,
            content={
                "detail": (
                    "Payload muito grande. "
                    f"Limite máximo: {self._format_limit()}."
                )
            },
        )
        return response(scope, receive, send)

    def _format_limit(self) -> str:
        if self.max_body_size % (1024 * 1024) == 0:
            return f"{self.max_body_size // (1024 * 1024)} MB"
        return f"{self.max_body_size} bytes"
