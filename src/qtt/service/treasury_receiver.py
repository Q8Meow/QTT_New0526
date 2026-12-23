"""One-case Treasury stdio transport. The receiver has no model entry point."""

from __future__ import annotations

from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import timedelta
from hashlib import blake2b, sha256
import json
import os
from pathlib import Path
from queue import Empty, Queue
import secrets
import sqlite3
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory, gettempdir
import threading
import time
from types import MappingProxyType, SimpleNamespace
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

if TYPE_CHECKING:
    from ..stage1_prediction_markets.qku_computation_control_plane.llm_gateway import TreasuryOfflineProofClaimV1


ASSIGNMENT = "QTT::L09::TREASURY_91282CMX6::PUBLIC_CALIBRATION_01"
CASE = "91282CMX6"
CANDIDATE = "Nemotron-3.5-Bolt-E4B-Q4_K_M: f42033d1f1cbbb6c01610ee05d33644e7a611f49"
RECIPIENT = "QTT::L09::HOST_NEARLINE_01::BOTTOMA::TREASURY_RECEIVER_01"
PROFILE = "AGENT_NL_02/S2_CLUSTER_FAST_REASONING_RESIDENT/HOST_NEARLINE_01"
MODE = "SUPPLIED_RESPONSE_ONLY"
SYNTHETIC_SYSTEM = "Check the label in this stand-alone synthetic evidence sample."
SYNTHETIC_USER = '{"document":"SYNTHETIC-L09-RECEIVER-TEST-ONLY","response_contract":"Return abstention."}'
SYNTHETIC_REQUEST = (f"<bos><|turn>system\n{SYNTHETIC_SYSTEM}<turn|>\n"
                     f"<|turn>user\n{SYNTHETIC_USER}<turn|>\n<|turn>model\n").encode("utf-8")
SYNTHETIC_REPLY = b'{"disposition":"ABSTAIN","claims":[],"abstention_code":"TASK_OUTSIDE_SCOPE"}'
FRAME_LIMIT = 4096
PAYLOAD_LIMIT = 32_768
REPLY_LIMIT = 512
_WINDOW_NS = 60_000_000_000
_SCOPE = {"assignment": "QTT::L09::CROSS_PROCESS_SELF_TEST_01", "fixture": "SYNTHETIC_V1",
          "recipient": RECIPIENT, "mode": MODE}
_PUBLIC_SCOPE = {"assignment": ASSIGNMENT, "case": CASE, "candidate": CANDIDATE,
                 "recipient": RECIPIENT, "profile": PROFILE, "mode": "PUBLIC_RECEIVER_PREFLIGHT_ONLY"}
_LEDGER_SCHEMA = (
    "CREATE TABLE receipt (purpose TEXT PRIMARY KEY, signed_text BLOB NOT NULL) WITHOUT ROWID"
)


class TreasuryTransportError(ValueError):
    """One bounded attempt stopped. A consumed attempt is never retried."""


def _require(condition, reason):
    if not condition:
        raise TreasuryTransportError(reason)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def fingerprint_v1(payload: bytes) -> str:
    return blake2b(payload, digest_size=32).hexdigest()


def _signature_input(kind, facts):
    return b"QTT/L09/TREASURY/STDIO/V1\0" + kind.encode("ascii") + b"\0" + _canonical(facts)


def _signed(kind, facts, key):
    return _canonical({"kind": kind, "facts": facts, "signature": key.sign(_signature_input(kind, facts)).hex()})


def _verified(data, kind, key):
    try:
        record = json.loads(data)
        _require(_canonical(record) == data and type(record) is dict
                 and set(record) == {"kind", "facts", "signature"} and record["kind"] == kind
                 and type(record["facts"]) is dict and type(record["signature"]) is str
                 and len(record["signature"]) == 128, "INVALID_SIGNED_FRAME")
        facts = record["facts"]
        key.verify(bytes.fromhex(record["signature"]), _signature_input(kind, facts))
        return facts
    except (InvalidSignature, ValueError, TypeError, OverflowError, RecursionError):
        raise TreasuryTransportError("INVALID_SIGNED_FRAME") from None


def _exact(facts, expected, extra=()):
    _require(set(facts) == set(expected).union(extra)
             and all(type(facts[k]) is type(v) and facts[k] == v for k, v in expected.items()), "WRONG_BINDING")


def _nonce(value):
    return type(value) is str and len(value) == 64 and all(char in "0123456789abcdef" for char in value)


def _current(expires_ns):
    now = time.time_ns()
    _require(type(expires_ns) is int and now < expires_ns <= now + _WINDOW_NS, "WINDOW_CLOSED")


def _read_line(stream):
    frame = stream.readline(FRAME_LIMIT + 1)
    _require(1 < len(frame) <= FRAME_LIMIT and frame[-1:] == b"\n", "TRUNCATED_OR_OVERSIZE_FRAME")
    return frame[:-1]


def _write_line(stream, frame):
    _require(len(frame) < FRAME_LIMIT and b"\n" not in frame, "OVERSIZE_FRAME")
    _write(stream, frame + b"\n")


def _write(stream, data):
    pending = memoryview(data)
    while pending:
        written = stream.write(pending)
        _require(type(written) is int and 0 < written <= len(pending), "PARTIAL_WRITE")
        pending = pending[written:]
    stream.flush()


def _read_exact(stream, size):
    content = bytearray()
    while len(content) < size:
        block = stream.read(size - len(content))
        _require(bool(block), "TRUNCATED_CONTENT")
        content.extend(block)
    return bytes(content)


def _ledger_path(path):
    path = Path(path)
    _require(path.is_absolute() and path.resolve(strict=True) == path, "RECEIPT_PATH_CHANGED")
    directory, member = path.parent.stat(), path.stat()
    _require(stat.S_ISDIR(directory.st_mode) and stat.S_ISREG(member.st_mode)
             and member.st_nlink == 1, "RECEIPT_STORAGE_NOT_PRIVATE")
    if os.name == "posix":
        _require(directory.st_uid == member.st_uid == os.geteuid()
                 and not (directory.st_mode | member.st_mode) & 0o077, "RECEIPT_STORAGE_NOT_PRIVATE")
    return path


def _record(path, purpose, wire):
    # The one-case enrollment pins the ledger location. No new ledger is opened on a retry.
    database = sqlite3.connect(_ledger_path(path).as_uri() + "?mode=rw", uri=True, timeout=1.0)
    try:
        database.execute("PRAGMA synchronous=FULL")
        database.execute("BEGIN IMMEDIATE")
        database.execute("INSERT INTO receipt(purpose, signed_text) VALUES (?, ?)", (purpose, wire))
        database.commit()
        _require(database.execute("SELECT signed_text FROM receipt WHERE purpose = ?", (purpose,)).fetchone()
                 == (wire,), "RECEIPT_READBACK_FAILED")
    except sqlite3.Error:
        raise TreasuryTransportError("RECEIPT_ALREADY_EXISTS_OR_UNAVAILABLE") from None
    finally:
        database.close()


def _read_record(path, purpose):
    database = sqlite3.connect(_ledger_path(path).as_uri() + "?mode=ro", uri=True, timeout=1.0)
    try:
        found = database.execute("SELECT signed_text FROM receipt WHERE purpose = ?", (purpose,)).fetchone()
        return None if found is None else found[0]
    finally:
        database.close()


@dataclass(frozen=True, slots=True)
class _Peer:
    signing_key: Ed25519PrivateKey
    peer_key: Ed25519PublicKey
    ledger: Path

    def __post_init__(self):
        _require(isinstance(self.signing_key, Ed25519PrivateKey) and isinstance(self.peer_key, Ed25519PublicKey)
                 and self.signing_key.public_key().public_bytes_raw() != self.peer_key.public_bytes_raw(),
                 "INDEPENDENT_PEER_KEYS_REQUIRED")
        _ledger_path(self.ledger)


