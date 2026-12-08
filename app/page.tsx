"use client";

import Link from "next/link";
import { useMemo } from "react";
import { EmptyState, ErrorState, Panel, Pill, Signal, SkeletonBoard } from "@/components/ui";
import { archetypeLabel, pct, toneForGate } from "@/lib/data";
import { useRun } from "@/lib/use-run";

const PIPELINE = [
  { key: "world", name: "World spec", detail: "typed, seeded, no image code" },
  { key: "render", name: "Render + registry", detail: "Pillow, 1200×760, element boxes" },
  { key: "compile", name: "Question compile", detail: "spec → archetype template → typed answer" },
  { key: "oracle", name: "Pixel oracle", detail: "re-derive from PNG only" },
  { key: "gates", name: "Admission gates", detail: "G1–G7 before shipping" },
  { key: "eval", name: "Model eval", detail: "frontier multimodal + baseline" },
];

const DOWNLOADS = [
  {
    href: "/downloads/meter-eval.jsonl",
    name: "meter-eval.jsonl",
    size: "763 KiB",
    what: "2,502 cases: id, image, question, answer, tolerance",
  },
  {
    href: "/downloads/manifest.json",
    name: "manifest.json",
    size: "246 KiB",
    what: "sha256 and size of every file in the pack",
  },
  {
    href: "/data/run.json",
    name: "run.json",
    size: "3.8 MiB",
    what: "the bundle this board reads",
  },
  {
    href: "/data/audit/audit-sheet.csv",
    name: "audit-sheet.csv",
    size: "3.2 KiB",
    what: "the blind human sample, 30 items",
  },
  {
    href: "/downloads/DATASET_CARD.md",
    name: "DATASET_CARD.md",
    size: "2.0 KiB",
    what: "what the pack is, and what it is not",
  },
  {
    href: "/downloads/LICENSE",
    name: "LICENSE",
    size: "1.1 KiB",
    what: "MIT for the code, CC BY 4.0 for the images",
  },
];

export default function HealthBoard() {
  const run = useRun();

  if (run.status === "loading")
    return (
      <>
        <div className="wrap" style={{ paddingBottom: 0 }}>
          <LabsBand />
        </div>
        <SkeletonBoard />
      </>
    );
  if (run.status === "error")
    return (
      <>
        <div className="wrap" style={{ paddingBottom: 0 }}>
          <LabsBand />
        </div>
        <ErrorState message={run.message} onRetry={run.retry} />
      </>
    );

  return <Board data={run.data} />;
}

function LabsBand() {
  return (
    <section className="labs" aria-labelledby="labs-title">
      <div className="labs-head">
        <p className="eyebrow">
          <span>For labs</span>
          <span className="sep">/</span>
          <span>pack pk1-5df5cfbcb69a27fc</span>
        </p>
        <h2 className="labs-title" id="labs-title">
          Scoring a model? Start here.
        </h2>
        <p className="labs-lede">
          Look at the pack, download the files, run one command. No account and no API key until
          step 3 calls a model.
        </p>
      </div>

      <div className="labs-body">
        <div className="labs-col">
          <p className="labs-step">
            <span className="labs-num">1</span> Look at the pack
          </p>
          <p className="small muted">
            2,502 items over 384 dashboards. Every answer was re-derived from the rendered pixels
            before the item shipped.
          </p>
          <div className="labs-links">
            <Link href="/tasks">All 2,502 items →</Link>
            <Link href="/report">Measurement and failure modes →</Link>
            <Link href="/audit">Blind audit sheet →</Link>
          </div>
        </div>

        <div className="labs-col">
          <p className="labs-step">
            <span className="labs-num">2</span> Download it
          </p>
          <ul className="labs-files">
            {DOWNLOADS.map((file) => (
              <li key={file.href}>
                <a href={file.href} download>
                  {file.name}
                </a>
                <span className="labs-size">{file.size}</span>
                <span className="small muted labs-what">{file.what}</span>
              </li>
            ))}
          </ul>
          <p className="small muted">
            The whole pack as one file is <code>dist/meter-1.tar.gz</code>, 64.6 MiB, written by{" "}
            <code>make pack</code>; its sha256 is in <code>manifest.json</code> under{" "}
            <code>archive</code>.
          </p>
        </div>

        <div className="labs-col">
          <p className="labs-step">
            <span className="labs-num">3</span> Score your model
          </p>
          <pre className="audit-cmd">
            <code>make bench MODEL=&lt;model&gt; PROVIDER=gemini</code>
          </pre>
          <pre className="audit-cmd">
            <code>
              python3 -m worker.grade --bundle public/data/run.json --predictions answers.jsonl
            </code>
          </pre>
          <p className="small muted">
            The key comes from the environment, never a flag. Answers produced anywhere else are
            graded by the second command, without calling a model.
          </p>
        </div>
      </div>
    </section>
  );
}

