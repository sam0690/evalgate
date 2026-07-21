# Phase 3 — Cost/latency logging + rolling drift detection

**Deliverable (from the PRD):** every run logged; drift vs a rolling baseline
flagged; an intentional regression caught. All three verified.

## What exists after this phase

```
evalgate/store.py    SQLite history, per-model pricing, aggregates, drift math
evalgate report      trends vs last run + rolling baseline, without re-running
DRIFT warnings       printed after every `evalgate run` that exceeds threshold
results_db + drift:  new config keys (see examples/evalgate_rag.yaml)
```

## How it works

1. **Every `evalgate run` is recorded** — a `runs` row (timestamp, git SHA,
   config hash) plus one `results` row per case (score, pass/fail, latency,
   tokens, cost, output). SQLite file, no server, ships with Python.
2. **Cost** comes from the target's optional `usage` report
   (`{"input_tokens": N, "output_tokens": N}` in the HTTP response — the RAG
   target sends it, the toy target doesn't) priced against `target.model`.
   No usage → cost shows `-`. Nothing breaks.
3. **Rolling baseline** = mean of the last `drift.window` (default 10) runs'
   aggregates: p50/p95 latency, total cost, pass rate.
4. **Drift flag** when the current run exceeds baseline by more than
   `drift.threshold_pct` (default 25%). Flags print after the run report and
   in `evalgate report`.

## The demo that proves it (reproduced in this repo)

```
3 normal runs        → baseline: p50 12ms, p95 63ms
EVALGATE_DEMO_SLOW_MS=400 python examples/toy_target.py   # "someone shipped a slow change"
1 more run           → DRIFT  p95 latency +674% vs baseline (489ms vs 63ms, n=3 runs)
```

All 4 cases still PASS — quality didn't regress, only speed did. That's the
whole point of pillar 2: this class of regression is invisible to
correctness tests.

## Decisions made (and why)

- **Drift warns but doesn't close the gate by default** (`drift.gate: false`).
  CI runner latency is noisy; a hard gate on p95 would false-positive weekly.
  Cost (token-based) is deterministic — teams that want gating opt in.
- **Flat %-threshold, not z-score.** With a 10-run window, a rolling stddev
  is too noisy to be meaningful. Marked as the upgrade path in `store.py` if
  false positives bite. (PRD's own risk table suggests exactly this order.)
- **Baseline = mean of per-run aggregates**, not pooled per-case rows —
  a run is the unit that CI compares, and it keeps the math one `statistics.mean`.
- **Raw output truncated to 2KB in the DB** — enough to debug a failure,
  doesn't balloon the file.
- **p95 via sorted-index, stdlib only.** With 4–40 cases, interpolation
  precision is fake precision.

## New concepts (also in CONCEPTS.md)

- **p50/p95** — the median and the 95th-percentile latency. p95 is what your
  slowest-but-real users feel; averages hide it.
- **Rolling baseline** — "normal" defined by the recent past, so slow
  gradual creep still gets caught when it crosses the threshold vs the
  window mean.
- **Drift** — a metric moving without anyone deciding it should. The change
  that caused it usually looked unrelated.

## Try it

```bash
evalgate run --config examples/evalgate_rag.yaml    # records history + flags drift
evalgate report --config examples/evalgate_rag.yaml # trends, no re-run, no API calls
sqlite3 evalgate.db 'SELECT * FROM runs'            # it's just SQLite — poke at it
```
