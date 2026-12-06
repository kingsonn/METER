"""Provider-agnostic transport for the eval harness.

A lab points this at whatever endpoint it has: Gemini's native API, any
OpenAI-compatible server (Groq, OpenRouter, Together, vLLM, Ollama) or
Anthropic's Messages API. The transport only moves bytes and reports what the
endpoint said; pacing, accounting and the trace live beside it so one run has
one budget.

Two rules the code enforces rather than documents:

- A run never switches provider or endpoint mid-flight. The limiter is bound to
  one (provider, model, base_url) for the life of the run; when that endpoint is
  rate-limited the run waits for the reset. Falling back to another endpoint
  would silently change what the score is about.
- A daily ledger outlives the process. Every successful call is written to
  ``worker/.cache/eval/ledger.json`` under (provider, model, UTC day) before the
  next call is allowed, so two runs on the same day share one quota instead of
  each believing it has the whole budget.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "worker" / ".cache" / "eval" / "ledger.json"


@dataclass(frozen=True)
class Endpoint:
    """One model on one server. The unit a run is bound to."""

    provider: str
    model: str
    base_url: str
    api_key_env: str
    label: str = ""

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.model}"

    @property
    def slug(self) -> str:
        return re.sub(r"[^a-zA-Z0-9._-]+", "-", f"{self.provider}-{self.model}")


# Model ids are configuration, not truth: a lab overrides them with --model.
# The defaults are the two Google endpoints the harness was calibrated on plus
# the Groq vision endpoint the smoke run uses.
CATALOG: tuple[Endpoint, ...] = (
    Endpoint(
        "gemini",
        "gemma-4-26b-a4b-it",
        "https://generativelanguage.googleapis.com",
        "GEMINI_API_KEY",
        "Gemma 4 26B A4B",
    ),
    Endpoint(
        "gemini",
        "gemini-3.1-flash-lite",
        "https://generativelanguage.googleapis.com",
        "GEMINI_API_KEY",
        "Gemini 3.1 Flash Lite",
    ),
    Endpoint(
        "groq",
        "qwen/qwen3.8-27b",
        "https://api.groq.com/openai/v1",
        "GROQ_API_KEY",
        "Qwen 3.8 27B (Groq)",
    ),
)

BASE_URLS = {
    "gemini": "https://generativelanguage.googleapis.com",
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "together": "https://api.together.xyz/v1",
    "vllm": "http://127.0.0.1:8000/v1",
    "ollama": "http://127.0.0.1:11434/v1",
    "anthropic": "https://api.anthropic.com",
}

KEY_ENVS = {
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "together": "TOGETHER_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "vllm": "",
    "ollama": "",
}

OPENAI_COMPATIBLE = {"openai", "groq", "openrouter", "together", "vllm", "ollama"}


def resolve(
    provider: str, model: str, base_url: str | None = None, label: str | None = None
) -> Endpoint:
    if provider not in BASE_URLS:
        raise ValueError(
            f"unknown provider {provider!r}; one of {', '.join(sorted(BASE_URLS))}"
        )
    return Endpoint(
        provider=provider,
        model=model,
        base_url=(base_url or BASE_URLS[provider]).rstrip("/"),
        api_key_env=KEY_ENVS.get(provider, ""),
        label=label or model,
    )


@dataclass(frozen=True)
class Limits:
    """Provider-side pacing. None means unmeasured, not unlimited."""

    rpm: int | None = None
    tpm: int | None = None
    rpd: int | None = None
    tpd: int | None = None


# Free-tier defaults for the endpoints this workspace actually reaches. They are
# starting points the limiter corrects from response headers, not guarantees.
DEFAULT_LIMITS = {
    "gemini": Limits(rpm=10, rpd=250),
    # Measured on the free tier 2026-12-06: 8k tokens/minute and 200k tokens/day
    # are what actually bind — 1000 requests/day would never be reached, because
    # a dashboard image costs ~2k input tokens.
    "groq": Limits(rpm=30, tpm=8_000, rpd=1_000, tpd=200_000),
    "anthropic": Limits(rpm=50),
    "openai": Limits(rpm=60),
}
FALLBACK_LIMITS = Limits(rpm=30)


class BudgetExceeded(RuntimeError):
    """The run's own cap (calls, dollars) or the provider's daily quota is spent."""


@dataclass
class CallResult:
    text: str
    latency_ms: float
    status: int
    finish_reason: str | None
    tokens_in: int
    tokens_out: int
    cost_usd: float | None = None
    headers: dict[str, str] = field(default_factory=dict)


def _duration(text: str | None) -> float | None:
    """Groq's '7.66s', '1m2s', '120ms' and bare numbers of seconds."""
    if not text:
        return None
    text = text.strip().lower()
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return float(text)
    total = 0.0
    matched = False
    for value, unit in re.findall(r"(\d+(?:\.\d+)?)(ms|h|m|s)", text):
        matched = True
        scale = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}[unit]
        total += float(value) * scale
    return total if matched else None


