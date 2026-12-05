#!/usr/bin/env python3
"""CLI wrapper for PR168-RP5B active registry cleanup validation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.pr168_rp5b_validator import run_validation
from tools.validation_reliability import GeneratedArtifacts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validation-generated-root", type=Path)
    args = parser.parse_args(argv)
    artifacts = GeneratedArtifacts(REPO_ROOT, args.validation_generated_root, fresh_families=("rp5b",))
    with artifacts.activate():
        print(json.dumps(run_validation(), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
