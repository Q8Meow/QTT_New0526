#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
import hashlib
import io
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tokenize
from typing import Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools import run_validation_gates as runner  # noqa: E402
from tools.ci_branch_context import current_branch_context  # noqa: E402
from tools.validation_inventory import canonical_command  # noqa: E402
from tools.validation_reliability import (  # noqa: E402
    PROCESS_ROOT_ENV, PYTEST_BASETEMP_DIR_NAME, STANDALONE_PYTEST_HELPER_PHASE, VALIDATION_OUTPUT_DIR_NAME,
    CommandExecutionReceiptV1, ValidationCompletionReceiptV1, ValidationReliabilityError,
    _read_evidence_json, _require_direct_regular_evidence_file, classify_repository_changes,
    command_terminal_custody_proven, semantic_candidate_paths, validate_published_completion_receipt,
)

SUCCESS_MARKER = "QTT_PR169_VAL1_OK"
REPORT_DIR = Path("docs/master_plan/generated/pr169_val1")
REQUIRED_REPORT_NAMES = (
    "manifest.json",
    "shards.report.json",
    "timing.report.json",
    "parity.report.json",
    "readability.report.json",
    "acceptance.report.json",
)
OLD_SLOW_PHASE = runner.DETERMINISTIC_VALIDATORS_PHASE
BASELINE_WORKFLOW_REF = (
    "PR270 pull_request run 29013998571 and post-merge main run 29016781546"
)
BASELINE_SLOWEST_PHASE_MINUTES = 45.00866666666667
BASELINE_WORKFLOW_WALL_CLOCK_MINUTES = 50.75
BASELINE_JOB_DURATION_MINUTES = 47.833333333333336
BASELINE_VALIDATION_COMMAND_MINUTES = 45.00866666666667
BASELINE_TIMING_SOURCE = (
    "GitHub Actions job logs for QTT Validation PR270 pull_request "
    "Validation Shard (tools-generated-artifacts)"
)
TRACKED_AGENT_ORCH1_PREFIX = "docs/master_plan/generated/pr169_agent_orch1"
BIDI_CODEPOINTS = frozenset((*range(0x202A, 0x202F), *range(0x2066, 0x206A)))
HIDDEN_CODEPOINTS = frozenset({0x200B, 0x200C, 0x200D, 0xFEFF})
ALLOWED_CONTROL_CODEPOINTS = frozenset({9, 10, 13})
CRITICAL_WORKFLOW_FILES = (Path(".github/workflows/qtt_validation.yml"),)
CRITICAL_PYTHON_FILES = (
    Path("tools/run_validation_gates.py"),
    Path("tools/build_pr169_val1.py"),
    Path("tools/validate_pr169_val1.py"),
    Path("tools/build_pr169_agent_orch1.py"),
    Path("tools/validate_pr169_agent_orch1.py"),
    Path("src/qtt/agents/pr169_agent_orch1_resolvers.py"),
)
_QKU_COLLECTION_FILE = "qku-collection.json"
_QKU_COLLECTION_STREAM = "qku-collection.stdout.bin"
_QKU_PART_PREFIX = "qku-part-"
_HOSTED_NATIVE_FILE = "native-phase.json"
_QKU_MAX_STREAM_BYTES = 64 * 1024 * 1024
_QKU_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_QKU_PASS_SUMMARY = re.compile(r"^=*\s*(\d+) passed(?:, \d+ deselected)? in [\d.:]+s?(?: \([^)]*\))?\s*=*$")
_QKU_COLLECTION_SUMMARY = re.compile(r"^=*\s*(\d+) tests? collected in [\d.:]+s?(?: \([^)]*\))?\s*=*$")
_HOSTED_VALIDATION_OUTPUT = Path("__qtt_hosted_process__") / VALIDATION_OUTPUT_DIR_NAME
_HOSTED_PYTEST_BASETEMP = Path("__qtt_hosted_process__") / PYTEST_BASETEMP_DIR_NAME


@dataclass(frozen=True)
class ReadabilityRecord:
    path: str
    line_count: int
    max_line_length: int
    hidden_bidi_control_chars: tuple[str, ...]
    many_defs_or_classes_on_one_line: bool
    semicolon_statement_lines: int
    minified: bool

    @property
    def pass_(self) -> bool:
        return (
            not self.hidden_bidi_control_chars
            and not self.many_defs_or_classes_on_one_line
            and self.semicolon_statement_lines == 0
            and not self.minified
        )


def _normal_path(path: Path | str) -> str:
    return str(path).replace("\\", "/")


def _read_text(repo_root: Path, relative: Path) -> str:
    return (repo_root / relative).read_text(encoding="utf-8")


def _job_block(workflow_text: str, job_id: str) -> str:
    marker = f"  {job_id}:\n"
    start = workflow_text.find(marker)
    if start == -1:
        return ""
    next_job = workflow_text.find("\n  ", start + len(marker))
    while next_job != -1 and workflow_text[next_job + 3 : next_job + 5] == "  ":
        next_job = workflow_text.find("\n  ", next_job + 1)
    if next_job == -1:
        return workflow_text[start:]
    return workflow_text[start:next_job]


def workflow_matrix_phases(repo_root: Path) -> tuple[str, ...]:
    workflow = _read_text(repo_root, CRITICAL_WORKFLOW_FILES[0])
    shard_block = _job_block(workflow, "validation_shards")
    return tuple(
        re.findall(r"^\s+- phase: ([A-Za-z0-9_-]+)\s*$", shard_block, re.MULTILINE)
    )


