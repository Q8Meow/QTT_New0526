from contextlib import closing, contextmanager
from dataclasses import asdict
from pathlib import Path
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import os
import sqlite3
import sys
from threading import Event, Thread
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
    assert facts["mode"] == "SUPPLIED_RESPONSE_ONLY"
    assert json.loads(receiver.SYNTHETIC_REPLY) == {
        "disposition": "ABSTAIN", "claims": [], "abstention_code": "TASK_OUTSIDE_SCOPE",
    }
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
            assert facts["mode"] == "PUBLIC_RECEIVER_PREFLIGHT_ONLY"
            assert (facts["dispatch"], facts["content_fingerprint"], facts["native_tokens"]) == (dispatch, payload_id, 53)
            assert wire._read_record(recipient_ledger, "receiver_result") == signed_receipt


@pytest.fixture
def synthetic_handoff_controller():
    from tests.stage1_prediction_markets.qku_computation_control_plane.security.test_deserialization_safety import (
        _synthetic_source_use_root,
    )

    with _synthetic_source_use_root() as protected:
        yield protected.controller


def _observe_candidate_pipe(monkeypatch, handoff):
    spawn, write, read = receiver._spawn, os.write, receiver._read_record
    children, writes, readbacks = [], [], []

    def observe_spawn(argv):
        process = spawn(argv)
        children.append(process)
        return process

    def observe_read(ledger, purpose):
        wire = read(ledger, purpose)
        if wire is not None and ledger in (handoff.source_ledger, handoff.recipient_ledger):
            readbacks.append((purpose, wire))
        return wire

    def observe_write(fd, data):
        input_pipe = any(not child.stdin.closed and fd == child.stdin.fileno() for child in children)
        prior_readbacks = tuple(readbacks)
        count = write(fd, data)
        if input_pipe:
            writes.append((bytes(data[:count]), prior_readbacks))
        return count

    monkeypatch.setattr(receiver, "_spawn", observe_spawn)
    monkeypatch.setattr(receiver, "_read_record", observe_read)
    monkeypatch.setattr(os, "write", observe_write)
    return SimpleNamespace(children=children, writes=writes, readbacks=readbacks, read=read)


def _wait_for_treasury_action(controller):
    deadline = time.monotonic() + 12
    status = controller.read_treasury_status_v1()
    while status["disposition"] == "RUNNING" and time.monotonic() < deadline:
        time.sleep(0.01)
        status = controller.read_treasury_status_v1()
    assert status["disposition"] != "RUNNING", "Treasury worker did not reach a terminal state"
    return SimpleNamespace(**status)


