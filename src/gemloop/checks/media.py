"""Access to the refineGEMs media database (one place for growth checks, fixes and the server)."""

from __future__ import annotations

import logging
import sqlite3
from functools import lru_cache


class MediaLibrary:
    @staticmethod
    def names() -> list[str]:
        from refinegems.classes.medium import PATH_TO_DB

        with sqlite3.connect(PATH_TO_DB) as con:
            return [r[0] for r in con.execute("select name from medium")]

    @staticmethod
    @lru_cache(maxsize=32)
    def _bigg(name: str) -> tuple[tuple[str, float], ...]:
        from refinegems.classes.medium import load_medium_from_db

        logging.getLogger("refinegems").setLevel(logging.ERROR)
        return tuple(load_medium_from_db(name).export_to_cobra(namespace="BiGG").items())

    @classmethod
    def uptakes(cls, name: str, exchanges: frozenset[str] | set[str]) -> dict[str, float]:
        """Medium `name` as {exchange id: max uptake}, restricted to exchanges the model has."""
        return {k: float(v) for k, v in cls._bigg(name) if k in exchanges}