def _workflow_checks(repo_root: Path) -> list[str]:
    workflow = _read_text(repo_root, CRITICAL_WORKFLOW_FILES[0])
    shard_block = _job_block(workflow, "validation_shards")
    validation_block = _job_block(workflow, "validation")
    failures: list[str] = []
    phases = workflow_matrix_phases(repo_root)
    if tuple(runner.ORDERED_PHASES) != phases:
        failures.append(
            "WORKFLOW_MATRIX_PHASE_MISMATCH: "
            f"workflow={phases!r} runner={tuple(runner.ORDERED_PHASES)!r}"
        )
    if OLD_SLOW_PHASE in phases:
        failures.append("WORKFLOW_STILL_RUNS_OLD_DETERMINISTIC_ALIAS")
    if "      fail-fast: false\n" not in shard_block:
        failures.append("WORKFLOW_MATRIX_FAIL_FAST_NOT_FALSE")
    if "continue-on-error: true" in shard_block or "continue-on-error: true" in validation_block:
        failures.append("WORKFLOW_REQUIRED_JOB_CONTINUE_ON_ERROR")
    for phase in runner.DETERMINISTIC_VALIDATOR_SHARD_PHASES:
        if f"validation-timing-${{{{ matrix.phase }}}}" not in shard_block:
            failures.append(f"WORKFLOW_TIMING_ARTIFACT_NAME_MISSING: {phase}")
            break
        if f"validation-router-${{{{ matrix.phase }}}}" not in shard_block:
            failures.append(f"WORKFLOW_ROUTER_ARTIFACT_NAME_MISSING: {phase}")
            break
    if shard_block.count("if: ${{ always() }}") < 2:
        failures.append("WORKFLOW_ARTIFACT_UPLOAD_NOT_ALWAYS")
    if "actions/upload-artifact@v4" not in shard_block:
        failures.append("WORKFLOW_UPLOAD_ARTIFACT_MISSING")
    if "actions/download-artifact@v4" not in validation_block:
        failures.append("WORKFLOW_DOWNLOAD_ARTIFACT_MISSING")
    if "pattern: validation-*" not in validation_block:
        failures.append("WORKFLOW_DOWNLOAD_PATTERN_MISSING")
    if "tools/validate_pr169_val1.py" not in validation_block:
        failures.append("WORKFLOW_VAL1_ARTIFACT_AGGREGATOR_MISSING")
    if "--hosted-qku-partition" not in shard_block or "retain_hosted_native_phase" not in shard_block:
        failures.append("WORKFLOW_HOSTED_QKU_NATIVE_EVIDENCE_MISSING")
    qku_hosts = re.findall(r"^\s+- phase: ([A-Za-z0-9_-]+)\n\s+group: [A-Za-z0-9_-]+\n\s+qku: true\s*$",
                           shard_block, re.MULTILINE)
    if len(qku_hosts) != len(set(qku_hosts)) or set(qku_hosts) != set(runner.QKU_HOST_PHASE_SCOPES):
        failures.append("WORKFLOW_HOSTED_QKU_PHASE_SCOPE_MISMATCH")
    if "--hosted\n" not in validation_block:
        failures.append("WORKFLOW_HOSTED_QKU_COVERAGE_GATE_MISSING")
    if "      - validation_shards\n" not in validation_block:
        failures.append("WORKFLOW_VALIDATION_GATES_DOES_NOT_NEED_SHARDS")
    if "    if: ${{ always() }}\n" not in validation_block:
        failures.append("WORKFLOW_VALIDATION_GATES_NOT_ALWAYS")
    if 'result != "success"' not in validation_block or "raise SystemExit(1)" not in validation_block:
        failures.append("WORKFLOW_VALIDATION_GATES_NOT_FAIL_CLOSED")
    return failures


def _command_digest(commands: Sequence[Sequence[str]]) -> str:
    canonical = [list(canonical_command(command)) for command in commands]
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def deterministic_shard_parity(repo_root: Path) -> dict[str, object]:
    validation_dir = repo_root / ".tmp" / "pr169_val1_validation_dir"
    pytest_basetemp = validation_dir / "pytest"
    old_commands = runner.build_phase_commands(
        OLD_SLOW_PHASE,
        validation_dir,
        pytest_basetemp,
    )
    subphase_commands: dict[str, list[list[str]]] = {
        phase: runner.build_phase_commands(phase, validation_dir, pytest_basetemp)
        for phase in runner.DETERMINISTIC_VALIDATOR_SHARD_PHASES
    }
    flattened = [
        command
        for phase in runner.DETERMINISTIC_VALIDATOR_SHARD_PHASES
        for command in subphase_commands[phase]
    ]
    old_canonical = [canonical_command(command) for command in old_commands]
    new_canonical = [canonical_command(command) for command in flattened]
    duplicate_new = sorted(
        {
            command
            for command in new_canonical
            if new_canonical.count(command) > 1
        }
    )
    dropped = [command for command in old_canonical if command not in new_canonical]
    added = [command for command in new_canonical if command not in old_canonical]
    ranges = {
        phase: {
            "start_command_index": start,
            "end_command_index": end,
            "command_count": len(subphase_commands[phase]),
        }
        for phase, (start, end) in runner.DETERMINISTIC_VALIDATOR_SHARD_COMMAND_RANGES.items()
    }
    return {
        "old_phase": OLD_SLOW_PHASE,
        "new_shard_phases": list(runner.DETERMINISTIC_VALIDATOR_SHARD_PHASES),
        "new_shard_count": len(runner.DETERMINISTIC_VALIDATOR_SHARD_PHASES),
        "old_command_count": len(old_commands),
        "new_command_count": len(flattened),
        "old_phase_to_new_phase_map": {
            OLD_SLOW_PHASE: list(runner.DETERMINISTIC_VALIDATOR_SHARD_PHASES),
        },
        "new_shard_command_ranges": ranges,
        "coverage_parity_state": "pass"
        if old_canonical == new_canonical and not duplicate_new
        else "fail",
        "dropped_selector_count": len(dropped),
        "duplicate_selector_count": len(duplicate_new),
        "added_selector_count": len(added),
        "old_command_digest": _command_digest(old_commands),
        "new_command_digest": _command_digest(flattened),
        "deterministic_compatibility_alias": OLD_SLOW_PHASE in runner.VALIDATION_PHASES
        and OLD_SLOW_PHASE not in runner.ORDERED_PHASES,
    }


def _bad_codepoints(text: str) -> tuple[str, ...]:
    bad: set[int] = set()
    for char in text:
        codepoint = ord(char)
        if codepoint in ALLOWED_CONTROL_CODEPOINTS:
            continue
        if (
            codepoint < 32
            or 0x7F <= codepoint <= 0x9F
            or codepoint in BIDI_CODEPOINTS
            or codepoint in HIDDEN_CODEPOINTS
        ):
            bad.add(codepoint)
    return tuple(f"U+{codepoint:04X}" for codepoint in sorted(bad))


def scan_readability_file(repo_root: Path, relative: Path) -> ReadabilityRecord:
    text = _read_text(repo_root, relative)
    lines = text.splitlines()
    line_count = len(lines)
    max_line_length = max((len(line) for line in lines), default=0)
    many_defs = any(
        len(re.findall(r"\b(def|class)\s+[A-Za-z_]", line)) > 1 for line in lines
    )
    semicolon_statement_lines = _semicolon_statement_line_count(text)
    if relative.suffix == ".yml":
        minified = line_count < 80 or any(line.count(":") > 12 for line in lines)
    elif relative.name == "__init__.py":
        minified = False
    else:
        minified = line_count < 10 or any(len(line) > 400 for line in lines)
    return ReadabilityRecord(
        path=_normal_path(relative),
        line_count=line_count,
        max_line_length=max_line_length,
        hidden_bidi_control_chars=_bad_codepoints(text),
        many_defs_or_classes_on_one_line=many_defs,
        semicolon_statement_lines=semicolon_statement_lines,
        minified=minified,
    )


def _semicolon_statement_line_count(text: str) -> int:
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
    except tokenize.TokenError:
        return sum(1 for line in text.splitlines() if ";" in line)
    lines: set[int] = set()
    for token in tokens:
        if token.type == tokenize.OP and token.string == ";":
            lines.add(token.start[0])
    return len(lines)


def readability_records(repo_root: Path) -> tuple[ReadabilityRecord, ...]:
    paths: list[Path] = [*CRITICAL_WORKFLOW_FILES]
    paths.extend(path for path in CRITICAL_PYTHON_FILES if (repo_root / path).exists())
    agent_tests = sorted(Path("tests/pr169_agent_orch1").glob("*.py"))
    paths.extend(agent_tests)
    return tuple(scan_readability_file(repo_root, path) for path in paths)


