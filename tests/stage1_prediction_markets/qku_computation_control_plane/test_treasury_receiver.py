from contextlib import closing, contextmanager
from pathlib import Path
from datetime import UTC, datetime, timedelta
import json
import os
import sqlite3
import sys
import time
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from src.qtt.service import treasury_receiver as receiver


_CHILD = """
from pathlib import Path
import sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from qtt.service import treasury_receiver as r

root = Path(sys.argv[1]); behavior = sys.argv[2]
peer = r._Peer(Ed25519PrivateKey.from_private_bytes((root / 'receiver.key').read_bytes()),
              Ed25519PublicKey.from_public_bytes((root / 'source.pub').read_bytes()), root / 'ledger.sqlite')

class ObservedInput:
    body_bytes = 0
    def readline(self, size):
        return sys.stdin.buffer.readline(size)
    def read(self, size):
        data = sys.stdin.buffer.read(size)
        self.body_bytes += len(data)
        return data

class ObservedOutput:
    def write(self, frame):
        frame = bytes(frame)
        if behavior == 'corrupt_reply' and b'"kind":"inert_reply"' in frame:
            frame = frame.replace(b'"signature":"', b'"signature":"0', 1)
        return sys.stdout.buffer.write(frame)
    def flush(self):
        sys.stdout.buffer.flush()

stream = ObservedInput()
try:
    r._receive_v1(peer, r.SYNTHETIC_REPLY, stream, ObservedOutput(),
                  scope=r._PUBLIC_SCOPE if behavior == 'commissioned_synthetic' else r._SCOPE)
except r.TreasuryTransportError as error:
    (root / 'closed.txt').write_text(str(error), encoding='ascii')
finally:
    (root / 'body-length.txt').write_text(str(stream.body_bytes), encoding='ascii')
"""


def _new_ledger(directory, filename="ledger.sqlite"):
    directory.mkdir(mode=0o700)
    path = directory / filename
    path.touch(mode=0o600)
    with closing(sqlite3.connect(path)) as database, database:
        database.execute(receiver._LEDGER_SCHEMA)
    return path


@pytest.fixture
def setup_transport(tmp_path):
    source_key, recipient_key, owner, reviewer = (Ed25519PrivateKey.generate() for _ in range(4))
    source_dir, recipient_dir = tmp_path / "source", tmp_path / "receiver"
    signed_source = receiver._Peer(source_key, recipient_key.public_key(), _new_ledger(source_dir))
    recipient_ledger = _new_ledger(recipient_dir)
    (recipient_dir / "receiver.key").write_bytes(recipient_key.private_bytes_raw())
    (recipient_dir / "source.pub").write_bytes(source_key.public_key().public_bytes_raw())
    approval = {
        **receiver._SCOPE, "qualification": "SYNTHETIC_ONLY", "approval_nonce": "1" * 64,
        "synthetic_fingerprint": receiver.fingerprint_v1(receiver.SYNTHETIC_REQUEST),
        "expires_ns": time.time_ns() + 50_000_000_000,
    }
    permission = receiver._signed("synthetic_permission", approval, owner)
    readback = receiver._signed("synthetic_readback", approval, reviewer)
    gate = receiver._SyntheticSourceGateV1(signed_source, owner.public_key(), reviewer.public_key(),
                                           permission, readback)
    return signed_source, recipient_key, recipient_ledger, gate, approval, owner


def _argv(ledger, behavior="normal"):
    src = str(Path(receiver.__file__).parents[2])
    return (sys.executable, "-B", "-c", f"import sys; sys.path.insert(0, {src!r});\n{_CHILD}",
            str(ledger.parent), behavior)