def test_synthetic_handoff_accepts_only_the_signed_grounded_fixture(synthetic_handoff_controller, monkeypatch):
    controller = synthetic_handoff_controller
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        assert handoff.source_ledger.parent != handoff.recipient_ledger.parent
        number = receiver._read_record(handoff.source_ledger, "number_original")
        review = receiver._read_record(handoff.source_ledger, "number_review")
        host_wire = receiver._read_record(handoff.source_ledger, "host_original")
        owner_key = handoff._owner_key.public_key()
        source_key = handoff._peer.signing_key.public_key()
        recipient_key = handoff._peer.peer_key
        assert len({key.public_bytes_raw() for key in (
            handoff._number_key, handoff._reviewer_key, handoff._host_key, owner_key, source_key, recipient_key,
        )}) == 6
        original = receiver._verified(number, "synthetic_number_original", handoff._number_key)
        independent = receiver._verified(review, "synthetic_number_review", handoff._reviewer_key)
        host = receiver._verified(host_wire, "synthetic_host_original", handoff._host_key)
        assert independent["original_fingerprint"] == receiver.fingerprint_v1(number)
        assert independent["decision"] == "INDEPENDENT_FIXTURE_MATCH"
        assert original["numeric_quote"] == independent["numeric_quote"] == "7.250"
        assert (original["literal_start_byte"], original["literal_end_byte"]) == (13, 18)
        assert (original["unit"], original["basis"]) == ("PERCENT", "ORIGINAL_FIXED_SPREAD")

        endorsement = receiver._read_record(handoff.source_ledger, "source_endorsement")
        execution = receiver._read_record(handoff.source_ledger, "source_execution")
        purpose = receiver._verified(endorsement, "synthetic_candidate_endorsement", owner_key)
        dispatch = receiver._verified(execution, "synthetic_candidate_execution", owner_key)
        assert purpose == {**dispatch, "issued_tick": purpose["issued_tick"]}
        assert (purpose["number_fingerprint"], purpose["review_fingerprint"]) == (
            receiver.fingerprint_v1(number), receiver.fingerprint_v1(review),
        )
        assert purpose["host_fingerprint"] == receiver.fingerprint_v1(host_wire) and host["state"] == "ACTIVE"
        assert purpose["input_fingerprint"] == receiver.fingerprint_v1(receiver.SYNTHETIC_CANDIDATE_REQUEST_V1)
        assert purpose["source_cutoff_tick"] == original["source_cutoff_tick"]
        assert (purpose["source_cutoff_tick"] < original["issued_tick"] < independent["review_tick"]
                < purpose["issued_tick"] < dispatch["issued_tick"] < dispatch["advisory_cutoff_tick"])

        pipe = _observe_candidate_pipe(monkeypatch, handoff)
        pending_publication, resume = Event(), Event()
        publish = handoff._publish_v1

        def wait_before_publication(dispatch, terminal, claim, *, deadline_ns):
            pending_publication.set()
            assert resume.wait(5)
            return publish(dispatch, terminal, claim, deadline_ns=deadline_ns)

        monkeypatch.setattr(handoff, "_publish_v1", wait_before_publication)
        preview = controller.preview_treasury_action_v1(handoff)
        assert preview["mode"] == "OFFLINE_SYNTHETIC"
        assert (preview["assignment"], preview["fixture"], preview["input_fingerprint"]) == (
            purpose["assignment"], purpose["fixture"], purpose["input_fingerprint"],
        )
        assert preview["assignment"].endswith(f"::{preview['fixture']}")
        assert (preview["recipient"], preview["candidate"]) == (purpose["recipient"], purpose["candidate"])
        assert (preview["source_cutoff"], preview["advisory_cutoff"]) == (
            purpose["source_cutoff_tick"], purpose["advisory_cutoff_tick"],
        )
        assert time.time_ns() < preview["expires_ns"] <= min(
            record["expires_ns"] for record in (purpose, original, independent, host)
        )
        assert not pipe.children
        assert pipe.read(handoff.source_ledger, "source_claim") is None
        assert pipe.read(handoff.recipient_ledger, "receiver_claim") is None
        assert controller.read_treasury_annotation_v1() is None
        assert controller.preview_treasury_action_v1()["preview_ref"] == preview["preview_ref"]
        previewed = controller.read_treasury_status_v1()
        with pytest.raises(receiver.TreasuryTransportError, match="^SYNTHETIC_HANDOFF_ALREADY_RESERVED$"):
            controller.run_treasury_synthetic_handoff_v1(handoff)
        assert controller.read_treasury_status_v1() == previewed and not pipe.children

        try:
            started = controller.start_treasury_action_v1(preview["preview_ref"])
            assert started["disposition"] == "RUNNING"
            assert pending_publication.wait(5)
            running = controller.read_treasury_status_v1()
            assert running["disposition"] == "RUNNING"
            with pytest.raises(receiver.TreasuryTransportError, match="^SYNTHETIC_HANDOFF_ALREADY_RESERVED$"):
                controller.run_treasury_synthetic_handoff_v1(handoff)
            assert controller.read_treasury_status_v1() == running and len(pipe.children) == 1
            assert pipe.read(handoff.source_ledger, "source_terminal") is not None
            assert pipe.read(handoff.source_ledger, "source_publication_prepared") is None
            assert controller.read_treasury_annotation_v1() is None
        finally:
            resume.set()
            receipt = _wait_for_treasury_action(controller)
        assert (receipt.disposition, receipt.reason, receipt.last_proved_stage, receipt.delivery) == (
            "GROUNDED", None, "PUBLISHED", "RECEIVED",
        )
        assert not hasattr(receipt, "claim")
        claim = controller.read_treasury_annotation_v1()
        assert claim is not None
        assert (claim.source_ref, claim.source_sha256, claim.start_byte, claim.end_byte) == (
            "QTT::L09::SYNTHETIC_CANDIDATE::SOURCE", sha256(b"Fixture rate 7.250%").hexdigest(), 0, 19,
        )
        assert (claim.text, claim.numeric_quote, claim.unit, claim.basis) == (
            "Fixture rate 7.250%", "7.250", "PERCENT", "ORIGINAL_FIXED_SPREAD",
        )

        offer = pipe.read(handoff.source_ledger, "source_claim")
        ready = pipe.read(handoff.recipient_ledger, "receiver_claim")
        release = pipe.read(handoff.source_ledger, "source_release")
        offer_facts = receiver._verified(offer, "synthetic_candidate_offer", source_key)
        assert receiver._verified(ready, "synthetic_candidate_ready", recipient_key) == offer_facts
        assert (offer_facts["dispatch"], offer_facts["fixture"]) == (receipt.dispatch_ref, preview["fixture"])
        assert len(pipe.children) == 1 and pipe.children[0].poll() == 0
        assert b"".join(data for data, _ in pipe.writes) == (
            offer + b"\n" + release + b"\n" + receiver.SYNTHETIC_CANDIDATE_REQUEST_V1
        )
        offer_bytes = len(offer) + 1
        for data, prior_readbacks in pipe.writes:
            offer_bytes -= len(data)
            if offer_bytes < 0:
                assert ("source_claim", offer) in prior_readbacks
                assert ("receiver_claim", ready) in prior_readbacks

        body = pipe.read(handoff.recipient_ledger, "receiver_body")
        release_facts = receiver._verified(release, "synthetic_candidate_release", source_key)
        assert receiver._verified(body, "synthetic_candidate_body", recipient_key) == release_facts
        assert {field: release_facts[field] for field in offer_facts} == offer_facts
        assert release_facts["length"] == len(receiver.SYNTHETIC_CANDIDATE_REQUEST_V1)
        assert release_facts["content_fingerprint"] == preview["input_fingerprint"]

        signed_result = receiver._read_record(handoff.recipient_ledger, "receiver_result")
        assert receiver._read_record(handoff.source_ledger, "source_result") == signed_result
        result = receiver._verified(signed_result, "synthetic_candidate_result", recipient_key)
        assert {field: result[field] for field in release_facts} == release_facts
        assert result["dispatch"] == receipt.dispatch_ref
        assert (result["assignment"], result["fixture"]) == (preview["assignment"], preview["fixture"])
        assert result["mode"] == "SUPPLIED_SYNTHETIC_CANDIDATE_ONLY"
        assert (result["endorsement_fingerprint"], result["execution_fingerprint"]) == (
            receiver.fingerprint_v1(endorsement), receiver.fingerprint_v1(execution),
        )
        assert result["response_length"] == len(receiver.SYNTHETIC_CANDIDATE_REPLY_V1)
        assert result["response_digest"] == receiver.fingerprint_v1(receiver.SYNTHETIC_CANDIDATE_REPLY_V1)
        assert (result["generated_tokens"], result["model_loads"], result["model_calls"]) == (0, 0, 0)
        signed_terminal = pipe.read(handoff.source_ledger, "source_terminal")
        assert ("source_terminal", signed_terminal) in pipe.readbacks
        terminal = receiver._verified(signed_terminal, "synthetic_candidate_terminal", source_key)
        assert receipt.terminal_ref == receiver.fingerprint_v1(signed_terminal)
        assert (terminal["dispatch"], terminal["result_fingerprint"], terminal["scope"]) == (
            receipt.dispatch_ref, receiver.fingerprint_v1(signed_result), "VALIDATION_ONLY",
        )
        assert terminal["claim_fingerprint"] == receiver.fingerprint_v1(receiver._canonical(asdict(claim)))
        prepared = pipe.read(handoff.source_ledger, "source_publication_prepared")
        assert ("source_publication_prepared", prepared) in pipe.readbacks
        preparation = receiver._verified(prepared, "synthetic_candidate_publication_prepared", source_key)
        assert (preparation["dispatch"], preparation["terminal_fingerprint"], preparation["scope"]) == (
            receipt.dispatch_ref, receipt.terminal_ref, "PREPARATION_ONLY",
        )
        assert (preparation["result_fingerprint"], preparation["claim_fingerprint"]) == (
            terminal["result_fingerprint"], terminal["claim_fingerprint"],
        )
        assert receiver._read_record(handoff.source_ledger, "source_publication") is None
        assert receiver._read_record(handoff.source_ledger, "source_withheld") is None

        expired_offer_wall_ns = offer_facts["expires_ns"] + 1
        assert time.time_ns() < offer_facts["expires_ns"] < expired_offer_wall_ns < min(
            record["expires_ns"] for record in (preview, purpose, original, independent, host)
        )
        assert time.monotonic_ns() < controller._treasury_action.deadline_ns
        with monkeypatch.context() as clock:
            clock.setattr(receiver, "time", SimpleNamespace(
                monotonic_ns=time.monotonic_ns, time_ns=lambda: expired_offer_wall_ns, sleep=time.sleep,
            ))
            assert controller.read_treasury_annotation_v1() is None
        assert controller.read_treasury_status_v1()["terminal_ref"] == receipt.terminal_ref
        assert pipe.read(handoff.source_ledger, "source_terminal") == signed_terminal
        assert controller.read_treasury_annotation_v1() == claim
        with (closing(sqlite3.connect(":memory:")) as snapshot,
              closing(sqlite3.connect(handoff.source_ledger)) as database):
            database.backup(snapshot)
            handoff.withdraw_v1()
            withdrawal = pipe.read(handoff.source_ledger, "source_withdrawal")
            kind = "synthetic_candidate_withdrawal"
            receiver._exact(receiver._verified(withdrawal, kind, owner_key), handoff._binding)
            assert handoff._withdrawn.is_set()
            assert controller.read_treasury_annotation_v1() is None

            wrong_signer = receiver._signed(kind, handoff._binding, handoff._peer.signing_key)
            wrong_binding = receiver._signed(kind, {**handoff._binding, "fixture": "OTHER"}, handoff._owner_key)
            for tampered, reason in ((wrong_signer, "INVALID_SIGNED_FRAME"), (wrong_binding, "WRONG_BINDING")):
                with database:
                    database.execute("UPDATE receipt SET signed_text = ? WHERE purpose = 'source_withdrawal'",
                                     (tampered,))
                with handoff._authority._lock, pytest.raises(receiver.TreasuryTransportError, match=f"^{reason}$"):
                    handoff._current_v1()

            snapshot.backup(database)
        assert pipe.read(handoff.source_ledger, "source_withdrawal") is None
        assert handoff._withdrawn.is_set()
        assert controller.read_treasury_annotation_v1() is None, "Ledger restore revived the withdrawn annotation"
        assert controller.read_treasury_status_v1()["terminal_ref"] == receipt.terminal_ref
        assert pipe.read(handoff.source_ledger, "source_terminal") == signed_terminal
        fixture_directory = handoff.source_ledger.parent.parent
    assert not fixture_directory.exists()


