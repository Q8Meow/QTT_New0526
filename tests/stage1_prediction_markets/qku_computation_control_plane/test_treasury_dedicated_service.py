"""One synthetic owner/gate/receiver thread through the dedicated memory service.

No sockets, native users, external data, hardware authentication or model runtime.
The existing owner test fixture owns its unmodified child receiver and private ledger.
"""

import os
import time
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.serialization import load_der_private_key

from src.qtt.service import treasury_dedicated_gate as admission
from src.qtt.service import treasury_dedicated_service as service
from src.qtt.service import treasury_dedicated_transport as tls
from src.qtt.service import treasury_receiver as wire
from tests.stage1_prediction_markets.qku_computation_control_plane import (
    test_treasury_dedicated_transport as transport,
    test_treasury_receiver as base,
)
from tests.stage1_prediction_markets.qku_computation_control_plane.security import (
    test_deserialization_safety as synthetic,
)

Operation = admission.Operation
Outcome = admission.Outcome
fp = wire.fingerprint_v1


def _enrolled(patch, path, intent, state):
    generate = synthetic._source_use_synthetic_key

    def capture_test_vector():
        key, record = generate()
        state.hello = key
        return key, replace(record, initial_counter=state.counter)

    signed = synthetic._source_use_signed_response

    def continue_counter(private, pending, **kwargs):
        state.counter += 1
        return signed(private, pending, **{**kwargs, "counter": state.counter})

    patch.setattr(synthetic, "_source_use_signed_response", continue_counter)
    patch.setattr(synthetic, "_source_use_synthetic_key", capture_test_vector)
    return base._enrolled_station_rehearsal(patch, path, intent=intent)


def _prove(patch, path, state, station, *, trailing=False):
    # Feed the existing, disabled bottomA gate. Only its private OS observations,
    # storage and the local Windows Hello device are replaced by synthetic data.
    identity = station.root.enrollment
    public = state.hello.public_key().public_numbers()
    _, recipient = base._station_fixture_signers()
    config, scope = station.manifest, station.scope
    grant = wire._canonical({
        "schema_version": wire._STATION_PREPARE_HELLO_SCHEMA, "state": "ACTIVE",
        "purpose": wire._STATION_PREPARE_HELLO_PURPOSE, "role": "receiver",
        "assignment": scope["assignment"], "fixture": scope["fixture"],
        "configuration_fingerprint": scope["configuration_fingerprint"],
        "source_intent_fingerprint": fp(station.settings.intent), "release_digest": state.release,
        "grant_ref": fp(b"proof" + station.settings.intent),
        "enrollment_ref": identity.enrollment_ref, "owner_ref": identity.owner_ref,
        "credential_id": identity.key_id_b64, "public_key_x": f"{public.x:064x}",
        "public_key_y": f"{public.y:064x}", "backup_eligible": False, "counter_floor": state.counter,
        "issued_ns": config["issued_ns"], "expires_ns": config["expires_ns"],
    })
    link = state.connect(station, Operation.PROOF, grant=grant)
    frames = []
    custody = path / "custody"
    custody.mkdir(parents=True)
    retained = base._new_ledger(path / "spent")

    def retain(store, fixture, purpose, original):
        assert store is retained and fixture == config["fixture"]
        wire._record(store, purpose, original)
        assert wire._read_record(store, purpose) == original

    def prepare(directory, raw, settings, signer, check):
        check()
        assert wire._read_record(retained, "result") is None and settings == config and signer is recipient
        facts = wire._verified(wire._read_record(retained, "claim"), "station_prepare_hello_claim", station.receiver_key)
        assert facts["counter"] == state.counter == identity.initial_counter + 1
        assert facts["authorization_fingerprint"] == fp(grant)
        ledger = custody / settings["fixture"] / "rehearsal.sqlite"
        ledger.parent.mkdir(mode=0o700)
        ledger.touch(mode=0o600)
        return wire._initialize_station_binding_v1(ledger, raw, signer, "receiver")

    def require_unspent(store, fixture):
        assert fixture == config["fixture"] and wire._read_record(store, "claim") is None

    class Owner:
        def readline(self, size):
            if not frames:
                return station.settings.intent + b"\n"
            assert len(frames) == 1
            pending = SimpleNamespace(enrollment=identity, client_data=wire._station_prepare_hello_client_data_v1(
                frames[0][:-1]))
            response = synthetic._source_use_signed_response(state.hello, pending, handle=b"u" * 32)
            return wire._station_prepare_hello_assertion_v1(response) + b"\n"

        def read(self, size):
            assert size == 1
            return b"x" if trailing else b""

        def write(self, data):
            frames.append(bytes(data))
            return len(data)

        def flush(self):
            pass

    with patch.context() as local:
        local.setattr(wire, "_station_preparation_inputs_v1", lambda directory: nullcontext(
            (station.settings.raw, config, recipient, lambda: None)))
        local.setattr(wire, "_station_prepare_custody_v1", lambda directory: (custody, custody.stat()))
        local.setattr(wire, "_station_prepare_hello_require_unspent_v1", require_unspent)
        local.setattr(wire, "_station_prepare_hello_retain_v1", retain)
        local.setattr(wire, "_station_prepare_storage_v1", prepare)
        local.setattr(wire, "_station_prepare_hello_sync_binding_v1", lambda *_: None)
        local.setattr(wire, "_station_prepare_hello_watchdog_v1", lambda _: nullcontext())
        owner = Owner()
        if trailing:
            with pytest.raises(wire.TreasuryTransportError):
                link.serve_preparation(path, retained, lambda: None, owner, owner)
            assert wire._read_record(retained, "claim") is None and not list(custody.iterdir()) and len(frames) == 1
            assert [o.phase for o in link.observations] == ["intent", "challenge"]
            return
        link.serve_preparation(path, retained, lambda: None, owner, owner)
    original = wire._read_record(retained, "result")
    assert len(frames) == 2 and frames[-1] == original + b"\n"
    result = wire._verified(original, "station_prepare_hello_result", station.receiver_key)
    assert result["claim_fingerprint"] == fp(wire._read_record(retained, "claim"))
    with pytest.raises(wire.TreasuryTransportError, match="RECEIPT_ALREADY_EXISTS"):
        retain(retained, config["fixture"], "claim", b"cannot reuse")
    state.binding = wire._read_record(custody / config["fixture"] / "rehearsal.sqlite", "station_binding")
    assert fp(state.binding) == result["station_binding_fingerprint"]
    assert result["station_binding_fingerprint"] == fp(wire._signed(
        "station_rehearsal_ledger", {**scope, "role": "receiver"}, recipient))
    assert [item.phase for item in link.observations] == ["intent", "challenge", "assertion", "prepared"]
    state.finish(link, station, Outcome.PROOF_RETIRED, None, fp(original))