def _receive_v1(peer: _Peer, supplied_reply: bytes, incoming, outgoing, *, scope=_SCOPE):
    """Reserve durably before reading one body; emit no caller-selected work."""
    _require(type(peer) is _Peer and type(supplied_reply) is bytes
             and supplied_reply == SYNTHETIC_REPLY, "INERT_RECEIVER_REQUIRED")
    nonce = secrets.token_hex(32)
    _require(scope == _SCOPE or scope == _PUBLIC_SCOPE, "UNKNOWN_RECEIVER_SCOPE")
    scope = {**scope, "receiver_nonce": nonce}
    _write_line(outgoing, _signed("challenge", scope, peer.signing_key))
    offer = _verified(_read_line(incoming), "offer", peer.peer_key)
    _exact(offer, scope, ("dispatch", "expires_ns"))
    _require(_nonce(offer["dispatch"]), "INVALID_DISPATCH")
    _current(offer["expires_ns"])
    ready = _signed("ready", offer, peer.signing_key)
    _record(peer.ledger, "receiver_claim", ready)
    _current(offer["expires_ns"])
    _write_line(outgoing, ready)
    release = _verified(_read_line(incoming), "release", peer.peer_key)
    _exact(release, offer, ("length", "content_fingerprint", "native_tokens"))
    _require(type(release["length"]) is int and 0 < release["length"] <= PAYLOAD_LIMIT
             and _nonce(release["content_fingerprint"])
             and (release["native_tokens"] is None or type(release["native_tokens"]) is int
                  and 0 < release["native_tokens"] <= 2048), "INVALID_CONTENT_ENVELOPE")
    if scope["mode"] != MODE:
        _require(release["native_tokens"] is not None, "PUBLIC_TOKEN_COUNT_REQUIRED")
    _current(offer["expires_ns"])
    payload = _read_exact(incoming, release["length"])
    _require(fingerprint_v1(payload) == release["content_fingerprint"], "CONTENT_MISMATCH")
    if scope["mode"] == MODE:
        _require(payload == SYNTHETIC_REQUEST, "SYNTHETIC_CONTENT_REQUIRED")
    _current(offer["expires_ns"])
    result = _signed("inert_reply", {**release, "reply": supplied_reply.hex()}, peer.signing_key)
    _record(peer.ledger, "receiver_result", result)
    _current(offer["expires_ns"])
    _write_line(outgoing, result)


class _Channel:
    def __init__(self, process, deadline_ns):
        self.process = process
        self.deadline_ns = deadline_ns
        self.frames = Queue(maxsize=4)
        # A bounded reader hangs at most until close/kill if a peer stops mid-frame.
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for _ in range(3):
                self.frames.put_nowait(_read_line(self.process.stdout))
        except (TreasuryTransportError, OSError):
            self.frames.put_nowait(None)

    def read(self):
        remaining = (self.deadline_ns - time.monotonic_ns()) / 1_000_000_000
        _require(remaining > 0, "TRANSPORT_TIMEOUT")
        try:
            data = self.frames.get(timeout=remaining)
        except Empty:
            raise TreasuryTransportError("TRANSPORT_TIMEOUT") from None
        _require(data is not None, "CHANNEL_CLOSED")
        return data

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=2)
        self.process.stdin.close()
        self.process.stdout.close()

    def send(self, data, expires_ns):
        completed = Queue(maxsize=1)

        def write():
            try:
                _require(time.monotonic_ns() < self.deadline_ns, "TRANSPORT_TIMEOUT")
                _current(expires_ns)
                _write(self.process.stdin, data)
            except (TreasuryTransportError, OSError) as exc:
                completed.put_nowait(exc)
            else:
                completed.put_nowait(None)

        remaining = min(self.deadline_ns - time.monotonic_ns(), expires_ns - time.time_ns()) / 1_000_000_000
        _require(remaining > 0, "TRANSPORT_TIMEOUT")
        writer = threading.Thread(target=write, daemon=True)
        writer.start()
        try:
            failure = completed.get(timeout=remaining)
        except Empty:
            # Uncertain delivery stays consumed. Kill the transport before the
            # caller releases its exclusion against revocation.
            self.process.kill()
            self.process.wait(timeout=2)
            writer.join(timeout=2)
            raise TreasuryTransportError("TRANSPORT_TIMEOUT") from None
        if failure is not None:
            raise TreasuryTransportError("TRANSPORT_WRITE_FAILED") from None


def _begin(peer, process, expires_ns, deadline_ns):
    channel = _Channel(process, deadline_ns)
    try:
        return channel, _begin_exchange(peer, channel, expires_ns)
    except BaseException:
        channel.close()
        raise


def _begin_exchange(peer, channel, expires_ns, scope=_SCOPE):
    challenge = _verified(channel.read(), "challenge", peer.peer_key)
    _exact(challenge, scope, ("receiver_nonce",))
    _require(_nonce(challenge["receiver_nonce"]), "INVALID_CHALLENGE")
    _current(expires_ns)
    offer = {**challenge, "dispatch": secrets.token_hex(32), "expires_ns": expires_ns}
    wire = _signed("offer", offer, peer.signing_key)
    _record(peer.ledger, "source_claim", wire)
    _current(expires_ns)
    _write_line(channel.process.stdin, wire)
    _exact(_verified(channel.read(), "ready", peer.peer_key), offer)
    _current(expires_ns)
    return offer


def _release(peer, channel, offer, payload, native_tokens):
    # Caller holds the original source authority and store locks at this write.
    _require(type(payload) is bytes and 0 < len(payload) <= PAYLOAD_LIMIT, "INVALID_PAYLOAD_LENGTH")
    _current(offer["expires_ns"])
    _require(time.monotonic_ns() < channel.deadline_ns, "TRANSPORT_TIMEOUT")
    release = {**offer, "length": len(payload), "content_fingerprint": fingerprint_v1(payload),
               "native_tokens": native_tokens}
    frame = _signed("release", release, peer.signing_key)
    _require(len(frame) < FRAME_LIMIT, "OVERSIZE_FRAME")
    channel.send(frame + b"\n" + payload, offer["expires_ns"])
    return release


def _read_reply(peer, channel, release):
    wire = channel.read()
    result = _verified(wire, "inert_reply", peer.peer_key)
    _exact(result, release, ("reply",))
    encoded = result["reply"]
    _require(type(encoded) is str and 0 < len(encoded) <= 2 * REPLY_LIMIT and len(encoded) % 2 == 0
             and all(char in "0123456789abcdef" for char in encoded), "INVALID_INERT_REPLY")
    _current(release["expires_ns"])
    _record(peer.ledger, "source_result", wire)
    return bytes.fromhex(encoded)


def _spawn(argv):
    return subprocess.Popen(tuple(argv), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, bufsize=0, shell=False)


class _SyntheticSourceGateV1:
    """Serialize a signed, revocable synthetic grant against actual pipe delivery."""

    def __init__(self, peer: _Peer, owner_key: Ed25519PublicKey, reviewer_key: Ed25519PublicKey,
                 permission: bytes, independent_readback: bytes, input_verifier=None):
        keys = (owner_key, reviewer_key, peer.signing_key.public_key(), peer.peer_key)
        _require(len({key.public_bytes_raw() for key in keys}) == len(keys),
                 "DISTINCT_QUALIFICATION_IDENTITIES_REQUIRED")
        self._peer = peer
        self._owner_key = owner_key
        self._reviewer_key = reviewer_key
        self._permission = permission
        self._readback = independent_readback
        self._input_verifier = input_verifier
        self._lock = threading.RLock()
        self._stopped = False

    def _current(self):
        _require(not self._stopped, "QUALIFICATION_GRANT_REVOKED")
        scope = {**_SCOPE, "qualification": "SYNTHETIC_ONLY",
                 "synthetic_fingerprint": fingerprint_v1(SYNTHETIC_REQUEST)}
        approval = _verified(self._permission, "synthetic_permission", self._owner_key)
        independent = _verified(self._readback, "synthetic_readback", self._reviewer_key)
        _exact(approval, scope, ("expires_ns", "approval_nonce"))
        _require(_nonce(approval["approval_nonce"]), "INVALID_QUALIFICATION_GRANT")
        _exact(independent, approval)
        _current(approval["expires_ns"])
        return approval

    def withdraw(self, notice: bytes):
        with self._lock:
            approval = self._current()
            _exact(_verified(notice, "synthetic_withdrawal", self._owner_key), approval)
            self._stopped = True

    def _open(self, argv, deadline_ns):
        with self._lock:
            approval = self._current()
        return _begin(self._peer, _spawn(argv), approval["expires_ns"], deadline_ns)

    def _offer(self, channel):
        with self._lock:
            approval = self._current()
        return _begin_exchange(self._peer, channel, approval["expires_ns"])

    def _deliver(self, channel, offer):
        with self._lock:
            approval = self._current()
            _require(offer["expires_ns"] == approval["expires_ns"], "WRONG_BINDING")
        rendered = SYNTHETIC_REQUEST
        count = None
        if self._input_verifier is not None:
            from .treasury_public_input import TreasuryPublicInputVerifierV1

            _require(type(self._input_verifier) is TreasuryPublicInputVerifierV1,
                     "UNTRUSTED_SYNTHETIC_TOKENIZER")
            verified = self._input_verifier.verify_rendered_v1(
                rendered, deadline_monotonic_ns=channel.deadline_ns,
            )
            _require(verified.rendered == rendered and type(verified.token_count) is int
                     and 0 < verified.token_count <= 2048, "TOKENIZED_CONTENT_MISMATCH")
            rendered, count = verified.rendered, verified.token_count
        with self._lock:
            self._current()
            release = _release(self._peer, channel, offer, rendered, count)
        result = _read_reply(self._peer, channel, release)
        with self._lock:
            self._current()
            _require(result == SYNTHETIC_REPLY, "UNEXPECTED_SYNTHETIC_REPLY")
            return result


