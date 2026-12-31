from dataclasses import replace
from hashlib import blake2b
import json
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from src.qtt.service import treasury_dedicated_gate as admission


def _fingerprint(value):
    return blake2b(value.encode("ascii"), digest_size=32).hexdigest()


def _scope(name, operation, intent, generation, **changes):
    fixture = _fingerprint(name)
    scope = admission.Scope(operation, intent, f"QTT::L09::TREASURY_STATION_REHEARSAL::{fixture}", fixture,
                            _fingerprint(name + " settings"), _fingerprint(name + " source intent"),
                            _fingerprint(name + " receiver intent"), _fingerprint("release"), "auth-" + generation,
                            "QTT::L09::WINDOWS::TREASURY_REHEARSAL", "QTT::L09::BOTTOMA::TREASURY_REHEARSAL",
                            "boot-windows", "boot-bottomA", generation, "owner-session", "owner-process")
    return replace(scope, **changes)


def admission_attempt(scope, sequence, clock, signing_key, *, exporter=b"E" * 32, role_pin=b"R" * 32,
                      service_pin=b"S" * 32, source_port=45000, service_port=44443, lifetime_ns=10_000_000_000):
    """Bind independently sourced synthetic origin and recipient observations."""
    source = admission.Channel(exporter, service_pin, role_pin, source_port, service_port, "windows-direct")
    recipient = replace(source, interface="bottomA-direct")
    peer = admission.LocalPeer(701, 19001, 19001, "ingress.service", "/qtt/ingress", "/run/qtt/admit.sock",
                               "admission.socket", "/qtt/admission", scope.generation)
    relay = admission.LocalPeer(702, 19002, 19002, "relay.service", "/qtt/relay", "/run/qtt/proof.sock",
                                "proof.socket", "/qtt/proof", scope.generation)
    wall, mono = clock()
    handoff = (wall + lifetime_ns, mono + lifetime_ns) if scope.operation is admission.Operation.EXCHANGE else (None, None)
    origin_window = admission.Window(scope, admission.Route(source_port, service_port, source.interface),
                                     service_pin, role_pin, signing_key.public_key().public_bytes_raw(), wall, mono,
                                     wall + lifetime_ns, mono + lifetime_ns,
                                     handoff_wall_ns=handoff[0], handoff_mono_ns=handoff[1])
    recipient_window = replace(origin_window, route=admission.Route(source_port, service_port, recipient.interface),
                               peer=peer, proof_relay=relay if scope.operation is admission.Operation.PROOF else None)
    attempt = SimpleNamespace(source_channel=source, receiver_channel=recipient, source_window=origin_window,
                              receiver_window=recipient_window, peer=peer, relay=relay)
    attempt.origin = admission.OriginAdmission(lambda: attempt.source_window, signing_key, clock)
    attempt.gate = admission.DedicatedGate(lambda: attempt.receiver_window, lambda: attempt.peer, clock, sequence,
                                           read_proof_relay=lambda: attempt.relay)

    def admit():
        challenge = attempt.gate.issue(attempt.receiver_channel)
        envelope = attempt.origin.sign(challenge, attempt.source_channel)
        assert admission.verify_ingress(lambda: attempt.receiver_window, clock, challenge, attempt.receiver_channel,
                                        envelope) == scope
        assert attempt.gate.admit(envelope, attempt.receiver_channel) == scope
        return envelope

    attempt.open = admit
    return attempt


@pytest.fixture
def control():
    state = SimpleNamespace(now=(100_000_000_000, 50_000_000_000), receipt=None)

    def clock():
        return state.now

    state.clock = clock
    state.sequence = admission.ServiceSequence(lambda scope: state.receipt, clock)
    state.proof_key, state.serving_key = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()

    def start(scope=None, **kwargs):
        if scope is None:
            scope = _scope("stop", admission.Operation.PROOF, "STOP_AFTER_READY", "proof-stop")
        key = state.proof_key if scope.role == "proof" else state.serving_key
        role_pin = b"P" * 32 if scope.role == "proof" else b"R" * 32
        return admission_attempt(scope, state.sequence, clock, key, role_pin=kwargs.pop("role_pin", role_pin), **kwargs)

    state.start = start
    return state


