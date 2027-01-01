from contextlib import closing, contextmanager, nullcontext
from dataclasses import asdict, replace
from pathlib import Path
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import builtins
import io
import json
import os
import sqlite3
import subprocess
import sys
from threading import Event, Thread, get_ident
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


def test_public_gateway_blocks_uncommissioned_source_before_any_transport(
    monkeypatch, synthetic_handoff_controller, tmp_path,
):
    from src.qtt.service import owner_source_use_windows, treasury_receiver_authority
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError, ReasonCode
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.llm_gateway import (
        preflight_treasury_local_receiver_v1,
    )

    def unexpected_public_access(*args, **kwargs):
        pytest.fail("uncommissioned public path opened custody or started the receiver")

    monkeypatch.setattr(treasury_receiver_authority, "_native_station", unexpected_public_access)
    monkeypatch.setattr(treasury_receiver_authority, "run_public_preflight", unexpected_public_access)
    monkeypatch.setattr(owner_source_use_windows, "_treasury_ledger_custody_v1", unexpected_public_access)
    monkeypatch.setattr(receiver, "_spawn", unexpected_public_access)
    with pytest.raises(ComputationControlPlaneError) as blocked:
        preflight_treasury_local_receiver_v1(
            authority=None, binding=None, endorsement_ref=None, preflight_ref=None,
        )
    assert blocked.value.reason_code is ReasonCode.EVIDENCE_SOURCE_PURPOSE_DENIED
    monkeypatch.setattr(receiver, "_spawn_candidate_control_v1", unexpected_public_access)
    controller = synthetic_handoff_controller
    preview = controller.preview_treasury_action_v1()
    assert preview["mode"] == "PUBLIC_INACTIVE" and preview["assignment"] == receiver.ASSIGNMENT
    status = controller.start_treasury_action_v1(preview["preview_ref"])
    assert (status["disposition"], status["reason"], status["dispatch_ref"]) == (
        "BLOCKED", "PUBLIC_TREASURY_EXECUTION_NOT_QUALIFIED", None,
    )
    assert controller.read_treasury_annotation_v1() is None


def test_station_commissioning_custody_and_scope(monkeypatch, tmp_path):
    _assert_disabled_proof_transport(monkeypatch, tmp_path)
    with _enrolled_station_rehearsal(monkeypatch, tmp_path / "station", verify_native_custody=True) as station:
        _assert_station_scope_denials(station)


def _assert_disabled_proof_transport(monkeypatch, tmp_path):
    """Use in-memory pipes only. No executable, SSH connection or Linux service."""
    from src.qtt.service import treasury_preparation as bridge, treasury_receiver_authority as authority

    station = tmp_path / "protected station"
    with monkeypatch.context() as patch:
        patch.setattr(authority, "_ssh_argv", lambda path, windows: (
            "pinned-ssh", "-o", "StrictHostKeyChecking=yes", "-i",
            str(path / "ssh-identity"), "other@bottomA", "other"))
        argv = bridge._proof_argv_v1(station)
        assert argv[:3] == ("pinned-ssh", "-o", "StrictHostKeyChecking=yes")
        assert argv[-4:] == ("-i", str(station / "proof-identity"), "qtt-l09-proof@bottomA", "qtt-l09-prepare-proof")
        assert "PreferredAuthentications=publickey" in argv and "ControlPath=none" in argv
    env = {"SSH_ORIGINAL_COMMAND": "qtt-l09-prepare-proof", "SSH_CLIENT": "10.250.0.1 54321 22",
           "SSH_CONNECTION": "10.250.0.1 54321 10.250.0.2 22"}
    bridge._proof_route_v1(env)
    for altered in ({"SSH_TTY": "1"}, {"SSH_ORIGINAL_COMMAND": "qtt-l09-station-rehearsal"},
                    {"SSH_ORIGINAL_COMMAND": "qtt-l09-prepare-proof extra"}, {"SSH_CLIENT": "10.250.0.1 54320 22"},
                    {"SSH_CONNECTION": "10.250.0.1 54321 10.250.0.3 22"}):
        with pytest.raises(ValueError):
            bridge._proof_route_v1({**env, **altered})

    def relay(raw, reply, observed):
        request, output = io.BytesIO(), io.BytesIO()
        try:
            bridge._relay_frames_v1(io.BytesIO(raw), output, io.BytesIO(reply), request,
                                    lambda: observed.append("eof"))
        finally:
            observed.extend([request.getvalue(), output.getvalue()])

    sent, received = b"intent\nproof\n", b"challenge\nresult\n"
    events = []
    relay(sent, received, events)
    assert events == ["eof", sent, received]
    for invalid in (sent + b"extra\n", sent[:-1], b"intent\n" + b"x" * 4096 + b"\n"):
        events = []
        with pytest.raises(ValueError):
            relay(invalid, received, events)
        assert events == [b"intent\n", b"challenge\n"]
    events = []
    with pytest.raises(ValueError):
        relay(sent, received + b"extra", events)
    assert events == ["eof", sent, b"challenge\n"]

    class Sink(io.BytesIO):
        def close(self):
            if not self.closed:
                self.snapshot = self.getvalue()
            super().close()

    for outcome in ("approved", "withdrawn", "late_stop", "bad_exit", "trailing"):
        sink = Sink()
        output = received + (b"x" if outcome == "trailing" else b"")
        child = SimpleNamespace(stdin=sink, stdout=io.BytesIO(output),
                                wait=lambda timeout: int(outcome == "bad_exit"), poll=lambda: 0)
        withdrawn = Event()
        channel = bridge._ProofChannel(child, time.monotonic_ns() + 10_000_000_000,
                                       withdrawn.is_set, lambda: None)
        with pytest.raises(ValueError):
            channel.submit_v1(b"proof", before_write=lambda: None)
        assert channel.challenge_v1(b"intent") == b"challenge"
        with pytest.raises(ValueError):
            channel.challenge_v1(b"intent")

        def decide():
            if outcome == "withdrawn":
                raise ValueError("withdrawn")
            if outcome == "late_stop":
                withdrawn.set()

        if outcome == "approved":
            assert channel.submit_v1(b"proof", before_write=decide) == b"result"
            assert sink.snapshot == sent
        else:
            with pytest.raises(ValueError):
                channel.submit_v1(b"proof", before_write=decide)
            if outcome in ("withdrawn", "late_stop"):
                assert sink.getvalue() == b"intent\n"
        with pytest.raises(ValueError):
            channel.submit_v1(b"proof", before_write=lambda: None)
        sink.close()


def _assert_bottoma_preparation(patch, root, path, files, pending, intent, private, peer, expected, target, windows):
    """Connect the actual preview, FIDO verifiers and disabled gate using in-memory pipes."""
    import ctypes
    from queue import Queue
    from src.qtt.service import owner_source_use, owner_source_use_windows as native, treasury_preparation as bridge
    from tests.stage1_prediction_markets.qku_computation_control_plane.security.test_deserialization_safety import (
        _source_use_signed_response,
    )

    settings, scope = receiver._station_rehearsal_manifest_v1(pending)
    slot = path / "handoff" / scope["fixture"] / "bottoma-preparation.json"
    policy = path / "bottoma-preparation-grant.json"
    public = private.public_key().public_numbers()
    grant = {"schema_version": receiver._STATION_PREPARE_HELLO_SCHEMA, "state": "ACTIVE",
             "purpose": "BOTTOMA_PREPARE_RECEIVER_ONCE", "role": "receiver", "assignment": scope["assignment"],
             "fixture": scope["fixture"], "configuration_fingerprint": scope["configuration_fingerprint"],
             "source_intent_fingerprint": receiver.fingerprint_v1(intent), "release_digest": "b" * 64,
             "grant_ref": "a" * 64, "enrollment_ref": settings["enrollment_ref"], "owner_ref": settings["owner_ref"],
             "credential_id": root.enrollment.key_id_b64, "public_key_x": f"{public.x:064x}",
             "public_key_y": f"{public.y:064x}", "backup_eligible": False, "counter_floor": 0,
             "issued_ns": settings["issued_ns"], "expires_ns": settings["expires_ns"]}
    original = receiver._canonical(grant)
    files.update({slot: b"", policy: original, path / "commissioning-intent.json": intent,
                  path / "proof-identity": b"synthetic, never used"})
    (target / "custody").mkdir(parents=True)
    controller = owner_source_use._create_owner_source_use_controller_v1(root)
    for changes in ({"release_digest": ""}, {"purpose": "USE_ADMIT"}, {"configuration_fingerprint": "f" * 64},
                    {"state": "WITHDRAWN"}, {"expires_ns": settings["issued_ns"]}, {"credential_id": "bad"}):
        files[policy] = receiver._canonical({**grant, **changes})
        with pytest.raises((ValueError, RuntimeError)):
            controller.preview_treasury_bottoma_preparation_v1()
        assert not files[slot] and root.operation is None
    files[policy] = original
    claims, starts, failures = {}, [], []

    def retain(store, fixture, purpose, data):
        assert store is claims and fixture == scope["fixture"]
        assert (fixture, purpose) not in claims
        claims[fixture, purpose] = data

    def fresh(store, fixture):
        if (fixture, "claim") in store:
            raise receiver.TreasuryTransportError("SPENT")

    def start(directory, raw, plan, signer, current):
        current()
        assert signer is peer and plan == settings and raw == pending
        claim = receiver._verified(claims[scope["fixture"], "claim"], "station_prepare_hello_claim", peer.public_key())
        assert claim["counter"] == 1 and not starts
        starts.append(claim)
        ledger = directory / "custody" / plan["fixture"] / "rehearsal.sqlite"
        ledger.parent.mkdir(mode=0o700)
        ledger.touch(mode=0o600)
        return receiver._initialize_station_binding_v1(ledger, raw, signer, "receiver")

    class Pipe:
        def __init__(self):
            self.lines = Queue()
            self.frames = []

        def write(self, data):
            self.frames.append(bytes(data))
            self.lines.put(bytes(data))
            return len(data)

        def flush(self):
            pass

        def close(self):
            self.lines.put(b"")

        def readline(self, size):
            return self.lines.get(timeout=5)

        read = readline

    sent, received = Pipe(), Pipe()

    def gate():
        try:
            receiver._serve_station_prepare_hello_streams_v1(target, grant["release_digest"], original, claims,
                                                              lambda: None, sent, received)
        except BaseException as exc:
            failures.append(exc)
        finally:
            received.close()

    service = Thread(target=gate, daemon=True)

    def wait(timeout):
        service.join(timeout)
        assert not service.is_alive()
        return int(bool(failures))

    def spawn(argv):
        assert argv[-4:] == ("-i", str(path / "proof-identity"), "qtt-l09-proof@bottomA", "qtt-l09-prepare-proof")
        service.start()
        return SimpleNamespace(stdin=sent, stdout=received, wait=wait, kill=sent.close,
                               poll=lambda: None if service.is_alive() else int(bool(failures)))

    patch.setattr(receiver, "_station_preparation_inputs_v1",
                  lambda directory: nullcontext((pending, settings, peer, lambda: None)))
    patch.setattr(receiver, "_station_prepare_hello_retain_v1", retain)
    patch.setattr(receiver, "_station_prepare_custody_v1",
                  lambda directory: (directory / "custody", (directory / "custody").stat()))
    patch.setattr(receiver, "_station_prepare_hello_require_unspent_v1", fresh)
    patch.setattr(receiver, "_station_prepare_storage_v1", start)
    patch.setattr(receiver, "_station_prepare_hello_sync_binding_v1", lambda *_: None)
    patch.setattr(receiver, "_station_prepare_hello_watchdog_v1", lambda _: nullcontext())
    patch.setattr(receiver, "_spawn", spawn)
    patch.setattr(bridge, "os", SimpleNamespace(environ={"SystemRoot": str(windows)}))
    patch.setattr(native, "_webauthn_table_v1", lambda actual: (
        SimpleNamespace(WebAuthNGetCancellationId=lambda _: 0, WebAuthNCancelCurrentOperation=lambda _: 0),
        SimpleNamespace(GUID=ctypes.c_uint64)))
    patch.setattr(native, "_acquire_native_response_v1", lambda actual, operation: (
        _source_use_signed_response(private, operation.authentication, handle=b"u" * 32), root.sid, root.sid))
    preview = controller.preview_treasury_bottoma_preparation_v1()
    assert preview["release_digest"] == grant["release_digest"] and not service.is_alive()
    controller.start_treasury_bottoma_preparation_v1(preview["preview_ref"])
    action = controller._bottoma_preparation
    try:
        deadline = time.monotonic() + 5
        while root.operation is None and action.worker.is_alive() and time.monotonic() < deadline:
            controller._advance_bottoma_preparation_v1()
            time.sleep(0.005)
        assert root.operation is not None
        root.operation.worker.join(5)
        reference, response, error = native._take_native_completion_v1(root)
        assert error is None
        controller.complete_action_v1(reference, response)
        action.worker.join(5)
    finally:
        if action.worker.is_alive():
            controller.cancel_v1()
            sent.close()
            action.worker.join(5)
    assert not failures and not service.is_alive() and not action.worker.is_alive()
    assert controller.read_treasury_bottoma_preparation_status_v1()["disposition"] == "PREPARED"
    assert len(starts) == 1 and files[slot] == claims[scope["fixture"], "result"]
    assert receiver._verified(files[slot], "station_prepare_hello_result", peer.public_key())[
        "station_binding_fingerprint"] == expected
    assert len(sent.frames) == len(received.frames) == 2
    assertion = sent.frames[1].rstrip(b"\n")
    assert set(json.loads(assertion)) == {"credential_id", "authenticator_data", "client_data", "signature"}
    with pytest.raises(receiver.TreasuryTransportError):
        receiver._verify_station_prepare_hello_assertion_v1(assertion, b"another challenge", grant)
    with pytest.raises(receiver.TreasuryTransportError):
        receiver._verify_station_prepare_hello_assertion_v1(intent, received.frames[0].rstrip(b"\n"), grant)
    with pytest.raises((ValueError, RuntimeError)):
        controller.preview_treasury_bottoma_preparation_v1()
    assert len(starts) == 1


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


_OBSERVE_CANDIDATE_CHILD = """
import json
import os
from importlib import import_module
from pathlib import Path
import sys

sys.path[:0] = [sys.argv[1], *sys.argv[6:]]
wire = import_module(sys.argv[2])
record, read = wire._record, wire._read_record

def trace(operation, purpose, value):
    with Path(TRACE).open('a', encoding='ascii') as output:
        output.write(json.dumps([os.getpid(), operation, purpose, None if value is None else value.hex()]) + '\\n')

def observe_record(ledger, purpose, value):
    record(ledger, purpose, value)
    trace('committed', purpose, value)

def observe_read(ledger, purpose):
    value = read(ledger, purpose)
    trace('reread', purpose, value)
    return value

wire._record, wire._read_record = observe_record, observe_read
trace('started', sys.argv[3], None)
"""


