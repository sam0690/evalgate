# Phase 1 — Runner + exact/regex/semantic scoring

**Deliverable (from the PRD):** `evalgate run` produces pass/fail on a toy pipeline.

## What exists after this phase

```
evalgate/cli.py        the whole engine (~130 lines): config, scorers, runner, report
examples/toy_target.py fake "LLM app" — stdlib HTTP server, canned FAQ answers
examples/evalgate.yaml points evalgate at the target + suite file
examples/golden.yaml   4 golden cases, one per scoring style
test_evalgate.py       self-check: scorer units + full end-to-end run
```

## How a run flows

1. `evalgate run --config examples/evalgate.yaml`
2. Loads config → gets target URL + path to golden set.
3. For each case: POST `{"input": ...}` to the target, clock the wall time.
4. Score the returned `output` with the case's method (exact/regex/semantic).
5. Print PASS/FAIL per case + latency, then `N/M passed`.
6. Exit 0 if all passed, 1 otherwise ← this is the CI-gate mechanism.

## Decisions made (and why)

- **One file for the engine.** Splitting into runner.py/scorers.py/config.py at
  130 lines is ceremony. We split when a file earns it (judge lands in Phase 2).
- **Stdlib HTTP (`urllib`), synchronous.** The PRD says "Python (async)", but with
  ~40 sequential cases there's nothing to parallelize yet. Async is a Phase 3+
  upgrade if suite runtime actually hurts. Marked in code with a `ponytail:` note? No —
  it's a one-line swap later, not a debt.
- **No SQLite yet.** Phase 1's deliverable is pass/fail *now*; history only
  matters when drift tracking (Phase 3) needs something to compare against.
- **`sentence-transformers` is an optional extra** (`pip install evalgate[semantic]`)
  because it drags in PyTorch (~2 GB). Exact/regex users shouldn't pay that.
- **Toy target has no LLM.** A deterministic FAQ bot exercises 100% of the runner
  and scorer code without an API key. The PRD's "toy RAG chatbot" prerequisite
  becomes genuinely needed in Phase 2, when judge scoring needs real LLM output
  to grade.

## Try it

```bash
python examples/toy_target.py &          # terminal 1: the "app"
evalgate run --config examples/evalgate.yaml   # terminal 2: the gate
echo $?                                  # 0 = gate open, 1 = gate closed
python test_evalgate.py                  # self-check, no server needed
```

Break something to see the gate close: edit a `FAQ` answer in `toy_target.py`
and re-run — the exact-match case fails and exit code flips to 1. That is the
entire product in miniature.
