# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Download Evo-Memory benchmark JSON files from the public repository."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path


REPO_URL = "https://github.com/zhaosnw/evo_mem.git"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("benchmark") / "evomemory" / "full_data")
    parser.add_argument("--repo-url", default=REPO_URL)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    with tempfile.TemporaryDirectory(prefix="evomemory_") as tmp:
        repo = Path(tmp) / "repo"
        subprocess.run(["git", "clone", "--depth", "1", args.repo_url, str(repo)], check=True)
        for src in sorted((repo / "data").glob("*.json")):
            target = args.output_dir / src.name
            shutil.copy2(src, target)
            try:
                rows = json.loads(target.read_text(encoding="utf-8"))
                row_count = len(rows) if isinstance(rows, list) else 1
            except json.JSONDecodeError:
                row_count = 0
            manifest.append({"file": src.name, "path": str(target.resolve()), "rows": row_count})
    manifest_path = args.output_dir / "manifest.json"
    manifest_path.write_text(json.dumps({"source": args.repo_url, "files": manifest}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"manifest": str(manifest_path.resolve()), "files": manifest}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
