"""Single-attempt experiment for ordinal 20 of the LP05 Windows shard 8."""

from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import symtable
import sys
from urllib.request import Request, urlopen

BASELINE = "980c8ba12a9caf1e7aedc919518b92bcae4f34ee"
TREE = "81aa6afadf7a28c6c1b939fd8aa42e986cca89eb"
BRANCH = "ci-pilot-lp06-shard8-36"
PHASE = "pytest-shard-8"
QKU_ROOT = "tests/stage1_prediction_markets/qku_computation_control_plane"
TARGET = QKU_ROOT + "/tranche_f/test_replay_paper_evidence_matrix.py"
NODE_SHA256 = "1717f26816e8ee86eb23c07558077967c6619df8d24f529f3eb975daa06b947a"
TEST_SOURCE_SHA256 = "30da828727b2708844ff856971c806e5460a82a54d5a05b5cb139218a2d9518f"
ORIGINAL_ROSTER_SHA256 = "40e28d5679fbbeeeb77d452ccb34851300a90d0a26a1f3eefe4ffec89e9cf244"
ORDINAL_20_SHA256 = "55367423add3a5ca7a19b020c1e21fb91c8183a03d6ddb0303630acd0dab9eff"
INPUT_TEST = "test_input_lock_and_lane_contract_matrix"
REVIEW_TEST = "test_independent_review_and_no_effect_matrix"
GROUPS = {
    "qku-remainder": (20,),
    "input-1": (20,),
    "input-2": (20,),
    "input-3": (20,),
    "review-1": (20,),
    "review-2": (20,),
    "review-3": (20,),
}
FRAGMENTS = {
    "input-1": (INPUT_TEST, 695, 736),
    "input-2": (INPUT_TEST, 737, 768),
    "input-3": (INPUT_TEST, 769, 808),
    "review-1": (REVIEW_TEST, 17298, 17314),
    "review-2": (REVIEW_TEST, 17315, 17336),
    "review-3": (REVIEW_TEST, 17337, 17364),
}
HEAVY = {TARGET + "::" + name for name in (INPUT_TEST, REVIEW_TEST)}
JOB_PREFIX = "Shard 8 Pilot ("


def require(condition, problem):
    if not condition:
        raise RuntimeError(problem)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, record):
    with Path(path).open("x", encoding="utf-8", newline="\n") as output:
        json.dump(record, output, indent=2, sort_keys=True)
        output.write("\n")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def node_digest(nodes):
    return sha256(("\n".join(sorted(nodes)) + "\n").encode("utf-8")).hexdigest()


def command_identity(argv):
    require(len(argv) >= 6 and argv[-2] == "--basetemp", "Unexpected registered pytest argv")
    return [part.replace("\\", "/") for part in argv[1:-1]]


def roster_digest(commands):
    return sha256(json.dumps(commands, separators=(",", ":")).encode("utf-8")).hexdigest()


def body_digest(nodes):
    return sha256("\n".join(ast.dump(node) for node in nodes).encode("utf-8")).hexdigest()


def prove_fragment_partition(repo):
    source_path = repo / TARGET
    source = source_path.read_bytes()
    require(sha256(source).hexdigest() == TEST_SOURCE_SHA256, "Pinned test source bytes changed")
    module = ast.parse(source, filename=str(source_path))
    definitions = {
        node.name: node
        for node in module.body
        if isinstance(node, ast.FunctionDef) and TARGET + "::" + node.name in HEAVY
    }
    require(set(definitions) == {INPUT_TEST, REVIEW_TEST}, "Pinned target definitions are missing")
    proof = {}
    for name, original in definitions.items():
        require(
            not original.decorator_list and [arg.arg for arg in original.args.args] == ["tmp_path"],
            "Original test fixture signature changed",
        )
        original_body = original.body
        original_symbols = symtable.symtable(ast.unparse(original), TARGET, "exec").get_children()[0]
        original_locals = {symbol.get_name() for symbol in original_symbols.get_symbols() if symbol.is_local()}
        pieces = {}
        reconstructed = []
        for group, (owner, first, last) in FRAGMENTS.items():
            if owner != name:
                continue
            statements = [node for node in original_body if first <= node.lineno and node.end_lineno <= last]
            require(
                statements and statements[0].lineno == first and statements[-1].end_lineno == last,
                f"{group} cuts a statement or no longer covers its specified interval",
            )
            fragment = deepcopy(original)
            fragment.body = statements
            symbols = symtable.symtable(ast.unparse(fragment), TARGET, "exec").get_children()[0]
            sibling_locals = {
                symbol.get_name() for symbol in symbols.get_symbols() if symbol.is_global()
            } & original_locals
            require(not sibling_locals, f"{group} depends on sibling locals {sibling_locals}")
            reconstructed.extend(statements)
            pieces[group] = (
                fragment,
                {
                    "node_id": TARGET + "::" + name,
                    "lines": [first, last],
                    "statement_count": len(statements),
                    "body_sha256": body_digest(statements),
                    "original_body_sha256": body_digest(original_body),
                    "original_statement_count": len(original_body),
                    "source_sha256": TEST_SOURCE_SHA256,
                },
            )
        require(
            reconstructed == original_body and body_digest(reconstructed) == body_digest(original_body),
            f"{name} fragment reassembly differs from its complete original AST",
        )
        proof.update(pieces)
    require(set(proof) == set(FRAGMENTS), "Incomplete fragment partition")
    return proof


