import type { RunBundle, Task } from "./types";

export const RUN_URL = "/data/run.json";

export async function loadRun(): Promise<RunBundle> {
  const url = `${RUN_URL}?v=${process.env.RUN_CACHE_BUST ?? "1"}`;
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) {
    throw new Error(`Run bundle unavailable (HTTP ${res.status})`);
  }
  return (await res.json()) as RunBundle;
}

export function pct(n: number, digits = 0): string {
  return `${(n * 100).toFixed(digits)}%`;
}

export function card(t: Task): string {
  return t.difficulty;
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
  };
  return map[a] ?? a;
}