def _receipt(scope, result, dispatch=None, *, writes=(0, 0)):
    return admission.PhaseReceipt(scope, result, dispatch, _fingerprint(scope.generation + result.value),
                                  _fingerprint(scope.authorization + result.value), _fingerprint("source ledger"),
                                  _fingerprint("receiver ledger"), *writes)


def _finish(control, attempt, result, dispatch=None, *, writes=(0, 0)):
    scope = attempt.gate.require_admitted(proof_relay=attempt.gate.scope.role == "proof")
    control.receipt = _receipt(scope, result, dispatch, writes=writes)
    assert attempt.gate.complete() == control.receipt
    assert attempt.gate.scope is None
    return control.receipt


def _exchange(control, name="stop"):
    intent = "STOP_AFTER_READY" if name == "stop" else "OBSERVE_SUCCESS"
    proof = control.start(_scope(name, admission.Operation.PROOF, intent, f"proof-{name}"))
    proof.open()
    _finish(control, proof, admission.Outcome.PROOF_RETIRED)
    return control.start(_scope(name, admission.Operation.EXCHANGE, intent, f"serving-{name}"))


def test_controlled_stop_distinct_success_and_restart_audit(control):
    stop = _exchange(control)
    stop.open()
    stopped = _finish(control, stop, admission.Outcome.STOPPED, _fingerprint("stop dispatch"))
    readback_scope = replace(stopped.scope, operation=admission.Operation.STOP_READBACK, dispatch=stopped.dispatch,
                             prior_evidence=stopped.evidence)
    readback = control.start(readback_scope, exporter=b"F" * 32)
    readback.open()
    _finish(control, readback, admission.Outcome.READBACK_VERIFIED, stopped.dispatch)
    success = _exchange(control, "success")
    success.open()
    consumed = _finish(control, success, admission.Outcome.SUCCEEDED, _fingerprint("success dispatch"), writes=(89, 8))
    audit_scope = replace(consumed.scope, operation=admission.Operation.RESTART_AUDIT, dispatch=consumed.dispatch,
                          prior_evidence=consumed.evidence, authorization="auth-audit", owner_process="audit-process")
    audit = control.start(audit_scope, exporter=b"G" * 32)
    audit.open()
    _finish(control, audit, admission.Outcome.AUDIT_VERIFIED, consumed.dispatch)
    with pytest.raises(admission.AdmissionDenied, match="SEQUENCE_CLOSED"):
        control.start(audit_scope).open()


@pytest.mark.parametrize("edit", ["channel", "signature", "duplicate", "extra", "oversize", "scope"])
def test_admission_rejects_replay_substitution_and_noncanonical_envelopes(control, edit):
    attempt = control.start()
    challenge = attempt.gate.issue(attempt.receiver_channel)
    original = attempt.origin.sign(challenge, attempt.source_channel)
    envelope, observed = original, attempt.receiver_channel
    if edit == "channel":
        observed = replace(observed, exporter=b"W" * 32)
    elif edit == "signature":
        facts = json.loads(original)
        facts["signature"] = "00" * 64
        envelope = json.dumps(facts, sort_keys=True, separators=(",", ":")).encode("ascii")
    elif edit == "duplicate":
        envelope = b'{"signature":"00",' + original[1:]
    elif edit == "extra":
        envelope = b'{"command":"/bin/sh",' + original[1:]
    elif edit == "oversize":
        envelope = original + b" " * admission.ADMISSION_LIMIT
    else:
        attempt.receiver_window = replace(attempt.receiver_window, scope=replace(attempt.receiver_window.scope,
                                          authorization="other-auth"))
    with pytest.raises(admission.AdmissionDenied):
        attempt.gate.admit(envelope, observed)
    with pytest.raises(admission.AdmissionDenied):
        attempt.gate.admit(original, attempt.receiver_channel)
    with pytest.raises(admission.AdmissionDenied):
        attempt.origin.sign(challenge, attempt.source_channel)


@pytest.mark.parametrize("change", [{"source_ip": "10.250.0.9"}, {"service_ip": "127.0.0.1"},
                                    {"service_port": 22}, {"source_port": 44000}, {"interface": "wildcard"},
                                    {"role_pin": b"Q" * 32}, {"service_pin": b"Q" * 32}])
