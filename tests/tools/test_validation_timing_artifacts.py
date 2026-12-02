from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path, PureWindowsPath
import subprocess

import pytest

from tools import run_validation_gates as runner
from tools import validate_pr169_val1 as val1
from tools.validation_reliability import (
    CommandExecutionReceiptV1, SCHEMA_VERSION, STANDALONE_PYTEST_HELPER_PHASE, ValidationCompletionReceiptV1,
)


def test_val1_accepts_downloaded_timing_and_router_artifacts(tmp_path: Path, monkeypatch):
    for phase in runner.ORDERED_PHASES:
        timing_dir = tmp_path / f"validation-timing-{phase}"
        router_dir = tmp_path / f"validation-router-{phase}"
        timing_dir.mkdir()
        router_dir.mkdir()
        (timing_dir / f"{phase}.json").write_text(
            json.dumps({"phase": phase, "total_elapsed_seconds": 1.0}),
            encoding="utf-8",
        )
        (router_dir / f"{phase}.json").write_text(
            json.dumps({"phase": phase, "full_validation_required": True}),
            encoding="utf-8",
        )

    assert val1.validate_artifacts(tmp_path, runner.ORDERED_PHASES) == []
    _check_hosted_evidence(tmp_path, monkeypatch)


def _check_hosted_evidence(tmp_path, monkeypatch):
    repo_root = tmp_path / "checkout"
    repo_root.mkdir()

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Validation Fixture", "-c", "user.email=validation@example.invalid", *args],
            cwd=repo_root, text=True,
        ).strip()

    git("init", "--initial-branch=main")
    removed_note = "docs/notes/removed.md"
    old_note = "docs/notes/original.md"
    new_note = "docs/notes/renamed.md"
    workflow = ".github/workflows/qtt_validation.yml"
    for path, content in (
        (removed_note, b"original note to remove from routing\n"),
        (old_note, b"distinct note moved under a different path\n"),
        (workflow, b"name: Original validation\n"),
    ):
        tracked = repo_root / path
        tracked.parent.mkdir(parents=True, exist_ok=True)
        tracked.write_bytes(content)
    git("add", "--", removed_note, old_note, workflow)
    git("commit", "-m", "Original validation inputs")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    monkeypatch.chdir(repo_root)

    identity = {
        "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_EVENT_NAME": "push",
        "GITHUB_SHA": git("rev-parse", "HEAD"),
    }
    for key, value in identity.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("GITHUB_HEAD_REF", "")
    monkeypatch.setenv("GITHUB_REF_NAME", "main")
    phases = runner.ORDERED_PHASES
    artifact_root = tmp_path / "hosted"
    remainder = runner.QKU_REMAINDER_SCOPE
    hosts = runner.QKU_HOST_PHASE_SCOPES
    nodes = runner.QKU_SCOPE_NODE_IDS
    remaining = f"{runner.ST12A_TEST_ROOT}/test_original.py::test_untouched"
    all_nodes = (remaining, *nodes.values())
    part_reports = {}

    def write_json(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def command_receipt(argv, *, phase, index, run_id, nested=False, stdout_bytes=0):
        return CommandExecutionReceiptV1(
            schema_version=SCHEMA_VERSION, run_id=run_id, phase=phase, command_index=index, argv=tuple(argv),
            cwd=str(tmp_path), pid=10, platform="nt", start_time_utc="2026-12-01T20:00:00Z",
            end_time_utc="2026-12-01T20:00:01Z", elapsed_monotonic_seconds=1.0, native_exit_code=0,
            start_failure_class=None, timeout_seconds_or_null=None, timeout_state="NOT_CONFIGURED",
            termination_state=("DELEGATED_TO_AUTHENTICATED_OUTER;PIPES:EOF" if nested else "TERMINAL:PROVEN;PIPES:EOF"),
            stdout_path=str(tmp_path / "stdout.bin"), stderr_path=str(tmp_path / "stderr.bin"),
            stdout_byte_count=stdout_bytes, stderr_byte_count=0, stdout_required_markers=(),
            stdout_marker_state="PASS", stderr_was_nonempty=False, failure_class=None,
        )

    def write_phase(artifact_root, job_index, phase, *, branch="main", routed=None):
        scope = hosts.get(phase)
        removed = phase == "pytest-shard-8"
        timing_folder = artifact_root / f"validation-timing-{phase}"
        timing_path = timing_folder / f"{phase}.json"
        router_path = artifact_root / f"validation-router-{phase}" / f"{phase}.json"
        execution, logical_count, original_router = val1._registered_hosted_execution_plan(phase, branch, routed)
        physical_count = len(execution)
        run_id = f"run_20261201T200000000000Z_{job_index}_0"
        windows_repo = PureWindowsPath(r"D:\a\qtt\qtt")
        process = PureWindowsPath(r"C:\qttv") / f"r261201200000_{job_index}_0"
        roots = {val1._HOSTED_VALIDATION_OUTPUT.as_posix(): process / "v",
                 val1._HOSTED_PYTEST_BASETEMP.as_posix(): process / "p"}

        def windows_argument(argument):
            for placeholder, native_root in roots.items():
                normalized = str(argument).replace("\\", "/")
                if normalized == placeholder or normalized.startswith(placeholder + "/"):
                    return str(native_root / normalized[len(placeholder):].lstrip("/"))
            return argument

        command_argv = [
            ["git" if command.execution_argv[0] == "git" else r"C:\Python\python.exe",
             *(windows_argument(part) for part in command.execution_argv[1:])]
            for command in execution
        ]
        timing_argv = [
            ["git" if command.timing_identity_argv[0] == "git" else r"C:\Python\python.exe",
             *(windows_argument(part) for part in command.timing_identity_argv[1:])]
            for command in execution
        ]
        receipt = ValidationCompletionReceiptV1(
            run_id=run_id, phase=phase, command_count_planned=physical_count, command_count_started=physical_count,
            command_count_completed=physical_count, terminal_native_exit_code=0, final_state="PASS",
            first_failed_command_index_or_null=None, required_marker_state="PASS",
            evidence_root_state="PRESENT",
            text_integrity_preflight_state="PASS", process_root_cleanup_state="PASS_REMOVED_EXACT_RUN_ROOT",
        )
        commands = tuple(command_receipt(argv, phase=phase, index=index, run_id=run_id)
                         for index, argv in enumerate(command_argv, 1))
        write_json(timing_path, {
            "schema_version": runner.TIMING_SCHEMA_VERSION, "phase": phase, "total_elapsed_seconds": physical_count,
            "command_entries": [{
                "phase": phase, "command_index": row.command_index, "command": argv, "elapsed_seconds": 1.0, "returncode": 0,
            } for row, argv in zip(commands, timing_argv, strict=True)],
        })
        write_json(router_path, {
            **original_router,
            "hosted_qku_partition": {
                "schema_version": 1, "enabled": True, "scope": scope, "removed_logical_qku_root": removed,
                "logical_command_count": logical_count, "physical_command_count": physical_count,
            },
        })
        val1.retain_hosted_native_phase(timing_folder, router_path, phase=phase, receipt=receipt, commands=commands,
                                        python_executable=r"C:\Python\python.exe",
                                        paths={"repo_root": str(windows_repo), "process_root": str(process),
                                               "validation_output_root": str(process / "v"),
                                               "pytest_basetemp_root": str(process / "p")})
        native_path = timing_folder / "native-phase.json"
        portable_native = json.loads(native_path.read_bytes())
        for native_row in portable_native["commands"]:
            native_row["receipt"]["cwd"] = str(windows_repo)
        write_json(native_path, portable_native)
        return timing_folder, run_id, physical_count, command_argv, scope

    def write_qku_evidence(timing_folder, phase, run_id, physical_count, command_argv, scope):
        if scope is None:
            return
        passed = remaining if scope == remainder else nodes[scope]
        raw = f"======= short test summary info =======\nPASSED {passed}\n1 passed in 0.12s\n".encode()
        temporary = tmp_path / f"{scope}.stdout.bin"
        temporary.write_bytes(raw)
        argv = command_argv[-1]
        child = command_receipt(
            [argv[0], "-m", "pytest", *argv[2:]], phase="nested-pytest", index=1,
            run_id=run_id, nested=True, stdout_bytes=len(raw),
        )
        val1.retain_qku_native_part(
            timing_folder, phase=phase, part=scope, run_id=run_id, command_index=physical_count,
            receipt=child, stdout=temporary,
        )
        part_reports[scope] = timing_folder / f"qku-part-{scope}.json"
        if scope == remainder:
            collection = ("\n".join(all_nodes) + "\n7 tests collected in 0.30s\n").encode()
            (timing_folder / "qku-collection.stdout.bin").write_bytes(collection)
            collection_argv = [
                "python", "-B", "tools/run_pytest_fresh_basetemp.py", "--standalone-timeout-seconds", "600",
                runner.ST12A_TEST_ROOT, "--collect-only", "-q", "--import-mode=importlib", "-p",
                "no:cacheprovider", "--basetemp", "/owned/collect",
            ]
            collection_run = "run_20261201T200000000000Z_900_0"
            collection_receipt = command_receipt(
                [r"C:\Python\python.exe", "-m", "pytest", *collection_argv[5:]], phase=STANDALONE_PYTEST_HELPER_PHASE,
                index=1, run_id=collection_run, stdout_bytes=len(collection),
            )
            collection_complete = ValidationCompletionReceiptV1(
                run_id=collection_run, phase=STANDALONE_PYTEST_HELPER_PHASE, command_count_planned=1,
                command_count_started=1, command_count_completed=1, terminal_native_exit_code=0,
                first_failed_command_index_or_null=None, required_marker_state="PASS", evidence_root_state="PRESENT",
                text_integrity_preflight_state="NOT_APPLICABLE", process_root_cleanup_state="PASS_REMOVED_EXACT_RUN_ROOT",
                final_state="PASS",
            )
            write_json(timing_folder / "qku-collection.json", {
                "schema_version": 1, "identity": identity, "phase": phase, "collection_kind": "FULL_WINDOWS_UNSPLIT",
                "argv": collection_argv,
                "nodes": list(all_nodes), "stdout_bytes": len(collection),
                "stdout_sha256": val1.hashlib.sha256(collection).hexdigest(),
                "completion_receipt": asdict(collection_complete), "native_receipt": asdict(collection_receipt),
            })

    for job_index, phase in enumerate(phases, 1):
        timing_folder, *evidence = write_phase(artifact_root, job_index, phase)
        write_qku_evidence(timing_folder, phase, *evidence)
    report = val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    assert report["windows_jobs"] == 13
    assert report["physical_command_count"] - report["logical_command_count"] == 6
    assert report["coverage"]["physical_qku_nodes"] == 7
    assert report["coverage"]["logical_qku_nodes"] == 3

    (repo_root / workflow).write_bytes(b"name: altered tracked bytes\n")
    with pytest.raises(ValueError, match="clean tracked files and index"):
        val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    git("add", "--", workflow)
    collection_destination = tmp_path / "unpublished-dirty-collection"
    with pytest.raises(ValueError, match="clean tracked files and index"):
        val1.record_qku_collection(repo_root, collection_destination, phase="pytest-shard-6")
    assert not collection_destination.exists()
    git("restore", "--source=HEAD", "--staged", "--worktree", "--", workflow)

    part = next(part for part in part_reports if part != remainder)
    part_report = part_reports[part]
    original = part_report.read_bytes()
    for changes, message in (
        ({"identity": {**identity, "GITHUB_RUN_ATTEMPT": "2"}}, "differs from its original stdout or hosted attempt"),
        ({"native_command_index": 1}, "not bound to the verified command"),
        ({"nodes": [remaining]}, "differs from its original stdout"),
    ):
        write_json(part_report, {**json.loads(original), **changes})
        with pytest.raises(ValueError, match=message):
            val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    for field, value in (("platform", "posix"), ("termination_state", "DELEGATED_TO_AUTHENTICATED_OUTER")):
        altered = json.loads(original)
        altered["nested_receipt"][field] = value
        write_json(part_report, altered)
        with pytest.raises(ValueError, match="differs from the original nested native receipt"):
            val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    altered = json.loads(original)
    altered["nested_receipt"]["argv"][0] = r"D:\Other\python.exe"
    write_json(part_report, altered)
    with pytest.raises(ValueError, match="differs from the original nested native receipt"):
        val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    part_report.write_bytes(original)

    collection_path = part_reports[remainder].with_name("qku-collection.json")
    original_collection = collection_path.read_bytes()
    altered = json.loads(original_collection)
    altered["argv"][0] = "other-python"
    write_json(collection_path, altered)
    with pytest.raises(ValueError, match="fixed unsplit command"):
        val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    for field, value in (("platform", "posix"), ("termination_state", "TERMINAL:PROVEN")):
        altered = json.loads(original_collection)
        altered["native_receipt"][field] = value
        write_json(collection_path, altered)
        with pytest.raises(ValueError, match="matching original native receipt"):
            val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    altered = json.loads(original_collection)
    altered["native_receipt"]["argv"][0] = r"D:\Other\python.exe"
    write_json(collection_path, altered)
    with pytest.raises(ValueError, match="matching original native receipt"):
        val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    collection_path.write_bytes(original_collection)

    wrong_stream = part_report.with_name("qku-unexpected.stdout.bin")
    wrong_stream.write_bytes(b"unexpected")
    with pytest.raises(ValueError, match="unexpected or missing QKU"):
        val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    wrong_stream.unlink()
    part_report.unlink()
    with pytest.raises(ValueError, match="unexpected or missing QKU"):
        val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    part_report.write_bytes(original)

    for phase in ("pytest-shard-8", "deterministic-validators-b"):
        projected = artifact_root / f"validation-timing-{phase}" / "native-phase.json"
        original_phase = projected.read_bytes()
        altered = json.loads(original_phase)
        command = altered["commands"][0]
        command["receipt"]["argv"] = [r"C:\Python\python.exe", "tools/unregistered.py"]
        command["argv"] = ["python", "tools/unregistered.py"]
        write_json(projected, altered)
        with pytest.raises(ValueError, match=f"{phase} changed a required command"):
            val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
        projected.write_bytes(original_phase)

    post = artifact_root / "validation-timing-post-validation"
    post_native = post / "native-phase.json"
    original_post = post_native.read_bytes()
    altered = json.loads(original_post)
    alternate = next(row for row in altered["commands"] if row["receipt"]["argv"][0] != "git")
    alternate["receipt"]["argv"][0] = r"D:\Other\python.exe"
    write_json(post_native, altered)
    with pytest.raises(ValueError, match="different Python interpreter"):
        val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    post_native.write_bytes(original_post)
    altered = json.loads(original_post)
    altered["commands"][0]["receipt"]["platform"] = "posix"
    write_json(post_native, altered)
    with pytest.raises(ValueError, match="outer native receipt differs"):
        val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    post_native.write_bytes(original_post)
    with monkeypatch.context() as swapped:
        swapped.setenv("GITHUB_SHA", "0" * 40)
        with pytest.raises(ValueError, match="checkout differs"):
            val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    altered = json.loads(original_post)
    git_diff = next(row for row in altered["commands"] if row["receipt"]["argv"][:2] == ["git", "diff"])
    git_diff["receipt"]["argv"][0] = r"C:\Python\python.exe"
    git_diff["argv"][0] = "python"
    write_json(post_native, altered)
    with pytest.raises(ValueError, match="post-validation changed a required command"):
        val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    post_native.write_bytes(original_post)

    altered = json.loads(original_post)
    inline = next(row for row in altered["commands"] if row["receipt"]["argv"][1] == "-c")
    inline["receipt"]["argv"][2] += "\nprint('substituted')"
    write_json(post_native, altered)
    with pytest.raises(ValueError, match="post-validation changed a required command"):
        val1.validate_hosted_artifacts(repo_root, artifact_root, phases)
    post_native.write_bytes(original_post)

    timing_path = post / "post-validation.json"
    altered_timing = json.loads(timing_path.read_bytes())
    altered_timing["command_entries"][0]["command"] = [r"C:\Python\python.exe", "tools/unregistered.py"]
    write_json(timing_path, altered_timing)
    altered = json.loads(original_post)
    altered["timing_sha256"] = val1.hashlib.sha256(timing_path.read_bytes()).hexdigest()
    write_json(post_native, altered)
    with pytest.raises(ValueError, match="post-validation timing display differs"):
        val1.validate_hosted_artifacts(repo_root, artifact_root, phases)

    git("switch", "-c", "pr169-val1")
    git("rm", "--", removed_note)
    git("mv", "--", old_note, new_note)
    (repo_root / workflow).write_bytes(b"name: Updated validation\n")
    git("add", "--", workflow)
    git("commit", "-m", "Rename and delete original validation inputs")
    git("switch", "--detach", "main")
    git("merge", "--no-ff", "--no-edit", "pr169-val1")
    change_status = git("diff", "--name-status", "--find-renames", "main", "HEAD").splitlines()
    assert f"D\t{removed_note}" in change_status
    assert f"R100\t{old_note}\t{new_note}" in change_status
    identity.update(GITHUB_EVENT_NAME="pull_request", GITHUB_SHA=git("rev-parse", "HEAD"))
    for key, value in identity.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("GITHUB_REF", "refs/pull/42/merge")
    monkeypatch.setenv("GITHUB_REF_NAME", "42/merge")
    monkeypatch.setenv("GITHUB_BASE_REF", "main")
    monkeypatch.setenv("GITHUB_HEAD_REF", "pr169-val1")
    _, failures, semantic_paths = runner._validation_text_integrity_preflight(repo_root)
    assert not failures
    assert set(semantic_paths) == {removed_note, old_note, new_note, workflow}
    producer_route = runner._router_result_for_current_context(
        repo_root, changed_files=semantic_paths, base_ref=None, head_ref=None, force_full=False, manual_mode="",
    )
    assert producer_route.full_validation_required
    generic_route = runner._router_result_for_current_context(
        repo_root, changed_files=(), base_ref=None, head_ref=None, force_full=False, manual_mode="",
    )
    assert generic_route.to_json_dict() != producer_route.to_json_dict()
    pr_artifacts = tmp_path / "hosted-pr"
    for job_index, phase in enumerate(phases, 1):
        timing_folder, *evidence = write_phase(pr_artifacts, job_index, phase, branch="pr169-val1", routed=producer_route)
        write_qku_evidence(timing_folder, phase, *evidence)
    pr_report = val1.validate_hosted_artifacts(repo_root, pr_artifacts, phases)
    assert pr_report["logical_command_count"] == report["logical_command_count"]
    assert pr_report["physical_command_count"] == report["physical_command_count"]
    assert pr_report["coverage"]["logical_node_sha256"] == report["coverage"]["logical_node_sha256"]


def test_val1_rejects_missing_router_artifact(tmp_path: Path):
    phase = runner.ORDERED_PHASES[0]
    timing_dir = tmp_path / f"validation-timing-{phase}"
    timing_dir.mkdir()
    (timing_dir / f"{phase}.json").write_text("{}", encoding="utf-8")

    failures = val1.validate_artifacts(tmp_path, (phase,))

    assert failures == [f"VAL1_ROUTER_ARTIFACT_MISSING: {phase}"]
