"""Step 4: the transport paces, books and traces a run; the metrics read the edit.

These use a fake clock and a fake HTTP layer, so nothing here touches a network
or sleeps.
"""
from __future__ import annotations

import io
import json
import urllib.error

import pytest

from worker.eval import providers, run
from worker.eval.paired import normalise, paired_metrics


class FakeClock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def ledger(tmp_path, clock):
    return providers.Ledger(tmp_path / "ledger.json", clock=clock)


def test_ledger_counts_a_day_and_resets_on_the_next(tmp_path) -> None:
    clock = FakeClock()
    book = ledger(tmp_path, clock)
    book.add("gemini:model-a", 10, 5, 0.01)
    book.add("gemini:model-a", 20, 7, None)
    assert book.today("gemini:model-a")["calls"] == 2
    assert book.today("gemini:model-a")["tokens_in"] == 30

    reopened = providers.Ledger(tmp_path / "ledger.json", clock=clock)
    assert reopened.today("gemini:model-a")["calls"] == 2

    clock.now += 24 * 3600
    assert reopened.today("gemini:model-a") == {
        "date": reopened.day(),
        "calls": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "usd": 0.0,
    }


def test_limiter_holds_the_minute_window(tmp_path) -> None:
    clock = FakeClock()
    lim = providers.Limiter(
        "groq:qwen", providers.Limits(rpm=2), ledger(tmp_path, clock), clock=clock, sleep=clock.sleep
    )
    lim.acquire()
    lim.acquire()
    assert lim.waited_s == 0.0
    lim.acquire()
    assert 59.0 <= lim.waited_s <= 61.0


def test_a_429_parks_the_endpoint_until_its_reset(tmp_path) -> None:
    clock = FakeClock()
    lim = providers.Limiter(
        "groq:qwen", providers.Limits(rpm=30), ledger(tmp_path, clock), clock=clock, sleep=clock.sleep
    )
    waited = lim.park({"retry-after": "2.5"}, "")
    assert waited == 2.5
    lim.acquire()
    assert 2.4 <= lim.waited_s <= 2.6


def test_the_daily_quota_stops_the_run_with_a_reason(tmp_path) -> None:
    clock = FakeClock()
    book = ledger(tmp_path, clock)
    book.add("gemini:model-a", 1, 1, None)
    lim = providers.Limiter(
        "gemini:model-a", providers.Limits(rpm=60, rpd=1), book, clock=clock, sleep=clock.sleep
    )
    with pytest.raises(providers.BudgetExceeded, match="daily quota"):
        lim.acquire()


