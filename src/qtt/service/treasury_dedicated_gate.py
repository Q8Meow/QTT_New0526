"""Dedicated Treasury admission and phase fencing outside the retained business wire.

The fixed adapters supply protected authority, native observations and verified
business receipts. No application message can install any of those adapters.
"""

from dataclasses import asdict, dataclass
from enum import Enum
import json
import re
from secrets import token_bytes
from threading import RLock

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


ADMISSION_LIMIT = 4095  # One LF is reserved for the outer frame.
WINDOW_NS = 60_000_000_000
WORKER_NS = 10_000_000_000
STATUS_NS = 1_900_000_000
_LOCAL_CLOCK_SKEW_NS = 250_000_000
_DOMAIN = b"QTT/L09/TREASURY/DEDICATED/ADMISSION/V1\0"
_SOURCE = "10.250.0.1"
_SERVICE = "10.250.0.2"
_STOP = "STOP_AFTER_READY"
_SUCCESS = "OBSERVE_SUCCESS"
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+{}-]{0,159}")
_DIGEST = re.compile(r"[0-9a-f]{64}")


class AdmissionDenied(RuntimeError):
    """The dedicated action cannot continue."""


class Operation(str, Enum):
    PROOF = "proof"
    EXCHANGE = "exchange"
    STOP_READBACK = "stop_readback"
    RESTART_AUDIT = "restart_audit"


class Outcome(str, Enum):
    PROOF_RETIRED = "proof_retired"
    STOPPED = "stopped"
    SUCCEEDED = "succeeded"
    READBACK_VERIFIED = "readback_verified"
    AUDIT_VERIFIED = "audit_verified"


_STATUS_OPERATIONS = (Operation.STOP_READBACK, Operation.RESTART_AUDIT)


def _require(condition, reason):
    if not condition:
        raise AdmissionDenied(reason)


def _token(value):
    return type(value) is str and len(value) <= 160 and _TOKEN.fullmatch(value) is not None


def _digest(value):
    return type(value) is str and len(value) == 64 and _DIGEST.fullmatch(value) is not None


def _bytes32(value):
    return type(value) is bytes and len(value) == 32


def _port(value):
    return type(value) is int and 0 < value <= 65535


@dataclass(frozen=True)
class Scope:
    operation: Operation
    intent: str
    assignment: str
    fixture: str
    settings: str
    source_intent: str
    receiver_intent: str
    release: str
    authorization: str
    source_station: str
    receiver_station: str
    source_boot: str
    receiver_boot: str
    generation: str
    owner_session: str
    owner_process: str
    dispatch: str | None = None
    prior_evidence: str | None = None

    @property
    def role(self):
        return "proof" if self.operation is Operation.PROOF else "serving"

    def _validate(self):
        _require(type(self.operation) is Operation and type(self.intent) is str and self.intent in (_STOP, _SUCCESS)
                 and all(_digest(value) for value in
                         (self.fixture, self.settings, self.source_intent, self.receiver_intent))
                 and all(_token(value) for value in (self.assignment, self.release, self.authorization,
                         self.source_station, self.receiver_station, self.source_boot, self.receiver_boot,
                         self.generation, self.owner_session, self.owner_process))
                 and self.source_station != self.receiver_station, "INVALID_SCOPE")
        if self.operation in _STATUS_OPERATIONS:
            expected_intent = _STOP if self.operation is Operation.STOP_READBACK else _SUCCESS
            _require(self.intent == expected_intent and _digest(self.dispatch) and _digest(self.prior_evidence),
                     "INVALID_STATUS_SCOPE")
        else:
            _require(self.dispatch is None and self.prior_evidence is None, "UNEXPECTED_STATUS_SCOPE")


@dataclass(frozen=True)
class Route:
    source_port: int | None
    service_port: int
    interface: str


@dataclass(frozen=True)
class Channel:
    """TLS and socket observations supplied by the fixed local transport adapter."""

    exporter: bytes
    service_pin: bytes
    role_pin: bytes
    source_port: int
    service_port: int
    interface: str
    source_ip: str = _SOURCE
    service_ip: str = _SERVICE