def qualify_synthetic_treasury_transport_v1(gate, argv):
    """Exercise the cross-process seam with one fixed synthetic request and inert reply."""
    _require(type(gate) is _SyntheticSourceGateV1, "ENROLLED_SYNTHETIC_GATE_REQUIRED")
    channel, offer = gate._open(argv, time.monotonic_ns() + 10_000_000_000)
    try:
        return gate._deliver(channel, offer)
    finally:
        channel.close()


_CANDIDATE_SCOPE = {"assignment": "QTT::L09::SYNTHETIC_CANDIDATE::ONE_SHOT",
                    "recipient": "QTT::L09::SYNTHETIC_CANDIDATE::LOCAL_CHILD",
                    "mode": "SUPPLIED_SYNTHETIC_CANDIDATE_ONLY",
                    "candidate": "QTT::L09::SYNTHETIC_CANDIDATE::FIXTURE_BYTES"}
_CANDIDATE_SOURCE = b"Fixture rate 7.250%"
_CANDIDATE_CITATION = {"source_ref": "QTT::L09::SYNTHETIC_CANDIDATE::SOURCE",
                       "source_sha256": sha256(_CANDIDATE_SOURCE).hexdigest(),
                       "start_byte": 0, "end_byte": len(_CANDIDATE_SOURCE)}
SYNTHETIC_CANDIDATE_REQUEST_V1 = _canonical({"source": _CANDIDATE_CITATION,
                                              "text": _CANDIDATE_SOURCE.decode("ascii")})
SYNTHETIC_CANDIDATE_REPLY_V1 = _canonical({"disposition": "GROUNDED", "abstention_code": None,
                                            "claims": [{**_CANDIDATE_CITATION,
                                                        "text": _CANDIDATE_SOURCE.decode("ascii"),
                                                        "numeric_quote": "7.250"}]})
_CANDIDATE_REPLY_MAX = 16_384
_CANDIDATE_WORKER_SECONDS = 10
_CANDIDATE_HANDOFFS = WeakValueDictionary()
_CANDIDATE_APPROVAL_FIELDS = ("process", "source_generation", "approval_nonce", "expires_ns", "input_fingerprint",
                              "source_key", "recipient_key", "reply_limit", "number_fingerprint", "review_fingerprint",
                              "host_fingerprint", "source_cutoff_tick", "advisory_cutoff_tick", "issued_tick")


def _synthetic_candidate_scope_v1(fixture):
    return {**_CANDIDATE_SCOPE, "assignment": f"{_CANDIDATE_SCOPE['assignment']}::{fixture}", "fixture": fixture}


def _inactive_owner_preview_v1():
    return {"mode": "PUBLIC_INACTIVE", "assignment": ASSIGNMENT, "fixture": None,
            "recipient": RECIPIENT, "candidate": CANDIDATE, "input_fingerprint": None,
            "source_cutoff": None, "advisory_cutoff": None, "expires_ns": None,
            "limits": MappingProxyType({"request_body_bytes": PAYLOAD_LIMIT, "reply_body_bytes_ceiling": _CANDIDATE_REPLY_MAX,
                                        "input_tokens": 2048, "generated_tokens": 512,
                                        "model_seconds_ceiling": 60, "model_calls_ceiling": 1,
                                        "authorized_model_calls": 0, "external_fees_usd": 0}),
            "receipt_destination": "PROTECTED_SOURCE_AND_RECIPIENT_LEDGERS",
            "eligibility": "Public execution is unavailable. No reviewed input, approvals or receipt destination are bound."}


def _synthetic_candidate_authority_v1(controller):
    from .owner_source_use import OwnerSourceUseControllerV1
    from .owner_source_use_windows import _require_native_root_v1
    from ..stage1_prediction_markets.qku_computation_control_plane.source_policy import SourceUseAuthorityV1

    _require(type(controller) is OwnerSourceUseControllerV1, "SYNTHETIC_CONTROLLER_REQUIRED")
    root = controller._root
    _require_native_root_v1(root)
    enrollment = root.enrollment
    authority = controller._authority
    _require((enrollment.enrollment_ref, enrollment.owner_ref, root.sid) == (
        "SYNTHETIC::ENROLLMENT", "SYNTHETIC::OWNER", "S-1-5-21-100-200-300-1001")
        and root.control_path.parents[1].name == "synthetic_program_data"
        and type(authority) is SourceUseAuthorityV1 and authority._root is root,
        "SYNTHETIC_ENROLLMENT_REQUIRED")
    return authority


def _synthetic_candidate_generation_v1(controller, authority):
    from ..stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError

    _require(not controller._closed and not authority._stopped and not authority._root.closed
             and controller._source_preparation is None
             and authority._pending is None and authority._completion_pending is None
             and authority._head is None and authority._selected_scope is None
             and authority._public_configuration is None, "SYNTHETIC_SOURCE_NOT_CURRENT")
    try:
        authority._live_v1()
    except ComputationControlPlaneError as exc:
        raise TreasuryTransportError("SYNTHETIC_SOURCE_NOT_CURRENT") from exc
    return {"process": authority._process_ref, "source_generation": 0}


def _synthetic_candidate_ledger_v1(directory):
    directory.mkdir(mode=0o700)
    path = directory / "synthetic-candidate.sqlite"
    path.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(path)) as database, database:
        database.execute(_LEDGER_SCHEMA)
    return path


@contextmanager
def _hold_candidate_heads_v1(*paths):
    """Keep the signed ledger heads stable through one nonblocking effect."""
    with ExitStack() as opened:
        for path in paths:
            ledger = opened.enter_context(closing(sqlite3.connect(
                _ledger_path(path).as_uri() + "?mode=ro", uri=True, timeout=0.05)))
            ledger.execute("BEGIN")
            ledger.execute("SELECT count(*) FROM receipt").fetchone()
            _require(ledger.execute("PRAGMA journal_mode").fetchone() == ("delete",),
                     "CANDIDATE_CUSTODY_MODE_CHANGED")
        yield


def _synthetic_candidate_file_v1(path, value):
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600), "wb") as stream:
        stream.write(value)


def _synthetic_candidate_approvals_v1(endorsement, execution, owner, scope, keys, current_tick):
    purpose = _verified(endorsement, "synthetic_candidate_endorsement", owner)
    dispatch = _verified(execution, "synthetic_candidate_execution", owner)
    _exact(purpose, {**scope, **keys}, tuple(name for name in _CANDIDATE_APPROVAL_FIELDS if name not in keys))
    _exact(dispatch, {**purpose, "issued_tick": dispatch["issued_tick"]})
    process = purpose["process"]
    _require(all(type(datum) is int for datum in (purpose["source_cutoff_tick"], purpose["issued_tick"],
              dispatch["issued_tick"], purpose["advisory_cutoff_tick"]))
             and 0 < purpose["source_cutoff_tick"] < purpose["issued_tick"] < dispatch["issued_tick"]
             < purpose["advisory_cutoff_tick"] <= current_tick
             and type(process) is str and len(process) == 32 and all(char in "0123456789abcdef" for char in process)
             and type(purpose["source_generation"]) is int
             and purpose["source_generation"] == 0
             and all(_nonce(purpose[name]) for name in ("approval_nonce", "number_fingerprint",
                                                      "review_fingerprint", "host_fingerprint"))
             and purpose["input_fingerprint"] == fingerprint_v1(SYNTHETIC_CANDIDATE_REQUEST_V1)
             and type(purpose["reply_limit"]) is int and 0 < purpose["reply_limit"] <= _CANDIDATE_REPLY_MAX,
             "SYNTHETIC_APPROVAL_NOT_CURRENT")
    _current(purpose["expires_ns"])
    return purpose