_STATION_CHILD = """
from cryptography.hazmat.primitives.asymmetric import ec

def deny_outside_fixture(*args, **kwargs):
    raise AssertionError("station pipe fixture attempted key generation")

def fence_fixture(event, args):
    if event.startswith('socket.') or event in ('subprocess.Popen', '_winapi.CreateProcess', 'os.system',
                                                'os.spawn', 'os.exec', 'os.posix_spawn', 'os.startfile'):
        raise AssertionError("station pipe fixture attempted networking or a subprocess")

sys.addaudithook(fence_fixture)
wire.Ed25519PrivateKey.generate = ec.generate_private_key = deny_outside_fixture
directory = Path(STATION_DIRECTORY)

if STATION_WALL_NS is not None:
    from types import SimpleNamespace
    wire.time = SimpleNamespace(time_ns=lambda: STATION_WALL_NS, monotonic_ns=wire.time.monotonic_ns, sleep=wire.time.sleep)

if STATION_DROP_BINDING:
    import sqlite3
    from contextlib import closing
    traced_record = wire._record

    def remove_binding_after_claim(ledger, purpose, value):
        traced_record(ledger, purpose, value)
        if purpose == "receiver_claim":
            with closing(sqlite3.connect(ledger)) as database, database:
                database.execute("DELETE FROM receipt WHERE purpose = 'station_binding'")
            trace('removed', 'station_binding', None)

    wire._record = remove_binding_after_claim

def private_read(name, maximum):
    assert name in {"station.json", "recipient.ed25519"}
    with (directory / name).open("rb") as stream:
        return stream.read(maximum + 1)

def private_ledger(fixture):
    assert fixture == sys.argv[4]
    return directory / "rehearsal.sqlite"

wire._serve_rehearsal_receiver_streams_v1(private_read, private_ledger, sys.stdin.buffer, sys.stdout.buffer)
"""


def _observe_candidate_pipe(monkeypatch, tmp_path, station=None):
    # The trace is appended inside the same receiver subprocess that owns the ledger.
    # The source process sees signed bytes and test observations only.
    trace_path = tmp_path / "receiver-trace.jsonl"
    write, read, verify = os.write, receiver._read_record, receiver._verified
    children, controls, writes, readbacks, statuses = [], [], [], [], []

    def observed_write(child, send, data):
        prior_readbacks, prior_statuses = tuple(readbacks), tuple(statuses)
        count = send(data)
        if count:
            writes.append((child.pid, bytes(data[:count]), prior_readbacks, prior_statuses))
        return count

    class ObservedInput:
        def __init__(self, child):
            self.child, self.stream = child, child.stdin

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def write(self, data):
            return observed_write(self.child, self.stream.write, data)

    def observe_spawn(spawn, register):
        def observed(argv):
            if station is not None:
                assert argv == station.argv, "station attempted a command outside the local stdio fixture"
                argv = receiver._candidate_receiver_argv_v1("exchange", station.fixture, station.source_pub)
                launcher = (f"STATION_DIRECTORY = {str(station.directory)!r}\n"
                            f"STATION_WALL_NS = {station.settings.receiver_wall_ns!r}\n"
                            f"STATION_DROP_BINDING = {station.drop_binding!r}\n{_STATION_CHILD}")
                argv = (*argv[:5], launcher, *argv[6:])
            executable = sys._base_executable if os.name == "nt" else sys.executable
            assert argv[:5] == (executable, "-I", "-B", "-S", "-c")
            role, fixture, public_key = argv[8:11]
            assert receiver._nonce(fixture) and receiver._nonce(public_key)
            launcher = f"TRACE = {str(trace_path)!r}\n{_OBSERVE_CANDIDATE_CHILD}\n{argv[5]}"
            process = spawn((*argv[:5], launcher, *argv[6:]))
            if role == "exchange":
                process.stdin = ObservedInput(process)
            register(role, process)
            assert process.pid != os.getpid()
            return process

        return observed

    def observe_read(ledger, purpose):
        wire = read(ledger, purpose)
        if wire is not None:
            readbacks.append((purpose, wire))
        return wire

    def observe_verify(wire, kind, key):
        facts = verify(wire, kind, key)
        if kind == "synthetic_candidate_status":
            statuses.append((wire, facts))
        return facts

    def observe_write(fd, data):
        child = next((child for child in children if not child.stdin.closed and fd == child.stdin.fileno()), None)
        return write(fd, data) if child is None else observed_write(child, lambda data: write(fd, data), data)

    def traces():
        if not trace_path.exists():
            return ()
        rows = map(json.loads, trace_path.read_text("ascii").splitlines())
        return tuple((pid, operation, purpose, None if value is None else bytes.fromhex(value))
                     for pid, operation, purpose, value in rows)

    def retained(purpose):
        values = {value for _, operation, label, value in traces() if operation == "committed" and label == purpose}
        assert len(values) <= 1
        return next(iter(values), None)

    def sent(process):
        return b"".join(data for pid, data, _, _ in writes if pid == process.pid)

    monkeypatch.setattr(receiver, "_spawn", observe_spawn(receiver._spawn, lambda role, child: children.append(child)))
    monkeypatch.setattr(receiver, "_spawn_candidate_control_v1", observe_spawn(
        receiver._spawn_candidate_control_v1, lambda role, child: controls.append((role, child)),
    ))
    monkeypatch.setattr(receiver, "_read_record", observe_read)
    monkeypatch.setattr(receiver, "_verified", observe_verify)
    monkeypatch.setattr(os, "write", observe_write)
    return SimpleNamespace(children=children, controls=controls, writes=writes, readbacks=readbacks, read=read,
                           statuses=statuses, traces=traces, retained=retained, sent=sent)


def _assert_candidate_children_reaped(pipe):
    assert pipe.children
    observed = (*pipe.children, *(child for _, child in pipe.controls))
    assert {child.pid for child in observed} == {pid for pid, operation, _, _ in pipe.traces() if operation == "started"}
    assert all(child.poll() is not None and child.stdin.closed and child.stdout.closed for child in observed)


def _split_candidate_ready_request(sent, offer):
    setup, remainder = sent.split(offer + b"\n", 1)
    assert setup.endswith(b"\n")
    assert [json.loads(frame)["kind"] for frame in setup.splitlines()] == [
        "synthetic_candidate_configuration", "synthetic_candidate_endorsement", "synthetic_candidate_execution",
    ]
    query, newline, remainder = remainder.partition(b"\n")
    assert newline and json.loads(query)["kind"] == "synthetic_candidate_status_request"
    assert json.loads(query)["facts"]["purpose"] == "ready"
    return remainder


def _guard_candidate_recipient_files(monkeypatch):
    attempts = []

    def guard(operation):
        def guarded(*args, **kwargs):
            path = args[0] if args else kwargs.get("path", kwargs.get("file", kwargs.get("database")))
            if isinstance(path, (str, bytes, os.PathLike)) and "qtt-l09-rehearsal-receiver-" in os.fsdecode(path).lower():
                attempts.append(path)
                pytest.fail("the source process tried to access recipient custody")
            return operation(*args, **kwargs)

        return guarded

    for module, names in ((builtins, ("open",)), (io, ("open",)), (sqlite3, ("connect",)),
                          (os, ("open", "stat", "lstat", "scandir", "listdir", "mkdir", "unlink", "rmdir"))):
        for name in names:
            monkeypatch.setattr(module, name, guard(getattr(module, name)))
    return attempts


def _wait_for_treasury_action(controller):
    deadline = time.monotonic() + 12
    status = controller.read_treasury_status_v1()
    while status["disposition"] == "RUNNING" and time.monotonic() < deadline:
        time.sleep(0.01)
        status = controller.read_treasury_status_v1()
    assert status["disposition"] != "RUNNING", "Treasury worker did not reach a terminal state"
    return SimpleNamespace(**status)


def _station_fixture_signers():
    # The first two public RFC 8032 Ed25519 test vectors. These identities only
    # exist in the local pipe fixture and must never qualify an installed role.
    return tuple(Ed25519PrivateKey.from_private_bytes(bytes.fromhex(seed)) for seed in (
        "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
        "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
    ))


def _signed_station_intent(scope, key, intent, **changes):
    return receiver._signed("station_commissioning_intent", {
        "schema_id": "L09-SYNTHETIC-COMMISSIONING-INTENT/1", "role": "source",
        "assignment": scope["assignment"], "configuration_fingerprint": scope["configuration_fingerprint"],
        "intent": intent, **changes,
    }, key)


@contextmanager
def _enrolled_station_rehearsal(monkeypatch, tmp_path, *, verify_native_custody=False, drop_binding=False,
                               intent="OBSERVE_SUCCESS"):
    import ctypes

    from src.qtt.service import owner_source_use, owner_source_use_windows as native, treasury_receiver_authority
    from tests.stage1_prediction_markets.qku_computation_control_plane.security.test_deserialization_safety import (
        _source_use_signed_response, _source_use_synthetic_key, _synthetic_source_use_root,
    )

    tmp_path.mkdir()
    from cryptography.hazmat.primitives.asymmetric import ec

    # Load the fixed public RFC 6979 P-256 signing vector for the test-only
    # WebAuthn response. Keep the shared enrollment builder and real verifier.
    private = ec.derive_private_key(
        int("C9AFA9D845BA75166B5C215767B1D6934E50C3DB36E89B127B8A622B120F6721", 16), ec.SECP256R1(),
    )
    with monkeypatch.context() as fixture_key:
        fixture_key.setattr(ec, "generate_private_key", lambda curve: private)
        _, enrollment = _source_use_synthetic_key()
    enrollment = replace(enrollment, enrollment_ref="TEST::L09::ENROLLED_STATION", owner_ref="TEST::L09::OWNER")
    source_key, receiver_key = _station_fixture_signers()
    source_pub = source_key.public_key().public_bytes_raw().hex()
    recipient_pub = receiver_key.public_key().public_bytes_raw().hex()
    fixture = receiver.fingerprint_v1(receiver._canonical([source_pub, tmp_path.name]))
    station = SimpleNamespace(fixture=fixture, source_pub=source_pub, drop_binding=drop_binding,
                              directory=tmp_path / "qtt-l09-rehearsal-receiver-station")
    source_directory = tmp_path / "l09-station-rehearsal" / "custody" / fixture
    source_directory.parent.mkdir(parents=True)
    source_ledger = _new_ledger(source_directory, "rehearsal.sqlite")
    recipient_ledger = _new_ledger(station.directory, "rehearsal.sqlite")
    now = time.time_ns()
    manifest = {
        "schema_version": "QTT_TREASURY_STATION_REHEARSAL_V1", "enabled": True, "fixture": fixture,
        "enrollment_ref": enrollment.enrollment_ref, "owner_ref": enrollment.owner_ref,
        "approval_sid": enrollment.approval_sid, "source_key": source_pub, "recipient_key": recipient_pub,
        "issued_ns": now - 1_000_000_000, "expires_ns": now + 40_000_000_000,
    }
    settings = SimpleNamespace(raw=receiver._canonical(manifest), reject_assertion=False, outer_exit=None, depth=0,
                               receiver_wall_ns=None)
    station.settings = settings
    _, scope = receiver._station_rehearsal_manifest_v1(settings.raw)
    settings.intent = _signed_station_intent(scope, source_key, intent)
    (station.directory / "station.json").write_bytes(settings.raw)
    (station.directory / "recipient.ed25519").write_bytes(receiver_key.private_bytes_raw())
    (station.directory / "recipient.ed25519").chmod(0o600)
    (station.directory / "station.json").chmod(0o600)
    for role, ledger, key in (("source", source_ledger, source_key), ("receiver", recipient_ledger, receiver_key)):
        receiver._record(ledger, "station_binding", receiver._signed(
            "station_rehearsal_ledger", {**scope, "role": role}, key,
        ))

    class Guid(ctypes.Structure):
        _fields_ = [("bytes", ctypes.c_ubyte * 16)]

    with _synthetic_source_use_root(enrollment=enrollment, private=private) as protected:
        if verify_native_custody:
            with monkeypatch.context() as boundary:
                _assert_station_native_custody(boundary, protected.root, tmp_path, manifest, source_key, settings.intent,
                                               private)
        argv_type = treasury_receiver_authority._StationRehearsalArgvV1
        station.argv = argv_type(
            ("test-station-stdio",), protected.root, source_directory.parent.parent,
            (("known_hosts", "a" * 64), ("ssh-identity", "b" * 64)),
            (123, b"fixture-intent-0"), receiver.fingerprint_v1(settings.intent),
        )
        station.argv.source_custody_identity = ((123, b"fixture-custody0"), (123, b"fixture-ledger-0"))
        hold_argv = argv_type.hold_v1
        monkeypatch.setattr(argv_type, "hold_v1", lambda argv: nullcontext() if argv is station.argv else hold_argv(argv))

        @contextmanager
        def station_custody(root):
            assert root is protected.root
            settings.depth += 1
            try:
                if settings.raw is None:
                    yield None
                else:
                    yield settings.raw, source_key.private_bytes_raw(), source_ledger, station.argv, settings.intent
                if settings.depth == 1 and settings.outer_exit is not None:
                    settings.outer_exit()
            finally:
                settings.depth -= 1

        def deny_public_access(*args, **kwargs):
            pytest.fail("station rehearsal tried to open public custody")

        def acquire(root, operation):
            assert root is protected.root and operation.authentication.operation == "GET"
            protected.counter[0] += 1
            raw = _source_use_signed_response(private, operation.authentication, counter=protected.counter[0])
            if settings.reject_assertion:
                raw = replace(raw, signature=b"invalid fixture signature")
            return raw, root.sid, root.sid

        def start(preview, controller=protected.controller, *, before_complete=lambda: None):
            status = controller.start_treasury_action_v1(preview["preview_ref"])
            assert status["disposition"] == "AUTHENTICATING"
            assert receiver._read_record(source_ledger, "source_claim") is None
            operation = protected.root.operation
            operation.worker.join(4)
            assert not operation.worker.is_alive()
            reference, raw, error = native._take_native_completion_v1(protected.root)
            assert error is None
            before_complete()
            return controller.complete_action_v1(reference, raw)

        monkeypatch.setattr(treasury_receiver_authority, "_station_rehearsal_custody_v1", station_custody)
        monkeypatch.setattr(treasury_receiver_authority, "_native_station", deny_public_access)
        monkeypatch.setattr(treasury_receiver_authority, "run_public_preflight", deny_public_access)
        monkeypatch.setattr(native, "_treasury_ledger_custody_v1", deny_public_access)
        monkeypatch.setattr(native, "_webauthn_table_v1", lambda root: (
            SimpleNamespace(WebAuthNGetCancellationId=lambda guid: 0, WebAuthNCancelCurrentOperation=lambda guid: 0),
            SimpleNamespace(GUID=Guid),
        ))
        monkeypatch.setattr(native, "_acquire_native_response_v1", acquire)
        recipient_access = _guard_candidate_recipient_files(monkeypatch)
        pipe = _observe_candidate_pipe(monkeypatch, tmp_path, station=station)
        restart_slot = SimpleNamespace(present=True, raw=b"", readback_failed=False, opens=[], writes=[])

        @contextmanager
        def station_evidence(root, fixture, name):
            assert root is protected.root and fixture == station.fixture and name == "restart-audit.json"
            restart_slot.opens.append(len(pipe.children))
            if not restart_slot.present or restart_slot.raw:
                raise receiver.TreasuryTransportError("FIXTURE_HANDOFF_UNAVAILABLE")

            def write(raw):
                assert type(raw) is bytes and raw and not restart_slot.raw
                assert root.operation is None and root.completion_worker is None
                assert settings.depth > 0
                assert pipe.children and pipe.children[-1].poll() is not None
                restart_slot.raw = raw
                restart_slot.writes.append(raw)
                if restart_slot.readback_failed:
                    raise OSError("fixture retained the write but lost exact readback")
                return restart_slot.raw

            yield write

        monkeypatch.setattr(native, "_station_evidence_handoff_v1", station_evidence)
        yield SimpleNamespace(controller=protected.controller, start=start, pipe=pipe, settings=settings,
                              manifest=manifest, source_key=source_key.public_key(),
                              receiver_key=receiver_key.public_key(), ledger=source_ledger, scope=scope,
                              sign_intent=lambda intent, **changes: _signed_station_intent(scope, source_key, intent, **changes),
                              root=protected.root, argv=station.argv, restart_slot=restart_slot,
                              reopen=lambda: owner_source_use._create_owner_source_use_controller_v1(protected.root))
        assert not recipient_access