def _interpose(patch, state, station):
    # Only wrap this fixture's forced synthetic stdio child after admission.
    # The owner still controls its write lock and the receiver owns every effect.
    spawn, send = wire._spawn, os.write
    bound = {}
    active = []
    errors = []
    controller = [station.controller]

    def protect(move, block):
        try:
            return move(bytes(block)) if block else block
        except Exception as exc:
            errors.append(exc)
            raise OSError("Rejected test channel") from exc

    class Reader:
        def __init__(self, stream, link):
            self.stream, self.link = stream, link

        def __getattr__(self, attr):
            return getattr(self.stream, attr)

        def readline(self, size):
            return protect(self.link.from_receiver, self.stream.readline(size))

        def read(self, size):
            return protect(self.link.from_receiver, self.stream.read(size))

    def open_child(argv):
        assert argv is station.argv
        if active:
            if errors:
                raise wire.TreasuryTransportError("INCOMPLETE_TRANSPORT")
            assert state.terminals[-1] in (Outcome.STOPPED, Outcome.SUCCEEDED)
            op = Operation.STOP_READBACK if state.stopping else Operation.RESTART_AUDIT
        else:
            op = Operation.EXCHANGE
        link = state.connect(station, op, controller=controller[0])
        proc = spawn(argv)
        bound[proc.stdin.fileno()] = proc, link
        proc.stdout = Reader(proc.stdout, link)
        active.append((proc, link))
        return proc

    def write(fd, block):
        if fd in bound:
            proc, link = bound[fd]
            if not proc.stdin.closed:
                block = protect(link.from_owner, block)
        return send(fd, block)

    close_exchange = wire._StationTreasuryHandoffV1._close_exchange_v1

    def finish_before_publication(handoff, channel):
        close_exchange(handoff, channel)
        assert handoff._exchange_reaped and handoff._visibility_state == "absent"
        assert station.pipe.read(station.ledger, "source_terminal") is None
        if not errors:
            try:
                state.finish_child(station, *active[-1])
            except admission.AdmissionDenied as exc:
                errors.append(exc)
                raise wire.TreasuryTransportError("EXCHANGE_RECEIPT_UNVERIFIED") from exc

    close_stream = wire._SyntheticCandidateChannelV1.close

    def close_status(channel):
        close_stream(channel)
        if channel.control_frames and not errors:
            assert channel.process is active[-1][0]
            state.finish_child(station, *active[-1])

    patch.setattr(wire._SyntheticCandidateChannelV1, "close", close_status)
    patch.setattr(wire._StationTreasuryHandoffV1, "_close_exchange_v1", finish_before_publication)
    patch.setattr(wire, "_spawn", open_child)
    patch.setattr(os, "write", write)
    return active, errors, controller


