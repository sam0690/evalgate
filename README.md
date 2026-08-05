# Evalgate

[![CI](https://github.com/sam0690/evalgate/actions/workflows/ci.yml/badge.svg)](https://github.com/sam0690/evalgate/actions/workflows/ci.yml)

CI gate for LLM-powered apps. Runs regression, cost/latency drift, and
prompt-injection checks against your pipeline on every change, and exits
non-zero when a threshold is breached — like pytest, but for the failure
modes unique to LLM systems.

## The problem

Teams change prompts, swap models, and modify retrieval logic constantly, with
no systematic signal for whether things got better or worse:

- **Silent regressions** — a prompt tweak fixes one case, breaks three others.
- **Cost/latency creep** — a change quietly doubles token usage; nobody tracks it.
- **Security drift** — a system-prompt edit weakens jailbreak resistance, unchecked.
- **Manual eyeballing** — "looked fine in the playground" is the industry default.

## The 3 pillars

| Pillar | Question it answers | Status |
|---|---|---|
| Golden-set regression | Do known-good cases still score above threshold? | ✅ Phase 1 (exact/regex/semantic) + judge (Phase 2) |
| Cost & latency drift | Did this change move p95 latency or cost vs. the rolling baseline? | ✅ Phase 3 (`evalgate report`, DRIFT flags) |
| Injection robustness | Does a fixed adversarial suite still get refused? | ✅ Phase 4 (`suites.injection`, same gate) |

Plus the hard part: **LLM-as-judge scoring calibrated against hand-labeled
ground truth**, reported with confidence intervals — not a vibes-based grader.
(✅ Phase 2: `method: judge` with majority vote + `evalgate calibrate` with
Wilson CIs. See [the rubric](docs/rubric.md) and [Phase 2 notes](docs/phase-2.md).)

## Quick start

```bash
pip install -e .                    # or .[semantic] for embedding-based scoring
python examples/toy_target.py &     # demo target app
evalgate run --config examples/evalgate.yaml
```

Evalgate treats your app as a black box over HTTP: `POST {"input": ...}` →
`{"output": ...}`. Any language, any stack.

## Docs

- **[Usage guide](docs/USAGE.md) — start here: install to CI gate, step by step**
- [Concepts glossary](docs/CONCEPTS.md) — every term, in plain English
- [Relays](docs/relays.md) — pointing the judge at a cheaper API relay
- [Phase 1 notes](docs/phase-1.md) — golden-set runner
- [Phase 2 notes](docs/phase-2.md) — LLM-as-judge + calibration
- [Phase 3 notes](docs/phase-3.md) — cost/latency drift
- [Phase 4 notes](docs/phase-4.md) — injection robustness
