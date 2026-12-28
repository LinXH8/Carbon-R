"""The limits that stop a public deployment spending someone else's API budget."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.datastructures import Headers

from carbon_r import main
from carbon_r.ratelimit import (
    DAY_SECONDS,
    PRUNE_AT,
    WINDOW_SECONDS,
    RateLimiter,
    RateLimitMiddleware,
    client_key,
)


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


def limiter(per_minute=3, daily=0) -> tuple[RateLimiter, Clock]:
    clock = Clock()
    return RateLimiter(per_minute=per_minute, daily_model_calls=daily, clock=clock), clock


# --- the limiter ------------------------------------------------------------------


def test_requests_up_to_the_limit_are_allowed_then_refused():
    rl, _ = limiter(per_minute=3)
    assert [rl.check("a", "/chat").allowed for _ in range(4)] == [True, True, True, False]


def test_each_client_has_its_own_window():
    rl, _ = limiter(per_minute=1)
    assert rl.check("a", "/chat").allowed
    assert rl.check("b", "/chat").allowed
    assert not rl.check("a", "/chat").allowed


def test_the_window_slides_rather_than_resetting_on_the_minute():
    rl, clock = limiter(per_minute=2)
    rl.check("a", "/chat")
    clock.now += 40
    rl.check("a", "/chat")
    clock.now += 30  # the first call is 70 s old, the second 30 s
    assert rl.check("a", "/chat").allowed
    assert not rl.check("a", "/chat").allowed  # two inside the last 60 s again


def test_retry_after_is_the_wait_for_the_oldest_call_to_leave_the_window():
    rl, clock = limiter(per_minute=1)
    rl.check("a", "/chat")
    clock.now += 20
    decision = rl.check("a", "/chat")
    assert not decision.allowed
    assert 40 <= decision.retry_after <= 41


def test_a_refused_request_is_not_counted():
    rl, clock = limiter(per_minute=1)
    rl.check("a", "/chat")
    for _ in range(5):
        clock.now += 10
        assert not rl.check("a", "/chat").allowed
    clock.now += WINDOW_SECONDS  # 100 s after the one counted call: free again
    assert rl.check("a", "/chat").allowed


def test_zero_turns_a_limit_off():
    rl, _ = limiter(per_minute=0, daily=0)
    assert all(rl.check("a", "/chat").allowed for _ in range(100))


def test_the_daily_cap_counts_model_calls_across_all_clients():
    rl, _ = limiter(per_minute=0, daily=2)
    assert rl.check("a", "/chat").allowed
    assert rl.check("b", "/chat/stream").allowed
    refused = rl.check("c", "/chat")
    assert not refused.allowed
    assert "daily limit" in refused.reason


def test_an_upload_is_not_a_model_call():
    rl, _ = limiter(per_minute=0, daily=1)
    assert all(rl.check("a", "/upload").allowed for _ in range(5))
    assert rl.check("a", "/chat").allowed  # the cap is still unused


def test_the_daily_cap_rolls_over_after_a_day():
    rl, clock = limiter(per_minute=0, daily=1)
    rl.check("a", "/chat")
    assert not rl.check("a", "/chat").allowed
    clock.now += DAY_SECONDS
    assert rl.check("a", "/chat").allowed


def test_a_request_refused_by_the_minute_limit_does_not_spend_the_daily_cap():
    rl, _ = limiter(per_minute=1, daily=2)
    rl.check("a", "/chat")  # counted: 1 of 2
    assert not rl.check("a", "/chat").allowed  # refused by the window
    assert rl.check("b", "/chat").allowed  # 2 of 2: the refused call did not take a slot


def test_expired_clients_are_pruned_so_rotating_addresses_cannot_grow_the_table():
    rl, clock = limiter(per_minute=1)
    for n in range(PRUNE_AT + 1):
        rl.check(f"client-{n}", "/chat")
    clock.now += WINDOW_SECONDS
    rl.check("fresh", "/chat")
    rl.check("fresh-2", "/chat")  # over the threshold: the expired entries go
    assert len(rl._by_client) <= 3


# --- who is asking ----------------------------------------------------------------


def key(forwarded, peer="10.0.0.1", hops=1):
    headers = Headers({"x-forwarded-for": forwarded} if forwarded else {})
    return client_key(headers, peer, hops)


def test_one_trusted_hop_takes_the_last_entry_not_one_the_client_wrote():
    # The client sent "1.1.1.1"; the platform's proxy appended the address it actually saw.
    assert key("1.1.1.1, 203.0.113.9") == "203.0.113.9"


def test_two_trusted_hops_take_the_second_from_the_right():
    assert key("9.9.9.9, 203.0.113.9, 10.1.1.1", hops=2) == "203.0.113.9"


def test_without_the_header_the_socket_address_is_used():
    assert key(None) == "10.0.0.1"


def test_zero_trusted_hops_ignores_the_header():
    assert key("1.1.1.1", hops=0) == "10.0.0.1"


def test_a_header_shorter_than_the_trusted_hops_falls_back_to_the_socket():
    assert key("203.0.113.9", hops=2) == "10.0.0.1"


# --- the middleware ---------------------------------------------------------------


def app_with(rl: RateLimiter, hops=1) -> TestClient:
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, limiter=rl, trusted_hops=hops)

    @app.post("/chat")
    def chat():
        return {"ok": True}

    @app.post("/chat/stream")
    def chat_stream():
        return {"ok": True}

    @app.post("/upload")
    def upload():
        return {"ok": True}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/chat")
    def read_chat():
        return {"ok": True}

    return TestClient(app)


def test_the_limit_returns_429_with_retry_after_and_a_reason():
    client = app_with(RateLimiter(per_minute=2, daily_model_calls=0))
    assert client.post("/chat").status_code == 200
    assert client.post("/chat").status_code == 200
    refused = client.post("/chat")
    assert refused.status_code == 429
    assert int(refused.headers["retry-after"]) >= 1
    assert "2 a minute" in refused.json()["detail"]


def test_the_streaming_route_is_limited_too():
    client = app_with(RateLimiter(per_minute=1, daily_model_calls=0))
    assert client.post("/chat/stream").status_code == 200
    assert client.post("/chat/stream").status_code == 429


def test_the_routes_share_one_window_per_client():
    client = app_with(RateLimiter(per_minute=2, daily_model_calls=0))
    client.post("/chat")
    client.post("/upload")
    assert client.post("/chat/stream").status_code == 429


def test_health_and_reads_are_never_limited():
    client = app_with(RateLimiter(per_minute=1, daily_model_calls=1))
    client.post("/chat")
    assert all(client.get("/health").status_code == 200 for _ in range(10))
    assert all(client.get("/chat").status_code == 200 for _ in range(10))


def test_clients_are_told_apart_by_the_trusted_forwarded_entry():
    client = app_with(RateLimiter(per_minute=1, daily_model_calls=0))
    one = {"x-forwarded-for": "6.6.6.6, 203.0.113.1"}
    two = {"x-forwarded-for": "6.6.6.6, 203.0.113.2"}
    assert client.post("/chat", headers=one).status_code == 200
    assert client.post("/chat", headers=two).status_code == 200
    assert client.post("/chat", headers=one).status_code == 429
    # Changing the part the client controls does not buy a fresh window.
    spoofed = {"x-forwarded-for": "7.7.7.7, 203.0.113.1"}
    assert client.post("/chat", headers=spoofed).status_code == 429


# --- the real app -----------------------------------------------------------------


def test_the_app_has_the_limiter_installed_and_health_is_exempt(monkeypatch):
    monkeypatch.setattr(main.rate_limiter, "per_minute", 1)
    monkeypatch.setattr(main.rate_limiter, "daily_model_calls", 0)
    main.rate_limiter.reset()
    client = TestClient(main.app)
    try:
        # Unconfigured test environment: the route answers 503 before any model call, but
        # only after the limiter has counted the request.
        assert client.post("/chat", json={"message": "hi"}).status_code != 429
        assert client.post("/chat", json={"message": "hi"}).status_code == 429
        assert client.get("/health").status_code == 200
    finally:
        main.rate_limiter.reset()


def test_a_debug_line_masks_every_address_and_shows_the_key():
    from starlette.datastructures import Headers

    from carbon_r.ratelimit import describe_client, mask_address

    assert mask_address("203.0.113.77") == "203.0.113.x"
    assert mask_address("2001:db8::7") == "2001:db8::x"
    headers = Headers({"x-forwarded-for": "198.51.100.5, 203.0.113.77, 192.0.2.9"})
    line = describe_client(headers, "10.0.0.4", 2)
    assert "xff_entries=3" in line
    assert "key=203.0.113.x" in line
    assert "77" not in line and "198.51.100.5" not in line


def test_a_header_shorter_than_the_trusted_hops_is_warned_about_once(caplog):
    client = app_with(RateLimiter(per_minute=0, daily_model_calls=0), hops=3)
    with caplog.at_level("WARNING", logger="carbon_r.ratelimit"):
        client.post("/chat", headers={"x-forwarded-for": "203.0.113.5"})
        client.post("/chat", headers={"x-forwarded-for": "203.0.113.5"})
    warnings = [r for r in caplog.records if "TRUSTED_PROXY_HOPS=3" in r.getMessage()]
    assert len(warnings) == 1
    assert "203.0.113.5" not in warnings[0].getMessage()


def test_a_full_header_is_not_warned_about(caplog):
    client = app_with(RateLimiter(per_minute=0, daily_model_calls=0), hops=2)
    with caplog.at_level("WARNING", logger="carbon_r.ratelimit"):
        client.post("/chat", headers={"x-forwarded-for": "203.0.113.5, 192.0.2.9"})
    assert not [r for r in caplog.records if "TRUSTED_PROXY_HOPS" in r.getMessage()]