def test_synthetic_handoff_legacy_run_reserves_before_claim(synthetic_handoff_controller, monkeypatch):
    controller = synthetic_handoff_controller
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        pipe = _observe_candidate_pipe(monkeypatch, handoff)
        reaching_transport, resume = Event(), Event()
        receipts = []
        spawn = receiver._spawn

        def wait_before_spawn(argv):
            reaching_transport.set()
            assert resume.wait(5)
            return spawn(argv)

        monkeypatch.setattr(receiver, "_spawn", wait_before_spawn)
        legacy = Thread(target=lambda: receipts.append(controller.run_treasury_synthetic_handoff_v1(handoff)),
                        daemon=True)
        legacy.start()
        try:
            assert reaching_transport.wait(5)
            assert pipe.read(handoff.source_ledger, "source_claim") is None
            assert pipe.read(handoff.recipient_ledger, "receiver_claim") is None
            idle = controller.read_treasury_status_v1()
            assert idle["disposition"] == "IDLE"
            with pytest.raises(receiver.TreasuryTransportError, match="^SYNTHETIC_HANDOFF_ALREADY_RESERVED$"):
                controller.preview_treasury_action_v1()
            assert controller.read_treasury_status_v1() == idle and not pipe.children
        finally:
            resume.set()
            legacy.join(timeout=10)
        assert not legacy.is_alive()
        receipt, = receipts
        assert receipt.disposition == "GROUNDED" and receipt.claim is not None
        assert len(pipe.children) == 1 and pipe.children[0].poll() == 0
        assert controller.read_treasury_status_v1() == idle
        assert controller.read_treasury_annotation_v1() is None


