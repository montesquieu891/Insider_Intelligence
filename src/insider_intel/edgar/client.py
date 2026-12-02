"""SEC Fair Access compliant HTTP client with an immutable local cache.

Rules enforced here (CLAUDE.md §4.1):
- ``SEC_USER_AGENT`` must be set ("Name Surname email@domain"); otherwise fail fast
  before any request is built.
- At most 8 requests/second (sliding one-second window, process-local).
- Exponential backoff on HTTP 429 / 503 (honouring ``Retry-After`` when larger).
- Every downloaded resource is stored as-filed under ``data/raw/``; an existing
  cache file is always served from disk and never re-downloaded or overwritten.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CACHE_ROOT = PROJECT_ROOT / "data" / "raw"
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"

USER_AGENT_ENV_VAR = "SEC_USER_AGENT"
MAX_REQUESTS_PER_SECOND = 8
# 429/503 per Fair Access; 500/502/504 are transient gateway errors observed on EDGAR
# (a 502 hit the 2019q2 smoke run).
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
# Fair Access throttling signals: always honoured with the long exponential backoff, even
# under a fast-fallback policy (never "route around" a slow-down request).
THROTTLE_STATUS = frozenset({429, 503})
ALLOWED_HOST_SUFFIX = "sec.gov"


@dataclass(frozen=True)
class RetryPolicy:
    """Per-call retry policy.

    ``fast_statuses`` (and transport errors) get only the short ``fast_delays`` so the caller
    can move on to an alternative URL quickly; throttling statuses keep the long exponential
    backoff (up to ``max_throttle_retries``); any other status is raised immediately.
    """

    fast_delays: tuple[float, ...] = ()
    fast_statuses: frozenset[int] = frozenset()
    max_throttle_retries: int = 5


# Filing downloads: an instant 504 from the CDN edge on one URL form is common while the
# other form works, so retry it only twice (0.5 s, 1.5 s) and 404 never.
FAST_FALLBACK_POLICY = RetryPolicy(
    fast_delays=(0.5, 1.5), fast_statuses=frozenset({500, 502, 504}), max_throttle_retries=5
)

_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class MissingUserAgentError(RuntimeError):
    """SEC_USER_AGENT is missing, empty, or does not contain a contact email."""


class SecHttpError(RuntimeError):
    """Non-retryable HTTP error, or retryable error after exhausting retries."""

    def __init__(self, url: str, status_code: int, attempts: int) -> None:
        super().__init__(f"HTTP {status_code} for {url} after {attempts} attempt(s)")
        self.url = url
        self.status_code = status_code
        self.attempts = attempts


def resolve_user_agent(env_file: Path | None = DEFAULT_ENV_FILE) -> str:
    """Read and validate SEC_USER_AGENT from the environment (optionally a .env file).

    Raises MissingUserAgentError immediately; never returns a placeholder.
    """
    if env_file is not None and env_file.is_file():
        # utf-8-sig: PowerShell 5.1 `Set-Content -Encoding utf8` writes a BOM.
        load_dotenv(env_file, override=False, encoding="utf-8-sig")
    value = (os.environ.get(USER_AGENT_ENV_VAR) or "").strip().strip('"').strip("'").strip()
    if not value:
        raise MissingUserAgentError(
            f"{USER_AGENT_ENV_VAR} is not set. Copy .env.example to .env and set "
            f'{USER_AGENT_ENV_VAR}="Name Surname email@domain.com". No request was made.'
        )
    if not _EMAIL_RE.search(value) or len(value.split()) < 2:
        raise MissingUserAgentError(
            f"{USER_AGENT_ENV_VAR} must look like 'Name Surname email@domain.com' "
            "(SEC Fair Access). No request was made."
        )
    if value == "Nombre Apellido email@dominio.com":
        raise MissingUserAgentError(
            f"{USER_AGENT_ENV_VAR} still holds the .env.example placeholder. No request was made."
        )
    return value


class RateLimiter:
    """Sliding-window limiter: at most ``max_calls`` acquisitions per ``period`` seconds."""

    def __init__(
        self,
        max_calls: int = MAX_REQUESTS_PER_SECOND,
        period: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_calls < 1 or period <= 0:
            raise ValueError("max_calls must be >= 1 and period > 0")
        self.max_calls = max_calls
        self.period = period
        self._clock = clock
        self._sleep = sleep
        self._stamps: deque[float] = deque()
        self._lock = threading.Lock()

    @classmethod
    def from_rate(cls, rate: float, **kw: Any) -> RateLimiter:
        """Limiter for ``rate`` req/s that never exceeds ``ceil(rate) <= 8`` in any 1 s window.

        Integer rates use a 1-second sliding window; fractional rates space requests evenly
        (1 call per 1/rate s), which is strictly smoother.
        """
        if not 0 < rate <= MAX_REQUESTS_PER_SECOND:
            raise ValueError(f"rate must be in (0, {MAX_REQUESTS_PER_SECOND}] req/s, got {rate}")
        if float(rate).is_integer():
            return cls(max_calls=int(rate), period=1.0, **kw)
        return cls(max_calls=1, period=1.0 / rate, **kw)

    def acquire(self) -> None:
        with self._lock:
            while True:
                now = self._clock()
                while self._stamps and now - self._stamps[0] >= self.period:
                    self._stamps.popleft()
                if len(self._stamps) < self.max_calls:
                    self._stamps.append(now)
                    return
                wait = self.period - (now - self._stamps[0])
                self._sleep(max(wait, 0.0) + 1e-3)


class SecClient:
    """Fetch SEC resources through a rate-limited, retrying, cache-first client."""

    def __init__(
        self,
        user_agent: str | None = None,
        *,
        cache_root: Path = DEFAULT_CACHE_ROOT,
        env_file: Path | None = DEFAULT_ENV_FILE,
        rate_limiter: RateLimiter | None = None,
        max_retries: int = 5,
        backoff_base: float = 1.0,
        backoff_max: float = 60.0,
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        # Fail fast: validated before any network object is created.
        self.user_agent = user_agent.strip() if user_agent else resolve_user_agent(env_file)
        if not self.user_agent:
            raise MissingUserAgentError(f"{USER_AGENT_ENV_VAR} is empty. No request was made.")
        self.cache_root = Path(cache_root)
        self.rate_limiter = rate_limiter or RateLimiter(sleep=sleep)
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.backoff_max = backoff_max
        self._sleep = sleep
        self.network_requests = 0
        self.cache_hits = 0
        self.transport_errors = 0
        self._counter_lock = threading.Lock()  # counters are shared by worker threads
        self._http = httpx.Client(
            headers={
                "User-Agent": self.user_agent,
                "Accept-Encoding": "gzip, deflate",
            },
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )

    # -- context manager -------------------------------------------------
    def __enter__(self) -> SecClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    # -- public API ------------------------------------------------------
    def cache_path_for(self, cache_relpath: str | Path) -> Path:
        # Lexical normalisation only (no Path.resolve()): resolve() queries the filesystem and,
        # on Windows, raced with concurrent mkdir of the same parent in worker threads, making
        # valid paths look like they escaped the root.
        root = os.path.abspath(self.cache_root)
        path = os.path.abspath(os.path.join(root, cache_relpath))
        if os.path.commonpath([root, path]) != root or path == root:
            raise ValueError(f"cache path escapes cache root: {cache_relpath}")
        return Path(path)

    def fetch(self, url: str, cache_relpath: str | Path,
              policy: RetryPolicy | None = None) -> Path:
        """Return the local path of ``url``, downloading it only if not cached.

        ``policy=None`` keeps the default behaviour (long exponential backoff on every
        retryable status, up to ``max_retries``).
        """
        host = urlparse(url).hostname or ""
        if not (host == ALLOWED_HOST_SUFFIX or host.endswith("." + ALLOWED_HOST_SUFFIX)):
            raise ValueError(f"refusing non-SEC host: {host!r}")
        path = self.cache_path_for(cache_relpath)
        if path.is_file():  # cache hit: never touches the rate limiter nor the network
            with self._counter_lock:
                self.cache_hits += 1
            log.info("CACHE HIT   %s -> %s", url, path)
            return path
        log.info("NET FETCH   %s", url)
        content = (self._get_with_retries(url) if policy is None
                   else self._get_with_policy(url, policy))
        self._write_immutable(path, content)
        log.info("CACHED      %s (%d bytes)", path, len(content))
        return path

    def fetch_bytes(self, url: str, cache_relpath: str | Path) -> bytes:
        return self.fetch(url, cache_relpath).read_bytes()

    def get_uncached(self, url: str, policy: RetryPolicy | None = None) -> bytes:
        """Rate-limited, retrying GET that bypasses the immutable cache.

        Only for VOLATILE resources whose content changes between calls (T5: the EDGAR
        ``getcurrent`` Atom feed). Caching them immutably would freeze a stale snapshot, so the
        caller persists each response it uses as a timestamped snapshot instead.
        """
        host = urlparse(url).hostname or ""
        if not (host == ALLOWED_HOST_SUFFIX or host.endswith("." + ALLOWED_HOST_SUFFIX)):
            raise ValueError(f"refusing non-SEC host: {host!r}")
        log.info("NET VOLATILE %s", url)
        return (self._get_with_retries(url) if policy is None
                else self._get_with_policy(url, policy))

    # -- internals -------------------------------------------------------
    def _one_get(self, url: str) -> httpx.Response | httpx.TransportError:
        self.rate_limiter.acquire()
        with self._counter_lock:
            self.network_requests += 1
        try:
            return self._http.get(url)
        except httpx.TransportError as exc:
            with self._counter_lock:
                self.transport_errors += 1
            return exc

    def _get_with_policy(self, url: str, policy: RetryPolicy) -> bytes:
        attempt = fast_used = throttled = 0
        while True:
            attempt += 1
            res = self._one_get(url)
            if isinstance(res, httpx.TransportError):
                status, retry_after = 0, None
            else:
                status, retry_after = res.status_code, res.headers.get("Retry-After")
                if 200 <= status < 300:
                    return res.content
            if status in THROTTLE_STATUS and throttled < policy.max_throttle_retries:
                throttled += 1
                delay = self._backoff_delay(throttled, retry_after)
                log.warning("HTTP %d (throttle) for %s; backing off %.2fs", status, url, delay)
                self._sleep(delay)
                continue
            if (status == 0 or status in policy.fast_statuses) and fast_used < len(
                    policy.fast_delays):
                delay = policy.fast_delays[fast_used]
                fast_used += 1
                log.warning("%s for %s (fast retry %d/%d); waiting %.2fs",
                            f"HTTP {status}" if status else "transport error", url, fast_used,
                            len(policy.fast_delays), delay)
                self._sleep(delay)
                continue
            if isinstance(res, httpx.TransportError):
                raise SecHttpError(url, 0, attempt) from res
            raise SecHttpError(url, status, attempt)

    def _get_with_retries(self, url: str) -> bytes:
        attempt = 0
        while True:
            attempt += 1
            self.rate_limiter.acquire()
            with self._counter_lock:
                self.network_requests += 1
            try:
                response = self._http.get(url)
            except httpx.TransportError as exc:  # timeouts, resets: transient by nature
                with self._counter_lock:
                    self.transport_errors += 1
                if attempt <= self.max_retries:
                    delay = self._backoff_delay(attempt, None)
                    log.warning("%s for %s (attempt %d/%d); backing off %.2fs",
                                type(exc).__name__, url, attempt, self.max_retries + 1, delay)
                    self._sleep(delay)
                    continue
                raise SecHttpError(url, 0, attempt) from exc
            status = response.status_code
            if 200 <= status < 300:
                return response.content
            if status in RETRYABLE_STATUS and attempt <= self.max_retries:
                delay = self._backoff_delay(attempt, response.headers.get("Retry-After"))
                log.warning(
                    "HTTP %d for %s (attempt %d/%d); backing off %.2fs",
                    status, url, attempt, self.max_retries + 1, delay,
                )
                self._sleep(delay)
                continue
            raise SecHttpError(url, status, attempt)

    def _backoff_delay(self, attempt: int, retry_after: str | None) -> float:
        delay = min(self.backoff_base * (2 ** (attempt - 1)), self.backoff_max)
        if retry_after is not None:
            with contextlib.suppress(ValueError):  # HTTP-date form: keep computed backoff
                delay = max(delay, min(float(retry_after), self.backoff_max))
        return delay

    @staticmethod
    def _write_immutable(path: Path, content: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(content)
        if path.exists():  # another writer won the race; keep the first as-filed copy
            tmp.unlink()
            return
        tmp.replace(path)