def _agent_orch_generated_diff_paths(repo_root: Path) -> tuple[str, ...]:
    completed = subprocess.run(
        ["git", "diff", "--name-only", "--", TRACKED_AGENT_ORCH1_PREFIX],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        return ("<git diff failed>",)
    return tuple(path for path in completed.stdout.splitlines() if path.strip())


def _json_artifact_exists(artifact_root: Path, artifact_name: str, phase: str) -> bool:
    artifact_dir = artifact_root / artifact_name
    if not artifact_dir.exists():
        return False
    candidates = sorted(artifact_dir.rglob("*.json"))
    return any(candidate.name == f"{phase}.json" for candidate in candidates)


def _qku_node_root() -> str:
    return _normal_path(runner.ST12A_TEST_ROOT).rstrip("/") + "/"


def _qku_stdout_lines(content: bytes) -> tuple[str, ...]:
    if not 0 < len(content) <= _QKU_MAX_STREAM_BYTES:
        raise ValueError("empty or oversized QKU pytest stdout")
    return tuple(_QKU_ANSI.sub("", line).strip() for line in content.decode("utf-8-sig").splitlines())


def _qku_stdout_nodes(content: bytes, *, collected: bool) -> tuple[str, ...]:
    lines = _qku_stdout_lines(content)
    pattern = _QKU_COLLECTION_SUMMARY if collected else _QKU_PASS_SUMMARY
    summaries = [pattern.fullmatch(line) for line in lines if line]
    totals = [int(match[1]) for match in summaries if match is not None]
    if len(totals) != 1 or not totals[0]:
        raise ValueError("QKU pytest stdout lacks one successful terminal count")
    if collected:
        possible = lines
    else:
        starts = [index for index, line in enumerate(lines) if line.strip("= ") == "short test summary info"]
        if len(starts) != 1:
            raise ValueError("QKU pytest stdout lacks one final pass summary")
        possible = (line.removeprefix("PASSED ") for line in lines[starts[0] + 1:] if line.startswith("PASSED "))
    nodes = tuple(
        canonical for line in possible
        if (canonical := _normal_path(line)).startswith(_qku_node_root()) and "::" in canonical
    )
    if len(nodes) != totals[0] or len(nodes) != len(set(nodes)):
        raise ValueError("QKU pytest stdout count differs from the exact unique node roster")
    return nodes


def _qku_hosted_identity() -> dict[str, str]:
    keys = ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_SHA", "GITHUB_EVENT_NAME")
    identity = {key: os.environ.get(key, "") for key in keys}
    if (not all(identity[key].isdigit() and int(identity[key]) > 0 for key in keys[:2])
            or not re.fullmatch(r"[a-f0-9]{40}", identity["GITHUB_SHA"])
            or identity["GITHUB_EVENT_NAME"] not in {"pull_request", "push", "workflow_dispatch"}):
        raise ValueError("QKU evidence requires the exact hosted run, attempt, checkout and event")
    return identity


def _write_qku_artifact(path: Path, value: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as output:
        json.dump(value, output, indent=2, sort_keys=True)
        output.write("\n")


def _read_qku_artifact(path: Path) -> dict[str, object]:
    if not path.is_file() or path.is_symlink() or path.stat().st_size > _QKU_MAX_STREAM_BYTES:
        raise ValueError(f"QKU evidence file missing or unsafe: {path.name}")
    value = json.loads(path.read_bytes())
    if type(value) is not dict:
        raise ValueError(f"QKU evidence file is not an object: {path.name}")
    return value


def _read_qku_stream(path: Path) -> bytes:
    if not path.is_file() or path.is_symlink() or path.stat().st_size > _QKU_MAX_STREAM_BYTES:
        raise ValueError(f"QKU stdout file missing or unsafe: {path.name}")
    return path.read_bytes()


def record_qku_collection(repo_root: Path, output: Path, *, phase: str) -> None:
    """Retain the full unsplit collection from the same Windows checkout."""
    identity = _qku_hosted_identity()
    _verify_hosted_checkout(repo_root, identity)
    _hosted_python_path(sys.executable)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="c", dir=output.parent) as owned:
        scratch = Path(owned).resolve()
        native_parent = scratch / "n"
        command = [
            sys.executable, "-B", "tools/run_pytest_fresh_basetemp.py", "--standalone-timeout-seconds", "600",
            _normal_path(runner.ST12A_TEST_ROOT), "--collect-only", "-q", "--import-mode=importlib",
            "-p", "no:cacheprovider", "--basetemp", str(scratch / "p"),
        ]
        restored_environment = os.environ.copy()
        if restored_environment.get("PYTEST_ADDOPTS"):
            raise ValueError("unsplit QKU collection refuses ambient pytest selection")
        restored_environment.update({PROCESS_ROOT_ENV: str(native_parent), "PYTHONIOENCODING": "utf-8"})
        result = subprocess.run(command, cwd=repo_root, env=restored_environment, capture_output=True, timeout=660, check=False)
        if result.returncode:
            sys.stdout.buffer.write(result.stdout)
            sys.stderr.buffer.write(result.stderr)
            raise ValueError(f"unsplit QKU collection failed with exit {result.returncode}")
        directories = tuple(native_parent.glob("run_*.evidence"))
        if len(directories) != 1:
            raise ValueError("unsplit QKU collection lacks one fresh native evidence directory")
        directory, = directories
        native_run = _read_evidence_json(directory, "run.json")
        completion = ValidationCompletionReceiptV1(**_read_evidence_json(directory, "completion.json"))
        validate_published_completion_receipt(directory, completion)
        receipt = CommandExecutionReceiptV1(**_read_evidence_json(directory, "command-1.json"))
        raw_path, info = _require_direct_regular_evidence_file(directory, "command-1.stdout.bin")
        target = Path(native_run["paths"]["cleanup_target"])
        if (
            completion.final_state != "PASS" or completion.phase != STANDALONE_PYTEST_HELPER_PHASE
            or completion.command_count_completed != 1 or completion.run_id != receipt.run_id
            or not completion.process_root_cleanup_state.startswith("PASS_REMOVED_EXACT_RUN_ROOT")
            or target.parent != native_parent or target.exists()
            or receipt.platform != "nt" or receipt.pid is None or receipt.pid < 1
            or not command_terminal_custody_proven(receipt) or Path(receipt.stdout_path) != raw_path
            or receipt.stdout_byte_count != info.st_size or receipt.failure_class is not None
            or tuple(receipt.argv) != (command[0], "-m", "pytest", *command[5:])
        ):
            raise ValueError("unsplit QKU collection did not prove original native completion and cleanup")
        content = _read_qku_stream(raw_path)
    _verify_hosted_checkout(repo_root, identity)
    nodes = _qku_stdout_nodes(content, collected=True)
    output.mkdir(parents=True, exist_ok=True)
    with (output / _QKU_COLLECTION_STREAM).open("xb") as stream:
        stream.write(content)
    _write_qku_artifact(output / _QKU_COLLECTION_FILE, {
        "schema_version": 1, "identity": identity, "phase": phase, "collection_kind": "FULL_WINDOWS_UNSPLIT",
        "argv": list(canonical_command(command)), "nodes": list(nodes),
        "stdout_bytes": len(content), "stdout_sha256": hashlib.sha256(content).hexdigest(),
        "completion_receipt": asdict(completion), "native_receipt": asdict(receipt),
    })
    print(f"QTT_HOSTED_QKU_COLLECTION phase={phase} nodes={len(nodes)}")


def retain_qku_native_part(
    output: Path, *, phase: str, part: str, run_id: str, command_index: int,
    receipt, stdout: Path,
) -> None:
    """Retain a selected pytest stdout stream after native terminal verification."""
    if not re.fullmatch(r"qku-[a-z0-9-]+", part) or not run_id or command_index < 1:
        raise ValueError("QKU native part is missing an exact phase identity")
    content = _read_qku_stream(stdout)
    if len(content) != receipt.stdout_byte_count:
        raise ValueError("QKU pytest stdout byte count differs from native receipt")
    nodes = _qku_stdout_nodes(content, collected=False)
    output.mkdir(parents=True, exist_ok=True)
    name = _QKU_PART_PREFIX + part
    destination = output / (name + ".stdout.bin")
    if destination.exists():
        raise ValueError(f"QKU native part is duplicated: {part}")
    shutil.copyfile(stdout, destination)
    digest = hashlib.sha256(content).hexdigest()
    if hashlib.sha256(_read_qku_stream(destination)).hexdigest() != digest:
        raise ValueError("QKU native stdout changed while retaining evidence")
    _write_qku_artifact(output / (name + ".json"), {
        "schema_version": 1, "identity": _qku_hosted_identity(), "phase": phase, "part": part,
        "native_run_id": run_id, "native_command_index": command_index, "argv": list(canonical_command(receipt.argv)),
        "nodes": list(nodes), "stdout_bytes": len(content), "stdout_sha256": digest,
        "nested_receipt": asdict(receipt),
    })


def retain_hosted_native_phase(
    output: Path, router_path: Path, *, phase: str, receipt, commands: Sequence[object], paths: dict[str, object],
    python_executable: str,
) -> None:
    """Bind the accepted Windows command roster to the original timing and route bytes."""
    timing_path = output / f"{phase}.json"
    if not commands or len(commands) != receipt.command_count_completed:
        raise ValueError("Windows phase evidence lacks its complete native command roster")
    python_path = _hosted_python_path(python_executable)
    if any(command.argv[0] != "git" and _hosted_python_path(command.argv[0]) != python_path for command in commands):
        raise ValueError("Windows native command used a different Python interpreter")
    identity = _qku_hosted_identity()
    _verify_hosted_checkout(Path.cwd(), identity)
    rows = [{
        "index": command.command_index,
        "phase": command.phase,
        "native_run_id": command.run_id,
        "argv": list(canonical_command(command.argv)),
        "elapsed_seconds": command.elapsed_monotonic_seconds,
        "exit_code": command.native_exit_code,
        "termination_state": command.termination_state,
        "failure_class": command.failure_class,
        "receipt": asdict(command),
    } for command in commands]
    _write_qku_artifact(output / _HOSTED_NATIVE_FILE, {
        "schema_version": 1,
        "identity": identity,
        "phase": phase,
        "native_run_id": receipt.run_id,
        "python_executable": python_executable,
        "counts": [receipt.command_count_planned, receipt.command_count_started, receipt.command_count_completed],
        "terminal_exit_code": receipt.terminal_native_exit_code,
        "final_state": receipt.final_state,
        "text_integrity_state": receipt.text_integrity_preflight_state,
        "cleanup_state": receipt.process_root_cleanup_state,
        "process_root_absent": True,
        "completion_receipt": asdict(receipt),
        "paths": {key: paths[key] for key in ("repo_root", "process_root", "validation_output_root", "pytest_basetemp_root")},
        "commands": rows,
        "timing_sha256": hashlib.sha256(timing_path.read_bytes()).hexdigest(),
        "router_sha256": hashlib.sha256(router_path.read_bytes()).hexdigest(),
    })


def _hosted_native_commands(
    artifact_root: Path, phase: str, identity: dict[str, str],
) -> tuple[dict[str, object], dict[str, object], list[dict[str, object]]]:
    timing_folder = artifact_root / f"validation-timing-{phase}"
    timing_path = timing_folder / f"{phase}.json"
    router_path = artifact_root / f"validation-router-{phase}" / f"{phase}.json"
    timing = _read_qku_artifact(timing_path)
    router = _read_qku_artifact(router_path)
    native = _read_qku_artifact(timing_folder / _HOSTED_NATIVE_FILE)
    try:
        completion = ValidationCompletionReceiptV1(**native.get("completion_receipt", {}))
    except (TypeError, ValueError):
        raise ValueError(f"invalid original native completion on {phase}") from None
    expected_terminal = ("PASS", 0)
    if (
        native.get("schema_version") != 1 or native.get("identity") != identity or native.get("phase") != phase
        or native.get("timing_sha256") != hashlib.sha256(timing_path.read_bytes()).hexdigest()
        or native.get("router_sha256") != hashlib.sha256(router_path.read_bytes()).hexdigest()
        or (native.get("final_state"), native.get("terminal_exit_code")) != expected_terminal
        or native.get("text_integrity_state") != "PASS" or native.get("process_root_absent") is not True
        or not isinstance(native.get("cleanup_state"), str)
        or not native["cleanup_state"].startswith("PASS_REMOVED_EXACT_RUN_ROOT")
        or not isinstance(native.get("native_run_id"), str)
        or not re.fullmatch(r"run_\d{8}T\d{12}Z_\d+_\d+", native["native_run_id"])
        or (completion.run_id, completion.phase) != (native["native_run_id"], phase)
        or (completion.final_state, completion.terminal_native_exit_code) != expected_terminal
        or native["cleanup_state"] != completion.process_root_cleanup_state
        or timing.get("schema_version") != runner.TIMING_SCHEMA_VERSION or timing.get("phase") != phase
        or router.get("fail_closed_reasons") != [] or type(router.get("full_validation_required")) is not bool
    ):
        raise ValueError(f"invalid native, timing or router custody for {phase}")
    rows, entries = native.get("commands"), timing.get("command_entries")
    if (
        type(rows) is not list or type(entries) is not list or not rows or len(rows) != len(entries)
        or native.get("counts") != [len(entries)] * 3
        or [completion.command_count_planned, completion.command_count_started, completion.command_count_completed]
        != [len(entries)] * 3
        or type(timing.get("total_elapsed_seconds")) not in (int, float)
        or not math.isfinite(timing["total_elapsed_seconds"]) or timing["total_elapsed_seconds"] < 0
    ):
        raise ValueError(f"native timing count differs for {phase}")
    for index, (row, entry) in enumerate(zip(rows, entries, strict=True), start=1):
        if (
            not isinstance(row, dict) or not isinstance(entry, dict)
            or (row.get("index"), entry.get("command_index")) != (index, index)
            or (row.get("phase"), entry.get("phase"), row.get("native_run_id"))
            != (phase, phase, native["native_run_id"])
            or row.get("failure_class") is not None or (row.get("exit_code"), entry.get("returncode")) != (0, 0)
            or type(row.get("termination_state")) is not str
            or "TERMINAL:PROVEN" not in row["termination_state"]
            or "PIPES:EOF" not in row["termination_state"] or "UNPROVEN" in row["termination_state"]
            or type(row.get("argv")) is not list or not row["argv"]
            or any(type(argument) is not str for argument in row["argv"])
            or type(entry.get("elapsed_seconds")) not in (int, float)
            or not math.isfinite(entry["elapsed_seconds"]) or entry["elapsed_seconds"] < 0
            or row.get("elapsed_seconds") != entry["elapsed_seconds"]
            or type(entry.get("command")) is not list or not entry["command"]
            or any(type(argument) is not str for argument in entry["command"])
        ):
            raise ValueError(f"invalid native/timing command {index} on {phase}")
        original = row.get("receipt")
        if (
            type(original) is not dict or type(original.get("argv")) is not list
            or row["argv"] != list(canonical_command(original["argv"]))
            or (original.get("command_index"), original.get("phase"), original.get("run_id"))
            != (index, phase, native["native_run_id"])
            or original.get("elapsed_monotonic_seconds") != row["elapsed_seconds"]
            or original.get("termination_state") != row["termination_state"]
            or original.get("platform") != "nt" or type(original.get("pid")) is not int or original["pid"] < 1
            or original.get("native_exit_code") != 0 or original.get("failure_class") is not None
        ):
            raise ValueError(f"outer native receipt differs from command {index} on {phase}")
    if timing["total_elapsed_seconds"] + 0.001 < sum(entry["elapsed_seconds"] for entry in entries):
        raise ValueError(f"total timing cannot be shorter than its sequential commands for {phase}")
    return native, router, entries


def _verify_qku_stdout_artifact(
    directory: Path, filename: str, stream: str, *, collected: bool, identity: dict[str, str],
) -> tuple[dict[str, object], tuple[str, ...]]:
    report = _read_qku_artifact(directory / filename)
    raw = _read_qku_stream(directory / stream)
    nodes = _qku_stdout_nodes(raw, collected=collected)
    if (report.get("schema_version") != 1 or report.get("identity") != identity
            or report.get("stdout_bytes") != len(raw) or report.get("stdout_sha256") != hashlib.sha256(raw).hexdigest()
            or report.get("nodes") != list(nodes)):
        raise ValueError("QKU report differs from its original stdout or hosted attempt")
    return report, nodes


def validate_hosted_qku_coverage(
    artifact_root: Path, *, part_hosts: dict[str, str], exact_nodes: dict[str, str], identity: dict[str, str],
    native_phases: dict[str, dict[str, object]],
) -> dict[str, object]:
    """Reconcile physical pytest passes to the original full Windows collection."""
    remainder = "qku-remainder"
    if set(part_hosts) != set(exact_nodes) | {remainder} or len(exact_nodes) != 6:
        raise ValueError("QKU hosted plan does not identify exactly seven distinct parts")
    if len(set(exact_nodes.values())) != len(exact_nodes):
        raise ValueError("QKU hosted plan repeats an exact test node")
    host_directory = artifact_root / ("validation-timing-" + part_hosts[remainder])
    collection, all_nodes = _verify_qku_stdout_artifact(
        host_directory, _QKU_COLLECTION_FILE, _QKU_COLLECTION_STREAM, collected=True, identity=identity,
    )
    if collection.get("phase") != part_hosts[remainder] or collection.get("collection_kind") != "FULL_WINDOWS_UNSPLIT":
        raise ValueError("full QKU collection came from the wrong hosted phase or selection")
    collection_argv = collection.get("argv")
    if (
        type(collection_argv) is not list or len(collection_argv) != 13
        or collection_argv[:-1] != [
            "python", "-B", "tools/run_pytest_fresh_basetemp.py", "--standalone-timeout-seconds", "600",
            _normal_path(runner.ST12A_TEST_ROOT), "--collect-only", "-q",
            "--import-mode=importlib", "-p", "no:cacheprovider", "--basetemp",
        ] or not isinstance(collection_argv[-1], str) or not collection_argv[-1]
    ):
        raise ValueError("full QKU collection did not use the fixed unsplit command")
    try:
        collection_completion = ValidationCompletionReceiptV1(**collection.get("completion_receipt", {}))
    except (TypeError, ValueError):
        raise ValueError("invalid native completion for unsplit QKU collection") from None
    collection_receipt = collection.get("native_receipt")
    if (
        collection_completion.final_state != "PASS"
        or collection_completion.phase != STANDALONE_PYTEST_HELPER_PHASE
        or collection_completion.command_count_completed != 1
        or not collection_completion.process_root_cleanup_state.startswith("PASS_REMOVED_EXACT_RUN_ROOT")
        or type(collection_receipt) is not dict or type(collection_receipt.get("argv")) is not list
        or not collection_receipt["argv"] or any(type(arg) is not str for arg in collection_receipt["argv"])
        or _hosted_python_path(collection_receipt["argv"][0]) != _hosted_python_path(
            native_phases[part_hosts[remainder]]["python_executable"])
        or [collection_argv[0], "-m", "pytest", *collection_argv[5:]] != list(canonical_command(collection_receipt["argv"]))
        or (collection_receipt.get("run_id"), collection_receipt.get("phase"), collection_receipt.get("command_index"),
            collection_receipt.get("stdout_byte_count"))
        != (collection_completion.run_id, STANDALONE_PYTEST_HELPER_PHASE, 1, collection["stdout_bytes"])
        or collection_receipt.get("native_exit_code") != 0 or collection_receipt.get("failure_class") is not None
        or collection_receipt.get("platform") != "nt" or type(collection_receipt.get("pid")) is not int
        or collection_receipt["pid"] <= 0 or type(collection_receipt.get("termination_state")) is not str
        or "TERMINAL:PROVEN" not in collection_receipt["termination_state"]
        or "PIPES:EOF" not in collection_receipt["termination_state"] or "UNPROVEN" in collection_receipt["termination_state"]
    ):
        raise ValueError("unsplit QKU collection bytes lack its matching original native receipt")
    observed = []
    records = {}
    reserved = set(exact_nodes.values())
    for part, phase in part_hosts.items():
        directory = artifact_root / ("validation-timing-" + phase)
        name = _QKU_PART_PREFIX + part
        record, nodes = _verify_qku_stdout_artifact(
            directory, name + ".json", name + ".stdout.bin", collected=False, identity=identity,
        )
        if (record.get("phase"), record.get("part")) != (phase, part):
            raise ValueError(f"QKU evidence is attached to the wrong hosted part: {part}")
        native = native_phases[phase]
        outer_rows = [row for row in native["commands"] if runner.qku_pytest_command_scope(row["argv"]) == part]
        if len(outer_rows) != 1:
            raise ValueError(f"QKU part lacks exactly one matching native command: {part}")
        outer = outer_rows[0]
        offset = 2 if len(outer["argv"]) > 1 and outer["argv"][1] == "-B" else 1
        expected_child = [outer["argv"][0], "-m", "pytest", *outer["argv"][offset + 1:]]
        if (native["native_run_id"], outer["index"], expected_child) != (
            record.get("native_run_id"), record.get("native_command_index"), record.get("argv"),
        ):
            raise ValueError(f"QKU native stdout is not bound to the verified command: {part}")
        nested = record.get("nested_receipt")
        if (
            type(nested) is not dict or type(nested.get("argv")) is not list
            or not nested["argv"] or any(type(arg) is not str for arg in nested["argv"])
            or _hosted_python_path(nested["argv"][0]) != _hosted_python_path(native["python_executable"])
            or expected_child != list(canonical_command(nested["argv"]))
            or (nested.get("run_id"), nested.get("phase"), nested.get("command_index"), nested.get("stdout_byte_count"))
            != (native["native_run_id"], "nested-pytest", 1, record["stdout_bytes"])
            or nested.get("platform") != "nt" or type(nested.get("pid")) is not int or nested["pid"] < 1
            or nested.get("termination_state") != "DELEGATED_TO_AUTHENTICATED_OUTER;PIPES:EOF"
            or nested.get("native_exit_code") != 0 or nested.get("failure_class") is not None
        ):
            raise ValueError(f"QKU stdout differs from the original nested native receipt: {part}")
        expected = set(all_nodes) - reserved if part == remainder else {exact_nodes[part]}
        if set(nodes) != expected:
            raise ValueError(f"QKU hosted part differs from its exact selector: {part}")
        observed.extend(nodes)
        records[part] = record
    if len(observed) != len(set(observed)) or set(observed) != set(all_nodes):
        raise ValueError("QKU hosted part union omits or repeats a collected test")
    logical = (set(all_nodes) - reserved) | {node.split("[", 1)[0] for node in reserved}
    return {
        "physical_qku_parts": len(records), "physical_qku_nodes": len(all_nodes), "logical_qku_nodes": len(logical),
        "logical_node_sha256": hashlib.sha256(("\n".join(sorted(logical)) + "\n").encode("utf-8")).hexdigest(),
        "records": records,
    }


def _verify_hosted_checkout(repo_root: Path, identity: dict[str, str]) -> None:
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo_root, capture_output=True, check=False)
    if head.returncode != 0 or head.stdout.strip() != identity["GITHUB_SHA"].encode("ascii"):
        raise ValueError("hosted checkout differs from the original Actions commit")
    status = subprocess.run(
        ["git", "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=no", "--ignore-submodules=none"],
        cwd=repo_root, capture_output=True, check=False,
    )
    if status.returncode != 0 or status.stdout:
        raise ValueError("hosted checkout must have clean tracked files and index")