def test_synthetic_handoff_checks_journal_mode_after_pinning_reader(synthetic_handoff_controller, monkeypatch):
    with receiver.SyntheticTreasuryHandoffV1(synthetic_handoff_controller) as handoff:
        ledger = handoff.source_ledger
        connect = sqlite3.connect
        observed, changed = [], []

        def race_journal_mode(*args, **kwargs):
            reader = connect(*args, **kwargs)

            def execute(query):
                observed.append(query)
                result = reader.execute(query)
                if query == "BEGIN":
                    # BEGIN is deferred, so a writer can switch modes before the first table read.
                    with closing(connect(ledger)) as writer:
                        changed.append(writer.execute("PRAGMA journal_mode=WAL").fetchone())
                return result

            return SimpleNamespace(execute=execute, close=reader.close)

        monkeypatch.setattr(sqlite3, "connect", race_journal_mode)
        with pytest.raises(receiver.TreasuryTransportError, match="^CANDIDATE_CUSTODY_MODE_CHANGED$"):
            with receiver._hold_candidate_heads_v1(ledger):
                pytest.fail("candidate effect reached a ledger whose journal mode changed")
        assert changed == [("wal",)]
        begin, read, mode = observed
        assert begin == "BEGIN" and read.startswith("SELECT ") and mode == "PRAGMA journal_mode"


@pytest.mark.parametrize(("fault", "reason"), [
    ("wrong_reviewer", "SYNTHETIC_NUMERIC_NOT_CURRENT"),
    ("early_advisory_tick", "SYNTHETIC_APPROVAL_NOT_CURRENT"),
])
def test_synthetic_handoff_denies_disallowed_source_custody_before_transport(
    synthetic_handoff_controller, monkeypatch, fault, reason,
):
    controller = synthetic_handoff_controller
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        if fault == "wrong_reviewer":
            raw = receiver._read_record(handoff.source_ledger, "number_review")
            review = receiver._verified(raw, "synthetic_number_review", handoff._reviewer_key)
            wrong_signer = receiver._signed("synthetic_number_review", review, handoff._peer.signing_key)
            with closing(sqlite3.connect(handoff.source_ledger)) as database, database:
                database.execute("UPDATE receipt SET signed_text = ? WHERE purpose = 'number_review'", (wrong_signer,))
        else:
            monkeypatch.setattr(handoff, "_advisory_tick", handoff._advisory_tick - 1)

        def no_transport(_):
            pytest.fail("invalid synthetic custody started a recipient")

        monkeypatch.setattr(receiver, "_spawn", no_transport)
        blocked = controller.run_treasury_synthetic_handoff_v1(handoff)
        assert (blocked.disposition, blocked.reason, blocked.dispatch_ref, blocked.terminal_ref, blocked.claim) == (
            "BLOCKED", reason, None, None, None,
        )
        assert (blocked.last_proved_stage, blocked.delivery) == ("NO_NEW_CLAIM", "NOT_ATTEMPTED")
        assert receiver._read_record(handoff.source_ledger, "source_claim") is None
        assert receiver._read_record(handoff.recipient_ledger, "receiver_claim") is None