@dataclass(frozen=True)
class LocalPeer:
    """Local peer and accepting listener as observed in the receiver's identity view."""

    pid: int
    uid: int
    gid: int
    unit: str
    cgroup: str
    listener: str
    listener_unit: str
    listener_cgroup: str
    generation: str

    def _validate(self, generation):
        _require(all(type(value) is int and 0 < value < 2**32 for value in (self.pid, self.uid, self.gid))
                 and all(_token(value) for value in (self.unit, self.listener_unit, self.generation))
                 and all(type(value) is str and 0 < len(value) <= 160 and value.startswith("/")
                         and _TOKEN.fullmatch(value[1:]) is not None
                         and not any(part in ("", ".", "..") for part in value[1:].split("/"))
                         for value in (self.cgroup, self.listener, self.listener_cgroup))
                 and self.generation == generation and self.unit != self.listener_unit
                 and self.cgroup != self.listener_cgroup, "NATIVE_PEER_INVALID")


@dataclass(frozen=True)
class Window:
    scope: Scope
    route: Route
    service_pin: bytes
    role_pin: bytes
    application_key: bytes
    opened_wall_ns: int
    opened_mono_ns: int
    wall_deadline_ns: int
    mono_deadline_ns: int
    peer: LocalPeer | None = None
    proof_relay: LocalPeer | None = None
    handoff_wall_ns: int | None = None
    handoff_mono_ns: int | None = None
    clock_skew_ns: int = _LOCAL_CLOCK_SKEW_NS

    def _check(self, now):
        _require(type(self.scope) is Scope and type(self.route) is Route
                 and _port(self.route.service_port) and self.route.service_port != 22
                 and (self.route.source_port is None or _port(self.route.source_port))
                 and _token(self.route.interface) and all(_bytes32(value) for value in
                         (self.service_pin, self.role_pin, self.application_key))
                 and type(self.clock_skew_ns) is int and 0 <= self.clock_skew_ns <= _LOCAL_CLOCK_SKEW_NS
                 and self.service_pin != self.role_pin, "INVALID_PROTECTED_WINDOW")
        self.scope._validate()
        for start, current, end in zip((self.opened_wall_ns, self.opened_mono_ns), now,
                                       (self.wall_deadline_ns, self.mono_deadline_ns), strict=True):
            _require(type(start) is int and type(end) is int and 0 < start <= current < end <= start + WINDOW_NS,
                     "WINDOW_CLOSED")
        wall_elapsed = now[0] - self.opened_wall_ns
        mono_elapsed = now[1] - self.opened_mono_ns
        budget = STATUS_NS if self.scope.operation in _STATUS_OPERATIONS else WORKER_NS
        _require(max(wall_elapsed, mono_elapsed) < budget, "LOCAL_WORKER_DEADLINE")
        _require(abs(wall_elapsed - mono_elapsed) <= self.clock_skew_ns, "LOCAL_CLOCK_DISCONTINUITY")
        if self.scope.operation is Operation.EXCHANGE:
            _require(type(self.handoff_wall_ns) is int and type(self.handoff_mono_ns) is int
                     and self.opened_wall_ns < self.handoff_wall_ns <= self.wall_deadline_ns
                     and self.opened_mono_ns < self.handoff_mono_ns <= self.mono_deadline_ns,
                     "HANDOFF_DEADLINE_INVALID")
        else:
            _require(self.handoff_wall_ns is None and self.handoff_mono_ns is None, "UNEXPECTED_HANDOFF_DEADLINE")


def _sample(clock):
    result = clock()
    _require(type(result) is tuple and len(result) == 2
             and all(type(value) is int and value > 0 for value in result), "CLOCK_UNAVAILABLE")
    return result


def _forward(before, after):
    _require(before is None or all(start <= current for start, current in zip(before, after, strict=True)),
             "LOCAL_CLOCK_ROLLBACK")


