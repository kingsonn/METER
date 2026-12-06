"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Panel, Pill } from "@/components/ui";

type SheetItem = { id: string; question: string; image: string; archetype: string };
type Sheet = { instructions: string; protocol?: string[]; grading: string; items: SheetItem[] };
type Judge = { n: number; correct: number; accuracy: number | null };
type Disagreement = {
  id: string;
  archetype: string;
  answer_type: string;
  judge_ok: (boolean | null)[];
  cause: string;
};
type Grade = {
  n_items: number;
  judged: number;
  agreement: number | null;
  per_judge: Record<string, Judge>;
  human_ceiling: number | null;
  causes?: Record<string, number>;
  contested?: string[];
  disagreements?: Disagreement[];
  sheet?: { name: string; sha256: string };
  graded_at: string;
};

type Answers = Record<string, { j1: string; j2: string }>;

const COLUMNS = [
  "item_id",
  "question",
  "image",
  "answer_key_hidden",
  "judge_answer_1",
  "judge_answer_2",
  "agree_yes_no",
  "notes",
];

const CAUSES: Record<string, string> = {
  protocol: "a definite answer to a question the image cannot answer: the convention, not the reading",
  reading: "a number or label the judge read differently from the key",
  "off-format": "no number where a number was asked, such as a branch answered with a word",
  contested: "the item's own pixel cross-check called it unreadable: the item, not the judge",
};

