#!/usr/bin/env python3
"""Build PR168-RANK evidence-backed ranking, simulation, and registry reports."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.pr168_rank_compute_kernel import build_all_reports


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-receipt-root", type=Path, help="Write the current read receipt to this validation root.")
    args = parser.parse_args(argv)
    summary = build_all_reports(REPO_ROOT, read_receipt_root=args.read_receipt_root)
    print(json.dumps(summary, indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
