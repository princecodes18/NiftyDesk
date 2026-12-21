"""Illustrative hand-built bars, never included in the performance comparison.

Small OHLC numbers in the examples are offsets from 23,900. Dates and option
metadata are invented for the exercises, not claims about the exchange.
"""

from __future__ import annotations

import numpy as np

from ..domain import Contract, Day, blank

BASE = 23900
TODAY = "2026-04-02"
PAST = ("2026-03-30", "2026-03-31", "2026-04-01")


def paint(day: Day, start: int, *values: tuple[float, float, float, float]) -> None:
    day.index[start : start + len(values), :4] = BASE + np.asarray(values, dtype=float)


def history(bullish: bool = False) -> list[Day]:
    days = []
    for i, date in enumerate(PAST):
        day = Day(date, close=375)
        day.index[: day.close, :4] = BASE + np.array([100, 101, 99, 100])
        paint(day, 0, (100, 115, 79 if bullish and i == 1 else 85, 100))
        days.append(day)
    return days


def contracts(day: Day, entry: int, exit_: int) -> None:
    for kind in ("CE", "PE"):
        contract = Contract(kind, "2026-04-07", 24000, 65, 0.05, "W")
        tape = blank()
        tape[: day.close] = (99, 100, 98, 99, 650, 13000)
        tape[entry:exit_] = (100, 104, 99, 103, 650, 13000)
        tape[exit_ : day.close] = (105, 106, 104, 105, 650, 13000)
        day.add(contract, tape)


def reversal(*, bullish: bool = False) -> tuple[list[Day], Day]:
    """Synthetic E4 S14–15 style return, or its E6 bullish counterpart."""
    day = Day(TODAY, close=100)
    paint(day, 0, *([(109, 111, 108, 110)] * 14))
    paint(
        day,
        14,
        (110, 112, 104, 111),  # short-term low
        (111, 113, 109, 112),  # confirms the low
        (112, 117, 111, 116),  # prior high 115 taken
        (116, 116, 102, 103),  # close through 104
        (103, 106, 100, 101),  # confirms [106,111]
        (101, 108, 100, 107),  # later return, decision at minute 20
        (107, 109, 101, 102),
        (102, 103, 99, 100),
        (100, 101, 84, 86),
    )  # goal at 85, exit at minute 23
    paint(day, 23, *([(86, 87, 85, 86)] * (day.close - 23)))
    if bullish:
        day.index[: day.close, :4] = 2 * (BASE + 100) - day.index[: day.close, [0, 2, 1, 3]]
    contracts(day, 20, 23)
    return history(), day


def opening() -> tuple[list[Day], Day]:
    previous = history(bullish=True)
    paint(previous[-1], 370, (114, 115, 114, 115), (115, 115, 110, 111), (111, 112, 108, 109))
    day = Day(TODAY, close=100)
    paint(day, 0, *([(98, 101, 97, 99)] * day.close))
    paint(day, 3, (99, 104, 98, 100))
    paint(
        day,
        6,
        (98, 100, 97, 98),
        (98, 103, 94, 102),
        (102, 106, 101, 102),  # break & gap
        (102, 103, 99, 100),  # a touch before the sweep
        (100, 101, 92, 96),  # later undercut
        (97, 102, 96, 101),  # new bar back through the gap
        (101, 108, 99, 106),
        (106, 113, 105, 112),
    )
    contracts(day, 12, 14)
    return previous, day


def afternoon() -> tuple[list[Day], Day]:
    day = Day(TODAY, close=375)
    paint(day, 0, *([(102, 105, 101, 104)] * day.close))
    paint(day, 0, (95, 105, 94, 103))
    paint(day, 230, (104, 112, 103, 105))
    paint(day, 247, (102, 103, 98, 100))  # first qualifying 5m swing low
    paint(day, 255, (104, 105, 96, 97), (97, 106, 97, 105), (105, 113, 104, 112))
    contracts(day, 256, 258)
    return history(bullish=True), day


def ladder() -> tuple[list[Day], Day]:
    """A 5m raid and shift whose 5m triplet overlaps. The 4m gap is intact."""
    day = Day(TODAY, close=100)
    paint(day, 0, *([(109, 111, 108, 110)] * day.close))
    paint(day, 32, (110, 112, 104, 111))
    paint(
        day,
        40,
        (111, 113, 111, 112),
        (112, 115, 112, 114),
        (114, 117, 113, 116),
        (116, 116, 112, 115),
        (115, 116, 107, 108),
        (108, 110, 106, 107),
        (107, 109, 105, 106),
        (106, 108, 105, 107),
        (107, 108, 106, 107),
        (107, 108, 105, 107),
        (107, 108, 103, 104),
        (104, 105, 101, 102),
        (102, 103, 101, 102),
        (102, 103, 101, 102),
        (102, 103, 101, 102),
        (102, 109, 101, 108),
        (108, 109, 95, 96),
        (96, 98, 84, 86),
    )
    contracts(day, 56, 58)
    return history(), day


EXAMPLES = {"raid": reversal, "raid_ladder": ladder, "pm_sweep": afternoon, "open_reclaim": opening}