function escapeCell(value: string): string {
  return /[",\r\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
}

function pct(n: number | null): string {
  return n === null ? "—" : `${(n * 100).toFixed(1)}%`;
}

function verdict(ok: boolean | null | undefined): string {
  if (ok === null || ok === undefined) return "blank";
  return ok ? "agrees" : "misses";
}

export default function AuditPage() {
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [grade, setGrade] = useState<Grade | null>(null);
  const [answers, setAnswers] = useState<Answers>({});
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");

  useEffect(() => {
    let cancelled = false;
    const bust = `?v=${process.env.RUN_CACHE_BUST ?? "1"}`;
    Promise.all([
      fetch(`/data/audit/audit-sheet.json${bust}`, { cache: "no-store" }).then((r) =>
        r.ok ? r.json() : null,
      ),
      fetch(`/data/audit/audit-grade.json${bust}`, { cache: "no-store" }).then((r) =>
        r.ok ? r.json() : null,
      ),
    ])
      .then(([s, g]) => {
        if (cancelled) return;
        if (!s) throw new Error("audit sheet not found; rebuild the pack");
        setSheet(s as Sheet);
        setGrade(g as Grade | null);
      })
      .catch((e: Error) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, []);

  const filled = useMemo(
    () => Object.values(answers).filter((a) => a.j1.trim() && a.j2.trim()).length,
    [answers],
  );

  const setAnswer = useCallback((id: string, column: "j1" | "j2", value: string) => {
    setAnswers((prev) => {
      const current = prev[id] ?? { j1: "", j2: "" };
      return { ...prev, [id]: { ...current, [column]: value } };
    });
  }, []);

  const download = useCallback(() => {
    if (!sheet) return;
    const rows = sheet.items.map((item) => [
      item.id,
      item.question,
      item.image,
      "",
      answers[item.id]?.j1 ?? "",
      answers[item.id]?.j2 ?? "",
      "",
      "",
    ]);
    const csv = [COLUMNS, ...rows]
      .map((row) => row.map((cell) => escapeCell(cell)).join(","))
      .join("\r\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "audit-sheet.csv";
    link.click();
    URL.revokeObjectURL(url);
    setStatus(`Downloaded ${rows.length} rows with ${filled} judged.`);
  }, [answers, filled, sheet]);

  if (error) {
    return (
      <div className="wrap">
        <Panel index="!" title="Audit sheet unavailable" meta={<Pill tone="crit">read failed</Pill>}>
          <p>{error}</p>
          <p className="small muted">
            The sheet is written by the build into public/data/audit/. Run{" "}
            <code>python3 -m worker.cli build</code> to regenerate it.
          </p>
        </Panel>
      </div>
    );
  }

  if (!sheet) {
    return (
      <div className="wrap">
        <p className="eyebrow" role="status">
          Loading audit sheet…
        </p>
      </div>
    );
  }

  const causes = grade?.causes ?? {};
  const disagreements = grade?.disagreements ?? [];
  const contested = grade?.contested ?? [];

  return (
    <div className="wrap">
      <section className="hero">
        <div>
          <p className="eyebrow">
            <span>Blind audit</span>
            <span className="sep">/</span>
            <span>{sheet.items.length} items</span>
            <span className="sep">/</span>
            <span>answers withheld</span>
          </p>
          <h1 className="headline">
            A person reads the panels <em>before</em> a model is scored on them.
          </h1>
          <p className="lede">
            Thirty items, drawn one per archetype. Two judges answer from the image alone and
            without talking to each other. If a person cannot reach the answer the pack calls
            true, the item is wrong for a model too — that is the human ceiling.
          </p>
        </div>
        <div className="hero-side">
          <div className="metrics metrics-3">
            <div className="metric">
              <span className="metric-label">Items</span>
              <span className="metric-value">{sheet.items.length}</span>
            </div>
            <div className="metric">
              <span className="metric-label">Judged</span>
              <span className="metric-value">
                {filled}
                <span className="muted"> / {sheet.items.length}</span>
              </span>
            </div>
            <div className="metric">
              <span className="metric-label">Human ceiling</span>
              <span className="metric-value">{grade ? pct(grade.human_ceiling) : "—"}</span>
              <span className="metric-note">
                {grade ? `weaker judge · ${grade.judged}/${grade.n_items} items` : "not graded yet"}
              </span>
            </div>
          </div>
        </div>
      </section>

      <Panel index="01" title="Protocol" meta={<Pill tone="warn">blind</Pill>}>
        <ol className="audit-steps">
          <li>Answer from the image only. No key, no model output, no second opinion.</li>
          <li>Judge 1 and judge 2 fill their columns independently, then compare.</li>
          <li>
            Download the sheet, keep it, and grade it against the key kept outside the site:
            agreement below 98% means the answer convention needs fixing before any score counts.
          </li>
        </ol>
        {sheet.protocol?.length ? (
          <>
            <h2 className="subhead">Answer convention</h2>
            <ul className="audit-steps">
              {sheet.protocol.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </>
        ) : null}
      </Panel>

      <Panel
        index="02"
        title="Sheet"
        meta={
          <div className="hero-actions">
            <button className="btn btn-primary" type="button" onClick={download}>
              Download filled sheet
            </button>
          </div>
        }
        footer={
          <p className="small muted" role="status" aria-live="polite">
            {status || "Nothing downloaded yet. Both columns per item are saved in this tab only."}
          </p>
        }
      >
        <ul className="audit-list">
          {sheet.items.map((item) => (
            <li className="audit-item" key={item.id}>
              <img
                className="audit-thumb"
                src={item.image}
                alt={`Dashboard for item ${item.id}`}
                width={168}
                height={101}
                loading="lazy"
              />
              <div className="audit-q">
                <p className="audit-id">
                  {item.id} <span className="muted">{item.archetype}</span>
                </p>
                <p>{item.question}</p>
              </div>
              <div className="audit-inputs">
                <label>
                  <span>Judge 1</span>
                  <input
                    type="text"
                    value={answers[item.id]?.j1 ?? ""}
                    onChange={(e) => setAnswer(item.id, "j1", e.target.value)}
                    autoComplete="off"
                    spellCheck={false}
                  />
                </label>
                <label>
                  <span>Judge 2</span>
                  <input
                    type="text"
                    value={answers[item.id]?.j2 ?? ""}
                    onChange={(e) => setAnswer(item.id, "j2", e.target.value)}
                    autoComplete="off"
                    spellCheck={false}
                  />
                </label>
              </div>
            </li>
          ))}
        </ul>
      </Panel>

      <Panel
        index="03"
        title="Grading"
        meta={<Pill tone={grade ? "ok" : "warn"}>{grade ? "graded" : "pending"}</Pill>}
      >
        <p>
          The key lives at <code>data/audit/audit-key.json</code>, outside the web root, so the
          site cannot serve it. Grade the completed sheet with the same command the build prints:
        </p>
        <pre className="audit-cmd">
          <code>{sheet.grading}</code>
        </pre>
        {grade ? (
          <>
            <dl className="audit-grade">
              <div>
                <dt>Agreement</dt>
                <dd>{pct(grade.agreement)}</dd>
              </div>
              <div>
                <dt>Judge 1</dt>
                <dd>{pct(grade.per_judge.judge_answer_1?.accuracy ?? null)}</dd>
              </div>
              <div>
                <dt>Judge 2</dt>
                <dd>{pct(grade.per_judge.judge_answer_2?.accuracy ?? null)}</dd>
              </div>
              <div>
                <dt>Human ceiling</dt>
                <dd>{pct(grade.human_ceiling)}</dd>
              </div>
            </dl>

            {Object.keys(causes).length ? (
              <>
                <h2 className="subhead">Every miss, by cause</h2>
                <div className="table-scroll">
                  <table className="data">
                    <thead>
                      <tr>
                        <th>Cause</th>
                        <th className="right">Items</th>
                        <th>What it means</th>
                      </tr>
                    </thead>
                    <tbody>
                      {Object.entries(causes)
                        .sort((a, b) => b[1] - a[1])
                        .map(([cause, n]) => (
                          <tr key={cause}>
                            <td>{cause}</td>
                            <td className="right num">{n}</td>
                            <td className="small">{CAUSES[cause] ?? "unclassified"}</td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              </>
            ) : null}

            {disagreements.length ? (
              <>
                <h2 className="subhead">Contested rows</h2>
                <p className="small muted">
                  Item ids and verdicts only. The key itself is never served, so a row here says
                  that a judge missed without saying what the answer was.
                </p>
                <ul className="audit-misses">
                  {disagreements.map((d) => (
                    <li key={d.id}>
                      <code>{d.id}</code>
                      <span className="muted">{d.archetype}</span>
                      <span className="audit-verdicts">
                        <span data-ok={d.judge_ok[0] === true}>J1 {verdict(d.judge_ok[0])}</span>
                        <span data-ok={d.judge_ok[1] === true}>J2 {verdict(d.judge_ok[1])}</span>
                      </span>
                      <Pill tone={d.cause === "contested" ? "crit" : "warn"}>{d.cause}</Pill>
                    </li>
                  ))}
                </ul>
              </>
            ) : null}

            {contested.length ? (
              <p className="small">
                <strong>{contested.length}</strong> item{contested.length === 1 ? "" : "s"} in this
                sample was called unreadable by the pack&rsquo;s own pixel cross-check and is still
                shipped with a definite answer ({contested.join(", ")}). That is the pack&rsquo;s
                known soft spot, not the judge&rsquo;s.
              </p>
            ) : null}

            <p className="small muted">
              The sheet on this page is the blank copy the pack ships. The graded sheet was filled
              offline{grade.sheet ? ` — ${grade.sheet.name}, sha256 ${grade.sheet.sha256.slice(0, 12)}…` : ""}
              , {grade.judged} of {grade.n_items} rows judged.
            </p>
          </>
        ) : (
          <p className="small muted">
            No grade recorded yet. The verdict appears here after{" "}
            <code>audit-grade</code> runs, and the evaluation gate reads the same number.
          </p>
        )}
        <p className="small">
          <Link href="/report">See how the models scored on the same pack →</Link>
        </p>
      </Panel>
    </div>
  );
}
