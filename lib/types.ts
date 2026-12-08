export type Check = {
  gate: string;
  name: string;
  passed: boolean;
  detail: string;
};

export type Hop = { hop: number; kind: string; question: string; answer: string };

export type Task = {
  id: string;
  archetype: string;
  capability: string;
  depth: number;
  split:
    | "in-distribution"
    | "layout-shift"
    | "axis-shift"
    | "annotation-off"
    | "field-conditions";
  scene_id?: string;
  variant: string;
  hops: Hop[] | null;
  program: string | null;
  question: string;
  answer: string;
  answer_type: "number" | "label" | "abstain";
  tolerance: number | null;
  image: string;
  pair_id: string | null;
  pair_role: "base" | "twin" | "ood_clone" | null;
  tier_a: string;
  provenance: {
    constructed: string;
    oracle: string | null;
    delta: number | null;
    agrees: boolean;
    tier_a?: string;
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

export type AbstentionCell = {
  n: number;
  both_correct: number;
  blind_refusal: number;
  false_answer: number;
  both_wrong: number;
  unit_accuracy: number | null;
};

export type Bucket = {
  name: string;
  n: number;
  scenes?: number;
  correct: number;
  accuracy: number;
  ci_low: number;
  ci_high: number;
};

export type Failure = {
  task_id: string;
  archetype: string;
  capability: string;
  depth?: number;
  question: string;
  expected: string;
  given: string | null;
  raw: string;
  image: string;
  why: string;
};

export type MatrixCell = {
  capability: string;
  depth?: number;
  n: number;
  scenes?: number;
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
  pass1?: number;
  maj_correct?: boolean;
  parse_failure: boolean;
  transport_failure: boolean;
};

export type SplitRow = {
  name: string;
  n: number;
  scenes?: number;
  correct: number;
  accuracy: number;
  ci_low: number;
  ci_high: number;
};

export type DirectionalRow = { name: string; safer: number; riskier: number; n: number };

export type ModelResult = {
  model: string;
  label: string;
  provider: string;
  mode: "image" | "text-only";
  n: number;
  attempted: number;
  samples?: number;
  n_scenes?: number;
  ci_method?: string;
  correct: number;
  transport_failures: number;
  accuracy: number;
  pass1?: number;
  maj3_accuracy?: number;
  unstable_items?: number;
  unstable_rate?: number;
  ci_low: number;
  ci_high: number;
  parse_failures: number;
  median_latency_ms: number | null;
  tokens_in?: number;
  tokens_out?: number;
  cost_usd?: number | null;
  skipped?: number;
  base_url?: string;
  tier?: "free" | "metered";
  abstain: {
    n: number;
    correct: number;
    unit_accuracy: number | null;
    refusal_rate: number | null;
    blind_refusal: number;
    false_answer: number;
    by_condition: Record<string, AbstentionCell>;
    note?: string;
  };
  false_abstain: number;
  answerable_n: number;
  by_capability: Bucket[];
  by_archetype: Bucket[];
  by_split?: SplitRow[];
  directional?: {
    n_wrong: number;
    safer: number;
    riskier: number;
    safer_rate: number | null;
    by_archetype: DirectionalRow[];
  };
  matrix: MatrixCell[];
  failures: Failure[];
  answers?: Record<string, ModelAnswer>;
  abstain_quadrant?: {
    n: number;
    both_correct: number;
    false_answer: number;
    blind_refusal: number;
    both_wrong: number;
    unit_accuracy: number | null;
    by_condition: Record<string, AbstentionCell>;
    examples: {
      task_id: string;
      kind: string;
      given_absent: string | null;
      given_restored: string | null;
      expected_absent: string;
      expected_restored?: string | null;
    }[];
    note: string;
  };
  pairs?: {
    n: number;
    scenes?: number;
    ci_method?: string;
    both_correct: number;
    same_answer: number;
    flipped: number;
    flip_rate: number | null;
    flip_ci_low?: number;
    flip_ci_high?: number;
    both_correct_rate: number | null;
    both_correct_ci_low?: number;
    both_correct_ci_high?: number;
    invariance_rate: number | null;
    metrics?: {
      n: number;
      exact_equality: number | null;
      normalised_equality: number | null;
      flip_rate: number | null;
      conditional_flip: number | null;
      prior_capture: number | null;
      base_correct_n: number;
    };
    by_edit?: { edit: string; n: number; flipped: number; flip_rate: number | null }[];
  };
};

export type PackIdentity = {
  id: string;
  version: string;
  seed: number;
  specs: number;
  gate_version: string;
  generator_sha256: string;
  sources: Record<string, string>;
  note: string;
};

export type SceneSummary = {
  n: number;
  items: number;
  per_scene: { min: number; p50: number; p90: number; max: number; mean: number };
  histogram?: { items: number; scenes: number }[];
  note: string;
};

export type RunBundle = {
  schema_version?: number;
  run: {
    id: string;
    label: string;
    created_at: string;
    seed: number;
    pack?: PackIdentity;
    scenes?: SceneSummary;
    specs: number;
    candidates: number;
    images?: number;
    admitted: number;
    yield: number;
    oracle_agreement: number;
    pairs: number;
    abstain_items: number;
    image_size: [number, number];
    tier_a?: {
      agree: number;
      differs: number;
      unreadable: number;
      not_covered: number;
      not_sampled: number;
      compared: number;
      admitted: number;
      coverage: number;
      scope: string;
    };
    duplicates?: {
      n: number;
      threshold: number;
      published_pairs: number;
      sibling_pairs?: number;
      cross_scene_pairs?: number;
      cross_scene_removed?: { scene: string; duplicate_of: string; distance: number; images: string[] }[];
      not_published_pairs: number;
      sample: { a: string; b: string; distance: number }[];
      sample_of: string;
      enforced: boolean;
      note: string;
    };
    holdout?: {
      n_specs: number;
      n_items: number;
      excluded_near_duplicate: number;
      location: string;
      overlap: number;
      max_hamming: number;
    };
    splits?: Record<string, number>;
    rejected_total?: number;
    rejected_published?: number;
    audit?: {
      sheet: string;
      n: number;
      key: string;
      grade?: {
        n_items: number;
        judged: number;
        agreement: number | null;
        human_ceiling: number | null;
        per_judge: Record<string, { n: number; correct: number; accuracy: number | null }>;
        causes: Record<string, number>;
        contested: string[];
        disagreements: {
          id: string;
          archetype: string;
          answer_type: string;
          judge_ok: (boolean | null)[];
          cause: string;
        }[];
        sheet: { name: string; sha256: string };
        graded_at: string;
      };
    } | null;
    calibration?: {
      method: string;
      status: string;
      n_items: number;
      a_identified: boolean;
      note: string;
    };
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
      samples?: number;
      temperature?: number;
      models: ModelResult[];
      baselines?: ModelResult[];
      limits: string[];
      baseline_note?: string;
    } | null;
    baseline: (ModelResult & { failures?: Failure[] }) | null;
  };
  gates: Gate[];
  rejects: { gate: string; count: number; examples: Reject[] }[];
  facets: {
    archetypes: { name: string; n: number }[];
    capabilities: { name: string; n: number }[];
    depths?: { name: string; n: number }[];
    splits?: { name: string; n: number }[];
  };
  tasks: Task[];
  pairs: { base: string; twin: string; archetype: string; edit?: string }[];
  rejected: Reject[];
};