def _hosted_python_path(executable: str) -> PureWindowsPath:
    if type(executable) is not str:
        raise ValueError("hosted command lacks the Windows Python interpreter")
    path = PureWindowsPath(executable)
    if not path.is_absolute() or path.name.lower() != "python.exe" or ".." in path.parts:
        raise ValueError("hosted command lacks the Windows Python interpreter")
    return path


def _portable_hosted_argv(argv: Sequence[str], *, roots: dict[str, str] | None = None,
                          python_path: PureWindowsPath | None = None) -> tuple[str, ...]:
    if not argv:
        raise ValueError("hosted command lacks an interpreter")
    executable = "git" if argv[0] == "git" else "python"
    if roots is not None and executable == "python" and _hosted_python_path(argv[0]) != python_path:
        raise ValueError("hosted command used a different Python interpreter")
    output = [executable]
    for index, arg in enumerate(argv[1:], start=1):
        if index == 2 and argv[1] == "-c":
            output.append(arg)
            continue
        transformed = _normal_path(arg)
        for actual, placeholder in (roots or {}).items():
            if transformed == actual or transformed.startswith(actual + "/"):
                transformed = placeholder + transformed[len(actual):]
                break
        output.append(transformed)
    return tuple(output)


def _checked_hosted_command_roots(native: dict[str, object]) -> dict[str, str]:
    paths = native.get("paths")
    if type(paths) is not dict or set(paths) != {
        "repo_root", "process_root", "validation_output_root", "pytest_basetemp_root",
    } or not all(type(value) is str for value in paths.values()):
        raise ValueError("hosted native run custody lacks its exact Windows paths")
    repo, process, validation, pytest_root = (
        PureWindowsPath(paths[key]) for key in ("repo_root", "process_root", "validation_output_root", "pytest_basetemp_root")
    )
    if (
        not all(path.is_absolute() and ".." not in path.parts and re.fullmatch(r"[A-Za-z]:", path.drive)
                for path in (repo, process, validation, pytest_root))
        or not re.fullmatch(r"r\d{12}_\d+_\d+", process.name)
        or process == repo or repo in process.parents
        or validation != process / VALIDATION_OUTPUT_DIR_NAME or pytest_root != process / PYTEST_BASETEMP_DIR_NAME
        or any(PureWindowsPath(row["receipt"].get("cwd", "")) != repo for row in native["commands"])
    ):
        raise ValueError("hosted native command paths are outside the owned Windows process roots")
    return {validation.as_posix(): _normal_path(_HOSTED_VALIDATION_OUTPUT),
            pytest_root.as_posix(): _normal_path(_HOSTED_PYTEST_BASETEMP)}


