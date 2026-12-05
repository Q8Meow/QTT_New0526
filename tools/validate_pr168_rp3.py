#!/usr/bin/env python3
"""CLI wrapper for PR168-RP3 validation."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.pr168_rp3_validator import main as validate
from tools.validation_reliability import GeneratedArtifacts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validation-generated-root", type=Path)
    args = parser.parse_args(argv)
    artifacts = GeneratedArtifacts(REPO_ROOT, args.validation_generated_root, fresh_families=("rp3",))
    with artifacts.activate():
        return validate()


if __name__ == "__main__":
    raise SystemExit(main())
