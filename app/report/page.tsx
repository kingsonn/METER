"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { EmptyState, ErrorState, Panel, Pill, SkeletonBoard } from "@/components/ui";
import { archetypeLabel, pct, toneFor } from "@/lib/data";
import type { Failure, Interval, ModelResult, RunBundle } from "@/lib/types";
import { useRun } from "@/lib/use-run";

type AuditGrade = {
  n_items: number;
  judged: number;
  agreement: number | null;
  human_ceiling: number | null;
  per_judge: Record<string, { accuracy: number | null }>;
  contested?: string[];
  causes?: Record<string, number>;
};

export default function ReportPage() {
  const run = useRun();
  if (run.status === "loading") return <SkeletonBoard rows={7} />;
  if (run.status === "error") return <ErrorState message={run.message} onRetry={run.retry} />;
  return <Report data={run.data} />;
}

function gallery(failures: Failure[]): Failure[] {
  const perCap = new Map<string, number>();
  const out: Failure[] = [];
  for (const f of failures) {
    const seen = perCap.get(f.capability) ?? 0;
    if (seen >= 2) continue;
    perCap.set(f.capability, seen + 1);
    out.push(f);
    if (out.length === 9) break;
  }
  for (const f of failures) {
    if (out.length === 9) break;
    if (!out.includes(f)) out.push(f);
  }
  return out;
}