def test_signed_capacity_is_a_single_attempt_across_process_restarts(setup_transport):
    source, target_key, receiver_ledger, gate, _, _ = setup_transport
    assert receiver.qualify_synthetic_treasury_transport_v1(gate, _argv(receiver_ledger)) == receiver.SYNTHETIC_REPLY
    accepted = receiver._read_record(receiver_ledger, "receiver_result")
    assert accepted == receiver._read_record(source.ledger, "source_result")
    facts = receiver._verified(accepted, "inert_reply", target_key.public_key())
    assert facts["content_fingerprint"] == receiver.fingerprint_v1(receiver.SYNTHETIC_REQUEST)
    assert facts["length"] == len(receiver.SYNTHETIC_REQUEST)
    assert receiver._read_record(source.ledger, "source_claim") is not None
    assert receiver._read_record(receiver_ledger, "receiver_claim") is not None
    with pytest.raises(receiver.TreasuryTransportError, match="ALREADY_EXISTS"):
        receiver.qualify_synthetic_treasury_transport_v1(gate, _argv(receiver_ledger))
    # Even a different source ledger cannot restore the already reserved receiver assignment.
    other = receiver._Peer(source.signing_key, source.peer_key, _new_ledger(source.ledger.parent.parent / "alternate"))
    second_gate = receiver._SyntheticSourceGateV1(other, gate._owner_key, gate._reviewer_key,
                                                  gate._permission, gate._readback)
    with pytest.raises(receiver.TreasuryTransportError, match="CHANNEL_CLOSED"):
        receiver.qualify_synthetic_treasury_transport_v1(second_gate, _argv(receiver_ledger))
    assert (receiver_ledger.parent / "body-length.txt").read_text() == "0"
    assert receiver._read_record(other.ledger, "source_result") is None


def test_authenticated_revocation_after_ready_sends_zero_body_bytes(setup_transport):
    source, _, receiver_ledger, gate, approval, owner = setup_transport
    channel, offer = gate._open(_argv(receiver_ledger), time.monotonic_ns() + 10_000_000_000)
    gate.withdraw(receiver._signed("synthetic_withdrawal", approval, owner))
    try:
        with pytest.raises(receiver.TreasuryTransportError, match="GRANT_REVOKED"):
            gate._deliver(channel, offer)
        channel.process.stdin.close()
        assert channel.process.wait(timeout=5) == 0
    finally:
        channel.close()
    assert (receiver_ledger.parent / "body-length.txt").read_text() == "0"
    assert receiver._read_record(receiver_ledger, "receiver_claim") is not None
    assert receiver._read_record(receiver_ledger, "receiver_result") is None
    assert receiver._read_record(source.ledger, "source_result") is None


def test_corrupt_signed_return_is_withheld_without_retry(setup_transport):
    source, _, receiver_ledger, gate, _, _ = setup_transport
    with pytest.raises(receiver.TreasuryTransportError, match="INVALID_SIGNED_FRAME"):
        receiver.qualify_synthetic_treasury_transport_v1(gate, _argv(receiver_ledger, "corrupt_reply"))
    assert receiver._read_record(source.ledger, "source_result") is None
    assert receiver._read_record(receiver_ledger, "receiver_result") is not None
    with pytest.raises(receiver.TreasuryTransportError, match="ALREADY_EXISTS"):
        receiver.qualify_synthetic_treasury_transport_v1(gate, _argv(receiver_ledger))


def test_public_gateway_blocks_uncommissioned_source_before_any_transport(monkeypatch):
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError, ReasonCode
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.llm_gateway import (
        preflight_treasury_local_receiver_v1,
    )

    def unexpected_transport(_):
        pytest.fail("uncommissioned public path started the receiver")

    monkeypatch.setattr(receiver, "_spawn", unexpected_transport)
    with pytest.raises(ComputationControlPlaneError) as blocked:
        preflight_treasury_local_receiver_v1(
            authority=None, binding=None, endorsement_ref=None, preflight_ref=None,
        )
    assert blocked.value.reason_code is ReasonCode.EVIDENCE_SOURCE_PURPOSE_DENIED