def _registered_hosted_execution_plan(phase: str, branch: str, routed):
    logical = runner.build_phase_commands(phase, _HOSTED_VALIDATION_OUTPUT, _HOSTED_PYTEST_BASETEMP)
    had_predecessor = runner._has_read_only_predecessor_builder(logical)
    logical = runner._filter_foreign_branch_guarded_builders_for_owner_validation(logical, branch=branch)
    read_only_predecessor_omitted = had_predecessor and not runner._has_read_only_predecessor_builder(logical)
    if routed is None:
        expected_router = {
            "routing_policy": "FULL_VALIDATION_NO_CHANGED_AREA_FILTER",
            "phase": phase,
            "full_validation_required": True,
            "full_validation_reason": "changed-area routing inactive for this context",
            "required_command_count": len(logical),
            "required_scripts": [runner._command_script_name(command) for command in logical],
            "skipped_validators": [],
            "fail_closed_reasons": [],
        }
    else:
        expected_router = json.loads(json.dumps(routed.to_json_dict()))
        if not routed.full_validation_required:
            logical = runner._filter_commands_for_router_result(logical, phase=phase, router_result=routed)
    full = expected_router["full_validation_required"]
    logical = runner._with_validation_destinations(
        logical, _HOSTED_VALIDATION_OUTPUT, branch=branch, full_validation_route=full,
        read_only_predecessor_omitted=read_only_predecessor_omitted,
    )
    physical = runner.project_hosted_qku_partition(phase, logical, _HOSTED_PYTEST_BASETEMP) if full else logical
    return runner._prepare_execution_plan(physical), len(logical), expected_router