# Pytest imports this module by name only for the seven ordinal-20 invocations.
_collected = []
_selected = []
_fragment_proof = None
_fragment_invocations = 0
_reports = defaultdict(dict)


def pytest_configure(config):
    # Keep the diagnostic plugin out of any pytest process a test starts.
    expected = os.environ.pop("LP06_SHARD8_PYTEST_ADDOPTS", None)
    if expected is not None:
        require(os.environ.pop("PYTEST_ADDOPTS", None) == expected, "Diagnostic pytest options drifted")
    require(not sys.flags.optimize, "The pilot must execute original assertions")


def pytest_collection_modifyitems(config, items):
    global _collected, _selected, _fragment_proof
    group = os.environ["LP06_SHARD8_GROUP"]
    _collected = [item.nodeid.replace("\\", "/") for item in items]
    require(len(_collected) == len(set(_collected)) == 425, "Original QKU collection is incomplete")
    require(node_digest(_collected) == NODE_SHA256 and HEAVY <= set(_collected), "Original QKU node digest drift")
    proof = prove_fragment_partition(Path.cwd())
    wanted = HEAVY if group == "qku-remainder" else {proof[group][1]["node_id"]}
    retained = [
        item for item, node in zip(items, _collected, strict=True)
        if (node not in wanted if group == "qku-remainder" else node in wanted)
    ]
    _selected = [item.nodeid.replace("\\", "/") for item in retained]
    deselected = [item for item in items if item not in retained]
    if group != "qku-remainder":
        require(len(retained) == 1, "Expected exactly one original heavy test node")
        item = retained[0]
        fragment, _fragment_proof = proof[group]
        original = item.obj
        require(
            original.__name__ == fragment.name
            and Path(original.__code__.co_filename).resolve() == (Path.cwd() / TARGET).resolve(),
            "Selected pytest function is not the verified baseline source",
        )
        namespace = {}
        ast_module = ast.fix_missing_locations(ast.Module(body=[fragment], type_ignores=[]))
        exec(compile(ast_module, original.__code__.co_filename, "exec"), original.__globals__, namespace)
        function = namespace[fragment.name]

        def run_fragment(tmp_path):
            global _fragment_invocations
            _fragment_invocations += 1
            function(tmp_path)

        item.obj = run_fragment
    items[:] = retained
    if deselected:
        config.hook.pytest_deselected(items=deselected)


def pytest_runtest_logreport(report):
    node = report.nodeid.replace("\\", "/")
    when = report.when
    require(when not in _reports[node], "Repeated pytest leaf execution")
    _reports[node][when] = report.outcome


def pytest_sessionfinish(session, exitstatus):
    group = os.environ["LP06_SHARD8_GROUP"]
    collect_only = bool(session.config.option.collectonly)
    expected_invocations = int(group != "qku-remainder" and not collect_only)
    successful = (
        exitstatus == 0
        and set(_selected) == set(_reports)
        and all(steps == {"setup": "passed", "call": "passed", "teardown": "passed"} for steps in _reports.values())
        and _fragment_invocations == expected_invocations
    )
    if collect_only:
        successful = exitstatus == 0 and bool(_selected) and not _reports and _fragment_invocations == 0
    record = {
        "group": group,
        "collected_count": len(_collected),
        "collected_node_sha256": node_digest(_collected),
        "selected": _selected,
        "reports": dict(_reports),
        "fragment": _fragment_proof,
        "fragment_invocations": _fragment_invocations,
        "collection_only": collect_only,
        "success": successful,
    }
    write_json(os.environ["LP06_SHARD8_LEAVES"], record)
    if not successful:
        session.exitstatus = 1


