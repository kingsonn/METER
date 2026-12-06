"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { EmptyState, ErrorState, Panel, Pill, SkeletonBoard } from "@/components/ui";
import { archetypeLabel, pct, splitLabel } from "@/lib/data";
import type { RunBundle, Task } from "@/lib/types";
import { useRun } from "@/lib/use-run";

export default function TasksPage() {
  const run = useRun();
  if (run.status === "loading") return <SkeletonBoard rows={8} />;
  if (run.status === "error") return <ErrorState message={run.message} onRetry={run.retry} />;
  return <Explorer data={run.data} />;
}

function Explorer({ data }: { data: RunBundle }) {
  const [archetype, setArchetype] = useState<string>("all");
  const [split, setSplit] = useState<string>("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(data.tasks[0]?.id ?? null);
  const detailRef = useRef<HTMLDivElement | null>(null);

  // Deep links from the report carry a capability or task id.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const q = params.get("q") ?? params.get("cap");
    if (q) setQuery(q);
  }, []);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return data.tasks.filter((t) => {
      if (archetype !== "all" && t.archetype !== archetype) return false;
      if (split !== "all" && t.split !== split) return false;
      if (!q) return true;
      return (
        t.id.toLowerCase().includes(q) ||
        t.question.toLowerCase().includes(q) ||
        t.answer.toLowerCase().includes(q) ||
        t.capability.toLowerCase().includes(q)
      );
    });
  }, [data.tasks, archetype, split, query]);

  useEffect(() => {
    if (filtered.length && !filtered.some((t) => t.id === selected)) {
      setSelected(filtered[0].id);
    }
  }, [filtered, selected]);

  const current = filtered.find((t) => t.id === selected) ?? filtered[0] ?? null;

  const pick = (id: string) => {
    setSelected(id);
    if (typeof window !== "undefined" && window.innerWidth < 1024) {
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      window.setTimeout(() => {
        detailRef.current?.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
      }, 30);
    }
  };

  const reset = () => {
    setArchetype("all");
    setSplit("all");
    setQuery("");
  };

  return (
    <div className="wrap">
      <section style={{ padding: "30px 0 22px", borderBottom: "1px solid var(--ink)" }}>
        <p className="eyebrow">
          <span>Task explorer / {data.run.label}</span>
          <span className="sep">/</span>
          <span>{data.run.admitted} admitted</span>
          <span className="sep">/</span>
          <span>{data.run.pairs} paired items</span>
        </p>
        <h1 className="headline" style={{ maxWidth: "30ch" }}>
          Every item carries <em>two answers</em>.
        </h1>
        <p className="lede">
          One answer is constructed from the typed world spec. The other is re-derived from the
          rendered PNG by geometry — bar extent against axis calibration, needle angle against the
          dial ring, chip colour against the severity legend. A task only ships when both agree.
        </p>
        <div className="hero-actions">
          <Pill tone="ok">{data.tasks.length} shipped</Pill>
          <Pill>{pct(data.run.oracle_agreement, 0)} oracle agreement</Pill>
          <Pill>{data.run.abstain_items} abstention</Pill>
        </div>
      </section>

      <div style={{ paddingTop: 20 }}>
        <div className="panel" style={{ borderColor: "var(--line-strong)" }}>
          <div className="toolbar">
            <label className="search">
              <svg
                aria-hidden="true"
                width="12"
                height="12"
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                style={{ color: "var(--muted)", flex: "0 0 auto" }}
              >
                <circle cx="7" cy="7" r="4.6" />
                <path d="M10.4 10.4 14 14" strokeLinecap="round" />
              </svg>
              <span className="sr-only">Search tasks</span>
              <input
                type="search"
                placeholder="Search id, question, answer…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                aria-label="Search tasks"
              />
            </label>
            <div className="chips" role="group" aria-label="Filter by archetype">
              <button
                type="button"
                className="chip"
                aria-pressed={archetype === "all"}
                onClick={() => setArchetype("all")}
              >
                All
              </button>
              {data.facets.archetypes.map((a) => (
                <button
                  key={a.name}
                  type="button"
                  className="chip"
                  aria-pressed={archetype === a.name}
                  onClick={() => setArchetype(a.name)}
                >
                  {archetypeLabel(a.name)} {a.n}
                </button>
              ))}
            </div>
            <label className="small muted" htmlFor="split">
              Split
            </label>
            <select
              id="split"
              className="control"
              value={split}
              onChange={(e) => setSplit(e.target.value)}
            >
              <option value="all">All splits</option>
              {(data.facets.splits ?? []).map((s) => (
                <option key={s.name} value={s.name}>
                  {splitLabel(s.name)} ({s.n})
                </option>
              ))}
            </select>
          </div>

          <div className="panel-foot" style={{ display: "flex", justifyContent: "space-between", gap: 10 }}>
            <span aria-live="polite">
              {filtered.length} of {data.tasks.length} tasks shown
            </span>
            <span className="muted">Select a row to inspect its provenance</span>
          </div>
        </div>

        <div className="explorer" style={{ marginTop: 18 }}>
          <div className="panel">
            <div className="panel-head">
              <h2 className="section-title">
                <span className="idx">01</span>Task list
              </h2>
              <span>{filtered.length} rows</span>
            </div>
            {filtered.length === 0 ? (
              <EmptyState
                title="No tasks match this filter"
                body="The factory shipped tasks, but none match the search and filters you set. Clear them to see the whole run."
                action={
                  <button type="button" className="btn btn-ghost" onClick={reset}>
                    Clear filters
                  </button>
                }
              />
            ) : (
              <div className="task-list" role="list" aria-label="Admitted tasks" tabIndex={0}>
                {filtered.map((t) => (
                  <div key={t.id} role="listitem">
                    <button
                      type="button"
                      className="task-row"
                      aria-current={current?.id === t.id ? "true" : "false"}
                      onClick={() => pick(t.id)}
                    >
                      <span className="tid">{t.id}</span>
                      <span className="tq">{t.question}</span>
                      <span className="tmeta">{t.capability}</span>
                      <span className="tmeta" style={{ textAlign: "right" }}>
                        {t.depth === 2 ? "2-hop" : splitLabel(t.split)}
                      </span>
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div ref={detailRef} id="task-detail" aria-live="polite">
            {current ? (
              <TaskDetail task={current} run={data} />
            ) : (
              <div className="panel">
                <div className="panel-body">
                  <p className="small muted" style={{ margin: 0 }}>
                    Select a task to inspect its image, answers and checks.
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="panel" style={{ marginTop: 18 }}>
        <div className="panel-head">
          <h2 className="section-title">
            <span className="idx">02</span>How to read an item
          </h2>
          <span>provenance</span>
        </div>
        <div className="panel-body" style={{ display: "grid", gap: 10 }}>
          <p style={{ margin: 0, fontSize: 12 }}>
            <strong>Constructed</strong> — the answer implied by the typed world spec. It exists
            before any pixel is drawn.
          </p>
          <p style={{ margin: 0, fontSize: 12 }}>
            <strong>Oracle</strong> — the answer recovered from the raster using only the
            calibration manifest (plot rects, axis mapping, palette). No OCR, no spec values.
          </p>
          <p style={{ margin: 0, fontSize: 12 }}>
            <strong>Δ</strong> — distance between the two. Any item whose Δ exceeds the task
            tolerance is rejected at gate G3 and never reaches a model.
          </p>
          <Link className="small" href="/report">
            See model results on the run report →
          </Link>
        </div>
      </div>
    </div>
  );
}

function TaskDetail({ task, run }: { task: Task; run: RunBundle }) {
  // A base repeats its own id in pair_id, so resolve partners through the pair
  // ledger; a blind lookup would return the item itself.
  const pair =
    run.pairs.find((p) => p.base === task.id || p.twin === task.id) ?? null;
  const partnerId = pair ? (pair.base === task.id ? pair.twin : pair.base) : null;
  const twin = partnerId ? run.tasks.find((t) => t.id === partnerId) ?? null : null;
  const model = run.run.eval?.models[0] ?? null;
  const answer = model?.answers?.[task.id] ?? null;
  const [w, h] = run.run.image_size;
  return (
    <div className="panel detail">
      <div className="panel-head">
        <h2 className="section-title">
          <span className="idx">→</span>
          {task.id}
        </h2>
        <span>
          {task.archetype} / {splitLabel(task.split)}
        </span>
      </div>
      <img
        className="detail-img"
        src={task.image}
        width={w}
        height={h}
        alt={`Synthetic control-room dashboard for task ${task.id}: ${task.question}`}
      />
      <div style={{ padding: "12px 12px 0" }}>
        <p className="eyebrow">Question</p>
        <p style={{ margin: "6px 0 0", fontSize: 13, lineHeight: 1.5 }}>{task.question}</p>
      </div>

      <div className="provenance" aria-label="Constructed and oracle answers">
        <div className="prov-cell">
          <span className="k">Constructed</span>
          <span className="v">{task.provenance.constructed}</span>
        </div>
        <div className="prov-mid" aria-label="delta">
          Δ {task.provenance.delta === null ? "—" : task.provenance.delta.toFixed(1)}
        </div>
        <div className="prov-cell">
          <span className="k">Oracle</span>
          <span className="v">{task.provenance.oracle ?? "—"}</span>
        </div>
      </div>

      <div style={{ padding: "0 12px 12px" }}>
        <dl className="kv">
          <dt>Capability</dt>
          <dd>
            {task.capability}
            {task.depth > 1 ? ` · ${task.depth}-hop` : ""}
          </dd>
          <dt>Split</dt>
          <dd>{splitLabel(task.split)}</dd>
          <dt>Scene</dt>
          <dd className="mono">{task.scene_id ?? "—"}</dd>
          <dt>Tolerance</dt>
          <dd>{task.tolerance === null ? "exact match" : `± ${task.tolerance}`}</dd>
          <dt>Evidence</dt>
          <dd>
            {task.registry.labels} labels · min {task.registry.min_glyph_px}px · contrast ≥{" "}
            {task.registry.min_contrast.toFixed(1)}
          </dd>
          <dt>Tier A</dt>
          <dd>
            {task.tier_a === "agree" ? (
              <span className="model-answer ok">re-derived from pixels</span>
            ) : task.tier_a === "differs" ? (
              <span className="model-answer bad">differs from Tier B</span>
            ) : task.tier_a === "not-covered" ? (
              <span className="muted">not covered (bar label text needs OCR)</span>
            ) : task.tier_a === "unreadable" ? (
              <span className="muted">sample unreadable</span>
            ) : (
              <span className="muted">not sampled</span>
            )}
          </dd>
          <dt>Pair</dt>
          <dd>
            {task.pair_role === "base" && twin
              ? `Twin ${twin.id} — one element changes and the answer flips to “${twin.answer}”`
              : task.pair_role === "twin" && twin
                ? `Twin of ${twin.id} — one element changed from “${twin.answer}”`
                : task.pair_role === "ood_clone"
                  ? `OOD clone of ${task.pair_id} — same answers, ${splitLabel(task.split)} image`
                  : task.pair_role === "twin"
                    ? `Twin of ${task.pair_id} (base not shipped)`
                    : "Unpaired item"}
          </dd>
          <dt>Model</dt>
          <dd>
            {!model ? (
              <span className="muted">no model run in this bundle</span>
            ) : !answer || answer.transport_failure ? (
              <span className="muted">no response recorded</span>
            ) : (
              <>
                <span className={`model-answer ${answer.correct ? "ok" : "bad"}`}>
                  {answer.parse_failure ? "unparseable reply" : `“${answer.given ?? "—"}”`}
                </span>{" "}
                <span className="muted">
                  {answer.correct ? "correct" : "wrong"} · {model.label}
                </span>
              </>
            )}
          </dd>
        </dl>

        {task.hops && task.hops.length > 0 ? (
          <div className="hops" aria-label="Reasoning hops">
            <p className="eyebrow">Hops{task.program ? ` · ${task.program}` : ""}</p>
            <ol>
              {task.hops.map((h) => (
                <li key={h.hop}>
                  <span className="muted">{h.question}</span> <strong>{h.answer}</strong>
                </li>
              ))}
            </ol>
          </div>
        ) : null}

        <ul className="checks" aria-label="Admission checks">
          {task.checks.map((c) => (
            <li key={c.gate}>
              <span className="dot" data-tone={c.passed ? "ok" : "crit"} aria-hidden="true" />
              <span className="g">{c.gate}</span>
              <span>
                <strong>{c.name}</strong> — {c.detail}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
