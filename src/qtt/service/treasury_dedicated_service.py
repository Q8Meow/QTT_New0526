"""One offline station operation over a mutually authenticated memory channel.

No listener, network discovery, shell, service installation or live enrollment.
This layer accepts only the fixed rehearsal protocol. The existing owner and
receiver still make their own authorization and custody decisions.
"""

import json
from dataclasses import dataclass
from threading import RLock
from time import time_ns

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import treasury_receiver as wire
from .treasury_dedicated_gate import STATUS_NS, Channel, DedicatedGate, Operation, OriginAdmission, verify_ingress
from .treasury_dedicated_transport import MemoryTLSPair


def _require(condition):
    if not condition:
        raise wire.TreasuryTransportError("DEDICATED_STATION_REJECTED")


# The last request of each operation requires authenticated end of input.
# In particular, there is no release or body transition on controlled STOP.
_PROOF = ("intent", "challenge", "assertion", "prepared")
_STOP = ("open", "confirmation", "challenge", "offer", "ready",
         "ready_request", "ready_status")
_SUCCESS = _STOP + ("release", "body", "result", "response", "release_request", "release_status")
_AUDIT = ("open", "audit_request", "audit_status")
_RESPONSES = frozenset(("challenge", "prepared", "ready", "ready_status",
                        "result", "response", "release_status", "audit_status"))


@dataclass(frozen=True)
class WriteObservation:
    phase: str
    application_bytes: int
    transport_bytes: int
    complete: bool


@dataclass(frozen=True)
class ExchangeOriginals:
    """From the protected exchange witness, never from an incoming audit."""

    offer: bytes
    ready_status: bytes
    release_status: bytes | None

    def reference(self):
        values = (self.offer, self.ready_status, self.release_status)
        _require(all(type(value) is bytes and 0 < len(value) < wire.FRAME_LIMIT
                     for value in (values[:2] if self.release_status is None else values)))
        return wire.fingerprint_v1(wire._canonical([
            "L09/EXCHANGE/1", *[None if raw is None else wire.fingerprint_v1(raw) for raw in values],
        ]))


def _status_window(expires, now, offsets, *, issuing):
    """Test every possible receiver clock in the independently measured interval."""
    _require(type(offsets) is tuple and len(offsets) == 2)
    low, high = offsets
    _require(all(type(v) is int for v in (expires, now, low, high)) and low <= high)
    left = expires - now
    _require(0 < left <= (STATUS_NS
                          if issuing else wire._CANDIDATE_STATUS_NS))
    _require(0 < left - high <= left - low <= wire._CANDIDATE_STATUS_NS)