def baseline_identity():
    require(git("rev-parse", "HEAD") == BASELINE, "Windows job is not running the pinned protected-main checkout")
    require(git("rev-parse", "HEAD^{tree}") == TREE, "Windows job baseline tree changed")
    require(git("symbolic-ref", "--short", "HEAD") == "main", "Windows job is not on local main")
    require(not git("status", "--porcelain", "--untracked-files=all"), "Pinned checkout is dirty")


def run_slice(group, out, custody, *, process_parent=None):
    from tools import run_validation_gates as runner

    ordinals = GROUPS[group]
    original_publish = runner._publish_active_plan_provenance
    original_run = runner.run_commands
    original_resolve = runner.resolve_validation_run_paths
    chosen = ()
    full = ()

    def capture_owned_paths(*args, **kwargs):
        resolved = original_resolve(*args, **kwargs)
        require(not custody, "More than one native run root was allocated")
        custody.append(resolved[0].evidence_root)
        return resolved

    def publish(phase, execution_plan):
        nonlocal full, chosen
        require(not full and phase == PHASE and len(execution_plan) == 20, "Unexpected registered shard roster")
        full = tuple(execution_plan)
        require(
            full[19].qku_root_import_adapter_applied and QKU_ROOT in full[19].registered_argv,
            "Registered ordinal 20 differs from the complete canonical QKU command",
        )
        require(
            roster_digest([command_identity(entry.registered_argv) for entry in full]) == ORIGINAL_ROSTER_SHA256,
            "Registered argv differ from the original LP05 hosted timing receipts",
        )
        chosen = tuple(full[n - 1] for n in ordinals)
        deadline_root = runner._RUN_COMMANDS_ACTIVE_PATHS.pytest_basetemp_root
        require(
            runner._st12h_command_contract(chosen[0].execution_argv, owned_pytest_basetemp=deadline_root)
            == (14400, ()),
            "Canonical QKU deadline custody changed",
        )
        original_publish(phase, chosen)

    def select(commands, repo_root=None, **kwargs):
        require(
            tuple(kwargs["execution_plan"]) == full
            and tuple(map(tuple, commands)) == tuple(entry.registered_argv for entry in full)
            and bool(chosen),
            "Execution plan differs from the verified register",
        )
        kwargs["execution_plan"] = chosen
        return original_run(tuple(entry.registered_argv for entry in chosen), repo_root=repo_root, **kwargs)

    require(not os.environ.get("PYTEST_ADDOPTS"), "Unexpected ambient pytest options")
    pytest_options = "-p lp06_shard8_pilot " + shlex.quote(f"--junitxml={out / 'junit.xml'}")
    helper_dir = str(Path(__file__).resolve().parent)
    existing_path = os.environ.get("PYTHONPATH")
    diagnostic_env = {
        "PYTEST_ADDOPTS": pytest_options,
        "LP06_SHARD8_PYTEST_ADDOPTS": pytest_options,
        "LP06_SHARD8_GROUP": group,
        "LP06_SHARD8_LEAVES": str(out / "pytest-leaves.json"),
        "PYTHONPATH": helper_dir if not existing_path else helper_dir + os.pathsep + existing_path,
    }
    previous_env = {key: os.environ.get(key) for key in diagnostic_env}
    os.environ.update(diagnostic_env)
    runner.resolve_validation_run_paths = capture_owned_paths
    runner._publish_active_plan_provenance = publish
    runner.run_commands = select
    arguments = [
        "--phase", PHASE, "--validation-mode", "full", "--timing-report",
        str(out / "timing.json"), "--router-report", str(out / "router.json"),
    ]
    if process_parent is not None:
        arguments.extend(("--process-root", str(process_parent)))
    try:
        exitcode = runner.main(arguments)
    finally:
        runner.resolve_validation_run_paths = original_resolve
        runner._publish_active_plan_provenance = original_publish
        runner.run_commands = original_run
        for key, old in previous_env.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
    return exitcode, chosen


