"""Create a private reference pack from downloaded NSE F&O UDiFF daily reports."""

import argparse
import json
from datetime import date
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from niftydesk.nse import BHAV_FILE, PACK_LIMIT, filenames, front_reference, parse_nse


def build(folder: Path, target: Path):
    pairs = {}
    for file in folder.glob("BhavCopy_NSE_FO_*.csv.zip"):
        match = BHAV_FILE.fullmatch(file.stem)
        if match:
            iso = date.fromisoformat(match[1]).isoformat()
            master = folder / filenames(iso)[1]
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
                data = parse_nse(
                    iso, bhav.read_bytes(), master.read_bytes() if master.is_file() else None
                )
                ref = front_reference(data)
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
        "folder", type=Path, help="Original NSE bhavcopy ZIPs and, if needed, contract GZ files"
    )
    parser.add_argument("--output", type=Path, default=Path("artifacts/nse-references.zip"))
    args = parser.parse_args()
    count = build(args.folder.resolve(), args.output.resolve())
    print(f"Saved contract references for {count} trading dates in {args.output}")