def _serve_synthetic_candidate_v1(directory):
    """Fixed local test child. This is separate from the installed forced command."""
    # A stalled parent cannot leave the child blocked on pipe I/O or ledger custody.
    watchdog = threading.Timer(_CANDIDATE_WORKER_SECONDS, os._exit, args=(124,))
    watchdog.daemon = True
    watchdog.start()
    try:
        _exchange_synthetic_candidate_v1(directory)
    finally:
        watchdog.cancel()
        watchdog.join(timeout=0.1)


def _exchange_synthetic_candidate_v1(directory):
    directory = Path(directory)
    parent = directory.parent
    _require(directory.name == "recipient" and parent.name.startswith("qtt-l09-candidate-")
             and parent.parent == Path(gettempdir()).resolve() and directory.resolve(strict=True) == directory,
             "SYNTHETIC_RECIPIENT_DIRECTORY_REQUIRED")

    def read_fixture(name, limit):
        with _ledger_path(directory / name).open("rb") as stream:
            data = stream.read(limit + 1)
        _require(0 < len(data) <= limit, "SYNTHETIC_RECIPIENT_FIXTURE_INVALID")
        return data

    config = read_fixture("synthetic-peer.json", FRAME_LIMIT)
    settings = json.loads(config)
    _require(type(settings) is dict and _canonical(settings) == config
             and set(settings) == {"source_key", "recipient_key", "owner_key", "fixture", "advisory_tick"}
             and all(_nonce(settings[key]) for key in ("source_key", "recipient_key", "owner_key", "fixture"))
             and type(settings["advisory_tick"]) is int,
             "SYNTHETIC_RECIPIENT_FIXTURE_INVALID")
    peer = _Peer(Ed25519PrivateKey.from_private_bytes(bytes.fromhex(settings["recipient_key"])),
                 Ed25519PublicKey.from_public_bytes(bytes.fromhex(settings["source_key"])),
                 directory / "synthetic-candidate.sqlite")
    owner = Ed25519PublicKey.from_public_bytes(bytes.fromhex(settings["owner_key"]))
    enrollment = _synthetic_candidate_scope_v1(settings["fixture"])
    keys = {"source_key": settings["source_key"], "recipient_key": peer.signing_key.public_key().public_bytes_raw().hex()}
    endorsement = read_fixture("synthetic-endorsement.json", FRAME_LIMIT)
    execution = read_fixture("synthetic-execution.json", FRAME_LIMIT)
    approval = _synthetic_candidate_approvals_v1(endorsement, execution, owner, enrollment, keys, settings["advisory_tick"])
    incoming, outgoing = sys.stdin.buffer, sys.stdout.buffer
    scope = {**enrollment, "receiver_nonce": secrets.token_hex(32)}
    _write_line(outgoing, _signed("synthetic_candidate_challenge", scope, peer.signing_key))
    offer = _verified(_read_line(incoming), "synthetic_candidate_offer", peer.peer_key)
    _exact(offer, {**scope,
                    "endorsement_fingerprint": fingerprint_v1(endorsement), "execution_fingerprint": fingerprint_v1(execution)},
           ("dispatch", "expires_ns"))
    _require(_nonce(offer["dispatch"]) and type(offer["expires_ns"]) is int
             and offer["expires_ns"] <= approval["expires_ns"], "INVALID_CANDIDATE_OFFER")
    _current(offer["expires_ns"])
    ready = _signed("synthetic_candidate_ready", offer, peer.signing_key)
    _record(peer.ledger, "receiver_claim", ready)
    _write_line(outgoing, ready)
    release = _verified(_read_line(incoming), "synthetic_candidate_release", peer.peer_key)
    _exact(release, {**offer, "length": len(SYNTHETIC_CANDIDATE_REQUEST_V1),
                    "content_fingerprint": fingerprint_v1(SYNTHETIC_CANDIDATE_REQUEST_V1)})
    _current(offer["expires_ns"])
    request = _read_exact(incoming, release["length"])
    _require(request == SYNTHETIC_CANDIDATE_REQUEST_V1, "WRONG_SYNTHETIC_CANDIDATE_INPUT")
    _record(peer.ledger, "receiver_body", _signed("synthetic_candidate_body", release, peer.signing_key))
    response = read_fixture("synthetic-response.bin", approval["reply_limit"])
    _current(offer["expires_ns"])
    result = _signed("synthetic_candidate_result", {**release, "response_length": len(response),
                     "response_digest": fingerprint_v1(response), "generated_tokens": 0,
                     "model_loads": 0, "model_calls": 0}, peer.signing_key)
    _record(peer.ledger, "receiver_result", result)
    _write_line(outgoing, result)
    _write(outgoing, response)


class _SyntheticCandidateChannelV1(_Channel):
    def __init__(self, process, deadline, recipient_key, reply_limit, wait_reason):
        self.process, self.deadline_ns = process, deadline
        self.frames = Queue(maxsize=4)
        self.recipient_key, self.reply_limit = recipient_key, reply_limit
        self.wait_reason = wait_reason
        self.claims = None
        self.reader = threading.Thread(target=self._read, daemon=True)
        try:
            self.reader.start()
        except RuntimeError:
            self.process.kill()
            self.process.wait(timeout=1)
            self.process.stdin.close()
            self.process.stdout.close()
            raise

    def _read(self):
        try:
            for _ in range(2):
                self.frames.put_nowait(_read_line(self.process.stdout))
            frame = _read_line(self.process.stdout)
            facts = _verified(frame, "synthetic_candidate_result", self.recipient_key)
            length = facts["response_length"]
            _require(type(length) is int and 0 < length <= self.reply_limit, "CANDIDATE_RESULT_SIZE")
            self.frames.put_nowait(frame)
            self.frames.put_nowait(_read_exact(self.process.stdout, length))
        except (OSError, ValueError, KeyError):
            self.frames.put_nowait(None)

    def read(self):
        while True:
            if (reason := self.wait_reason()) is not None:
                raise TreasuryTransportError(reason)
            remaining = (self.deadline_ns - time.monotonic_ns()) / 1_000_000_000
            _require(remaining > 0, "TRANSPORT_TIMEOUT")
            try:
                data = self.frames.get(timeout=min(remaining, 0.05))
            except Empty:
                continue
            _require(data is not None, "CHANNEL_CLOSED")
            return data

    def close(self):
        try:
            self.process.stdin.close()
            try:
                self.process.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=1)
        finally:
            self.reader.join(timeout=1)
            _require(not self.reader.is_alive(), "CANDIDATE_READER_NOT_REAPED")
            self.process.stdout.close()


@dataclass(frozen=True, slots=True)
class SyntheticTreasuryHandoffReceiptV1:
    disposition: str
    reason: str | None = None
    dispatch_ref: str | None = None
    terminal_ref: str | None = None
    claim: TreasuryOfflineProofClaimV1 | None = None
    last_proved_stage: str = "NO_NEW_CLAIM"
    delivery: str = "NOT_ATTEMPTED"