def test_direct_tuple_interface_and_pin_required(control, change):
    attempt = control.start()
    with pytest.raises(admission.AdmissionDenied, match="CHANNEL_BINDING_MISMATCH"):
        attempt.gate.issue(replace(attempt.receiver_channel, **change))


@pytest.mark.parametrize("change", [{"uid": 0}, {"gid": 0}, {"pid": 704}, {"unit": "other.service"},
                                    {"cgroup": "/qtt/other"}, {"listener": "/run/qtt/other.sock"},
                                    {"generation": "older"}])
def test_native_peer_and_proof_relay_are_rechecked(control, change):
    attempt = control.start()
    attempt.open()
    attempt.relay = replace(attempt.relay, **change)
    with pytest.raises(admission.AdmissionDenied, match="NATIVE_PEER"):
        attempt.gate.require_admitted(admission.Operation.PROOF, proof_relay=True)
    assert attempt.gate.scope is None


def test_fresh_challenge_one_use_and_no_alternate_operation(control):
    first = control.start()
    challenge = first.gate.issue(first.receiver_channel)
    contender = control.start()
    with pytest.raises(admission.AdmissionDenied, match="SEQUENCE_CLOSED_OR_BUSY"):
        contender.gate.issue(contender.receiver_channel)
    envelope = first.origin.sign(challenge, first.source_channel)
    other_challenge = bytes((challenge[0] ^ 1,)) + challenge[1:]
    with pytest.raises(admission.AdmissionDenied, match="ADMISSION_BINDING_MISMATCH"):
        admission.verify_ingress(lambda: first.receiver_window, control.clock, other_challenge, first.receiver_channel, envelope)
    first.gate.admit(envelope, first.receiver_channel)
    with pytest.raises(admission.AdmissionDenied, match="WRONG_ADMITTED_OPERATION"):
        first.gate.require_admitted(admission.Operation.EXCHANGE)
    assert first.gate.scope is None
    with pytest.raises(admission.AdmissionDenied, match="CHALLENGE_UNAVAILABLE"):
        first.gate.admit(envelope, first.receiver_channel)


def test_absent_authority_revocation_and_deadlines_close_admission(control):
    absent = control.start()
    absent.receiver_window = None
    with pytest.raises(admission.AdmissionDenied, match="NO_PROTECTED_AUTHORITY"):
        absent.gate.issue(absent.receiver_channel)
    attempt = control.start(lifetime_ns=20_000_000_000)
    attempt.open()
    attempt.source_window = None
    with pytest.raises(admission.AdmissionDenied, match="NO_PROTECTED_AUTHORITY"):
        attempt.origin.window()
    control.now = (control.now[0], control.now[1] + admission.WORKER_NS)
    with pytest.raises(admission.AdmissionDenied, match="LOCAL_WORKER_DEADLINE"):
        attempt.gate.require_admitted()
    assert attempt.gate.scope is None


def test_unverified_loss_cannot_open_a_readback_or_restart(control):
    stop = _exchange(control)
    stop.open()
    stopped = _receipt(stop.gate.scope, admission.Outcome.STOPPED, _fingerprint("stop dispatch"))
    stop.gate.abort()
    status_scope = replace(stopped.scope, operation=admission.Operation.STOP_READBACK,
                           dispatch=stopped.dispatch, prior_evidence=stopped.evidence)
    with pytest.raises(admission.AdmissionDenied, match="SEQUENCE_CLOSED"):
        control.start(status_scope).open()


@pytest.mark.parametrize("bad", ["wrong-purpose", "wrong-dispatch", "late", "changed-ledger"])
def test_status_respects_bound_handoff_and_clean_readback(control, bad):
    stop = _exchange(control)
    stop.open()
    stopped = _finish(control, stop, admission.Outcome.STOPPED, _fingerprint("stop dispatch"))
    scope = replace(stopped.scope, operation=admission.Operation.STOP_READBACK, dispatch=stopped.dispatch,
                    prior_evidence=stopped.evidence)
    if bad == "wrong-purpose":
        scope = replace(scope, operation=admission.Operation.RESTART_AUDIT, intent="OBSERVE_SUCCESS")
    if bad == "wrong-dispatch":
        scope = replace(scope, dispatch=_fingerprint("other dispatch"))
    attempt = control.start(scope)
    if bad in ("wrong-purpose", "wrong-dispatch"):
        with pytest.raises(admission.AdmissionDenied, match="STATUS_HANDOFF_MISMATCH"):
            attempt.open()
        return
    attempt.open()
    control.receipt = _receipt(scope, admission.Outcome.READBACK_VERIFIED, stopped.dispatch)
    if bad == "changed-ledger":
        control.receipt = replace(control.receipt, receiver_ledger=_fingerprint("changed ledger"))
        reason = "STATUS_READBACK_CHANGED"
    else:
        control.now = (control.now[0] + admission.STATUS_NS, control.now[1])
        reason = "LOCAL_WORKER_DEADLINE"
    with pytest.raises(admission.AdmissionDenied, match=reason):
        attempt.gate.complete()