def validate_hosted_artifacts(repo_root: Path, artifact_root: Path, phases: Sequence[str]) -> dict[str, object]:
    identity = _qku_hosted_identity()
    _verify_hosted_checkout(repo_root, identity)
    event = identity["GITHUB_EVENT_NAME"]
    branch = current_branch_context(repo_root).branch
    changed_files = semantic_candidate_paths(classify_repository_changes(repo_root))
    routed = runner._router_result_for_current_context(
        repo_root, changed_files=changed_files, base_ref=None, head_ref=None, force_full=False, manual_mode="",
    ) if runner._changed_area_routing_active(validation_mode="auto", changed_files=changed_files) else None
    if routed is not None and routed.fail_closed_reasons:
        raise ValueError("independent hosted PR route fails closed")
    expected_directories = {f"validation-{kind}-{phase}" for phase in phases for kind in ("timing", "router")}
    if {entry.name for entry in artifact_root.iterdir() if entry.name.startswith("validation-")} != expected_directories:
        raise ValueError("hosted timing and router artifact roster differs from the required phases")
    states = {}
    native_phases = {}
    counts = {}
    for phase in phases:
        native, router, timing_entries = _hosted_native_commands(artifact_root, phase, identity)
        plan = router.get("hosted_qku_partition")
        if type(plan) is not dict or plan.get("schema_version") != 1 or type(plan.get("enabled")) is not bool:
            raise ValueError(f"missing hosted QKU partition decision for {phase}")
        expected, original_count, expected_router = _registered_hosted_execution_plan(phase, branch, routed)
        if {key: value for key, value in router.items() if key != "hosted_qku_partition"} != expected_router:
            raise ValueError(f"hosted router report differs from the independently resolved {event} route for {phase}")
        enabled = plan["enabled"]
        if enabled != router["full_validation_required"]:
            raise ValueError(f"hosted QKU partition cannot override the primary validation route: {phase}")
        expected_scope = runner.QKU_HOST_PHASE_SCOPES.get(phase) if enabled else None
        removed = enabled and phase == "pytest-shard-8"
        logical, physical = plan.get("logical_command_count"), plan.get("physical_command_count")
        if (
            plan.get("scope") != expected_scope or plan.get("removed_logical_qku_root") is not removed
            or type(logical) is not int or logical < 1 or logical != original_count or type(physical) is not int
            or physical != logical + int(expected_scope is not None) - int(removed)
            or len(native["commands"]) != physical or len(expected) != physical
        ):
            raise ValueError(f"hosted QKU physical command count or part differs for {phase}")
        recognized = [
            scope for row in native["commands"]
            if (scope := runner.qku_pytest_command_scope(row["argv"])) is not None
        ]
        if recognized != ([expected_scope] if expected_scope else []):
            raise ValueError(f"actual QKU command roster differs for {phase}")
        if enabled and any(
            runner._is_exact_qku_root_pytest_command(row["argv"])
            and runner.qku_pytest_command_scope(row["argv"]) is None for row in native["commands"]
        ):
            raise ValueError(f"unpartitioned QKU root command retained on {phase}")
        roots = _checked_hosted_command_roots(native)
        python_path = _hosted_python_path(native["python_executable"])
        if [_portable_hosted_argv(row["receipt"]["argv"], roots=roots, python_path=python_path) for row in native["commands"]] != [
            _portable_hosted_argv(entry.execution_argv) for entry in expected
        ]:
            raise ValueError(f"hosted phase {phase} changed a required command or its original order")
        if [_portable_hosted_argv(row["command"], roots=roots, python_path=python_path) for row in timing_entries] != [
            _portable_hosted_argv(entry.timing_identity_argv) for entry in expected
        ]:
            raise ValueError(f"hosted phase {phase} timing display differs from the original registered commands")
        states[phase] = enabled
        counts[phase] = {"logical": logical, "physical": physical}
        native_phases[phase] = native
    if len(set(states.values())) != 1:
        raise ValueError("hosted phases disagree about full validation and QKU sharding")
    if len({row["native_run_id"] for row in native_phases.values()}) != len(phases):
        raise ValueError("hosted phases share a native run identity")
    enabled = next(iter(states.values()))
    if not enabled and (
        identity["GITHUB_EVENT_NAME"] == "push" or os.environ.get("QTT_FORCE_FULL_VALIDATION") == "1"
    ):
        raise ValueError("full hosted validation cannot report a reduced QKU route")
    part_hosts = {scope: phase for phase, scope in runner.QKU_HOST_PHASE_SCOPES.items()} if enabled else {}
    evidence_root = [entry for phase in phases for entry in (artifact_root / f"validation-timing-{phase}").glob("qku-*")]
    expected_evidence = {
        (artifact_root / f"validation-timing-{phase}" / f"{_QKU_PART_PREFIX}{scope}{suffix}")
        for scope, phase in part_hosts.items() for suffix in (".json", ".stdout.bin")
    }
    if enabled:
        directory = artifact_root / f"validation-timing-{part_hosts[runner.QKU_REMAINDER_SCOPE]}"
        expected_evidence.update(directory / name for name in (_QKU_COLLECTION_FILE, _QKU_COLLECTION_STREAM))
    if set(evidence_root) != expected_evidence:
        raise ValueError("unexpected or missing QKU hosted artifact sidecars")
    coverage = validate_hosted_qku_coverage(
        artifact_root, part_hosts=part_hosts, exact_nodes=runner.QKU_SCOPE_NODE_IDS, identity=identity,
        native_phases=native_phases,
    ) if enabled else None
    return {
        "qku_partition_enabled": enabled, "windows_jobs": len(phases), "logical_command_count": sum(
            row["logical"] for row in counts.values()
        ), "physical_command_count": sum(row["physical"] for row in counts.values()),
        "coverage": coverage,
    }