def test_read_only_operational_custody_requires_current_independent_originals():
    from src.qtt.service.treasury_receiver_authority import _verify_host, _verify_originals
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.context import _native_utc_nanoseconds

    now = datetime.now(UTC)
    earlier, cutoff = now - timedelta(seconds=20), now - timedelta(seconds=3)
    stamp = lambda offset: _native_utc_nanoseconds((now + timedelta(seconds=offset)).isoformat())
    trust = {role: Ed25519PrivateKey.generate() for role in ("number", "review", "host")}
    limits = dict(issued_ns=stamp(-12), expires_ns=stamp(20))
    source = {"source_review_ref": "reviewed-synthetic", "source_use_ref": "synthetic-use",
              "input_lock_ref": "synthetic-lock", "source_epoch_refs": ["synthetic-epoch"],
              "source_valid_until": (now + timedelta(seconds=30)).isoformat()}
    binding = SimpleNamespace(advisory_cutoff=cutoff, input_fingerprint="7" * 64, host_allowance_ref="S2::synthetic",
                              custody_generations=(1, 1, 1))
    common = {**receiver._PUBLIC_SCOPE, "input_fingerprint": binding.input_fingerprint,
              "source_cutoff": earlier.isoformat(), "source": source}
    number = {"fixed_spread_percent": "0.160", "reopening_margin_percent": "0.157", "difference_basis_points": "0.3"}
    originals = {"number": receiver._signed("number_original", {**common, **limits, "number": number,
            "unit": "PERCENT", "start_byte": 78, "end_byte": 91, "literal_start_byte": 85, "literal_end_byte": 90},
            trust["number"])}
    binding.numeric_original_fingerprint = receiver.fingerprint_v1(originals["number"])
    originals["review"] = receiver._signed("review_original", {**common, **limits, "number": number,
            "decision": "FIXED_SPREAD_UNCHANGED", "number_fingerprint": binding.numeric_original_fingerprint}, trust["review"])
    binding.review_original_fingerprint = receiver.fingerprint_v1(originals["review"])
    originals["host"] = receiver._signed("host_original", {**receiver._PUBLIC_SCOPE, **limits,
            "host_allowance_ref": binding.host_allowance_ref, "hostname": "edgexpert-7aa9",
            "slot_limit_bytes": 20_000_000_000, "hosts": [{"host_id": "HOST_NEARLINE_01", "hostname": "edgexpert-7aa9", "quantum": True,
            "available_bytes": 126_000_000_000, "candidate_bytes": 10_000_000_000, "active_reserve": 5_000_000_000,
            "enrolled_reserve": 6_000_000_000}]}, trust["host"])
    binding.host_original_fingerprint = receiver.fingerprint_v1(originals["host"])
    retained = {}
    for role, raw in originals.items():
        retained[f"{role}.original.json"] = raw
        retained[f"{role}.head.json"] = receiver._signed(f"{role}_head", {**receiver._PUBLIC_SCOPE, **limits,
            "record_fingerprint": receiver.fingerprint_v1(raw), "state": "ACTIVE", "generation": 1}, trust[role])

    enrolled = [{"host_id": "HOST_NEARLINE_01", "hostname": "edgexpert-7aa9", "quantum": True,
                 "enrolled_reserve": 6_000_000_000}]

    def verify(records=retained, current_ns=stamp(0), actual_source=source, roster=enrolled):
        return _verify_originals(binding=binding, keys={role: key.public_key() for role, key in trust.items()},
            read=lambda name, limit: records[name], admission=lambda when: actual_source,
            calculate=lambda: (number, number), roster=roster, time_ns=current_ns)

    assert verify() == limits["expires_ns"]
    changed = receiver._verified(retained["review.head.json"], "review_head", trust["review"].public_key())
    revoked = receiver._signed("review_head", {**changed, "state": "REVOKED", "generation": 2}, trust["review"])
    wrong_signer = receiver._signed("review_head", changed, trust["number"])
    for replacement in (revoked, wrong_signer):
        with pytest.raises(receiver.TreasuryTransportError):
            verify({**retained, "review.head.json": replacement})
    with pytest.raises(receiver.TreasuryTransportError, match="CUSTODY_RECORD_UNAVAILABLE"):
        verify(current_ns=stamp(20))
    with pytest.raises(receiver.TreasuryTransportError, match="WRONG_BINDING"):
        verify(actual_source={**source, "input_lock_ref": "different"})
    with pytest.raises(receiver.TreasuryTransportError, match="INCOMPLETE_S2_HOST_ROSTER"):
        verify(roster=[*enrolled, {**enrolled[0], "host_id": "second-quantum", "hostname": "second-host"}])
    signed_host = receiver._verified(originals["host"], "host_original", trust["host"].public_key())
    duplicate = {**signed_host["hosts"][0], "host_id": "second-quantum", "candidate_bytes": 0}
    with pytest.raises(receiver.TreasuryTransportError, match="INVALID_ENROLLED_HOST"):
        _verify_host({**signed_host, "hosts": [*signed_host["hosts"], duplicate]}, binding.host_allowance_ref,
                     [*enrolled, {**enrolled[0], "host_id": "second-quantum"}], stamp(-3), stamp(0))