def _assert_station_native_custody(monkeypatch, root, directory, manifest, source_key, intent, private):
    import ctypes

    from src.qtt.service import owner_source_use, owner_source_use_windows as native, treasury_receiver_authority as authority
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import ContractValidationError

    path = directory / "l09-station-rehearsal"
    windows = directory / "windows"
    system = windows / "System32"
    ssh = system / "OpenSSH" / "ssh.exe"
    ssh.parent.mkdir(parents=True)
    ssh.touch()  # A path witness used only by the argument builder.
    ledger = path / "custody" / manifest["fixture"] / "rehearsal.sqlite"
    raw_key = source_key.private_bytes_raw()
    files = {path / "station.json": receiver._canonical(manifest), path / "source.ed25519": raw_key,
             path / "commissioning-intent.json": intent,
             path / "known_hosts": b"synthetic host pin", path / "ssh-identity": b"synthetic login identity"}
    directories = {path, path / "custody", ledger.parent}
    held, closed = [], []
    identities = {}
    handoff_directory = path / "handoff"
    slot_events = []
    slot_mask = 0x120083
    corrupt_readback = False

    def file_identity(member):
        return identities.setdefault(member, len(identities) + 1).to_bytes(16, "little")

    def state(api, handle, member, is_directory):
        assert api is root.api and held[handle - 1] == member and is_directory == (member in directories)
        size = member.stat().st_size if member == ledger else len(files.get(member, b""))
        return (123, file_identity(member), 16 if is_directory else 32, size, 1, is_directory)

    def hold(api, member, is_directory, sid, retained):
        assert sid == root.sid and (member.is_relative_to(path) and member in (*files, *directories, ledger))
        held.append(member)
        handle = len(held)
        retained.append(handle)
        return handle, state(api, handle, member, is_directory)

    def hold_ledger(actual_root, member, is_directory, retained, *, pin_rename):
        assert actual_root is root and pin_rename and member in (ledger.parent, ledger)
        return hold(root.api, member, is_directory, root.sid, retained)

    def open_slot(name, access, sharing, security, creation, flags, template):
        member = Path(name)
        assert member.parent == handoff_directory / ledger.parent.name
        assert member.name in ("source-preparation.json", "bottoma-preparation.json")
        assert (access, sharing, security, creation, flags, template) == (0x120083, 0, None, 3, 0x200000, None)
        slot_events.append(("open", member))
        if member not in files:
            return ctypes.c_void_p(-1).value
        held.append(member)
        return len(held)

    def write_slot(handle, buffer, size, returned, overlapped):
        member = held[handle - 1]
        assert member.is_relative_to(handoff_directory) and not files[member] and overlapped is None
        files[member] = ctypes.string_at(buffer, size)
        ctypes.cast(returned, ctypes.POINTER(ctypes.c_uint32)).contents.value = size
        slot_events.append(("write", member))
        return 1

    def flush_slot(handle):
        slot_events.append(("flush", held[handle - 1]))
        return 1

    def seek_slot(handle, offset, returned, origin):
        assert getattr(offset, "value", offset) == origin == 0
        if returned is not None:
            ctypes.cast(returned, ctypes.POINTER(ctypes.c_int64)).contents.value = 0
        slot_events.append(("seek", held[handle - 1]))
        return 1

    def read_bytes(api, handle, size, maximum):
        member = held[handle - 1]
        raw = files[member]
        assert api is root.api and len(raw) == size <= maximum
        if member.is_relative_to(handoff_directory):
            slot_events.append(("read", member))
            if corrupt_readback:
                return b"x" + raw[1:]
        return raw

    observe_acl = native._observe_acl_v1

    def acl(api, handle):
        original = observe_acl(api, handle)
        if held[handle - 1].is_relative_to(handoff_directory) and held[handle - 1].suffix == ".json":
            original["aces"] = tuple((sid, slot_mask if sid == root.sid else mask, flags, kind)
                                     for sid, mask, flags, kind in original["aces"])
        return original

    monkeypatch.setattr(root, "control_path", directory)
    monkeypatch.setattr(root.api.kernel, "CloseHandle", lambda handle: closed.append(handle) or 1)
    monkeypatch.setattr(root.api.kernel, "CreateFileW", open_slot)
    monkeypatch.setattr(root.api.kernel, "WriteFile", write_slot, raising=False)
    monkeypatch.setattr(root.api.kernel, "FlushFileBuffers", flush_slot, raising=False)
    monkeypatch.setattr(root.api.kernel, "SetFilePointerEx", seek_slot, raising=False)
    monkeypatch.setattr(native, "_open_control_object_v1", hold)
    monkeypatch.setattr(native, "_open_retained_public_data_object_v1", hold_ledger)
    monkeypatch.setattr(native, "_object_state_v1", state)
    monkeypatch.setattr(native, "_observe_acl_v1", acl)
    monkeypatch.setattr(native, "_read_control_bytes_v1", read_bytes)
    monkeypatch.setattr(native, "_check_public_data_acl_v1", lambda *args: None)
    monkeypatch.setattr(native, "_treasury_system_directories_v1", lambda: (windows, system))
    monkeypatch.setattr(authority, "os", SimpleNamespace(
        name="nt", environ={"SystemRoot": str(windows), "WINDIR": str(windows)},
    ))
    with authority._station_rehearsal_custody_v1(root) as (raw, key, output_ledger, argv, signed_intent):
        assert raw == files[path / "station.json"] and key == raw_key and output_ledger == ledger
        assert signed_intent == intent
        assert argv.source_custody_identity == (
            state(root.api, held.index(ledger.parent) + 1, ledger.parent, True)[:2],
            state(root.api, held.index(ledger) + 1, ledger, False)[:2],
        )
        assert argv[:6] == (str(ssh), "-F", "NUL", "-T", "-b", "10.250.0.1")
        assert argv[-4:] == ("-i", str(path / "ssh-identity"), "qtt-l09-rehearsal@bottomA", "qtt-l09-station-rehearsal")
        assert {f"UserKnownHostsFile={path / 'known_hosts'}", "GlobalKnownHostsFile=NUL", "IdentitiesOnly=yes",
                "StrictHostKeyChecking=yes", "IdentityAgent=none", "ClearAllForwardings=yes",
                "ConnectionAttempts=1"} <= set(argv)
    assert closed == list(range(len(held), 0, -1))

    for member in (path / "known_hosts", path / "ssh-identity"):
        controller = owner_source_use._create_owner_source_use_controller_v1(root)
        preview = controller.preview_treasury_action_v1()
        assert preview["mode"] == "STATION_REHEARSAL"
        original = files[member]
        files[member] = b"x" * len(original)
        status = controller.start_treasury_action_v1(preview["preview_ref"])
        assert (status["disposition"], status["reason"], status["dispatch_ref"]) == (
            "BLOCKED", "STATION_REHEARSAL_CUSTODY_CHANGED", None,
        )
        assert root.operation is None and controller.read_treasury_annotation_v1() is None
        assert receiver._read_record(ledger, "source_confirmation") is None
        assert receiver._read_record(ledger, "source_claim") is None
        files[member] = original

    files[path / "station.json"] = receiver._canonical({**manifest, "enabled": False})
    before = len(held)
    with authority._station_rehearsal_custody_v1(root) as disabled:
        assert disabled is None
    assert held[before:] == [path, path / "station.json"]

    # A second, unused assignment uses custodian-created storage and no transport.
    pending = receiver._canonical({**manifest, "fixture": "c" * 64})
    files[path / "pending-station.json"] = pending
    with pytest.raises(receiver.TreasuryTransportError, match="STATION_PREPARATION_DISABLED_REQUIRED"):
        authority.prepare_station_source_v1(root)
    disabled = receiver._canonical({"schema_version": manifest["schema_version"], "enabled": False})
    files[path / "station.json"] = disabled
    request = path / "pending-intent.json"

    def reserve_fixture(raw):
        nonlocal ledger
        files[path / "pending-station.json"] = raw
        _, scope = receiver._pending_station_v1(disabled, raw)
        ledger = path / "custody" / scope["fixture"] / "rehearsal.sqlite"
        ledger.parent.mkdir(mode=0o700)
        ledger.touch(mode=0o600)
        handoff = handoff_directory / scope["fixture"]
        directories.update((ledger.parent, handoff_directory, handoff))
        setup = {"schema_id": "L09-SYNTHETIC-COMMISSIONING-PREPARE/1", "volume": 123,
                 "ledger_id": file_identity(ledger).hex(), "directory_id": file_identity(ledger.parent).hex(),
                 "configuration_fingerprint": scope["configuration_fingerprint"], "intent": "STOP_AFTER_READY"}
        files[request] = receiver._canonical(setup)
        return scope, setup, handoff / "source-preparation.json"

    scope, setup, slot = reserve_fixture(pending)
    with pytest.raises((receiver.TreasuryTransportError, RuntimeError)):
        authority.prepare_station_source_v1(root)
    assert ledger.stat().st_size == 0 and slot not in files
    files[slot] = b""
    slot_mask |= 0x4
    with pytest.raises((receiver.TreasuryTransportError, RuntimeError)):
        authority.prepare_station_source_v1(root)
    assert ledger.stat().st_size == 0 and files[slot] == b""
    slot_mask = 0x120083

    controller = owner_source_use._create_owner_source_use_controller_v1(root)
    with monkeypatch.context() as denied:
        denied.setattr(root, "completion_worker", object())
        with pytest.raises(ContractValidationError):
            controller.prepare_treasury_station_source_v1()
    with monkeypatch.context() as denied:
        denied.setattr(controller, "_authority", None)
        with pytest.raises(ContractValidationError):
            controller.prepare_treasury_station_source_v1()
    assert ledger.stat().st_size == 0 and files[slot] == b""

    files[path / "pending-station.json"] = receiver._canonical({**json.loads(pending),
        "source_key": manifest["recipient_key"], "recipient_key": manifest["source_key"]})
    with pytest.raises(receiver.TreasuryTransportError, match="STATION_REHEARSAL_KEY_MISMATCH"):
        authority.prepare_station_source_v1(root)
    files[path / "pending-station.json"] = receiver._canonical({**json.loads(pending),
        "issued_ns": manifest["issued_ns"] - 2_000_000_000, "expires_ns": manifest["issued_ns"]})
    with pytest.raises(receiver.TreasuryTransportError, match="STATION_PREPARATION_INVALID"):
        authority.prepare_station_source_v1(root)
    files[path / "pending-station.json"] = pending
    for bad in ({"ledger_id": "f" * 32}, {"intent": "PUBLIC"}, {"configuration_fingerprint": "d" * 64}):
        files[request] = receiver._canonical({**setup, **bad})
        with pytest.raises(receiver.TreasuryTransportError):
            authority.prepare_station_source_v1(root)
        assert ledger.stat().st_size == 0
    files[request] = receiver._canonical(setup)
    before = len(held)
    slot_events.clear()
    displayed = _run_station_preparation_ui(monkeypatch, root, controller, slot_events)
    assert path / "ssh-identity" not in held[before:] and path / "known_hosts" not in held[before:]
    assert slot_events == [(operation, slot) for operation in ("open", "write", "flush", "seek", "read")]
    signed_intent = _signed_station_intent(scope, source_key, "STOP_AFTER_READY")
    with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as store:
        [(binding,)] = store.execute("SELECT signed_text FROM receipt WHERE purpose = 'station_binding'").fetchall()
    source_binding = receiver.fingerprint_v1(binding)
    exact = receiver._canonical({"schema_id": "L09-SYNTHETIC-COMMISSIONING-SOURCE-PREPARATION/1",
        "assignment": scope["assignment"], "configuration_fingerprint": scope["configuration_fingerprint"],
        "intent": signed_intent.decode("ascii"), "binding_fingerprint": source_binding})
    assert files[slot] == exact
    assert source_binding in displayed and receiver.fingerprint_v1(signed_intent) in displayed
    assert all(value not in displayed for value in (str(slot), json.loads(signed_intent)["signature"], raw_key.hex()))
    assert files[path / "station.json"] == disabled
    with pytest.raises(receiver.TreasuryTransportError, match="STATION_FRESH_STORAGE_REQUIRED"):
        authority.prepare_station_source_v1(root)
    assert files[slot] == exact

    peer_store = directory / "standalone" / "custody" / scope["fixture"] / "rehearsal.sqlite"
    peer_store.parent.mkdir(parents=True, mode=0o700)
    peer_store.touch(mode=0o600)
    _, peer_key = _station_fixture_signers()
    with pytest.raises(receiver.TreasuryTransportError, match="STATION_REHEARSAL_KEY_MISMATCH"):
        receiver._initialize_station_binding_v1(peer_store, pending, source_key, "receiver")
    sidecar = peer_store.with_name("rehearsal.sqlite-wal")
    sidecar.touch()
    with pytest.raises(receiver.TreasuryTransportError, match="STATION_FRESH_STORAGE_REQUIRED"):
        receiver._initialize_station_binding_v1(peer_store, pending, peer_key, "receiver")
    sidecar.unlink()
    peer_binding = receiver._initialize_station_binding_v1(peer_store, pending, peer_key, "receiver")
    for member, role, signer, digest in ((ledger, "source", source_key, source_binding),
                                         (peer_store, "receiver", peer_key, peer_binding)):
        with closing(sqlite3.connect(member.as_uri() + "?mode=ro", uri=True)) as store:
            assert store.execute("PRAGMA journal_mode").fetchone() == ("delete",)
            [(purpose, signed)] = store.execute("SELECT purpose, signed_text FROM receipt").fetchall()
        assert purpose == "station_binding" and receiver.fingerprint_v1(signed) == digest
        assert receiver._verified(signed, "station_rehearsal_ledger", signer.public_key()) == {**scope, "role": role}
    _assert_receiver_preparation(monkeypatch, directory / "receiver-package", disabled, pending, peer_key, peer_binding)
    with monkeypatch.context() as gate:
        _assert_bottoma_preparation(gate, root, path, files, pending, signed_intent, private, peer_key,
                                    peer_binding, directory / "offline-target", windows)
    assert files[slot] == exact and files[path / "station.json"] == disabled
    assert receiver._read_record(ledger, "source_claim") is None
    assert receiver._read_record(ledger, "source_confirmation") is None

    _, _, uncertain = reserve_fixture(receiver._canonical({**manifest, "fixture": "d" * 64}))
    files[uncertain] = b""
    corrupt_readback = True
    with pytest.raises((receiver.TreasuryTransportError, RuntimeError)):
        controller.prepare_treasury_station_source_v1()
    before_retry, exact_retained = ledger.read_bytes(), files[uncertain]
    assert before_retry and exact_retained
    corrupt_readback = False
    with pytest.raises(receiver.TreasuryTransportError, match="STATION_FRESH_STORAGE_REQUIRED"):
        controller.prepare_treasury_station_source_v1()
    assert ledger.read_bytes() == before_retry and files[uncertain] == exact_retained
    assert files[path / "station.json"] == disabled


