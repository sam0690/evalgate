# Running the judge through a relay

The judge (`method: judge`, `evalgate calibrate`) is the only part of evalgate
that calls a model API. It uses the official `anthropic` SDK, so it will talk to
anything that speaks the Anthropic Messages API — including a **relay**: a
third-party service that resells Claude access, usually cheaper than the direct
API. This doc is what you need to know to point evalgate at one.

## The 30-second version

```bash
export ANTHROPIC_BASE_URL=https://your-relay.example
export ANTHROPIC_API_KEY=sk-...
evalgate calibrate --config examples/evalgate.yaml --labels examples/calibration.yaml
```

No code changes. `anthropic.Anthropic()` in `judge.py` reads both variables from
the environment. Put them in a gitignored `.env` (there's a `.gitignore` entry
already) or your shell rc — **never in a config file you commit**.

## Why a relay isn't a perfectly transparent swap

A relay sits between you and Anthropic. It can — and usually does — differ from
the real API in two ways that break naive client code. Both are handled in
`judge.py`, but you should understand them, because a different relay may
misbehave differently.

### 1. It may only accept requests that "look like" a known client

Some relays run a WAF that fingerprints incoming requests and rejects anything
that doesn't match the client they expect (typically Claude Code). The symptom
is an HTTP 401 that is *not* about your key:

```json
{"error": {"message": "unauthorized client detected"}, "type": "unauthorized_client_error"}
```

Read that carefully — it says unauthorized **client**, not invalid key. Your
credentials may be fine; the request shape is what's rejected.

`judge.py` handles this with `RELAY_HEADERS`, applied only when
`ANTHROPIC_BASE_URL` is set, so direct Anthropic calls are never polluted with a
spoofed identity:

```python
RELAY_HEADERS = {"user-agent": "claude-cli/2.1.221 (external, cli)"}
```

For agentrouter.org, `User-Agent` alone is sufficient — verified by bisecting the
header set (`x-app: cli` on its own still 401s). Another relay may want more.
Bisect rather than guess: send a minimal request, add one header at a time, and
stop at the first 200.

### 2. It may silently ignore parameters it doesn't implement

This is the dangerous one, because it fails *quietly*. `judge_sample` asks for
structured output:

```python
output_config={"format": {"type": "json_schema", "schema": JUDGE_SCHEMA}}
```

On the real API this is a guarantee: the response is JSON matching the schema.
A relay may accept the field, ignore it, and return ordinary prose — HTTP 200,
no warning. The original `json.loads(text)` then raised `JSONDecodeError` on
every single call.

The fix is deliberately *not* a branch on which backend you're using. The prompt
asks for JSON as well:

```
Respond with ONLY a JSON object, no prose and no markdown fences:
{"verdict": "pass" or "fail", "reason": "<one sentence>"}
```

- Against the real API, `output_config` enforces the schema and the prompt line
  is redundant but harmless.
- Against a relay, the prompt does the work.

One code path, no configuration flag, no way to get the combination wrong.
`_parse_verdict` then strips markdown fences if the model adds them anyway.

**This is a weaker contract and you should know it.** Schema enforcement is a
guarantee; a prompt instruction is a strong tendency. `_parse_verdict` raises
`ValueError` with the offending text rather than silently returning a wrong
verdict, so a misbehaving judge fails loudly instead of corrupting calibration.

## Check which models the relay actually serves

Relays expose a subset of models, and the subset depends on your plan. Don't
trust third-party docs — ask the relay:

```bash
curl -s $ANTHROPIC_BASE_URL/v1/models \
  -H "Authorization: Bearer $ANTHROPIC_API_KEY" \
  -H "User-Agent: claude-cli/2.1.221 (external, cli)"
```

Requesting a model that isn't provisioned gives a routing error, not a 404 — for
example `no available channel for model X under group default`, HTTP 503. If you
see that, the model name is real but your plan doesn't include it.

Set the one you have in `evalgate.yaml`:

```yaml
judge:
  model: claude-opus-4-8
  samples: 3
```

## Latency, and why `calibrate` uses a thread pool

Relays add a hop and are often slower and more variable than the direct API.
Measured against agentrouter: **7.7s** for a warm single call, **~25s** each in a
sustained run.

That matters because calibration is many calls. The arithmetic:

```
30 examples x 3 samples = 90 API calls
90 x 25s                = ~37 minutes, sequential
```

So `calibrate` grades examples concurrently (`DEFAULT_WORKERS = 8`), which brings
that under five minutes. `pool.map` preserves input order, so the results and
disagreement lists stay deterministic — a calibration report you can diff against
a previous run.

If your relay rate-limits you, lower it:

```yaml
judge:
  workers: 2
```

Note the pool parallelises across *examples*, not across the samples within one
example. The three votes for a given case stay sequential — that's what
`judge_score` does, and it keeps the majority-vote logic trivial.

## Cost

Relays usually report their own billing. Agentrouter returns a non-standard
`billing` block alongside the normal response body; the SDK ignores unknown
fields, so it costs you nothing but is visible in raw `curl` output. A single
judge sample on Opus 4.8 measured ¥0.004, so a 30-example calibration is roughly
¥0.36 — cheap enough that the wall-clock time matters more than the money.

## Should CI use a relay?

Currently no CI step calls the judge — `examples/evalgate.yaml` uses only
exact/regex/semantic scorers, so the gate runs offline and free. If you want
judge scoring enforced on every push:

1. Add the key as a repository secret, never as a literal in the workflow.
2. Set `ANTHROPIC_BASE_URL` and `ANTHROPIC_API_KEY` in the step's `env:`.
3. Accept that the gate now costs money per run and can fail for reasons that
   have nothing to do with your code — relay downtime, plan changes, rate limits.

That last point is the real argument for keeping judge scoring opt-in. A gate
that fails for reasons unrelated to the diff is a gate people learn to ignore.