@pytest.mark.parametrize("fault", ["wrong_literal", "over_cap"])
def test_synthetic_handoff_withholds_invalid_supplied_candidate(synthetic_handoff_controller, fault):
    controller = synthetic_handoff_controller
    response = receiver.SYNTHETIC_CANDIDATE_REPLY_V1
    limit = len(response)
    if fault == "wrong_literal":
        candidate = json.loads(response)
        candidate["claims"][0]["numeric_quote"] = "7.125"
        response = receiver._canonical(candidate)
    else:
        limit -= 1
    with receiver.SyntheticTreasuryHandoffV1(controller, supplied_response=response, reply_byte_limit=limit) as handoff:
        withheld = controller.run_treasury_synthetic_handoff_v1(handoff)
        assert withheld.disposition == "FAIL" and withheld.dispatch_ref is not None
        assert withheld.claim is None and withheld.terminal_ref is None
        body = receiver._read_record(handoff.recipient_ledger, "receiver_body")
        assert body is not None
        signed_result = receiver._read_record(handoff.recipient_ledger, "receiver_result")
        if fault == "wrong_literal":
            result = receiver._verified(signed_result, "synthetic_candidate_result", handoff._peer.peer_key)
            assert result["response_digest"] == receiver.fingerprint_v1(response)
            assert withheld.reason == "SYNTHETIC_CANDIDATE_REJECTED"
            assert receiver._read_record(handoff.source_ledger, "source_result") == signed_result
        else:
            assert withheld.reason == "CHANNEL_CLOSED"
            assert signed_result is None and receiver._read_record(handoff.source_ledger, "source_result") is None
        assert receiver._read_record(handoff.source_ledger, "source_terminal") is None
        assert receiver._read_record(handoff.source_ledger, "source_publication_prepared") is None


def test_synthetic_handoff_withdrawal_after_ready_sends_no_body(monkeypatch):
    from tests.stage1_prediction_markets.qku_computation_control_plane.security.test_deserialization_safety import (
        _synthetic_source_use_root,
    )

    for restore_snapshot in (False, True):
        with (_synthetic_source_use_root() as protected, monkeypatch.context() as patch,
              receiver.SyntheticTreasuryHandoffV1(protected.controller) as handoff):
            controller = protected.controller
            pipe = _observe_candidate_pipe(patch, handoff)
            pending_release, resume = Event(), Event()
            send = handoff._send_body_v1

            def wait_before_send(channel, frame):
                pending_release.set()
                assert resume.wait(5)
                send(channel, frame)

            patch.setattr(handoff, "_send_body_v1", wait_before_send)
            preview = controller.preview_treasury_action_v1(handoff)
            try:
                started = controller.start_treasury_action_v1(preview["preview_ref"])
                assert started["disposition"] == "RUNNING"
                assert pending_release.wait(5)
                offer = pipe.read(handoff.source_ledger, "source_claim")
                ready = pipe.read(handoff.recipient_ledger, "receiver_claim")
                facts = receiver._verified(offer, "synthetic_candidate_offer", handoff._peer.signing_key.public_key())
                assert receiver._verified(ready, "synthetic_candidate_ready", handoff._peer.peer_key) == facts
                assert (facts["assignment"], facts["fixture"]) == (preview["assignment"], preview["fixture"])
                assert facts["assignment"].endswith(f"::{facts['fixture']}")
                assert controller.read_treasury_status_v1()["disposition"] == "RUNNING"
                assert controller.read_treasury_annotation_v1() is None
                assert pipe.read(handoff.source_ledger, "source_withdrawal") is None
                with (closing(sqlite3.connect(":memory:")) as snapshot,
                      closing(sqlite3.connect(handoff.source_ledger)) as database):
                    database.backup(snapshot)
                    handoff.withdraw_v1()
                    withdrawal = pipe.read(handoff.source_ledger, "source_withdrawal")
                    owner_key = handoff._owner_key.public_key()
                    receiver._exact(receiver._verified(withdrawal, "synthetic_candidate_withdrawal", owner_key),
                                    handoff._binding)
                    assert handoff._withdrawn.is_set()
                    if restore_snapshot:
                        snapshot.backup(database)
                        assert pipe.read(handoff.source_ledger, "source_withdrawal") is None
                        assert handoff._withdrawn.is_set()
            finally:
                resume.set()
                withheld = _wait_for_treasury_action(controller)
            assert b"".join(data for data, _ in pipe.writes) == offer + b"\n", (
                "Release or body bytes reached the child after withdrawal"
            )
            assert (withheld.disposition, withheld.reason, withheld.last_proved_stage, withheld.delivery) == (
                "BLOCKED", "SYNTHETIC_WITHDRAWAL", "RECEIVER_READY", "NOT_ATTEMPTED",
            )
            assert withheld.dispatch_ref == facts["dispatch"] and withheld.terminal_ref is None
            assert controller.read_treasury_annotation_v1() is None
            assert len(pipe.children) == 1 and pipe.children[0].poll() is not None
            assert pipe.read(handoff.source_ledger, "source_withdrawal") == (
                None if restore_snapshot else withdrawal
            )
            assert receiver._read_record(handoff.source_ledger, "source_release") is None
            assert receiver._read_record(handoff.recipient_ledger, "receiver_body") is None
            assert receiver._read_record(handoff.recipient_ledger, "receiver_result") is None
            assert receiver._read_record(handoff.source_ledger, "source_result") is None
            assert receiver._read_record(handoff.source_ledger, "source_terminal") is None
            assert receiver._read_record(handoff.source_ledger, "source_publication_prepared") is None
            signed_withheld = receiver._read_record(handoff.source_ledger, "source_withheld")
            denial = receiver._verified(signed_withheld, "synthetic_candidate_withheld", handoff._peer.signing_key.public_key())
            assert (denial["dispatch"], denial["delivery"], denial["validated_terminal_fingerprint"]) == (
                withheld.dispatch_ref, "NOT_ATTEMPTED", None,
            )