def _run_station_preparation_ui(monkeypatch, root, controller, slot_events):
    import ctypes

    from src.qtt.service import owner_source_use_windows as native

    window = SimpleNamespace(callback=None, alive=True, text={}, writes=[], controls={}, enabled={})

    def register(pointer):
        window.callback = pointer._obj.procedure
        return 1

    def create(*args):
        parent, control = args[8:10]
        if parent is None:
            return 7
        assert parent == 7
        window.controls[control] = args[2]
        return 100 + control

    def update(handle):
        assert window.enabled[125]
        for wparam, lparam in ((25, 0), ((1 << 16) | 25, 125), (25, 125)):
            window.callback(handle, 0x111, wparam, lparam)
            window.writes.append(sum(event == "write" for event, _ in slot_events))
        return 1

    def destroy(handle):
        assert handle == 7 and window.alive
        window.alive = False
        window.callback(handle, 2, 0, 0)
        return 1

    def process_id(handle, pointer):
        assert handle == 7
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_uint32)).contents.value = 501
        return 601

    def display(handle, text):
        assert not controller._authority._lock._is_owned()
        window.text[handle] = text
        return 1

    def enable(handle, on):
        window.enabled[handle] = on
        return 1

    def ok(*args):
        return 1

    user = SimpleNamespace(RegisterClassExW=register, UnregisterClassW=ok, CreateWindowExW=create,
        IsWindow=lambda handle: handle == 7 and window.alive, DestroyWindow=destroy,
        GetWindowThreadProcessId=process_id, SetWindowTextW=display, EnableWindow=enable,
        SendMessageW=ok, SetWindowLongPtrW=ok, SetTimer=ok, ShowWindow=ok, UpdateWindow=update,
        GetMessageW=lambda *args: 0, KillTimer=ok,
        PostQuitMessage=ok, DefWindowProcW=ok, MessageBoxW=lambda *args: 6)
    with monkeypatch.context() as local:
        local.setattr(root, "window", root.window)
        local.setattr(native, "_user_table_v1", lambda: user)
        local.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)
        assert native._run_local_window_v1(root, controller) == 0
    assert "Prepare" in window.controls[25] and window.writes == [0, 0, 1] and not window.alive
    return "\n".join(window.text.values())


def _assert_receiver_preparation(monkeypatch, directory, disabled, pending, peer_key, expected):
    """Model Linux ownership on test storage. No packaged path or system identity is opened."""
    import stat

    (directory / "custody").mkdir(parents=True)
    (directory / "station.json").write_bytes(disabled)
    (directory / "pending-station.json").write_bytes(pending)
    (directory / "recipient.ed25519").write_bytes(peer_key.private_bytes_raw())
    role = SimpleNamespace(pw_name="qtt-l09-rehearsal")
    permissions = {"recipient.ed25519": 0o640}

    class PrivatePath(type(directory)):
        def stat(self, **kwargs):
            actual = super().stat(**kwargs)
            mode = permissions.get(self.name, 0o700 if stat.S_ISDIR(actual.st_mode) else 0o600)
            return SimpleNamespace(st_dev=actual.st_dev, st_ino=actual.st_ino, st_size=actual.st_size,
                                   st_ctime_ns=actual.st_ctime_ns, st_nlink=actual.st_nlink, st_uid=1001,
                                   st_mode=stat.S_IFMT(actual.st_mode) | mode)

    def fixture_path(value):
        if value == "/var/lib/qtt/l09-station-rehearsal":
            return PrivatePath(directory)
        assert Path(value).is_relative_to(directory)
        return PrivatePath(value)

    with monkeypatch.context() as local:
        local.setattr(receiver, "Path", fixture_path)
        local.setattr(receiver, "_STATION_PREPARE_STATE", PrivatePath(directory))
        grant = directory / "protected-policy" / "authorization.json"
        local.setattr(receiver, "_STATION_PREPARE_HELLO_GRANT", grant)
        local.setattr(receiver, "sys", SimpleNamespace(platform="linux"))
        local.setitem(sys.modules, "pwd", SimpleNamespace(getpwuid=lambda uid: role))
        local.setattr(receiver, "os", SimpleNamespace(
            name="posix", uname=lambda: SimpleNamespace(nodename="edgexpert-7aa9"), geteuid=lambda: 1001,
            environ={}, fstat=os.fstat, path=os.path,
        ))
        with pytest.raises(receiver.TreasuryTransportError, match="RECEIPT_STORAGE_NOT_PRIVATE"):
            receiver.prepare_station_receiver_v1()
        permissions.clear()
        role.pw_name = "other"
        with pytest.raises(receiver.TreasuryTransportError, match="WRONG_STATION_REHEARSAL_RECEIVER"):
            receiver.prepare_station_receiver_v1()
        assert not list((directory / "custody").iterdir())
        role.pw_name = "qtt-l09-rehearsal"
        # A withdrawn or missing grant under headless policy never falls back
        # to the legacy console path, even for a correctly identified role.
        grant.parent.mkdir()
        with pytest.raises(receiver.TreasuryTransportError, match="^STATION_PREPARATION_HELLO_REQUIRED$"):
            receiver.prepare_station_receiver_v1()
        assert not list((directory / "custody").iterdir())
        grant.parent.rmdir()
        assert receiver.prepare_station_receiver_v1() == expected
        with pytest.raises(FileExistsError):
            receiver.prepare_station_receiver_v1()
    assert (directory / "station.json").read_bytes() == disabled


def _assert_station_scope_denials(station):
    controller, pipe = station.controller, station.pipe
    with pytest.raises(receiver.TreasuryTransportError, match="^SYNTHETIC_ENROLLMENT_REQUIRED$"):
        receiver.SyntheticTreasuryHandoffV1(controller)

    station.settings.raw = None
    preview = controller.preview_treasury_action_v1()
    assert preview["mode"] == "PUBLIC_INACTIVE"
    status = controller.start_treasury_action_v1(preview["preview_ref"])
    assert (status["disposition"], status["reason"]) == ("BLOCKED", "PUBLIC_TREASURY_EXECUTION_NOT_QUALIFIED")
    for changes in (
        {"enabled": False}, {"scope": receiver._PUBLIC_SCOPE},
        {"schema_version": "UNRECOGNIZED"}, {"enrollment_ref": "TEST::OTHER::ENROLLMENT"},
        {"recipient_key": station.manifest["source_key"]},
    ):
        station.settings.raw = receiver._canonical({**station.manifest, **changes})
        try:
            preview = controller.preview_treasury_action_v1()
        except receiver.TreasuryTransportError:
            pass
        else:
            assert preview["mode"] == "PUBLIC_INACTIVE"
            assert controller.start_treasury_action_v1(preview["preview_ref"])["disposition"] == "BLOCKED"
        assert pipe.read(station.ledger, "source_claim") is None
        assert controller.read_treasury_annotation_v1() is None
        assert not pipe.children and not pipe.controls and not pipe.traces()

    station.settings.raw = receiver._canonical(station.manifest)
    station.settings.reject_assertion = True
    preview = controller.preview_treasury_action_v1()
    status = station.start(preview)
    assert (status["disposition"], status["reason"], status["dispatch_ref"]) == (
        "BLOCKED", "STATION_REHEARSAL_AUTHENTICATION_REJECTED", None,
    )
    assert pipe.read(station.ledger, "source_confirmation") is None
    assert pipe.read(station.ledger, "source_commissioning_hello") is None
    assert pipe.read(station.ledger, "source_claim") is None
    assert controller.read_treasury_annotation_v1() is None
    assert not pipe.children and not pipe.controls and not pipe.traces()


def test_station_commissioning_intent_is_pinned_before_hello(monkeypatch, tmp_path):
    with _enrolled_station_rehearsal(monkeypatch, tmp_path / "intent") as station:
        controller, settings, pipe, ledger = station.controller, station.settings, station.pipe, station.ledger
        original = settings.intent
        envelope = json.loads(original)
        bad_signature = ("0" if envelope["signature"][0] != "0" else "1") + envelope["signature"][1:]
        for invalid in (
            None, original + b"\n", receiver._canonical({**envelope, "signature": bad_signature}),
            station.sign_intent("STOP_AFTER_READY", role="receiver"),
            station.sign_intent("STOP_AFTER_READY", assignment="TEST::OTHER::ASSIGNMENT"),
            station.sign_intent("STOP_AFTER_READY", configuration_fingerprint="0" * 64),
            station.sign_intent("UNRECOGNIZED"),
        ):
            settings.intent = invalid
            try:
                preview = controller.preview_treasury_action_v1()
            except receiver.TreasuryTransportError:
                pass
            else:
                status = controller.start_treasury_action_v1(preview["preview_ref"])
                assert status["disposition"] == "BLOCKED" and status["dispatch_ref"] is None
            assert station.root.operation is None
        settings.intent = original
        preview = controller.preview_treasury_action_v1()
        settings.intent = station.sign_intent("STOP_AFTER_READY")
        status = controller.start_treasury_action_v1(preview["preview_ref"])
        assert status["disposition"] == "BLOCKED" and station.root.operation is None
        settings.intent = original
        preview = controller.preview_treasury_action_v1()

        def change_during_hello():
            settings.intent = station.sign_intent("STOP_AFTER_READY")

        assert station.start(preview, before_complete=change_during_hello)["disposition"] == "BLOCKED"
        assert not pipe.children and not pipe.controls
        assert all(pipe.read(ledger, name) is None for name in (
            "source_confirmation", "source_commissioning_hello", "source_claim",
        ))


def test_station_commissioning_hello_readback_failure_consumes_confirmation(monkeypatch, tmp_path):
    with _enrolled_station_rehearsal(monkeypatch, tmp_path / "hello") as station:
        controller, pipe, ledger = station.controller, station.pipe, station.ledger
        write = receiver._record

        def uncertain_hello(path, purpose, value):
            write(path, purpose, value)
            if purpose == "source_commissioning_hello":
                raise OSError("fixture Hello attestation write acknowledged uncertainly")

        with monkeypatch.context() as fault:
            fault.setattr(receiver, "_record", uncertain_hello)
            status = station.start(controller.preview_treasury_action_v1())
        assert status["disposition"] == "BLOCKED" and status["dispatch_ref"] is None
        assert pipe.read(ledger, "source_confirmation") is not None
        assert pipe.read(ledger, "source_commissioning_hello") is not None
        assert pipe.read(ledger, "source_claim") is None
        assert not pipe.children and not pipe.controls
        reopened = station.reopen()
        preview = reopened.preview_treasury_action_v1()
        status = reopened.start_treasury_action_v1(preview["preview_ref"])
        assert status["disposition"] == "BLOCKED" and not pipe.children


def _set_receiver_test_wall(monkeypatch, time_ns):
    clock = receiver.time
    monkeypatch.setattr(receiver, "time", SimpleNamespace(time_ns=time_ns, monotonic_ns=clock.monotonic_ns,
                                                        sleep=clock.sleep))


def _assert_status_lifetime(monkeypatch, status, channel, offer, purpose, lifetime_ns):
    clock, issuer = receiver.time, get_ident()
    issue_ns = None

    def observe_issue():
        nonlocal issue_ns
        now = clock.time_ns()
        if issue_ns is None and get_ident() == issuer:
            issue_ns = now
        return now

    with monkeypatch.context() as observe:
        _set_receiver_test_wall(observe, observe_issue)
        proof = status(channel, offer, purpose)
    assert issue_ns is not None
    expiry = issue_ns + lifetime_ns
    if purpose != "audit":
        expiry = min(expiry, json.loads(offer)["facts"]["expires_ns"])
    assert proof.facts["proof_expires_ns"] == expiry
    return proof


def _assert_station_status_clock_edge(monkeypatch, directory, offer_left, skew, elapsed, expire_after_signing, error):
    issued, mono = 10_000_000_000, 1_000_000_000
    wall = issued
    channel_deadline = mono + (3_000_000_000 if skew < 0 else 50_000_000)
    proof_deadline = min(channel_deadline, mono + 2_000_000_000)
    expected_expiry = issued + min(1_900_000_000, offer_left)
    monkeypatch.setattr(receiver, "time", SimpleNamespace(time_ns=lambda: wall, monotonic_ns=lambda: mono))
    source, target = _station_fixture_signers()
    scope = {"assignment": "TEST::L09::STATUS"}
    offer = receiver._signed("synthetic_candidate_offer", {
        **scope, "receiver_nonce": "1" * 64, "dispatch": "2" * 64, "expires_ns": issued + offer_left,
        "endorsement_fingerprint": "3" * 64, "execution_fingerprint": "4" * 64,
    }, source)
    directory.mkdir()
    target_peer = receiver._Peer(target, source.public_key(), _new_ledger(directory / "receiver"))
    handoff = object.__new__(receiver._StationTreasuryHandoffV1)
    handoff._peer = receiver._Peer(source, target.public_key(), _new_ledger(directory / "source"))
    handoff._binding = {"input_fingerprint": receiver.fingerprint_v1(receiver.SYNTHETIC_CANDIDATE_REQUEST_V1)}
    outgoing = io.BytesIO()
    channel = SimpleNamespace(deadline_ns=channel_deadline, read=lambda: outgoing.getvalue().removesuffix(b"\n"))

    def after_signing():
        nonlocal wall
        if expire_after_signing:
            wall = expected_expiry

    def send_status(active_channel, data, expiry, purpose):
        nonlocal wall
        facts = receiver._verified(data.removesuffix(b"\n"), "synthetic_candidate_status_request", source.public_key())
        assert facts["proof_expires_ns"] == expiry == expected_expiry
        assert active_channel is channel and channel.deadline_ns == proof_deadline
        receiver._current(expiry)
        wall = issued + skew + elapsed
        try:
            receiver._serve_candidate_status_v1(target_peer, scope, io.BytesIO(data), outgoing, (purpose,),
                                                current=after_signing)
        finally:
            wall = issued

    handoff._send_control_v1 = send_status
    if error is not None:
        with pytest.raises(receiver.TreasuryTransportError, match=f"^{error}$"):
            handoff._status_v1(channel, offer, "ready")
        assert outgoing.getvalue() == b""
    else:
        proof = handoff._status_v1(channel, offer, "ready")
        assert proof.facts["proof_expires_ns"] == expected_expiry and proof.deadline_ns == proof_deadline
        wall, mono = issued - 1, proof_deadline - 1
        proof.current_v1()
        mono = proof_deadline
        with pytest.raises(receiver.TreasuryTransportError, match="^CANDIDATE_STATUS_STALE$"):
            proof.current_v1()
    assert channel.deadline_ns == channel_deadline


