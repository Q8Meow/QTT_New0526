from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess

import pytest

from tools.master_plan_traceability_check import (
    MASTER_PLAN_MARKERS,
    MIN_MASTER_PLAN_BYTES,
    MIN_MASTER_PLAN_LINES,
    SOURCE_EVIDENCE_PACKET_MARKERS,
)
from tools.run_validation_gates import scan_no_runtime_artifacts_with_run_cache
from tools.validate_no_runtime_artifacts import ScanOptions, scan_repository


def test_no_runtime_artifacts_present():
    violations = scan_repository(Path('.'), ScanOptions())
    forbidden = ['AtomicRows.bundle.jsonl', 'AtomicRows.bundle.sha256', '.env', 'secrets.json']
    for name in forbidden:
        assert not any(name in violation for violation in violations)


def test_full_master_plan_markers_present():
    path = Path('docs/master_plan/QTT_MasterPlan_Current.md')
    content = path.read_text(encoding='utf-8')
    assert path.stat().st_size >= MIN_MASTER_PLAN_BYTES
    assert content.count('\n') + 1 >= MIN_MASTER_PLAN_LINES
    for marker in MASTER_PLAN_MARKERS.values():
        assert marker in content


def test_source_packet_markers_present():
    content = Path('docs/master_plan/source_evidence/QTT_OWNER_SOURCE_EVIDENCE_DEFINITIONS_PACKET.md').read_text(encoding='utf-8')
    for marker in SOURCE_EVIDENCE_PACKET_MARKERS.values():
        assert marker in content


def test_static_no_runtime_artifact_scanner_accepts_current_repo_surface():
    violations = scan_no_runtime_artifacts_with_run_cache(
        Path('.'),
        ScanOptions(
            forbid_source_retrieval=True,
            forbid_source_acceptance=True,
            forbid_connector_binding=True,
            forbid_private_state_fetch=True,
            forbid_order_execution=True,
            forbid_neural_training=True,
            forbid_neural_inference=True,
            forbid_external_repo_clone=True,
            forbid_package_install_scripts=True,
        ),
    )
    assert violations == []


@pytest.mark.skipif(os.name != "nt", reason="requires native Windows ACL and file sharing")
def test_treasury_ledger_native_custody(tmp_path, monkeypatch, capsys):
    from src.qtt.service import owner_source_use_windows as native

    api = native._native_system_v1()
    observed_principal = native._observe_principal_v1(api)
    sid = observed_principal["sid"]
    assert sid.startswith("S-1-5-21-")

    # Provision only an isolated root and principal binding for this fixture.
    # Each subsequent observation is native. The hosted provisioning account
    # is separate from the installed medium-integrity application principal.
    def check_fixture_principal(current):
        assert current == observed_principal
        return sid

    root = object.__new__(native._SourceUseNativeRootV1)
    root.api = api
    root.sid = sid
    root.closed = False
    root.control_path = tmp_path.resolve(strict=True)
    root.public_storage_handles = []
    monkeypatch.setitem(native._ROOTS, id(root), root)
    monkeypatch.setattr(native, "_check_principal_v1", check_fixture_principal)

    custody = root.control_path / "l09-receiver" / "custody"
    custody.mkdir(parents=True)
    ledger = custody / "commissioned.sqlite"
    with closing(sqlite3.connect(ledger)) as connection, connection:
        connection.execute("CREATE TABLE fixture_write (value INTEGER PRIMARY KEY)")

    system32 = Path(os.environ["SystemRoot"]) / "System32"
    powershell = system32 / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    dacl = f"D:P(A;;0x1F01FF;;;SY)(A;;0x1F01FF;;;BA)(A;;0x1301BF;;;{sid})"
    ownership = []
    for path in (custody, ledger):
        env = {**os.environ, "QTT_TEST_LEDGER_FIXTURE": str(path), "QTT_TEST_LEDGER_DACL": dacl}
        acl = subprocess.run(
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command",
             "$ErrorActionPreference = 'Stop'; "
             "$path = $env:QTT_TEST_LEDGER_FIXTURE; "
             "$target = if ([System.IO.Directory]::Exists($path)) { [System.IO.DirectoryInfo]::new($path) } "
             "else { [System.IO.FileInfo]::new($path) }; "
             "$acl = $target.GetAccessControl('Access'); "
             "$acl.SetSecurityDescriptorSddlForm($env:QTT_TEST_LEDGER_DACL, 'Access'); "
             "$target.SetAccessControl($acl)"],
            env=env, capture_output=True, text=True, errors="replace", timeout=30,
        )
        assert acl.returncode == 0, acl.stderr
        owner = subprocess.run(
            [str(system32 / "icacls.exe"), str(path), "/setowner", "*S-1-5-32-544"],
            capture_output=True, text=True, errors="replace", timeout=30,
        )
        ownership.append(owner)

    def assert_released():
        for path in (ledger, custody):
            moved = path.with_name(path.name + ".moved")
            path.rename(moved)
            moved.rename(path)
        assert root.public_storage_handles == []

    if any(result.returncode for result in ownership):
        run_id = os.environ.get("GITHUB_RUN_ID", "")
        hosted = os.environ.get("GITHUB_ACTIONS") == "true" and run_id.isdecimal() and int(run_id) > 0
        assert not hosted, [result.stderr for result in ownership]
        with pytest.raises(RuntimeError, match="^OWNER_SOURCE_USE_NATIVE_BOUNDARY_REJECTED$"):
            with native._treasury_ledger_custody_v1(root):
                pytest.fail("custody accepted the unprivileged fixture owner")
        assert_released()
        return

    def assert_pinned():
        for path in (ledger, custody):
            moved = path.with_name(path.name + ".moved")
            with pytest.raises(OSError) as rejected:
                path.rename(moved)
            assert rejected.value.winerror in {5, 32}
            assert path.exists() and not moved.exists()

    with native._treasury_ledger_custody_v1(root) as pinned:
        assert pinned == ledger
        with closing(sqlite3.connect(pinned)) as connection, connection:
            connection.execute("INSERT INTO fixture_write VALUES (1)")
        assert_pinned()
    assert_released()

    with pytest.raises(ValueError, match="^fixture transaction failed$"):
        with native._treasury_ledger_custody_v1(root) as pinned:
            assert pinned == ledger
            with closing(sqlite3.connect(pinned)) as connection, connection:
                connection.execute("INSERT INTO fixture_write VALUES (2)")
                assert_pinned()
                raise ValueError("fixture transaction failed")
    assert_released()
    with closing(sqlite3.connect(ledger)) as connection:
        assert connection.execute("SELECT value FROM fixture_write ORDER BY value").fetchall() == [(1,)]

    with capsys.disabled():
        print(
            "QTT_L09_TREASURY_LEDGER_NATIVE_CUSTODY_OK owner=protected acl=observed "
            "sqlite_write=committed delete_sharing=denied success_release=pass "
            "failure_release=pass principal_fixture=synthetic_enrollment",
            flush=True,
        )