def verify_native(repo, directory, chosen):
    from tools.validation_reliability import (
        CommandExecutionReceiptV1, ValidationCompletionReceiptV1, _nested_pytest_command,
        _read_evidence_json, _require_direct_regular_evidence_file, command_receipt_file_indexes,
        command_terminal_custody_proven, validate_published_completion_receipt,
    )

    record = _read_evidence_json(directory, "run.json")
    run_id, paths = record["run_id"], record["paths"]
    target = Path(paths["cleanup_target"])
    require(
        record["phase"] == PHASE and Path(paths["repo_root"]) == repo
        and directory.name == run_id + ".evidence" and paths["run_id"] == run_id
        and Path(paths["evidence_root"]) == directory and target.parent == directory.parent
        and target == Path(paths["process_root"]),
        "Process root ownership is inconsistent",
    )
    try:
        target.lstat()
    except FileNotFoundError:
        pass
    else:
        raise RuntimeError("Native process root was not removed")
    receipt = ValidationCompletionReceiptV1(**_read_evidence_json(directory, "completion.json"))
    validate_published_completion_receipt(directory, receipt)
    cleanup = _read_evidence_json(directory, "cleanup.json")
    require(
        receipt.run_id == run_id and receipt.phase == PHASE and receipt.final_state == "PASS"
        and receipt.command_count_planned == receipt.command_count_started == receipt.command_count_completed == len(chosen)
        and receipt.text_integrity_preflight_state == "PASS" and receipt.first_failed_command_index_or_null is None
        and cleanup["run_id"] == run_id and Path(cleanup["cleanup_target"]) == target
        and cleanup["cleanup_state"] == receipt.process_root_cleanup_state
        and receipt.process_root_cleanup_state.startswith("PASS_REMOVED_EXACT_RUN_ROOT"),
        "Native completion or exact process-root cleanup failed",
    )
    indexed = tuple(range(1, len(chosen) + 1))
    nested = sorted(directory.glob("nested-pytest-*"))
    require(command_receipt_file_indexes(directory) == indexed, "Outer receipt roster drift")
    expected_nested = Counter()
    actual_nested = Counter()
    streams = {}
    for folder in (directory, *nested):
        outer = folder == directory
        require(
            outer or (not folder.is_symlink() and not folder.is_junction()
                      and re.fullmatch(r"nested-pytest-\d+-\d+", folder.name)
                      and command_receipt_file_indexes(folder) == (1,)),
            "Unexpected nested native receipt directory",
        )
        for index in indexed if outer else (1,):
            command = CommandExecutionReceiptV1(**_read_evidence_json(folder, f"command-{index}.json"))
            terminal = command_terminal_custody_proven(command) if outer else (
                command.termination_state == "DELEGATED_TO_AUTHENTICATED_OUTER;PIPES:EOF"
            )
            require(
                terminal and command.run_id == run_id and command.command_index == index
                and command.pid is not None and command.phase == (PHASE if outer else "nested-pytest")
                and Path(command.cwd) == repo and command.native_exit_code == 0 and command.failure_class is None,
                "Native command did not prove successful terminal custody",
            )
            if outer:
                require(tuple(command.argv) == chosen[index - 1].execution_argv, "Executed argv drift")
                expected_nested[_nested_pytest_command(command.argv, repo)] += 1
            else:
                actual_nested[tuple(command.argv)] += 1
            for stream in ("stdout", "stderr"):
                path, info = _require_direct_regular_evidence_file(folder, f"command-{index}.{stream}.bin")
                require(
                    Path(getattr(command, stream + "_path")) == path
                    and getattr(command, stream + "_byte_count") == info.st_size,
                    "Native stream differs from its receipt",
                )
                with path.open("rb") as handle:
                    digest = file_digest(handle, "sha256").hexdigest()
                streams[path.relative_to(directory).as_posix()] = {"size": info.st_size, "sha256": digest}
    require(
        None not in expected_nested and actual_nested == expected_nested,
        "Native nested pytest roster is incomplete or different from supervised argv",
    )
    return run_id, streams


def github_identity():
    return {
        "baseline_commit": BASELINE,
        "baseline_tree": TREE,
        "workflow_commit": os.environ["GITHUB_SHA"],
        "run_id": os.environ["GITHUB_RUN_ID"],
        "run_attempt": os.environ["GITHUB_RUN_ATTEMPT"],
    }