def _assert_station_status_clock_edges(monkeypatch, tmp_path):
    stale = "CANDIDATE_STATUS_STALE"
    cases = (
        ("lag-future", 10_000_000_000, -100_000_001, 0, False, stale),
        ("lag-limit", 10_000_000_000, -100_000_000, 0, False, None),
        ("lead-current", 10_000_000_000, 87_479_398, 1_812_520_601, False, None),
        ("lead-expired", 10_000_000_000, 87_479_398, 1_812_520_602, False, stale),
        ("offer-current", 5_000_000, 1_000_000, 3_999_999, False, None),
        ("offer-expired", 5_000_000, 1_000_000, 4_000_000, False, stale),
        ("one-nanosecond-offer", 1, 0, 0, False, None),
        ("closed-offer", 0, 0, 0, False, "WINDOW_CLOSED"),
        ("expired-before-reply", 10_000_000_000, 0, 0, True, stale),
    )
    for label, *case in cases:
        with monkeypatch.context() as clock:
            try:
                _assert_station_status_clock_edge(clock, tmp_path / label, *case)
            except (Exception, pytest.fail.Exception) as error:
                error.add_note(f"Station status clock edge: {label}")
                raise


def _assert_station_success(station, monkeypatch):
    controller, pipe, ledger = station.controller, station.pipe, station.ledger
    preview = controller.preview_treasury_action_v1()
    handoff = controller._treasury_action.handoff
    assert preview["mode"] == "STATION_REHEARSAL"
    assert preview["commissioning_intent"] == "OBSERVE_SUCCESS"
    assert preview["commissioning_intent_fingerprint"] == receiver.fingerprint_v1(station.settings.intent)
    assert all(preview["limits"][name] == 0 for name in (
        "model_calls", "model_loads", "generated_tokens", "external_fees_usd",
    ))
    assert (preview["assignment"], preview["recipient"]) == (station.scope["assignment"], station.scope["recipient"])
    assert preview["assignment"] != receiver.ASSIGNMENT and preview["recipient"] != receiver.RECIPIENT
    assert not pipe.children and pipe.read(ledger, "source_claim") is None
    assert station.source_key.public_bytes_raw() != station.receiver_key.public_bytes_raw()
    with pytest.raises(receiver.TreasuryTransportError):
        controller.run_treasury_synthetic_handoff_v1(handoff)

    status = handoff._status_v1

    def status_outside_owner_lock(channel, offer, purpose):
        assert not handoff._authority._lock._is_owned()
        return _assert_status_lifetime(monkeypatch, status, channel, offer, purpose, 1_900_000_000)

    monkeypatch.setattr(handoff, "_status_v1", status_outside_owner_lock)
    written = _instrument_station_payload_returns(monkeypatch, handoff)
    station.start(preview)
    finished = _wait_for_treasury_action(controller)
    assert (finished.disposition, finished.last_proved_stage, finished.delivery) == ("GROUNDED", "PUBLISHED", "RECEIVED")
    assert finished.dispatch_ref and finished.terminal_ref and not hasattr(finished, "claim")
    exchange, = pipe.children
    offer = pipe.read(ledger, "source_claim")
    ready = pipe.retained("receiver_claim")
    release = pipe.read(ledger, "source_release")
    assert receiver._verified(offer, "synthetic_candidate_offer", station.source_key) == receiver._verified(
        ready, "synthetic_candidate_ready", station.receiver_key,
    )
    traffic = pipe.sent(exchange)
    assert receiver.SYNTHETIC_CANDIDATE_REPLY_V1 not in traffic
    assert pipe.retained("receiver_response") == receiver.SYNTHETIC_CANDIDATE_REPLY_V1
    assert release + b"\n" + receiver.SYNTHETIC_CANDIDATE_REQUEST_V1 in traffic
    released = traffic.index(release + b"\n")
    for pid, data, reads, proofs in pipe.writes:
        assert pid == exchange.pid
        released -= len(data)
        if released < 0:
            assert ("source_claim", offer) in reads and ("source_ready", ready) in reads
            assert any(facts["purpose"] == "ready" and facts["claim_fingerprint"] == receiver.fingerprint_v1(ready)
                       for _, facts in proofs)
    signed_result = pipe.retained("receiver_result")
    assert pipe.read(ledger, "source_result") == signed_result
    result_digest = receiver.fingerprint_v1(signed_result)
    terminal = pipe.read(ledger, "source_terminal")
    assert finished.terminal_ref == receiver.fingerprint_v1(terminal)
    terminal_facts = receiver._verified(terminal, "synthetic_candidate_terminal", station.source_key)
    prepared_facts = receiver._verified(pipe.read(ledger, "source_publication_prepared"),
                                        "synthetic_candidate_publication_prepared", station.source_key)
    assert prepared_facts["terminal_fingerprint"] == finished.terminal_ref
    for facts in (terminal_facts, prepared_facts):
        assert facts["dispatch"] == finished.dispatch_ref and facts["result_fingerprint"] == result_digest
        assert facts["claim_fingerprint"] == terminal_facts["claim_fingerprint"]
    payload = release + b"\n" + receiver.SYNTHETIC_CANDIDATE_REQUEST_V1
    control_traffic = b"".join(traffic.split(payload, 1))
    queries = [receiver._verified(frame, "synthetic_candidate_status_request", station.source_key)
               for frame in control_traffic.splitlines() if b'"kind":"synthetic_candidate_status_request"' in frame]
    ready_query, release_query = queries
    assert ready_query["challenge"] != release_query["challenge"]
    for query in queries:
        recorded_proof = next(wire for wire, facts in pipe.statuses if facts["purpose"] == query["purpose"])
        facts = receiver._verified(recorded_proof, "synthetic_candidate_status", station.receiver_key)
        assert {key: facts[key] for key in ("purpose", "challenge", "proof_expires_ns")} == {
            key: query[key] for key in ("purpose", "challenge", "proof_expires_ns")
        }
        assert facts["offer_fingerprint"] == receiver.fingerprint_v1(offer)
        assert facts["claim_fingerprint"] == receiver.fingerprint_v1(ready)
        if query is release_query:
            assert recorded_proof == pipe.read(ledger, "source_receiver_status")
            assert facts["result_fingerprint"] == result_digest
            assert facts["body_fingerprint"] == receiver.fingerprint_v1(pipe.retained("receiver_body"))
        else:
            assert facts["body_fingerprint"] is facts["result_fingerprint"] is None

    report = _assert_station_report(station, preview)
    exchange_proof = report["exchange"]
    assert exchange_proof["known_exposure"] is True and exchange_proof["visibility_sequence"] > 0
    for phase, expected in (("release_frame", len(release) + 1),
                            ("request_body", len(receiver.SYNTHETIC_CANDIDATE_REQUEST_V1))):
        _assert_station_write_counts(exchange_proof, phase, "complete", written[phase])
        assert len(written[phase]) > 1 and sum(written[phase]) == expected

    read = receiver._read_record
    with monkeypatch.context() as broken_readback:
        def replace_result(path, purpose):
            return b"mismatched result" if purpose == "source_result" else read(path, purpose)

        broken_readback.setattr(receiver, "_read_record", replace_result)
        assert controller.read_treasury_commissioning_proof_v1() is None

    claim = controller.read_treasury_annotation_v1()
    assert claim is not None and claim.numeric_quote == "7.250"
    assert controller.read_treasury_annotation_v1() == claim
    for omit in (False, True):
        with monkeypatch.context() as lost_proof:
            def replace_witness(path, purpose):
                if purpose == "source_commissioning_proof":
                    return None if omit else b"altered witness"
                return read(path, purpose)

            lost_proof.setattr(receiver, "_read_record", replace_witness)
            assert controller.read_treasury_commissioning_proof_v1() is None
            assert controller.read_treasury_annotation_v1() is None
    audits = {facts["challenge"] for _, facts in pipe.statuses if facts["purpose"] == "annotation"}
    assert len(audits) == 2
    first, second = pipe.children[-2:]
    assert len({exchange.pid, first.pid, second.pid}) == 3
    assert all((child.pid, "reread", "receiver_result", signed_result) in pipe.traces() for child in (first, second))
    verify = receiver._verified
    stale = next(wire for wire, facts in pipe.statuses if facts["purpose"] == "annotation")

    def replay_proof(wire, kind, key):
        if kind == "synthetic_candidate_status" and json.loads(wire)["facts"]["purpose"] == "annotation":
            wire = stale
        return verify(wire, kind, key)

    monkeypatch.setattr(receiver, "_verified", replay_proof)
    assert controller.read_treasury_annotation_v1() is None
    with monkeypatch.context() as stale_annotation:
        stale_annotation.setattr(receiver, "_verified", verify)
        expired = []

        def expire_annotation(channel, offer, purpose):
            proof = status(channel, offer, purpose)
            assert purpose == "annotation"
            expiry = proof.facts["proof_expires_ns"]
            expired.append(expiry)
            _set_receiver_test_wall(stale_annotation, lambda: expiry)
            return proof

        stale_annotation.setattr(handoff, "_status_v1", expire_annotation)
        assert controller.read_treasury_annotation_v1() is None
        assert len(expired) == 1
    _assert_candidate_children_reaped(pipe)
    _assert_grounded_station_restart(station, finished)


def _assert_grounded_station_restart(station, finished):
    controller, pipe, ledger = station.controller, station.pipe, station.ledger
    slot = station.restart_slot
    assert not controller.treasury_audit_available_v1()
    assert not slot.opens and not slot.writes
    source_before = ledger.read_bytes()
    receiver_before = tuple(event for event in pipe.traces() if event[1] == "committed")
    children_before = len(pipe.children)
    controller.stop_v1()
    reopened = station.reopen()
    assert reopened.treasury_audit_available_v1()
    # A new preview must not shadow the audit of the earlier consumed dispatch.
    assert reopened.preview_treasury_action_v1()["mode"] == "STATION_REHEARSAL"
    audit = _run_station_audit(reopened)
    assert tuple(audit[key] for key in ("disposition", "dispatch_ref", "last_proved_stage", "delivery")) == (
        "VERIFIED", finished.dispatch_ref, "RECEIVER_RESULT", "RECEIVED",
    )
    report = reopened.read_treasury_commissioning_proof_v1()
    assert report["exchange"]["known_exposure"] is True and report["exchange"]["owner_disposition"] == "GROUNDED"
    assert report["restart"]["proof_fingerprint"] == audit["proof_fingerprint"]
    assert slot.opens == [children_before] and slot.writes == [slot.raw]
    signed = receiver._verified(slot.raw, "station_commissioning_proof", station.source_key)
    assert receiver.fingerprint_v1(slot.raw) == audit["proof_fingerprint"]
    assert signed["report"]["restart"]["dispatch_ref"] == finished.dispatch_ref
    assert reopened.read_treasury_annotation_v1() is None
    assert len(pipe.children) == children_before + 1
    assert ledger.read_bytes() == source_before
    assert tuple(event for event in pipe.traces() if event[1] == "committed") == receiver_before
    _assert_candidate_children_reaped(pipe)


