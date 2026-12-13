"""Workflow stage gate: a run moves forward one stage at a time and only with
that stage's evidence. Skipping a stage (for example scheduling a post before
Compliance PASS and Scott's approval) is refused."""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
WF_PATH = os.path.join(os.path.dirname(HERE), "workflows", "workflows.json")


def load_workflows() -> dict:
    with open(WF_PATH, encoding="utf-8") as f:
        return json.load(f)["workflows"]


def _need_ok(need: str, evidence: dict) -> bool:
    if "=" in need:
        k, allowed = need.split("=", 1)
        return str(evidence.get(k, "")).upper() in {a.upper() for a in allowed.split("|")}
    return bool(str(evidence.get(need, "")).strip())


class WorkflowRun:
    def __init__(self, workflow: str, run_id: str):
        self.wf = load_workflows()[workflow]
        self.name = workflow
        self.run_id = run_id
        self.done: list[dict] = []

    @property
    def next_stage(self) -> str | None:
        stages = self.wf["stages"]
        return stages[len(self.done)]["id"] if len(self.done) < len(stages) else None

    def advance(self, stage: str, evidence: dict) -> tuple[bool, list[str]]:
        exp = self.next_stage
        if stage != exp:
            return False, [f"OUT_OF_ORDER: next stage is '{exp}', not '{stage}'"]
        spec = self.wf["stages"][len(self.done)]
        missing = [n for n in spec["needs"] if not _need_ok(n, evidence)]
        if missing:
            return False, [f"MISSING_EVIDENCE: {stage} needs {missing}"]
        self.done.append({"stage": stage, "evidence": evidence})
        return True, []
