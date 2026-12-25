import warnings

import pytest

from gemloop.model import ModelLoader

warnings.filterwarnings("ignore")
_CACHE = {}


def _load(name):
    if name not in _CACHE:
        _CACHE[name] = ModelLoader.load(name)
    return _CACHE[name].copy()


@pytest.fixture
def textbook():
    return _load("textbook")


@pytest.fixture
def ijo():
    return _load("iJO1366")


@pytest.fixture
def atpm_cycle(textbook):
    """textbook with ATPM able to run backwards: the simplest energy-generating cycle."""
    textbook.reactions.ATPM.bounds = (-1000.0, 1000.0)
    return textbook