def test_synthetic_handoff_offer_wall_expiry_after_ready_sends_no_body(synthetic_handoff_controller, monkeypatch):
    controller = synthetic_handoff_controller
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        pipe = _observe_candidate_pipe(monkeypatch, handoff)
        send = handoff._send_body_v1
        wall_override = None

        def expire_offer_at_ready(channel, frame):
            nonlocal wall_override
            offer = pipe.read(handoff.source_ledger, "source_claim")
            ready = pipe.read(handoff.recipient_ledger, "receiver_claim")
            facts = receiver._verified(offer, "synthetic_candidate_offer", handoff._peer.signing_key.public_key())
            assert receiver._verified(ready, "synthetic_candidate_ready", handoff._peer.peer_key) == facts
            wall_override = facts["expires_ns"] + 1
            assert time.time_ns() < facts["expires_ns"] < wall_override < handoff._host["expires_ns"]
            assert time.monotonic_ns() < channel.deadline_ns
            send(channel, frame)

        monkeypatch.setattr(receiver, "time", SimpleNamespace(
            monotonic_ns=time.monotonic_ns, time_ns=lambda: time.time_ns() if wall_override is None else wall_override,
            sleep=time.sleep,
        ))
        monkeypatch.setattr(handoff, "_send_body_v1", expire_offer_at_ready)
        preview = controller.preview_treasury_action_v1()
        assert controller.start_treasury_action_v1(preview["preview_ref"])["disposition"] == "RUNNING"
        withheld = _wait_for_treasury_action(controller)
        assert (withheld.disposition, withheld.reason, withheld.last_proved_stage, withheld.delivery) == (
            "FAIL", "CANDIDATE_TIMEOUT", "RECEIVER_READY", "NOT_ATTEMPTED",
        )
        offer = pipe.read(handoff.source_ledger, "source_claim")
        facts = receiver._verified(offer, "synthetic_candidate_offer", handoff._peer.signing_key.public_key())
        assert wall_override == facts["expires_ns"] + 1 and withheld.dispatch_ref == facts["dispatch"]
        assert b"".join(data for data, _ in pipe.writes) == offer + b"\n"
        assert len(pipe.children) == 1 and pipe.children[0].poll() is not None
        assert withheld.terminal_ref is None and controller.read_treasury_annotation_v1() is None
        assert pipe.read(handoff.source_ledger, "source_release") is None
        assert pipe.read(handoff.recipient_ledger, "receiver_body") is None
        assert pipe.read(handoff.recipient_ledger, "receiver_result") is None
        assert pipe.read(handoff.source_ledger, "source_terminal") is None
        assert pipe.read(handoff.source_ledger, "source_publication_prepared") is None


def test_synthetic_handoff_stop_withholds_after_durable_validation(synthetic_handoff_controller, monkeypatch):
    controller = synthetic_handoff_controller
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        publish = handoff._publish_v1

        def stop_before_visibility(dispatch, terminal, claim, *, deadline_ns):
            assert claim.numeric_quote == "7.250"
            assert receiver._read_record(handoff.source_ledger, "source_terminal") == terminal
            assert receiver._read_record(handoff.source_ledger, "source_publication_prepared") is None
            controller.stop_v1()
            return publish(dispatch, terminal, claim, deadline_ns=deadline_ns)

        monkeypatch.setattr(handoff, "_publish_v1", stop_before_visibility)
        withheld = controller.run_treasury_synthetic_handoff_v1(handoff)
        assert (withheld.disposition, withheld.reason, withheld.last_proved_stage, withheld.delivery) == (
            "BLOCKED", "SYNTHETIC_SOURCE_NOT_CURRENT", "VALIDATED", "RECEIVED",
        )
        assert withheld.dispatch_ref is not None and withheld.claim is None
        assert receiver._read_record(handoff.recipient_ledger, "receiver_body") is not None
        signed_result = receiver._read_record(handoff.recipient_ledger, "receiver_result")
        assert signed_result is not None and receiver._read_record(handoff.source_ledger, "source_result") == signed_result
        signed_terminal = receiver._read_record(handoff.source_ledger, "source_terminal")
        terminal = receiver._verified(signed_terminal, "synthetic_candidate_terminal",
                                      handoff._peer.signing_key.public_key())
        assert terminal["scope"] == "VALIDATION_ONLY"
        assert withheld.terminal_ref == receiver.fingerprint_v1(signed_terminal)
        assert receiver._read_record(handoff.source_ledger, "source_publication_prepared") is None
        signed_withheld = receiver._read_record(handoff.source_ledger, "source_withheld")
        denial = receiver._verified(signed_withheld, "synthetic_candidate_withheld", handoff._peer.signing_key.public_key())
        assert (denial["dispatch"], denial["delivery"], denial["validated_terminal_fingerprint"]) == (
            withheld.dispatch_ref, "RECEIVED", withheld.terminal_ref,
        )