def _clock():
    return time.time_ns(), time.monotonic_ns()


class _SyntheticManager:
    # Trusted readers back the offline boundary. No runtime host, configurable
    # endpoint or deployment code is involved in these simulated observations.
    def __init__(self):
        self.material = transport._synthetic_material()
        self.release = fp(b"synthetic service release")
        self.sequence = admission.ServiceSequence(self._receipt, _clock)
        self.terminals = []
        self.offsets = (-25_000_000, 30_000_000)
        self.revoked = False
        self.counter = 0
        self.fault = None

    def _receipt(self, scope):
        assert self.pending.scope == scope
        if self.fault == "receipt" and self.pending.outcome is Outcome.SUCCEEDED:
            return replace(self.pending, body_bytes=self.pending.body_bytes + 1)
        return self.pending

    def connect(self, station, op, *, controller=None, grant=None):
        controller = station.controller if controller is None else controller
        self.stopping = "STOP_AFTER_READY" in station.settings.intent.decode("ascii")
        status = op in (Operation.STOP_READBACK, Operation.RESTART_AUDIT)
        source_intent = fp(station.settings.intent)
        role = "proof" if op is Operation.PROOF else "serving"
        if not status:
            self.start = _clock()
            self.end = tuple(t + 9_000_000_000 for t in self.start)
            self.generation = "window-" + str(len(self.terminals))
        if status:
            self.start = _clock()
        binding = station.scope
        authorization = fp(grant) if grant else fp(op.value.encode("ascii") + station.settings.intent)
        scope = admission.Scope(
            op, "STOP_AFTER_READY" if self.stopping else "OBSERVE_SUCCESS",
            binding["assignment"], binding["fixture"], fp(station.settings.raw), source_intent,
            fp(b"receiver" + station.settings.intent), self.release,
            self.pending.scope.authorization if op is Operation.STOP_READBACK else authorization,
            binding["source_station"], binding["recipient"], "boot-w", "boot-b", self.generation,
            "owner-session", controller._authority._process_ref,
            self.pending.dispatch if status else None, self.pending.evidence if status else None)
        ffi, ssl, crypto, server, proof, serving = self.material
        if self.fault == "role":
            role = "serving"
        identity = proof if role == "proof" else serving
        pair = tls.open_memory_tls(ffi, ssl, crypto, policy=transport._policy(server, proof, serving, role),
                                   client_identity=identity, service_identity=server)
        route = admission.Route(45000 + len(self.terminals), 44443, "test-link")
        endpoint = ("10.250.0.1", route.source_port, "10.250.0.2", route.service_port, route.interface)
        peer = admission.LocalPeer(73, 4081, 5081, "test-ingress", "/ingress", "/run/gate",
                                   "test-admission", "/admission", self.generation)
        relay = admission.LocalPeer(75, 4082, 5082, "test-relay", "/relay", "/run/proof",
                                    "test-proof", "/proof", self.generation)
        selected = serving if self.fault == "credential" else identity
        key = load_der_private_key(selected.private_key_der, password=None)
        window = admission.Window(
            scope, route, tls.certificate_pin(server.certificate_der), tls.certificate_pin(identity.certificate_der),
            key.public_key().public_bytes_raw(), *self.start, *self.end, peer,
            relay if grant else None, *(self.end if op is Operation.EXCHANGE else (None, None)))
        origin = admission.OriginAdmission(lambda: None if self.revoked else window, key, _clock)
        gate = admission.DedicatedGate(lambda: window, lambda: peer, _clock, self.sequence,
                                       read_proof_relay=lambda: relay)
        return service.OfflineStationConnection(
            pair, gate, origin, lambda: window, _clock, station.settings.raw, station.settings.intent,
            grant=grant, prior=self.prior if status else None, source_endpoint=endpoint,
            receiver_endpoint=endpoint, read_offsets=lambda: self.offsets)

    def finish(self, link, station, outcome, dispatch, evidence):
        source = station.pipe.read
        prefix = (source(station.ledger, "station_binding"), source(station.ledger, "source_claim"),
                  source(station.ledger, "source_ready"), source(station.ledger, "source_release"))
        receiver = tuple(station.pipe.retained(name) for name in (
            "receiver_claim", "receiver_body", "receiver_result", "receiver_response"))

        def snapshot(records):
            return fp(wire._canonical([None if raw is None else fp(raw) for raw in records]))

        release = prefix[-1] if outcome is Outcome.SUCCEEDED else None
        self.pending = admission.PhaseReceipt(
            link.scope, outcome, dispatch, evidence, fp(b"synthetic closure" + evidence.encode("ascii")),
            snapshot(prefix), snapshot(receiver), 0 if release is None else len(release) + 1,
            0 if release is None else len(wire.SYNTHETIC_CANDIDATE_REQUEST_V1))
        observed = link.finish()
        assert all(o.complete and 0 < o.application_bytes < o.transport_bytes for o in observed)
        self.terminals.append(outcome)

    def finish_child(self, station, proc, link):
        assert proc.poll() is not None and proc.stdin.closed and proc.stdout.closed
        bindings = {data for pid, op, label, data in station.pipe.traces()
                    if pid == proc.pid and op == "reread" and label == "station_binding"}
        assert bindings == {self.binding}
        original = station.pipe.read(station.ledger, "source_claim")
        offer = wire._verified(original, "synthetic_candidate_offer", station.source_key)
        assert station.pipe.retained("receiver_claim") == station.pipe.read(station.ledger, "source_ready")
        if link.scope.operation is Operation.EXCHANGE:
            handoff = station.controller._treasury_action.handoff
            if self.stopping:
                assert handoff._stop_sequence > handoff._ready_verified_sequence > 0
                assert station.pipe.read(station.ledger, "source_release") is None
                assert all(station.pipe.retained(k) is None
                           for k in ("receiver_body", "receiver_result", "receiver_response"))
                outcome = Outcome.STOPPED
            else:
                assert proc.returncode == 0 and station.pipe.retained("receiver_response") == wire.SYNTHETIC_CANDIDATE_REPLY_V1
                outcome = Outcome.SUCCEEDED
            self.prior = service.ExchangeOriginals(
                original, handoff._ready_proof.wire, None if self.stopping else handoff._release_proof.wire)
            evidence = self.prior.reference()
        else:
            assert proc.returncode == 0
            status, = {raw for raw, facts in station.pipe.statuses
                       if facts["purpose"] == "audit" and facts["dispatch"] == offer["dispatch"]}
            evidence = fp(status)
            outcome = Outcome.READBACK_VERIFIED if self.stopping else Outcome.AUDIT_VERIFIED
        self.finish(link, station, outcome, offer["dispatch"], evidence)