def _retry_delay(headers: Mapping[str, str], body: str) -> float | None:
    """Seconds until the provider will take the next call.

    An explicit ``retry-after`` wins. Then the provider's own hint in the error
    body (Gemini's ``retryDelay``, Groq's "Please try again in 18.55s"). Only
    then the window resets, earliest first: Groq sends a four-minute
    *requests* reset beside a twenty-second *tokens* reset, and the token
    window is the one a vision call exhausts — parking on the requests reset
    turned a 78-item arm into hours of sleep.
    """
    wait = _duration(headers.get("retry-after"))
    if wait is not None:
        return wait
    for pattern in (
        r'"retryDelay"\s*:\s*"([^"]+)"',
        r"try again in\s+([0-9.]+\s*(?:ms|h|m|s))",
    ):
        found = re.search(pattern, body or "", re.I)
        if found:
            hinted = _duration(found.group(1))
            if hinted is not None:
                return hinted
    resets = [
        _duration(headers.get(name))
        for name in ("x-ratelimit-reset-requests", "x-ratelimit-reset-tokens")
    ]
    known = [r for r in resets if r is not None]
    return min(known) if known else None


class Ledger:
    """Calls and spend per (provider, model, UTC day), persisted across runs."""

    def __init__(
        self, path: Path | str = LEDGER, clock: Callable[[], float] = time.time
    ) -> None:
        self.path = Path(path)
        self._clock = clock
        self.rows: dict[str, dict[str, Any]] = {}
        if self.path.exists():
            try:
                self.rows = json.loads(self.path.read_text())
            except json.JSONDecodeError:
                self.rows = {}

    def day(self) -> str:
        return time.strftime("%Y-%m-%d", time.gmtime(self._clock()))

    def entry(self, key: str) -> dict[str, Any]:
        day = self.day()
        row = self.rows.get(key)
        if not row or row.get("date") != day:
            row = {"date": day, "calls": 0, "tokens_in": 0, "tokens_out": 0, "usd": 0.0}
            self.rows[key] = row
        return row

    def add(self, key: str, tokens_in: int, tokens_out: int, cost: float | None) -> None:
        row = self.entry(key)
        row["calls"] += 1
        row["tokens_in"] += max(0, int(tokens_in))
        row["tokens_out"] += max(0, int(tokens_out))
        row["usd"] = round(float(row["usd"]) + float(cost or 0.0), 8)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.rows, indent=1, sort_keys=True))
        tmp.replace(self.path)

    def today(self, key: str) -> dict[str, Any]:
        return dict(self.entry(key))