class SyntheticTreasuryHandoffV1:
    """Disposable, signed fixture for the original controller and a real local child."""

    def __init__(self, controller, *, supplied_response=SYNTHETIC_CANDIDATE_REPLY_V1,
                 reply_byte_limit=_CANDIDATE_REPLY_MAX):
        from decimal import Decimal

        self._authority = _synthetic_candidate_authority_v1(controller)
        self._controller = controller
        self._claim_custody_unknown = False
        self._owner_action = None
        self._legacy_running = False
        self._offer_expires_ns = None
        self._withdrawn = threading.Event()
        _require(type(supplied_response) is bytes and 0 < len(supplied_response) <= _CANDIDATE_REPLY_MAX
                 and type(reply_byte_limit) is int and 0 < reply_byte_limit <= _CANDIDATE_REPLY_MAX,
                 "INVALID_SYNTHETIC_CANDIDATE_FIXTURE")
        with self._authority._lock:
            binding = _synthetic_candidate_generation_v1(controller, self._authority)
        self._temporary = TemporaryDirectory(prefix="qtt-l09-candidate-")
        try:
            path = Path(self._temporary.name).resolve(strict=True)
            self._source_ledger = _synthetic_candidate_ledger_v1(path / "source")
            self._recipient_ledger = _synthetic_candidate_ledger_v1(path / "recipient")
            self._owner_key, number, reviewer, host, source, recipient = (
                Ed25519PrivateKey.generate() for _ in range(6))
            self._number_key, self._reviewer_key = number.public_key(), reviewer.public_key()
            self._host_key = host.public_key()
            self._peer = _Peer(source, recipient.public_key(), self.source_ledger)
            self._keys = {"source_key": source.public_key().public_bytes_raw().hex(),
                          "recipient_key": recipient.public_key().public_bytes_raw().hex()}
            _require(len({*self._keys.values(), self._owner_key.public_key().public_bytes_raw().hex(),
                          self._number_key.public_bytes_raw().hex(), self._reviewer_key.public_bytes_raw().hex(),
                          self._host_key.public_bytes_raw().hex()}) == 6,
                     "DISTINCT_CANDIDATE_FIXTURE_IDENTITIES_REQUIRED")
            self._reply_limit = reply_byte_limit
            self._scope = _synthetic_candidate_scope_v1(secrets.token_hex(32))
            lease_start = time.time_ns()
            # Logical fixture order is independent of the wall-clock transport lease.
            value = Decimal(_CANDIDATE_SOURCE.split()[-1][:-1].decode("ascii"))
            self._number = {**self._scope, **binding, **_CANDIDATE_CITATION, "numeric_quote": format(value, ".3f"),
                            "literal_start_byte": _CANDIDATE_SOURCE.rindex(b" ") + 1,
                            "literal_end_byte": len(_CANDIDATE_SOURCE) - 1, "unit": "PERCENT",
                            "basis": "ORIGINAL_FIXED_SPREAD", "source_cutoff_tick": 1, "issued_tick": 2,
                            "generation": 1, "expires_ns": lease_start + 49_000_000_000}
            original = _signed("synthetic_number_original", self._number, number)
            _record(self.source_ledger, "number_original", original)
            whole, fractional = _CANDIDATE_SOURCE.split()[-1][:-1].split(b".")
            rechecked = f"{int(whole)}.{int(fractional):03d}"
            _require(rechecked == self._number["numeric_quote"], "SYNTHETIC_NUMERIC_REVIEW_MISMATCH")
            self._review = {**self._number, "original_fingerprint": fingerprint_v1(original), "review_tick": 3,
                            "decision": "INDEPENDENT_FIXTURE_MATCH", "expires_ns": lease_start + 47_000_000_000}
            review = _signed("synthetic_number_review", self._review, reviewer)
            _record(self.source_ledger, "number_review", review)
            self._host = {**self._scope, **binding, "state": "ACTIVE", "generation": 1, "issued_tick": 3,
                          "model_loads": 0, "model_calls": 0, "generated_tokens": 0,
                          "expires_ns": lease_start + 40_000_000_000}
            host_record = _signed("synthetic_host_original", self._host, host)
            _record(self.source_ledger, "host_original", host_record)
            self._binding = {**self._scope, **binding, **self._keys, "approval_nonce": secrets.token_hex(32),
                             "expires_ns": lease_start + 45_000_000_000, "reply_limit": reply_byte_limit,
                             "source_cutoff_tick": 1, "advisory_cutoff_tick": 6,
                             "input_fingerprint": fingerprint_v1(SYNTHETIC_CANDIDATE_REQUEST_V1),
                             "number_fingerprint": fingerprint_v1(original), "review_fingerprint": fingerprint_v1(review),
                             "host_fingerprint": fingerprint_v1(host_record)}
            self._endorsement = _signed("synthetic_candidate_endorsement", {**self._binding, "issued_tick": 4}, self._owner_key)
            _record(self.source_ledger, "source_endorsement", self._endorsement)
            self._execution = _signed("synthetic_candidate_execution", {**self._binding, "issued_tick": 5}, self._owner_key)
            _record(self.source_ledger, "source_execution", self._execution)
            self._advisory_tick = 6
            settings = {"source_key": self._keys["source_key"], "owner_key": self._owner_key.public_key().public_bytes_raw().hex(),
                        "recipient_key": recipient.private_bytes_raw().hex(), "fixture": self._scope["fixture"],
                        "advisory_tick": self._advisory_tick}
            _synthetic_candidate_file_v1(path / "recipient" / "synthetic-peer.json", _canonical(settings))
            _synthetic_candidate_file_v1(path / "recipient" / "synthetic-endorsement.json", self._endorsement)
            _synthetic_candidate_file_v1(path / "recipient" / "synthetic-execution.json", self._execution)
            _synthetic_candidate_file_v1(path / "recipient" / "synthetic-response.bin", supplied_response)
            with self._authority._lock:
                _require(_synthetic_candidate_generation_v1(controller, self._authority) == binding
                         and _CANDIDATE_HANDOFFS.get(id(controller)) is None,
                         "SYNTHETIC_REHEARSAL_ALREADY_BOUND")
                _CANDIDATE_HANDOFFS[id(controller)] = self
        except BaseException:
            self._temporary.cleanup()
            raise

    def __enter__(self):
        return self

    @property
    def source_ledger(self):
        return self._source_ledger

    @property
    def recipient_ledger(self):
        return self._recipient_ledger

    def __exit__(self, *_):
        with self._authority._lock:
            _require(not self._legacy_running, "CANDIDATE_WORKER_NOT_REAPED")
            action = self._owner_action
            if action is not None:
                action.cancelled.set()
        if action is not None and action.worker is not None:
            action.worker.join(timeout=4)
            _require(not action.worker.is_alive(), "CANDIDATE_WORKER_NOT_REAPED")
        with self._authority._lock:
            if _CANDIDATE_HANDOFFS.get(id(self._controller)) is self:
                _CANDIDATE_HANDOFFS.pop(id(self._controller))
        self._temporary.cleanup()

    def withdraw_v1(self):
        with self._authority._lock:
            self._current_v1()
            withdrawal = _signed("synthetic_candidate_withdrawal", self._binding, self._owner_key)
            _record(self.source_ledger, "source_withdrawal", withdrawal)
            self._withdrawn.set()

    def _wait_reason_v1(self):
        if self._controller._closed:
            return "SYNTHETIC_SOURCE_NOT_CURRENT"
        if self._owner_action is not None and self._owner_action.cancelled.is_set():
            return "TREASURY_ACTION_CANCELLED"
        if self._withdrawn.is_set():
            return "SYNTHETIC_WITHDRAWAL"
        return None

    def _current_v1(self):
        _require(_CANDIDATE_HANDOFFS.get(id(self._controller)) is self, "SYNTHETIC_ENROLLMENT_REQUIRED")
        if self._owner_action is not None:
            _require(self._controller._treasury_action is self._owner_action
                     and not self._owner_action.cancelled.is_set(), self._wait_reason_v1() or "SYNTHETIC_SOURCE_NOT_CURRENT")
        now = _synthetic_candidate_generation_v1(self._controller, self._authority)
        _require(all(self._binding[key] == value for key, value in now.items()), "SYNTHETIC_SOURCE_NOT_CURRENT")
        if (withdrawal := _read_record(self.source_ledger, "source_withdrawal")) is not None:
            _exact(_verified(withdrawal, "synthetic_candidate_withdrawal", self._owner_key.public_key()), self._binding)
            raise TreasuryTransportError("SYNTHETIC_WITHDRAWAL")
        # Restoring the ledger cannot clear a withdrawal recorded by this handoff.
        _require(not self._withdrawn.is_set(), "SYNTHETIC_WITHDRAWAL")
        endorsement = _read_record(self.source_ledger, "source_endorsement")
        execution = _read_record(self.source_ledger, "source_execution")
        try:
            _require(endorsement == self._endorsement and execution == self._execution,
                     "SYNTHETIC_APPROVAL_NOT_CURRENT")
            approval = _synthetic_candidate_approvals_v1(endorsement, execution, self._owner_key.public_key(),
                                                         self._scope, self._keys, self._advisory_tick)
            _exact(approval, self._binding, ("issued_tick",))
        except (TreasuryTransportError, KeyError) as exc:
            raise TreasuryTransportError("SYNTHETIC_APPROVAL_NOT_CURRENT") from exc
        original = _read_record(self.source_ledger, "number_original")
        review = _read_record(self.source_ledger, "number_review")
        _require(original is not None and review is not None, "SYNTHETIC_NUMERIC_ORIGINAL_MISSING")
        try:
            number_facts = _verified(original, "synthetic_number_original", self._number_key)
            review_facts = _verified(review, "synthetic_number_review", self._reviewer_key)
            _exact(number_facts, self._number)
            _exact(review_facts, {**self._review, "original_fingerprint": fingerprint_v1(original)})
            _require(fingerprint_v1(original) == approval["number_fingerprint"]
                     and fingerprint_v1(review) == approval["review_fingerprint"]
                     and approval["source_cutoff_tick"] == number_facts["source_cutoff_tick"]
                     < number_facts["issued_tick"] < review_facts["review_tick"] < approval["issued_tick"],
                     "SYNTHETIC_NUMERIC_NOT_CURRENT")
            _current(number_facts["expires_ns"])
            _current(review_facts["expires_ns"])
        except TreasuryTransportError as exc:
            raise TreasuryTransportError("SYNTHETIC_NUMERIC_NOT_CURRENT") from exc
        try:
            host_record = _read_record(self.source_ledger, "host_original")
            host_facts = _verified(host_record, "synthetic_host_original", self._host_key)
            _exact(host_facts, self._host)
            _require(fingerprint_v1(host_record) == approval["host_fingerprint"]
                     and approval["source_cutoff_tick"] < host_facts["issued_tick"] < approval["issued_tick"],
                     "SYNTHETIC_HOST_NOT_CURRENT")
            _current(host_facts["expires_ns"])
        except TreasuryTransportError as exc:
            raise TreasuryTransportError("SYNTHETIC_HOST_NOT_CURRENT") from exc
        return number_facts

    def _read_claims_v1(self, channel):
        source, recipient = channel.claims
        _require(_read_record(self.source_ledger, "source_claim") == source
                 and _read_record(self.recipient_ledger, "receiver_claim") == recipient,
                 "CANDIDATE_CLAIM_READBACK_FAILED")

    def _send_body_v1(self, channel, frame):
        with self._authority._lock:
            self._current_transaction_v1(channel.deadline_ns)
            self._read_claims_v1(channel)
            _record(self.source_ledger, "source_release", frame)
        self._write_v1(channel, frame + b"\n")
        self._write_v1(channel, SYNTHETIC_CANDIDATE_REQUEST_V1)

    def _remaining_v1(self, limit_ns):
        authority_now, authority_mono = self._authority._live_v1()
        authority_wall_remaining = (self._authority._expires - authority_now) // timedelta(microseconds=1) * 1_000
        return min(limit_ns, min(self._binding["expires_ns"], self._number["expires_ns"],
                                 self._review["expires_ns"], self._host["expires_ns"]) - time.time_ns(),
                   self._authority._deadline - authority_mono, authority_wall_remaining)

    def _deadline_v1(self):
        started = time.monotonic_ns()
        remaining = self._remaining_v1(_CANDIDATE_WORKER_SECONDS * 1_000_000_000)
        _require(remaining > 0, "CANDIDATE_TIMEOUT")
        return started + remaining

    def _current_transaction_v1(self, deadline_ns):
        number = self._current_v1()
        _require(time.monotonic_ns() < deadline_ns, "CANDIDATE_TIMEOUT")
        if self._offer_expires_ns is not None:
            _require(time.time_ns() < self._offer_expires_ns, "CANDIDATE_TIMEOUT")
        return number

    def _write_v1(self, channel, data):
        pending = memoryview(data)
        ledgers = (self.source_ledger,) if channel.claims is None else (self.source_ledger, self.recipient_ledger)
        while pending:
            try:
                with self._authority._lock, _hold_candidate_heads_v1(*ledgers):
                    if channel.claims is not None:
                        self._read_claims_v1(channel)
                    self._current_transaction_v1(channel.deadline_ns)
                    count = os.write(channel.process.stdin.fileno(), pending)
            except BlockingIOError:
                count = 0
            if count:
                pending = pending[count:]
            else:
                time.sleep(0.002)

    def _interrupted_claim_v1(self, offer, frame):
        try:
            raw = _read_record(self.source_ledger, "source_claim")
            if raw is None:
                return "SOURCE_CLAIM_NOT_COMMITTED"
            retained = _verified(raw, "synthetic_candidate_offer", self._peer.signing_key.public_key())
            if raw == frame:
                _exact(retained, offer)
                return "SOURCE_CLAIM_COMMIT_INTERRUPTED"
            varying = ("dispatch", "expires_ns", "receiver_nonce")
            _exact(retained, {key: value for key, value in offer.items() if key not in varying}, varying)
            _require(_nonce(retained["dispatch"]) and retained["dispatch"] != offer["dispatch"]
                     and _nonce(retained["receiver_nonce"]) and type(retained["expires_ns"]) is int,
                     "INVALID_RETAINED_CANDIDATE_CLAIM")
        except (OSError, sqlite3.Error, TreasuryTransportError, KeyError):
            return "SOURCE_CLAIM_CUSTODY_UNKNOWN"
        return "RECEIPT_ALREADY_EXISTS_OR_UNAVAILABLE"

    def _publish_v1(self, dispatch, terminal, claim, *, deadline_ns):
        with self._authority._lock:
            self._current_transaction_v1(deadline_ns)
            _require(_read_record(self.source_ledger, "source_terminal") == terminal, "CANDIDATE_TERMINAL_MISSING")
            facts = _verified(terminal, "synthetic_candidate_terminal", self._peer.signing_key.public_key())
            result = _read_record(self.source_ledger, "source_result")
            _require(result is not None and _read_record(self.recipient_ledger, "receiver_result") == result,
                     "RECIPIENT_RESULT_READBACK_FAILED")
            _exact(facts, {**self._scope, "dispatch": dispatch, "result_fingerprint": fingerprint_v1(result),
                           "claim_fingerprint": fingerprint_v1(_canonical(asdict(claim))),
                           "disposition": "GROUNDED", "scope": "VALIDATION_ONLY"})
            self._current_transaction_v1(deadline_ns)
            terminal_fingerprint = fingerprint_v1(terminal)
            preparation = _signed("synthetic_candidate_publication_prepared",
                                  {**self._scope, "dispatch": dispatch, "terminal_fingerprint": terminal_fingerprint,
                                   "result_fingerprint": facts["result_fingerprint"],
                                   "claim_fingerprint": facts["claim_fingerprint"], "scope": "PREPARATION_ONLY"},
                                  self._peer.signing_key)
            _record(self.source_ledger, "source_publication_prepared", preparation)
            with _hold_candidate_heads_v1(self.source_ledger, self.recipient_ledger):
                self._read_prepared_release_v1(dispatch, terminal_fingerprint, claim)
                receipt = SyntheticTreasuryHandoffReceiptV1("GROUNDED", dispatch_ref=dispatch,
                                                             terminal_ref=terminal_fingerprint, claim=claim,
                                                             last_proved_stage="PUBLISHED", delivery="RECEIVED")
                # The durable preparation never establishes visibility on its own.
                self._current_transaction_v1(deadline_ns)
                if self._owner_action is not None:
                    self._owner_action.receipt = receipt
                    self._owner_action.disposition = receipt.disposition
                return receipt

    def _read_prepared_release_v1(self, dispatch, terminal_fingerprint, claim):
        source_key = self._peer.signing_key.public_key()
        terminal = _read_record(self.source_ledger, "source_terminal")
        _require(terminal is not None and fingerprint_v1(terminal) == terminal_fingerprint,
                 "CANDIDATE_TERMINAL_MISSING")
        result = _read_record(self.source_ledger, "source_result")
        _require(result is not None and _read_record(self.recipient_ledger, "receiver_result") == result,
                 "RECIPIENT_RESULT_READBACK_FAILED")
        joined = {**self._scope, "dispatch": dispatch, "result_fingerprint": fingerprint_v1(result),
                  "claim_fingerprint": fingerprint_v1(_canonical(asdict(claim)))}
        _exact(_verified(terminal, "synthetic_candidate_terminal", source_key),
               {**joined, "disposition": "GROUNDED", "scope": "VALIDATION_ONLY"})
        preparation = _read_record(self.source_ledger, "source_publication_prepared")
        _exact(_verified(preparation, "synthetic_candidate_publication_prepared", source_key),
               {**joined, "terminal_fingerprint": terminal_fingerprint, "scope": "PREPARATION_ONLY"})
        raw_claim = _read_record(self.source_ledger, "source_claim")
        offer = _verified(raw_claim, "synthetic_candidate_offer", source_key)
        _exact(offer, {**self._scope, "dispatch": dispatch,
                       "endorsement_fingerprint": fingerprint_v1(self._endorsement),
                       "execution_fingerprint": fingerprint_v1(self._execution),
                       "expires_ns": self._offer_expires_ns}, ("receiver_nonce",))
        _exact(_verified(_read_record(self.recipient_ledger, "receiver_claim"), "synthetic_candidate_ready",
                         self._peer.peer_key), offer)
        release = {**offer, "length": len(SYNTHETIC_CANDIDATE_REQUEST_V1),
                   "content_fingerprint": self._binding["input_fingerprint"]}
        _exact(_verified(_read_record(self.source_ledger, "source_release"), "synthetic_candidate_release",
                         source_key), release)
        _exact(_verified(_read_record(self.recipient_ledger, "receiver_body"), "synthetic_candidate_body",
                         self._peer.peer_key), release)
        _exact(_verified(result, "synthetic_candidate_result", self._peer.peer_key),
               {**release, "model_loads": 0, "model_calls": 0, "generated_tokens": 0},
               ("response_length", "response_digest"))

    def _withheld_stage_v1(self, dispatch, terminal, stage):
        delivery = "NOT_ATTEMPTED"
        if _read_record(self.source_ledger, "source_release") is not None:
            # Intent precedes OS writes. Only the signed recipient record proves a body arrived.
            delivery = "UNKNOWN"
        if (ready := _read_record(self.recipient_ledger, "receiver_claim")) is not None:
            source = _read_record(self.source_ledger, "source_claim")
            offer = _verified(source, "synthetic_candidate_offer", self._peer.signing_key.public_key())
            _exact(_verified(ready, "synthetic_candidate_ready", self._peer.peer_key), offer)
            _require(offer["dispatch"] == dispatch and offer["fixture"] == self._scope["fixture"],
                     "CANDIDATE_CUSTODY_READBACK_MISMATCH")
            stage = "RECEIVER_READY"
        for purpose, kind, proof in (("receiver_body", "synthetic_candidate_body", "RECEIVER_BODY"),
                                     ("receiver_result", "synthetic_candidate_result", "RECEIVER_RESULT")):
            raw = _read_record(self.recipient_ledger, purpose)
            if raw is not None:
                facts = _verified(raw, kind, self._peer.peer_key)
                _require(facts["dispatch"] == dispatch and facts["fixture"] == self._scope["fixture"],
                         "CANDIDATE_CUSTODY_READBACK_MISMATCH")
                stage, delivery = proof, "RECEIVED"
        return ("VALIDATED" if terminal is not None else stage), delivery

    def _run_v1(self):
        from decimal import Decimal
        from ..stage1_prediction_markets.qku_computation_control_plane import llm_gateway as gateway
        from ..stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError

        dispatch = terminal = channel = None
        stage, delivery = "NO_NEW_CLAIM", "NOT_ATTEMPTED"
        try:
            with self._authority._lock:
                if self._claim_custody_unknown:
                    stage = "SOURCE_CLAIM_UNKNOWN"
                    raise TreasuryTransportError("SOURCE_CLAIM_CUSTODY_UNKNOWN")
                self._current_v1()
                deadline = self._deadline_v1() if self._owner_action is None else self._owner_action.deadline_ns
                self._current_transaction_v1(deadline)
            repository = Path(__file__).resolve().parents[3 if __name__.startswith("src.") else 2]
            launcher = ("import sys; from importlib import import_module; sys.path.insert(0, sys.argv[1]); "
                        "import_module(sys.argv[2])._serve_synthetic_candidate_v1(sys.argv[3])")
            process = _spawn((sys.executable, "-I", "-B", "-c", launcher, str(repository), __name__,
                              str(self.recipient_ledger.parent)))
            channel = _SyntheticCandidateChannelV1(process, deadline, self._peer.peer_key, self._reply_limit,
                                                   self._wait_reason_v1)
            os.set_blocking(process.stdin.fileno(), False)
            challenge = _verified(channel.read(), "synthetic_candidate_challenge", self._peer.peer_key)
            _exact(challenge, self._scope, ("receiver_nonce",))
            _require(_nonce(challenge["receiver_nonce"]), "INVALID_CANDIDATE_CHALLENGE")
            offered = secrets.token_hex(32)
            with self._authority._lock:
                self._current_transaction_v1(deadline)
                lease_expires = min(self._binding["expires_ns"], time.time_ns() + (deadline - time.monotonic_ns()))
                _current(lease_expires)
                self._offer_expires_ns = lease_expires
                offer = {**challenge, "dispatch": offered, "expires_ns": lease_expires,
                         "endorsement_fingerprint": fingerprint_v1(self._endorsement),
                         "execution_fingerprint": fingerprint_v1(self._execution)}
                frame = _signed("synthetic_candidate_offer", offer, self._peer.signing_key)
                try:
                    _record(self.source_ledger, "source_claim", frame)
                except (OSError, sqlite3.Error, TreasuryTransportError) as exc:
                    state = self._interrupted_claim_v1(offer, frame)
                    if state == "SOURCE_CLAIM_COMMIT_INTERRUPTED":
                        dispatch, stage = offered, "SOURCE_CLAIM"
                    elif state == "SOURCE_CLAIM_CUSTODY_UNKNOWN":
                        self._claim_custody_unknown = True
                        stage = "SOURCE_CLAIM_UNKNOWN"
                    raise TreasuryTransportError(state) from exc
                dispatch = offered
                stage = "SOURCE_CLAIM"
            self._write_v1(channel, frame + b"\n")
            ready = channel.read()
            _exact(_verified(ready, "synthetic_candidate_ready", self._peer.peer_key), offer)
            channel.claims = frame, ready
            with self._authority._lock, _hold_candidate_heads_v1(self.source_ledger, self.recipient_ledger):
                self._read_claims_v1(channel)
            stage = "RECEIVER_READY"
            release = {**offer, "length": len(SYNTHETIC_CANDIDATE_REQUEST_V1),
                       "content_fingerprint": self._binding["input_fingerprint"]}
            self._send_body_v1(channel, _signed("synthetic_candidate_release", release, self._peer.signing_key))
            raw_result, response = channel.read(), channel.read()
            facts = _verified(raw_result, "synthetic_candidate_result", self._peer.peer_key)
            _exact(facts, {**release, "response_length": len(response), "response_digest": fingerprint_v1(response),
                           "generated_tokens": 0, "model_loads": 0, "model_calls": 0})
            returning, channel = channel, None
            try:
                returning.close()
            except (OSError, TreasuryTransportError, subprocess.TimeoutExpired) as exc:
                raise TreasuryTransportError("SYNTHETIC_CLEANUP_UNVERIFIED") from exc
            with self._authority._lock:
                number = self._current_transaction_v1(deadline)
                _require(process.returncode == 0 and _read_record(self.recipient_ledger, "receiver_result") == raw_result,
                         "RECIPIENT_RESULT_READBACK_FAILED")
                _record(self.source_ledger, "source_result", raw_result)
            policy = gateway.LLMTaskAndToolPolicyV1(maximum_output_bytes=self._reply_limit)
            work = gateway._LP07WorkV1(policy, deadline)
            quote = _CANDIDATE_SOURCE[number["literal_start_byte"]:number["literal_end_byte"]].decode("ascii")
            _require(quote == number["numeric_quote"], "SYNTHETIC_NUMERIC_NOT_CURRENT")
            numeric = SimpleNamespace(evidence_ref=number["source_ref"], source_sha256=number["source_sha256"],
                                      start_byte=number["start_byte"], end_byte=number["end_byte"],
                                      text=_CANDIDATE_SOURCE[number["start_byte"]:number["end_byte"]].decode("ascii"),
                                      numeric_quote=quote, value=Decimal(quote), unit=number["unit"], basis=number["basis"])
            claim, _ = gateway._treasury_validate_response_v1(work, response, numeric)
            _require(claim is not None, "SYNTHETIC_CANDIDATE_ABSTAINED")
            with self._authority._lock:
                self._current_transaction_v1(deadline)
                signed_terminal = _signed("synthetic_candidate_terminal", {**self._scope, "dispatch": dispatch,
                                          "result_fingerprint": fingerprint_v1(raw_result),
                                          "claim_fingerprint": fingerprint_v1(_canonical(asdict(claim))),
                                          "disposition": "GROUNDED", "scope": "VALIDATION_ONLY"}, self._peer.signing_key)
                _record(self.source_ledger, "source_terminal", signed_terminal)
                terminal = signed_terminal
            return self._publish_v1(dispatch, terminal, claim, deadline_ns=deadline)
        except (TreasuryTransportError, ComputationControlPlaneError, OSError, sqlite3.Error,
                subprocess.TimeoutExpired) as exc:
            reason = str(exc) if type(exc) is TreasuryTransportError else "SYNTHETIC_CANDIDATE_REJECTED"
            blocked = dispatch is None or reason in {"SYNTHETIC_SOURCE_NOT_CURRENT", "SYNTHETIC_WITHDRAWAL",
                                                     "SYNTHETIC_NUMERIC_ORIGINAL_MISSING", "SYNTHETIC_NUMERIC_NOT_CURRENT",
                                                     "SYNTHETIC_APPROVAL_NOT_CURRENT", "SYNTHETIC_HOST_NOT_CURRENT",
                                                     "TREASURY_ACTION_CANCELLED", "CANDIDATE_CLAIM_READBACK_FAILED",
                                                     "CANDIDATE_CUSTODY_MODE_CHANGED"}
            if channel is not None:
                try:
                    channel.close()
                except (OSError, TreasuryTransportError, subprocess.TimeoutExpired):
                    reason = "SYNTHETIC_CLEANUP_UNVERIFIED"
                channel = None
            if dispatch is not None:
                with self._authority._lock:
                    try:
                        stage, delivery = self._withheld_stage_v1(dispatch, terminal, stage)
                        rejection = _signed("synthetic_candidate_withheld", {**self._scope, "dispatch": dispatch,
                                            "disposition": "BLOCKED" if blocked else "FAIL", "reason": reason,
                                            "last_proved_stage": stage, "delivery": delivery,
                                            "validated_terminal_fingerprint": None if terminal is None else fingerprint_v1(terminal)},
                                            self._peer.signing_key)
                        _record(self.source_ledger, "source_withheld", rejection)
                    except (OSError, sqlite3.Error, TreasuryTransportError, KeyError):
                        reason = "SYNTHETIC_WITHHOLDING_CUSTODY_UNVERIFIED"
                        delivery = "UNKNOWN"
            return SyntheticTreasuryHandoffReceiptV1("BLOCKED" if blocked else "FAIL", reason, dispatch,
                                                       None if terminal is None else fingerprint_v1(terminal),
                                                       last_proved_stage=stage, delivery=delivery)
        finally:
            if channel is not None:
                channel.close()


