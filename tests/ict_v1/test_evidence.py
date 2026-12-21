"""Catalogue integrity, mechanical rule links and preregistered configuration."""

import ast
import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from niftydesk.domain import Settings
from niftydesk.ict_v1 import __version__
from niftydesk.ict_v1.config import FREEZE_HASH, V1, Rules, config_hash, default_settings
from niftydesk.ict_v1.engine import MACHINES, Engine
from niftydesk.ict_v1.examples import EXAMPLES

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "ict_v1"


def test_catalogue():
    cat = json.loads((DOCS / "catalogue.json").read_text(encoding="utf8"))
    assert cat["version"] == __version__
    rows = cat["rules"]
    ids = {r["id"] for r in rows}
    assert len(ids) == len(rows) == 258
    states = {r["id"]: r["status"] for r in rows}
    sources = [r for r in rows if isinstance(r["episode"], int)]
    assert len(sources) == 231
    assert {r["episode"] for r in sources} == set(range(1, 21))
    active = {"implemented", "adapted"}
    assert set(states.values()) == active | {"deferred", "guidance", "context", "disabled"}
    nodes = {}
    for row in rows:
        assert all(row[k] for k in ("locator", "meaning", "observable", "inputs", "earliest", "test"))
        if row["source"] in {"engineering", "india_hypothesis"}:
            assert set(row["locator"].split()) <= ids
            assert row["status"] == "implemented"
        else:
            assert row["source"] in {"instructor_via_notes", "note_taker", "single_example"}
            assert row["id"].startswith(f"E{row['episode']:02d}.")
            assert row["frames"] and all(
                re.fullmatch(r"\d\d:\d\d:\d\d", s) for s in row["frames"].values()
            )
        file, node = row["test"].split("::")
        if file not in nodes:
            tree = ast.parse((ROOT / file).read_text(encoding="utf8"))
            nodes[file] = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        assert node in nodes[file], row["id"]
        assert (row["status"] in active) == (node != "test_catalogue")
    for name, cls in MACHINES.items():
        assert all(states[i] in active for i in cls.evidence)
        h, d = EXAMPLES[name]()
        for e in Engine(name).run(d, h):
            assert e.evidence and all(states[k] in active for k in e.evidence)
    assert states["E04.no_gap"] == states["E04.no_shift"] == "implemented"
    assert states["E15.reclaim"] == "adapted" and states["E20.pair"] == "disabled"


def test_config():
    assert FREEZE_HASH == "e5da539086fb50fb1a93f485a514bb010c5ca065f8ad9773723e13e22f76f0c2"
    text = (DOCS / "PROTOCOL.md").read_text(encoding="utf8")
    assert FREEZE_HASH in text and V1.version == __version__
    assert set(V1.series) == set(EXAMPLES) == set(MACHINES)
    hashes = set()
    for name in V1.series:
        cfg = default_settings()
        base = config_hash(name, cfg)
        assert base in text
        assert base != config_hash(name, Settings(slippage_ticks=2))
        assert base != config_hash(name, cfg, "common")
        assert base == config_hash(name, Settings())
        hashes.add(base)
    assert len(hashes) == 4
    for change in (
        {"energy_lookback": 0},
        {"ladder": [1, 2, 3, 4, 5]},
        {"version": "2.0.0"},
        {"settings": {"max_lots": 0}},
        {"live": True},
        {"settings": {}},
    ):
        with pytest.raises(ValidationError):
            Rules.model_validate_json(json.dumps({**V1.model_dump(), **change}))
    with pytest.raises(ValueError):
        Engine("breakout")
    with pytest.raises(ValueError):
        Engine("raid", exits="magic")
