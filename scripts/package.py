"""Build a local distribution from source, bundled web assets and synthetic data only."""

from __future__ import annotations

import argparse
import gzip
import json
import re
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]

REQUIRED = (
    ".gitattributes",
    ".gitignore",
    "README.md",
    "pyproject.toml",
    "requirements.txt",
    "uv.lock",
    "start.sh",
    "start.bat",
    "docs/DATA.md",
    "docs/METHOD.md",
    "docs/ICT.md",
    "docs/RAID_PROTOCOL.md",
    "docs/RAID_PREMIUM.md",
    "docs/premium-setup.png",
    "docs/premium-comparison.png",
    "docs/premium-locks.png",
    "docs/premium-history.png",
    "docs/premium-slice.png",
    "niftydesk/ict/premium.py",
    "niftydesk/ict/premium_study.py",
    "niftydesk/ict/paths.py",
    "frontend/src/premium.tsx",
    "frontend/src/premiumPath.tsx",
    "scripts/verify_premium.py",
    "scripts/smoke_premium.py",
    "tests/test_raid_premium.py",
    "docs/ict-backtest.png",
    "docs/ict-entry.png",
    "docs/ict-exit.png",
    "docs/ict-journal.png",
    "docs/ict-trace.png",
    "docs/ict-comparison.png",
    "docs/ict-mobile-overview.png",
    "docs/ict_v1/catalogue.json",
    "niftydesk/ict_v1/v1.json",
    "docs/overview.png",
    "examples/minute-format.csv",
    "demo/replay.npz",
    "demo/report.json.gz",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/index.html",
    "frontend/tsconfig.json",
    "frontend/vite.config.ts",
    "frontend/THIRD_PARTY_NOTICES.txt",
    "frontend/dist/index.html",
)
GLOBS = (
    "niftydesk/*.py",
    "niftydesk/ict/*.py",
    "niftydesk/ict_v1/*.py",
    "docs/ict_v1/*.md",
    "tests/ict_v1/test_*.py",
    "tests/test_*.py",
    "scripts/*.py",
    "frontend/src/*.ts",
    "frontend/src/*.tsx",
    "frontend/src/*.css",
    "frontend/dist/assets/*.js",
    "frontend/dist/assets/*.css",
    "frontend/dist/assets/*.woff2",
)


def build(target: Path):
    files = {ROOT / name for name in REQUIRED}
    for pattern in GLOBS:
        members = list(ROOT.glob(pattern))
        if not members:
            raise ValueError(f"Missing files for {pattern}")
        files.update(members)
    if any(
        not item.is_file() or item.is_symlink() or not item.resolve().is_relative_to(ROOT)
        for item in files
    ):
        raise ValueError("Distribution contains an invalid path.")
    html = (ROOT / "frontend/dist/index.html").read_text(encoding="utf-8")
    for asset in re.findall(r'(?:src|href)="/(assets/[^"]+)"', html):
        if ROOT / "frontend/dist" / asset not in files:
            raise ValueError("One or more compiled assets are missing.")
    report = json.loads(gzip.decompress((ROOT / "demo/report.json.gz").read_bytes()))
    with ZipFile(ROOT / "demo/replay.npz") as replay:
        if replay.namelist() != ["Options.npy"]:
            raise ValueError("The demonstration replay must contain only the options training data.")
    if (
        report["source"] != "demo"
        or report.get("mode") != "strict"
        or not report["full"]
        or set(report["accounts"]) != {"Options"}
        or any(set(fold["samples"]) != {"Options"} for fold in report["folds"])
        or any(set(day["bars"]) != {"INDEX", "CE", "PE"} for day in report["coverage"])
    ):
        raise ValueError("Bundle the complete synthetic options report only.")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".zip.part")
    with ZipFile(temp, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for f in sorted(files):
            name = "NiftyDesk/" + f.relative_to(ROOT).as_posix()
            data = f.read_bytes()
            if re.search(rb"eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{20,}", data):
                raise ValueError(f"Unexpected access token in {name}.")
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = (0o100755 if f.name == "start.sh" else 0o100644) << 16
            archive.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(temp) as check:
        if check.testzip():
            raise ValueError("ZIP integrity check failed.")
    temp.replace(target)
    print(f"Packaged {len(files)} files into {target}")
    print(f"SHA-256 {sha256(target.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=ROOT / "artifacts" / "NiftyDesk.zip")
    build(parser.parse_args().output.resolve())