@pytest.mark.parametrize("bad", ["same-generation", "untrusted-role", "relay-not-observed", "missing-receipt"])
def test_proof_retirement_and_fixed_serving_identity(control, bad):
    proof = control.start()
    proof.open()
    scope = proof.gate.scope
    if bad in ("relay-not-observed", "missing-receipt"):
        if bad == "missing-receipt":
            proof.gate.require_admitted(admission.Operation.PROOF, proof_relay=True)
        with pytest.raises(admission.AdmissionDenied, match="PROOF_RELAY_UNVERIFIED|RECEIPT_UNVERIFIED"):
            proof.gate.complete()
        return
    _finish(control, proof, admission.Outcome.PROOF_RETIRED)
    serving_scope = replace(scope, operation=admission.Operation.EXCHANGE, authorization="exchange-auth",
                            generation=scope.generation if bad == "same-generation" else "serving-generation")
    with pytest.raises(admission.AdmissionDenied, match="SERVICE_GENERATION_SPENT|ROLE_CREDENTIAL_MISMATCH"):
        control.start(serving_scope, role_pin=b"P" * 32).open()


@pytest.mark.parametrize("delayed", ["handshake", "authority", "peer", "commit"])
def test_worker_budget_covers_pre_admission_and_delayed_verification(control, delayed):
    attempt = control.start(lifetime_ns=20_000_000_000)

    def expire(result=None):
        control.now = tuple(value + admission.WORKER_NS for value in control.now)
        return result

    if delayed == "commit":
        attempt.open()
        scope = attempt.gate.require_admitted(admission.Operation.PROOF, proof_relay=True)
        control.receipt = _receipt(scope, admission.Outcome.PROOF_RETIRED)
        with pytest.raises(admission.AdmissionDenied, match="LOCAL_WORKER_DEADLINE"):
            attempt.gate.complete(verify_receipt=lambda receipt: expire(True))
    else:
        if delayed == "handshake":
            expire()
        elif delayed == "authority":
            attempt.gate._read_window = lambda: expire(attempt.receiver_window)
        else:
            attempt.gate._read_peer = lambda: expire(attempt.peer)
        with pytest.raises(admission.AdmissionDenied, match="LOCAL_WORKER_DEADLINE"):
            attempt.gate.issue(attempt.receiver_channel)
    assert attempt.gate.scope is None


@pytest.mark.parametrize("change,reason", [((-1, -1), "LOCAL_CLOCK_ROLLBACK"),
                                          ((800_000_000, 0), "LOCAL_CLOCK_DISCONTINUITY")])
def test_clock_rollback_or_discontinuity_closes_after_admission(control, change, reason):
    attempt = control.start()
    attempt.open()
    control.now = tuple(value + delta for value, delta in zip(control.now, change, strict=True))
    with pytest.raises(admission.AdmissionDenied, match=reason):
        attempt.gate.require_admitted()
    assert attempt.gate.scope is None


def test_original_authority_cannot_be_changed_after_origin_preflight(control):
    attempt = control.start()
    assert attempt.origin.window() == attempt.source_window
    attempt.source_window = replace(attempt.source_window, wall_deadline_ns=attempt.source_window.wall_deadline_ns - 1)
    challenge = attempt.gate.issue(attempt.receiver_channel)
    with pytest.raises(admission.AdmissionDenied, match="ORIGIN_AUTHORITY_CHANGED"):
        attempt.origin.sign(challenge, attempt.source_channel)
    with pytest.raises(admission.AdmissionDenied, match="ORIGIN_ADMISSION_CLOSED"):
        attempt.origin.window()