def _current(read_window, clock):
    before = clock()
    window = read_window()
    _require(type(window) is Window, "NO_PROTECTED_AUTHORITY")
    now = clock()
    _forward(before, now)
    window._check(now)
    return window


def _binding(window, challenge, channel):
    _require(_bytes32(challenge) and type(channel) is Channel and _bytes32(channel.exporter)
             and _bytes32(channel.service_pin) and channel.service_pin == window.service_pin
             and _bytes32(channel.role_pin) and channel.role_pin == window.role_pin
             and type(channel.source_ip) is str and channel.source_ip == _SOURCE
             and type(channel.service_ip) is str and channel.service_ip == _SERVICE and _port(channel.source_port)
             and (window.route.source_port is None or channel.source_port == window.route.source_port)
             and _port(channel.service_port) and channel.service_port == window.route.service_port
             and type(channel.interface) is str and channel.interface == window.route.interface,
             "CHANNEL_BINDING_MISMATCH")
    return {
        "scope": {**asdict(window.scope), "role": window.scope.role},
        "challenge": challenge.hex(), "exporter": channel.exporter.hex(),
        "source": [_SOURCE, channel.source_port], "service": [_SERVICE, channel.service_port],
        "service_pin": channel.service_pin.hex(), "role_pin": channel.role_pin.hex(),
    }