def _run_synthetic_candidate_v1(controller, handoff):
    _require(type(handoff) is SyntheticTreasuryHandoffV1 and _CANDIDATE_HANDOFFS.get(id(controller)) is handoff
             and handoff._controller is controller and handoff._authority is _synthetic_candidate_authority_v1(controller),
             "ENROLLED_SYNTHETIC_CANDIDATE_REQUIRED")
    with handoff._authority._lock:
        _require(_CANDIDATE_HANDOFFS.get(id(controller)) is handoff, "ENROLLED_SYNTHETIC_CANDIDATE_REQUIRED")
        _require(handoff._owner_action is None and not handoff._legacy_running, "SYNTHETIC_HANDOFF_ALREADY_RESERVED")
        handoff._legacy_running = True
    try:
        return handoff._run_v1()
    finally:
        with handoff._authority._lock:
            handoff._legacy_running = False
            handoff._offer_expires_ns = None


def _preview_synthetic_candidate_v1(controller, handoff):
    _require(type(handoff) is SyntheticTreasuryHandoffV1 and _CANDIDATE_HANDOFFS.get(id(controller)) is handoff
             and handoff._controller is controller and handoff._authority is _synthetic_candidate_authority_v1(controller),
             "SYNTHETIC_HANDOFF_REQUIRED")
    _require(not handoff._legacy_running, "SYNTHETIC_HANDOFF_ALREADY_RESERVED")
    handoff._current_v1()
    wall = time.time_ns()
    remaining = handoff._remaining_v1(_WINDOW_NS)
    _require(remaining > 0, "CANDIDATE_TIMEOUT")
    return {**{key: handoff._scope[key] for key in ("assignment", "fixture", "recipient", "candidate")},
            "mode": "OFFLINE_SYNTHETIC", "input_fingerprint": handoff._binding["input_fingerprint"],
            "source_cutoff": handoff._binding["source_cutoff_tick"], "advisory_cutoff": handoff._advisory_tick,
            "expires_ns": wall + remaining,
            "limits": MappingProxyType({"request_body_bytes": len(SYNTHETIC_CANDIDATE_REQUEST_V1),
                                        "reply_body_bytes": handoff._reply_limit,
                                        "worker_seconds": _CANDIDATE_WORKER_SECONDS, "model_calls": 0,
                                        "model_loads": 0, "generated_tokens": 0, "external_fees_usd": 0}),
            "receipt_destination": f"QTT::L09::SYNTHETIC_CUSTODY::{handoff._scope['fixture']}",
            "eligibility": "One local supplied-answer fixture with separate source and recipient ledgers."}


