"""Step 4: the transport paces, books and traces a run; the metrics read the edit.

These use a fake clock and a fake HTTP layer, so nothing here touches a network
or sleeps.
"""
from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path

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


def test_the_token_day_binds_before_the_request_day(tmp_path) -> None:
    """Groq's free tier allows 200k tokens/day, ~100 dashboard images, against
    1000 requests: pacing on requests alone spends the day in the first hour."""
    clock = FakeClock()
    book = ledger(tmp_path, clock)
    lim = providers.Limiter(
        "groq:qwen",
        providers.Limits(rpm=30, tpm=8_000, rpd=1_000, tpd=200_000),
        book,
        clock=clock,
        sleep=clock.sleep,
    )
    lim.acquire(est_tokens=2_000)
    book.add("groq:qwen", 199_000, 500, None)
    with pytest.raises(providers.BudgetExceeded) as caught:
        lim.acquire(est_tokens=2_000)
    assert "token budget" in str(caught.value)


def test_the_limiter_learns_the_token_window_and_parks_until_it_resets(tmp_path) -> None:
    clock = FakeClock()
    lim = providers.Limiter(
        "groq:qwen", providers.Limits(rpm=30, rpd=1_000), ledger(tmp_path, clock),
        clock=clock, sleep=clock.sleep,
    )
    lim.observe(
        {
            "x-ratelimit-limit-requests": "1000",
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "0",
            "x-ratelimit-reset-tokens": "12s",
        }
    )
    assert lim.limits.tpm == 8_000
    before = clock.now
    lim.acquire(est_tokens=10)
    assert clock.now - before >= 12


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


def test_every_provider_gets_the_temperature_field_it_reads(tmp_path, monkeypatch) -> None:
    """Regression: a Gemini-only field was written for every provider, so a
    Groq call died with KeyError: 'generationConfig' before it left the process."""
    seen: dict[str, dict] = {}

    def fake_request(url, payload, headers, timeout):
        seen["payload"] = payload
        if "generationConfig" in payload:
            return (
                {"candidates": [{"content": {"parts": [{"text": "ok"}]}}], "usageMetadata": {}},
                {},
            )
        if url.endswith("/v1/messages"):
            return ({"content": [{"type": "text", "text": "ok"}]}, {})
        return ({"choices": [{"message": {"content": "ok"}}], "usage": {}}, {})

    monkeypatch.setattr(providers, "_request", fake_request)
    clock = FakeClock()
    for provider, model, in (("groq", "qwen-x"), ("anthropic", "claude-x")):
        lim = providers.Limiter(
            f"{provider}:{model}", None, ledger(tmp_path, clock), clock=clock, sleep=clock.sleep
        )
        result = providers.chat(
            providers.resolve(provider, model), "k", "prompt", None, limiter=lim, temperature=0.7
        )
        assert result.text == "ok"
        assert seen["payload"]["temperature"] == 0.7
        assert "generationConfig" not in seen["payload"]

    lim = providers.Limiter("gemini:m", None, ledger(tmp_path, clock), clock=clock, sleep=clock.sleep)
    providers.chat(providers.resolve("gemini", "m"), "k", "prompt", None, limiter=lim, temperature=0.7)
    assert seen["payload"]["generationConfig"]["temperature"] == 0.7
    assert "temperature" not in seen["payload"]


def test_a_second_invocation_adds_its_model_instead_of_replacing_the_first() -> None:
    """A free tier finishes a pack over several days: day 2 must not erase day 1."""
    day1 = {
        "provider": "gemini",
        "model": "m1",
        "n": 78,
        "accuracy": 0.7,
        "prompt_version": run.PROMPT_VERSION,
    }
    failed = {
        "provider": "groq",
        "model": "gone",
        "n": 0,
        "accuracy": 0.0,
        "prompt_version": run.PROMPT_VERSION,
    }
    stale = {"provider": "gemini", "model": "old", "n": 40, "prompt_version": "v1"}
    merged = run.merge_model_rows([day1, failed, stale])
    assert set(merged) == {"gemini:m1"}, "a failed or stale row was kept"

    day2 = {
        "provider": "groq",
        "model": "m2",
        "n": 300,
        "accuracy": 0.6,
        "prompt_version": run.PROMPT_VERSION,
    }
    merged[run.row_key(day2)] = day2
    assert sorted(merged) == ["gemini:m1", "groq:m2"]

    redo = dict(day1, n=117, accuracy=0.72)
    merged[run.row_key(redo)] = redo
    assert merged["gemini:m1"]["n"] == 117, "a rerun did not replace its own row"
    assert len(merged) == 2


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