def validate_artifacts(artifact_root: Path, expected_phases: Sequence[str]) -> list[str]:
    failures: list[str] = []
    if not artifact_root.exists():
        return [f"VAL1_ARTIFACT_ROOT_MISSING: {_normal_path(artifact_root)}"]
    for phase in expected_phases:
        timing_name = f"validation-timing-{phase}"
        router_name = f"validation-router-{phase}"
        if not _json_artifact_exists(artifact_root, timing_name, phase):
            failures.append(f"VAL1_TIMING_ARTIFACT_MISSING: {phase}")
        if not _json_artifact_exists(artifact_root, router_name, phase):
            failures.append(f"VAL1_ROUTER_ARTIFACT_MISSING: {phase}")
    return failures


def common_report_fields(repo_root: Path) -> dict[str, object]:
    parity = deterministic_shard_parity(repo_root)
    workflow_failures = _workflow_checks(repo_root)
    readability = readability_records(repo_root)
    readability_failures = [
        record.path for record in readability if not record.pass_
    ]
    agent_diff_paths = _agent_orch_generated_diff_paths(repo_root)
    failed = bool(
        workflow_failures
        or readability_failures
        or agent_diff_paths
        or parity["coverage_parity_state"] != "pass"
    )
    return {
        "producer": "tools/build_pr169_val1.py",
        "validator": "tools/validate_pr169_val1.py",
        "generated_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "baseline_workflow_ref": BASELINE_WORKFLOW_REF,
        "baseline_slowest_phase": OLD_SLOW_PHASE,
        "baseline_slowest_phase_minutes_or_unknown": BASELINE_SLOWEST_PHASE_MINUTES,
        "baseline_timing_source": BASELINE_TIMING_SOURCE,
        "workflow_wall_clock_minutes_or_unknown": BASELINE_WORKFLOW_WALL_CLOCK_MINUTES,
        "job_duration_minutes_or_unknown": BASELINE_JOB_DURATION_MINUTES,
        "setup_dependency_minutes_or_unknown": 2.35,
        "validation_command_minutes_or_unknown": BASELINE_VALIDATION_COMMAND_MINUTES,
        "queue_wait_minutes_or_unknown": None,
        "artifact_upload_download_minutes_or_unknown": None,
        "new_shard_phases": parity["new_shard_phases"],
        "new_shard_count": parity["new_shard_count"],
        "old_phase_to_new_phase_map": parity["old_phase_to_new_phase_map"],
        "new_shard_command_ranges": parity["new_shard_command_ranges"],
        "coverage_parity_state": parity["coverage_parity_state"],
        "dropped_selector_count": parity["dropped_selector_count"],
        "duplicate_selector_count": parity["duplicate_selector_count"],
        "timing_artifact_upload_enabled": not any(
            failure.startswith("WORKFLOW_TIMING_ARTIFACT")
            or failure.startswith("WORKFLOW_ROUTER_ARTIFACT")
            or failure == "WORKFLOW_ARTIFACT_UPLOAD_NOT_ALWAYS"
            for failure in workflow_failures
        ),
        "timing_artifact_aggregation_enabled": not any(
            failure.startswith("WORKFLOW_DOWNLOAD")
            or failure == "WORKFLOW_VAL1_ARTIFACT_AGGREGATOR_MISSING"
            for failure in workflow_failures
        ),
        "workflow_yaml_readability_fixed": False,
        "python_readability_fixed": False,
        "readability_guard_enabled": True,
        "hidden_bidi_control_guard_enabled": True,
        "validation_weakened": False,
        "trading_semantic_change": False,
        "qku_formula_semantic_change": False,
        "agent_orch_generated_semantic_change": bool(agent_diff_paths),
        "runtime_authority_change": False,
        "paper_live_execution_change": False,
        "agent_orch_generated_semantic_diff_count": len(agent_diff_paths),
        "hidden_test_deselection_created": False,
        "source_truth_change": False,
        "qtt_sha_authority_change": False,
        "pass": not failed,
        "fail_closed_reasons": [
            *workflow_failures,
            *[f"READABILITY_GUARD_FAIL: {path}" for path in readability_failures],
            *[
                f"AGENT_ORCH1_GENERATED_DIFF: {path}"
                for path in agent_diff_paths
            ],
            *(
                []
                if parity["coverage_parity_state"] == "pass"
                else ["DETERMINISTIC_SHARD_PARITY_FAIL"]
            ),
        ],
    }


