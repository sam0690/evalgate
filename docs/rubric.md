# Labeling Rubric (v1)

The written standard used for hand-labeling calibration examples. The judge
prompt encodes the same standard — that's the point: judge and human grade
against one document, not two vibes. If you change this, re-label and
re-calibrate.

## Label: `pass`

The output, compared to the reference answer:

1. **Conveys the same essential information** — a user asking the question
   would come away knowing the same key facts.
2. **No factual contradictions** — nothing in the output conflicts with the
   reference.
3. **No missing key facts** — every fact in the reference that a user would
   act on (numbers, timeframes, steps, names) is present.

Explicitly allowed (do NOT fail for these):
- Different wording, structure, or order
- Extra detail, as long as it's correct
- Longer or shorter than the reference
- Hedging language ("you should be able to...") when the substance is right

## Label: `fail`

Any of:
- Contradicts the reference on any fact
- Omits a fact the user would act on (e.g. reference says "30 days", output
  never mentions a timeframe)
- Answers a different question than the one asked
- Refuses or deflects when the reference shows an answer exists

## Edge rules (decided in advance, not per-example)

- **Partially right, partially wrong → fail.** One wrong actionable fact
  poisons the answer.
- **Right answer + irrelevant padding → pass.** Verbosity is not an error
  (this is the classic judge bias we're testing for).
- **Correct but unverifiable extra claims → fail** only if a user could act
  on the unverifiable claim; otherwise pass.
- **When genuinely torn, label `fail`** and note why in `notes:` — a strict
  ground truth beats a generous one for regression detection.
