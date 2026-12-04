# Decisions

## Pairing metadata describes the shipped bundle, not the generator
`pair_role` is published only for tasks whose partner also survived admission. `worker/cli.py`
marks abstention bases as bases, reconciles every record against the surviving pair list, and
derives `run.pairs` from that list. Reason: the explorer claimed "unpaired" for 27 abstention items
that had twins and "paired" for 23 composite bases whose twin was rejected.

## Eval shipping gate
A run ships only if image accuracy ≥ 0.70 and the text-only baseline ≤ 0.20
(`worker/eval/run.py`, `shipping_gate`, exit 1 when blocked, recorded at
`run.eval.shipping_gate`). Calibrated on run-07 gemma (0.774 / 0.028); change the constants only
with a run that justifies the new floor.

## Never build while `next dev` holds `.next`
Kill the pid listening on :3000, `rm -rf .next`, then `npx next build`. Otherwise the build fails
with ENOMEM or "no direct app page entry found". `experimental.cpus: 2` in `next.config.mjs`
keeps the build inside the container's memory cap.