def test_the_sealed_arm_reads_the_holdout_and_keeps_the_public_gate(
    monkeypatch, tmp_path: Path
) -> None:
    """Regression: the holdout was never scored because the harness only read the public pack.

    A sealed run must read ``index.json`` beside its images, point each item at
    its held-out image, and record its rows beside the public ones — the public
    headline and shipping gate describe the public pack only.

    The real index holds the answers and is kept out of git, so the behaviour is
    pinned on a synthetic holdout and the shipped one is checked where it exists.
    """
    bundle = json.loads((run.PUBLIC / "data" / "run.json").read_text())
    home = tmp_path / "holdout"
    home.mkdir()
    source = run.image_path(bundle["tasks"][0])
    items = [
        {"id": "9001-gauge", "archetype": "gauge_zone", "question": "q", "answer": "3.5", "image": "9001.png"},
        {"id": "9002-peak", "archetype": "line_peak", "question": "q", "answer": "peak", "image": "9002.png"},
        {"id": "9003-absent", "archetype": "bar_read", "question": "q", "answer": "undetermined", "image": "9003.png"},
    ]
    for item in items:
        (home / item["image"]).write_bytes(source.read_bytes())
    (home / "index.json").write_text(json.dumps({"items": items, "hashes": {}}))

    tasks = run.sealed_tasks(bundle, holdout=home)

    assert len(tasks) == len(items)
    public_ids = {t["id"] for t in bundle["tasks"]}
    assert not (set(t["id"] for t in tasks) & public_ids)
    for task in tasks:
        image = Path(task["image"])
        assert image.is_absolute() and image.exists(), task["id"]
        assert image.parent.name == "holdout"
        assert task["capability"] != "unknown"
    assert [t["answer_type"] for t in tasks] == ["number", "string", "abstain"]

    # The public gate is written by the public run; a sealed row lands elsewhere.
    assert run.result_path("pk1-x", providers.resolve("gemini", "m"), suffix="__sealed").name.endswith(
        "__v4__sealed.json"
    )
    assert run.latest_result  # the suffix is threaded through the resume lookup

    shipped = run.HOLDOUT / "index.json"
    if shipped.exists():
        real = run.sealed_tasks(bundle)
        assert len(real) == bundle["run"]["holdout"]["n_items"]
        assert all(run.image_path(t).exists() for t in real)


def test_every_published_task_resolves_to_a_readable_image() -> None:
    """Regression: a public task carries ``/runs/...``, a site path.

    Read as an absolute filesystem path it does not exist, so the call went out
    text-only while the row was still labelled ``image``; the Groq arm published
    n=81 at 0.247 that way. Every task's image must resolve to real bytes.
    """
    bundle = json.loads((run.PUBLIC / "data" / "run.json").read_text())

    missing = [
        (t["id"], t["image"])
        for t in bundle["tasks"]
        if not run.image_path(t).exists()
    ]
    assert not missing, missing[:5]

    sample = run.image_path(bundle["tasks"][0])
    assert sample.is_relative_to(run.PUBLIC), sample
    assert sample.read_bytes()[:4] == b"\x89PNG", sample


def test_a_429_waits_for_the_token_window_not_the_requests_window(tmp_path) -> None:
    """Groq answers a vision 429 with a four-minute requests reset beside a
    twenty-second tokens reset; the token window is the one that ran out."""
    clock = FakeClock()
    lim = providers.Limiter(
        "groq:qwen", providers.Limits(rpm=30), ledger(tmp_path, clock),
        clock=clock, sleep=clock.sleep,
    )
    body = (
        '{"error":{"message":"Rate limit reached for model `m` on input tokens per '
        'minute (ITPM): Limit 7000, Used 6984, Requested 2181. Please try again in '
        '18.557142857s. Need more tokens","type":"tokens"}}'
    )
    headers = {
        "x-ratelimit-reset-requests": "4m19.2s",
        "x-ratelimit-reset-tokens": "18.5s",
    }
    waited = lim.park(headers, body)
    assert 18.0 <= waited <= 19.0, waited

    bare = providers.Limiter(
        "groq:qwen", providers.Limits(rpm=30), ledger(tmp_path, clock),
        clock=clock, sleep=clock.sleep,
    )
    assert bare.park(headers, "") == 18.5
