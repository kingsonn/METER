export type Check = {
  gate: string;
  name: string;
  passed: boolean;
  detail: string;
};

export type Task = {
  id: string;
  archetype: string;
  capability: string;
  difficulty: "easy" | "medium" | "hard";
  question: string;
  answer: string;
  answer_type: "number" | "label" | "abstain";
  tolerance: number | null;
  image: string;
  pair_id: string | null;
  pair_role: "base" | "twin" | null;
  provenance: {
    constructed: string;
    oracle: string | null;
    delta: number | null;
    agrees: boolean;
  };
  checks: Check[];
  registry: {
    elements: number;
    labels: number;
    min_glyph_px: number;
    min_contrast: number;
  };
  status: "admitted" | "rejected";
};

export type Gate = {
  id: string;
  name: string;
  rejected: number;
  detail: string;
};

export type Reject = {
  task_id: string;
  archetype: string;
  gate: string;
  detail: string;
};

export type Bucket = {
  name: string;
  n: number;
  correct: number;
  accuracy: number;
  ci_low: number;
  ci_high: number;
};

export type Failure = {
  task_id: string;
  archetype: string;
  capability: string;
  difficulty: string;
  question: string;
  expected: string;
  given: string | null;
  raw: string;
  image: string;
  why: string;
};

export type MatrixCell = {
  capability: string;
  difficulty: string;
  n: number;
  correct: number;
  accuracy: number;
  ci_low: number;
  ci_high: number;
};

export type Interval = {
  accuracy: number;
  ci_low: number;
  ci_high: number;
};

export type ModelAnswer = {
  given: string | null;
  correct: boolean;
  parse_failure: boolean;
  transport_failure: boolean;
};

export type ModelResult = {
  model: string;
  label: string;
  provider: string;
  mode: "image" | "text-only";
  n: number;
  attempted: number;
  correct: number;
  transport_failures: number;
  accuracy: number;
  ci_low: number;
  ci_high: number;
  parse_failures: number;
  median_latency_ms: number | null;
  abstain: { n: number; correct: number };
  false_abstain: number;
  answerable_n: number;
  by_capability: Bucket[];
  by_difficulty: Bucket[];
  by_archetype: Bucket[];
  matrix: MatrixCell[];
  failures: Failure[];
  answers?: Record<string, ModelAnswer>;
  pairs?: {
    n: number;
    both_correct: number;
    same_answer: number;
    flipped: number;
    flip_rate: number | null;
    both_correct_rate: number | null;
    invariance_rate: number | null;
  };
};

export type RunBundle = {
  run: {
    id: string;
    label: string;
    created_at: string;
    seed: number;
    specs: number;
    candidates: number;
    admitted: number;
    yield: number;
    oracle_agreement: number;
    pairs: number;
    abstain_items: number;
    image_size: [number, number];
    fault: {
      mutations: number;
      detected: number;
      detection_rate: number;
      clean_checks: number;
      clean_agreement: number;
      by_kind: { kind: string; n: number; detected: number; rate: number }[];
      misses: unknown[];
    };
    eval: {
      evaluated_at: string;
      prompt_version: string;
      sample_n: number;
      models: ModelResult[];
      limits: string[];
      baseline_note?: string;
    } | null;
    baseline: (ModelResult & { failures?: Failure[] }) | null;
  };
  gates: Gate[];
  rejects: { gate: string; count: number; examples: Reject[] }[];
  facets: {
    archetypes: { name: string; n: number }[];
    difficulties: { name: string; n: number }[];
    capabilities: { name: string; n: number }[];
  };
  tasks: Task[];
  pairs: { base: string; twin: string; archetype: string }[];
  rejected: Reject[];
};
