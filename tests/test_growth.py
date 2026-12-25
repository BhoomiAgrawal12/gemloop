from gemloop.assess import Assessor
from gemloop.checks import CheckOptions


def ids(model):
    return Assessor(CheckOptions(fast=True), ("growth",)).assess(model).ids


def test_clean_textbook_growth_is_plausible(textbook):
    assert ids(textbook) == set()


def test_open_medium_flags_high_growth(textbook):
    for r in textbook.exchanges:
        r.lower_bound = -1000
    assert "GROWTH:TOO_HIGH" in ids(textbook)


def test_unenforced_maintenance(textbook):
    textbook.reactions.ATPM.lower_bound = 0
    assert "GROWTH:ATPM_UNCONSTRAINED" in ids(textbook)


def test_no_growth(textbook):
    textbook.remove_reactions([textbook.reactions.GLNS])
    assert "GROWTH:NONE" in ids(textbook)