function Board({ data }: { data: import("@/lib/types").RunBundle }) {
  const { run, gates, tasks, rejects } = data;

  const stats = useMemo(() => {
    const byArch = data.facets.archetypes;
    const abstain = tasks.filter((t) => t.archetype === "abstain");
    const deltas = tasks
      .map((t) => t.provenance.delta)
      .filter((d): d is number => typeof d === "number");
    const maxDelta = deltas.length ? Math.max(...deltas) : 0;
    const evalReady = Boolean(run.eval && run.eval.models.length);
    const baseline = run.baseline;
    const worstGate = [...gates].sort((a, b) => b.rejected - a.rejected)[0];
    return { byArch, abstain, maxDelta, evalReady, baseline, worstGate };
  }, [data, run, gates, tasks]);

  const bestModel = useMemo(() => {
    const models = run.eval?.models ?? [];
    if (!models.length) return null;
    return [...models].sort((a, b) => b.accuracy - a.accuracy)[0];
  }, [run.eval]);

  const totalRejected = gates.reduce((sum, g) => sum + g.rejected, 0);
  const healthy = run.yield >= 0.9 && run.oracle_agreement === 1;

  return (
    <div className="wrap">
      <LabsBand />
      <section className="hero">
        <div>
          <p className="eyebrow">
            <span>Factory health / {run.label}</span>
            <span className="sep">/</span>
            <span>{run.specs} specs</span>
            <span className="sep">/</span>
            <span>seed {run.seed}</span>
          </p>
          <h1 className="headline">
            {run.admitted} tasks. {pct(run.yield, 0)} yield.{" "}
            <em>{run.oracle_agreement === 1 ? "Zero unverified answers." : "Oracle disagreements logged."}</em>
          </h1>
          <p className="lede">
            Gate failures, oracle disagreements and abstention rates for every render, on one board
            you can read at 3am. The images are synthetic control-room dashboards; the questions are
            about the values those panels show.
          </p>
          <div className="pack-strip">
            <div>
              <p className="eyebrow">Pack</p>
              <p className="small mono">{data.run.pack?.id ?? "unpacked"}</p>
            </div>
            <div>
              <p className="eyebrow">Score a model in one command</p>
              <pre className="audit-cmd">
                <code>make bench MODEL=&lt;model&gt; PROVIDER=gemini</code>
              </pre>
            </div>
          </div>
          <div className="hero-actions">
            <Link className="btn btn-primary" href="/tasks">
              Open the run board →
            </Link>
            <Link className="btn btn-ghost" href="/report">
              Run report
            </Link>
            <Signal tone={healthy ? "ok" : "warn"}>
              {healthy ? "factory nominal" : "review gate failures"}
            </Signal>
          </div>
        </div>

        <aside className="hero-side" aria-label="Pipeline stages">
          <p className="eyebrow">Pipeline / 6 stages</p>
          {PIPELINE.map((stage, i) => {
            const n = stageCount(stage.key, data);
            const ok = stageOk(stage.key, data);
            return (
              <div
                key={stage.key}
                style={{
                  display: "grid",
                  gridTemplateColumns: "18px 1fr auto",
                  gap: 10,
                  alignItems: "baseline",
                  paddingBottom: 8,
                  borderBottom: i === PIPELINE.length - 1 ? "0" : "1px solid var(--line)",
                }}
            >
                <span className="small muted num">{String(i + 1).padStart(2, "0")}</span>
                <span>
                  <span style={{ fontSize: 12 }}>{stage.name}</span>
                  <span className="small muted" style={{ display: "block" }}>
                    {stage.detail}
                  </span>
                </span>
                <span className="small num" style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                  {n}
                  <span
                    className="dot"
                    data-tone={ok ? "ok" : "warn"}
                    style={{ marginLeft: 8 }}
                    aria-hidden="true"
                  />
                  <span className="sr-only">{ok ? "nominal" : "attention"}</span>
                </span>
              </div>
            );
          })}
        </aside>
      </section>

      <section className="metrics" aria-label="Run metrics">
        <Metric
          label="Admitted"
          value={String(run.admitted)}
          note={`from ${run.candidates} candidates`}
          tone="ok"
        />
        <Metric
          label="Yield"
          value={pct(run.yield, 1)}
          note={`${totalRejected} rejected across ${gates.filter((g) => g.rejected).length} gate${
            gates.filter((g) => g.rejected).length === 1 ? "" : "s"
          }`}
          tone={run.yield >= 0.9 ? "ok" : "warn"}
        />
        <Metric
          label="Oracle agreement"
          value={pct(run.oracle_agreement, 0)}
          note={`max Δ ${stats.maxDelta.toFixed(1)} against tolerance`}
          tone={run.oracle_agreement === 1 ? "ok" : "crit"}
        />
        <Metric
          label="Fault detection"
          value={pct(run.fault.detection_rate, 0)}
          note={`${run.fault.detected}/${run.fault.mutations} injected faults`}
          tone={run.fault.detection_rate >= 0.95 ? "ok" : "crit"}
        />
        <Metric
          label="Abstain items"
          value={String(stats.abstain.length)}
          note="blank panel, correct answer is “cannot determine”"
          tone="idle"
        />
      </section>

      <div className="board">
        <Panel
          index="01"
          title="Rejects by gate"
          meta={`${totalRejected} of ${run.candidates} candidates`}
          footer={
            <>
              Every shipped item passed G1–G5 and G7. G6 is the text-only check; it is measured after
              the model run, not at admission.
            </>
          }
        >
          <div className="table-scroll">
            <table className="data">
              <thead>
                <tr>
                  <th scope="col">Gate</th>
                  <th scope="col">Check</th>
                  <th className="right" scope="col">
                    Rejected
                  </th>
                  <th className="col-share" scope="col" style={{ width: "32%" }}>
                    Share of rejects
                  </th>
                </tr>
              </thead>
              <tbody>
                {gates.map((g) => {
                  const tone = toneForGate(g.rejected, run.candidates);
                  const share = totalRejected ? g.rejected / totalRejected : 0;
                  return (
                    <tr key={g.id} data-fail={g.rejected > 0 ? "true" : "false"}>
                      <td className="mono-strong">{g.id}</td>
                      <td>
                        {g.name}
                        <span className="small muted" style={{ display: "block" }}>
                          {g.detail}
                        </span>
                      </td>
                      <td className="right num">{g.rejected}</td>
                      <td className="col-share">
                        <span
                          className="gate-bar"
                          role="img"
                          aria-label={`${g.id}: ${g.rejected} rejected`}
                        >
                          <span
                            data-tone={tone}
                            style={{ width: `${Math.max(share * 100, g.rejected ? 4 : 0)}%` }}
                          />
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel
          index="02"
          title="Why items were rejected"
          meta={`${data.rejected.length} of ${run.rejected_total} logged`}
          footer="A rejected candidate never reaches the eval set; the reason code is kept so the generator can be fixed."
        >
          <div className="table-scroll" tabIndex={0} aria-label="Rejected candidates">
            <table className="data">
              <thead>
                <tr>
                  <th scope="col">Task</th>
                  <th scope="col">Gate</th>
                  <th scope="col">Reason</th>
                </tr>
              </thead>
              <tbody>
                {data.rejected.slice(0, 14).map((r) => (
                  <tr key={`${r.task_id}-${r.gate}`}>
                    <td className="small" style={{ whiteSpace: "nowrap" }}>
                      {r.task_id}
                    </td>
                    <td>
                      <Pill tone="crit">{r.gate}</Pill>
                    </td>
                    <td className="small">{r.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel
          index="03"
          title="Task mix by capability"
          meta={`${tasks.length} admitted`}
          footer="Counts after balance, re-checked on the shipped set: no answer exceeds max(2 items, 45% of its archetype), so a constant guess cannot win."
        >
          <div className="panel-body">
            <div className="bar-chart">
              {stats.byArch.map((a) => {
                const max = Math.max(...stats.byArch.map((x) => x.n), 1);
                return (
                  <div className="bar-row" key={a.name}>
                    <span>{archetypeLabel(a.name)}</span>
                    <span className="bar-track">
                      <span
                        className="bar-fill"
                        style={{ width: `${Math.round((a.n / max) * 100)}%` }}
                      />
                    </span>
                    <span className="num right">{a.n}</span>
                  </div>
                );
              })}
            </div>
          </div>
        </Panel>

        <Panel
          index="04"
          title="Constructed vs oracle"
          meta={`${data.tasks.filter((t) => t.provenance.agrees).length}/${tasks.length} agree`}
          footer="Constructed answers come from the world spec; oracle answers are re-derived from the PNG. A task ships only when both agree inside tolerance."
        >
          <div className="table-scroll">
            <table className="data">
              <thead>
                <tr>
                  <th scope="col">Task</th>
                  <th scope="col">Constructed</th>
                  <th scope="col">Oracle</th>
                  <th className="right" scope="col">
                    Δ
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.tasks.slice(0, 8).map((t) => (
                  <tr key={t.id}>
                    <td className="small" style={{ whiteSpace: "nowrap" }}>
                      {t.id}
                    </td>
                    <td>{t.provenance.constructed}</td>
                    <td>{t.provenance.oracle ?? "—"}</td>
                    <td className="right num">
                      {t.provenance.delta === null ? "—" : t.provenance.delta.toFixed(1)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel
          index="05"
          title="Fault injection"
          meta={`${run.fault.detected}/${run.fault.mutations} caught`}
          footer="Corrupted renders with known-wrong pixels. If the oracle misses one, the oracle is broken — not the model."
        >
          <div className="table-scroll">
            <table className="data">
              <thead>
                <tr>
                  <th scope="col">Mutation</th>
                  <th className="right" scope="col">
                    Cases
                  </th>
                  <th className="right" scope="col">
                    Detected
                  </th>
                  <th scope="col" style={{ width: "30%" }}>
                    Rate
                  </th>
                </tr>
              </thead>
              <tbody>
                {run.fault.by_kind.map((k) => (
                  <tr key={k.kind}>
                    <td>{k.kind.replace("_", " ")}</td>
                    <td className="right num">{k.n}</td>
                    <td className="right num">{k.detected}</td>
                    <td>
                      <span className="gate-bar">
                        <span
                          data-tone={k.rate >= 0.95 ? "ok" : "crit"}
                          style={{ width: `${Math.round(k.rate * 100)}%` }}
                        />
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel
          index="06"
          title="Text-only baseline"
          meta={stats.baseline ? "measured" : "pending model run"}
          footer="The same questions with no image. Near chance is the evidence that the answers came from the image."
        >
          <div className="panel-body">
            {stats.baseline ? (
              <>
                <p style={{ margin: 0 }}>
                  <Signal
                    tone={stats.baseline.accuracy <= 0.35 ? "ok" : "crit"}
                  >
                    {pct(stats.baseline.accuracy, 0)} text-only
                  </Signal>
                </p>
                <p className="small muted" style={{ margin: "8px 0 0" }}>
                  {stats.baseline.label} · n={stats.baseline.n} · 95% CI{" "}
                  {pct(stats.baseline.ci_low, 0)}–{pct(stats.baseline.ci_high, 0)}
                </p>
                <p className="small" style={{ margin: "10px 0 0" }}>
                  Image model, same items:{" "}
                  <strong>
                    {bestModel ? `${pct(bestModel.accuracy, 0)} ${bestModel.label}` : "—"}
                  </strong>
                </p>
                {run.eval?.baseline_note ? (
                  <p className="small muted" style={{ margin: "8px 0 0" }}>
                    {run.eval.baseline_note}
                  </p>
                ) : null}
              </>
            ) : (
              <p className="small muted" style={{ margin: 0 }}>
                Not measured yet. Run <code>python3 -m worker.eval.run --baseline</code> to fill
                this panel.
              </p>
            )}
          </div>
        </Panel>
      </div>
    </div>
  );
}

function stageCount(key: string, data: import("@/lib/types").RunBundle): string {
  switch (key) {
    case "world":
      return `${data.run.specs} specs`;
    case "render":
      return `${data.run.images ?? data.run.candidates} images`;
    case "compile":
      return `${data.run.candidates} Qs`;
    case "oracle":
      return `${Math.round(data.run.oracle_agreement * data.run.admitted)}/${data.run.admitted}`;
    case "gates":
      return `${data.run.admitted} pass`;
    default: {
      const n = data.run.eval?.models.length ?? 0;
      return n ? `${n} model${n === 1 ? "" : "s"}` : "pending";
    }
  }
}

function stageOk(key: string, data: import("@/lib/types").RunBundle): boolean {
  if (key === "oracle") return data.run.oracle_agreement === 1;
  if (key === "eval") return Boolean(data.run.eval);
  return true;
}

function Metric({
  label,
  value,
  note,
  tone,
}: {
  label: string;
  value: string;
  note: string;
  tone: "ok" | "warn" | "crit" | "idle";
}) {
  return (
    <div className="metric">
      <div className="metric-label">
        <span className="dot" data-tone={tone} aria-hidden="true" />
        {label}
      </div>
      <div className="metric-value">
        <span className="num">{value}</span>
      </div>
      <div className="metric-note">{note}</div>
    </div>
  );
}
