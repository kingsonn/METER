"use client";

import Link from "next/link";
import { useMemo } from "react";
import { EmptyState, ErrorState, Panel, Pill, SkeletonBoard } from "@/components/ui";
import { archetypeLabel, pct, toneFor } from "@/lib/data";
import type { Failure, Interval, ModelResult, RunBundle } from "@/lib/types";
import { useRun } from "@/lib/use-run";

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

function Report({ data }: { data: RunBundle }) {
  const evalData = data.run.eval;
  const models = evalData?.models ?? [];
  const baseline = data.run.baseline;

  const matrix = useMemo(() => {
    if (!models.length) return null;
    const caps = Array.from(new Set(models.flatMap((m) => m.by_capability.map((c) => c.name))));
    const diffs = ["1-hop", "2-hop"];
    return { caps, diffs };
  }, [models]);

  return (
    <main className="wrap">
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
              ? `${evalData.models[0]?.n ?? 0} of ${evalData.sample_n} answered`
              : "no eval yet"}
          </Pill>
          <Pill>{data.pairs.length} pairs</Pill>
          <Pill tone={baseline ? "ok" : "warn"}>
            {baseline ? `text-only ${pct(baseline.accuracy, 0)}` : "baseline pending"}
          </Pill>
        </div>
      </section>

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
            meta={`${evalData.sample_n} tasks each`}
            footer={`Prompt ${evalData.prompt_version} · ${evalData.samples ?? 1} response${(evalData.samples ?? 1) === 1 ? "" : "s"} per task at temperature ${evalData.temperature ?? 0}. Parse failures are counted separately from wrong answers.`}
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
                  </tr>
                </thead>
                <tbody>
                  {models.map((m) => (
                    <ModelRow key={m.model} m={m} />
                  ))}
                  {baseline ? (
                    <tr>
                      <td>
                        {baseline.label}
                        <span className="small muted" style={{ display: "block" }}>
                          control condition
                        </span>
                      </td>
                      <td className="right num">{baseline.n}</td>
                      <td className="right num">{baseline.correct}</td>
                      <td className="right num">{pct(baseline.accuracy, 1)}</td>
                      <td>
                        <CiBar b={baseline} />
                      </td>
                      <td className="right num">{baseline.parse_failures}</td>
                    </tr>
                  ) : null}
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
            footer="Cells link to the task explorer. Hover or focus a cell for the interval."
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
                        {matrix.diffs.map((d) => (
                          <th key={d} scope="col">
                            {d}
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
                          {matrix.diffs.map((d) => {
                            const b = models[0].matrix.find(
                              (x) => x.capability === cap && `${x.depth}-hop` === d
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
                                  title={`${cap} · ${d}: ${b.correct}/${b.n} correct, CI ${pct(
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
    </main>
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
