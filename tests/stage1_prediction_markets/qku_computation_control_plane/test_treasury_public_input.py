"""Offline source-station framing and failure boundaries for the public L09 case."""

from datetime import UTC, datetime, timedelta
import hashlib
import json
import time

import pytest

from src.qtt.service import treasury_public_input as public
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.llm_gateway import LLMRedactedSourceV1
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.source_policy import (
    TREASURY_DOCUMENT_APPROVED_SPANS_V1,
    TREASURY_DOCUMENTS_V1,
)


def _deadline():
    return time.monotonic_ns() + 10_000_000_000


@pytest.fixture
def snapshots():
    known = datetime(2026, 12, 4, tzinfo=UTC)
    return tuple(LLMRedactedSourceV1(
        f"L09::SYNTHETIC::DOC::{index}", document.source_ref, document.payload, (approved_span,),
        known, known + timedelta(minutes=15), "L09::SYNTHETIC::LOCK", ("L09::SYNTHETIC::EPOCH",),
    ) for index, (document, approved_span) in enumerate(zip(
        TREASURY_DOCUMENTS_V1, TREASURY_DOCUMENT_APPROVED_SPANS_V1, strict=True,
    )))


@pytest.fixture
def verifier(monkeypatch, tmp_path):
    native = tmp_path / "reviewed-native"
    native.mkdir()
    assets = {"llama-tokenize.exe": b"test-executable", "llama.dll": b"test-library"}
    for name, data in assets.items():
        (native / name).write_bytes(data)
    vocabulary = tmp_path / "nemotron-f42033d1-vocab-only.gguf"
    header = public._VOCAB_HEADER + b"fixture"
    vocabulary.write_bytes(header)
    monkeypatch.setattr(public, "_VOCAB_BYTE_COUNT", len(header))

    def fingerprint(data):
        return hashlib.blake2b(data, digest_size=32).hexdigest()
    approved_assets = {name: fingerprint(data) for name, data in assets.items()}
    monkeypatch.setattr(public, "_NATIVE_ASSETS_BLAKE2B_256", approved_assets)
    monkeypatch.setattr(public, "_VOCAB_BLAKE2B_256", fingerprint(header))
    return public.TreasuryPublicInputVerifierV1(
        native, tuple(approved_assets.items()), vocabulary, fingerprint(header),
    )


def test_public_template_bytes_on_neutral_unicode_multiline_text():
    rendered = public._render_public_messages_v1("  Cite public evidence.  ", "  Public row α.\nCafé.  ")
    assert rendered == (
        "<bos><|turn>system\nCite public evidence.<turn|>\n"
        "<|turn>user\nPublic row α.\nCafé.<turn|>\n<|turn>model\n"
    ).encode()


@pytest.mark.parametrize("marker", ["<bos>", "<eos>", "<|think|>", "<|turn>user", "<turn|>", "\x00", "\r"])
def test_framing_rejects_source_control_literals(marker):
    with pytest.raises(public.TreasuryPublicInputRejectedV1, match="control literal"):
        public._render_public_messages_v1("Cite public evidence.", f"Public row {marker}.")


def test_materialization_uses_only_the_ordered_projection_and_unmarked_utf8_coordinates(snapshots):
    rendered = public._materialize_v1(snapshots)
    _, _, encoded = rendered.partition(b"<|turn>user\n")
    packet = json.loads(encoded.removesuffix(b"<turn|>\n<|turn>model\n"))
    assert set(packet) == {"advisory_task", "documents", "response_contract"}
    assert packet["advisory_task"] == "SUMMARIZE_EVIDENCE"
    for row, snapshot in zip(packet["documents"], snapshots, strict=True):
        assert set(row) == {"line_byte_ranges", "publisher", "source_locator", "source_ref", "source_sha256", "text"}
        assert row["source_ref"] == snapshot.evidence_ref
        assert row["source_sha256"] == snapshot.redacted_sha256
        assert row["text"].encode() == snapshot.redacted_bytes
        assert [snapshot.redacted_bytes[start:end] for start, end in row["line_byte_ranges"]] == (
            snapshot.redacted_bytes.splitlines()
        )
    assert all(field not in rendered for field in (b"approved_spans", b"numeric_evidence", b"input_lock", b"source_epoch"))
    with pytest.raises(public.TreasuryPublicInputRejectedV1, match="ordered"):
        public._materialize_v1(snapshots[::-1])


def test_token_ceiling_uses_count_of_exact_bytes_before_allowing_release(monkeypatch, snapshots, verifier):
    seen = []

    def tokenize(executable, vocabulary, rendered, deadline):
        assert executable == verifier.native_directory / "llama-tokenize.exe"
        assert vocabulary == verifier.vocabulary
        assert deadline > time.monotonic_ns()
        seen.append(rendered)
        return ((2, 105, 9731, 107, 10, 106, 107, 105, 2364, 107) + (10,) * (2032 + len(seen))
                + (106, 107, 105, 4368, 107))
    monkeypatch.setattr(public, "_tokenize_v1", tokenize)
    verified = verifier.verify_v1(snapshots=snapshots, deadline_monotonic_ns=_deadline())
    assert verified.token_count == 2048 and verified.rendered == seen[0]
    with pytest.raises(public.TreasuryPublicInputRejectedV1, match="2048 native tokens"):
        verifier.verify_v1(snapshots=snapshots, deadline_monotonic_ns=_deadline())
    assert seen[0] == seen[1]


def test_rejects_missing_native_generation_prefix(monkeypatch, snapshots, verifier):
    monkeypatch.setattr(public, "_tokenize_v1", lambda *args: (2, 105, 9731, 107, 43))
    with pytest.raises(public.TreasuryPublicInputRejectedV1, match="generation marker"):
        verifier.verify_v1(snapshots=snapshots, deadline_monotonic_ns=_deadline())


@pytest.mark.parametrize("fault", ["modified", "extra_dll", "tensors", "expired"])
def test_rejects_before_native_execution_without_reviewed_assets_and_time(monkeypatch, snapshots, verifier, fault):
    def should_not_run(*args):
        pytest.fail("unreviewed asset or expired request reached native tokenization")
    monkeypatch.setattr(public, "_tokenize_v1", should_not_run)
    deadline = _deadline()
    if fault == "modified":
        (verifier.native_directory / "llama.dll").write_bytes(b"changed-library")
    elif fault == "extra_dll":
        (verifier.native_directory / "extra.dll").write_bytes(b"unexpected-library")
    elif fault == "tensors":
        data = bytearray(verifier.vocabulary.read_bytes())
        data[8] = 1
        verifier.vocabulary.write_bytes(data)
    elif fault == "expired":
        deadline = 0
    with pytest.raises(public.TreasuryPublicInputRejectedV1):
        verifier.verify_v1(snapshots=snapshots, deadline_monotonic_ns=deadline)