class _Transcript:
    """A second, narrower check at the transport boundary. No unsigned routing."""

    def __init__(self, scope, manifest, intent, grant, offsets, prior):
        self._offsets = offsets
        self.scope = scope
        parsed = wire._station_rehearsal_manifest_v1(manifest)
        _require(parsed is not None)
        self.settings, self.binding = parsed
        self.source = Ed25519PublicKey.from_public_bytes(bytes.fromhex(self.settings["source_key"]))
        self.receiver = Ed25519PublicKey.from_public_bytes(bytes.fromhex(self.settings["recipient_key"]))
        self.intent = intent
        self.grant = grant
        effect = wire._station_commissioning_intent_v1(intent, self.source, self.binding)["intent"]
        _require((scope.assignment, scope.fixture, scope.settings, scope.source_intent, scope.intent) ==
                 (self.binding["assignment"], self.binding["fixture"], self.binding["configuration_fingerprint"],
                  wire.fingerprint_v1(intent), effect))
        _require((scope.source_station, scope.receiver_station) ==
                 (self.binding["source_station"], self.binding["recipient"]))
        self.dispatch = scope.dispatch
        if scope.operation is Operation.PROOF:
            self.order = _PROOF
            wire._station_prepare_hello_grant_v1(grant, manifest, intent, scope.release)
            _require(wire.fingerprint_v1(grant) == scope.authorization)
        else:
            _require(grant is None)
            if scope.operation is Operation.EXCHANGE:
                self.order = _STOP if effect == "STOP_AFTER_READY" else _SUCCESS
            else:
                _require(scope.operation in (Operation.STOP_READBACK, Operation.RESTART_AUDIT))
                self.order = _AUDIT
        self.manifest = manifest
        self.frames = {}
        self.challenges = set()
        if self.order == _AUDIT:
            self._check_prior(prior)
        else:
            _require(prior is None)

    def _check_prior(self, prior):
        _require(type(prior) is ExchangeOriginals and prior.reference() == self.scope.prior_evidence)
        _require((prior.release_status is None) == (self.scope.operation is Operation.STOP_READBACK))
        self.offer = self._offer(prior.offer)
        _require(self.offer["dispatch"] == self.dispatch)
        previous = None
        for purpose, original in (("ready", prior.ready_status), ("release", prior.release_status)):
            if original is None:
                continue
            signed = wire._verified(original, "synthetic_candidate_status", self.receiver)
            wire._exact(signed, {**self.offer, "purpose": purpose, "offer_fingerprint": wire.fingerprint_v1(prior.offer),
                                 "input_fingerprint": wire.fingerprint_v1(wire.SYNTHETIC_CANDIDATE_REQUEST_V1)},
                        ("proof_expires_ns", "challenge", "claim_fingerprint", "body_fingerprint", "result_fingerprint"))
            _require(wire._nonce(signed["challenge"]) and signed["challenge"] not in self.challenges
                     and wire._nonce(signed["claim_fingerprint"])
                     and type(signed["proof_expires_ns"]) is int
                     and 0 < signed["proof_expires_ns"] <= self.offer["expires_ns"])
            self.challenges.add(signed["challenge"])
            if purpose == "ready":
                _require(signed["body_fingerprint"] is None and signed["result_fingerprint"] is None)
            else:
                _require(signed["claim_fingerprint"] == previous["claim_fingerprint"]
                         and wire._nonce(signed["body_fingerprint"]) and wire._nonce(signed["result_fingerprint"]))
            previous = signed
        self._original = previous

    def _timely(self, expires, *, issuing=False):
        offsets = self._offsets()
        wire._candidate_status_current_v1(expires)
        _status_window(expires, time_ns(), offsets, issuing=issuing)

    def recheck(self, step, guard):
        # Read potentially slow evidence before the last clock sample.
        timed = step.endswith(("_request", "_status")) or step in ("release", "body")
        offsets = self._offsets() if timed else None
        guard()
        wire._station_rehearsal_current_v1(self.settings)
        if step in ("challenge", "assertion", "prepared") and self.order == _PROOF:
            wire._station_prepare_hello_challenge_facts_v1(
                self.frames["challenge"], self.receiver, self.manifest, self.intent,
                self.scope.release, self.grant)
        if self.order not in (_PROOF, _AUDIT) and "offer" in self.frames:
            wire._current(self.offer["expires_ns"])
        if timed:
            _status_window(self.request["proof_expires_ns"], time_ns(), offsets, issuing=False)

    def accept(self, step, frame):
        if self.order == _PROOF:
            if step == "intent":
                _require(frame == self.intent)
            elif step == "challenge":
                wire._station_prepare_hello_challenge_facts_v1(
                    frame, self.receiver, self.manifest, self.intent, self.scope.release, self.grant)
            elif step == "assertion":
                wire._verify_station_prepare_hello_assertion_v1(
                    frame, self.frames["challenge"], json.loads(self.grant))
            else:
                wire._station_prepare_hello_result_facts_v1(
                    frame, self.receiver, self.frames["challenge"], self.frames["assertion"])
        elif step == "open":
            facts = wire._verified(frame, "station_rehearsal_open", self.source)
            wire._exact(facts, self.binding, ("role", "source_nonce"))
            _require(facts["role"] == ("audit" if self.order == _AUDIT else "exchange"))
            _require(wire._nonce(facts["source_nonce"]))
            self.source_nonce = facts["source_nonce"]
        elif step == "confirmation":
            facts = wire._station_confirmation_facts_v1(frame, self.source, self.settings, self.binding)
            wire._current(facts["expires_ns"])
            _require(facts["process"] == self.scope.owner_process)
            self.confirmation = facts
        elif step == "challenge":
            facts = wire._verified(frame, "station_rehearsal_challenge", self.receiver)
            wire._exact(facts, {**self.binding, "source_nonce": self.source_nonce,
                                "confirmation_fingerprint": wire.fingerprint_v1(self.frames["confirmation"])},
                        ("receiver_nonce",))
            _require(wire._nonce(facts["receiver_nonce"]))
            self.receiver_nonce = facts["receiver_nonce"]
        elif step == "offer":
            self.offer = self._offer(frame)
            _require(self.offer["receiver_nonce"] == self.receiver_nonce
                     and self.offer["execution_fingerprint"] == wire.fingerprint_v1(self.frames["confirmation"])
                     and self.offer["expires_ns"] <= self.confirmation["expires_ns"])
            self.dispatch = self.offer["dispatch"]
        elif step == "ready":
            wire._exact(wire._verified(frame, "synthetic_candidate_ready", self.receiver), self.offer)
        elif step.endswith("_request"):
            self._request(step.split("_")[0], frame)
        elif step.endswith("_status"):
            self._status(step.split("_")[0], frame)
        elif step == "release":
            wire._candidate_status_current_v1(self.request["proof_expires_ns"])
            wire._exact(wire._verified(frame, "synthetic_candidate_release", self.source),
                        wire._candidate_release_facts_v1(self.offer))
        elif step == "body":
            _require(frame == wire.SYNTHETIC_CANDIDATE_REQUEST_V1)
        elif step == "result":
            wire._exact(wire._verified(frame, "synthetic_candidate_result", self.receiver),
                        wire._candidate_result_facts_v1(wire._candidate_release_facts_v1(self.offer),
                                                        wire.SYNTHETIC_CANDIDATE_REPLY_V1))
        elif step == "response":
            _require(frame == wire.SYNTHETIC_CANDIDATE_REPLY_V1)
        else:
            _require(False)
        self.frames[step] = frame

    def _offer(self, frame):
        facts = wire._verified(frame, "synthetic_candidate_offer", self.source)
        wire._exact(facts, self.binding, ("receiver_nonce", "dispatch", "expires_ns",
                                          "endorsement_fingerprint", "execution_fingerprint"))
        _require(facts["endorsement_fingerprint"] == self.scope.settings
                 and all(wire._nonce(facts[k]) for k in ("dispatch", "receiver_nonce", "execution_fingerprint"))
                 and type(facts["expires_ns"]) is int and 0 < facts["expires_ns"] <= self.settings["expires_ns"])
        if self.order != _AUDIT:
            wire._current(facts["expires_ns"])
        return facts

    def _request(self, purpose, frame):
        req = wire._verified(frame, "synthetic_candidate_status_request", self.source)
        wire._exact(req, {}, ("purpose", "challenge", "proof_expires_ns", "offer"))
        _require(req["purpose"] == purpose and wire._nonce(req["challenge"])
                 and req["challenge"] not in self.challenges and type(req["offer"]) is str)
        self.challenges.add(req["challenge"])
        raw = bytes.fromhex(req["offer"])
        _require(raw.hex() == req["offer"])
        if purpose == "audit":
            _require(wire.fingerprint_v1(raw) == self._original["offer_fingerprint"])
        else:
            _require(raw == self.frames["offer"])
        self._timely(req["proof_expires_ns"], issuing=True)
        if purpose != "audit":
            _require(req["proof_expires_ns"] <= self.offer["expires_ns"])
        self.request = req

    def _status(self, purpose, frame):
        facts = wire._verified(frame, "synthetic_candidate_status", self.receiver)
        wire._exact(facts, {**self.offer, "purpose": purpose, "challenge": self.request["challenge"],
                            "proof_expires_ns": self.request["proof_expires_ns"],
                            "offer_fingerprint": wire.fingerprint_v1(bytes.fromhex(self.request["offer"])),
                            "input_fingerprint": wire.fingerprint_v1(wire.SYNTHETIC_CANDIDATE_REQUEST_V1)},
                    ("claim_fingerprint", "body_fingerprint", "result_fingerprint"))
        wire._candidate_status_current_v1(facts["proof_expires_ns"])
        _require(wire._nonce(facts["claim_fingerprint"]))
        if purpose == "audit":
            _require(all(facts[key] == self._original[key] for key in
                         ("claim_fingerprint", "body_fingerprint", "result_fingerprint")))
        else:
            _require(facts["claim_fingerprint"] == wire.fingerprint_v1(self.frames["ready"]))
        if purpose == "ready" or self.scope.operation is Operation.STOP_READBACK:
            _require(facts["body_fingerprint"] is None and facts["result_fingerprint"] is None)
        else:
            _require(wire._nonce(facts["body_fingerprint"]) and wire._nonce(facts["result_fingerprint"]))
            if purpose == "release":
                _require(facts["result_fingerprint"] == wire.fingerprint_v1(self.frames["result"]))