class Limiter:
    """Paces calls to one endpoint and parks the run when the provider says stop.

    ``acquire`` sleeps until the next call is allowed; ``observe`` teaches the
    limiter what the provider's headers say about the window; ``record`` books
    the call in the ledger. Nothing here retries or re-routes: a 429 is handled
    by waiting for the stated reset, and a spent daily quota raises
    ``BudgetExceeded`` so the run can stop with partial, honest results.
    """

    def __init__(
        self,
        key: str,
        limits: Limits | None,
        ledger: Ledger,
        *,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.key = key
        self.limits = limits or FALLBACK_LIMITS
        self.ledger = ledger
        self._clock = clock
        self._sleep = sleep
        self._calls: deque[float] = deque()
        self._tokens: deque[tuple[float, int]] = deque()
        self._blocked_until = 0.0
        self.waited_s = 0.0

    def _window(self, span: float = 60.0) -> None:
        now = self._clock()
        while self._calls and now - self._calls[0] > span:
            self._calls.popleft()
        while self._tokens and now - self._tokens[0][0] > span:
            self._tokens.popleft()

    def _wait(self, seconds: float) -> None:
        if seconds > 0:
            self.waited_s += seconds
            self._sleep(seconds)

    def acquire(self, est_tokens: int = 0) -> None:
        if self.limits.rpd is not None:
            used = self.ledger.today(self.key)["calls"]
            if used >= self.limits.rpd:
                raise BudgetExceeded(
                    f"{self.key}: daily quota spent ({used}/{self.limits.rpd})"
                )
        if self.limits.tpd is not None:
            # A vision call is ~2k tokens, so Groq's 200k tokens-per-day binds
            # long before its 1000 requests-per-day does.
            row = self.ledger.today(self.key)
            spent = row["tokens_in"] + row["tokens_out"]
            if est_tokens and spent + est_tokens > self.limits.tpd:
                raise BudgetExceeded(
                    f"{self.key}: daily token budget spent ({spent}/{self.limits.tpd})"
                )
        now = self._clock()
        if self._blocked_until > now:
            self._wait(self._blocked_until - now)
        self._window()
        if self.limits.rpm is not None and len(self._calls) >= self.limits.rpm:
            oldest = self._calls[0]
            self._wait(max(0.0, 60.0 - (self._clock() - oldest)) + 0.05)
            self._window()
        token_load = sum(n for _, n in self._tokens)
        while (
            self.limits.tpm is not None
            and self._tokens
            and token_load + est_tokens > self.limits.tpm
        ):
            oldest = self._tokens[0][0]
            self._wait(max(0.0, 60.0 - (self._clock() - oldest)) + 0.05)
            self._window()
            token_load = sum(n for _, n in self._tokens)
        # Reserve the slot now so a burst cannot overrun the window.
        self._calls.append(self._clock())
        if est_tokens:
            self._tokens.append((self._clock(), est_tokens))

    def observe(self, headers: Mapping[str, str]) -> None:
        """Learn the provider's real window; park until a 429's reset."""
        lower = {str(k).lower(): str(v) for k, v in headers.items()}
        limit = _duration(lower.get("x-ratelimit-limit-requests"))
        tokens_limit = _duration(lower.get("x-ratelimit-limit-tokens"))
        self.limits = Limits(
            rpm=int(limit) if limit and limit >= 1 else self.limits.rpm,
            tpm=int(tokens_limit) if tokens_limit and tokens_limit >= 1 else self.limits.tpm,
            rpd=self.limits.rpd,
            tpd=self.limits.tpd,
        )
        for remaining in (
            "x-ratelimit-remaining-requests",
            "x-ratelimit-remaining-tokens",
        ):
            if lower.get(remaining) == "0":
                reset = _retry_delay(lower, "")
                if reset:
                    self._blocked_until = max(self._blocked_until, self._clock() + reset)
                break

    def park(self, headers: Mapping[str, str], body: str) -> float:
        """A 429 was returned: block this endpoint until its stated reset."""
        wait = _retry_delay(headers, body)
        if wait is None:
            wait = 30.0
        self._blocked_until = max(self._blocked_until, self._clock() + wait)
        return wait

    def record(self, tokens_in: int, tokens_out: int, cost: float | None) -> None:
        self.ledger.add(self.key, tokens_in, tokens_out, cost)
        # What the call actually cost joins the pacing window, so the limiter
        # paces on tokens (a vision call is ~2k against a 7k ITPM) instead of
        # firing 30 requests a minute into a token wall.
        self._tokens.append((self._clock(), max(0, tokens_in) + max(0, tokens_out)))


@dataclass(frozen=True)
class Prices:
    """USD per million tokens, declared by the caller; None means not on file."""

    input_per_mtok: float | None = None
    output_per_mtok: float | None = None

    def cost(self, tokens_in: int, tokens_out: int) -> float | None:
        if self.input_per_mtok is None or self.output_per_mtok is None:
            return None
        return round(
            (tokens_in * self.input_per_mtok + tokens_out * self.output_per_mtok)
            / 1_000_000,
            8,
        )


def _request(
    url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int
) -> tuple[dict[str, Any], dict[str, str]]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            # Groq sits behind Cloudflare, which answers a bare urllib agent with
            # 403 error code 1010 before the request ever reaches the API.
            "User-Agent": "METER-eval/1.0 (+https://github.com/kingsonn/METER)",
            **headers,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode())
        return body, {k.lower(): v for k, v in resp.headers.items()}


def build(endpoint: Endpoint, prompt: str, image_b64: str | None, key: str) -> tuple[str, dict[str, str], dict[str, Any]]:
    """The URL, headers and payload for one provider."""
    if endpoint.provider == "gemini":
        parts: list[dict[str, Any]] = [{"text": prompt}]
        if image_b64:
            parts.append({"inline_data": {"mime_type": "image/png", "data": image_b64}})
        payload = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": 0.0,
                "maxOutputTokens": 900,
                "responseMimeType": "application/json",
            },
        }
        return (
            f"{endpoint.base_url}/v1beta/models/{endpoint.model}:generateContent",
            {"x-goog-api-key": key},
            payload,
        )
    if endpoint.provider in OPENAI_COMPATIBLE:
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        if image_b64:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{image_b64}"},
                }
            )
        payload = {
            "model": endpoint.model,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0.0,
            "max_tokens": 900,
        }
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        return f"{endpoint.base_url}/chat/completions", headers, payload
    if endpoint.provider == "anthropic":
        content = []
        if image_b64:
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": image_b64,
                    },
                }
            )
        content.append({"type": "text", "text": prompt})
        payload = {
            "model": endpoint.model,
            "max_tokens": 900,
            "messages": [{"role": "user", "content": content}],
        }
        return (
            f"{endpoint.base_url}/v1/messages",
            {"x-api-key": key, "anthropic-version": "2023-06-01"},
            payload,
        )
    raise ValueError(f"unsupported provider {endpoint.provider!r}")


