import pytest

from gemloop.patches import PatchError, PatchSet, SetBounds, SetMedium


def test_parse_and_apply_from_dicts(textbook):
    log = PatchSet.apply(textbook, [{"op": "set_bounds", "reaction_id": "PGI", "lower_bound": 0, "upper_bound": 1000}])
    assert textbook.reactions.PGI.bounds == (0, 1000)
    assert "PGI" in log[0]


def test_unknown_reaction_is_rejected_with_hint(textbook):
    with pytest.raises(PatchError, match="did you mean"):
        SetBounds(reaction_id="PG", lower_bound=0, upper_bound=1).apply(textbook, {})


def test_inverted_bounds_rejected(textbook):
    with pytest.raises(PatchError):
        SetBounds(reaction_id="PGI", lower_bound=5, upper_bound=1).apply(textbook, {})


def test_set_medium_closes_other_uptakes(textbook):
    SetMedium(uptakes={"EX_glc__D_e": 10, "EX_o2_e": 20}).apply(textbook, {})
    assert textbook.reactions.EX_glc__D_e.lower_bound == -10
    assert textbook.reactions.EX_nh4_e.lower_bound == 0


def test_add_reaction_from_reference(textbook, ijo):
    PatchSet.apply(textbook, [{"op": "add_reaction_from_reference", "reaction_id": "GLUDC", "reference": "ref"}], {"ref": ijo})
    assert "GLUDC" in textbook.reactions
