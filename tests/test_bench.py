import random

from gemloop.bench.agents import ScriptedAgent
from gemloop.bench.defects import DropWater, MaintenanceOff
from gemloop.bench.score import Scorer
from gemloop.bench.suite import Case
from gemloop.model import ModelView
from gemloop.workspace import Workspace


def run_case(base, injector, reference):
    corrupted, defect = injector.inject(base, random.Random(1))
    case = Case("t", "textbook", "iJO1366", defect, ModelView(base).objective(), {"ANNOT:genes": "MODERATE"}, "")
    ws = Workspace()
    ws.add(corrupted.copy(), "model")
    ws.references["iJO1366"] = reference
    run = ScriptedAgent().run(ws, "iJO1366", set(case.base_issues))
    return Scorer().score(case, corrupted, ws.session("model").head.model, run.edits)


def test_scripted_agent_restores_maintenance(textbook, ijo):
    result = run_case(textbook, MaintenanceOff(), ijo)
    assert result["detected"] and result["resolved"]


def test_drop_water_is_detected(textbook, ijo):
    result = run_case(textbook, DropWater(), ijo)
    assert result["detected"]