def verify_workflow_context():
    require(
        os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
        and os.environ["GITHUB_REF"] == "refs/heads/" + BRANCH
        and os.environ["GITHUB_RUN_ATTEMPT"] == "1",
        "Only an original manually dispatched pilot branch run is authorized",
    )


def checked_group(group, out, *, process_parent=None):
    repo = Path.cwd().resolve()
    baseline_identity()
    sys.path.insert(0, str(repo))
    out.mkdir()
    custody = []
    try:
        exitcode, chosen = run_slice(group, out, custody, process_parent=process_parent)
        require(exitcode == 0 and len(custody) == 1, f"{group} native validation failed with exit {exitcode}")
        run_id, streams = verify_native(repo, custody[0], chosen)
        baseline_identity()
        timing = read_json(out / "timing.json")
        routing = read_json(out / "router.json")
        require(
            routing["full_validation_required"] is True and routing["required_command_count"] == 20
            and timing["phase"] == PHASE and len(timing["command_entries"]) == len(chosen)
            and all(row["returncode"] == 0 and command_identity(row["command"]) == command_identity(entry.registered_argv)
                    for row, entry in zip(timing["command_entries"], chosen, strict=True)),
            "Router/timing receipt disagrees with native completion",
        )
        leaf_count = verify_leaves(group, out, prove_fragment_partition(repo))
    except Exception as exc:
        write_json(out / "failure.json", {"group": group, "error": str(exc), "success": False})
        raise
    finally:
        if custody and custody[0].is_dir() and not custody[0].is_symlink() and not custody[0].is_junction():
            shutil.copytree(custody[0], out / "native")
    return {
        "schema_version": 1, "group": group, "ordinals": GROUPS[group],
        "command_count": len(chosen), "streams": streams, "native_run_id": run_id,
        "registered_commands": {
            str(ordinal): command_identity(entry.registered_argv)
            for ordinal, entry in zip(GROUPS[group], chosen, strict=True)
        },
        "process_root_absent": True, "leaf_count": leaf_count,
        "selection_transport": "PYTEST_ADDOPTS",
        "finished_utc": datetime.now(timezone.utc).isoformat(),
        "success": True,
    }


def run_group(group, out):
    verify_workflow_context()
    validation = checked_group(group, out)
    write_json(out / "receipt.json", {**github_identity(), **validation})


def verify_leaves(group, out, proof):
    from xml.etree import ElementTree

    report = read_json(out / "pytest-leaves.json")
    selected = report["selected"]
    expected = 423 if group == "qku-remainder" else 1
    require(
        report["group"] == group and report["success"] is True and report["collection_only"] is False
        and report["collected_count"] == 425 and report["collected_node_sha256"] == NODE_SHA256
        and len(selected) == len(set(selected)) == expected and set(selected) == set(report["reports"])
        and all(row == {"setup": "passed", "call": "passed", "teardown": "passed"} for row in report["reports"].values()),
        "QKU leaf completion did not match the exact selected roster",
    )
    require(
        (report["fragment"] is None and report["fragment_invocations"] == 0 and not HEAVY.intersection(selected))
        if group == "qku-remainder" else
        (report["fragment"] == proof[group][1] and report["fragment_invocations"] == 1
         and selected == [proof[group][1]["node_id"]]),
        "QKU executed fragment differs from its pinned body",
    )
    suites = ElementTree.parse(out / "junit.xml").getroot()
    cases = suites.findall(".//testcase")
    require(
        len(cases) == expected and all(
            case.find(tag) is None for case in cases for tag in ("failure", "error", "skipped")
        ),
        "JUnit did not attest successful selected leaves",
    )
    return len(selected)