function saveFile(name: string, text: string, type: string): void {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

function toCsv(rows: (string | number | null)[][]): string {
  return rows
    .map((row) =>
      row
        .map((cell) => {
          const text = cell === null || cell === undefined ? "" : String(cell);
          return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
        })
        .join(","),
    )
    .join("\r\n");
}

function Report({ data }: { data: RunBundle }) {
  const evalData = data.run.eval;
  const models = evalData?.models ?? [];
  const baseline = data.run.baseline;
  // One baseline row per measured model: a free-tier run scores each model on a
  // different task subset, so a single "the" baseline would hide the other one.
  const baselines = evalData?.baselines?.length ? evalData.baselines : baseline ? [baseline] : [];
  const holdout = data.run.holdout;
  const [audit, setAudit] = useState<AuditGrade | null>(null);
  const ceiling = audit?.human_ceiling ?? null;
  const [said, setSaid] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetch("/data/audit/audit-grade.json", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((grade) => !cancelled && setAudit((grade as AuditGrade | null) ?? null))
      .catch(() => !cancelled && setAudit(null));
    return () => {
      cancelled = true;
    };
  }, []);

  const exportJson = () => {
    saveFile(
      `meter-report-${data.run.pack?.id ?? "pack"}.json`,
      JSON.stringify(data.run.eval ?? {}, null, 1),
      "application/json",
    );
    setSaid("Downloaded the evaluation report as JSON.");
  };

  const exportCsv = () => {
    const rows: (string | number | null)[][] = [
      ["model", "provider", "mode", "n", "correct", "accuracy", "ci_low", "ci_high", "parse_failures", "median_latency_ms", "cost_usd"],
      ...models.map((m) => [
        m.label,
        m.provider,
        m.mode,
        m.n,
        m.correct,
        m.accuracy,
        m.ci_low,
        m.ci_high,
        m.parse_failures,
        m.median_latency_ms,
        m.cost_usd ?? null,
      ]),
    ];
    saveFile(
      `meter-report-${data.run.pack?.id ?? "pack"}.csv`,
      toCsv(rows),
      "text/csv;charset=utf-8",
    );
    setSaid(`Downloaded ${models.length} model rows as CSV.`);
  };

  const matrix = useMemo(() => {
    if (!models.length) return null;
    const caps = Array.from(new Set(models.flatMap((m) => m.by_capability.map((c) => c.name))));
    const depths = Array.from(new Set(models[0].matrix.map((c) => c.depth ?? 1))).sort(
      (a, b) => a - b
    );
    return { caps, depths: depths.length ? depths : [1] };
  }, [models]);

  const splits = useMemo(
    () => Array.from(new Set(models.flatMap((m) => m.by_split?.map((s) => s.name) ?? []))),
    [models],
  );

  return (
    <div className="wrap">
      <section style={{ padding: "30px 0 22px", borderBottom: "1px solid var(--ink)" }}>
        <p className="eyebrow">
          <span>Run report / {data.run.label}</span>
          <span className="sep">/</span>
          <span>{evalData ? `${evalData.models.length} model${evalData.models.length === 1 ? "" : "s"}` : "awaiting model run"}</span>
          <span className="sep">/</span>
          <span>{data.run.admitted} tasks</span>
        </p>
        <h1 className="headline" style={{ maxWidth: "32ch" }}>
          {evalData ? (
            <>
              Measured, not <em>asserted</em>.
            </>
          ) : (
            <>
              The board is built. The <em>model run</em> is next.
            </>
          )}
        </h1>
        <p className="lede">
          Accuracy per capability with 95% Wilson intervals, abstention over four
          withdrawn-evidence conditions, and the minimal-edit pair check: two images that
          differ by one element and whose answers must differ. A model that answers both the
          same way was not reading the pixels.
        </p>
        <div className="hero-actions">
          <Pill tone={evalData ? "ok" : "warn"}>
            {evalData
              ? `${models.reduce((sum, m) => sum + m.n, 0)} answers from ${models.length} model${
                  models.length === 1 ? "" : "s"
                }`
              : "no eval yet"}
          </Pill>
          <Pill>{data.pairs.length} pairs</Pill>
          <Pill tone={baseline ? "ok" : "warn"}>
            {baseline ? `text-only ${pct(baseline.accuracy, 0)}` : "baseline pending"}
          </Pill>
          <Pill tone={ceiling === null ? "warn" : "ok"}>
            {ceiling === null ? "human ceiling not graded" : `human ceiling ${pct(ceiling, 1)}`}
          </Pill>
          {models[0]?.tier === "free" ? <Pill>free-tier run</Pill> : null}
        </div>
        <div className="hero-actions" style={{ marginTop: 12 }}>
          <button className="btn" type="button" onClick={exportJson} disabled={!evalData}>
            Download JSON
          </button>
          <button className="btn" type="button" onClick={exportCsv} disabled={!evalData}>
            Download CSV
          </button>
          <button className="btn" type="button" onClick={() => window.print()}>
            Print / save PDF
          </button>
        </div>
        <p className="small muted" role="status" aria-live="polite" style={{ marginTop: 8 }}>
          {said}
        </p>
      </section>

      <div style={{ paddingTop: 24 }}>
        <Panel
          index="R"
          title="Run conditions"
          meta={
            models[0]
              ? `${models[0].provider} · ${models[0].tier === "free" ? "free tier" : models[0].tier ?? "tier not recorded"}`
              : "awaiting model run"
          }
          footer="A free tier caps requests per minute and per day, so the arm was scored on the sample above rather than the whole pack. Every interval on this page is scene-clustered: frames of one dashboard count once, so a large picture set cannot narrow the interval by itself."
        >
          <div className="panel-body">
            {models[0] ? (
              <>
                <p className="small" style={{ marginTop: 0, maxWidth: "68ch" }}>
                  {models[0].tier === "free" ? (
                    <>
                      These results come from a <strong>free-tier run</strong> of{" "}
                      <code>{models[0].label}</code> over{" "}
                      <code>{models[0].base_url ?? models[0].provider}</code>. The provider&apos;s
                      free quota paid for every call, no paid credits were spent, and the sample is
                      bounded by that quota rather than by the pack.
                    </>
                  ) : (
                    <>
                      Results for <code>{models[0].label}</code> over{" "}
                      <code>{models[0].base_url ?? models[0].provider}</code>.
                    </>
                  )}
                </p>
                <div className="metrics metrics-conditions" style={{ marginTop: 14 }}>
                  <div className="metric">
                    <div className="metric-label">
                      <span className="dot" data-tone="ok" aria-hidden="true" />
                      images seen
                    </div>
                    <div className="metric-value">
                      <span className="num">{models[0].n_scenes ?? "—"}</span>
                    </div>
                    <div className="metric-note">distinct renders sent, one request each</div>
                  </div>
                  <div className="metric">
                    <div className="metric-label">
                      <span className="dot" data-tone="ok" aria-hidden="true" />
                      items graded
                    </div>
                    <div className="metric-value">
                      <span className="num">{models[0].n}</span>
                      <span className="unit">{" "}of {data.run.admitted.toLocaleString("en-US")}</span>
                    </div>
                    <div className="metric-note">
                      {models[0].skipped ? `${models[0].skipped} skipped` : "every question answered"}
                    </div>
                  </div>
                  <div className="metric">
                    <div className="metric-label">
                      <span className="dot" data-tone="ok" aria-hidden="true" />
                      tokens
                    </div>
                    <div className="metric-value">
                      <span className="num">
                        {(models[0].tokens_in ?? 0).toLocaleString("en-US")}
                      </span>
                      <span className="unit">{" "}in</span>
                    </div>
                    <div className="metric-note">
                      {(models[0].tokens_out ?? 0).toLocaleString("en-US")} out · image tokens
                      dominate the input
                    </div>
                  </div>
                  <div className="metric">
                    <div className="metric-label">
                      <span className="dot" data-tone="ok" aria-hidden="true" />
                      median latency
                    </div>
                    <div className="metric-value">
                      <span className="num">
                        {models[0].median_latency_ms
                          ? (models[0].median_latency_ms / 1000).toFixed(1)
                          : "—"}
                      </span>
                      <span className="unit">s</span>
                    </div>
                    <div className="metric-note">queue waits from the free-tier rate limit included</div>
                  </div>
                  <div className="metric">
                    <div className="metric-label">
                      <span className="dot" data-tone={models[0].transport_failures ? "warn" : "ok"} aria-hidden="true" />
                      transport failures
                    </div>
                    <div className="metric-value">
                      <span className="num">{models[0].transport_failures ?? 0}</span>
                    </div>
                    <div className="metric-note">
                      retried, then dropped, never counted as a wrong answer
                    </div>
                  </div>
                  <div className="metric">
                    <div className="metric-label">
                      <span className="dot" data-tone="ok" aria-hidden="true" />
                      spend
                    </div>
                    <div className="metric-value">
                      <span className="num">
                        {models[0].tier === "free" ? "$0.00" : `$${(models[0].cost_usd ?? 0).toFixed(2)}`}
                      </span>
                    </div>
                    <div className="metric-note">
                      {models[0].tier === "free" ? "free quota, no billing" : "provider billing at list price"}
                    </div>
                  </div>
                </div>
              </>
            ) : (
              <p className="small muted" style={{ margin: 0 }}>
                No model run recorded, so there are no run conditions to report.
              </p>
            )}
          </div>
        </Panel>

        <Panel
          index="S"
          title="Sealed holdout"
          meta={
            holdout
              ? `${holdout.n_specs} scenes · ${holdout.n_items} items`
              : "held by the pack owner"
          }
          footer="This is the one score a model provider cannot tune against. The sealed split is scored by whoever holds the pack, outside this bundle, and it never travels in the archive."
        >
          <div className="panel-body">
            <p className="small" style={{ marginTop: 0, maxWidth: "68ch" }}>
              One scene in five is planned, rendered and gated with the rest, then withheld: its
              images live outside <code>public/</code>, its items are absent from{" "}
              <code>run.json</code>, and any sealed scene within{" "}
              {holdout ? holdout.max_hamming : 3} bits of a published image is dropped rather than
              shipped in either direction.
            </p>
            <div className="metrics" style={{ marginTop: 14 }}>
              <div className="metric">
                <div className="metric-label">
                  <span className="dot" data-tone="ok" aria-hidden="true" />
                  sealed scenes
                </div>
                <div className="metric-value">
                  <span className="num">{holdout ? holdout.n_specs : "—"}</span>
                </div>
                <div className="metric-note">never rendered to a public path</div>
              </div>
              <div className="metric">
                <div className="metric-label">
                  <span className="dot" data-tone="ok" aria-hidden="true" />
                  sealed items
                </div>
                <div className="metric-value">
                  <span className="num">{holdout ? holdout.n_items : "—"}</span>
                </div>
                <div className="metric-note">questions this bundle cannot answer</div>
              </div>
              <div className="metric">
                <div className="metric-label">
                  <span className="dot" data-tone="ok" aria-hidden="true" />
                  contamination
                </div>
                <div className="metric-value">
                  <span className="num">{holdout ? holdout.overlap : "—"}</span>
                </div>
                <div className="metric-note">
                  {holdout
                    ? `${holdout.excluded_near_duplicate} near-duplicate scenes dropped`
                    : "measured at build time"}
                </div>
              </div>
            </div>
          </div>
        </Panel>
      </div>

      {!evalData ? (
        <div style={{ paddingTop: 24 }}>
          <div className="panel">
            <EmptyState
              title="No model results in this bundle"
              body="The factory, oracle and admission gates have run. Run the evaluation step to populate this report; it caches each call so re-runs are cheap."
              action={
                <code className="small">python3 -m worker.eval.run --baseline</code>
              }
            />
          </div>
        </div>
      ) : (
        <div className="board">
          <Panel
            index="01"
            title="Model summary"
            meta={
              models.length && models.every((m) => m.n === models[0].n)
                ? `${models[0].n} answers each`
                : `${Math.min(...models.map((m) => m.n))}–${Math.max(
                    ...models.map((m) => m.n),
                  )} answers per model`
            }
            footer={`Prompt ${evalData.prompt_version} · ${evalData.samples ?? 1} response${(evalData.samples ?? 1) === 1 ? "" : "s"} per task at temperature ${evalData.temperature ?? 0}. Parse failures are counted separately from wrong answers. ${
              audit
                ? `Blind audit: ${pct(audit.human_ceiling, 1)} human ceiling on ${audit.n_items} items (judges ${pct(
                    audit.per_judge?.judge_answer_1?.accuracy ?? null,
                    1,
                  )} / ${pct(audit.per_judge?.judge_answer_2?.accuracy ?? null, 1)}, agreement ${pct(
                    audit.agreement,
                    1,
                  )}${
                    audit.contested?.length
                      ? `, ${audit.contested.length} contested by the pixel cross-check`
                      : ""
                  }). A different sample from the model's, so read the two rates side by side, not as one ranking.`
                : "Human ceiling from the blind audit: not graded yet."
            }`}
          >
            <div className="table-scroll">
              <table className="data">
                <thead>
                  <tr>
                    <th scope="col">Model</th>
                    <th className="right" scope="col">
                      n
                    </th>
                    <th className="right" scope="col">
                      Correct
                    </th>
                    <th className="right" scope="col">
                      Accuracy
                    </th>
                    <th scope="col">95% CI</th>
                    <th className="right" scope="col">
                      Parse fail
                    </th>
                    <th className="right" scope="col">
                      Median ms
                    </th>
                    <th className="right" scope="col">
                      Cost
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {models.map((m) => (
                    <ModelRow key={m.model} m={m} />
                  ))}
                  {baselines.map((b) => (
                    <tr key={b.label}>
                      <td>
                        {b.label}
                        <span className="small muted" style={{ display: "block" }}>
                          control condition
                        </span>
                      </td>
                      <td className="right num">{b.n}</td>
                      <td className="right num">{b.correct}</td>
                      <td className="right num">{pct(b.accuracy, 1)}</td>
                      <td>
                        <CiBar b={b} />
                      </td>
                      <td className="right num">{b.parse_failures}</td>
                      <td className="right num">{b.median_latency_ms ?? "—"}</td>
                      <td className="right num">
                        {b.cost_usd === null || b.cost_usd === undefined
                          ? "—"
                          : `$${b.cost_usd.toFixed(4)}`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>

          <Panel
            index="02"
            title="Abstention"
            meta="four conditions, scored as units"
            footer="A unit pairs an item whose evidence was withdrawn (blanked table, masked severity chip, unbanded dial, count badge disagreeing with its rows) with the same item restored. The unit scores only when the model refuses the withdrawn item and answers the restored one; refusing everything scores none."
          >
            <div className="table-scroll">
              <table className="data">
                <thead>
                  <tr>
                    <th scope="col">Model</th>
                    <th className="right" scope="col">
                      Units
                    </th>
                    <th className="right" scope="col">
                      Solved unit
                    </th>
                    <th className="right" scope="col">
                      Refusal rate
                    </th>
                    <th className="right" scope="col">
                      False abstain
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {models.map((m) => (
                    <tr key={m.model}>
                      <td>{m.label}</td>
                      <td className="right num">{m.abstain.n}</td>
                      <td className="right num">
                        {m.abstain.correct}/{m.abstain.n}
                      </td>
                      <td className="right num">
                        {m.abstain.refusal_rate == null ? "—" : pct(m.abstain.refusal_rate, 1)}
                      </td>
                      <td className="right num">
                        {m.false_abstain}/{m.answerable_n}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {models.map((m) => (
              <p key={m.model} className="small muted" style={{ marginTop: 8 }}>
                {m.label}:{" "}
                {Object.entries(m.abstain.by_condition ?? {})
                  .map(([c, cell]) => `${c.replace("_", " ")} ${cell.both_correct}/${cell.n}`)
                  .join(" · ")}
              </p>
            ))}
          </Panel>

          <Panel
            index="03"
            title="Pair flip rate"
            meta={`${data.pairs.length} pairs`}
            footer="Each pair differs by one element (bar height, needle zone, lamp state, severity chip). The answer must flip; answering both the same is evidence the item was not read."
          >
            <div className="table-scroll">
              <table className="data">
                <thead>
                  <tr>
                    <th scope="col">Model</th>
                    <th className="right" scope="col">
                      Pairs
                    </th>
                    <th className="right" scope="col">
                      Flipped
                    </th>
                    <th className="right" scope="col">
                      Flip rate
                    </th>
                    <th className="right" scope="col">
                      Both correct
                    </th>
                    <th className="right" scope="col">
                      Same answer
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {models.map((m) => (
                    <tr key={m.model}>
                      <td>{m.label}</td>
                      <td className="right num">{m.pairs?.n ?? 0}</td>
                      <td className="right num">{m.pairs?.flipped ?? 0}</td>
                      <td className="right num">
                        {m.pairs?.flip_rate === null || m.pairs?.flip_rate === undefined
                          ? "—"
                          : pct(m.pairs.flip_rate, 0)}
                      </td>
                      <td className="right num">
                        {m.pairs?.both_correct ?? 0}
                      </td>
                      <td className="right num">
                        {m.pairs?.same_answer ?? 0}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {models.map((m) =>
              m.pairs?.metrics ? (
                <p key={m.model} className="small muted" style={{ marginTop: 8 }}>
                  {m.label}: conditional flip{" "}
                  {m.pairs.metrics.conditional_flip === null
                    ? "—"
                    : pct(m.pairs.metrics.conditional_flip, 0)}{" "}
                  (base read right, {m.pairs.metrics.base_correct_n} couples) · prior capture{" "}
                  {m.pairs.metrics.prior_capture === null
                    ? "—"
                    : pct(m.pairs.metrics.prior_capture, 0)}{" "}
                  · normalised equality{" "}
                  {m.pairs.metrics.normalised_equality === null
                    ? "—"
                    : pct(m.pairs.metrics.normalised_equality, 0)}{" "}
                  of {m.pairs.metrics.n}.
                </p>
              ) : null,
            )}
          </Panel>

          <Panel
            index="04"
            title="Accuracy by capability"
            meta="with 95% CI"
            footer="Capabilities with fewer than five items are shown but should not be read as stable estimates."
          >
            <div className="panel-body">
              {models.map((m) => (
                <div key={m.model} style={{ marginBottom: 18 }}>
                  <p className="small" style={{ margin: "0 0 8px" }}>
                    {m.label}
                  </p>
                  <div className="bar-chart">
                    {m.by_capability.map((c) => (
                      <div className="bar-row" key={c.name}>
                        <span>
                          {c.name}
                          <span className="muted small"> n={c.n}</span>
                        </span>
                        <span
                          className="bar-track"
                          role="img"
                          aria-label={`${m.label}, ${c.name}: ${pct(c.accuracy, 0)} of ${c.n}`}
                        >
                          <span
                            className="bar-fill"
                            data-tone={toneFor(c.accuracy)}
                            style={{ width: `${Math.round(c.accuracy * 100)}%` }}
                          />
                        </span>
                        <span className="num right">{pct(c.accuracy, 0)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </Panel>

          <Panel
            index="05"
            title="Capability × depth"
            meta={models[0]?.label ?? ""}
            footer={`Cells link to the task explorer; hover or focus one for its interval. A depth with no sampled item shows —: the run graded ${models[0]?.n ?? 0} of ${data.run.admitted} items over ${models[0]?.n_scenes ?? 0} images.`}
          >
            <div className="panel-body">
              {matrix ? (
                <div className="table-scroll">
                  <table className="heat">
                    <thead>
                      <tr>
                        <th className="rowhead" scope="col">
                          Capability
                        </th>
                        {matrix.depths.map((d) => (
                          <th key={d} scope="col">
                            {d}-hop
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {matrix.caps.map((cap) => (
                        <tr key={cap}>
                          <th className="rowhead" scope="row">
                            {cap}
                          </th>
                          {matrix.depths.map((d) => {
                            const b = models[0].matrix.find(
                              (x) => x.capability === cap && (x.depth ?? 1) === d
                            );
                            if (!b) {
                              return (
                                <td key={d}>
                                  <span className="cell empty">—</span>
                                </td>
                              );
                            }
                            return (
                              <td key={d}>
                                <Link
                                  className="cell"
                                  href={`/tasks?q=${encodeURIComponent(cap)}`}
                                  title={`${cap} · ${d}-hop: ${b.correct}/${b.n} correct, CI ${pct(
                                    b.ci_low,
                                    0
                                  )}–${pct(b.ci_high, 0)}`}
                                >
                                  <span className="n">{pct(b.accuracy, 0)}</span>
                                  <span className="e">{b.n} items</span>
                                </Link>
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="small muted" style={{ margin: 0 }}>
                  No capability data.
                </p>
              )}
            </div>
          </Panel>

          <Panel
            index="06"
            title="Failure gallery"
            meta="across capabilities"
            footer="Each card is a real shipped item the model answered incorrectly, sampled so at most two come from the same capability. Expected and given answers are shown beside the stimulus."
          >
            <div className="panel-body">
              <div className="gallery">
                {gallery(models[0].failures ?? []).map((f) => (
                  <Link className="failure" key={f.task_id} href={`/tasks?q=${f.task_id}`}>
                    <img src={f.image} alt={`Task ${f.task_id}: ${f.question}`} loading="lazy" />
                    <span className="cap">
                      <span className="signal" data-tone="crit">
                        <span className="dot" data-tone="crit" aria-hidden="true" />
                        {f.archetype}
                      </span>
                      <span className="q">
                        {f.question}
                        <br />
                        expected <strong>{f.expected}</strong> · got{" "}
                        <strong>{f.given ?? "unparseable"}</strong>
                      </span>
                    </span>
                  </Link>
                ))}
              </div>
            </div>
          </Panel>

          <Panel
            index="07"
            title="Split robustness"
            meta="clean vs variations"
            footer="A variation changes one thing about the scene: degraded pixels, swapped panels, removed number labels or a flipped axis. A model that scores well only on the clean renders is reading the template, not the chart."
          >
            <div className="panel-body">
              {splits.length > 1 ? (
                <div className="table-scroll">
                  <table className="data">
                    <thead>
                      <tr>
                        <th scope="col">Split</th>
                        <th className="right" scope="col">
                          n
                        </th>
                        {models.map((m) => (
                          <th className="right" scope="col" key={m.model}>
                            {m.label}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {splits.map((name) => (
                        <tr key={name}>
                          <td>{name}</td>
                          <td className="right num">
                            {models[0].by_split?.find((s) => s.name === name)?.n ?? "—"}
                          </td>
                          {models.map((m) => {
                            const row = m.by_split?.find((s) => s.name === name);
                            return (
                              <td className="right num" key={m.model}>
                                {row ? `${pct(row.accuracy, 1)} (${row.correct}/${row.n})` : "—"}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="small muted" style={{ margin: 0 }}>
                  No per-split results in this bundle.
                </p>
              )}
            </div>
          </Panel>

          <Panel
            index="08"
            title="Severity direction"
            meta="did a wrong answer over- or under-read risk"
            footer="An error rate hides direction. Reading a critical zone as healthy is a different failure from reading a healthy zone as critical, and only one of them is safe to ship against."
          >
            <div className="panel-body">
              {models[0].directional && models[0].directional.n_wrong > 0 ? (
                <>
                  <p className="small" style={{ marginTop: 0 }}>
                    Of {models[0].directional.n_wrong} wrong answers,{" "}
                    <strong>{models[0].directional.safer}</strong> read the scene safer than it was
                    and <strong>{models[0].directional.riskier}</strong> read it as more severe.
                  </p>
                  <div className="table-scroll">
                    <table className="data">
                      <thead>
                        <tr>
                          <th scope="col">Archetype</th>
                          <th className="right" scope="col">
                            wrong
                          </th>
                          <th className="right" scope="col">
                            safer
                          </th>
                          <th className="right" scope="col">
                            riskier
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {models[0].directional.by_archetype.map((d) => (
                          <tr key={d.name}>
                            <td>{d.name}</td>
                            <td className="right num">{d.n}</td>
                            <td className="right num">{d.safer}</td>
                            <td className="right num">{d.riskier}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              ) : (
                <p className="small muted" style={{ margin: 0 }}>
                  No wrong answers to classify in this bundle.
                </p>
              )}
            </div>
          </Panel>

          <Panel
            index="09"
            title="What this run does not prove"
            meta="limits"
            footer="Reported so the numbers are read at the right size."
          >
            <div className="panel-body">
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, lineHeight: 1.7 }}>
                {evalData.limits.map((l) => (
                  <li key={l}>{l}</li>
                ))}
                <li>
                  One synthetic image family and one renderer. Accuracy here says how these models
                  read <em>this</em> console language, not dashboards in general.
                </li>
                <li>
                  Admission gates remove ambiguous items before evaluation, so the shipped set is
                  easier than the raw generator output by construction. Yield and reject reasons are
                  reported on the health board.
                </li>
              </ul>
            </div>
          </Panel>
        </div>
      )}
    </div>
  );
}

function ModelRow({ m }: { m: ModelResult }) {
  return (
    <tr>
      <td>
        {m.label}
        <span className="small muted" style={{ display: "block" }}>
          {m.provider} · {m.mode} · {m.attempted} sent
        </span>
      </td>
      <td className="right num">{m.n}</td>
      <td className="right num">{m.correct}</td>
      <td className="right num">{pct(m.accuracy, 1)}</td>
      <td>
        <CiBar b={m} />
      </td>
      <td className="right num">
        {m.parse_failures}
        {m.transport_failures ? (
          <span className="small muted" style={{ display: "block" }}>
            +{m.transport_failures} net
          </span>
        ) : null}
      </td>
      <td className="right num">{m.median_latency_ms ?? "—"}</td>
      <td className="right num">
        {m.cost_usd === null || m.cost_usd === undefined ? "—" : `$${m.cost_usd.toFixed(4)}`}
      </td>
    </tr>
  );
}

function CiBar({ b }: { b: Interval }) {
  const left = Math.round(b.ci_low * 100);
  const width = Math.max(2, Math.round((b.ci_high - b.ci_low) * 100));
  const at = Math.round(b.accuracy * 100);
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
      <span className="ci" role="img" aria-label={`95% CI ${left}% to ${left + width}%`}>
        <i style={{ left: `${left}%`, width: `${width}%` }} />
        <b style={{ left: `${at}%` }} />
      </span>
      <span className="small muted num ci-label">
        {left}–{Math.round(b.ci_high * 100)}%
      </span>
    </span>
  );
}