def _canonical(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _verify(window, challenge, channel, envelope):
    expected = _binding(window, challenge, channel)
    _require(type(envelope) is bytes and 0 < len(envelope) <= ADMISSION_LIMIT, "ADMISSION_SIZE_INVALID")
    try:
        received = json.loads(envelope)
        _require(type(received) is dict and received.keys() == {"binding", "signature"}
                 and type(received["signature"]) is str and len(received["signature"]) == 128,
                 "ADMISSION_RECORD_INVALID")
        signature = bytes.fromhex(received["signature"])
        # Compare the complete expected serialization. This also rejects duplicate
        # keys, unknown fields, numeric aliases and alternate representations.
        _require(_canonical({"binding": expected, "signature": signature.hex()}) == envelope,
                 "ADMISSION_BINDING_MISMATCH")
        Ed25519PublicKey.from_public_bytes(window.application_key).verify(signature, _DOMAIN + _canonical(expected))
    except (InvalidSignature, ValueError, OverflowError, RecursionError):
        raise AdmissionDenied("ADMISSION_SIGNATURE_INVALID") from None
    return window.scope


class OriginAdmission:
    """The protected origin exposes only a single exact-scope admission signature."""

    def __init__(self, read_window, signing_key, clock):
        self._read_window = read_window
        self._signing_key = signing_key
        self._clock = clock
        self._lock = RLock()
        self._used = False
        self._window = None
        self._last_time = None
        self._closed = False

    def _now(self):
        now = _sample(self._clock)
        _forward(self._last_time, now)
        self._last_time = now
        return now

    def window(self):
        """Read current origin authority and fence it to the signed window."""
        with self._lock:
            try:
                _require(not self._closed, "ORIGIN_ADMISSION_CLOSED")
                window = _current(self._read_window, self._now)
                _require(self._window is None or window == self._window, "ORIGIN_AUTHORITY_CHANGED")
                self._window = window
                return window
            except Exception:
                self._closed = True
                raise

    def sign(self, challenge, channel):
        with self._lock:
            _require(not self._used and not self._closed, "ORIGIN_ADMISSION_ALREADY_USED")
            self._used = True
            try:
                window = self.window()
                _require(isinstance(self._signing_key, Ed25519PrivateKey)
                         and self._signing_key.public_key().public_bytes_raw() == window.application_key,
                         "ORIGIN_KEY_MISMATCH")
                binding = _binding(window, challenge, channel)
                envelope = _canonical({"binding": binding,
                                       "signature": self._signing_key.sign(_DOMAIN + _canonical(binding)).hex()})
                _require(len(envelope) <= ADMISSION_LIMIT, "ADMISSION_SIZE_INVALID")
                self.window()
            except Exception:
                self._closed = True
                raise
            return envelope


def verify_ingress(read_window, clock, challenge, channel, envelope):
    """Verify admission against what ingress observed, before any local dispatch."""
    before = _sample(clock)
    window = _current(read_window, lambda: _sample(clock))
    scope = _verify(window, challenge, channel, envelope)
    _require(_current(read_window, lambda: _sample(clock)) == window, "INGRESS_AUTHORITY_CHANGED")
    now = _sample(clock)
    _forward(before, now)
    window._check(now)
    return scope


@dataclass(frozen=True)
class PhaseReceipt:
    """References from the fixed verifier of signed originals and actual closure."""

    scope: Scope
    outcome: Outcome
    dispatch: str | None
    evidence: str
    closure: str
    source_ledger: str
    receiver_ledger: str
    release_frame_bytes: int = 0
    body_bytes: int = 0


def _assignment_scope(scope):
    return (scope.intent, scope.assignment, scope.fixture, scope.settings, scope.source_intent,
            scope.receiver_intent, scope.release, scope.source_station, scope.receiver_station,
            scope.source_boot, scope.receiver_boot, scope.owner_session)


class ServiceSequence:
    """One in-memory qualification sequence. Construction starts closed.

    The fixed receipt loader verifies the original business signatures, durable
    state and clean local or authenticated transport closure. This object grants
    no startup, custody or recovery authority, including after an ambiguous exit.
    """

    def __init__(self, read_receipt, clock):
        self._read_receipt = read_receipt
        self._clock = clock
        self._lock = RLock()
        self._active = None
        self._previous = None
        self._handoff = None
        self._proof_credentials = None
        self._serving_credentials = None
        self._endpoint = None
        self._stop_dispatch = None
        self._spent_generations = set()
        self._closed = False

    def _claim(self, gate, window):
        with self._lock:
            _require(not self._closed and self._active is None, "SEQUENCE_CLOSED_OR_BUSY")
            scope, previous = window.scope, self._previous
            if previous is None:
                _require(scope.operation is Operation.PROOF and scope.intent == _STOP, "STOP_PROOF_REQUIRED")
            elif previous.outcome is Outcome.PROOF_RETIRED:
                _require(scope.operation is Operation.EXCHANGE and _assignment_scope(scope) ==
                         _assignment_scope(previous.scope) and scope.authorization != previous.scope.authorization,
                         "MATCHING_EXCHANGE_REQUIRED")
            elif scope.operation in _STATUS_OPERATIONS:
                self._check_status(window, previous)
            else:
                self._check_fresh_success(scope, previous)
            if scope.operation not in _STATUS_OPERATIONS:
                _require(scope.generation not in self._spent_generations, "SERVICE_GENERATION_SPENT")
            credentials = (window.role_pin, window.application_key)
            endpoint = (window.service_pin, window.route.service_port, window.route.interface)
            current, other = (self._proof_credentials, self._serving_credentials) if scope.role == "proof" else (
                self._serving_credentials, self._proof_credentials)
            _require((current is None or current == credentials)
                     and (other is None or all(a != b for a, b in zip(credentials, other, strict=True))),
                     "ROLE_CREDENTIAL_MISMATCH")
            _require(self._endpoint is None or self._endpoint == endpoint, "SEQUENCE_ENDPOINT_CHANGED")
            if scope.role == "proof":
                self._proof_credentials = credentials
            else:
                self._serving_credentials = credentials
            self._endpoint = endpoint
            self._active = gate

    def _check_status(self, window, previous):
        scope = window.scope
        _require(_assignment_scope(scope) == _assignment_scope(previous.scope)
                 and scope.dispatch == previous.dispatch and scope.prior_evidence == previous.evidence
                 and scope.generation == previous.scope.generation, "STATUS_HANDOFF_MISMATCH")
        if scope.operation is Operation.STOP_READBACK:
            _require(previous.outcome is Outcome.STOPPED and scope.authorization == previous.scope.authorization
                     and scope.owner_process == previous.scope.owner_process, "CONTROLLED_STOP_REQUIRED")
        else:
            _require(previous.outcome is Outcome.SUCCEEDED and scope.authorization != previous.scope.authorization
                     and scope.owner_process != previous.scope.owner_process, "FRESH_AUDIT_PROCESS_REQUIRED")
        _require(self._handoff is not None and window.wall_deadline_ns <= self._handoff[0]
                 and window.mono_deadline_ns <= self._handoff[1], "HANDOFF_DEADLINE_EXTENDED")

    def _check_fresh_success(self, scope, previous):
        old = previous.scope
        _require(previous.outcome in (Outcome.STOPPED, Outcome.READBACK_VERIFIED) and scope.operation is Operation.PROOF
                 and scope.intent == _SUCCESS and scope.assignment != old.assignment and scope.fixture != old.fixture
                 and scope.settings != old.settings and scope.source_intent != old.source_intent
                 and scope.receiver_intent != old.receiver_intent and scope.authorization != old.authorization
                 and (scope.release, scope.source_station, scope.receiver_station, scope.source_boot,
                      scope.receiver_boot) == (old.release, old.source_station, old.receiver_station,
                                               old.source_boot, old.receiver_boot), "FRESH_SUCCESS_PROOF_REQUIRED")

    def _finish(self, gate, window, verify_receipt):
        with self._lock:
            _require(not self._closed and self._active is gate, "SEQUENCE_NOT_ACTIVE")
            scope = window.scope
            receipt = self._read_receipt(scope)
            _require(type(receipt) is PhaseReceipt and receipt.scope == scope and type(receipt.outcome) is Outcome
                     and all(_digest(value) for value in (receipt.evidence, receipt.closure, receipt.source_ledger,
                                                         receipt.receiver_ledger))
                     and all(type(value) is int and value >= 0
                             for value in (receipt.release_frame_bytes, receipt.body_bytes)), "RECEIPT_UNVERIFIED")
            expected = {Operation.PROOF: Outcome.PROOF_RETIRED,
                        Operation.EXCHANGE: Outcome.STOPPED if scope.intent == _STOP else Outcome.SUCCEEDED,
                        Operation.STOP_READBACK: Outcome.READBACK_VERIFIED,
                        Operation.RESTART_AUDIT: Outcome.AUDIT_VERIFIED}[scope.operation]
            _require(receipt.outcome is expected and
                     ((receipt.dispatch is None) if scope.operation is Operation.PROOF else _digest(receipt.dispatch)),
                     "TERMINAL_BOUNDARY_MISMATCH")
            if expected is Outcome.SUCCEEDED:
                _require(receipt.release_frame_bytes > 0 and receipt.body_bytes > 0
                         and receipt.dispatch != self._stop_dispatch, "SUCCESS_WRITES_UNVERIFIED")
            else:
                _require(receipt.release_frame_bytes == receipt.body_bytes == 0, "UNEXPECTED_RELEASE_WRITES")
            if scope.operation in _STATUS_OPERATIONS:
                previous = self._previous
                _require(receipt.dispatch == previous.dispatch and receipt.evidence != previous.evidence
                         and receipt.closure != previous.closure and receipt.source_ledger == previous.source_ledger
                         and receipt.receiver_ledger == previous.receiver_ledger, "STATUS_READBACK_CHANGED")
            if verify_receipt is not None:
                _require(verify_receipt(receipt) is True, "RECEIPT_CROSSCHECK_FAILED")
            gate._current()
            gate._peer(window)
            gate._current()
            window._check(_sample(self._clock))
            _require(not self._closed and self._active is gate, "SEQUENCE_NOT_ACTIVE")
            self._handoff = (window.handoff_wall_ns, window.handoff_mono_ns) if scope.operation is Operation.EXCHANGE else None
            if expected is Outcome.STOPPED:
                self._stop_dispatch = receipt.dispatch
            self._spent_generations.add(scope.generation)
            self._previous = receipt
            self._active = None
            self._closed = expected is Outcome.AUDIT_VERIFIED
            return receipt

    def _abort(self, gate):
        with self._lock:
            if self._active is gate:
                self._active = None
                self._closed = True


class DedicatedGate:
    """One fresh local challenge and one admitted channel per gate instance."""

    def __init__(self, read_window, read_peer, clock, sequence, *, read_proof_relay=None):
        self._read_window = read_window
        self._read_peer = read_peer
        self._read_proof_relay = read_proof_relay
        self._clock = clock
        self._sequence = sequence
        self._lock = RLock()
        self._window = None
        self._channel = None
        self._challenge = None
        self._last_time = None
        self._admitted = False
        self._proof_relay_verified = False
        self._closed = False

    @property
    def scope(self):
        with self._lock:
            return self._window.scope if self._admitted and not self._closed else None

    def _peer(self, window, *, proof_relay=False):
        expected, read = ((window.proof_relay, self._read_proof_relay) if proof_relay
                          else (window.peer, self._read_peer))
        actual = read() if callable(read) else None
        _require(type(expected) is LocalPeer and type(actual) is LocalPeer, "NATIVE_PEER_UNAVAILABLE")
        expected._validate(window.scope.generation)
        actual._validate(window.scope.generation)
        _require(actual == expected, "NATIVE_PEER_CHANGED")
        if proof_relay:
            _require(type(window.peer) is LocalPeer and actual.uid != window.peer.uid and actual.gid != window.peer.gid
                     and actual.pid != window.peer.pid and actual.cgroup != window.peer.cgroup,
                     "PROOF_RELAY_NOT_ISOLATED")

    def _current(self):
        window = _current(self._read_window, self._now)
        _require(window == self._window, "LOCAL_AUTHORITY_CHANGED")
        return window

    def _now(self):
        now = _sample(self._clock)
        _forward(self._last_time, now)
        self._last_time = now
        return now

    def issue(self, channel):
        with self._lock:
            try:
                _require(not self._closed and self._window is None and type(self._sequence) is ServiceSequence,
                         "ADMISSION_ALREADY_STARTED")
                window = _current(self._read_window, self._now)
                self._peer(window)
                challenge = token_bytes(32)
                _binding(window, challenge, channel)
                _require(_current(self._read_window, self._now) == window, "LOCAL_AUTHORITY_CHANGED")
                self._sequence._claim(self, window)
                self._window, self._channel, self._challenge = window, channel, challenge
                self._current()
                return challenge
            except Exception:
                self.abort()
                raise

    def admit(self, envelope, channel):
        with self._lock:
            try:
                _require(not self._closed and self._challenge is not None
                         and type(channel) is Channel and channel == self._channel,
                         "CHALLENGE_UNAVAILABLE")
                challenge, self._challenge = self._challenge, None
                window = self._current()
                self._peer(window)
                scope = _verify(window, challenge, channel, envelope)
                self._current()
                self._admitted = True
                return scope
            except Exception:
                self.abort()
                raise

    def require_admitted(self, operation=None, *, proof_relay=False):
        with self._lock:
            try:
                _require(not self._closed and self._admitted, "LOCAL_ADMISSION_REQUIRED")
                window = self._current()
                _require(operation is None or operation is window.scope.operation, "WRONG_ADMITTED_OPERATION")
                _require(not proof_relay or window.scope.operation is Operation.PROOF, "UNEXPECTED_PROOF_RELAY")
                self._peer(window)
                if proof_relay:
                    self._peer(window, proof_relay=True)
                    self._proof_relay_verified = True
                self._current()
                return window.scope
            except Exception:
                self.abort()
                raise

    def complete(self, *, verify_receipt=None):
        with self._lock:
            try:
                _require(not self._closed and self._admitted, "LOCAL_ADMISSION_REQUIRED")
                _require(self._window.scope.operation is not Operation.PROOF or self._proof_relay_verified,
                         "PROOF_RELAY_UNVERIFIED")
                self._closed = True
                return self._sequence._finish(self, self._current(), verify_receipt)
            except Exception:
                self.abort()
                raise

    def abort(self):
        with self._lock:
            self._closed = True
            self._challenge = None
            self._channel = None
            self._admitted = False
            if type(self._sequence) is ServiceSequence:
                self._sequence._abort(self)