def _bind_synthetic_owner_action_v1(controller, action):
    handoff = action.handoff
    try:
        with _hold_candidate_heads_v1(handoff.source_ledger):
            facts = _preview_synthetic_candidate_v1(controller, handoff)
            _require(all(value == action.preview[key] for key, value in facts.items() if key != "expires_ns"),
                     "TREASURY_PREVIEW_CHANGED")
            _require(handoff._owner_action is action and _read_record(handoff.source_ledger, "source_claim") is None,
                     "RECEIPT_ALREADY_EXISTS_OR_UNAVAILABLE")
            started = time.monotonic_ns()
            preview_remaining = action.preview["expires_ns"] - time.time_ns()
            deadline = min(handoff._deadline_v1(), started + preview_remaining)
            _require(time.monotonic_ns() < deadline, "CANDIDATE_TIMEOUT")
            return deadline
    except sqlite3.Error as exc:
        raise TreasuryTransportError("SYNTHETIC_CUSTODY_UNVERIFIED") from exc


def _read_synthetic_owner_annotation_v1(action):
    if action is None or action.disposition != "GROUNDED":
        return None
    handoff, receipt = action.handoff, action.receipt
    try:
        with _hold_candidate_heads_v1(handoff.source_ledger, handoff.recipient_ledger):
            handoff._read_prepared_release_v1(receipt.dispatch_ref, receipt.terminal_ref, receipt.claim)
            handoff._current_transaction_v1(action.deadline_ns)
            return receipt.claim
    except (OSError, sqlite3.Error, TreasuryTransportError):
        return None


