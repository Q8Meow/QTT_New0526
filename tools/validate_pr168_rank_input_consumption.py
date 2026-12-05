#!/usr/bin/env python3
from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from pr168_rank_validator import run_validation


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate PR168-RANK input consumption.")
    parser.add_argument("--read-receipt-root", type=Path, help="Require the current read receipt from this validation root.")
    args = parser.parse_args(argv)
    run_validation("input_consumption", read_receipt_root=args.read_receipt_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