def _channel(tls, observation):
    source, source_port, service, service_port, interface = observation
    return Channel(tls.client.exporter, tls.client.peer_pin, tls.server.peer_pin, source_port,
                   service_port, interface, source, service)


def _packet(sender, receiver, data):
    _require(type(data) is bytes and 0 < len(data) <= wire.FRAME_LIMIT)
    block = len(data).to_bytes(2, "big") + data
    _require(sender.write(block) == len(block))
    size = int.from_bytes(receiver.read_exact(2), "big")
    _require(0 < size <= wire.FRAME_LIMIT)
    result = receiver.read_exact(size)
    _require(result == data and not receiver.input_available)
    return result


class OfflineStationConnection:
    """Bounded, one-use transport for the existing signed station streams.

    Both TLS endpoints are memory BIOs. Their protected readers are injected by
    the offline harness. Neither a named endpoint nor a callable handler can be
    supplied as a wire message. A clean transfer is not a custody receipt.
    """

    def __init__(self, tls, gate, origin, read_ingress, clock, manifest, intent, *,
                 source_endpoint, receiver_endpoint, read_offsets, grant=None, prior=None):
        self._lock = RLock()
        self._closed = False
        self._gate, self._tls = gate, tls
        self.observations = []
        try:
            _require(type(tls) is MemoryTLSPair and type(gate) is DedicatedGate
                     and type(origin) is OriginAdmission and tls.client.exporter == tls.server.exporter)
            self._origin, self._read_ingress, self._clock = origin, read_ingress, clock
            self._ingress = read_ingress()
            server = _channel(tls, receiver_endpoint)
            client = _channel(tls, source_endpoint)
            source = origin.window()
            _require(source.scope.role == tls.authenticated_role == self._ingress.scope.role
                     and source.application_key == tls.role_key == self._ingress.application_key)
            parsed = wire._station_rehearsal_manifest_v1(manifest)
            _require(parsed is not None and not set(tls.transport_keys).intersection(
                bytes.fromhex(parsed[0][field]) for field in ("source_key", "recipient_key")))
            challenge = _packet(tls.server, tls.client, gate.issue(server))
            signed = _packet(tls.client, tls.server, origin.sign(challenge, client))
            verified = verify_ingress(read_ingress, clock, challenge, server, signed)
            gate.admit(signed, server)
            self.scope = scope = gate.require_admitted()
            _require(verified == scope and scope.role == tls.authenticated_role
                     and self._ingress.scope == scope and self._ingress == read_ingress())
            self._proof = scope.operation is Operation.PROOF
            self._check()
            self._protocol = _Transcript(scope, manifest, intent, grant, read_offsets, prior)
            self._order = self._protocol.order
            self._last_send = max(i for i, step in enumerate(self._order) if step not in _RESPONSES)
            self._index = 0
        except BaseException:
            self.abort()
            raise

    def abort(self):
        with self._lock:
            if not self._closed:
                self._closed = True
                try:
                    self._gate.abort()
                finally:
                    self._tls.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.abort()

    def finish(self):
        """Verify closure before publishing any result or attempting another operation."""
        with self._lock:
            try:
                _require(not self._closed and self._index == len(self._order))
                self._check(relay=False)
                self._tls.close()
                self._gate.complete(verify_receipt=self._verify_receipt)
                self._closed = True
                return tuple(self.observations)
            except BaseException:
                self.abort()
                raise

    def _check(self, *, relay=True):
        _require(not self._closed and self._read_ingress() == self._ingress)
        self._gate.require_admitted(proof_relay=self._proof and relay)
        _require(self._origin.window().scope == self.scope)
        self._ingress._check(self._clock())

    def serve_preparation(self, directory, claims, check, incoming, outgoing):
        """The local gate returns normally and exhausts its output before final delivery."""
        try:
            _require(self._proof and self._index == 0)
            link = self
            protocol = self._protocol

            class Relay:
                inputs = 0
                result = None

                def readline(self, limit):
                    _require(self.inputs < 2 and limit == wire.FRAME_LIMIT + 1)
                    raw = incoming.readline(limit)
                    self.inputs += 1
                    if self.inputs == 2:
                        _require(incoming.read(1) == b"")
                    # _move requires authenticated client EOF before returning input 2.
                    return link._move(raw, response=False)

                def read(self, count):
                    _require(self.inputs == 2 and count == 1)
                    return b""

                def write(self, data):
                    _require(self.result is None)
                    if self.inputs == 1:
                        frame = link._move(bytes(data), response=True)
                        _require(outgoing.write(frame) == len(frame))
                        outgoing.flush()
                    else:
                        _require(self.inputs == 2 and 0 < len(data) <= wire.FRAME_LIMIT)
                        self.result = bytes(data)
                    return len(data)

                def flush(self):
                    pass

            relay = Relay()

            def protected():
                check()
                self._check()

            protected()
            wire._serve_station_prepare_hello_streams_v1(
                directory, self.scope.release, protocol.grant, claims, protected, relay, relay)
            protected()
            _require(relay.result is not None and relay.inputs == 2)
            frame = self._move(relay.result, response=True)
            _require(outgoing.write(frame) == len(frame))
            outgoing.flush()
        except BaseException:
            self.abort()
            raise

    def _verify_receipt(self, receipt):
        def protected():
            _require(self._read_ingress() == self._ingress and self._origin.window().scope == self.scope)
            self._ingress._check(self._clock())

        self._protocol.recheck(self._order[-1], protected)
        frames = self._protocol.frames
        if self._proof:
            evidence = wire.fingerprint_v1(frames["prepared"])
        elif self.scope.operation is Operation.EXCHANGE:
            evidence = ExchangeOriginals(frames["offer"], frames["ready_status"],
                                         frames.get("release_status")).reference()
        else:
            evidence = wire.fingerprint_v1(frames["audit_status"])
        counts = {item.phase: item.application_bytes for item in self.observations}
        return (receipt.evidence == evidence and receipt.dispatch == self._protocol.dispatch
                and receipt.release_frame_bytes == counts.get("release", 0)
                and receipt.body_bytes == counts.get("body", 0))

    def from_owner(self, data):
        return self._move(data, response=False, from_gate=False)

    def from_receiver(self, data):
        return self._move(data, response=True, from_gate=False)

    def _move(self, data, *, response, from_gate=True):
        # The owner calls from_owner under its existing per-write authorization
        # lock. No queued payload, reconnect or partial-write retry.
        with self._lock:
            try:
                _require(not self._closed and self._index < len(self._order))
                _require(self._proof == from_gate)
                step = self._order[self._index]
                _require(response == (step in _RESPONSES))
                _require(type(data) is bytes and 0 < len(data) <= wire.FRAME_LIMIT)
                binary = step in ("body", "response")
                if not binary:
                    _require(data.endswith(b"\n") and data.count(b"\n") == 1)
                self._check()
                self._protocol.accept(step, data if binary else data[:-1])
                left, right = self._tls.client, self._tls.server
                if response:
                    left, right = right, left
                _require(not right.input_available)
                before = left.application_written, left.transport_written
                success = False
                try:
                    self._protocol.recheck(step, self._check)
                    _require(left.write(data) == len(data))
                    received = right.read_exact(len(data)) if binary else right.read_line()
                    _require(received == data and not right.input_available)
                    if (self._index == self._last_send and self._order != _STOP) or self._index == len(self._order) - 1:
                        if self._order == _STOP:
                            self._tls.client.close_write()
                            self._tls.server.require_eof()
                        left.close_write()
                        right.require_eof()
                    self._protocol.recheck(step, self._check)
                    success = True
                finally:
                    self.observations.append(WriteObservation(
                        step, left.application_written - before[0], left.transport_written - before[1], success))
                self._index += 1
                return received
            except BaseException:
                self.abort()
                raise
