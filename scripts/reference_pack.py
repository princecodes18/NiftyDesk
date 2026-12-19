"""Create a private NiftyDesk reference ZIP from two downloaded NSE files per date."""

import argparse
import json
import re
from dataclasses import asdict
from datetime import date
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from niftydesk.domain import Contract, Day, Settings
from niftydesk.nse import PACK_LIMIT, filenames, parse_nse


def build(folder: Path, target: Path):
    pairs = {}
    for file in folder.glob("BhavCopy_NSE_FO_*.csv.zip"):
        match = re.fullmatch(r"BhavCopy_NSE_FO_0_0_0_([0-9]{8})_F_0000\.csv\.zip", file.name)
        if match:
            iso = date.fromisoformat(match[1]).isoformat()
            master = folder / filenames(iso)[1]
            if not master.is_file():
                raise ValueError(f"Missing {master.name}")
            pairs[iso] = (file, master)
    if not 1 <= len(pairs) <= 750:
        raise ValueError("Choose a folder of matching NSE files for 1–750 trading days.")
    if target.suffix.lower() != ".zip" or target in {f for pair in pairs.values() for f in pair}:
        raise ValueError("Choose a separate output ZIP.")
    target.parent.mkdir(exist_ok=True, parents=True)
    temp = target.with_suffix(".zip.part")
    try:
        with ZipFile(temp, "w", ZIP_DEFLATED, compresslevel=9) as pack:
            for iso, (bhav, master) in sorted(pairs.items()):
                data = parse_nse(iso, bhav.read_bytes(), master.read_bytes())
                day = Day(iso)
                for obj in data["contracts"]:
                    day.add(Contract(**obj))
                future, options, _ = day.listed(Settings())
                if future is None or {c.kind for c in options.values()} != {"CE", "PE"}:
                    raise ValueError(f"Missing front contracts for {iso}.")
                selected = [future] + sorted(options.values(), key=lambda c: c.key)
                ref = {
                    "date": iso,
                    "contracts": [asdict(c) for c in selected],
                    "ranges": {c.key: data["ranges"][c.key] for c in selected},
                }
                pack.writestr(
                    f"data/reference/{iso}.json",
                    json.dumps(ref, allow_nan=False, separators=(",", ":")),
                )
        if temp.stat().st_size > PACK_LIMIT:
            raise ValueError("Split these dates into smaller packs of at most 32 MiB each.")
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return len(pairs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "folder", type=Path, help="Directory of original NSE bhavcopy ZIP and contract GZ pairs"
    )
    parser.add_argument("--output", type=Path, default=Path("artifacts/nse-references.zip"))
    args = parser.parse_args()
    count = build(args.folder.resolve(), args.output.resolve())
    print(f"Saved contract references for {count} trading dates in {args.output}")