def test_trailing_input_blocks_hello_before_claim_and_storage(monkeypatch, tmp_path):
    state = _SyntheticManager()
    with _enrolled(monkeypatch, tmp_path / "station", "STOP_AFTER_READY", state) as station:
        _prove(monkeypatch, tmp_path / "proof", state, station, trailing=True)
        assert not state.terminals


@pytest.mark.parametrize("fault", (None, "withdraw", "receipt"))
def test_only_authorized_station_bytes_cross_the_dedicated_service(monkeypatch, tmp_path, fault):
    state = _SyntheticManager()
    for intent in ("STOP_AFTER_READY", "OBSERVE_SUCCESS"):
        with monkeypatch.context() as patch, _enrolled(patch, tmp_path / intent, intent, state) as station:
            _prove(patch, tmp_path / (intent + "-proof"), state, station)
            active, errors, controller = _interpose(patch, state, station)
            preview = station.controller.preview_treasury_action_v1()
            state.fault = fault
            if fault == "withdraw" and not state.stopping:
                before_release = wire._StationTreasuryHandoffV1._before_release_v1

                def revoke_after_ready(handoff, channel, proof, frame):
                    before_release(handoff, channel, proof, frame)
                    state.revoked = True

                patch.setattr(wire._StationTreasuryHandoffV1, "_before_release_v1", revoke_after_ready)
            station.start(preview)
            result = base._wait_for_treasury_action(station.controller)
            if fault == "receipt" and not state.stopping:
                assert len(errors) == 1 and "RECEIPT_CROSSCHECK_FAILED" in str(errors[0])
                assert result.disposition != "GROUNDED" and len(active) == 1
                assert station.pipe.retained("receiver_result") is not None
                assert station.pipe.read(station.ledger, "source_terminal") is None
                assert station.controller.read_treasury_annotation_v1() is None
                base._assert_candidate_children_reaped(station.pipe)
                return
            if state.revoked:
                assert len(errors) == 1 and isinstance(errors[0], admission.AdmissionDenied)
                assert len(active) == 1 and result.disposition != "GROUNDED"
                assert [o.phase for o in active[0][1].observations][-1] == "ready_status"
                assert not any(o.phase in ("release", "body") for o in active[0][1].observations)
                assert station.pipe.retained("receiver_body") is None
                assert station.pipe.retained("receiver_result") is None
                assert station.pipe.read(station.ledger, "source_claim") is not None
                assert station.pipe.read(station.ledger, "source_terminal") is None
                base._assert_candidate_children_reaped(station.pipe)
                state.revoked = False
                with pytest.raises(admission.AdmissionDenied, match="SEQUENCE_CLOSED_OR_BUSY"):
                    state.connect(station, Operation.EXCHANGE)
                return
            if errors:
                raise errors[0]
            if state.stopping:
                assert (result.disposition, result.last_proved_stage, result.delivery) == (
                    "BLOCKED", "RECEIVER_READY", "NOT_ATTEMPTED"), result
                report = station.controller.read_treasury_commissioning_proof_v1()
                assert report["exchange"]["known_exposure"] is False
                assert not any(o.phase in ("release", "body") for o in active[0][1].observations)
            else:
                assert (result.disposition, result.delivery) == ("GROUNDED", "RECEIVED"), result
                station.controller.stop_v1()
                controller[0] = station.reopen()
                assert controller[0].treasury_audit_available_v1()
                audit = base._run_station_audit(controller[0])
                assert audit["disposition"] == "VERIFIED" and audit["dispatch_ref"] == result.dispatch_ref
                assert controller[0].read_treasury_annotation_v1() is None
            assert len(active) == 2 and not errors
            base._assert_candidate_children_reaped(station.pipe)
            assert state.terminals[-1] in (Outcome.READBACK_VERIFIED, Outcome.AUDIT_VERIFIED)
    assert state.counter == 4
    assert state.terminals == [Outcome.PROOF_RETIRED, Outcome.STOPPED, Outcome.READBACK_VERIFIED,
                               Outcome.PROOF_RETIRED, Outcome.SUCCEEDED, Outcome.AUDIT_VERIFIED]


@pytest.mark.parametrize("fault", ("role", "credential"))
def test_serving_certificate_cannot_authorize_a_proof_even_with_misassigned_pin(monkeypatch, tmp_path, fault):
    state = _SyntheticManager()
    state.fault = fault
    with _enrolled(monkeypatch, tmp_path / "station", "STOP_AFTER_READY", state) as station:
        with pytest.raises(wire.TreasuryTransportError, match="DEDICATED_STATION_REJECTED"):
            _prove(monkeypatch, tmp_path / "proof", state, station)
        assert not state.terminals and state.counter == 0


def test_receiver_expiry_interval_has_two_strictly_checked_edges():
    now = 8_000_000_000
    service._status_window(now + 1_900_000_000, now, (-100_000_000, 1_899_999_999), issuing=True)
    for duration, bounds in ((1_900_000_001, (0, 0)), (1_900_000_000, (-100_000_001, 0)),
                             (1_900_000_000, (0, 1_900_000_000)), (1, (1, 0)), (1, None)):
        with pytest.raises(wire.TreasuryTransportError):
            service._status_window(now + duration, now, bounds, issuing=True)