def github_jobs():
    endpoint = (
        f"{os.environ['GITHUB_API_URL']}/repos/{os.environ['GITHUB_REPOSITORY']}"
        f"/actions/runs/{os.environ['GITHUB_RUN_ID']}/attempts/{os.environ['GITHUB_RUN_ATTEMPT']}/jobs?per_page=100"
    )
    request = Request(endpoint, headers={
        "Authorization": "Bearer " + os.environ["GH_TOKEN"],
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def reconcile(artifacts, out, baseline_repo):
    verify_workflow_context()
    out.mkdir()
    jobs = github_jobs()
    write_json(out / "jobs.json", jobs)
    selected = [job for job in jobs["jobs"] if job["name"].startswith(JOB_PREFIX)]
    observed = {job["name"][len(JOB_PREFIX):-1]: job for job in selected}
    require(set(observed) == set(GROUPS) and len(selected) == len(GROUPS), "GitHub pilot job roster does not match")
    durations = {}
    for group, job in observed.items():
        require(
            job["status"] == "completed" and job["conclusion"] == "success"
            and job["head_sha"] == os.environ["GITHUB_SHA"]
            and str(job["run_attempt"]) == os.environ["GITHUB_RUN_ATTEMPT"],
            f"GitHub did not confirm successful pilot attempt for {group}",
        )
        delta = datetime.fromisoformat(job["completed_at"]) - datetime.fromisoformat(job["started_at"])
        durations[group] = delta.total_seconds()
        require(durations[group] > 0, f"GitHub did not return positive elapsed time for {group}")
    proof = prove_fragment_partition(baseline_repo)
    receipts = []
    canonical = []
    registered = {}
    for group, ordinals in GROUPS.items():
        folder = artifacts / ("lp06-shard8-" + group)
        receipt = read_json(folder / "receipt.json")
        require(
            all(receipt[key] == value for key, value in github_identity().items())
            and receipt["group"] == group and tuple(receipt["ordinals"]) == ordinals
            and receipt["command_count"] == len(ordinals) and receipt["success"] is True
            and receipt["process_root_absent"] is True and len(receipt["streams"]) == len(ordinals) * 4,
            f"Artifact receipt does not match group {group}",
        )
        require(set(receipt["registered_commands"]) == {str(n) for n in ordinals}, "Incorrect registered argv roster")
        for ordinal, command in receipt["registered_commands"].items():
            require(registered.setdefault(ordinal, command) == command, "Inconsistent argv for original ordinal")
        for name, stream in receipt["streams"].items():
            require(
                re.fullmatch(r"(?:nested-pytest-\d+-\d+/)?command-\d+\.(?:stdout|stderr)\.bin", name),
                "Invalid retained native stream path",
            )
            path = folder / "native" / name
            require(path.stat().st_size == stream["size"], "Retained stream size mismatch")
            with path.open("rb") as handle:
                require(file_digest(handle, "sha256").hexdigest() == stream["sha256"], "Retained stream digest mismatch")
        require(verify_leaves(group, folder, proof) == receipt["leaf_count"], "QKU leaf count mismatch")
        if group == "qku-remainder":
            canonical.extend(read_json(folder / "pytest-leaves.json")["selected"])
        receipts.append(receipt)
    canonical.extend(sorted(HEAVY))
    require(
        set(registered) == {"20"} and roster_digest([registered["20"]]) == ORDINAL_20_SHA256
        and len(canonical) == len(set(canonical)) == 425 and node_digest(canonical) == NODE_SHA256
        and len({receipt["native_run_id"] for receipt in receipts}) == len(GROUPS),
        "Exact command, canonical QKU leaf, or native-run parity failed",
    )
    maximum = max(durations.values())
    passed = maximum <= 36 * 60
    write_json(out / "reconciliation.json", {
        **github_identity(), "schema_version": 1,
        "ordinals": [20], "canonical_qku_leaves": len(canonical),
        "ordinal_20_argv_sha256": ORDINAL_20_SHA256,
        "canonical_qku_node_sha256": node_digest(canonical), "fragments": {group: row for group, (_, row) in proof.items()},
        "group_job_seconds": durations, "maximum_job_seconds": maximum, "target_job_seconds": 36 * 60,
        "coverage_and_custody_passed": True, "met_target": passed,
    })
    print(f"Shard 8 pilot maximum GitHub Windows job duration was {maximum:.0f}s with a 2160s target.")
    return 0 if passed else 1


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    action = sub.add_parser("run")
    action.add_argument("group", choices=GROUPS)
    action.add_argument("output", type=Path)
    action = sub.add_parser("reconcile")
    action.add_argument("artifacts", type=Path)
    action.add_argument("output", type=Path)
    action.add_argument("baseline_repo", type=Path)
    action = sub.add_parser("prove")
    action.add_argument("baseline_repo", type=Path)
    args = parser.parse_args()
    if args.action == "run":
        run_group(args.group, args.output.resolve())
        return 0
    if args.action == "reconcile":
        return reconcile(args.artifacts, args.output, args.baseline_repo)
    print(json.dumps({group: row for group, (_, row) in prove_fragment_partition(args.baseline_repo).items()},
                     indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