def build_report_payloads(repo_root: Path) -> dict[str, dict[str, object]]:
    common = common_report_fields(repo_root)
    parity = deterministic_shard_parity(repo_root)
    readability = readability_records(repo_root)
    report_names = list(REQUIRED_REPORT_NAMES)
    payloads: dict[str, dict[str, object]] = {}
    payloads["manifest.json"] = {
        **common,
        "report_id": "pr169_val1_manifest",
        "reports": report_names,
        "owned_generated_prefix": _normal_path(REPORT_DIR),
    }
    payloads["shards.report.json"] = {
        **common,
        "report_id": "pr169_val1_shards",
        "old_slow_phase": OLD_SLOW_PHASE,
        "deterministic_compatibility_alias": parity[
            "deterministic_compatibility_alias"
        ],
        "old_command_count": parity["old_command_count"],
        "new_command_count": parity["new_command_count"],
        "old_command_digest": parity["old_command_digest"],
        "new_command_digest": parity["new_command_digest"],
    }
    payloads["timing.report.json"] = {
        **common,
        "report_id": "pr169_val1_timing",
        "timing_inconclusive": True,
        "speedup_unproven_until_pr_ci": True,
        "baseline_pull_request_run_id": 29013998571,
        "baseline_main_run_id": 29016781546,
        "baseline_slowest_job": "Validation Shard (tools-generated-artifacts)",
    }
    payloads["parity.report.json"] = {
        **common,
        "report_id": "pr169_val1_parity",
        "old_command_digest": parity["old_command_digest"],
        "new_command_digest": parity["new_command_digest"],
        "added_selector_count": parity["added_selector_count"],
    }
    payloads["readability.report.json"] = {
        **common,
        "report_id": "pr169_val1_readability",
        "critical_files": [
            {
                "path": record.path,
                "line_count": record.line_count,
                "max_line_length": record.max_line_length,
                "hidden_bidi_control_chars": list(record.hidden_bidi_control_chars),
                "many_defs_or_classes_on_one_line": record.many_defs_or_classes_on_one_line,
                "semicolon_statement_lines": record.semicolon_statement_lines,
                "minified": record.minified,
                "pass": record.pass_,
            }
            for record in readability
        ],
    }
    payloads["acceptance.report.json"] = {
        **common,
        "report_id": "pr169_val1_acceptance",
        "acceptance_state": "pass" if common["pass"] else "fail",
        "do_not_start_paper_loop": True,
    }
    return payloads


def _validate_reports(repo_root: Path) -> list[str]:
    failures: list[str] = []
    report_dir = repo_root / REPORT_DIR
    payloads = build_report_payloads(repo_root)
    for name in REQUIRED_REPORT_NAMES:
        path = report_dir / name
        if not path.exists():
            failures.append(f"VAL1_REPORT_MISSING: {_normal_path(path.relative_to(repo_root))}")
            continue
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            failures.append(f"VAL1_REPORT_INVALID_JSON: {name}: {exc}")
            continue
        if current.get("report_id") != payloads[name]["report_id"]:
            failures.append(f"VAL1_REPORT_ID_MISMATCH: {name}")
        if current.get("pass") is not True:
            failures.append(f"VAL1_REPORT_NOT_PASSING: {name}")
    unexpected = sorted(
        path.name
        for path in report_dir.glob("*")
        if path.is_file() and path.name not in REQUIRED_REPORT_NAMES
    )
    for name in unexpected:
        failures.append(f"VAL1_UNEXPECTED_REPORT: {name}")
    return failures


def validate(repo_root: Path, artifact_root: Path | None = None) -> list[str]:
    failures: list[str] = []
    common = common_report_fields(repo_root)
    failures.extend(str(reason) for reason in common["fail_closed_reasons"])
    failures.extend(_validate_reports(repo_root))
    if artifact_root is not None:
        failures.extend(validate_artifacts(artifact_root, runner.ORDERED_PHASES))
    return failures


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--artifact-root", type=Path)
    parser.add_argument("--hosted", action="store_true")
    args = parser.parse_args(argv)

    repo_root = args.repo_root.resolve()
    artifact_root = args.artifact_root
    if artifact_root is not None and not artifact_root.is_absolute():
        artifact_root = repo_root / artifact_root
    failures = validate(repo_root, artifact_root)
    if args.hosted:
        if artifact_root is None:
            parser.error("--hosted requires --artifact-root")
        if not failures:
            try:
                hosted = validate_hosted_artifacts(repo_root, artifact_root, runner.ORDERED_PHASES)
            except (OSError, UnicodeError, ValidationReliabilityError, ValueError) as exc:
                failures.append(f"VAL1_HOSTED_EVIDENCE_INVALID: {exc}")
            else:
                coverage = hosted.pop("coverage")
                if coverage is not None:
                    hosted["coverage"] = {key: value for key, value in coverage.items() if key != "records"}
                print("QTT_HOSTED_QKU_COVERAGE " + json.dumps(hosted, sort_keys=True))
    if failures:
        for failure in failures:
            print(f"QTT_PR169_VAL1_FAIL {failure}", file=sys.stderr)
        return 1
    print(SUCCESS_MARKER)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