def _serve_commissioned_receiver():
    """Fixed OpenSSH forced-command target. Protected configuration is provisioned separately."""
    import sys

    _require(sys.platform == "linux" and len(sys.argv) == 1
             and os.uname().nodename.split(".", 1)[0].lower() == "edgexpert-7aa9", "WRONG_RECEIVER_HOST")
    directory = Path("/var/lib/qtt/l09-receiver")
    ledger = _ledger_path(directory / "commissioned.sqlite")

    def protected_read(name, maximum):
        path = _ledger_path(directory / name)
        with path.open("rb") as stream:
            content = stream.read(maximum + 1)
        _require(0 < len(content) <= maximum, "RECEIVER_ENROLLMENT_UNAVAILABLE")
        return content

    configuration = protected_read("receiver.json", 2048)
    settings = json.loads(configuration)
    _require(_canonical(settings) == configuration and type(settings) is dict and set(settings) == {"scope", "sender_key"}
             and settings["scope"] == _PUBLIC_SCOPE and _nonce(settings["sender_key"]),
             "RECEIVER_ENROLLMENT_UNAVAILABLE")
    peer = _Peer(Ed25519PrivateKey.from_private_bytes(protected_read("recipient.ed25519", 32)),
                 Ed25519PublicKey.from_public_bytes(bytes.fromhex(settings["sender_key"])), ledger)
    _receive_v1(peer, SYNTHETIC_REPLY, sys.stdin.buffer, sys.stdout.buffer, scope=_PUBLIC_SCOPE)


if __name__ == "__main__":
    try:
        _serve_commissioned_receiver()
    except (OSError, ValueError, sqlite3.Error, KeyError):
        raise SystemExit(1) from None
