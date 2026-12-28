"""Rate limiting for the routes that cost money or disk.

Since the conversation interface, a visitor can ask a question without uploading anything,
so every message sent to `/chat` or `/chat/stream` is at least one model call. Left open, a
public deployment is a way to spend someone else's API budget. Two limits guard that:

- **Per client, per minute**, on `/chat`, `/chat/stream` and `/upload`: a sliding window, so a
  burst at the end of one minute and the start of the next is counted as the burst it is.
- **Per day, for the whole app**, on `/chat` and `/chat/stream` only: a ceiling on model
  calls however many clients there are. It is the cost guard of last resort.

The state is in this process, which is correct only because the app is already a single
instance: sessions are in memory too (`agent/session.py`), so a second worker would break
the conversation before it broke the limit. A rejected request is not counted, so being
limited does not lengthen the wait.

`/health` and the static pages are not limited: a platform's health check must never be
answered with a 429.
"""

from __future__ import annotations

import json
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

log = logging.getLogger("carbon_r.ratelimit")

WINDOW_SECONDS = 60.0
DAY_SECONDS = 86_400.0

# POSTs that are limited per client, and the subset of those that start a model call.
LIMITED_PATHS = frozenset({"/chat", "/chat/stream", "/upload"})
MODEL_PATHS = frozenset({"/chat", "/chat/stream"})

# Bounds the table when the key is attacker-influenced: expired entries are dropped once
# there are this many clients, so rotating addresses cannot grow it without limit.
PRUNE_AT = 1_000


@dataclass(frozen=True)
class Decision:
    allowed: bool
    retry_after: int = 0
    reason: str = ""


class RateLimiter:
    """Sliding-window limits per client, and a rolling daily cap on model calls.

    A limit of 0 turns that limit off, so a local run can leave both unset.
    """

    def __init__(
        self,
        per_minute: int = 10,
        daily_model_calls: int = 500,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.per_minute = per_minute
        self.daily_model_calls = daily_model_calls
        self._clock = clock
        self._by_client: dict[str, deque[float]] = {}
        self._model_calls: deque[float] = deque()

    def reset(self) -> None:
        self._by_client.clear()
        self._model_calls.clear()

    def check(self, client: str, path: str) -> Decision:
        """Decide one request, and count it only if it is allowed."""
        now = self._clock()
        uses_model = path in MODEL_PATHS

        if uses_model and self.daily_model_calls:
            calls = self._model_calls
            while calls and now - calls[0] >= DAY_SECONDS:
                calls.popleft()
            if len(calls) >= self.daily_model_calls:
                return Decision(
                    False,
                    _seconds_until(calls[0] + DAY_SECONDS, now),
                    "The daily limit on questions for this app has been reached. "
                    "Please try again later.",
                )

        if self.per_minute:
            window = self._by_client.setdefault(client, deque())
            while window and now - window[0] >= WINDOW_SECONDS:
                window.popleft()
            if len(window) >= self.per_minute:
                return Decision(
                    False,
                    _seconds_until(window[0] + WINDOW_SECONDS, now),
                    f"Too many requests: the limit is {self.per_minute} a minute.",
                )
            window.append(now)
            if len(self._by_client) > PRUNE_AT:
                self._prune(now)

        if uses_model and self.daily_model_calls:
            self._model_calls.append(now)
        return Decision(True)

    def _prune(self, now: float) -> None:
        for client in [
            c for c, w in self._by_client.items() if not w or now - w[-1] >= WINDOW_SECONDS
        ]:
            del self._by_client[client]


def _seconds_until(moment: float, now: float) -> int:
    """Whole seconds to wait, rounded up and never below one."""
    return max(1, int(moment - now) + 1)


def client_key(headers: Headers, peer: str | None, trusted_hops: int) -> str:
    """Who is asking, for the per-client window.

    Behind a proxy the socket address is the proxy's, so every visitor would share one
    window. `X-Forwarded-For` is a list the client may start itself; each proxy appends the
    address it saw. Only the entries the app's own proxies added can be believed, so the
    key is counted from the RIGHT: with one trusted hop, the last entry. 0 trusted hops
    ignores the header altogether, which is right when the app is reached directly.
    """
    if trusted_hops > 0:
        forwarded = [part.strip() for part in headers.get("x-forwarded-for", "").split(",")]
        forwarded = [part for part in forwarded if part]
        if len(forwarded) >= trusted_hops:
            return forwarded[-trusted_hops]
    return peer or "unknown"


def mask_address(address: str) -> str:
    """Hide the last part of an address for a log line: `203.0.113.77` -> `203.0.113.x`."""
    if "." in address:
        return address.rsplit(".", 1)[0] + ".x"
    return address.rsplit(":", 1)[0] + ":x" if ":" in address else "?"


def describe_client(headers: Headers, peer: str | None, trusted_hops: int) -> str:
    """What the key was built from, masked. For RATE_LIMIT_DEBUG only."""
    parts = [p.strip() for p in headers.get("x-forwarded-for", "").split(",") if p.strip()]
    shown = " | ".join(mask_address(p) for p in parts) or "(none)"
    key = client_key(headers, peer, trusted_hops)
    return (
        f"xff_entries={len(parts)} [{shown}] peer={mask_address(peer or '')} "
        f"hops={trusted_hops} key={mask_address(key)}"
    )


class RateLimitMiddleware:
    """Pure ASGI, so a streamed response is never buffered or wrapped."""

    def __init__(
        self, app: ASGIApp, limiter: RateLimiter, trusted_hops: int = 1, debug: bool = False
    ) -> None:
        self.app = app
        self.debug = debug
        self.limiter = limiter
        self.trusted_hops = trusted_hops
        self._warned_short = False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"] not in LIMITED_PATHS
        ):
            await self.app(scope, receive, send)
            return

        peer = scope["client"][0] if scope.get("client") else None
        key = client_key(Headers(scope=scope), peer, self.trusted_hops)
        if self.trusted_hops > 0 and not self._warned_short:
            entries = [
                p for p in Headers(scope=scope).get("x-forwarded-for", "").split(",") if p.strip()
            ]
            if len(entries) < self.trusted_hops:
                # Once per process: a setting larger than the real proxy chain means every
                # visitor shares the peer's window, and nothing else would say so.
                self._warned_short = True
                log.warning(
                    "X-Forwarded-For has %d entries but TRUSTED_PROXY_HOPS=%d; keying on the "
                    "socket peer. If the app is behind a proxy, the setting is too high.",
                    len(entries),
                    self.trusted_hops,
                )
        if self.debug:
            log.info("client %s", describe_client(Headers(scope=scope), peer, self.trusted_hops))
        decision = self.limiter.check(key, scope["path"])
        if decision.allowed:
            await self.app(scope, receive, send)
            return

        body = json.dumps({"detail": decision.reason}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"retry-after", str(decision.retry_after).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