def _instrument_station_payload_returns(monkeypatch, handoff, *, fault=None):
    # Change native return behavior for the classified phases only. Control
    # traffic and all successful writes still go through the local pipe.
    write_phase, native_write = handoff._write_v1, os.write
    active = [None]
    counts = {name: [] for name in ("release_frame", "request_body")}
    attempts = dict.fromkeys(counts, 0)

    def track_phase(channel, data, *, phase=None):
        active[0] = phase
        try:
            return write_phase(channel, data, phase=phase)
        finally:
            active[0] = None

    def partial_write(fd, data):
        phase = active[0]
        if phase is None:
            return native_write(fd, data)
        attempts[phase] += 1
        attempt = attempts[phase]
        if attempt == 1:
            raise BlockingIOError
        if attempt == 2:
            return 0
        if attempt == 3:
            count = native_write(fd, data[: max(1, len(data) // 2)])
        else:
            if fault is not None:
                fault(phase)
            count = native_write(fd, data)
        counts[phase].append(count)
        return count

    monkeypatch.setattr(handoff, "_write_v1", track_phase)
    monkeypatch.setattr(os, "write", partial_write)
    return counts


def _assert_station_write_counts(exchange, phase, state, expected):
    counts = exchange[f"{phase}_writes"]
    assert counts["count_state"] == state and counts["observed_bytes"] == sum(expected)
    sequences = []
    for event, count in zip(counts["events"], expected, strict=True):
        assert event == {"sequence": event["sequence"], "phase": phase, "bytes": count}
        sequences.append(event["sequence"])
    assert sequences == sorted(set(sequences))


def _assert_station_report(station, preview, *, controller=None):
    pipe, ledger = station.pipe, station.ledger
    worker = station.controller._treasury_action.worker
    worker.join(timeout=2)
    assert not worker.is_alive()
    controller = station.controller if controller is None else controller
    report = controller.read_treasury_commissioning_proof_v1()
    assert report is not None
    assert report["schema_id"] == "L09-SYNTHETIC-COMMISSIONING-PROOF/1"
    assert report["specification_id"] == "L09-SYNTHETIC-COMMISSIONING-STEP1/1"
    signed_witness = pipe.read(ledger, "source_commissioning_proof")
    assert report["proof_fingerprint"] == receiver.fingerprint_v1(signed_witness)
    retention = "verified_readback" if controller is station.controller else "historical_readback"
    assert report["retention_state"] == retention
    witness = receiver._verified(signed_witness, "station_commissioning_proof", station.source_key)
    assert witness["report"] == {field: value for field, value in report.items()
                                 if field not in ("proof_fingerprint", "retention_state")}
    for name, original in witness["originals"].items():
        request = receiver._verified(bytes.fromhex(original["request"]), "synthetic_candidate_status_request", station.source_key)
        proof = receiver._verified(bytes.fromhex(original["proof"]), "synthetic_candidate_status", station.receiver_key)
        assert request["purpose"] == proof["purpose"] == ("audit" if name == "failure_audit" else name)
        assert request["challenge"] == proof["challenge"]
    confirmation = pipe.read(ledger, "source_confirmation")
    facts = receiver._verified(confirmation, "station_rehearsal_confirmation", station.source_key)
    assert facts["preview_ref"] == preview["preview_ref"]
    signed_hello = pipe.read(ledger, "source_commissioning_hello")
    hello = receiver._verified(signed_hello, "station_commissioning_hello", station.source_key)
    admission = report["admission"]
    assert hello["preview_ref"] == admission["preview_ref"] == preview["preview_ref"]
    assert hello["operation"] == admission["operation"] == "GET"
    assert hello["completion_ref_fingerprint"] == receiver.fingerprint_v1(preview["preview_ref"].encode("ascii"))
    assert hello["confirmation_fingerprint"] == admission["confirmation_fingerprint"] == receiver.fingerprint_v1(confirmation)
    assert hello["intent_fingerprint"] == admission["intent_fingerprint"] == preview["commissioning_intent_fingerprint"]
    assert admission["assignment_ref"] == preview["assignment"]
    assert admission["hello_fingerprint"] == receiver.fingerprint_v1(signed_hello)
    assert {"assertion_fingerprint", "completion_ref_fingerprint"}.isdisjoint(admission)
    redacted = receiver._canonical(report)
    for private in (station.manifest["approval_sid"].encode(), receiver.SYNTHETIC_CANDIDATE_REQUEST_V1,
                    receiver.SYNTHETIC_CANDIDATE_REPLY_V1, facts["assertion_fingerprint"].encode()):
        assert private not in redacted
    return report


def test_station_commissioning_deliberately_inhibits_after_ready(monkeypatch, tmp_path):
    with _enrolled_station_rehearsal(monkeypatch, tmp_path / "withhold", intent="STOP_AFTER_READY") as station:
        controller, pipe, ledger = station.controller, station.pipe, station.ledger
        preview = controller.preview_treasury_action_v1()
        assert preview["commissioning_intent"] == "STOP_AFTER_READY"
        station.start(preview)
        withheld = _wait_for_treasury_action(controller)
        assert (withheld.disposition, withheld.reason, withheld.last_proved_stage, withheld.delivery) == (
            "BLOCKED", "TREASURY_ACTION_CANCELLED", "RECEIVER_READY", "NOT_ATTEMPTED",
        )
        _assert_station_no_release(station, withheld, proved_ready=True)
        assert pipe.retained("receiver_response") is None
        ready = pipe.retained("receiver_claim")
        assert pipe.read(ledger, "source_ready") == ready
        assert receiver._verified(ready, "synthetic_candidate_ready", station.receiver_key)["dispatch"] == withheld.dispatch_ref
        record = pipe.read(ledger, "source_withheld")
        denial = receiver._verified(record, "synthetic_candidate_withheld", station.source_key)
        assert denial["dispatch"] == withheld.dispatch_ref and denial["reason"] == withheld.reason
        report = _assert_station_report(station, preview)
        exchange = report["exchange"]
        assert 0 < exchange["ready_verified_sequence"] < exchange["controlled_stop_sequence"]
        assert exchange["controlled_stop_state"] == "applied" and exchange["cleanup_state"] == "complete"
        assert exchange["source_release_state"] == "absent"
        assert exchange["receiver_body_state"] == exchange["receiver_result_state"] == "absent"
        assert exchange["known_exposure"] is False
        for phase in ("release_frame", "request_body"):
            _assert_station_write_counts(exchange, phase, "complete", [])

        read = receiver._read_record

        def tampered_witness(path, purpose):
            wire = read(path, purpose)
            if purpose != "source_commissioning_proof":
                return wire
            envelope = json.loads(wire)
            return receiver._canonical({**envelope, "facts": {**envelope["facts"], "exchange": {}}})

        monkeypatch.setattr(receiver, "_read_record", tampered_witness)
        assert controller.read_treasury_commissioning_proof_v1() is None


@pytest.mark.parametrize("failure", ["native_return", "custody_exit", "recorder_loss"])
def test_station_commissioning_write_evidence_preserves_prefix(monkeypatch, tmp_path, failure):
    with _enrolled_station_rehearsal(monkeypatch, tmp_path / failure) as station:
        controller, pipe, ledger = station.controller, station.pipe, station.ledger
        preview = controller.preview_treasury_action_v1()
        handoff = controller._treasury_action.handoff

        def uncertain_native_return(phase):
            assert phase == "release_frame"
            raise OSError("fixture native write return unavailable")

        written = _instrument_station_payload_returns(
            monkeypatch, handoff, fault=uncertain_native_return if failure == "native_return" else None,
        )
        if failure == "recorder_loss":
            returned = handoff._payload_observer.returned

            def lose_successful_return(phase, count, pending):
                if count > 0:
                    raise OSError("fixture observer failed before retaining a positive write")
                return returned(phase, count, pending)

            monkeypatch.setattr(handoff._payload_observer, "returned", lose_successful_return)
        if failure == "custody_exit":
            def fail_at_custody_exit():
                if written["release_frame"]:
                    station.settings.outer_exit = None
                    raise OSError("fixture custody exit failed after positive write")

            station.settings.outer_exit = fail_at_custody_exit
        station.start(preview)
        finished = _wait_for_treasury_action(controller)
        assert finished.disposition in {"BLOCKED", "FAIL"}
        assert pipe.read(ledger, "source_release") is not None
        assert pipe.retained("receiver_body") is None and pipe.retained("receiver_result") is None
        assert controller.read_treasury_annotation_v1() is None
        report = _assert_station_report(station, preview)
        exchange = report["exchange"]
        assert len(written["release_frame"]) == 1 and written["release_frame"][0] > 0
        if failure == "recorder_loss":
            _assert_station_write_counts(exchange, "release_frame", "unknown", [])
        elif failure == "native_return":
            _assert_station_write_counts(exchange, "release_frame", "unknown", written["release_frame"])
        else:
            assert exchange["release_frame_writes"]["observed_bytes"] == sum(written["release_frame"])
            assert exchange["cleanup_state"] == "unknown"
        assert exchange["request_body_writes"]["observed_bytes"] == 0
        assert exchange["known_exposure"] is not True
        _assert_candidate_children_reaped(pipe)


def _assert_station_publication_exit_failure(station):
    controller, pipe, ledger = station.controller, station.pipe, station.ledger
    observed = []

    def fail_after_durable_preparation():
        if pipe.read(ledger, "source_publication_prepared") is not None:
            station.settings.outer_exit = None
            observed.append(controller.read_treasury_status_v1()["disposition"])
            raise OSError("fixture custody close failed")

    station.settings.outer_exit = fail_after_durable_preparation
    preview = controller.preview_treasury_action_v1()
    station.start(preview)
    result = _wait_for_treasury_action(controller)
    assert observed == ["RUNNING"]
    assert result.disposition in {"BLOCKED", "FAIL"} and result.terminal_ref
    assert pipe.read(ledger, "source_publication_prepared") is not None
    assert pipe.retained("receiver_result") is not None
    assert controller.read_treasury_annotation_v1() is None
    assert _assert_station_report(station, preview)["exchange"]["known_exposure"] is not True
    source_before = ledger.read_bytes()
    receiver_before = tuple(event for event in pipe.traces() if event[1] == "committed")
    children_before = len(pipe.children)
    controller.stop_v1()
    reopened = station.reopen()
    station.restart_slot.readback_failed = True
    audit = _run_station_audit(reopened)
    assert audit["disposition"] == "BLOCKED" and audit["proof_fingerprint"] is None
    assert audit["dispatch_ref"] is None and reopened.read_treasury_annotation_v1() is None
    assert reopened.read_treasury_commissioning_proof_v1()["restart"] is None
    retained = station.restart_slot.raw
    assert station.restart_slot.writes == [retained]
    signed = receiver._verified(retained, "station_commissioning_proof", station.source_key)
    assert signed["report"]["restart"]["dispatch_ref"] == result.dispatch_ref
    retry = _run_station_audit(reopened)
    assert retry["disposition"] == "BLOCKED" and retry["proof_fingerprint"] is None
    assert station.restart_slot.raw == retained and station.restart_slot.writes == [retained]
    assert len(pipe.children) == children_before + 1
    assert ledger.read_bytes() == source_before
    assert tuple(event for event in pipe.traces() if event[1] == "committed") == receiver_before
    _assert_candidate_children_reaped(pipe)


@pytest.mark.parametrize("observed_exposure", [False, True])
def test_station_commissioning_visibility_failure_is_retained(monkeypatch, tmp_path, observed_exposure):
    with _enrolled_station_rehearsal(monkeypatch, tmp_path / "visibility") as station:
        controller, pipe, ledger = station.controller, station.pipe, station.ledger
        preview = controller.preview_treasury_action_v1()
        handoff = controller._treasury_action.handoff
        send_control = handoff._send_control_v1
        fault_reached = False

        def send_control_with_release_fence(channel, data, expires_ns, purpose):
            send_control(channel, data, expires_ns, purpose)
            if purpose != "release":
                return
            read = channel.read

            def read_final_status():
                frame = read()
                # Deliver the final frame after the test child retires within the original status window.
                # The receiver still verifies the signed frame, closes the channel and checks the actual exit.
                remaining_ns = min(expires_ns - receiver.time.time_ns(),
                                   channel.deadline_ns - receiver.time.monotonic_ns())
                if remaining_ns <= 0:
                    raise receiver.TreasuryTransportError("CANDIDATE_STATUS_STALE")
                try:
                    channel.process.wait(timeout=remaining_ns / 1_000_000_000)
                except subprocess.TimeoutExpired as error:
                    raise receiver.TreasuryTransportError("CANDIDATE_STATUS_STALE") from error
                return frame

            monkeypatch.setattr(channel, "read", read_final_status)

        monkeypatch.setattr(handoff, "_send_control_v1", send_control_with_release_fence)
        if observed_exposure:
            publish = receiver.SyntheticTreasuryHandoffV1._make_visible_v1

            def expose_then_fail(actual, receipt):
                nonlocal fault_reached
                assert actual is handoff and handoff._authority._lock._is_owned()
                publish(actual, receipt)
                assert actual._owner_action.receipt is receipt
                fault_reached = True
                raise OSError("fixture failure after receipt assignment")

            monkeypatch.setattr(receiver.SyntheticTreasuryHandoffV1, "_make_visible_v1", expose_then_fail)
        else:
            publish = handoff._publish_station_visibility_v1

            def lose_write_events(receipt):
                nonlocal fault_reached
                observer = handoff._payload_observer
                with monkeypatch.context() as lost_phases:
                    lost_phases.setattr(observer, "phases", {})
                    assert not observer.fully_written()
                release = observer.phases["release_frame"]
                events = release["events"]
                assert release["observed_bytes"] == observer.expected["release_frame"] > 0
                assert sum(event["bytes"] for event in events) == release["observed_bytes"]
                release["events"] = []
                fault_reached = True
                try:
                    return publish(receipt)
                finally:
                    release["events"] = events

            monkeypatch.setattr(handoff, "_publish_station_visibility_v1", lose_write_events)

        station.start(preview)
        finished = _wait_for_treasury_action(controller)
        assert (finished.disposition, finished.delivery, fault_reached) == ("BLOCKED", "RECEIVED", True), (
            f"reason={finished.reason!r:.80}, last_proved_stage={finished.last_proved_stage!r:.40}, "
            f"exchange_exit={handoff._exchange_exit!r}, exchange_reaped={handoff._exchange_reaped!r}"
        )
        if not observed_exposure:
            assert finished.reason == "STATION_COMMISSIONING_PROOF_UNVERIFIED"
        assert pipe.read(ledger, "source_publication_prepared") is not None
        assert controller.read_treasury_annotation_v1() is None
        proof = _assert_station_report(station, preview)["exchange"]
        assert proof["known_exposure"] is observed_exposure
        assert proof["visibility_state"] == ("present" if observed_exposure else "absent")
        assert (proof["visibility_sequence"] is not None) is observed_exposure
        assert station.reopen().read_treasury_annotation_v1() is None
        _assert_candidate_children_reaped(pipe)


def _assert_station_stale_release(station, monkeypatch):
    controller, pipe, ledger = station.controller, station.pipe, station.ledger
    preview = controller.preview_treasury_action_v1()
    handoff = controller._treasury_action.handoff
    status = handoff._status_v1

    def expire_release(channel, offer, purpose):
        proof = status(channel, offer, purpose)
        if purpose == "release":
            expiry = proof.facts["proof_expires_ns"]
            assert expiry < json.loads(offer)["facts"]["expires_ns"]
            monkeypatch.setattr(station.settings, "receiver_wall_ns", expiry)
            _set_receiver_test_wall(monkeypatch, lambda: expiry)
        return proof

    monkeypatch.setattr(handoff, "_status_v1", expire_release)
    station.start(preview)
    withheld = _wait_for_treasury_action(controller)
    assert (withheld.disposition, withheld.reason, withheld.last_proved_stage, withheld.delivery) == (
        "FAIL", "CANDIDATE_STATUS_STALE", "RECEIVER_RESULT", "RECEIVED",
    )
    assert withheld.dispatch_ref and withheld.terminal_ref is None
    assert pipe.read(ledger, "source_release") is not None
    assert all(pipe.retained(name) is not None for name in ("receiver_claim", "receiver_body", "receiver_result"))
    assert all(pipe.read(ledger, name) is None for name in ("source_terminal", "source_publication_prepared"))
    assert controller.read_treasury_annotation_v1() is None
    _assert_candidate_children_reaped(pipe)


def test_station_commissioning_signed_grounded_fixture(monkeypatch, tmp_path):
    _assert_station_status_clock_edges(monkeypatch, tmp_path)
    with monkeypatch.context() as patch, _enrolled_station_rehearsal(patch, tmp_path / "station") as station:
        _assert_station_success(station, patch)
    with monkeypatch.context() as patch, _enrolled_station_rehearsal(patch, tmp_path / "station-custody-exit") as station:
        _assert_station_publication_exit_failure(station)
    with monkeypatch.context() as patch, _enrolled_station_rehearsal(patch, tmp_path / "station-stale-release") as station:
        _assert_station_stale_release(station, patch)


def test_synthetic_handoff_accepts_only_the_signed_grounded_fixture(synthetic_handoff_controller, monkeypatch, tmp_path):
    controller = synthetic_handoff_controller
    attempts = _guard_candidate_recipient_files(monkeypatch)
    pipe = _observe_candidate_pipe(monkeypatch, tmp_path)
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        assert not hasattr(handoff, "recipient_ledger")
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

        pending_publication, resume = Event(), Event()
        publish = handoff._publish_v1
        status = handoff._status_v1

        def wait_before_publication(dispatch, terminal, claim, *, deadline_ns):
            pending_publication.set()
            assert resume.wait(5)
            return publish(dispatch, terminal, claim, deadline_ns=deadline_ns)

        def status_outside_owner_lock(channel, offer, purpose):
            assert not handoff._authority._lock._is_owned()
            return _assert_status_lifetime(monkeypatch, status, channel, offer, purpose, 2_000_000_000)

        monkeypatch.setattr(handoff, "_publish_v1", wait_before_publication)
        monkeypatch.setattr(handoff, "_status_v1", status_outside_owner_lock)
        preview = controller.preview_treasury_action_v1(handoff)
        assert preview["mode"] == "OFFLINE_SYNTHETIC"
        assert (preview["assignment"], preview["fixture"], preview["input_fingerprint"]) == (
            purpose["assignment"], purpose["fixture"], purpose["input_fingerprint"],
        )
        assert preview["assignment"].endswith(f"::{preview['fixture']}")
        assert (preview["recipient"], preview["candidate"]) == (purpose["recipient"], purpose["candidate"])
        assert purpose["protocol"] == "QTT/L09/TREASURY/REHEARSAL/V1"
        assert preview["assignment"] != receiver.ASSIGNMENT and preview["recipient"] != receiver.RECIPIENT
        assert (preview["source_cutoff"], preview["advisory_cutoff"]) == (
            purpose["source_cutoff_tick"], purpose["advisory_cutoff_tick"],
        )
        assert time.time_ns() < preview["expires_ns"] <= min(
            record["expires_ns"] for record in (purpose, original, independent, host)
        )
        assert not pipe.children and [role for role, _ in pipe.controls] == ["initialize"]
        assert pipe.read(handoff.source_ledger, "source_claim") is None
        assert pipe.retained("receiver_claim") is None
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

        first_read = len(pipe.statuses)
        claim = controller.read_treasury_annotation_v1()
        assert claim is not None
        first_status_role, first_status_child = pipe.controls[-1]
        first_annotation = {wire: facts for wire, facts in pipe.statuses[first_read:] if facts["purpose"] == "annotation"}
        (first_annotation_wire, first_annotation_facts), = first_annotation.items()
        second_read = len(pipe.statuses)
        assert controller.read_treasury_annotation_v1() == claim
        second_status_role, second_status_child = pipe.controls[-1]
        second_annotation = {wire: facts for wire, facts in pipe.statuses[second_read:] if facts["purpose"] == "annotation"}
        (second_annotation_wire, second_annotation_facts), = second_annotation.items()
        assert second_annotation_wire != first_annotation_wire
        assert second_annotation_facts["challenge"] != first_annotation_facts["challenge"]
        assert first_status_role == second_status_role == "status"
        assert first_status_child.pid != second_status_child.pid
        assert (claim.source_ref, claim.source_sha256, claim.start_byte, claim.end_byte) == (
            "QTT::L09::SYNTHETIC_CANDIDATE::SOURCE", sha256(b"Fixture rate 7.250%").hexdigest(), 0, 19,
        )
        assert (claim.text, claim.numeric_quote, claim.unit, claim.basis) == (
            "Fixture rate 7.250%", "7.250", "PERCENT", "ORIGINAL_FIXED_SPREAD",
        )

        offer = pipe.read(handoff.source_ledger, "source_claim")
        ready = pipe.retained("receiver_claim")
        release = pipe.read(handoff.source_ledger, "source_release")
        offer_facts = receiver._verified(offer, "synthetic_candidate_offer", source_key)
        assert receiver._verified(ready, "synthetic_candidate_ready", recipient_key) == offer_facts
        assert (offer_facts["dispatch"], offer_facts["fixture"]) == (receipt.dispatch_ref, preview["fixture"])
        child, = pipe.children
        assert child.poll() == 0
        released = release + b"\n" + receiver.SYNTHETIC_CANDIDATE_REQUEST_V1 + receiver.SYNTHETIC_CANDIDATE_REPLY_V1
        traffic = pipe.sent(child)
        remaining = _split_candidate_ready_request(traffic, offer)
        assert remaining.startswith(released) and remaining.endswith(b"\n")
        final_query = receiver._verified(remaining[len(released):-1], "synthetic_candidate_status_request", source_key)
        assert final_query["purpose"] == "release"
        before_offer, before_release = traffic.index(offer + b"\n"), len(traffic) - len(remaining)
        for _, data, prior_readbacks, prior_statuses in pipe.writes:
            before_offer -= len(data)
            before_release -= len(data)
            if before_offer < 0:
                assert ("source_claim", offer) in prior_readbacks
            if before_release < 0:
                assert any(facts["purpose"] == "ready" and facts["claim_fingerprint"] == receiver.fingerprint_v1(ready)
                           for _, facts in prior_statuses)
        assert any(proof["purpose"] == "release" and proof["challenge"] == final_query["challenge"]
                   for _, proof in pipe.statuses)

        body = pipe.retained("receiver_body")
        release_facts = receiver._verified(release, "synthetic_candidate_release", source_key)
        assert receiver._verified(body, "synthetic_candidate_body", recipient_key) == release_facts
        assert {field: release_facts[field] for field in offer_facts} == offer_facts
        assert release_facts["length"] == len(receiver.SYNTHETIC_CANDIDATE_REQUEST_V1)
        assert release_facts["content_fingerprint"] == preview["input_fingerprint"]

        signed_result = pipe.retained("receiver_result")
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
        for proof in (first_annotation_facts, second_annotation_facts):
            assert {field: proof[field] for field in offer_facts} == offer_facts
            assert proof["input_fingerprint"] == preview["input_fingerprint"]
            assert proof["proof_expires_ns"] <= offer_facts["expires_ns"]
            assert (proof["offer_fingerprint"], proof["claim_fingerprint"], proof["body_fingerprint"],
                    proof["result_fingerprint"]) == tuple(map(receiver.fingerprint_v1, (offer, ready, body, signed_result)))
        trace = pipe.traces()
        for label, record in (("receiver_claim", ready), ("receiver_body", body), ("receiver_result", signed_result)):
            assert trace.index((child.pid, "committed", label, record)) < trace.index((child.pid, "reread", label, record))
        assert all((status_child.pid, "reread", "receiver_result", signed_result) in trace
                   for status_child in (first_status_child, second_status_child))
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

        verify = receiver._verified
        for fault in ("replay", "tamper", "stale"):
            with monkeypatch.context() as changed:
                forced_wall = None

                def fault_at_annotation(wire, kind, key):
                    nonlocal forced_wall
                    if kind == "synthetic_candidate_status" and json.loads(wire)["facts"]["purpose"] == "annotation":
                        if fault == "replay":
                            wire = first_annotation_wire
                        elif fault == "tamper":
                            altered = json.loads(wire)
                            altered["facts"]["dispatch"] = "0" * 64
                            wire = receiver._canonical(altered)
                        else:
                            forced_wall = json.loads(wire)["facts"]["proof_expires_ns"]
                    return verify(wire, kind, key)

                changed.setattr(receiver, "_verified", fault_at_annotation)
                changed.setattr(receiver, "time", SimpleNamespace(
                    monotonic_ns=time.monotonic_ns, time_ns=lambda: time.time_ns() if forced_wall is None else forced_wall,
                    sleep=time.sleep,
                ))
                assert controller.read_treasury_annotation_v1() is None, fault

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

        def withdraw_after_annotation_proof(channel, offer, purpose):
            proof = status_outside_owner_lock(channel, offer, purpose)
            assert purpose == "annotation"
            handoff.withdraw_v1()
            return proof

        with (closing(sqlite3.connect(":memory:")) as snapshot,
              closing(sqlite3.connect(handoff.source_ledger)) as database):
            database.backup(snapshot)
            with monkeypatch.context() as withdrawal_race:
                withdrawal_race.setattr(handoff, "_status_v1", withdraw_after_annotation_proof)
                assert controller.read_treasury_annotation_v1() is None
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
    assert not attempts
    assert [role for role, _ in pipe.controls][-1] == "dispose"
    _assert_candidate_children_reaped(pipe)


def test_synthetic_handoff_legacy_run_reserves_before_claim(synthetic_handoff_controller, monkeypatch, tmp_path):
    controller = synthetic_handoff_controller
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        pipe = _observe_candidate_pipe(monkeypatch, tmp_path)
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
            assert pipe.retained("receiver_claim") is None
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
    synthetic_handoff_controller, monkeypatch, fault, reason, tmp_path,
):
    controller = synthetic_handoff_controller
    pipe = _observe_candidate_pipe(monkeypatch, tmp_path)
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
        assert not pipe.children and [role for role, _ in pipe.controls] == ["initialize"]
        assert pipe.retained("receiver_claim") is None


@pytest.mark.parametrize("fault", ["wrong_literal", "over_cap"])
def test_synthetic_handoff_withholds_invalid_supplied_candidate(synthetic_handoff_controller, fault, monkeypatch, tmp_path):
    controller = synthetic_handoff_controller
    response = receiver.SYNTHETIC_CANDIDATE_REPLY_V1
    limit = len(response)
    if fault == "wrong_literal":
        candidate = json.loads(response)
        candidate["claims"][0]["numeric_quote"] = "7.125"
        response = receiver._canonical(candidate)
    else:
        limit -= 1
    pipe = _observe_candidate_pipe(monkeypatch, tmp_path)
    with receiver.SyntheticTreasuryHandoffV1(controller, supplied_response=response, reply_byte_limit=limit) as handoff:
        withheld = controller.run_treasury_synthetic_handoff_v1(handoff)
        assert withheld.disposition == "FAIL" and withheld.dispatch_ref is not None
        assert withheld.claim is None and withheld.terminal_ref is None
        body = pipe.retained("receiver_body")
        assert body is not None
        signed_result = pipe.retained("receiver_result")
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


def test_synthetic_handoff_withdrawal_after_ready_sends_no_body(monkeypatch, tmp_path):
    from tests.stage1_prediction_markets.qku_computation_control_plane.security.test_deserialization_safety import (
        _synthetic_source_use_root,
    )

    for restore_snapshot in (False, True):
        trace_root = tmp_path / str(restore_snapshot)
        trace_root.mkdir()
        supplied = receiver.SYNTHETIC_CANDIDATE_REQUEST_V1 if restore_snapshot else receiver.SYNTHETIC_CANDIDATE_REPLY_V1
        with (_synthetic_source_use_root() as protected, monkeypatch.context() as patch,
              receiver.SyntheticTreasuryHandoffV1(protected.controller, supplied_response=supplied) as handoff):
            controller = protected.controller
            pipe = _observe_candidate_pipe(patch, trace_root)
            pending_release, resume = Event(), Event()
            status = handoff._status_v1

            def wait_after_readiness(channel, offer, purpose):
                proof = status(channel, offer, purpose)
                if purpose == "ready":
                    pending_release.set()
                    assert resume.wait(5)
                return proof

            patch.setattr(handoff, "_status_v1", wait_after_readiness)
            preview = controller.preview_treasury_action_v1(handoff)
            try:
                started = controller.start_treasury_action_v1(preview["preview_ref"])
                assert started["disposition"] == "RUNNING"
                assert pending_release.wait(5)
                offer = pipe.read(handoff.source_ledger, "source_claim")
                ready = pipe.retained("receiver_claim")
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
            child, = pipe.children
            assert _split_candidate_ready_request(pipe.sent(child), offer) == b"", (
                "Release, request or supplied response reached the child after withdrawal"
            )
            assert (withheld.disposition, withheld.reason, withheld.last_proved_stage, withheld.delivery) == (
                "BLOCKED", "SYNTHETIC_WITHDRAWAL", "RECEIVER_READY", "NOT_ATTEMPTED",
            )
            assert withheld.dispatch_ref == facts["dispatch"] and withheld.terminal_ref is None
            assert controller.read_treasury_annotation_v1() is None
            _assert_candidate_children_reaped(pipe)
            assert pipe.read(handoff.source_ledger, "source_withdrawal") == (
                None if restore_snapshot else withdrawal
            )
            assert receiver._read_record(handoff.source_ledger, "source_release") is None
            assert pipe.retained("receiver_body") is None
            assert pipe.retained("receiver_result") is None
            assert receiver._read_record(handoff.source_ledger, "source_result") is None
            assert receiver._read_record(handoff.source_ledger, "source_terminal") is None
            assert receiver._read_record(handoff.source_ledger, "source_publication_prepared") is None
            signed_withheld = receiver._read_record(handoff.source_ledger, "source_withheld")
            denial = receiver._verified(signed_withheld, "synthetic_candidate_withheld", handoff._peer.signing_key.public_key())
            assert (denial["dispatch"], denial["delivery"], denial["validated_terminal_fingerprint"]) == (
                withheld.dispatch_ref, "NOT_ATTEMPTED", None,
            )


@pytest.mark.parametrize("event", ["withdrawal", "stop", "expiry", "receiver-binding", "stale-ready"])
def test_station_commissioning_other_stops_cannot_release(monkeypatch, tmp_path, event):
    with _enrolled_station_rehearsal(
        monkeypatch, tmp_path / f"station-{event}", drop_binding=event == "receiver-binding",
        intent="STOP_AFTER_READY" if event == "stop" else "OBSERVE_SUCCESS",
    ) as station:
        _assert_station_zero_release(station, monkeypatch, event)


def _assert_station_zero_release(station, monkeypatch, event):
    controller, pipe, ledger = station.controller, station.pipe, station.ledger
    preview = controller.preview_treasury_action_v1()
    handoff = controller._treasury_action.handoff
    ready, resume = Event(), Event()
    status = handoff._status_v1
    proof_expiry = None

    def pause_after_ready(channel, offer, purpose):
        nonlocal proof_expiry
        proof = status(channel, offer, purpose)
        if purpose == "ready":
            proof_expiry = proof.facts["proof_expires_ns"]
            ready.set()
            assert resume.wait(5)
        return proof

    if event == "receiver-binding":
        station.start(preview)
        withheld = _wait_for_treasury_action(controller)
        assert any(op == "removed" and purpose == "station_binding" for _, op, purpose, _ in pipe.traces())
        assert withheld.disposition in {"BLOCKED", "FAIL"}
        _assert_station_no_release(station, withheld, proved_ready=False)
        return

    monkeypatch.setattr(handoff, "_status_v1", pause_after_ready)
    try:
        station.start(preview)
        assert ready.wait(5)
        assert pipe.read(ledger, "source_claim") is not None
        assert pipe.retained("receiver_claim") is not None
        if event == "stop":
            controller.stop_v1()
        elif event == "withdrawal":
            station.settings.raw = None
        elif event == "stale-ready":
            offer = pipe.read(ledger, "source_claim")
            assert proof_expiry < json.loads(offer)["facts"]["expires_ns"]
            monkeypatch.setattr(station.settings, "receiver_wall_ns", proof_expiry)
            _set_receiver_test_wall(monkeypatch, lambda: proof_expiry)
        else:
            monkeypatch.setattr(receiver, "time", SimpleNamespace(
                monotonic_ns=time.monotonic_ns, time_ns=lambda: station.manifest["expires_ns"], sleep=time.sleep,
            ))
    finally:
        resume.set()
        withheld = _wait_for_treasury_action(controller)
    assert (withheld.disposition, withheld.last_proved_stage, withheld.delivery) == (
        "FAIL" if event == "stale-ready" else "BLOCKED", "RECEIVER_READY", "NOT_ATTEMPTED",
    ), (event, withheld.reason)
    if event == "stale-ready":
        assert withheld.reason == "CANDIDATE_STATUS_STALE"
    _assert_station_no_release(station, withheld, proved_ready=True)
    if event == "stop":
        exchange = _assert_station_report(station, preview, controller=station.reopen())["exchange"]
        assert exchange["controlled_stop_state"] == "unproved" and exchange["controlled_stop_sequence"] is None


def _assert_station_no_release(station, withheld, *, proved_ready):
    pipe, ledger = station.pipe, station.ledger
    assert withheld.dispatch_ref and withheld.terminal_ref is None and withheld.delivery == "NOT_ATTEMPTED"
    assert station.controller.read_treasury_annotation_v1() is None
    exchanged = pipe.sent(pipe.children[0])
    offer = pipe.read(ledger, "source_claim")
    tail = exchanged.split(offer + b"\n", 1)[1]
    frame, newline, remainder = tail.partition(b"\n")
    if tail or proved_ready:
        assert newline and not remainder
        assert receiver._verified(frame, "synthetic_candidate_status_request", station.source_key)["purpose"] == "ready"
    assert pipe.read(ledger, "source_release") is None
    assert pipe.retained("receiver_body") is None
    assert pipe.retained("receiver_result") is None
    _assert_candidate_children_reaped(pipe)


def test_synthetic_handoff_offer_wall_expiry_after_ready_sends_no_body(synthetic_handoff_controller, monkeypatch, tmp_path):
    controller = synthetic_handoff_controller
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        pipe = _observe_candidate_pipe(monkeypatch, tmp_path)
        status = handoff._status_v1
        wall_override = None

        def expire_offer_at_ready(channel, source, purpose):
            nonlocal wall_override
            proof = status(channel, source, purpose)
            if purpose != "ready":
                return proof
            offer = pipe.read(handoff.source_ledger, "source_claim")
            ready = pipe.retained("receiver_claim")
            facts = receiver._verified(offer, "synthetic_candidate_offer", handoff._peer.signing_key.public_key())
            assert receiver._verified(ready, "synthetic_candidate_ready", handoff._peer.peer_key) == facts
            wall_override = facts["expires_ns"] + 1
            assert time.time_ns() < facts["expires_ns"] < wall_override < handoff._host["expires_ns"]
            assert time.monotonic_ns() < channel.deadline_ns
            return proof

        monkeypatch.setattr(receiver, "time", SimpleNamespace(
            monotonic_ns=time.monotonic_ns, time_ns=lambda: time.time_ns() if wall_override is None else wall_override,
            sleep=time.sleep,
        ))
        monkeypatch.setattr(handoff, "_status_v1", expire_offer_at_ready)
        preview = controller.preview_treasury_action_v1()
        assert controller.start_treasury_action_v1(preview["preview_ref"])["disposition"] == "RUNNING"
        withheld = _wait_for_treasury_action(controller)
        assert (withheld.disposition, withheld.reason, withheld.last_proved_stage, withheld.delivery) == (
            "FAIL", "CANDIDATE_TIMEOUT", "RECEIVER_READY", "NOT_ATTEMPTED",
        )
        offer = pipe.read(handoff.source_ledger, "source_claim")
        facts = receiver._verified(offer, "synthetic_candidate_offer", handoff._peer.signing_key.public_key())
        assert wall_override == facts["expires_ns"] + 1 and withheld.dispatch_ref == facts["dispatch"]
        child, = pipe.children
        assert _split_candidate_ready_request(pipe.sent(child), offer) == b""
        _assert_candidate_children_reaped(pipe)
        assert withheld.terminal_ref is None and controller.read_treasury_annotation_v1() is None
        assert pipe.read(handoff.source_ledger, "source_release") is None
        assert pipe.retained("receiver_body") is None
        assert pipe.retained("receiver_result") is None
        assert pipe.read(handoff.source_ledger, "source_terminal") is None
        assert pipe.read(handoff.source_ledger, "source_publication_prepared") is None


def test_synthetic_handoff_stop_withholds_after_durable_validation(synthetic_handoff_controller, monkeypatch, tmp_path):
    controller = synthetic_handoff_controller
    pipe = _observe_candidate_pipe(monkeypatch, tmp_path)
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
        assert pipe.retained("receiver_body") is not None
        signed_result = pipe.retained("receiver_result")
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
def test_synthetic_handoff_interrupted_claim_never_sends_offer(
    synthetic_handoff_controller, monkeypatch, can_readback, tmp_path,
):
    controller = synthetic_handoff_controller
    pipe = _observe_candidate_pipe(monkeypatch, tmp_path)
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
        assert pipe.retained("receiver_claim") is None
        assert pipe.retained("receiver_body") is None


def test_station_commissioning_restart_audit(monkeypatch, tmp_path):
    with monkeypatch.context() as patch, _enrolled_station_rehearsal(patch, tmp_path / "station") as station:
        _assert_station_interrupted_return(station, patch)


def test_synthetic_handoff_uncertain_return_cannot_replay_after_child_restart(
    synthetic_handoff_controller, monkeypatch, tmp_path,
):
    controller = synthetic_handoff_controller
    attempts = _guard_candidate_recipient_files(monkeypatch)
    pipe = _observe_candidate_pipe(monkeypatch, tmp_path)
    with receiver.SyntheticTreasuryHandoffV1(controller) as handoff:
        send = handoff._send_body_v1

        def interrupt_after_recipient_durability(channel, frame):
            send(channel, frame)
            result = channel.read()
            assert result == pipe.retained("receiver_result")
            raise receiver.TreasuryTransportError("FIXTURE_UNCERTAIN_RETURN")

        with monkeypatch.context() as fault:
            fault.setattr(handoff, "_send_body_v1", interrupt_after_recipient_durability)
            lost = controller.run_treasury_synthetic_handoff_v1(handoff)
        assert (lost.disposition, lost.reason, lost.last_proved_stage, lost.delivery) == (
            "FAIL", "FIXTURE_UNCERTAIN_RETURN", "RECEIVER_RESULT", "RECEIVED",
        )
        assert lost.dispatch_ref is not None and lost.claim is None and lost.terminal_ref is None
        offer = receiver._read_record(handoff.source_ledger, "source_claim")
        committed = tuple(event for event in pipe.traces() if event[1] == "committed")
        assert offer and all(pipe.retained(purpose) for purpose in ("receiver_claim", "receiver_body", "receiver_result"))
        assert receiver._read_record(handoff.source_ledger, "source_result") is None
        original, = pipe.children
        _assert_candidate_children_reaped(pipe)

        def no_replay_write(*_):
            pytest.fail("a consumed attempt wrote another offer or body")

        def no_audit_commit(*_):
            pytest.fail("read-only reconciliation tried to write a source receipt")

        controller.stop_v1()
        before_audit = len(pipe.controls)
        with monkeypatch.context() as audit_only:
            audit_only.setattr(receiver, "_record", no_audit_commit)
            audit = handoff._reconcile_v1()
        assert dict(audit) == {"dispatch_ref": lost.dispatch_ref, "last_proved_stage": "RECEIVER_RESULT", "delivery": "RECEIVED"}
        (role, restarted), = pipe.controls[before_audit:]
        assert role == "status" and restarted.pid != original.pid
        audit_proofs = {facts["challenge"]: facts for _, facts in pipe.statuses if facts["purpose"] == "audit"}
        assert len(audit_proofs) == 2
        assert all(facts["dispatch"] == lost.dispatch_ref and facts["result_fingerprint"] == receiver.fingerprint_v1(
            pipe.retained("receiver_result"),
        ) for facts in audit_proofs.values())
        assert (restarted.pid, "reread", "receiver_result", pipe.retained("receiver_result")) in pipe.traces()
        assert controller.read_treasury_annotation_v1() is None

        monkeypatch.setattr(handoff, "_write_v1", no_replay_write)
        replay = controller.run_treasury_synthetic_handoff_v1(handoff)
        assert (replay.disposition, replay.reason, replay.dispatch_ref, replay.terminal_ref, replay.claim) == (
            "BLOCKED", "RECEIPT_ALREADY_EXISTS_OR_UNAVAILABLE", None, None, None,
        )
        assert (replay.last_proved_stage, replay.delivery) == ("NO_NEW_CLAIM", "NOT_ATTEMPTED")
        assert pipe.children == [original]
        assert tuple(event for event in pipe.traces() if event[1] == "committed") == committed
        assert receiver._read_record(handoff.source_ledger, "source_claim") == offer
        assert receiver._read_record(handoff.source_ledger, "source_result") is None
        assert receiver._read_record(handoff.source_ledger, "source_terminal") is None
        assert receiver._read_record(handoff.source_ledger, "source_publication_prepared") is None
    assert not attempts
    _assert_candidate_children_reaped(pipe)


def _run_station_audit(controller):
    started = controller.start_treasury_audit_v1()
    worker = controller._treasury_audit.worker
    assert worker is not None
    worker.join(4)
    assert not worker.is_alive()
    assert started["disposition"] in {"RUNNING", "VERIFIED", "BLOCKED"}
    return controller.read_treasury_audit_status_v1()


def _assert_station_interrupted_return(station, monkeypatch):
    controller, pipe, ledger = station.controller, station.pipe, station.ledger
    slot = station.restart_slot
    preview = controller.preview_treasury_action_v1()
    handoff = controller._treasury_action.handoff
    send = handoff._send_body_v1

    def interrupt_after_receiver_result(channel, frame):
        send(channel, frame)
        assert channel.read() == pipe.retained("receiver_result")
        raise receiver.TreasuryTransportError("FIXTURE_UNCERTAIN_RETURN")

    monkeypatch.setattr(handoff, "_send_body_v1", interrupt_after_receiver_result)
    station.start(preview)
    lost = _wait_for_treasury_action(controller)
    assert (lost.disposition, lost.reason, lost.last_proved_stage, lost.delivery) == (
        "FAIL", "FIXTURE_UNCERTAIN_RETURN", "RECEIVER_RESULT", "RECEIVED",
    )
    assert lost.dispatch_ref and lost.terminal_ref is None
    assert controller.read_treasury_annotation_v1() is None
    assert all(pipe.retained(purpose) for purpose in ("receiver_claim", "receiver_body", "receiver_result"))
    offer = pipe.read(ledger, "source_claim")
    original_proof = _assert_station_report(station, preview)
    failure_audit = original_proof["exchange"]["failure_audit_proof_fingerprint"]
    assert failure_audit and original_proof["restart"] is None
    before_restart = tuple(event for event in pipe.traces() if event[1] == "committed")
    source_before_restart = ledger.read_bytes()
    assert not controller.treasury_audit_available_v1()
    controller.stop_v1()
    reopened = station.reopen()
    assert reopened.treasury_audit_available_v1()
    before_audit = len(pipe.children)
    slot.present = False
    missing = _run_station_audit(reopened)
    assert missing["disposition"] == "BLOCKED" and missing["proof_fingerprint"] is None
    assert not slot.writes and len(pipe.children) == before_audit
    slot.present = True

    def no_commit(*args, **kwargs):
        pytest.fail("reconciliation attempted to change custody")

    offer_expiry = json.loads(offer)["facts"]["expires_ns"]
    assignment_expiry = station.manifest["expires_ns"]
    audit_issue_ns = max(offer_expiry, assignment_expiry) + 1
    audit_wall_ns = audit_issue_ns
    status = receiver._StationTreasuryHandoffV1._status_v1

    def expire_audit_after_readback(handoff, channel, raw_offer, purpose):
        nonlocal audit_wall_ns
        proof = status(handoff, channel, raw_offer, purpose)
        audit_wall_ns = proof.facts["proof_expires_ns"]
        return proof

    with monkeypatch.context() as audit_only:
        audit_only.setattr(receiver, "_record", no_commit)
        audit_only.setattr(station.settings, "receiver_wall_ns", audit_issue_ns)
        _set_receiver_test_wall(audit_only, lambda: audit_wall_ns)
        before_proofs = len(pipe.statuses)
        with audit_only.context() as stale_proof:
            stale_proof.setattr(receiver._StationTreasuryHandoffV1, "_status_v1", expire_audit_after_readback)
            stale_audit = _run_station_audit(reopened)
            assert stale_audit["disposition"] == "BLOCKED" and stale_audit["proof_fingerprint"] is None
            assert not slot.writes and not slot.raw
        stale_expiry = audit_wall_ns
        audit_wall_ns = audit_issue_ns
        audit = _run_station_audit(reopened)
        audit_handoff = reopened._treasury_audit.handoff
        signed_restart = slot.raw
        assert signed_restart == audit_handoff._restart_audit and slot.writes == [signed_restart]
        assert receiver.fingerprint_v1(signed_restart) == audit["proof_fingerprint"]
        restart_witness = receiver._verified(signed_restart, "station_commissioning_proof", station.source_key)
        restart = restart_witness["report"]["restart"]
        assert restart_witness["report"]["exchange"] is None
        owner_report = reopened.read_treasury_commissioning_proof_v1()
        assert owner_report["exchange"] == original_proof["exchange"]
        assert owner_report["proof_fingerprint"] == original_proof["proof_fingerprint"]
        assert owner_report["restart"] == {**restart, "proof_fingerprint": audit["proof_fingerprint"]}
        assert restart["restart_scope_match"] and restart["source_custody_unchanged"]
        assert restart["cleanup_state"] == "complete" and restart["redispatch_state"] == "not_attempted"
        assert restart["recovered_annotation_state"] == "absent"
        assert restart["dispatch_ref"] == lost.dispatch_ref
        assert restart["restart_audit_proof_fingerprint"] != failure_audit
        assert restart["restart_challenge_fingerprint"] != original_proof["exchange"]["failure_audit_challenge_fingerprint"]
        material = restart_witness["originals"]["restart_audit"]
        request = receiver._verified(bytes.fromhex(material["request"]),
                                     "synthetic_candidate_status_request", station.source_key)
        proof = receiver._verified(bytes.fromhex(material["proof"]), "synthetic_candidate_status", station.receiver_key)
        assert request["purpose"] == proof["purpose"] == "audit" and request["challenge"] == proof["challenge"]
        assert proof["dispatch"] == restart["dispatch_ref"]
        replay = _run_station_audit(reopened)
        assert replay["disposition"] == "BLOCKED" and replay["proof_fingerprint"] is None
        assert slot.raw == signed_restart and slot.writes == [signed_restart]
    assert tuple(audit[key] for key in ("disposition", "dispatch_ref", "last_proved_stage", "delivery")) == (
        "VERIFIED", lost.dispatch_ref, "RECEIVER_RESULT", "RECEIVED",
    )
    assert audit["proof_fingerprint"] and audit["proof_fingerprint"] != failure_audit
    assert offer_expiry < audit_issue_ns and assignment_expiry < audit_issue_ns
    assert station.manifest["enabled"] and station.settings.raw == receiver._canonical(station.manifest)
    fresh_audits = {wire: facts for wire, facts in pipe.statuses[before_proofs:]
                    if facts["purpose"] == "audit" and receiver.fingerprint_v1(wire) != failure_audit}
    stale, first = fresh_audits.values()
    assert first["challenge"] != stale["challenge"]
    assert first["proof_expires_ns"] == stale["proof_expires_ns"] == audit_issue_ns + 1_900_000_000 == stale_expiry
    stale_child, restarted = pipe.children[before_audit:]
    assert len({restarted.pid, stale_child.pid, pipe.children[0].pid}) == 3
    assert all((child.pid, "reread", "receiver_result", pipe.retained("receiver_result")) in pipe.traces()
               for child in (restarted, stale_child))
    before_retry = len(pipe.children)
    try:
        preview = reopened.preview_treasury_action_v1()
    except receiver.TreasuryTransportError:
        pass
    else:
        retry = reopened.start_treasury_action_v1(preview["preview_ref"])
        assert retry["disposition"] == "BLOCKED" and retry["dispatch_ref"] is None
    assert len(pipe.children) == before_retry
    with monkeypatch.context() as replaced_custody:
        directory_identity, _ = station.argv.source_custody_identity
        replaced_custody.setattr(station.argv, "source_custody_identity", (directory_identity, (123, b"changed-ledger-0")))
        replaced = station.reopen()
        assert not replaced.treasury_audit_available_v1()
        assert replaced.start_treasury_audit_v1()["disposition"] == "BLOCKED"
        assert replaced.read_treasury_commissioning_proof_v1() is None
        assert len(pipe.children) == before_retry
    station.settings.raw = None
    unavailable = reopened.start_treasury_audit_v1()
    assert unavailable["disposition"] == "BLOCKED" and unavailable["proof_fingerprint"] is None
    assert len(pipe.children) == before_retry
    assert reopened.read_treasury_annotation_v1() is None
    assert tuple(event for event in pipe.traces() if event[1] == "committed") == before_restart
    assert pipe.read(ledger, "source_claim") == offer
    assert ledger.read_bytes() == source_before_restart
    assert all(pipe.read(ledger, purpose) is None for purpose in (
        "source_result", "source_terminal", "source_publication_prepared",
    ))
    _assert_candidate_children_reaped(pipe)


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