def test_synthetic_handoff_expiry_during_durable_preparation_withholds_claim(
    synthetic_handoff_controller, monkeypatch,
):
    controller = synthetic_handoff_controller
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        record, read, real_clock = receiver._record, receiver._read_record, receiver.time
        elapsed_ns = 0
        prepared = []

        def expire_after_preparation(ledger, purpose, wire):
            nonlocal elapsed_ns
            record(ledger, purpose, wire)
            if ledger == handoff.source_ledger and purpose == "source_publication_prepared":
                assert read(ledger, purpose) == wire
                prepared.append(wire)
                elapsed_ns = 10_000_000_000

        monkeypatch.setattr(receiver, "_record", expire_after_preparation)
        monkeypatch.setattr(receiver, "time", SimpleNamespace(
            monotonic_ns=lambda: real_clock.monotonic_ns() + elapsed_ns,
            time_ns=real_clock.time_ns, sleep=real_clock.sleep,
        ))
        withheld = controller.run_treasury_synthetic_handoff_v1(handoff)
        assert (withheld.disposition, withheld.reason, withheld.last_proved_stage, withheld.delivery) == (
            "FAIL", "CANDIDATE_TIMEOUT", "VALIDATED", "RECEIVED",
        )
        assert withheld.claim is None and withheld.dispatch_ref is not None
        terminal = read(handoff.source_ledger, "source_terminal")
        assert withheld.terminal_ref == receiver.fingerprint_v1(terminal)
        prepared_wire, = prepared
        assert read(handoff.source_ledger, "source_publication_prepared") == prepared_wire
        assert read(handoff.source_ledger, "source_publication") is None
        source_key = handoff._peer.signing_key.public_key()
        preparation = receiver._verified(prepared_wire, "synthetic_candidate_publication_prepared", source_key)
        assert (preparation["dispatch"], preparation["terminal_fingerprint"], preparation["scope"]) == (
            withheld.dispatch_ref, withheld.terminal_ref, "PREPARATION_ONLY",
        )
        denial = receiver._verified(read(handoff.source_ledger, "source_withheld"),
                                    "synthetic_candidate_withheld", source_key)
        assert (denial["dispatch"], denial["reason"], denial["validated_terminal_fingerprint"]) == (
            withheld.dispatch_ref, "CANDIDATE_TIMEOUT", withheld.terminal_ref,
        )


@pytest.mark.parametrize("can_readback", [True, False])
def test_synthetic_handoff_interrupted_claim_never_sends_offer(synthetic_handoff_controller, monkeypatch, can_readback):
    controller = synthetic_handoff_controller
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        record, read = receiver._record, receiver._read_record
        committed, readbacks = [], []

        def lose_claim_acknowledgement(ledger, purpose, wire):
            record(ledger, purpose, wire)
            if ledger == handoff.source_ledger and purpose == "source_claim":
                assert read(ledger, purpose) == wire
                committed.append(wire)
                raise receiver.TreasuryTransportError("RECEIPT_READBACK_FAILED")

        def read_current_claim(ledger, purpose):
            if ledger == handoff.source_ledger and purpose == "source_claim":
                readbacks.append(purpose)
                if not can_readback:
                    raise sqlite3.OperationalError("fixture readback unavailable")
            return read(ledger, purpose)

        def no_offer(*_):
            pytest.fail("an interrupted source claim attempted transport")

        monkeypatch.setattr(receiver, "_record", lose_claim_acknowledgement)
        monkeypatch.setattr(receiver, "_read_record", read_current_claim)
        monkeypatch.setattr(handoff, "_write_v1", no_offer)
        withheld = controller.run_treasury_synthetic_handoff_v1(handoff)
        assert readbacks
        offer, = committed
        assert read(handoff.source_ledger, "source_claim") == offer
        source_key = handoff._peer.signing_key.public_key()
        facts = receiver._verified(offer, "synthetic_candidate_offer", source_key)
        if can_readback:
            assert (withheld.disposition, withheld.reason, withheld.last_proved_stage, withheld.dispatch_ref) == (
                "FAIL", "SOURCE_CLAIM_COMMIT_INTERRUPTED", "SOURCE_CLAIM", facts["dispatch"],
            )
            denial = receiver._verified(read(handoff.source_ledger, "source_withheld"),
                                        "synthetic_candidate_withheld", source_key)
            assert (denial["dispatch"], denial["reason"], denial["last_proved_stage"]) == (
                facts["dispatch"], "SOURCE_CLAIM_COMMIT_INTERRUPTED", "SOURCE_CLAIM",
            )
        else:
            assert (withheld.disposition, withheld.reason, withheld.last_proved_stage, withheld.dispatch_ref) == (
                "BLOCKED", "SOURCE_CLAIM_CUSTODY_UNKNOWN", "SOURCE_CLAIM_UNKNOWN", None,
            )
            monkeypatch.setattr(receiver, "_read_record", read)
            monkeypatch.setattr(receiver, "_spawn", no_offer)
            assert controller.run_treasury_synthetic_handoff_v1(handoff) == withheld
        assert (withheld.delivery, withheld.terminal_ref, withheld.claim) == ("NOT_ATTEMPTED", None, None)
        assert read(handoff.source_ledger, "source_release") is None
        assert read(handoff.source_ledger, "source_publication_prepared") is None
        assert read(handoff.recipient_ledger, "receiver_claim") is None
        assert read(handoff.recipient_ledger, "receiver_body") is None


