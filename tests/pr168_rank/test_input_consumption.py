import json

import pytest

from tools.pr168_rank_compute_kernel import _write
from tools.pr168_rank_input_loader import (
    READ_RECEIPT_REPORT,
    READ_RECEIPT_TARGETS,
    REQUIRED_PR168_RP_REPORTS,
    current_read_receipt_root,
    load_rank_inputs,
)
from tools.pr168_rank_report_writer import GENERATED_DIR, write_json, write_report
from tools.pr168_rank_validator import run_validation, validate_current_read_receipt


def test_input_consumption() -> None:
    run_validation("input_consumption")


@pytest.fixture
def receipt_paths(tmp_path):
    repo = tmp_path / "repo"
    validation = tmp_path / "validation"
    for target in READ_RECEIPT_TARGETS:
        path = repo / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"source bytes\r\n")
    for filename in REQUIRED_PR168_RP_REPORTS:
        write_json(repo / GENERATED_DIR / filename, {"records": []})
    inputs = load_rank_inputs(repo)
    _write(repo, "PR168_RANK_PR168RPInputResultSummary.report.json", [inputs.input_summary], input_summary=inputs.input_summary)
    _write(validation, READ_RECEIPT_REPORT, inputs.read_receipt_rows, input_summary=inputs.input_summary)
    return repo, validation, validation / GENERATED_DIR / READ_RECEIPT_REPORT


def test_current_read_receipt_requires_canonical_current_bytes(receipt_paths) -> None:
    repo, validation, receipt = receipt_paths
    validate_current_read_receipt(repo, validation)
    assert receipt.read_bytes().endswith(b"\n")
    assert b"\r" not in receipt.read_bytes()

    first_target = repo / READ_RECEIPT_TARGETS[0]
    first_target.write_bytes(first_target.read_bytes() + b"!")
    with pytest.raises(AssertionError, match="PR168_RANK_CURRENT_READ_RECEIPT_MISMATCH"):
        validate_current_read_receipt(repo, validation)


@pytest.mark.parametrize("tamper", ["length_bytes", "receipt_id", "order", "authority_boundary_flags", "digest"])
def test_current_read_receipt_rejects_tampered_record(receipt_paths, tamper) -> None:
    repo, validation, receipt = receipt_paths
    payload = json.loads(receipt.read_bytes())
    records = payload["records"]
    if tamper == "length_bytes":
        records[0][tamper] += 1
    elif tamper == "receipt_id":
        records[0][tamper] = records[1][tamper]
    elif tamper == "order":
        records[0], records[1] = records[1], records[0]
    elif tamper == "authority_boundary_flags":
        records[0][tamper]["source_truth_authority"] = True
    else:
        records[0][tamper] = "unexpected digest claim"
    write_json(receipt, payload)
    with pytest.raises(AssertionError, match="PR168_RANK_CURRENT_READ_RECEIPT_MISMATCH"):
        validate_current_read_receipt(repo, validation)


def test_current_read_receipt_requires_separate_output(receipt_paths) -> None:
    repo, validation, receipt = receipt_paths
    historical = repo / GENERATED_DIR / READ_RECEIPT_REPORT
    historical.write_bytes(b"historical\n")
    with pytest.raises(ValueError, match="separate"):
        current_read_receipt_root(repo, repo)

    receipt.unlink()
    with pytest.raises(AssertionError, match="PR168_RANK_CURRENT_READ_RECEIPT_MISSING"):
        validate_current_read_receipt(repo, validation)
    receipt.hardlink_to(historical)
    with pytest.raises(ValueError, match="separate"):
        current_read_receipt_root(repo, validation)
    assert historical.read_bytes() == b"historical\n"


def test_rank_shards_use_canonical_lf(tmp_path) -> None:
    filename = "Rank.report.json"
    write_report(tmp_path, filename, [{"rank": 1}], shard=True)
    root = tmp_path / GENERATED_DIR / filename
    shard, = json.loads(root.read_bytes())["summary"]["shard_files"]
    for output in (root, tmp_path / shard):
        data = output.read_bytes()
        assert data.endswith(b"\n")
        assert b"\r" not in data
