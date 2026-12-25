from gemloop.checks import CheckOptions, EGCCheck, EGCDetector
from gemloop.checks.egc import DissipationBuilder
from gemloop.model import ModelView


def test_curated_textbook_has_no_egc(textbook):
    assert EGCDetector(textbook).positive_tests() == set()


def test_reversed_atpm_is_found_with_minimal_cycle(atpm_cycle):
    issues = EGCCheck(CheckOptions()).run(atpm_cycle, ModelView(atpm_cycle)).issues
    atp = next(i for i in issues if i.id == "EGC:ATP")
    assert [row["id"] for row in atp.evidence["minimal_cycle"]] == ["ATPM"]


def test_glutamate_dissipation_uses_glutamate_and_ammonium(ijo):
    stoich, _ = DissipationBuilder(ModelView(ijo)).build("GLU")
    ids = {m.id: c for m, c in stoich.items()}
    assert ids["glu__L_c"] == -1 and ids["nh4_c"] == 1 and "glc__D_c" not in ids


def test_demethylmenaquinol_is_consumed(ijo):
    stoich, _ = DissipationBuilder(ModelView(ijo)).build("DMMQL8")
    ids = {m.id: c for m, c in stoich.items()}
    assert ids["2dmmql8_c"] == -1 and ids["2dmmq8_c"] == 1


def test_ijo1366_cycles_are_masked_by_disabled_reactions(ijo):
    issues = EGCCheck(CheckOptions()).run(ijo, ModelView(ijo)).issues
    masked = {i.id for i in issues}
    assert "EGC-MASKED:ATP" in masked and not any(i.startswith("EGC:") for i in masked)
    atp = next(i for i in issues if i.id == "EGC-MASKED:ATP")
    assert "SPODM" in atp.evidence["disabled_reactions_in_cycle"]
