"""Immutable, versioned choices. Risk settings can be supplied by an offline caller."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from ..domain import Settings
from . import __version__

Strategy = Literal["raid", "raid_ladder", "pm_sweep", "open_reclaim"]
ExitPolicy = Literal["native", "common"]


def digest(value: object) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


class Rules(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    version: Literal["1.0.0"]
    scope: Literal["ICT 2022 E01-E20"]
    clock: Literal["Asia/Kolkata"]
    instrument: Literal["NIFTY 50"]
    prior_sessions: Literal[3]
    higher_minutes: Literal[15]
    entry_buffer: Literal[15]
    energy_lookback: Literal[5]
    shift_minutes: Literal[30]
    return_minutes: Literal[30]
    cooldown_minutes: Literal[5]
    ladder: tuple[Literal[5], Literal[4], Literal[3], Literal[2], Literal[1]]
    pm_start: Literal[240]
    opening_minutes: Literal[60]
    sweep_minutes: Literal[10]
    reclaim_minutes: Literal[5]
    entry_quote_seconds: Literal[5]
    series: tuple[Literal["raid"], Literal["raid_ladder"], Literal["pm_sweep"], Literal["open_reclaim"]]
    reference: tuple[Literal["momentum"], Literal["ranked"], Literal["cash"]]
    exits: tuple[Literal["native"], Literal["common"]]
    slippage_multipliers: tuple[Literal[1], Literal[2]]
    demo_start: Literal["2024-12-01"]
    demo_end: Literal["2026-11-30"]
    test_start: Literal["2025-12-01"]
    holdout_start: Literal["2026-09-01"]
    settings: Settings

    @model_validator(mode="after")
    def check_version(self):
        if self.version != __version__ or self.settings.model_fields_set != set(Settings.model_fields):
            raise ValueError(
                "V1 needs a complete frozen risk profile and the matching package version."
            )
        return self


# Keep the baseline settings inside the canonical serialization. Always hand out copies.
_FILE = Path(__file__).with_name("v1.json").read_bytes()
V1 = Rules.model_validate_json(_FILE)
_MANIFEST = V1.model_dump(mode="json")
FREEZE_HASH = digest(_MANIFEST)


def default_settings() -> Settings:
    return Settings.model_validate(_MANIFEST["settings"])


def config_hash(strategy: Strategy, settings: Settings, exits: ExitPolicy = "native") -> str:
    if strategy not in V1.series or exits not in V1.exits:
        raise ValueError("Unknown ICT V1 setup or exit policy.")
    return digest(
        {
            "v1": FREEZE_HASH,
            "strategy": strategy,
            "settings": settings.model_dump(mode="json"),
            "exits": exits,
        }
    )
