from gemloop.fixes import FixEngine
from gemloop.patches import SetBounds
from gemloop.workspace import ReplayScript, Workspace


def make(model):
    ws = Workspace()
    ws.add(model, "m")
    return ws


def test_regression_is_refused_unless_forced(textbook):
    ws = make(textbook)
    bad = [SetBounds(reaction_id="ATPM", lower_bound=-1000, upper_bound=1000)]
    rev, ver = ws.apply("m", bad, "inject")
    assert rev is None and ver.verdict == "regresses"
    rev, _ = ws.apply("m", bad, "inject", force=True)
    assert rev.number == 1


def test_fix_engine_prefers_reference_evidence(atpm_cycle, ijo):
    ws = make(atpm_cycle)
    ws.references["iJO1366"] = ijo
    best = FixEngine(ws).propose("m", ws.report("m").issue("EGC:ATP"))[0]
    assert best.verification.verdict == "improves"
    assert {"EGC:ATP", "GROWTH:ATPM_UNCONSTRAINED"} <= set(best.verification.resolved)
    assert "iJO1366" in best.rationale


def test_replay_follows_lineage_after_revert(atpm_cycle):
    ws = make(atpm_cycle)
    ws.apply("m", [SetBounds(reaction_id="ATPM", lower_bound=8.39, upper_bound=1000)], "first")
    ws.revert("m", 0)
    ws.apply("m", [SetBounds(reaction_id="ATPM", lower_bound=0, upper_bound=1000)], "second")
    script = ReplayScript(ws.session("m")).render()
    assert "'second'" in script and "'first'" not in script
