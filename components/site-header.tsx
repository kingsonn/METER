"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useRun } from "@/lib/use-run";

const TABS = [
  { href: "/", label: "Health board" },
  { href: "/tasks", label: "Task explorer" },
  { href: "/report", label: "Run report" },
  { href: "/audit", label: "Blind audit" },
];

export function SiteHeader() {
  const pathname = usePathname();
  const run = useRun();
  const runLabel = run.status === "ready" ? run.data.run.label : null;
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <Link href="/" className="brand">
          <span className="brand-mark">METER</span>
          <span className="brand-sub">task factory</span>
        </Link>
        <nav className="tabs" aria-label="Sections">
          {TABS.map((t) => {
            const active = t.href === "/" ? pathname === "/" : pathname.startsWith(t.href);
            return (
              <Link
                key={t.href}
                href={t.href}
                className="tab"
                data-active={active ? "true" : "false"}
                aria-current={active ? "page" : undefined}
              >
                {t.label}
              </Link>
            );
          })}
        </nav>
        <div className="topbar-meta">
          <span className="signal" data-tone="ok">
            <span className="dot" data-tone="ok" aria-hidden="true" />
            oracle online
          </span>
          <span>{runLabel ?? "—"}</span>
          <span className="muted">v0.1</span>
        </div>
      </div>
    </header>
  );
}