def test_synthetic_handoff_uncertain_return_cannot_replay_after_child_restart(synthetic_handoff_controller, monkeypatch):
    controller = synthetic_handoff_controller
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        children = []
        spawn = receiver._spawn

        def observe_child(argv):
            assert argv[:4] == (sys.executable, "-I", "-B", "-c")
            assert Path(argv[-1]) == handoff.recipient_ledger.parent
            process = spawn(argv)
            children.append(process)
            return process

        monkeypatch.setattr(receiver, "_spawn", observe_child)
        send = handoff._send_body_v1

        def interrupt_after_recipient_durability(channel, frame):
            send(channel, frame)
            assert channel.read() == receiver._read_record(handoff.recipient_ledger, "receiver_result")
            raise receiver.TreasuryTransportError("FIXTURE_UNCERTAIN_RETURN")

        with monkeypatch.context() as fault:
            fault.setattr(handoff, "_send_body_v1", interrupt_after_recipient_durability)
            lost = controller.run_treasury_synthetic_handoff_v1(handoff)
        assert (lost.disposition, lost.reason, lost.last_proved_stage, lost.delivery) == (
            "FAIL", "FIXTURE_UNCERTAIN_RETURN", "RECEIVER_RESULT", "RECEIVED",
        )
        assert lost.dispatch_ref is not None and lost.claim is None and lost.terminal_ref is None
        previous = tuple(receiver._read_record(ledger, purpose) for ledger, purpose in (
            (handoff.source_ledger, "source_claim"), (handoff.recipient_ledger, "receiver_claim"),
            (handoff.recipient_ledger, "receiver_body"), (handoff.recipient_ledger, "receiver_result"),
        ))
        assert all(previous)
        assert receiver._read_record(handoff.source_ledger, "source_result") is None

        def no_replay_write(*_):
            pytest.fail("a consumed attempt wrote another offer or body")

        monkeypatch.setattr(handoff, "_write_v1", no_replay_write)
        replay = controller.run_treasury_synthetic_handoff_v1(handoff)
        assert (replay.disposition, replay.reason, replay.dispatch_ref, replay.terminal_ref, replay.claim) == (
            "BLOCKED", "RECEIPT_ALREADY_EXISTS_OR_UNAVAILABLE", None, None, None,
        )
        assert (replay.last_proved_stage, replay.delivery) == ("NO_NEW_CLAIM", "NOT_ATTEMPTED")
        assert len(children) == 2 and all(process.poll() is not None for process in children)
        assert tuple(receiver._read_record(ledger, purpose) for ledger, purpose in (
            (handoff.source_ledger, "source_claim"), (handoff.recipient_ledger, "receiver_claim"),
            (handoff.recipient_ledger, "receiver_body"), (handoff.recipient_ledger, "receiver_result"),
        )) == previous
        assert receiver._read_record(handoff.source_ledger, "source_result") is None
        assert receiver._read_record(handoff.source_ledger, "source_terminal") is None


def test_synthetic_handoff_translates_remaining_lifetimes_to_transport_clock(
    synthetic_handoff_controller, monkeypatch,
):
    controller = synthetic_handoff_controller
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        wall_ns = 1_795_000_000_000_000_000
        transport_now = 72_000_000_000
        authority_mono = 850_000_000_000
        authority_now = datetime(2026, 12, 4, 12, tzinfo=UTC)
        authority = handoff._authority
        with monkeypatch.context() as clock:
            clock.setattr(receiver, "time", SimpleNamespace(
                monotonic_ns=lambda: transport_now, time_ns=lambda: wall_ns,
            ))
            clock.setattr(authority, "_live_v1", lambda: (authority_now, authority_mono))
            for signed_ns, native_ns, authority_wall_us, remaining_ns in (
                (150_000_000, 400_000_000, 500_000, 150_000_000),
                (350_000_000, 125_000_000, 500_000, 125_000_000),
                (350_000_000, 400_000_000, 123_456, 123_456_000),
                (20_000_000_000, 20_000_000_000, 20_000_000, 10_000_000_000),
            ):
                clock.setitem(handoff._binding, "expires_ns", wall_ns + signed_ns)
                clock.setattr(authority, "_deadline", authority_mono + native_ns)
                clock.setattr(authority, "_expires", authority_now + timedelta(microseconds=authority_wall_us))
                with authority._lock:
                    assert handoff._deadline_v1() == transport_now + remaining_ns


def test_legacy_treasury_supplied_response_keeps_512_byte_envelope():
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError, ReasonCode
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.llm_gateway import (
        _treasury_validate_supplied_response_v1,
    )

    with pytest.raises(ComputationControlPlaneError) as rejected:
        _treasury_validate_supplied_response_v1(None, b" " * 513, None)
    assert rejected.value.reason_code is ReasonCode.BUDGET_EXCEEDED
