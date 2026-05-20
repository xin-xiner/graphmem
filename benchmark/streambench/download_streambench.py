# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Download StreamBench splits from HuggingFace as local JSONL files."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from datasets import get_dataset_config_names, get_dataset_split_names, load_dataset


DATASET_NAME = "appier-ai-research/StreamBench"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("benchmark") / "streambench" / "full_data")
    parser.add_argument("--configs", nargs="*", default=["hotpotqa_distract"], help="Configs to download, or 'all'.")
    parser.add_argument("--splits", nargs="*", default=["test"], help="Splits to download, or 'all'.")
    parser.add_argument("--max-rows", type=int, default=0, help="0 means full split.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    available_configs = get_dataset_config_names(DATASET_NAME)
    configs = available_configs if args.configs == ["all"] else args.configs
    manifest = []
    for config in configs:
        available_splits = get_dataset_split_names(DATASET_NAME, config)
        splits = available_splits if args.splits == ["all"] else [split for split in args.splits if split in available_splits]
        for split in splits:
            target = args.output_dir / f"{config}__{split}.jsonl"
            count = 0
            ds = load_dataset(DATASET_NAME, config, split=split, streaming=True)
            with target.open("w", encoding="utf-8") as f:
                for row in ds:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                    count += 1
                    if args.max_rows and count >= args.max_rows:
                        break
            manifest.append({"config": config, "split": split, "path": str(target.resolve()), "rows": count})
    manifest_path = args.output_dir / "manifest.json"
    manifest_path.write_text(json.dumps({"dataset": DATASET_NAME, "files": manifest}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"manifest": str(manifest_path.resolve()), "files": manifest}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