def parse(endpoint: Endpoint, body: dict[str, Any]) -> tuple[str, str | None, int, int]:
    """Text, finish reason and token counts from a provider response."""
    if endpoint.provider == "gemini":
        candidates = body.get("candidates") or []
        text = ""
        for cand in candidates:
            for part in (cand.get("content") or {}).get("parts") or []:
                if "text" in part:
                    text += part["text"]
        usage = body.get("usageMetadata") or {}
        return (
            text.strip(),
            candidates[0].get("finishReason") if candidates else None,
            int(usage.get("promptTokenCount") or 0),
            int(usage.get("candidatesTokenCount") or 0),
        )
    if endpoint.provider in OPENAI_COMPATIBLE:
        choices = body.get("choices") or []
        message = (choices[0].get("message") or {}) if choices else {}
        raw = message.get("content")
        if isinstance(raw, list):
            text = "".join(p.get("text", "") for p in raw if isinstance(p, dict))
        else:
            text = raw or ""
        usage = body.get("usage") or {}
        return (
            text.strip(),
            choices[0].get("finish_reason") if choices else None,
            int(usage.get("prompt_tokens") or 0),
            int(usage.get("completion_tokens") or 0),
        )
    if endpoint.provider == "anthropic":
        blocks = body.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict))
        usage = body.get("usage") or {}
        return (
            text.strip(),
            body.get("stop_reason"),
            int(usage.get("input_tokens") or 0),
            int(usage.get("output_tokens") or 0),
        )
    raise ValueError(f"unsupported provider {endpoint.provider!r}")


def chat(
    endpoint: Endpoint,
    key: str,
    prompt: str,
    image_b64: str | None,
    *,
    limiter: Limiter,
    prices: Prices | None = None,
    temperature: float = 0.0,
    timeout: int = 150,
    attempts: int = 6,
) -> CallResult:
    """One completion, paced by ``limiter``. A 429 waits for the reset."""
    url, headers, payload = build(endpoint, prompt, image_b64, key)
    if endpoint.provider == "gemini":
        payload["generationConfig"]["temperature"] = temperature
    else:
        payload["temperature"] = temperature
    delay = 3.0
    last: Exception | None = None
    for _ in range(attempts):
        limiter.acquire()
        t0 = time.time()
        try:
            body, response_headers = _request(url, payload, headers, timeout)
            text, reason, tokens_in, tokens_out = parse(endpoint, body)
            cost = prices.cost(tokens_in, tokens_out) if prices else None
            limiter.observe(response_headers)
            limiter.record(tokens_in, tokens_out, cost)
            return CallResult(
                text=text,
                latency_ms=(time.time() - t0) * 1000,
                status=200,
                finish_reason=reason,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost,
                headers=response_headers,
            )
        except urllib.error.HTTPError as exc:
            body_text = exc.read().decode(errors="replace")[:400]
            response_headers = {
                str(k).lower(): str(v) for k, v in (exc.headers or {}).items()
            }
            last = RuntimeError(f"HTTP {exc.code}: {body_text}")
            if exc.code == 429:
                limiter.park(response_headers, body_text)
                continue
            if exc.code in (500, 502, 503, 504):
                limiter.observe(response_headers)
                time.sleep(delay)
                delay = min(30.0, delay * 1.8)
                continue
            raise last
        except Exception as exc:  # noqa: BLE001 - network variety
            last = exc
            time.sleep(delay)
            delay = min(30.0, delay * 1.8)
    raise RuntimeError(f"failed after retries: {last}")


def image_digest(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()[:12]


def prompt_digest(prompt: str) -> str:
    return hashlib.sha256(prompt.encode()).hexdigest()[:16]


def encode_image(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode()


def key_for(endpoint: Endpoint, environ: Mapping[str, str] | None = None) -> str:
    """The credential for an endpoint, or '' for local servers that take none."""
    env = os.environ if environ is None else environ
    if not endpoint.api_key_env:
        return ""
    value = env.get(endpoint.api_key_env, "")
    if not value:
        raise SystemExit(
            f"{endpoint.api_key_env} is not set; add it to the Vault or the environment"
        )
    return value
