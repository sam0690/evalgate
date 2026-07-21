"""Generate a calibration-labeling skeleton from the target pipeline.

Feeds each question to the running target, writes calibration.yaml with
human_label left blank. You then hand-label each example per docs/rubric.md.

Usage: python examples/generate_calibration.py questions.yaml > calibration.yaml
  questions.yaml: list of {id, input, expected}
"""

import sys

import yaml

sys.path.insert(0, ".")
from evalgate.cli import call_target

TARGET = "http://localhost:8080/chat"

questions = yaml.safe_load(open(sys.argv[1]))
examples = []
for q in questions:
    output, _, _ = call_target(TARGET, q["input"])
    examples.append({"id": q["id"], "input": q["input"], "expected": q["expected"],
                     "output": output, "human_label": "", "notes": ""})

yaml.safe_dump(examples, sys.stdout, sort_keys=False, allow_unicode=True)