@pytest.mark.parametrize("revoked_after_ready", [False, True])
def test_commissioned_dispatch_joins_source_gate_and_signed_process_delivery(tmp_path, monkeypatch, revoked_after_ready):
    # Native Windows ACL setup and SSH placement are replaced by a private file
    # fixture and a real local child. Only the rendered synthetic prompt travels.
    from src.qtt.service import owner_source_use_windows, treasury_receiver_authority as station
    from src.qtt.service.treasury_public_input import TreasuryPublicInputVerifierV1, TreasuryPublicInputV1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.llm_gateway import preflight_treasury_local_receiver_v1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.serialization import deterministic_json
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.source_policy import TreasuryLocalReceiverBindingV1
    from tests.stage1_prediction_markets.qku_computation_control_plane.security.test_deserialization_safety import (
        _synthetic_source_use_root,
    )
    from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_f.test_model_risk_llm_matrix import (
        _signed_treasury_source_v1,
    )

    wire = station.wire
    station_dir = tmp_path / "windows-station"
    station_dir.mkdir(mode=0o700)
    source_ledger = _new_ledger(station_dir / "custody", "commissioned.sqlite")
    recipient_ledger = _new_ledger(tmp_path / "recipient")
    keys = {role: Ed25519PrivateKey.generate() for role in ("sender", "receiver", "number", "review", "host")}
    (recipient_ledger.parent / "receiver.key").write_bytes(keys["receiver"].private_bytes_raw())
    (recipient_ledger.parent / "source.pub").write_bytes(keys["sender"].public_key().public_bytes_raw())
    (station_dir / "sender.ed25519").write_bytes(keys["sender"].private_bytes_raw())
    host = {"host_id": "HOST_NEARLINE_01", "hostname": "edgexpert-7aa9", "quantum": True,
            "enrolled_reserve": 6_000_000_000}

    def pub(role):
        return keys[role].public_key().public_bytes_raw().hex()

    (station_dir / "station.json").write_bytes(wire._canonical({"scope": wire._PUBLIC_SCOPE,
        "destination_ref": "SYNTHETIC::PROTECTED::CUSTODY", "keys": {role: pub(role) for role in station._ROLES},
        "tokenizer_assets": [], "vocabulary_fingerprint": "fixture", "windows_root": "fixture", "host_roster": [host]}))

    @contextmanager
    def test_station_files(root):
        yield station_dir, lambda *args: None, lambda name, limit: (station_dir / name).read_bytes()

    def count_synthetic_only(self, *, snapshots, deadline_monotonic_ns):
        # Optional exact installed build makes this same composition proof exercise native counting locally.
        cache = os.environ.get("QTT_L09_SYNTHETIC_TOKENIZER_FIXTURE")
        if cache:
            base = Path(cache).resolve(strict=True)
            native = json.loads((base / "windows-native-synthetic-v1.json").read_text(encoding="utf-8-sig"))
            verifier = TreasuryPublicInputVerifierV1(base / "windows-tokenize-v1",
                tuple(native["verified_assets_blake2b_256"].items()), base / "nemotron-f42033d1-vocab-only.gguf",
                native["zero_tensor_companion_blake2b_256"])
            return verifier.verify_rendered_v1(wire.SYNTHETIC_REQUEST, deadline_monotonic_ns=deadline_monotonic_ns)
        return TreasuryPublicInputV1(wire.SYNTHETIC_REQUEST, 53)

    monkeypatch.setattr(station, "_native_station", test_station_files)
    monkeypatch.setattr(station, "_ssh_argv", lambda *args: _argv(recipient_ledger, "commissioned_synthetic"))
    @contextmanager
    def synthetic_custody(root):
        yield station_dir / "custody" / "commissioned.sqlite"

    monkeypatch.setattr(owner_source_use_windows, "_treasury_ledger_custody_v1", synthetic_custody)
    monkeypatch.setattr(TreasuryPublicInputVerifierV1, "verify_v1", count_synthetic_only)
    original_close = wire._Channel.close

    def close_after_child_observes_eof(channel):
        channel.process.stdin.close()
        channel.process.wait(timeout=4)
        original_close(channel)

    monkeypatch.setattr(wire._Channel, "close", close_after_child_observes_eof)
    with _synthetic_source_use_root() as protected:
        authority, snapshots = _signed_treasury_source_v1(protected)
        now = datetime.now(UTC)
        cutoff = now + timedelta(seconds=1)
        expires = min(row.expires_at for row in snapshots)
        stamp = station._native_utc_nanoseconds
        limits = dict(issued_ns=stamp(now.isoformat()), expires_ns=stamp(expires.isoformat()))
        source = station._treasury_document_binding_v1(authority, snapshots, now, now)
        payload_id = wire.fingerprint_v1(wire.SYNTHETIC_REQUEST)
        common = {**wire._PUBLIC_SCOPE, "input_fingerprint": payload_id, "source_cutoff": now.isoformat(), "source": source}
        originals = {"number": {**common, **limits, "number": station._derive_treasury_document_number_v1(snapshots),
                                "unit": "PERCENT", "start_byte": 78, "end_byte": 91,
                                "literal_start_byte": 85, "literal_end_byte": 90}}
        number = wire._signed("number_original", originals["number"], keys["number"])
        originals["review"] = {**common, **limits, "number": station._recheck_treasury_document_number_v1(snapshots),
                               "decision": "FIXED_SPREAD_UNCHANGED", "number_fingerprint": wire.fingerprint_v1(number)}
        originals["host"] = {**wire._PUBLIC_SCOPE, **limits, "host_allowance_ref": "S2::synthetic",
                             "hostname": "edgexpert-7aa9", "slot_limit_bytes": 20_000_000_000, "hosts": [{**host,
                             "available_bytes": 126_000_000_000, "candidate_bytes": 10_000_000_000,
                             "active_reserve": 5_000_000_000}]}
        fingerprints, head = {}, {}
        for role, facts in originals.items():
            original = wire._signed(f"{role}_original", facts, keys[role])
            fingerprints[role] = wire.fingerprint_v1(original)
            (station_dir / f"{role}.original.json").write_bytes(original)
            head[role] = {**wire._PUBLIC_SCOPE, **limits, "record_fingerprint": fingerprints[role],
                          "state": "ACTIVE", "generation": 1}
            (station_dir / f"{role}.head.json").write_bytes(wire._signed(f"{role}_head", head[role], keys[role]))
        binding = TreasuryLocalReceiverBindingV1("SYNTHETIC::PROTECTED::CUSTODY", snapshots[0].input_lock_ref,
            snapshots[0].source_epoch_refs, cutoff, expires, pub("receiver"), pub("sender"), payload_id, "S2::synthetic",
            fingerprints["number"], fingerprints["review"], fingerprints["host"], (1, 1, 1))
        fields = json.loads(deterministic_json(binding))
        approvals = [protected.sign({"schema_version": "TREASURY_LOCAL_RECEIVER_ACTION_V1", "action": action,
                    "binding": fields}, via_controller=True) for action in ("ENDORSE_TREASURY_RECEIVER_INPUT",
                                                                            "AUTHORIZE_TREASURY_RECEIVER_PREFLIGHT")]
        time.sleep(max(0, (cutoff - datetime.now(UTC)).total_seconds()) + 0.01)
        invoke = dict(authority=authority, binding=binding, endorsement_ref=approvals[0].approval_ref,
                      preflight_ref=approvals[1].approval_ref, snapshots=snapshots)
        if revoked_after_ready:
            original_begin = wire._begin_exchange

            def begin_then_withdraw(*args, **kwargs):
                offer = original_begin(*args, **kwargs)
                withdrawn = {**head["review"], "state": "REVOKED", "generation": 2}
                (station_dir / "review.head.json").write_bytes(wire._signed("review_head", withdrawn, keys["review"]))
                return offer

            monkeypatch.setattr(wire, "_begin_exchange", begin_then_withdraw)
            with pytest.raises(ComputationControlPlaneError, match="Operational receiver preflight blocked"):
                preflight_treasury_local_receiver_v1(**invoke)
            assert wire._read_record(recipient_ledger, "receiver_claim") is not None
            assert wire._read_record(recipient_ledger, "receiver_result") is None
            assert (recipient_ledger.parent / "body-length.txt").read_text(encoding="ascii") == "0"
        else:
            dispatch = preflight_treasury_local_receiver_v1(**invoke)
            signed_receipt = wire._read_record(source_ledger, "source_result")
            facts = wire._verified(signed_receipt, "inert_reply", keys["receiver"].public_key())
            assert (facts["dispatch"], facts["content_fingerprint"], facts["native_tokens"]) == (dispatch, payload_id, 53)
            assert wire._read_record(recipient_ledger, "receiver_result") == signed_receipt
