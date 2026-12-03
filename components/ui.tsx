import type { ReactNode } from "react";

export function Panel({
  index,
  title,
  meta,
  children,
  footer,
}: {
  index: string;
  title: string;
  meta?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <section className="panel" aria-label={title}>
      <div className="panel-head">
        <h2 className="section-title">
          <span className="idx">{index}</span>
          {title}
        </h2>
        {meta ? <span className="muted">{meta}</span> : null}
      </div>
      {children}
      {footer ? <div className="panel-foot">{footer}</div> : null}
    </section>
  );
}

export function Signal({
  tone,
  children,
}: {
  tone: "ok" | "warn" | "crit" | "idle";
  children: ReactNode;
}) {
  return (
    <span className="signal" data-tone={tone}>
      <span className="dot" data-tone={tone} aria-hidden="true" />
      {children}
    </span>
  );
}

export function Pill({
  tone = "idle",
  children,
}: {
  tone?: "ok" | "warn" | "crit" | "idle";
  children: ReactNode;
}) {
  return (
    <span className="pill" data-tone={tone}>
      {children}
    </span>
  );
}

export function SkeletonBoard({ rows = 6 }: { rows?: number }) {
  return (
    <main className="wrap" aria-busy="true" aria-label="Loading run bundle">
      <div style={{ padding: "34px 0 26px", borderBottom: "1px solid var(--ink)" }}>
        <div className="skeleton" style={{ width: 180, height: 11 }} />
        <div className="skeleton" style={{ width: "min(560px, 80%)", height: 40, marginTop: 18 }} />
        <div className="skeleton" style={{ width: "min(420px, 70%)", height: 12, marginTop: 14 }} />
        <div className="skeleton" style={{ width: 190, height: 36, marginTop: 22 }} />
      </div>
      <div className="metrics" aria-hidden="true">
        {Array.from({ length: 5 }).map((_, i) => (
          <div className="metric" key={i}>
            <div className="skeleton" style={{ width: 90, height: 9 }} />
            <div className="skeleton" style={{ width: 110, height: 30, marginTop: 14 }} />
            <div className="skeleton" style={{ width: 80, height: 9, marginTop: 10 }} />
          </div>
        ))}
      </div>
      <div style={{ display: "grid", gap: 18, marginTop: 24 }}>
        {Array.from({ length: rows }).map((_, i) => (
          <div className="skeleton" key={i} style={{ height: 46 }} />
        ))}
      </div>
      <p className="small muted" style={{ marginTop: 18 }}>
        Loading run bundle…
      </p>
    </main>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <main className="wrap">
      <div className="state" role="alert" style={{ marginTop: 48 }}>
        <p className="mark">BUNDLE READ FAILED</p>
        <h2>The run board could not load its data</h2>
        <p>
          {message}. The board reads <code>public/data/run.json</code>; if the file is missing,
          rebuild the bundle with <code>python3 -m worker.cli build</code>.
        </p>
        <div className="actions">
          <button type="button" className="btn btn-primary" onClick={onRetry}>
            Retry read
          </button>
        </div>
      </div>
    </main>
  );
}

export function EmptyState({
  title,
  body,
  action,
}: {
  title: string;
  body: string;
  action?: ReactNode;
}) {
  return (
    <div className="state" style={{ border: 0 }}>
      <p className="mark">NO MATCH</p>
      <h2>{title}</h2>
      <p>{body}</p>
      {action ? <div className="actions">{action}</div> : null}
    </div>
  );
}

export function ValueWithUnit({ value, unit }: { value: string; unit?: string }) {
  return (
    <span className="num">
      {value}
      {unit ? <span className="unit">{unit}</span> : null}
    </span>
  );
}