def test_parse_reads_each_provider_shape() -> None:
    gemini = providers.resolve("gemini", "g")
    text, reason, tin, tout = providers.parse(
        gemini,
        {
            "candidates": [
                {"content": {"parts": [{"text": '{"answer": "above"}'}]}, "finishReason": "STOP"}
            ],
            "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 4},
        },
    )
    assert (text, reason, tin, tout) == ('{"answer": "above"}', "STOP", 12, 4)

    groq = providers.resolve("groq", "q")
    text, reason, tin, tout = providers.parse(
        groq,
        {
            "choices": [
                {"message": {"content": '{"answer": "80"}'}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 9, "completion_tokens": 3},
        },
    )
    assert (text, reason, tin, tout) == ('{"answer": "80"}', "stop", 9, 3)

    claude = providers.resolve("anthropic", "c")
    text, reason, tin, tout = providers.parse(
        claude,
        {
            "content": [{"type": "text", "text": '{"answer": "yes"}'}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 7, "output_tokens": 2},
        },
    )
    assert (text, reason, tin, tout) == ('{"answer": "yes"}', "end_turn", 7, 2)


def test_build_keeps_the_key_out_of_the_url() -> None:
    gemini = providers.resolve("gemini", "gemma-x")
    url, headers, payload = providers.build(gemini, "prompt", "AAAA", "secret")
    assert url.endswith("/v1beta/models/gemma-x:generateContent")
    assert "secret" not in url
    assert headers["x-goog-api-key"] == "secret"
    assert payload["contents"][0]["parts"][1]["inline_data"]["data"] == "AAAA"

    groq = providers.resolve("groq", "qwen-x")
    url, headers, payload = providers.build(groq, "prompt", "AAAA", "secret")
    assert url.endswith("/chat/completions")
    assert headers["Authorization"] == "Bearer secret"
    assert payload["messages"][0]["content"][1]["image_url"]["url"].startswith(
        "data:image/png;base64,AAAA"
    )

    local = providers.resolve("vllm", "llava")
    _url, headers, _payload = providers.build(local, "prompt", None, "")
    assert headers == {}


def test_a_rate_limited_call_waits_and_stays_on_the_same_endpoint(tmp_path, monkeypatch) -> None:
    clock = FakeClock()
    calls = {"n": 0}

    def fake_request(url, payload, headers, timeout):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.HTTPError(
                url, 429, "rate", {"retry-after": "1.5"}, io.BytesIO(b'{"error":"slow down"}')
            )
        return (
            {"candidates": [{"content": {"parts": [{"text": "ok"}]}}], "usageMetadata": {}},
            {"x-ratelimit-remaining-requests": "9"},
        )

    monkeypatch.setattr(providers, "_request", fake_request)
    monkeypatch.setattr(providers.time, "sleep", clock.sleep)
    lim = providers.Limiter(
        "gemini:m", providers.Limits(rpm=60), ledger(tmp_path, clock), clock=clock, sleep=clock.sleep
    )
    result = providers.chat(
        providers.resolve("gemini", "m"), "k", "prompt", None, limiter=lim
    )
    assert result.text == "ok"
    assert calls["n"] == 2
    assert 1.4 <= lim.waited_s <= 1.6
    assert lim.key == "gemini:m"


def test_costs_are_null_until_the_caller_declares_a_price() -> None:
    assert providers.Prices().cost(1000, 1000) is None
    assert providers.Prices(3.0, 15.0).cost(1_000_000, 0) == 3.0
    assert providers.Prices(3.0, 15.0).cost(0, 1_000_000) == 15.0


def test_results_are_never_overwritten(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(run, "RESULTS", tmp_path)
    endpoint = providers.resolve("gemini", "m")
    first = run.result_path("pk1-test", endpoint)
    first.write_text("{}")
    second = run.result_path("pk1-test", endpoint)
    assert first != second
    assert second.exists() is False


def test_unknown_provider_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown provider"):
        providers.resolve("mystery", "m")


def test_paired_metrics_separate_reading_from_reciting() -> None:
    couples = [
        # read the edit: right on both halves, answer moved
        {
            "base_given": "above",
            "twin_given": "below",
            "base_correct": True,
            "twin_correct": True,
            "base_truth": "above",
            "twin_truth": "below",
        },
        # same wrong answer twice while the truths differ: a prior, not a reading
        {
            "base_given": "G3",
            "twin_given": "G3",
            "base_correct": False,
            "twin_correct": False,
            "base_truth": "G2",
            "twin_truth": "G4",
        },
        # same value, different formatting
        {
            "base_given": "80.0",
            "twin_given": "80",
            "base_correct": True,
            "twin_correct": True,
            "base_truth": "80.0",
            "twin_truth": "80",
        },
    ]
    metrics = paired_metrics(couples)
    assert metrics["n"] == 3
    assert metrics["exact_equality"] == pytest.approx(1 / 3, abs=1e-3)
    assert metrics["normalised_equality"] == pytest.approx(2 / 3, abs=1e-3)
    assert metrics["flip_rate"] == pytest.approx(1 / 3, abs=1e-3)
    assert metrics["conditional_flip"] == 0.5
    assert metrics["prior_capture"] == pytest.approx(1 / 3, abs=1e-3)


def test_normalise_treats_formatting_as_agreement() -> None:
    assert normalise(" 80.0 ") == normalise("80")
    assert normalise("Above.") == normalise("above")
    assert normalise("1,250") == normalise("1250")
    assert normalise(None) == ""
    assert normalise("80.5") != normalise("80")


def test_trace_lines_are_json_and_append(tmp_path) -> None:
    trace = providers  # keep import used for clarity
    from worker.eval.run import Trace

    path = tmp_path / "t.jsonl"
    t = Trace(path)
    t.write({"task_id": "8000", "status": 200})
    t.write({"task_id": "8001", "status": 200})
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert [l["task_id"] for l in lines] == ["8000", "8001"]
    assert trace is providers
