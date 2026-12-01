"""Unit tests for the SEC Fair Access client. No real network traffic is emitted."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from insider_intel.edgar.client import (
    USER_AGENT_ENV_VAR,
    MissingUserAgentError,
    RateLimiter,
    SecClient,
    SecHttpError,
)

UA = "Test Researcher test@example.com"
URL = "https://www.sec.gov/Archives/edgar/data/1/0000000001-24-000001.txt"


class FakeClock:
    """Deterministic monotonic clock whose sleep advances time."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def counting_transport(responses: list[httpx.Response]) -> tuple[httpx.MockTransport, list]:
    calls: list[httpx.Request] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return httpx.MockTransport(handler), calls


def make_client(tmp_path: Path, transport: httpx.MockTransport, **kw) -> SecClient:
    clock = FakeClock()
    return SecClient(
        UA,
        cache_root=tmp_path / "raw",
        env_file=None,
        transport=transport,
        rate_limiter=RateLimiter(clock=clock, sleep=clock.sleep),
        sleep=kw.pop("sleep", clock.sleep),
        **kw,
    )


# --- fail fast ----------------------------------------------------------------


@pytest.mark.parametrize(
    "value", [None, "", "   ", "NoEmailHere", "Nombre Apellido email@dominio.com"]
)
def test_fail_fast_without_valid_user_agent(monkeypatch, tmp_path, value):
    if value is None:
        monkeypatch.delenv(USER_AGENT_ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(USER_AGENT_ENV_VAR, value)

    def explode(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("a request was emitted without a valid User-Agent")

    with pytest.raises(MissingUserAgentError):
        SecClient(
            cache_root=tmp_path,
            env_file=tmp_path / "missing.env",
            transport=httpx.MockTransport(explode),
        )


def test_user_agent_read_from_env_file(monkeypatch, tmp_path):
    monkeypatch.delenv(USER_AGENT_ENV_VAR, raising=False)
    env = tmp_path / ".env"
    env.write_text(f'{USER_AGENT_ENV_VAR}="{UA}"\n', encoding="utf-8")
    transport, calls = counting_transport([httpx.Response(200, content=b"ok")])
    client = SecClient(cache_root=tmp_path / "raw", env_file=env, transport=transport)
    client.fetch(URL, "x.txt")
    assert calls[0].headers["User-Agent"] == UA


# --- cache --------------------------------------------------------------------


def test_cache_hit_avoids_network(tmp_path):
    transport, calls = counting_transport([httpx.Response(200, content=b"as-filed bytes")])
    client = make_client(tmp_path, transport)

    first = client.fetch(URL, "filings/a.txt")
    second = client.fetch(URL, "filings/a.txt")
    third = client.fetch_bytes(URL, "filings/a.txt")

    assert len(calls) == 1
    assert first == second
    assert third == b"as-filed bytes"
    assert client.network_requests == 1
    assert client.cache_hits == 2


def test_existing_cache_file_is_never_overwritten(tmp_path):
    cached = tmp_path / "raw" / "filings" / "a.txt"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"original")
    transport, calls = counting_transport([httpx.Response(200, content=b"new")])
    client = make_client(tmp_path, transport)

    assert client.fetch_bytes(URL, "filings/a.txt") == b"original"
    assert calls == []


def test_cache_path_cannot_escape_root(tmp_path):
    transport, _ = counting_transport([httpx.Response(200)])
    client = make_client(tmp_path, transport)
    with pytest.raises(ValueError):
        client.fetch(URL, "../outside.txt")


def test_refuses_non_sec_host(tmp_path):
    transport, calls = counting_transport([httpx.Response(200)])
    client = make_client(tmp_path, transport)
    with pytest.raises(ValueError):
        client.fetch("https://example.com/x", "x")
    assert calls == []


# --- retries ------------------------------------------------------------------


def test_retries_on_429_with_exponential_backoff(tmp_path):
    transport, calls = counting_transport(
        [
            httpx.Response(429),
            httpx.Response(429),
            httpx.Response(200, content=b"finally"),
        ]
    )
    sleeps: list[float] = []
    client = make_client(tmp_path, transport, sleep=sleeps.append, backoff_base=0.5)

    assert client.fetch_bytes(URL, "r.txt") == b"finally"
    assert len(calls) == 3
    assert sleeps == [0.5, 1.0]


def test_retries_on_503_and_honours_retry_after(tmp_path):
    transport, calls = counting_transport(
        [httpx.Response(503, headers={"Retry-After": "7"}), httpx.Response(200, content=b"ok")]
    )
    sleeps: list[float] = []
    client = make_client(tmp_path, transport, sleep=sleeps.append, backoff_base=1.0)

    client.fetch(URL, "r.txt")
    assert len(calls) == 2
    assert sleeps == [7.0]


def test_gives_up_after_max_retries_and_caches_nothing(tmp_path):
    transport, calls = counting_transport([httpx.Response(429)])
    client = make_client(tmp_path, transport, sleep=lambda s: None, max_retries=3)

    with pytest.raises(SecHttpError) as exc:
        client.fetch(URL, "r.txt")
    assert exc.value.status_code == 429
    assert len(calls) == 4
    assert not (tmp_path / "raw" / "r.txt").exists()


@pytest.mark.parametrize("status", [500, 502, 504])
def test_transient_5xx_is_retried(tmp_path, status):
    transport, calls = counting_transport(
        [httpx.Response(status), httpx.Response(200, content=b"ok")]
    )
    client = make_client(tmp_path, transport, sleep=lambda s: None)
    assert client.fetch_bytes(URL, "r.txt") == b"ok"
    assert len(calls) == 2


def test_404_is_not_retried(tmp_path):
    transport, calls = counting_transport([httpx.Response(404)])
    client = make_client(tmp_path, transport, sleep=lambda s: None)
    with pytest.raises(SecHttpError) as exc:
        client.fetch(URL, "r.txt")
    assert exc.value.status_code == 404
    assert len(calls) == 1


# --- rate limit ---------------------------------------------------------------


def test_rate_limiter_never_exceeds_8_per_second():
    clock = FakeClock()
    limiter = RateLimiter(max_calls=8, period=1.0, clock=clock, sleep=clock.sleep)
    stamps = []
    for _ in range(40):
        limiter.acquire()
        stamps.append(clock.now)

    for i in range(len(stamps)):
        in_window = [t for t in stamps[i:] if t - stamps[i] < 1.0]
        assert len(in_window) <= 8
    # 40 calls at <= 8/s need at least 4 full seconds after the first.
    assert stamps[-1] - stamps[0] >= 4.0


def test_client_requests_respect_rate_limit(tmp_path):
    clock = FakeClock()
    request_times: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        request_times.append(clock.now)
        return httpx.Response(200, content=b"x")

    client = SecClient(
        UA,
        cache_root=tmp_path,
        env_file=None,
        transport=httpx.MockTransport(handler),
        rate_limiter=RateLimiter(clock=clock, sleep=clock.sleep),
        sleep=clock.sleep,
    )
    for i in range(20):
        client.fetch(f"{URL}?n={i}", f"f{i}.txt")

    assert len(request_times) == 20
    for i, t0 in enumerate(request_times):
        assert sum(1 for t in request_times[i:] if t - t0 < 1.0) <= 8
