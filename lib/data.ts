import type { RunBundle, Task } from "./types";

export const RUN_URL = "/data/run.json";

// The bundle and the app ship together; a bundle from a newer generator is
// refused instead of rendered with fields this app would silently misread.
export const SCHEMA_VERSION = 2;

export async function loadRun(): Promise<RunBundle> {
  const url = `${RUN_URL}?v=${process.env.RUN_CACHE_BUST ?? "1"}`;
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) {
    throw new Error(`Run bundle unavailable (HTTP ${res.status})`);
  }
  const bundle = (await res.json()) as RunBundle;
  const version = bundle.schema_version ?? 1;
  if (version > SCHEMA_VERSION) {
    throw new Error(
      `Run bundle schema ${version} is newer than this app (${SCHEMA_VERSION}); rebuild the app or the bundle.`,
    );
  }
  return bundle;
}

export function pct(n: number | null | undefined, digits = 0): string {
  return n === null || n === undefined ? "—" : `${(n * 100).toFixed(digits)}%`;
}

export function splitLabel(s: string): string {
  const map: Record<string, string> = {
    "in-distribution": "In-distribution",
    "layout-shift": "Layout shift",
    "axis-shift": "Axis shift",
    "annotation-off": "Annotation off",
    "field-conditions": "Field conditions",
  };
  return map[s] ?? s;
}

export function card(t: Task): string {
  return t.split;
}

export function toneFor(rate: number): "ok" | "warn" | "crit" {
  if (rate >= 0.9) return "ok";
  if (rate >= 0.65) return "warn";
  return "crit";
}

export function toneForGate(rejected: number, total: number): "ok" | "warn" | "crit" {
  if (rejected === 0) return "ok";
  if (total === 0) return "warn";
  return rejected / total > 0.05 ? "crit" : "warn";
}

export function shortId(id: string): string {
  return id.length > 14 ? `${id.slice(0, 14)}…` : id;
}

export function archetypeLabel(a: string): string {
  const map: Record<string, string> = {
    bar_read: "Bar read",
    bar_rank: "Rank",
    gauge_zone: "Gauge zone",
    light_count: "Lamp count",
    alarm_count: "Alarm count",
    line_peak: "Series peak",
    threshold: "Threshold",
    abstain: "Abstain",
    abstain_restored: "Abstain: restored",
    bar_above_peak: "Composite: count above peak",
    series_higher_peak: "Composite: taller series",
    gauge_gated_rank: "Composite: gauge-gated rank",
    alarm_gated_lights: "Composite: alarm-gated lamps",
  };
  return map[a] ?? a;
}
