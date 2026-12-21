"""Read older mixed-product saves as options-only views without rewriting the originals."""

from __future__ import annotations

from .domain import KINDS


def settings(data):
    return {k: v for k, v in data.items() if k not in ("future_stop_pct", "margin_pct")}


def contract(data):
    return {k: v for k, v in data.items() if k != "margin"}


def notes(items):
    result = []
    for note in items:
        if note.startswith("Dhan sync") and "Futures" in note:
            if "Options" not in note:
                continue
            note = note.replace("Futures,Options", "Options").replace("Options,Futures", "Options")
        if "futures" in note.lower() or "FUT" in note:
            continue
        # A complete v2 options sync covered the same chain as v3.
        if note.startswith("Dhan sync v2 • Options •"):
            note = note.replace("Dhan sync v2", "Dhan sync v3", 1)
        result.append(note.replace("Dhan derivatives skipped", "Dhan options skipped"))
    return result


def coverage(row):
    for key in ("bars", "priced"):
        if key in row:
            row[key] = {k: row[key].get(k, 0) for k in KINDS}
    row["notes"] = notes(row.get("notes", []))
    return row


def report(data):
    """Project a just-decoded report. Keep its original options results and calendar."""
    data.setdefault("strategy", "ranked")
    # Backtests saved before gap modes always suspended the affected simulation.
    data.setdefault("mode", "strict")
    data["settings"] = settings(data["settings"])
    data["accounts"] = {"Options": data["accounts"]["Options"]}
    for fold in data["folds"]:
        fold["samples"] = {"Options": fold["samples"]["Options"]}
    for row in data["coverage"]:
        coverage(row)
    data["features"] = ["premium" if k == "premium_or_basis" else k for k in data["features"]]
    return data


def paper(state):
    """Keep the options account, orders, risk locks and only its own journal entries."""
    if not state:
        return state
    state["settings"] = settings(state["settings"])
    account = state["books"]["Options"]
    old = state["books"].get("Futures")
    state["books"] = {"Options": account}
    if "Futures" in state.get("message", ""):
        state["message"] = ""
    if old and old.get("order") and not account["order"]:
        if state["status"] == "incomplete" and not account.get("unresolved"):
            state["status"] = "finished"
        if not account["pending"]:
            state["message"] = ""
    if order := account["order"]:
        order["contract"] = contract(order["contract"])
    for field in ("trades", "signals"):
        state[field] = [row for row in state[field] if row["book"] == "Options"]
    return state
