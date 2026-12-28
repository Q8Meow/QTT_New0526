"""One-case Treasury stdio transport. The receiver has no model entry point."""

from __future__ import annotations

import base64
from contextlib import ExitStack, closing, contextmanager, nullcontext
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
import sysconfig
from tempfile import TemporaryDirectory, gettempdir
import threading
import time
from types import MappingProxyType, SimpleNamespace
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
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


_CANDIDATE_SCOPE = {"assignment": "QTT::L09::TREASURY_REHEARSAL_V1::ONE_SHOT",
                    "protocol": "QTT/L09/TREASURY/REHEARSAL/V1",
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
_CANDIDATE_STATUS_NS = 2_000_000_000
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


def _candidate_receiver_argv_v1(role, fixture, source_key):
    repository = Path(__file__).resolve().parents[3 if __name__.startswith("src.") else 2]
    # A Windows venv redirector can outlive its handle or leave its interpreter behind.
    executable = sys._base_executable if os.name == "nt" else sys.executable
    libraries = dict.fromkeys(sysconfig.get_path(kind) for kind in ("purelib", "platlib"))
    launcher = ("import sys; from importlib import import_module; sys.path[0:0] = [sys.argv[1], *sys.argv[6:]]; "
                "import_module(sys.argv[2])._serve_synthetic_candidate_v1(*sys.argv[3:6])")
    return (executable, "-I", "-B", "-S", "-c", launcher, str(repository), __name__, role, fixture, source_key, *libraries)


# Control children use the same private stdio setup as the one exchange.
_spawn_candidate_control_v1 = _spawn


def _candidate_receiver_directory_v1(fixture):
    _require(_nonce(fixture), "SYNTHETIC_RECIPIENT_FIXTURE_INVALID")
    return Path(gettempdir()).resolve(strict=True) / f"qtt-l09-rehearsal-receiver-{fixture[:32]}"


def _serve_synthetic_candidate_v1(role, fixture, source_key):
    """Fixed local test child. This is separate from the installed forced command."""
    # A stalled parent cannot leave the child blocked on pipe I/O or ledger custody.
    seconds = _CANDIDATE_WORKER_SECONDS if role == "exchange" else _CANDIDATE_STATUS_NS / 1_000_000_000
    watchdog = threading.Timer(seconds, os._exit, args=(124,))
    watchdog.daemon = True
    watchdog.start()
    try:
        _require(role in {"initialize", "exchange", "status", "dispose"} and _nonce(source_key),
                 "SYNTHETIC_RECIPIENT_FIXTURE_INVALID")
        directory = _candidate_receiver_directory_v1(fixture)
        scope = _synthetic_candidate_scope_v1(fixture)
        source = Ed25519PublicKey.from_public_bytes(bytes.fromhex(source_key))
        incoming, outgoing = sys.stdin.buffer, sys.stdout.buffer
        if role == "initialize":
            directory.mkdir(mode=0o700)
            try:
                ledger = _synthetic_candidate_ledger_v1(directory / "receipts")
                key = Ed25519PrivateKey.generate()
                _Peer(key, source, ledger)
                _synthetic_candidate_file_v1(directory / "source.public", bytes.fromhex(source_key))
                _synthetic_candidate_file_v1(directory / "recipient.private", key.private_bytes_raw())
                facts = {**scope, "source_key": source_key, "recipient_key": key.public_key().public_bytes_raw().hex()}
                _write_line(outgoing, _signed("synthetic_candidate_initialized", facts, key))
            except BaseException:
                _remove_candidate_receiver_v1(directory)
                raise
            return
        _require(directory.resolve(strict=True) == directory, "SYNTHETIC_RECIPIENT_DIRECTORY_REQUIRED")
        _require(_read_candidate_key_v1(directory / "source.public") == bytes.fromhex(source_key),
                 "WRONG_RECIPIENT_SOURCE_KEY")
        key = Ed25519PrivateKey.from_private_bytes(_read_candidate_key_v1(directory / "recipient.private"))
        peer = _Peer(key, source, directory / "receipts" / "synthetic-candidate.sqlite")
        if role == "exchange":
            _exchange_synthetic_candidate_v1(peer, scope, incoming, outgoing)
        elif role == "status":
            _serve_candidate_status_v1(peer, scope, incoming, outgoing, ("annotation", "audit"))
        else:
            facts = {**scope, "source_key": source_key, "challenge": secrets.token_hex(32),
                     "recipient_key": key.public_key().public_bytes_raw().hex()}
            _write_line(outgoing, _signed("synthetic_candidate_disposal_challenge", facts, key))
            _exact(_verified(_read_line(incoming), "synthetic_candidate_dispose", source), facts)
            _remove_candidate_receiver_v1(directory)
            _write_line(outgoing, _signed("synthetic_candidate_disposed", facts, key))
    finally:
        watchdog.cancel()
        watchdog.join(timeout=0.1)


def _read_candidate_key_v1(path):
    with _ledger_path(path).open("rb") as stream:
        data = stream.read(33)
    _require(len(data) == 32, "SYNTHETIC_RECIPIENT_FIXTURE_INVALID")
    return data


def _remove_candidate_receiver_v1(directory):
    receipts = directory / "receipts"
    if receipts.is_dir():
        for member in ("synthetic-candidate.sqlite", "synthetic-candidate.sqlite-journal"):
            (receipts / member).unlink(missing_ok=True)
        receipts.rmdir()
    for member in ("source.public", "recipient.private"):
        (directory / member).unlink(missing_ok=True)
    directory.rmdir()


def _candidate_release_facts_v1(offer):
    return {**offer, "length": len(SYNTHETIC_CANDIDATE_REQUEST_V1),
            "content_fingerprint": fingerprint_v1(SYNTHETIC_CANDIDATE_REQUEST_V1)}


def _candidate_result_facts_v1(release, response):
    return {**release, "response_length": len(response), "response_digest": fingerprint_v1(response),
            "generated_tokens": 0, "model_loads": 0, "model_calls": 0}


def _candidate_status_current_v1(expires_ns):
    now = time.time_ns()
    _require(type(expires_ns) is int and now < expires_ns <= now + _CANDIDATE_STATUS_NS,
             "CANDIDATE_STATUS_STALE")


def _serve_candidate_status_v1(peer, scope, incoming, outgoing, purposes, *, expected_response=None,
                               current=None):
    request = _verified(_read_line(incoming), "synthetic_candidate_status_request", peer.peer_key)
    _exact(request, {}, ("purpose", "challenge", "proof_expires_ns", "offer"))
    purpose, expires = request["purpose"], request["proof_expires_ns"]
    _require(purpose in purposes and _nonce(request["challenge"]) and type(request["offer"]) is str,
             "INVALID_CANDIDATE_STATUS_REQUEST")
    _candidate_status_current_v1(expires)
    raw_offer = bytes.fromhex(request["offer"])
    _require(raw_offer.hex() == request["offer"], "INVALID_CANDIDATE_STATUS_REQUEST")
    offer = _verified(raw_offer, "synthetic_candidate_offer", peer.peer_key)
    _exact(offer, scope, ("receiver_nonce", "dispatch", "expires_ns", "endorsement_fingerprint",
                          "execution_fingerprint"))
    _require(all(_nonce(offer[k]) for k in ("receiver_nonce", "dispatch", "endorsement_fingerprint",
             "execution_fingerprint")) and type(offer["expires_ns"]) is int and offer["expires_ns"] > 0,
             "INVALID_CANDIDATE_OFFER")
    if purpose != "audit":
        _current(offer["expires_ns"])
    key = peer.signing_key.public_key()
    with _hold_candidate_heads_v1(peer.ledger):
        claim = _read_record(peer.ledger, "receiver_claim")
        body = _read_record(peer.ledger, "receiver_body")
        result = _read_record(peer.ledger, "receiver_result")
        if claim is not None:
            _exact(_verified(claim, "synthetic_candidate_ready", key), offer)
        release = _candidate_release_facts_v1(offer)
        if body is not None:
            _require(claim is not None, "CANDIDATE_CUSTODY_READBACK_MISMATCH")
            _exact(_verified(body, "synthetic_candidate_body", key), release)
        if result is not None:
            response = _read_record(peer.ledger, "receiver_response")
            _require(body is not None and type(response) is bytes and 0 < len(response) <= _CANDIDATE_REPLY_MAX,
                     "CANDIDATE_CUSTODY_READBACK_MISMATCH")
            _exact(_verified(result, "synthetic_candidate_result", key), _candidate_result_facts_v1(release, response))
            _require(expected_response is None or response == expected_response, "CANDIDATE_CUSTODY_READBACK_MISMATCH")
        _candidate_status_current_v1(expires)
        if purpose != "audit":
            _current(offer["expires_ns"])
        facts = {**offer, "purpose": purpose, "challenge": request["challenge"], "proof_expires_ns": expires,
                 "offer_fingerprint": fingerprint_v1(raw_offer),
                 "input_fingerprint": fingerprint_v1(SYNTHETIC_CANDIDATE_REQUEST_V1),
                 "claim_fingerprint": None if claim is None else fingerprint_v1(claim),
                 "body_fingerprint": None if body is None else fingerprint_v1(body),
                 "result_fingerprint": None if result is None else fingerprint_v1(result)}
        proof = _signed("synthetic_candidate_status", facts, peer.signing_key)
        if current is not None:
            current()
            _candidate_status_current_v1(expires)
            _write_line(outgoing, proof)
            return
    _write_line(outgoing, proof)


def _exchange_synthetic_candidate_v1(peer, enrollment, incoming, outgoing):
    settings = _verified(_read_line(incoming), "synthetic_candidate_configuration", peer.peer_key)
    _exact(settings, enrollment, ("owner_key", "response_length", "response_digest"))
    _require(_nonce(settings["owner_key"]) and type(settings["response_length"]) is int
             and 0 < settings["response_length"] <= _CANDIDATE_REPLY_MAX, "SYNTHETIC_RECIPIENT_FIXTURE_INVALID")
    owner = Ed25519PublicKey.from_public_bytes(bytes.fromhex(settings["owner_key"]))
    keys = {"source_key": peer.peer_key.public_bytes_raw().hex(),
            "recipient_key": peer.signing_key.public_key().public_bytes_raw().hex()}
    endorsement, execution = _read_line(incoming), _read_line(incoming)
    approval = _synthetic_candidate_approvals_v1(endorsement, execution, owner, enrollment, keys, 6)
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
    _serve_candidate_status_v1(peer, enrollment, incoming, outgoing, ("ready",))
    release = _verified(_read_line(incoming), "synthetic_candidate_release", peer.peer_key)
    _exact(release, _candidate_release_facts_v1(offer))
    _current(offer["expires_ns"])
    request = _read_exact(incoming, release["length"])
    _require(request == SYNTHETIC_CANDIDATE_REQUEST_V1, "WRONG_SYNTHETIC_CANDIDATE_INPUT")
    _record(peer.ledger, "receiver_body", _signed("synthetic_candidate_body", release, peer.signing_key))
    response = _read_exact(incoming, settings["response_length"])
    _require(fingerprint_v1(response) == settings["response_digest"], "SYNTHETIC_RECIPIENT_FIXTURE_INVALID")
    _require(len(response) <= approval["reply_limit"], "CANDIDATE_RESULT_SIZE")
    _current(offer["expires_ns"])
    result = _signed("synthetic_candidate_result", _candidate_result_facts_v1(release, response), peer.signing_key)
    _record(peer.ledger, "receiver_response", response)
    _record(peer.ledger, "receiver_result", result)
    _write_line(outgoing, result)
    _write(outgoing, response)
    _serve_candidate_status_v1(peer, enrollment, incoming, outgoing, ("release",))


class _SyntheticCandidateChannelV1(_Channel):
    def __init__(self, process, deadline, recipient_key, reply_limit, wait_reason, *, control_frames=0):
        self.process, self.deadline_ns = process, deadline
        self.frames = Queue(maxsize=8)
        self.recipient_key, self.reply_limit = recipient_key, reply_limit
        self.wait_reason = wait_reason
        self.claims = None
        self.source_claim = None
        self.ready = None
        self.release = None
        self.control_frames = control_frames
        self.reader = threading.Thread(target=self._read, daemon=True)
        try:
            os.set_blocking(self.process.stdin.fileno(), False)
            self.reader.start()
        except (OSError, RuntimeError):
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait(timeout=1)
            self.process.stdin.close()
            self.process.stdout.close()
            raise

    def _read(self):
        try:
            if self.control_frames:
                for _ in range(self.control_frames):
                    self.frames.put_nowait(_read_line(self.process.stdout))
                return
            for _ in range(3):
                self.frames.put_nowait(_read_line(self.process.stdout))
            frame = _read_line(self.process.stdout)
            facts = _verified(frame, "synthetic_candidate_result", self.recipient_key)
            length = facts["response_length"]
            _require(type(length) is int and 0 < length <= self.reply_limit, "CANDIDATE_RESULT_SIZE")
            self.frames.put_nowait(frame)
            self.frames.put_nowait(_read_exact(self.process.stdout, length))
            self.frames.put_nowait(_read_line(self.process.stdout))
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

    def send(self, data, expires_ns):
        _write_candidate_pipe_v1(self, data, self.process.stdin.write, expires_ns)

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


def _write_candidate_pipe_v1(channel, data, write, expires_ns=None):
    pending = memoryview(data)
    while pending:
        if (reason := channel.wait_reason()) is not None:
            raise TreasuryTransportError(reason)
        _require(time.monotonic_ns() < channel.deadline_ns,
                 "CANDIDATE_TIMEOUT" if expires_ns is None else "TRANSPORT_TIMEOUT")
        if expires_ns is not None:
            _current(expires_ns)
        try:
            count = write(pending)
        except BlockingIOError:
            count = None
        if count is None or count == 0:
            time.sleep(0.002)
        else:
            _require(type(count) is int and 0 < count <= len(pending), "PARTIAL_WRITE")
            pending = pending[count:]


@contextmanager
def _candidate_control_v1(role, scope, source, deadline, *, frames=1, wait_reason=lambda: None):
    argv = _candidate_receiver_argv_v1(role, scope["fixture"], source.public_key().public_bytes_raw().hex())
    process = _spawn_candidate_control_v1(argv)
    channel = _SyntheticCandidateChannelV1(process, deadline, None, None, wait_reason, control_frames=frames)
    try:
        yield channel
    finally:
        channel.close()


def _candidate_receiver_identity_v1(raw, kind, scope, source, *, pinned=None, extra=()):
    try:
        identity = json.loads(raw)["facts"]["recipient_key"]
    except (KeyError, TypeError, ValueError, RecursionError):
        raise TreasuryTransportError("SYNTHETIC_RECIPIENT_FIXTURE_INVALID") from None
    _require(_nonce(identity), "SYNTHETIC_RECIPIENT_FIXTURE_INVALID")
    key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(identity))
    _require(pinned is None or key.public_bytes_raw() == pinned.public_bytes_raw(), "WRONG_RECIPIENT_KEY")
    facts = _verified(raw, kind, key)
    _exact(facts, {**scope, "source_key": source.public_key().public_bytes_raw().hex(),
                   "recipient_key": identity}, extra)
    return key, facts


def _dispose_candidate_receiver_v1(scope, source, recipient):
    deadline = time.monotonic_ns() + _CANDIDATE_STATUS_NS
    with _candidate_control_v1("dispose", scope, source, deadline, frames=2) as channel:
        key, facts = _candidate_receiver_identity_v1(channel.read(), "synthetic_candidate_disposal_challenge",
                                                    scope, source, pinned=recipient, extra=("challenge",))
        _require(_nonce(facts["challenge"]), "INVALID_CANDIDATE_CHALLENGE")
        channel.send(_signed("synthetic_candidate_dispose", facts, source) + b"\n",
                     time.time_ns() + _CANDIDATE_STATUS_NS)
        _exact(_verified(channel.read(), "synthetic_candidate_disposed", key), facts)


@dataclass(frozen=True, slots=True)
class _CandidateStatusV1:
    wire: bytes
    facts: MappingProxyType
    deadline_ns: int
    request: bytes

    def current_v1(self):
        _candidate_status_current_v1(self.facts["proof_expires_ns"])
        _require(time.monotonic_ns() < self.deadline_ns, "CANDIDATE_STATUS_STALE")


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

    _signed_status_lifetime_ns = _CANDIDATE_STATUS_NS
    _payload_observer = None
    _observes_payload = False

    def __init__(self, controller, *, supplied_response=SYNTHETIC_CANDIDATE_REPLY_V1,
                 reply_byte_limit=_CANDIDATE_REPLY_MAX):
        from decimal import Decimal

        self._authority = _synthetic_candidate_authority_v1(controller)
        self._controller = controller
        self._claim_custody_unknown = False
        self._consumed = False
        self._owner_action = None
        self._legacy_running = False
        self._offer_expires_ns = None
        self._withdrawn = threading.Event()
        self._closing = threading.Event()
        self._status_slot = threading.Lock()
        self._publication_proof = None
        _require(type(supplied_response) is bytes and 0 < len(supplied_response) <= _CANDIDATE_REPLY_MAX
                 and type(reply_byte_limit) is int and 0 < reply_byte_limit <= _CANDIDATE_REPLY_MAX,
                 "INVALID_SYNTHETIC_CANDIDATE_FIXTURE")
        with self._authority._lock:
            binding = _synthetic_candidate_generation_v1(controller, self._authority)
        self._temporary = TemporaryDirectory(prefix="qtt-l09-candidate-")
        self._scope = _synthetic_candidate_scope_v1(secrets.token_hex(32))
        self._response = supplied_response
        self._reply_limit = reply_byte_limit
        source = Ed25519PrivateKey.generate()
        recipient = None
        initializing = False
        try:
            path = Path(self._temporary.name).resolve(strict=True)
            self._source_ledger = _synthetic_candidate_ledger_v1(path / "source")
            self._owner_key, number, reviewer, host = (Ed25519PrivateKey.generate() for _ in range(4))
            self._number_key, self._reviewer_key = number.public_key(), reviewer.public_key()
            self._host_key = host.public_key()
            initializing = True
            deadline = time.monotonic_ns() + _CANDIDATE_STATUS_NS
            with _candidate_control_v1("initialize", self._scope, source, deadline) as channel:
                recipient, _ = _candidate_receiver_identity_v1(channel.read(), "synthetic_candidate_initialized",
                                                               self._scope, source)
            self._peer = _Peer(source, recipient, self.source_ledger)
            self._keys = {"source_key": source.public_key().public_bytes_raw().hex(),
                          "recipient_key": recipient.public_bytes_raw().hex()}
            _require(len({*self._keys.values(), self._owner_key.public_key().public_bytes_raw().hex(),
                          self._number_key.public_bytes_raw().hex(), self._reviewer_key.public_bytes_raw().hex(),
                          self._host_key.public_bytes_raw().hex()}) == 6,
                     "DISTINCT_CANDIDATE_FIXTURE_IDENTITIES_REQUIRED")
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
            with self._authority._lock:
                _require(_synthetic_candidate_generation_v1(controller, self._authority) == binding
                         and _CANDIDATE_HANDOFFS.get(id(controller)) is None,
                         "SYNTHETIC_REHEARSAL_ALREADY_BOUND")
                _CANDIDATE_HANDOFFS[id(controller)] = self
        except BaseException as primary:
            try:
                if initializing:
                    _dispose_candidate_receiver_v1(self._scope, source, recipient)
            except (OSError, TreasuryTransportError, subprocess.TimeoutExpired):
                primary.add_note("Synthetic recipient cleanup acknowledgement unavailable")
            finally:
                self._temporary.cleanup()
            raise

    def __enter__(self):
        return self

    @property
    def source_ledger(self):
        return self._source_ledger

    def __exit__(self, *_):
        with self._authority._lock:
            _require(not self._legacy_running, "CANDIDATE_WORKER_NOT_REAPED")
            self._closing.set()
            action = self._owner_action
            if action is not None:
                action.cancelled.set()
        if action is not None and action.worker is not None:
            action.worker.join(timeout=4)
            _require(not action.worker.is_alive(), "CANDIDATE_WORKER_NOT_REAPED")
        with self._authority._lock:
            if _CANDIDATE_HANDOFFS.get(id(self._controller)) is self:
                _CANDIDATE_HANDOFFS.pop(id(self._controller))
        try:
            _require(self._status_slot.acquire(timeout=4), "CANDIDATE_STATUS_NOT_REAPED")
            try:
                _dispose_candidate_receiver_v1(self._scope, self._peer.signing_key, self._peer.peer_key)
            finally:
                self._status_slot.release()
        finally:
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
        _require(channel.source_claim is not None
                 and _read_record(self.source_ledger, "source_claim") == channel.source_claim,
                 "CANDIDATE_CLAIM_READBACK_FAILED")

    def _send_body_v1(self, channel, frame):
        source, ready = channel.claims
        with self._authority._lock:
            self._current_transaction_v1(channel.deadline_ns)
        proof = self._status_v1(channel, source, "ready")
        _require(proof.facts["claim_fingerprint"] == fingerprint_v1(ready)
                 and proof.facts["body_fingerprint"] is None and proof.facts["result_fingerprint"] is None,
                 "CANDIDATE_CLAIM_READBACK_FAILED")
        with self._authority._lock, self._write_custody_v1():
            self._read_claims_v1(channel)
            _require(_read_record(self.source_ledger, "source_ready") == ready, "CANDIDATE_CLAIM_READBACK_FAILED")
            self._current_transaction_v1(channel.deadline_ns)
            proof.current_v1()
            self._before_release_v1(channel, proof, frame)
            _record(self.source_ledger, "source_release", frame)
            channel.ready, channel.release = proof, frame
        if self._observes_payload:
            self._write_v1(channel, frame + b"\n", phase="release_frame")
            self._write_v1(channel, SYNTHETIC_CANDIDATE_REQUEST_V1, phase="request_body")
        else:
            self._write_v1(channel, frame + b"\n")
            self._write_v1(channel, SYNTHETIC_CANDIDATE_REQUEST_V1)
        self._send_supplied_fixture_v1(channel)

    def _before_release_v1(self, channel, proof, frame):
        pass

    def _send_supplied_fixture_v1(self, channel):
        self._write_v1(channel, self._response)

    def _status_v1(self, channel, offer_wire, purpose):
        offer = _verified(offer_wire, "synthetic_candidate_offer", self._peer.signing_key.public_key())
        requested = time.monotonic_ns()
        expires = time.time_ns() + self._signed_status_lifetime_ns
        if purpose != "audit":
            expires = min(expires, offer["expires_ns"])
        deadline = channel.deadline_ns
        proof_deadline = channel.deadline_ns = min(deadline, requested + _CANDIDATE_STATUS_NS)
        request = {"purpose": purpose, "challenge": secrets.token_hex(32), "proof_expires_ns": expires,
                   "offer": offer_wire.hex()}
        try:
            signed = _signed("synthetic_candidate_status_request", request, self._peer.signing_key)
            _require(len(signed) < FRAME_LIMIT, "OVERSIZE_FRAME")
            self._send_control_v1(channel, signed + b"\n", expires, purpose)
            wire = channel.read()
        finally:
            channel.deadline_ns = deadline
        facts = _verified(wire, "synthetic_candidate_status", self._peer.peer_key)
        _exact(facts, {**offer, "purpose": purpose, "challenge": request["challenge"],
                       "proof_expires_ns": expires, "offer_fingerprint": fingerprint_v1(offer_wire),
                       "input_fingerprint": self._binding["input_fingerprint"]},
               ("claim_fingerprint", "body_fingerprint", "result_fingerprint"))
        claim, body, result = (facts[k] for k in ("claim_fingerprint", "body_fingerprint", "result_fingerprint"))
        _require(all(value is None or _nonce(value) for value in (claim, body, result))
                 and (body is None or claim is not None) and (result is None or body is not None),
                 "CANDIDATE_CUSTODY_READBACK_MISMATCH")
        proof = _CandidateStatusV1(wire, MappingProxyType(facts), proof_deadline, signed)
        proof.current_v1()
        return proof

    def _send_control_v1(self, channel, data, expires_ns, purpose):
        channel.send(data, expires_ns)

    def _control_status_v1(self, offer, purpose, deadline_ns):
        deadline = min(deadline_ns, time.monotonic_ns() + _CANDIDATE_STATUS_NS)
        _require(self._status_slot.acquire(blocking=False), "CANDIDATE_STATUS_BUSY")

        def wait_reason():
            if self._closing.is_set():
                return "CANDIDATE_CUSTODY_CLOSED"
            return self._wait_reason_v1() if purpose == "annotation" else None

        try:
            _require(not self._closing.is_set(), "CANDIDATE_CUSTODY_CLOSED")
            with _candidate_control_v1("status", self._scope, self._peer.signing_key, deadline,
                                       wait_reason=wait_reason) as channel:
                return self._status_v1(channel, offer, purpose)
        finally:
            self._status_slot.release()

    def _reconcile_v1(self):
        """Read the consumed attempt after receiver restart without attaching it to an owner action."""
        try:
            with _hold_candidate_heads_v1(self.source_ledger):
                offer = _read_record(self.source_ledger, "source_claim")
                if offer is None:
                    return None
                facts = _verified(offer, "synthetic_candidate_offer", self._peer.signing_key.public_key())
                _exact(facts, {**self._scope, "endorsement_fingerprint": fingerprint_v1(self._endorsement),
                               "execution_fingerprint": fingerprint_v1(self._execution)},
                       ("dispatch", "receiver_nonce", "expires_ns"))
            proof = self._control_status_v1(offer, "audit", time.monotonic_ns() + _CANDIDATE_STATUS_NS)
            with _hold_candidate_heads_v1(self.source_ledger):
                _require(offer == _read_record(self.source_ledger, "source_claim"), "CANDIDATE_CLAIM_READBACK_FAILED")
                attempted = _read_record(self.source_ledger, "source_release")
                if attempted is not None:
                    _exact(_verified(attempted, "synthetic_candidate_release", self._peer.signing_key.public_key()),
                           _candidate_release_facts_v1(facts))
                proof.current_v1()
                stage = "SOURCE_CLAIM"
                if proof.facts["claim_fingerprint"] is not None:
                    stage = "RECEIVER_READY"
                if proof.facts["body_fingerprint"] is not None:
                    _require(attempted is not None, "CANDIDATE_CUSTODY_READBACK_MISMATCH")
                    stage = "RECEIVER_BODY" if proof.facts["result_fingerprint"] is None else "RECEIVER_RESULT"
                delivery = ("NOT_ATTEMPTED" if attempted is None else
                            "UNKNOWN" if proof.facts["body_fingerprint"] is None else "RECEIVED")
                return self._audit_result_v1(proof, facts["dispatch"], stage, delivery)
        except (OSError, sqlite3.Error, TreasuryTransportError, subprocess.TimeoutExpired):
            return None

    def _audit_result_v1(self, proof, dispatch, stage, delivery):
        return MappingProxyType({"dispatch_ref": dispatch, "last_proved_stage": stage, "delivery": delivery})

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

    def _write_v1(self, channel, data, *, phase=None):
        observer = self._payload_observer if phase is not None else None
        _require(phase is None or type(observer) is _CommissioningPayloadWitnessV1,
                 "STATION_COMMISSIONING_OBSERVER_UNVERIFIED")

        def write(pending):
            with self._authority._lock, self._write_custody_v1(), _hold_candidate_heads_v1(self.source_ledger):
                self._read_claims_v1(channel)
                if channel.ready is not None:
                    _require(_read_record(self.source_ledger, "source_release") == channel.release
                             and _read_record(self.source_ledger, "source_ready") == channel.claims[1],
                             "CANDIDATE_RELEASE_READBACK_FAILED")
                self._current_transaction_v1(channel.deadline_ns)
                if channel.ready is not None:
                    channel.ready.current_v1()
                descriptor = channel.process.stdin.fileno()
                if observer is None:
                    return os.write(descriptor, pending)
                try:
                    try:
                        count = os.write(descriptor, pending)
                    except BlockingIOError:
                        return 0
                    observer.returned(phase, count, len(pending))
                except BaseException:
                    observer.uncertain(phase)
                    raise
                return count

        if observer is None:
            _write_candidate_pipe_v1(channel, data, write)
        else:
            observer.begin(phase, len(data))
            try:
                _write_candidate_pipe_v1(channel, data, write)
                observer.finish(phase)
            finally:
                observer.finish_invocation(phase)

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
        with self._authority._lock, ExitStack() as fence:
            with self._write_custody_v1():
                self._current_transaction_v1(deadline_ns)
                proof = self._publication_proof
                _require(proof is not None, "RECIPIENT_RESULT_READBACK_FAILED")
                proof.current_v1()
                _require(_read_record(self.source_ledger, "source_terminal") == terminal, "CANDIDATE_TERMINAL_MISSING")
                facts = _verified(terminal, "synthetic_candidate_terminal", self._peer.signing_key.public_key())
                result = _read_record(self.source_ledger, "source_result")
                _require(type(result) is bytes and proof.facts["result_fingerprint"] == fingerprint_v1(result),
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
                fence.enter_context(_hold_candidate_heads_v1(self.source_ledger))
                self._read_prepared_release_v1(dispatch, terminal_fingerprint, claim)
                receipt = SyntheticTreasuryHandoffReceiptV1("GROUNDED", dispatch_ref=dispatch,
                                                                 terminal_ref=terminal_fingerprint, claim=claim,
                                                                 last_proved_stage="PUBLISHED", delivery="RECEIVED")
            # Retain the stable ledger read through the visibility decision.
            self._current_transaction_v1(deadline_ns)
            proof.current_v1()
            self._make_visible_v1(receipt)
            return receipt

    def _make_visible_v1(self, receipt):
        if self._owner_action is not None:
            self._owner_action.receipt = receipt
            self._owner_action.disposition = receipt.disposition

    def _read_prepared_release_v1(self, dispatch, terminal_fingerprint, claim):
        source_key = self._peer.signing_key.public_key()
        terminal = _read_record(self.source_ledger, "source_terminal")
        _require(type(terminal) is bytes and fingerprint_v1(terminal) == terminal_fingerprint,
                 "CANDIDATE_TERMINAL_MISSING")
        result = _read_record(self.source_ledger, "source_result")
        _require(type(result) is bytes, "RECIPIENT_RESULT_READBACK_FAILED")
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
        ready = _read_record(self.source_ledger, "source_ready")
        _exact(_verified(ready, "synthetic_candidate_ready", self._peer.peer_key), offer)
        release = _candidate_release_facts_v1(offer)
        _exact(_verified(_read_record(self.source_ledger, "source_release"), "synthetic_candidate_release",
                         source_key), release)
        _exact(_verified(result, "synthetic_candidate_result", self._peer.peer_key),
               _candidate_result_facts_v1(release, self._response))
        status = _read_record(self.source_ledger, "source_receiver_status")
        _require(self._publication_proof is not None and status == self._publication_proof.wire,
                 "RECIPIENT_RESULT_READBACK_FAILED")
        historic = _verified(status, "synthetic_candidate_status", self._peer.peer_key)
        _exact(historic, {**offer, "purpose": "release", "offer_fingerprint": fingerprint_v1(raw_claim),
                          "input_fingerprint": self._binding["input_fingerprint"],
                          "claim_fingerprint": fingerprint_v1(ready), "result_fingerprint": fingerprint_v1(result)},
               ("challenge", "proof_expires_ns", "body_fingerprint"))
        _require(_nonce(historic["body_fingerprint"]), "RECIPIENT_RESULT_READBACK_FAILED")
        return raw_claim, historic

    def _withheld_stage_v1(self, dispatch, terminal, stage, delivery, audit):
        if audit is not None and audit["dispatch_ref"] == dispatch:
            if audit["last_proved_stage"] != "SOURCE_CLAIM":
                stage = audit["last_proved_stage"]
            if audit["delivery"] == "RECEIVED":
                delivery = "RECEIVED"
        if delivery != "RECEIVED" and _read_record(self.source_ledger, "source_release") is not None:
            # The local record proves intent. Only a signed receiver proof establishes delivery.
            delivery = "UNKNOWN"
        return ("VALIDATED" if terminal is not None else stage), delivery

    def _open_exchange_v1(self):
        return _spawn(_candidate_receiver_argv_v1("exchange", self._scope["fixture"], self._keys["source_key"]))

    def _prepare_receiver_v1(self, channel):
        configuration = _signed("synthetic_candidate_configuration",
                                {**self._scope, "owner_key": self._owner_key.public_key().public_bytes_raw().hex(),
                                 "response_length": len(self._response),
                                 "response_digest": fingerprint_v1(self._response)}, self._peer.signing_key)
        channel.send(b"\n".join((configuration, self._endorsement, self._execution, b"")),
                     self._binding["expires_ns"])
        challenge = _verified(channel.read(), "synthetic_candidate_challenge", self._peer.peer_key)
        _exact(challenge, self._scope, ("receiver_nonce",))
        _require(_nonce(challenge["receiver_nonce"]), "INVALID_CANDIDATE_CHALLENGE")
        return challenge

    def _write_custody_v1(self):
        return nullcontext()

    def _close_exchange_v1(self, channel):
        channel.close()

    def _require_release_status_v1(self, ready, proof):
        pass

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
                _require(not self._consumed, "RECEIPT_ALREADY_EXISTS_OR_UNAVAILABLE")
                self._current_v1()
                deadline = self._deadline_v1() if self._owner_action is None else self._owner_action.deadline_ns
                self._current_transaction_v1(deadline)
            process = self._open_exchange_v1()
            channel = _SyntheticCandidateChannelV1(process, deadline, self._peer.peer_key, self._reply_limit,
                                                   self._wait_reason_v1)
            challenge = self._prepare_receiver_v1(channel)
            offered = secrets.token_hex(32)
            with self._authority._lock, self._write_custody_v1():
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
                        self._consumed = True
                        dispatch, stage = offered, "SOURCE_CLAIM"
                    elif state == "SOURCE_CLAIM_CUSTODY_UNKNOWN":
                        self._claim_custody_unknown = True
                        stage = "SOURCE_CLAIM_UNKNOWN"
                    raise TreasuryTransportError(state) from exc
                self._consumed = True
                channel.source_claim = frame
                dispatch = offered
                stage = "SOURCE_CLAIM"
            self._write_v1(channel, frame + b"\n")
            ready = channel.read()
            _exact(_verified(ready, "synthetic_candidate_ready", self._peer.peer_key), offer)
            channel.claims = frame, ready
            stage = "RECEIVER_READY"
            with self._authority._lock, self._write_custody_v1():
                self._current_transaction_v1(deadline)
                self._read_claims_v1(channel)
                _record(self.source_ledger, "source_ready", ready)
            release = _candidate_release_facts_v1(offer)
            self._send_body_v1(channel, _signed("synthetic_candidate_release", release, self._peer.signing_key))
            raw_result, response = channel.read(), channel.read()
            facts = _verified(raw_result, "synthetic_candidate_result", self._peer.peer_key)
            _exact(facts, _candidate_result_facts_v1(release, response))
            _require(response == self._response, "RECIPIENT_RESULT_READBACK_FAILED")
            proof = self._status_v1(channel, frame, "release")
            _require(proof.facts["claim_fingerprint"] == fingerprint_v1(ready)
                     and proof.facts["body_fingerprint"] is not None
                     and proof.facts["result_fingerprint"] == fingerprint_v1(raw_result),
                     "RECIPIENT_RESULT_READBACK_FAILED")
            self._require_release_status_v1(channel.ready, proof)
            stage, delivery = "RECEIVER_RESULT", "RECEIVED"
            returning, channel = channel, None
            try:
                self._close_exchange_v1(returning)
            except (OSError, TreasuryTransportError, subprocess.TimeoutExpired) as exc:
                raise TreasuryTransportError("SYNTHETIC_CLEANUP_UNVERIFIED") from exc
            with self._authority._lock, self._write_custody_v1():
                number = self._current_transaction_v1(deadline)
                proof.current_v1()
                _require(process.returncode == 0, "RECIPIENT_RESULT_READBACK_FAILED")
                self._read_claims_v1(returning)
                _require(_read_record(self.source_ledger, "source_ready") == ready
                         and _read_record(self.source_ledger, "source_release") == returning.release,
                         "CANDIDATE_CLAIM_READBACK_FAILED")
                _record(self.source_ledger, "source_result", raw_result)
                _record(self.source_ledger, "source_receiver_status", proof.wire)
                self._publication_proof = proof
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
            with self._authority._lock, self._write_custody_v1():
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
                                                     "CANDIDATE_CUSTODY_MODE_CHANGED", "STATION_REHEARSAL_WITHDRAWN",
                                                     "STATION_REHEARSAL_CUSTODY_CHANGED", "STATION_REHEARSAL_EXPIRED",
                                                     "STATION_REHEARSAL_SOURCE_NOT_CURRENT"}
            if channel is not None:
                try:
                    self._close_exchange_v1(channel)
                except (OSError, TreasuryTransportError, subprocess.TimeoutExpired):
                    reason = "SYNTHETIC_CLEANUP_UNVERIFIED"
                channel = None
            if dispatch is not None:
                audit = self._reconcile_v1()
                with self._authority._lock:
                    try:
                        with self._write_custody_v1():
                            stage, delivery = self._withheld_stage_v1(dispatch, terminal, stage, delivery, audit)
                            rejection = _signed("synthetic_candidate_withheld", {**self._scope, "dispatch": dispatch,
                                                "disposition": "BLOCKED" if blocked else "FAIL", "reason": reason,
                                                "last_proved_stage": stage, "delivery": delivery,
                                                "validated_terminal_fingerprint": None if terminal is None else fingerprint_v1(terminal)},
                                                self._peer.signing_key)
                            _record(self.source_ledger, "source_withheld", rejection)
                    except (OSError, sqlite3.Error, TreasuryTransportError, KeyError):
                        reason, delivery = self._withholding_unavailable_v1(reason, delivery)
            return SyntheticTreasuryHandoffReceiptV1("BLOCKED" if blocked else "FAIL", reason, dispatch,
                                                       None if terminal is None else fingerprint_v1(terminal),
                                                       last_proved_stage=stage, delivery=delivery)
        finally:
            if channel is not None:
                self._close_exchange_v1(channel)

    def _withholding_unavailable_v1(self, reason, delivery):
        return "SYNTHETIC_WITHHOLDING_CUSTODY_UNVERIFIED", "UNKNOWN"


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


def _read_synthetic_owner_annotation_v1(controller):
    authority = controller._authority
    try:
        with authority._lock:
            action = controller._treasury_action
            if action is None or action.disposition != "GROUNDED":
                return None
            handoff, receipt = action.handoff, action.receipt
            if type(handoff) is _StationTreasuryHandoffV1:
                handoff._annotation_attempted = True
                handoff._annotation_proof = None
            handoff._current_transaction_v1(action.deadline_ns)
            with _hold_candidate_heads_v1(handoff.source_ledger):
                if type(handoff) is _StationTreasuryHandoffV1:
                    handoff._require_annotation_history_v1(receipt)
                offer, retained = handoff._read_prepared_release_v1(receipt.dispatch_ref, receipt.terminal_ref, receipt.claim)
        proof = handoff._control_status_v1(offer, "annotation", action.deadline_ns)
        with authority._lock, _hold_candidate_heads_v1(handoff.source_ledger):
            _require(controller._treasury_action is action and action.disposition == "GROUNDED"
                     and action.receipt is receipt, "CANDIDATE_ANNOTATION_CHANGED")
            _require(handoff._read_prepared_release_v1(receipt.dispatch_ref, receipt.terminal_ref, receipt.claim)
                     == (offer, retained), "CANDIDATE_ANNOTATION_CHANGED")
            _require(all(proof.facts[k] == retained[k] for k in ("claim_fingerprint", "body_fingerprint",
                     "result_fingerprint")), "RECIPIENT_RESULT_READBACK_FAILED")
            handoff._current_transaction_v1(action.deadline_ns)
            proof.current_v1()
            if type(handoff) is _StationTreasuryHandoffV1:
                handoff._retain_annotation_v1(receipt, proof)
            return receipt.claim
    except (OSError, sqlite3.Error, TreasuryTransportError, subprocess.TimeoutExpired):
        return None


_STATION_REHEARSAL_SCHEMA = "QTT_TREASURY_STATION_REHEARSAL_V1"
_STATION_REHEARSAL_FIELDS = {"schema_version", "enabled", "fixture", "enrollment_ref", "owner_ref", "approval_sid",
                             "source_key", "recipient_key", "issued_ns", "expires_ns"}
_STATION_CONFIRMATION_FIELDS = ("process", "preview_ref", "assertion_fingerprint", "expires_ns")
_COMMISSIONING_SPECIFICATION = "L09-SYNTHETIC-COMMISSIONING-STEP1/1"
_COMMISSIONING_BASELINE_TREE = "53ef1d851674987c495948d08d146d6eea0df1db"
_COMMISSIONING_INTENT_SCHEMA = "L09-SYNTHETIC-COMMISSIONING-INTENT/1"
_COMMISSIONING_PROOF_SCHEMA = "L09-SYNTHETIC-COMMISSIONING-PROOF/1"
_COMMISSIONING_INTENTS = {"STOP_AFTER_READY", "OBSERVE_SUCCESS"}
_COMMISSIONING_SOURCE_ROWS = ("source_claim", "source_ready", "source_release", "source_result",
                              "source_receiver_status", "source_terminal", "source_publication_prepared", "source_withheld")
_COMMISSIONING_REASON_CODES = {
    "CANDIDATE_CLAIM_READBACK_FAILED", "CANDIDATE_CUSTODY_MODE_CHANGED", "CANDIDATE_STATUS_STALE",
    "CANDIDATE_TIMEOUT", "CHANNEL_CLOSED", "PARTIAL_WRITE", "RECEIPT_ALREADY_EXISTS_OR_UNAVAILABLE",
    "RECIPIENT_RESULT_READBACK_FAILED", "SOURCE_CLAIM_COMMIT_INTERRUPTED", "SOURCE_CLAIM_CUSTODY_UNKNOWN",
    "SOURCE_CLAIM_NOT_COMMITTED", "STATION_COMMISSIONING_OBSERVER_UNVERIFIED",
    "STATION_COMMISSIONING_RELEASE_UNVERIFIED", "STATION_COMMISSIONING_VISIBILITY_UNVERIFIED",
    "STATION_REHEARSAL_CUSTODY_CHANGED", "STATION_REHEARSAL_CUSTODY_UNVERIFIED", "STATION_REHEARSAL_EXPIRED",
    "STATION_REHEARSAL_SOURCE_NOT_CURRENT", "STATION_REHEARSAL_WITHDRAWN", "SYNTHETIC_CANDIDATE_REJECTED",
    "SYNTHETIC_CLEANUP_UNVERIFIED", "TRANSPORT_TIMEOUT", "TREASURY_ACTION_CANCELLED",
}


def _station_rehearsal_manifest_v1(raw):
    """Decode one canonical enrollment shared by the two protected stations."""
    try:
        settings = json.loads(raw)
        _require(type(settings) is dict and _canonical(settings) == raw and
                 settings.get("schema_version") == _STATION_REHEARSAL_SCHEMA and
                 type(settings.get("enabled")) is bool, "STATION_REHEARSAL_CONFIGURATION_INVALID")
        if settings == {"schema_version": _STATION_REHEARSAL_SCHEMA, "enabled": False}:
            return None
        _require(set(settings) == _STATION_REHEARSAL_FIELDS
                 and all(_nonce(settings[field]) for field in ("fixture", "source_key", "recipient_key"))
                 and settings["source_key"] != settings["recipient_key"]
                 and all(type(settings[field]) is str and 0 < len(settings[field]) <= 160
                         for field in ("enrollment_ref", "owner_ref", "approval_sid"))
                 and settings["enrollment_ref"] != "SYNTHETIC::ENROLLMENT"
                 and settings["owner_ref"] != "SYNTHETIC::OWNER"
                 and type(settings["issued_ns"]) is int and type(settings["expires_ns"]) is int
                 and 0 < settings["issued_ns"] < settings["expires_ns"] <= 2**63 - 1,
                 "STATION_REHEARSAL_CONFIGURATION_INVALID")
    except (TypeError, UnicodeError, ValueError, RecursionError) as exc:
        raise TreasuryTransportError("STATION_REHEARSAL_CONFIGURATION_INVALID") from exc
    if not settings["enabled"]:
        return None
    fixture = settings["fixture"]
    return settings, {"assignment": f"QTT::L09::TREASURY_STATION_REHEARSAL::{fixture}", "fixture": fixture,
                      "protocol": "QTT/L09/TREASURY/STATION_REHEARSAL/V1",
                      "source_station": "QTT::L09::WINDOWS::TREASURY_REHEARSAL",
                      "recipient": "QTT::L09::BOTTOMA::TREASURY_REHEARSAL",
                      "candidate": "QTT::L09::FIXED_REHEARSAL_RESPONSE", "mode": "STATION_REHEARSAL",
                      "configuration_fingerprint": fingerprint_v1(raw)}


def _station_rehearsal_current_v1(settings):
    _require(settings["issued_ns"] <= time.time_ns() < settings["expires_ns"], "STATION_REHEARSAL_EXPIRED")


def _station_ledger_binding_v1(peer, scope, role):
    raw = _read_record(peer.ledger, "station_binding")
    _exact(_verified(raw, "station_rehearsal_ledger", peer.signing_key.public_key()), {**scope, "role": role})
    return raw


def _pending_station_v1(disabled, pending):
    """Preparation sees the reserved bytes without enabling a station."""
    _require(disabled == _canonical({"enabled": False, "schema_version": _STATION_REHEARSAL_SCHEMA})
             and type(pending) is bytes and 0 < len(pending) <= FRAME_LIMIT, "STATION_PREPARATION_DISABLED_REQUIRED")
    parsed = _station_rehearsal_manifest_v1(pending)
    _require(parsed is not None and time.time_ns() < parsed[0]["expires_ns"], "STATION_PREPARATION_INVALID")
    return parsed


def _initialize_station_binding_v1(ledger, pending, key, role):
    """Only the two local preparers call this under their respective storage protections."""
    settings, scope = _station_rehearsal_manifest_v1(pending)
    _require(role in ("source", "receiver") and settings["enabled"]
             and key.public_key().public_bytes_raw().hex() == settings[
                 "source_key" if role == "source" else "recipient_key"], "STATION_REHEARSAL_KEY_MISMATCH")
    path = _ledger_path(ledger)
    original, parent = path.stat(), path.parent.stat()
    _require(path.name == "rehearsal.sqlite" and path.parent.name == settings["fixture"]
             and path.parent.parent.name == "custody" and original.st_size == 0
             and list(path.parent.iterdir()) == [path], "STATION_FRESH_STORAGE_REQUIRED")
    signed = _signed("station_rehearsal_ledger", {**scope, "role": role}, key)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)) as database:
        database.execute("PRAGMA synchronous=FULL")
        # BEGIN EXCLUSIVE allocates page one in SQLite's cache even for a zero-byte file.
        _require(database.execute("PRAGMA page_count").fetchone() == (0,), "STATION_FRESH_STORAGE_REQUIRED")
        database.execute("BEGIN EXCLUSIVE")
        _require(database.execute("PRAGMA journal_mode").fetchone() == ("delete",)
                 and path.stat().st_size == 0
                 and database.execute("SELECT count(*) FROM sqlite_schema").fetchone() == (0,)
                 and os.path.samestat(original, _ledger_path(path).stat()), "STATION_FRESH_STORAGE_REQUIRED")
        database.execute(_LEDGER_SCHEMA)
        database.execute("INSERT INTO receipt VALUES ('station_binding', ?)", (signed,))
        _require(time.time_ns() < settings["expires_ns"], "STATION_REHEARSAL_EXPIRED")
        database.commit()
    # Do not retry an uncertain commit or recreate a consumed fixture.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0)) as check:
        check.execute("BEGIN")
        _require(check.execute("PRAGMA journal_mode").fetchone() == ("delete",)
                 and check.execute("SELECT purpose, signed_text FROM receipt").fetchall()
                 == [("station_binding", signed)], "STATION_BINDING_READBACK_FAILED")
        _exact(_verified(signed, "station_rehearsal_ledger", key.public_key()), {**scope, "role": role})
        _require(os.path.samestat(parent, path.parent.stat()) and os.path.samestat(original, _ledger_path(path).stat())
                 and list(path.parent.iterdir()) == [path], "STATION_BINDING_READBACK_FAILED")
    return fingerprint_v1(signed)


_STATION_PREPARE_STATE = Path("/var/lib/qtt/l09-station-rehearsal")
_STATION_PREPARE_HELLO_GRANT = Path("/etc/qtt/l09-station-prepare-hello/authorization.json")
_STATION_PREPARE_HELLO_UNIT = "qtt-l09-prepare-hello.service"


def _station_preparation_identity_v1():
    _require(sys.platform == "linux", "WRONG_STATION_REHEARSAL_RECEIVER")
    import pwd

    _require(os.uname().nodename.split(".", 1)[0].lower() == "edgexpert-7aa9"
             and os.geteuid() != 0 and pwd.getpwuid(os.geteuid()).pw_name == "qtt-l09-rehearsal"
             and not any(name.startswith("SSH_") for name in os.environ),
             "WRONG_STATION_REHEARSAL_RECEIVER")


@contextmanager
def _station_preparation_inputs_v1(directory):
    with ExitStack() as held:
        pins = []

        def read(name, maximum):
            path = _ledger_path(directory / name)
            original = path.stat()
            stream = held.enter_context(path.open("rb"))
            state = os.fstat(stream.fileno())
            _require(os.path.samestat(state, original) and 0 < state.st_size <= maximum,
                     "STATION_PREPARATION_INVALID")
            data = stream.read(maximum + 1)
            _require(len(data) == state.st_size, "STATION_PREPARATION_INVALID")
            pins.append((path, original, stream, state, data))
            return data

        def check():
            for path, original, stream, state, data in pins:
                stream.seek(0)
                current = stream.read(len(data) + 1)
                handle = os.fstat(stream.fileno())
                now = _ledger_path(path).stat()
                _require(os.path.samestat(state, now) and os.path.samestat(handle, now)
                         and state.st_ctime_ns == handle.st_ctime_ns and original.st_ctime_ns == now.st_ctime_ns
                         and now.st_size == len(data) and current == data, "STATION_PREPARATION_CHANGED")

        disabled = read("station.json", FRAME_LIMIT)
        pending = read("pending-station.json", FRAME_LIMIT)
        settings, _ = _pending_station_v1(disabled, pending)
        recipient = Ed25519PrivateKey.from_private_bytes(read("recipient.ed25519", 32))
        _require(recipient.public_key().public_bytes_raw().hex() == settings["recipient_key"],
                 "STATION_REHEARSAL_KEY_MISMATCH")
        yield pending, settings, recipient, check


def _station_prepare_custody_v1(directory):
    custody = directory / "custody"
    parent = custody.stat()
    _require(custody.resolve(strict=True) == custody and stat.S_ISDIR(parent.st_mode)
             and parent.st_uid == os.geteuid() and not parent.st_mode & 0o077, "RECEIPT_STORAGE_NOT_PRIVATE")
    return custody, parent


def _station_prepare_storage_v1(directory, pending, settings, recipient, check):
    custody, parent = _station_prepare_custody_v1(directory)
    check()
    fresh = custody / settings["fixture"]
    fresh.mkdir(mode=0o700, exist_ok=False)
    ledger = fresh / "rehearsal.sqlite"
    ledger.touch(mode=0o600, exist_ok=False)
    binding = _initialize_station_binding_v1(ledger, pending, recipient, "receiver")
    check()
    _require(os.path.samestat(parent, custody.stat()), "STATION_PREPARATION_CHANGED")
    return binding


def prepare_station_receiver_v1():
    """Legacy local console entry. The Hello deployment retires this entry."""
    _station_preparation_identity_v1()
    directory = _STATION_PREPARE_STATE

    def check_console():
        for path in (_STATION_PREPARE_HELLO_GRANT.parent, directory / "prepare-claims"):
            try:
                path.lstat()
            except FileNotFoundError:
                continue
            raise TreasuryTransportError("STATION_PREPARATION_HELLO_REQUIRED")

    check_console()
    with _station_preparation_inputs_v1(directory) as (pending, settings, recipient, check):
        def current():
            check_console()
            check()

        return _station_prepare_storage_v1(directory, pending, settings, recipient, current)


def _station_confirmation_facts_v1(raw, source, settings, scope):
    facts = _verified(raw, "station_rehearsal_confirmation", source)
    _exact(facts, scope, _STATION_CONFIRMATION_FIELDS)
    process = facts["process"]
    _require(type(process) is str and len(process) == 32 and all(c in "0123456789abcdef" for c in process)
             and _nonce(facts["preview_ref"]) and _nonce(facts["assertion_fingerprint"])
             and type(facts["expires_ns"]) is int and settings["issued_ns"] < facts["expires_ns"] <= settings["expires_ns"],
             "STATION_REHEARSAL_CONFIRMATION_INVALID")
    return facts


def _station_commissioning_intent_v1(raw, source, scope):
    _require(type(raw) is bytes and 0 < len(raw) < FRAME_LIMIT, "STATION_COMMISSIONING_INTENT_REQUIRED")
    facts = _verified(raw, "station_commissioning_intent", source)
    _exact(facts, {"schema_id": _COMMISSIONING_INTENT_SCHEMA, "role": "source",
                   "assignment": scope["assignment"], "configuration_fingerprint": scope["configuration_fingerprint"]},
           ("intent",))
    _require(type(facts["intent"]) is str and facts["intent"] in _COMMISSIONING_INTENTS,
             "STATION_COMMISSIONING_INTENT_INVALID")
    return facts


_STATION_PREPARE_HELLO_SCHEMA = "QTT_L09_STATION_PREPARE_HELLO_AUTHORIZATION_V1"
_STATION_PREPARE_HELLO_PURPOSE = "BOTTOMA_PREPARE_RECEIVER_ONCE"
_STATION_PREPARE_HELLO_ORIGIN = "https://localhost"
_STATION_PREPARE_HELLO_RP = "localhost"
_STATION_PREPARE_HELLO_CLOCK_SKEW_NS = 2_000_000_000
_STATION_PREPARE_HELLO_BINDINGS = (
    "schema_version", "purpose", "role", "assignment", "fixture", "configuration_fingerprint",
    "source_intent_fingerprint", "release_digest", "grant_ref",
)
_STATION_PREPARE_HELLO_RESPONSE_FIELDS = ("credential_id", "client_data", "authenticator_data", "signature")


def _station_prepare_hello_b64_v1(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _station_prepare_hello_unb64_v1(value, minimum, maximum):
    _require(type(value) is str and 0 < len(value) <= (maximum * 4 + 2) // 3,
             "STATION_PREPARATION_HELLO_ENCODING_INVALID")
    raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    _require(minimum <= len(raw) <= maximum and _station_prepare_hello_b64_v1(raw) == value,
             "STATION_PREPARATION_HELLO_ENCODING_INVALID")
    return raw


def _station_prepare_hello_public_key_v1(grant):
    return ec.EllipticCurvePublicNumbers(int(grant["public_key_x"], 16), int(grant["public_key_y"], 16),
                                         ec.SECP256R1()).public_key()


def _station_prepare_hello_grant_v1(grant_wire, pending, intent_wire, release_digest):
    """Validate the narrow protected owner grant and the exact signed source intent."""
    _require(type(grant_wire) is bytes and 0 < len(grant_wire) <= FRAME_LIMIT and _nonce(release_digest),
             "STATION_PREPARATION_HELLO_GRANT_INVALID")
    parsed = _station_rehearsal_manifest_v1(pending)
    _require(parsed is not None, "STATION_PREPARATION_HELLO_GRANT_INVALID")
    settings, scope = parsed
    _station_rehearsal_current_v1(settings)
    source = Ed25519PublicKey.from_public_bytes(bytes.fromhex(settings["source_key"]))
    _station_commissioning_intent_v1(intent_wire, source, scope)
    grant = json.loads(grant_wire)
    _require(type(grant) is dict and _canonical(grant) == grant_wire, "STATION_PREPARATION_HELLO_GRANT_INVALID")
    _exact(grant, {"schema_version": _STATION_PREPARE_HELLO_SCHEMA, "state": "ACTIVE",
                   "purpose": _STATION_PREPARE_HELLO_PURPOSE, "role": "receiver",
                   "assignment": scope["assignment"], "fixture": scope["fixture"],
                   "configuration_fingerprint": scope["configuration_fingerprint"],
                   "source_intent_fingerprint": fingerprint_v1(intent_wire), "release_digest": release_digest,
                   "enrollment_ref": settings["enrollment_ref"], "owner_ref": settings["owner_ref"]},
           ("grant_ref", "credential_id", "public_key_x", "public_key_y", "backup_eligible", "counter_floor",
            "issued_ns", "expires_ns"))
    _require(all(_nonce(grant[key]) for key in ("grant_ref", "public_key_x", "public_key_y"))
             and type(grant["backup_eligible"]) is bool and type(grant["counter_floor"]) is int
             and 0 <= grant["counter_floor"] <= 2**32 - 1
             and type(grant["issued_ns"]) is int and type(grant["expires_ns"]) is int
             and settings["issued_ns"] <= grant["issued_ns"] <= time.time_ns() < grant["expires_ns"]
             <= settings["expires_ns"], "STATION_PREPARATION_HELLO_GRANT_INVALID")
    _station_prepare_hello_unb64_v1(grant["credential_id"], 1, 1024)
    _station_prepare_hello_public_key_v1(grant)
    return grant


def _station_prepare_hello_bindings_v1(grant, grant_wire):
    return {**{field: grant[field] for field in _STATION_PREPARE_HELLO_BINDINGS},
            "authorization_fingerprint": fingerprint_v1(grant_wire)}


def _station_prepare_hello_remote_current_v1(issued_ns, expires_ns):
    now = time.time_ns()
    _require(type(issued_ns) is int and type(expires_ns) is int and now < expires_ns
             and issued_ns <= now + _STATION_PREPARE_HELLO_CLOCK_SKEW_NS
             and 0 < expires_ns - issued_ns <= _WINDOW_NS, "WINDOW_CLOSED")


def _station_prepare_hello_challenge_facts_v1(challenge_wire, recipient_public_key, pending, intent_wire,
                                              release_digest, grant_wire):
    grant = _station_prepare_hello_grant_v1(grant_wire, pending, intent_wire, release_digest)
    settings, _ = _station_rehearsal_manifest_v1(pending)
    _require(recipient_public_key.public_bytes_raw().hex() == settings["recipient_key"],
             "STATION_REHEARSAL_KEY_MISMATCH")
    facts = _verified(challenge_wire, "station_prepare_hello_challenge", recipient_public_key)
    _exact(facts, _station_prepare_hello_bindings_v1(grant, grant_wire), ("receiver_nonce", "issued_ns", "expires_ns"))
    _require(_nonce(facts["receiver_nonce"]) and type(facts["issued_ns"]) is int and type(facts["expires_ns"]) is int
             and grant["issued_ns"] <= facts["issued_ns"] < facts["expires_ns"] <= grant["expires_ns"],
             "STATION_PREPARATION_HELLO_CHALLENGE_INVALID")
    _station_prepare_hello_remote_current_v1(facts["issued_ns"], facts["expires_ns"])
    return facts


def _station_prepare_hello_client_data_v1(challenge_wire):
    challenge = bytes.fromhex(fingerprint_v1(b"QTT/L09/BOTTOMA/PREPARE_HELLO/CHALLENGE/V1\0" + challenge_wire))
    return json.dumps({"type": "webauthn.get", "challenge": _station_prepare_hello_b64_v1(challenge),
                       "origin": _STATION_PREPARE_HELLO_ORIGIN, "crossOrigin": False},
                      separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _station_prepare_hello_assertion_v1(raw):
    _require(raw.operation == "GET", "STATION_PREPARATION_HELLO_ASSERTION_INVALID")
    return _canonical({"credential_id": _station_prepare_hello_b64_v1(raw.key_id),
                       "client_data": _station_prepare_hello_b64_v1(raw.client_data),
                       "authenticator_data": _station_prepare_hello_b64_v1(raw.authenticator_data),
                       "signature": _station_prepare_hello_b64_v1(raw.signature)})


def _station_prepare_hello_response_v1(assertion_wire):
    _require(type(assertion_wire) is bytes and 0 < len(assertion_wire) < FRAME_LIMIT,
             "STATION_PREPARATION_HELLO_ASSERTION_INVALID")
    response = json.loads(assertion_wire)
    _require(type(response) is dict and set(response) == set(_STATION_PREPARE_HELLO_RESPONSE_FIELDS)
             and _canonical(response) == assertion_wire, "STATION_PREPARATION_HELLO_ASSERTION_INVALID")
    return (_station_prepare_hello_unb64_v1(response["credential_id"], 1, 1024),
            _station_prepare_hello_unb64_v1(response["client_data"], 1, 512),
            _station_prepare_hello_unb64_v1(response["authenticator_data"], 37, 37),
            _station_prepare_hello_unb64_v1(response["signature"], 8, 72))


def _verify_station_prepare_hello_assertion_v1(assertion_wire, challenge_wire, grant):
    credential_id, client_data, authenticator_data, signature = _station_prepare_hello_response_v1(assertion_wire)
    flags = authenticator_data[32]
    counter = int.from_bytes(authenticator_data[33:], "big")
    _require(credential_id == _station_prepare_hello_unb64_v1(grant["credential_id"], 1, 1024)
             and client_data == _station_prepare_hello_client_data_v1(challenge_wire)
             and authenticator_data[:32] == sha256(_STATION_PREPARE_HELLO_RP.encode("ascii")).digest()
             and flags & 0x05 == 0x05 and flags & ~0x1d == 0 and bool(flags & 0x08) is grant["backup_eligible"]
             and (not flags & 0x10 or bool(flags & 0x08))
             and (counter > grant["counter_floor"] or counter == grant["counter_floor"] == 0),
             "STATION_PREPARATION_HELLO_ASSERTION_INVALID")
    try:
        key = _station_prepare_hello_public_key_v1(grant)
        key.verify(signature, authenticator_data + sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise TreasuryTransportError("STATION_PREPARATION_HELLO_ASSERTION_INVALID") from None
    return counter


def _station_prepare_hello_result_facts_v1(result_wire, recipient_public_key, challenge_wire, assertion_wire):
    challenge = _verified(challenge_wire, "station_prepare_hello_challenge", recipient_public_key)
    _station_prepare_hello_remote_current_v1(challenge["issued_ns"], challenge["expires_ns"])
    _, client_data, authenticator_data, _ = _station_prepare_hello_response_v1(assertion_wire)
    _require(client_data == _station_prepare_hello_client_data_v1(challenge_wire),
             "STATION_PREPARATION_HELLO_RESULT_INVALID")
    facts = _verified(result_wire, "station_prepare_hello_result", recipient_public_key)
    _exact(facts, {**challenge, "state": "PREPARED", "challenge_fingerprint": fingerprint_v1(challenge_wire),
                   "assertion_fingerprint": fingerprint_v1(assertion_wire),
                   "counter": int.from_bytes(authenticator_data[33:], "big")},
           ("claim_fingerprint", "station_binding_fingerprint", "prepared_ns"))
    _require(_nonce(facts["claim_fingerprint"]) and _nonce(facts["station_binding_fingerprint"])
             and type(facts["prepared_ns"]) is int and challenge["issued_ns"] <= facts["prepared_ns"]
             < challenge["expires_ns"], "STATION_PREPARATION_HELLO_RESULT_INVALID")
    return facts


@contextmanager
def _hold_station_prepare_hello_grant_v1(path):
    group = os.getegid()
    _require(group != 0, "STATION_PREPARATION_HELLO_GRANT_UNPROTECTED")

    def protected_stat():
        for parent in path.parent.parents:
            state = parent.lstat()
            _require(stat.S_ISDIR(state.st_mode) and state.st_uid == state.st_gid == 0
                     and not state.st_mode & 0o022, "STATION_PREPARATION_HELLO_GRANT_UNPROTECTED")
        directory = path.parent.lstat()
        _require(stat.S_ISDIR(directory.st_mode) and directory.st_uid == 0 and directory.st_gid == group
                 and stat.S_IMODE(directory.st_mode) == 0o750, "STATION_PREPARATION_HELLO_GRANT_UNPROTECTED")
        state = path.lstat()
        _require(stat.S_ISREG(state.st_mode) and state.st_nlink == 1 and state.st_uid == 0 and state.st_gid == group
                 and stat.S_IMODE(state.st_mode) == 0o640 and 0 < state.st_size <= FRAME_LIMIT,
                 "STATION_PREPARATION_HELLO_GRANT_UNPROTECTED")
        return state

    initial = protected_stat()
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(descriptor, "rb") as stream:
        grant_wire = stream.read(FRAME_LIMIT + 1)

        def current():
            stream.seek(0)
            same_bytes = stream.read(FRAME_LIMIT + 1) == grant_wire
            opened, named = os.fstat(stream.fileno()), protected_stat()
            _require(same_bytes and initial.st_size == len(grant_wire)
                     and os.path.samestat(initial, opened) and os.path.samestat(initial, named)
                     and initial.st_ctime_ns == opened.st_ctime_ns == named.st_ctime_ns,
                     "STATION_PREPARATION_HELLO_GRANT_WITHDRAWN")

        current()
        yield grant_wire, current


@contextmanager
def _station_prepare_hello_claims_v1(path):
    _require(path.resolve(strict=True) == path, "STATION_PREPARATION_HELLO_CLAIMS_UNPROTECTED")
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        initial = os.fstat(descriptor)

        def current():
            named = path.lstat()
            _require(stat.S_ISDIR(named.st_mode) and named.st_uid == os.geteuid()
                     and stat.S_IMODE(named.st_mode) == 0o700 and path.resolve(strict=True) == path
                     and os.path.samestat(initial, named), "STATION_PREPARATION_HELLO_CLAIMS_UNPROTECTED")

        current()
        yield descriptor, current
    finally:
        os.close(descriptor)


def _station_prepare_hello_require_unspent_v1(claim_directory, fixture):
    for suffix in ("claim", "result"):
        try:
            os.stat(f"{fixture}.{suffix}", dir_fd=claim_directory, follow_symlinks=False)
        except FileNotFoundError:
            continue
        raise TreasuryTransportError("STATION_PREPARATION_HELLO_ALREADY_CONSUMED")


def _station_prepare_hello_retain_v1(claim_directory, fixture, purpose, wire):
    name = f"{fixture}.{purpose}"
    flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        descriptor = os.open(name, flags, 0o600, dir_fd=claim_directory)
    except FileExistsError:
        raise TreasuryTransportError("STATION_PREPARATION_HELLO_ALREADY_CONSUMED") from None
    # Preserve even an incomplete file. A fresh release or grant cannot reset the fixture's claim.
    with os.fdopen(descriptor, "w+b") as stream:
        state = os.fstat(stream.fileno())
        _require(stat.S_ISREG(state.st_mode) and state.st_nlink == 1 and state.st_uid == os.geteuid()
                 and stat.S_IMODE(state.st_mode) == 0o600, "STATION_PREPARATION_HELLO_CLAIMS_UNPROTECTED")
        _write(stream, wire)
        os.fsync(stream.fileno())
        os.fsync(claim_directory)
        stream.seek(0)
        named = os.stat(name, dir_fd=claim_directory, follow_symlinks=False)
        _require(stream.read(len(wire) + 1) == wire and os.path.samestat(state, named) and named.st_nlink == 1,
                 "STATION_PREPARATION_HELLO_CLAIM_READBACK_FAILED")


def _station_prepare_hello_sync_binding_v1(directory, fixture):
    custody = directory / "custody"
    for path in (custody / fixture, custody):
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


@contextmanager
def _station_prepare_hello_watchdog_v1(deadline_ns):
    remaining = (deadline_ns - time.monotonic_ns()) / 1_000_000_000
    _require(remaining > 0, "WINDOW_CLOSED")
    watchdog = threading.Timer(remaining, os._exit, args=(124,))
    watchdog.daemon = True
    watchdog.start()
    try:
        yield
    finally:
        watchdog.cancel()
        watchdog.join(timeout=0.1)


def _serve_station_prepare_hello_streams_v1(directory, release_digest, grant_wire, claim_directory,
                                            check_authorization, incoming, outgoing):
    with _station_preparation_inputs_v1(directory) as (pending, settings, recipient, check_inputs):
        intent_wire = _read_line(incoming)
        grant = _station_prepare_hello_grant_v1(grant_wire, pending, intent_wire, release_digest)
        fixture = grant["fixture"]
        _station_prepare_hello_require_unspent_v1(claim_directory, fixture)
        custody, initial_custody = _station_prepare_custody_v1(directory)
        try:
            (custody / fixture).lstat()
        except FileNotFoundError:
            pass
        else:
            raise TreasuryTransportError("STATION_FRESH_STORAGE_REQUIRED")
        issued_ns = time.time_ns()
        _require(grant["issued_ns"] <= issued_ns < grant["expires_ns"], "WINDOW_CLOSED")
        expires_ns = min(grant["expires_ns"], issued_ns + _WINDOW_NS)
        deadline_ns = time.monotonic_ns() + expires_ns - issued_ns
        facts = {**_station_prepare_hello_bindings_v1(grant, grant_wire), "receiver_nonce": secrets.token_hex(32),
                 "issued_ns": issued_ns, "expires_ns": expires_ns}
        challenge = _signed("station_prepare_hello_challenge", facts, recipient)

        def current():
            check_inputs()
            check_authorization()
            _, current_custody = _station_prepare_custody_v1(directory)
            _require(os.path.samestat(initial_custody, current_custody), "STATION_PREPARATION_CHANGED")
            _require(issued_ns <= time.time_ns() < expires_ns and time.monotonic_ns() < deadline_ns,
                     "WINDOW_CLOSED")

        with _station_prepare_hello_watchdog_v1(deadline_ns):
            current()
            _write_line(outgoing, challenge)
            assertion = _read_line(incoming)
            _require(incoming.read(1) == b"", "STATION_PREPARATION_HELLO_TRAILING_INPUT")
            current()
            counter = _verify_station_prepare_hello_assertion_v1(assertion, challenge, grant)
            deadline_ns = min(deadline_ns, time.monotonic_ns() + _CANDIDATE_WORKER_SECONDS * 1_000_000_000)
            assertion_facts = {**facts, "challenge_fingerprint": fingerprint_v1(challenge),
                               "assertion_fingerprint": fingerprint_v1(assertion), "counter": counter}
            with _station_prepare_hello_watchdog_v1(deadline_ns):
                current()
                claim = _signed("station_prepare_hello_claim", assertion_facts, recipient)
                _station_prepare_hello_retain_v1(claim_directory, fixture, "claim", claim)
                current()
                binding = _station_prepare_storage_v1(directory, pending, settings, recipient, current)
                _station_prepare_hello_sync_binding_v1(directory, fixture)
                current()
                result = _signed("station_prepare_hello_result", {**assertion_facts, "state": "PREPARED",
                                 "claim_fingerprint": fingerprint_v1(claim), "station_binding_fingerprint": binding,
                                 "prepared_ns": time.time_ns()}, recipient)
                _station_prepare_hello_retain_v1(claim_directory, fixture, "result", result)
                current()
                _write_line(outgoing, result)


def serve_station_prepare_hello_v1(release_digest, incoming, outgoing):
    """Run one fixed preparation through the verified local system-manager unit."""
    _station_preparation_identity_v1()
    invocation = os.environ.get("INVOCATION_ID", "")
    _require(os.getppid() == 1 and not any(os.isatty(fd) for fd in (0, 1, 2))
             and not any(name in os.environ for name in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY"))
             and len(invocation) == 32 and all(char in "0123456789abcdef" for char in invocation)
             and os.environ.get("SYSTEMD_EXEC_PID") == str(os.getpid()), "WRONG_STATION_PREPARATION_HELLO_UNIT")
    with Path("/proc/self/cgroup").open("r", encoding="ascii") as cgroup:
        _require(cgroup.read(4096).splitlines() == ["0::/system.slice/" + _STATION_PREPARE_HELLO_UNIT],
                 "WRONG_STATION_PREPARATION_HELLO_UNIT")
    directory = _STATION_PREPARE_STATE
    with (_hold_station_prepare_hello_grant_v1(_STATION_PREPARE_HELLO_GRANT) as (grant_wire, check_grant),
          _station_prepare_hello_claims_v1(directory / "prepare-claims") as (claim_directory, check_claims)):
        def check_authorization():
            check_grant()
            check_claims()

        _serve_station_prepare_hello_streams_v1(directory, release_digest, grant_wire, claim_directory,
                                                check_authorization, incoming, outgoing)


class _CommissioningPayloadWitnessV1:
    """A worker-local sequence of native returns. Each event accounts for at least one byte."""

    def __init__(self):
        self.sequence = 0
        self.phases = {phase: {"observed_bytes": 0, "events": [], "invocation_state": "unstarted",
                               "invocation_sequence": None, "end_sequence": None, "uncertain": False}
                       for phase in ("release_frame", "request_body")}
        self.expected = {"release_frame": None, "request_body": len(SYNTHETIC_CANDIDATE_REQUEST_V1)}

    def next(self):
        self.sequence += 1
        return self.sequence

    def begin(self, phase, size):
        record = self.phases[phase]
        _require(record["invocation_state"] == "unstarted" and self.expected[phase] == size,
                 "STATION_COMMISSIONING_OBSERVER_UNVERIFIED")
        record["invocation_sequence"] = self.next()
        record["invocation_state"] = "active"

    def uncertain(self, phase):
        self.phases[phase]["uncertain"] = True

    def returned(self, phase, count, pending):
        record = self.phases[phase]
        if (type(count) is not int or not 0 <= count <= pending
                or record["observed_bytes"] + count > self.expected[phase]):
            self.uncertain(phase)
            raise TreasuryTransportError("STATION_COMMISSIONING_OBSERVER_UNVERIFIED")
        if count:
            record["events"].append({"sequence": self.next(), "phase": phase, "bytes": count})
            record["observed_bytes"] += count

    def finish(self, phase):
        record = self.phases[phase]
        _require(record["observed_bytes"] == self.expected[phase] and not record["uncertain"],
                 "STATION_COMMISSIONING_OBSERVER_UNVERIFIED")
        record["invocation_state"] = "finished"

    def finish_invocation(self, phase):
        record = self.phases[phase]
        if record["invocation_state"] == "active":
            record["invocation_state"] = "interrupted"
        record["end_sequence"] = self.next()

    def report(self, phase, reaped):
        record = self.phases.get(phase)
        if record is None:
            return {"count_state": "unknown", "observed_bytes": 0, "events": [], "invocation_sequence": None,
                    "invocation_state": "unknown", "end_sequence": None}
        return {"count_state": "complete" if reaped and not record["uncertain"] else "unknown",
                **{name: value for name, value in record.items() if name != "uncertain"}}

    def fully_written(self):
        return (self.phases.keys() == {"release_frame", "request_body"}
                and all(record["invocation_state"] == "finished" and not record["uncertain"]
                        and record["observed_bytes"] == self.expected[phase]
                        for phase, record in self.phases.items()))


def _serve_rehearsal_receiver_streams_v1(read, ledger_resolver, incoming, outgoing):
    """Serve only the protected assignment and produce the fixed reply in this process."""
    raw = read("station.json", FRAME_LIMIT)
    manifest = _station_rehearsal_manifest_v1(raw)
    _require(manifest is not None, "STATION_REHEARSAL_WITHDRAWN")
    settings, scope = manifest
    source = Ed25519PublicKey.from_public_bytes(bytes.fromhex(settings["source_key"]))
    opened = _verified(_read_line(incoming), "station_rehearsal_open", source)
    _exact(opened, scope, ("role", "source_nonce"))
    role = opened["role"]
    _require(type(role) is str and role in {"exchange", "annotation", "audit"} and _nonce(opened["source_nonce"]),
             "STATION_REHEARSAL_OPERATION_INVALID")
    recipient = Ed25519PrivateKey.from_private_bytes(read("recipient.ed25519", 32))
    _require(recipient.public_key().public_bytes_raw().hex() == settings["recipient_key"],
             "STATION_REHEARSAL_KEY_MISMATCH")
    peer = _Peer(recipient, source, ledger_resolver(settings["fixture"]))
    _station_ledger_binding_v1(peer, scope, "receiver")

    def current():
        _require(read("station.json", FRAME_LIMIT) == raw, "STATION_REHEARSAL_WITHDRAWN")
        _station_ledger_binding_v1(peer, scope, "receiver")
        if role != "audit":
            _station_rehearsal_current_v1(settings)

    def check_release():
        current()
        _current(offer["expires_ns"])

    current()
    if role != "exchange":
        _serve_candidate_status_v1(peer, scope, incoming, outgoing, (role,),
                                   expected_response=SYNTHETIC_CANDIDATE_REPLY_V1, current=current)
        return

    confirmation = _read_line(incoming)
    approved = _station_confirmation_facts_v1(confirmation, source, settings, scope)
    _current(approved["expires_ns"])
    _require(_read_record(peer.ledger, "receiver_claim") is None, "RECEIPT_ALREADY_EXISTS_OR_UNAVAILABLE")
    challenge = {**scope, "receiver_nonce": secrets.token_hex(32)}
    current()
    _write_line(outgoing, _signed("station_rehearsal_challenge", {**challenge, "source_nonce": opened["source_nonce"],
                               "confirmation_fingerprint": fingerprint_v1(confirmation)}, recipient))
    offer = _verified(_read_line(incoming), "synthetic_candidate_offer", source)
    _exact(offer, {**challenge, "endorsement_fingerprint": fingerprint_v1(raw),
                   "execution_fingerprint": fingerprint_v1(confirmation)}, ("dispatch", "expires_ns"))
    _require(_nonce(offer["dispatch"]) and type(offer["expires_ns"]) is int
             and offer["expires_ns"] <= approved["expires_ns"], "INVALID_CANDIDATE_OFFER")
    check_release()
    ready = _signed("synthetic_candidate_ready", offer, recipient)
    _record(peer.ledger, "receiver_claim", ready)
    check_release()
    _write_line(outgoing, ready)
    _serve_candidate_status_v1(peer, scope, incoming, outgoing, ("ready",), current=check_release)

    release = _verified(_read_line(incoming), "synthetic_candidate_release", source)
    _exact(release, _candidate_release_facts_v1(offer))
    check_release()
    request = _read_exact(incoming, release["length"])
    _require(request == SYNTHETIC_CANDIDATE_REQUEST_V1, "WRONG_STATION_REHEARSAL_INPUT")
    check_release()
    _record(peer.ledger, "receiver_body", _signed("synthetic_candidate_body", release, recipient))
    response = SYNTHETIC_CANDIDATE_REPLY_V1
    result = _signed("synthetic_candidate_result", _candidate_result_facts_v1(release, response), recipient)
    check_release()
    _record(peer.ledger, "receiver_response", response)
    check_release()
    _record(peer.ledger, "receiver_result", result)
    check_release()
    _write_line(outgoing, result)
    check_release()
    _write(outgoing, response)
    _serve_candidate_status_v1(peer, scope, incoming, outgoing, ("release",),
                               expected_response=response, current=check_release)


class _StationTreasuryHandoffV1(SyntheticTreasuryHandoffV1):
    """The fixed candidate exchange with enrolled station custody and no supplied reply."""

    _signed_status_lifetime_ns = 1_900_000_000
    _observes_payload = True

    def __init__(self, controller, custody):
        from .treasury_receiver_authority import _StationRehearsalArgvV1

        raw, source_bytes, ledger, self._argv, intent = custody
        _require(type(self._argv) is _StationRehearsalArgvV1 and self._argv.root is controller._root
                 and tuple(name for name, _ in self._argv.pins) == ("known_hosts", "ssh-identity")
                 and all(_nonce(value) for _, value in self._argv.pins), "STATION_REHEARSAL_TRANSPORT_UNVERIFIED")
        manifest = _station_rehearsal_manifest_v1(raw)
        _require(manifest is not None, "STATION_REHEARSAL_WITHDRAWN")
        self._settings, self._scope = manifest
        root = controller._root
        _require((self._settings["enrollment_ref"], self._settings["owner_ref"], self._settings["approval_sid"])
                 == (root.enrollment.enrollment_ref, root.enrollment.owner_ref, root.sid)
                 and root.enrollment.root_state == "ACTIVE", "STATION_REHEARSAL_ENROLLMENT_MISMATCH")
        source = Ed25519PrivateKey.from_private_bytes(source_bytes)
        recipient = Ed25519PublicKey.from_public_bytes(bytes.fromhex(self._settings["recipient_key"]))
        _require(source.public_key().public_bytes_raw().hex() == self._settings["source_key"],
                 "STATION_REHEARSAL_KEY_MISMATCH")
        self._intent = _station_commissioning_intent_v1(intent, source.public_key(), self._scope)["intent"]
        self._intent_wire = intent
        self._intent_fingerprint = fingerprint_v1(intent)
        self._intent_identity = self._argv.commissioning_intent_identity
        _require(self._argv.commissioning_intent_fingerprint == self._intent_fingerprint,
                 "STATION_COMMISSIONING_INTENT_CHANGED")
        self._authority = controller._authority
        self._controller = controller
        self._source_ledger = ledger
        self._peer = _Peer(source, recipient, ledger)
        self._source_binding = _station_ledger_binding_v1(self._peer, self._scope, "source")
        self._endorsement = raw
        self._execution = _read_record(ledger, "source_confirmation")
        self._response = SYNTHETIC_CANDIDATE_REPLY_V1
        self._reply_limit = REPLY_LIMIT
        self._binding = {"input_fingerprint": fingerprint_v1(SYNTHETIC_CANDIDATE_REQUEST_V1),
                         "expires_ns": self._settings["expires_ns"]}
        self._number = {**_CANDIDATE_CITATION, "literal_start_byte": _CANDIDATE_SOURCE.rindex(b" ") + 1,
                        "literal_end_byte": len(_CANDIDATE_SOURCE) - 1, "numeric_quote": "7.250",
                        "unit": "PERCENT", "basis": "ORIGINAL_FIXED_SPREAD"}
        self._owner_action = None
        self._claim_custody_unknown = self._consumed = False
        self._offer_expires_ns = self._publication_proof = None
        self._withdrawn = threading.Event()
        self._status_slot = threading.Lock()
        self._selected_preview = None
        self._hello_wire = _read_record(ledger, "source_commissioning_hello")
        self._payload_observer = _CommissioningPayloadWitnessV1()
        self._ready_proof = self._ready_verified_sequence = self._stop_sequence = None
        self._release_proof = self._failure_audit = self._restart_audit = None
        self._exchange_exit = self._failure_audit_exit = self._restart_audit_exit = None
        self._exchange_reaped = self._transport_released = False
        self._custody_exit_unverified = False
        self._visibility_state, self._visibility_sequence, self._exposure = "absent", None, False
        self._attempt_started = self._attempt_proof_written = self._attempt_finalized = False
        self._active_audit = self._reconciled_proof = self._annotation_proof = None
        self._attempt_proof_fingerprint = None
        self._attempt_pending_witness = None
        self._annotation_attempted = False
        self._failure_audit_attempted = self._failure_audit_cleanup = self._restart_audit_cleanup = False
        self._source_custody_identity = self._argv.source_custody_identity

    @contextmanager
    def _write_custody_v1(self):
        from .treasury_receiver_authority import _station_rehearsal_custody_v1

        entered = False
        body_error = None
        try:
            with _station_rehearsal_custody_v1(self._controller._root) as custody:
                entered = True
                try:
                    _require(custody is not None, "STATION_REHEARSAL_WITHDRAWN")
                    raw, private_key, ledger, argv, intent = custody
                    _require(type(argv) is type(self._argv) and argv.root is self._controller._root
                             and (raw, ledger, argv, argv.path, argv.pins) ==
                             (self._endorsement, self.source_ledger, self._argv, self._argv.path, self._argv.pins)
                             and argv.commissioning_intent_identity == self._intent_identity
                             and argv.commissioning_intent_fingerprint == self._intent_fingerprint
                             and argv.source_custody_identity == self._source_custody_identity
                             and intent == self._intent_wire
                             and private_key == self._peer.signing_key.private_bytes_raw(),
                             "STATION_REHEARSAL_CUSTODY_CHANGED")
                    _require(_station_ledger_binding_v1(self._peer, self._scope, "source") == self._source_binding,
                             "STATION_REHEARSAL_CUSTODY_CHANGED")
                    yield
                except BaseException as exc:
                    body_error = exc
                    raise
        except BaseException as exc:
            if entered and exc is not body_error:
                self._custody_exit_unverified = True
            if isinstance(exc, (OSError, RuntimeError)):
                raise TreasuryTransportError("STATION_REHEARSAL_CUSTODY_UNVERIFIED") from exc
            raise

    def _wait_reason_v1(self):
        if self._controller._closed or (self._owner_action is not None and self._owner_action.cancelled.is_set()):
            return "TREASURY_ACTION_CANCELLED"
        if self._withdrawn.is_set():
            return "STATION_REHEARSAL_WITHDRAWN"
        return None

    def _current_owner_v1(self):
        from ..stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError

        controller, authority = self._controller, self._authority
        reason = self._wait_reason_v1()
        _require(reason is None, reason)
        _require(authority is controller._authority and authority._root is controller._root
                 and not controller._closed and not authority._stopped and not controller._root.closed
                 and controller._source_preparation is None and authority._pending is None
                 and authority._completion_pending is None and authority._head is None and authority._selected_scope is None
                 and authority._public_configuration is None and controller._root.public_configuration is None,
                 "STATION_REHEARSAL_SOURCE_NOT_CURRENT")
        _require(self._owner_action is None or controller._treasury_action is self._owner_action,
                 "STATION_REHEARSAL_SOURCE_NOT_CURRENT")
        try:
            authority._live_v1()
        except ComputationControlPlaneError as exc:
            raise TreasuryTransportError("STATION_REHEARSAL_SOURCE_NOT_CURRENT") from exc

    def _current_v1(self):
        self._current_owner_v1()
        _station_rehearsal_current_v1(self._settings)
        with self._write_custody_v1():
            withdrawal = _read_record(self.source_ledger, "source_withdrawal")
            if withdrawal is not None:
                self._withdrawn.set()
                _exact(_verified(withdrawal, "station_rehearsal_withdrawal", self._peer.signing_key.public_key()),
                       self._scope)
                raise TreasuryTransportError("STATION_REHEARSAL_WITHDRAWN")
            _require(_read_record(self.source_ledger, "source_confirmation") == self._execution,
                     "STATION_REHEARSAL_CONFIRMATION_CHANGED")
            if self._execution is not None:
                confirmed = _station_confirmation_facts_v1(self._execution, self._peer.signing_key.public_key(),
                                                            self._settings, self._scope)
                _current(confirmed["expires_ns"])
                if self._selected_preview is not None:
                    self._bound_preview_v1(self._owner_action, confirmed["preview_ref"])
                self._read_hello_v1()
        return self._number

    def _remaining_v1(self, limit_ns):
        wall, mono = self._authority._live_v1()
        return min(limit_ns, self._authority._deadline - mono,
                   (self._authority._expires - wall) // timedelta(microseconds=1) * 1_000,
                   self._settings["expires_ns"] - time.time_ns())

    def preview_v1(self):
        self._current_v1()
        remaining = self._remaining_v1(_WINDOW_NS)
        _require(remaining > 0, "STATION_REHEARSAL_EXPIRED")
        return {**{key: self._scope[key] for key in ("assignment", "fixture", "recipient", "candidate", "mode")},
                "input_fingerprint": self._binding["input_fingerprint"],
                "commissioning_intent": self._intent, "commissioning_intent_fingerprint": self._intent_fingerprint,
                "source_cutoff": None, "advisory_cutoff": None, "expires_ns": time.time_ns() + remaining,
                "limits": MappingProxyType({"request_body_bytes": len(SYNTHETIC_CANDIDATE_REQUEST_V1),
                                            "reply_body_bytes": self._reply_limit,
                                            "worker_seconds": _CANDIDATE_WORKER_SECONDS, "model_calls": 0,
                                            "model_loads": 0, "generated_tokens": 0, "external_fees_usd": 0}),
                "receipt_destination": f"QTT::L09::STATION_REHEARSAL_CUSTODY::{self._scope['fixture']}",
                "eligibility": "One fixed rehearsal. Windows Hello is required to confirm this preview."}

    def require_unconsumed_v1(self, action):
        self._current_v1()
        with self._write_custody_v1(), _hold_candidate_heads_v1(self.source_ledger):
            _require(self._owner_action is action and self._execution is None
                     and self._hello_wire is None
                     and _read_record(self.source_ledger, "source_claim") is None
                     and time.time_ns() < action.preview["expires_ns"], "RECEIPT_ALREADY_EXISTS_OR_UNAVAILABLE")
            _require(self._receipt_snapshot_v1() == (("station_binding", fingerprint_v1(self._source_binding)),),
                     "RECEIPT_ALREADY_EXISTS_OR_UNAVAILABLE")
            preview_ref = action.preview["preview_ref"]
            if self._selected_preview is None:
                self._selected_preview = (action, action.preview)
            self._bound_preview_v1(action, preview_ref)

    def _bound_preview_v1(self, action, preview_ref):
        _require(self._selected_preview is not None and self._selected_preview[0] is action
                 and self._selected_preview[1] is action.preview and self._controller._treasury_action is action
                 and action.handoff is self and _nonce(preview_ref) and action.preview["preview_ref"] == preview_ref
                 and action.preview["assignment"] == self._scope["assignment"]
                 and action.preview["commissioning_intent"] == self._intent
                 and action.preview["commissioning_intent_fingerprint"] == self._intent_fingerprint,
                 "STATION_COMMISSIONING_PREVIEW_CHANGED")

    def _hello_facts_v1(self, confirmation):
        source = self._peer.signing_key.public_key()
        _require(source.public_bytes_raw().hex() == self._settings["source_key"], "STATION_REHEARSAL_KEY_MISMATCH")
        facts = _station_confirmation_facts_v1(confirmation, source, self._settings, self._scope)
        preview_ref = facts["preview_ref"]
        custody = [[volume, bytes(file_id).hex()] for volume, file_id in (*self._source_custody_identity, self._intent_identity)]
        return {"assignment": self._scope["assignment"], "intent_fingerprint": self._intent_fingerprint,
                "preview_ref": preview_ref, "operation": "GET", "verification_outcome": "verified",
                "completion_ref_fingerprint": fingerprint_v1(preview_ref.encode("ascii")),
                "assertion_fingerprint": facts["assertion_fingerprint"],
                "custody_fingerprint": fingerprint_v1(_canonical(custody)),
                "confirmation_fingerprint": fingerprint_v1(confirmation)}

    def _read_hello_v1(self):
        wire = _read_record(self.source_ledger, "source_commissioning_hello")
        _require(wire is not None and wire == self._hello_wire
                 and _read_record(self.source_ledger, "source_confirmation") == self._execution,
                 "STATION_COMMISSIONING_HELLO_UNVERIFIED")
        facts = _verified(wire, "station_commissioning_hello", self._peer.signing_key.public_key())
        _exact(facts, self._hello_facts_v1(self._execution))
        return facts

    def confirm_v1(self, action, proof, native_completion_ref):
        self.require_unconsumed_v1(action)
        self._bound_preview_v1(action, native_completion_ref)
        deadline = min(self._deadline_v1(), time.monotonic_ns() + action.preview["expires_ns"] - time.time_ns())
        expires = min(action.preview["expires_ns"], self._settings["expires_ns"],
                      time.time_ns() + deadline - time.monotonic_ns())
        _current(expires)
        signed = _signed("station_rehearsal_confirmation",
                         {**self._scope, "process": self._authority._process_ref,
                          "preview_ref": action.preview["preview_ref"], "expires_ns": expires,
                          "assertion_fingerprint": fingerprint_v1(_canonical(
                              [proof.client_data_b64, proof.authenticator_data_b64, proof.signature_b64]))},
                         self._peer.signing_key)
        with self._write_custody_v1():
            self._current_v1()
            _record(self.source_ledger, "source_confirmation", signed)
            self._execution = signed
            _require(_read_record(self.source_ledger, "source_confirmation") == signed,
                     "STATION_REHEARSAL_CONFIRMATION_CHANGED")
            hello = _signed("station_commissioning_hello", self._hello_facts_v1(signed), self._peer.signing_key)
            _record(self.source_ledger, "source_commissioning_hello", hello)
            self._hello_wire = hello
            self._read_hello_v1()
        self._binding["expires_ns"] = expires
        return deadline

    def withdraw_v1(self):
        with self._authority._lock, self._write_custody_v1():
            self._current_v1()
            self._withdrawn.set()
            _record(self.source_ledger, "source_withdrawal",
                    _signed("station_rehearsal_withdrawal", self._scope, self._peer.signing_key))

    def _before_release_v1(self, channel, proof, frame):
        with _hold_candidate_heads_v1(self.source_ledger):
            self._read_claims_v1(channel)
            _require(_read_record(self.source_ledger, "source_ready") == channel.claims[1],
                     "CANDIDATE_CLAIM_READBACK_FAILED")
            self._current_transaction_v1(channel.deadline_ns)
            proof.current_v1()
            _require(type(self._payload_observer) is _CommissioningPayloadWitnessV1,
                     "STATION_COMMISSIONING_OBSERVER_UNVERIFIED")
            self._ready_proof = proof
            self._ready_verified_sequence = self._payload_observer.next()
            self._payload_observer.expected["release_frame"] = len(frame) + 1
            if self._intent == "STOP_AFTER_READY":
                action = self._owner_action
                _require(channel.process.poll() is None, "CHANNEL_CLOSED")
                _require(action.disposition == "RUNNING" and not action.cancelled.is_set(),
                         "TREASURY_ACTION_CANCELLED")
                self._controller._cancel_treasury_v1("TREASURY_ACTION_CANCELLED")
                _require(action.cancelled.is_set(), "STATION_COMMISSIONING_CANCELLATION_UNVERIFIED")
                self._stop_sequence = self._payload_observer.next()
                raise TreasuryTransportError("TREASURY_ACTION_CANCELLED")

    def _require_release_status_v1(self, ready, proof):
        _require(ready is not None and ready is self._ready_proof and proof.facts["purpose"] == "release"
                 and ready.facts["challenge"] != proof.facts["challenge"], "STATION_COMMISSIONING_RELEASE_UNVERIFIED")
        proof.current_v1()
        self._release_proof = proof

    @staticmethod
    def _child_reaped_v1(channel):
        process = channel.process
        return (type(process.returncode) is int and process.stdin.closed and process.stdout.closed
                and not channel.reader.is_alive())

    def _close_exchange_v1(self, channel):
        try:
            channel.close()
            self._exchange_reaped = self._child_reaped_v1(channel)
            _require(self._exchange_reaped, "SYNTHETIC_CLEANUP_UNVERIFIED")
        finally:
            self._exchange_exit = channel.process.returncode

    def _publish_station_visibility_v1(self, receipt):
        proof = self._publication_proof
        _require(self._intent == "OBSERVE_SUCCESS" and self._transport_released and self._exchange_reaped
                 and self._exchange_exit == 0 and not self._custody_exit_unverified
                 and type(self._payload_observer) is _CommissioningPayloadWitnessV1
                 and self._payload_observer.fully_written()
                 and type(self._ready_proof) is _CandidateStatusV1 and type(proof) is _CandidateStatusV1
                 and proof is self._release_proof,
                 "STATION_COMMISSIONING_OBSERVER_UNVERIFIED")
        with ExitStack() as fence:
            with self._write_custody_v1():
                fence.enter_context(_hold_candidate_heads_v1(self.source_ledger))
                self._read_prepared_release_v1(receipt.dispatch_ref, receipt.terminal_ref, receipt.claim)
                rows = self._commissioning_source_rows_v1()
                exchange = self._exchange_report_v1(receipt, rows)
                self._verify_exchange_report_v1(exchange, before_visibility=True)
                self._require_exchanged_bytes_v1(exchange, rows["source_release"])
                self._read_commissioning_status_material_v1(
                    self._proof_material_v1(ready=self._ready_proof, release=proof), exchange, rows["source_claim"])
                self._current_transaction_v1(self._owner_action.deadline_ns)
                proof.current_v1()
            _require(time.monotonic_ns() < self._owner_action.deadline_ns, "CANDIDATE_TIMEOUT")
            proof.current_v1()
            self._visibility_state = "unknown"
            try:
                super()._make_visible_v1(receipt)
            finally:
                if self._owner_action.receipt is receipt:
                    self._exposure = True
                    self._visibility_state = "present"
                    self._visibility_sequence = self._payload_observer.next()
            _require(self._exposure, "STATION_COMMISSIONING_VISIBILITY_UNVERIFIED")

    @staticmethod
    def _commissioning_rejection_v1(receipt, exc):
        reason = str(exc) if type(exc) is TreasuryTransportError else "STATION_REHEARSAL_CUSTODY_UNVERIFIED"
        if receipt is None:
            return SyntheticTreasuryHandoffReceiptV1("BLOCKED", reason)
        return SyntheticTreasuryHandoffReceiptV1(
            "BLOCKED", reason, receipt.dispatch_ref, receipt.terminal_ref,
            last_proved_stage="VALIDATED" if receipt.disposition == "GROUNDED" else receipt.last_proved_stage,
            delivery=receipt.delivery)

    def _run_v1(self):
        from ..stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError

        failures = (ValueError, TypeError, KeyError, ComputationControlPlaneError, OSError, RuntimeError, sqlite3.Error)
        receipt = None
        self._attempt_started = True
        try:
            with self._argv.hold_v1():
                receipt = super()._run_v1()
            self._transport_released = True
        except failures as exc:
            receipt = self._commissioning_rejection_v1(receipt, exc)
        with self._authority._lock:
            try:
                if receipt.disposition == "GROUNDED":
                    self._publish_station_visibility_v1(receipt)
                self._retain_commissioning_proof_v1(receipt)
            except failures as exc:
                if receipt.disposition == "GROUNDED":
                    receipt = self._commissioning_rejection_v1(receipt, exc)
                    self._owner_action.receipt = receipt
                    self._owner_action.disposition = receipt.disposition
                    self._owner_action.reason = receipt.reason
                    try:
                        self._retain_commissioning_proof_v1(receipt)
                    except failures:
                        pass
            self._attempt_finalized = True
            return receipt

    def _make_visible_v1(self, receipt):
        # The station result needs the transport pin's successful exit as well.
        pass

    def _admission_report_v1(self):
        hello = self._read_hello_v1()
        return {**{name: hello[name] for name in ("intent_fingerprint", "preview_ref", "operation",
                                                  "verification_outcome", "confirmation_fingerprint")},
                "assignment_ref": self._scope["assignment"], "mode": self._scope["mode"],
                "configuration_fingerprint": self._scope["configuration_fingerprint"],
                "intent": self._intent, "hello_fingerprint": fingerprint_v1(self._hello_wire),
                "source_role_binding": fingerprint_v1(self._source_binding), "receiver_role_binding": None,
                "initial_ledger_state": "requires_private_verification", "owner_authorization": "native_attestation_verified",
                "confirmation_state": "durable_readback",
                "authorized_limits": {"model_calls": 0, "model_loads": 0, "generated_tokens": 0,
                                      "external_fees_usd": 0, "worker_seconds": _CANDIDATE_WORKER_SECONDS,
                                      "request_body_bytes": len(SYNTHETIC_CANDIDATE_REQUEST_V1),
                                      "reply_body_bytes": self._reply_limit},
                "clock_evidence_ref": None, "admission_state": "native_verified"}

    @staticmethod
    def _status_observation_v1(proof):
        if proof is None:
            return {"proof_fingerprint": None, "challenge_fingerprint": None, "expiry": None}
        _require(type(proof) is _CandidateStatusV1 and _nonce(proof.facts.get("challenge"))
                 and type(proof.facts.get("proof_expires_ns")) is int, "STATION_COMMISSIONING_PROOF_UNVERIFIED")
        return {"proof_fingerprint": fingerprint_v1(proof.wire),
                "challenge_fingerprint": fingerprint_v1(proof.facts["challenge"].encode("ascii")),
                "expiry": proof.facts["proof_expires_ns"]}

    def _commissioning_source_rows_v1(self):
        return {purpose: _read_record(self.source_ledger, purpose) for purpose in _COMMISSIONING_SOURCE_ROWS}

    def _exchange_report_v1(self, receipt, rows):
        ready = self._status_observation_v1(self._ready_proof)
        release = self._status_observation_v1(self._release_proof)
        audit = self._status_observation_v1(self._failure_audit)
        latest = self._release_proof or self._failure_audit or self._ready_proof
        receiver = {} if latest is None else latest.facts
        report = {name + "_fingerprint": None if value is None else fingerprint_v1(value)
                  for name, value in rows.items()}
        for name in ("source_claim", "source_release"):
            report[name + "_state"] = "absent" if rows[name] is None else "present"
        for name in ("claim", "body", "result"):
            observed = receiver.get(name + "_fingerprint")
            # Readiness certifies the earlier ledger view before later writes.
            absent = latest is not None and latest is not self._ready_proof
            report["receiver_" + name + "_fingerprint"] = observed
            report["receiver_" + name + "_state"] = "present" if observed else "absent" if absent else "unknown"
        stopped = self._stop_sequence is not None
        cleanup = self._exchange_reaped and self._transport_released and not self._custody_exit_unverified
        if self._failure_audit_attempted:
            cleanup = cleanup and self._failure_audit_exit == 0 and self._failure_audit_cleanup
        reason = receipt.reason
        if reason is not None and reason not in _COMMISSIONING_REASON_CODES:
            reason = "STATION_COMMISSIONING_REJECTED"
        observer = self._payload_observer
        lost = type(observer) is not _CommissioningPayloadWitnessV1
        if lost:
            observer = _CommissioningPayloadWitnessV1()
            observer.phases.clear()
        return {**report, "dispatch_ref": receipt.dispatch_ref, "terminal_ref": receipt.terminal_ref,
                "receiver_ready_state": "verified" if self._ready_proof is not None else "unknown",
                "receiver_response_state": "verified" if self._release_proof is not None else "unknown",
                "ready_proof_fingerprint": ready["proof_fingerprint"],
                "ready_challenge_fingerprint": ready["challenge_fingerprint"], "ready_proof_expiry": ready["expiry"],
                "ready_verified_sequence": self._ready_verified_sequence,
                "controlled_stop_state": "applied" if stopped else "unproved",
                "controlled_stop_sequence": self._stop_sequence,
                "cancellation_reason": "TREASURY_ACTION_CANCELLED" if stopped else None,
                "release_frame_writes": observer.report("release_frame", self._exchange_reaped and not lost),
                "request_body_writes": observer.report("request_body", self._exchange_reaped and not lost),
                "release_challenge_fingerprint": release["challenge_fingerprint"],
                "release_status_fingerprint": release["proof_fingerprint"],
                "release_status_state": ("retained" if rows["source_receiver_status"] is not None else
                                         "observed" if self._release_proof is not None else "unknown"),
                "exchange_exit": self._exchange_exit, "audit_exit": self._failure_audit_exit,
                "cleanup_state": "complete" if cleanup else "unknown",
                "publication_prepared_fingerprint": report["source_publication_prepared_fingerprint"],
                "visibility_state": self._visibility_state, "visibility_sequence": self._visibility_sequence,
                "known_exposure": None if self._visibility_state == "unknown" else self._exposure,
                "owner_disposition": receipt.disposition, "last_proved_stage": receipt.last_proved_stage,
                "delivery": receipt.delivery, "withholding_reason": reason,
                "failure_audit_state": "verified" if self._failure_audit is not None else "unknown",
                "failure_audit_proof_fingerprint": audit["proof_fingerprint"],
                "failure_audit_challenge_fingerprint": audit["challenge_fingerprint"],
                "annotation_state": "unattempted", "annotation_proof_fingerprint": None}

    def _proof_report_v1(self, *, exchange=None, restart=None):
        return {"schema_id": _COMMISSIONING_PROOF_SCHEMA, "specification_id": _COMMISSIONING_SPECIFICATION,
                "baseline_tree": _COMMISSIONING_BASELINE_TREE, "windows_release_ref": None,
                "receiver_release_ref": None, "independent_verification": "pending",
                "admission": self._admission_report_v1(), "exchange": exchange, "restart": restart}

    @staticmethod
    def _proof_material_v1(**proofs):
        return {purpose: {"request": proof.request.hex(), "proof": proof.wire.hex()}
                for purpose, proof in proofs.items() if proof is not None}

    def _retain_commissioning_proof_v1(self, receipt):
        with self._write_custody_v1():
            with _hold_candidate_heads_v1(self.source_ledger):
                rows = self._commissioning_source_rows_v1()
                exchange = self._exchange_report_v1(receipt, rows)
                originals = self._proof_material_v1(ready=self._ready_proof, release=self._release_proof,
                                                     failure_audit=self._failure_audit)
                self._verify_exchange_report_v1(exchange)
                self._read_commissioning_status_material_v1(originals, exchange, rows["source_claim"])
                self._verify_commissioning_source_rows_v1(rows, exchange)
                report = self._proof_report_v1(exchange=exchange)
                witness = _signed("station_commissioning_proof", {"report": report, "originals": originals},
                                  self._peer.signing_key)
                self._attempt_pending_witness = witness
            _record(self.source_ledger, "source_commissioning_proof", witness)
            _require(_read_record(self.source_ledger, "source_commissioning_proof") == witness,
                     "STATION_COMMISSIONING_PROOF_UNVERIFIED")
        self._attempt_proof_fingerprint = fingerprint_v1(witness)
        self._attempt_proof_written = True

    def _read_commissioning_proof_v1(self):
        witness = _read_record(self.source_ledger, "source_commissioning_proof")
        if witness is None:
            return None, None
        source = self._peer.signing_key.public_key()
        facts = _verified(witness, "station_commissioning_proof", source)
        _exact(facts, {}, ("report", "originals"))
        report, originals = facts["report"], facts["originals"]
        _require(type(report) is dict and type(originals) is dict and type(report.get("exchange")) is dict
                 and report == self._proof_report_v1(exchange=report["exchange"]), "STATION_COMMISSIONING_PROOF_UNVERIFIED")
        exchange = report["exchange"]
        self._verify_exchange_report_v1(exchange)
        rows = self._commissioning_source_rows_v1()
        for purpose, raw in rows.items():
            _require(exchange[purpose + "_fingerprint"] == (None if raw is None else fingerprint_v1(raw)),
                     "STATION_COMMISSIONING_PROOF_UNVERIFIED")
        self._read_commissioning_status_material_v1(originals, exchange, rows["source_claim"])
        self._verify_commissioning_source_rows_v1(rows, exchange)
        return witness, report

    @staticmethod
    def _verify_phase_report_v1(phase, record):
        reason = "STATION_COMMISSIONING_PROOF_UNVERIFIED"
        _require(type(record) is dict and set(record) == {"count_state", "observed_bytes", "events", "invocation_state",
                                                         "invocation_sequence", "end_sequence"}, reason)
        size, events, start, end = (record[key] for key in ("observed_bytes", "events", "invocation_sequence", "end_sequence"))
        limit = FRAME_LIMIT if phase == "release_frame" else len(SYNTHETIC_CANDIDATE_REQUEST_V1)
        _require(type(size) is int and 0 <= size <= limit and type(events) is list and len(events) <= size
                 and record["count_state"] in ("complete", "unknown"), reason)
        if record["invocation_state"] == "unstarted":
            _require(start is None and end is None and size == 0, reason)
            return ()
        if record["invocation_state"] == "unknown":
            _require(record["count_state"] == "unknown" and start is None and end is None and size == 0, reason)
            return ()
        _require(record["invocation_state"] in ("finished", "interrupted")
                 and type(start) is int and type(end) is int and 0 < start < end, reason)
        sequence = [start]
        total = 0
        for event in events:
            _require(type(event) is dict and set(event) == {"phase", "sequence", "bytes"}
                     and event["phase"] == phase and type(event["sequence"]) is int
                     and sequence[-1] < event["sequence"] < end and type(event["bytes"]) is int
                     and 0 < event["bytes"] <= limit, reason)
            sequence.append(event["sequence"])
            total += event["bytes"]
        _require(total == size, reason)
        return (*sequence, end)

    def _verify_exchange_report_v1(self, report, *, before_visibility=False):
        reason = "STATION_COMMISSIONING_PROOF_UNVERIFIED"
        references = {purpose + "_fingerprint" for purpose in _COMMISSIONING_SOURCE_ROWS} | {
            "receiver_claim_fingerprint", "receiver_body_fingerprint", "receiver_result_fingerprint",
            "dispatch_ref", "terminal_ref", "ready_proof_fingerprint", "ready_challenge_fingerprint",
            "release_challenge_fingerprint", "release_status_fingerprint", "publication_prepared_fingerprint",
            "failure_audit_proof_fingerprint", "failure_audit_challenge_fingerprint", "annotation_proof_fingerprint"}
        states = {"source_claim_state": ("present", "absent"), "source_release_state": ("present", "absent"),
                  "receiver_claim_state": ("present", "absent", "unknown"),
                  "receiver_body_state": ("present", "absent", "unknown"),
                  "receiver_result_state": ("present", "absent", "unknown"),
                  "receiver_ready_state": ("verified", "unknown"), "receiver_response_state": ("verified", "unknown"),
                  "controlled_stop_state": ("applied", "unproved"), "release_status_state": ("retained", "observed", "unknown"),
                  "cleanup_state": ("complete", "unknown"), "visibility_state": ("present", "absent", "unknown"),
                  "owner_disposition": ("BLOCKED", "FAIL", "GROUNDED"),
                  "last_proved_stage": ("NO_NEW_CLAIM", "SOURCE_CLAIM_UNKNOWN", "SOURCE_CLAIM", "RECEIVER_READY",
                                        "RECEIVER_BODY", "RECEIVER_RESULT", "VALIDATED", "PUBLISHED"),
                  "delivery": ("NOT_ATTEMPTED", "UNKNOWN", "RECEIVED"), "failure_audit_state": ("verified", "unknown"),
                  "annotation_state": ("unattempted",), "cancellation_reason": (None, "TREASURY_ACTION_CANCELLED"),
                  "withholding_reason": (None, "STATION_COMMISSIONING_REJECTED", *_COMMISSIONING_REASON_CODES)}
        integers = {"ready_proof_expiry", "ready_verified_sequence", "controlled_stop_sequence", "visibility_sequence",
                    "exchange_exit", "audit_exit"}
        _require(set(report) == references | states.keys() | integers | {
            "known_exposure", "release_frame_writes", "request_body_writes"}, reason)
        _require(all(report[key] is None or _nonce(report[key]) for key in references)
                 and all(report[key] in allowed for key, allowed in states.items())
                 and all(report[key] is None or type(report[key]) is int for key in integers)
                 and report["known_exposure"] is {"present": True, "absent": False, "unknown": None}[report["visibility_state"]],
                 reason)
        ready, stop, visible = (report[name] for name in ("ready_verified_sequence", "controlled_stop_sequence", "visibility_sequence"))
        frame = self._verify_phase_report_v1("release_frame", report["release_frame_writes"])
        body = self._verify_phase_report_v1("request_body", report["request_body_writes"])
        ordered = tuple(value for value in (ready, stop, *frame, *body, visible) if value is not None)
        _require(all(value > 0 for value in ordered) and tuple(sorted(set(ordered))) == ordered
                 and (stop is None or self._intent == "STOP_AFTER_READY" and ready is not None and not frame and not body)
                 and (report["controlled_stop_state"] == "applied") == (stop is not None)
                 and (report["ready_proof_fingerprint"] is not None) == (ready is not None)
                 and (report["visibility_state"] == "present") == (visible is not None)
                 and (not frame or ready is not None)
                 and (not body or frame or report["release_frame_writes"]["invocation_state"] == "unknown")
                 and report["annotation_proof_fingerprint"] is None, reason)
        if report["owner_disposition"] == "GROUNDED":
            _require(self._intent == "OBSERVE_SUCCESS" and report["cleanup_state"] == "complete"
                     and report["exchange_exit"] == 0 and report["known_exposure"] is (not before_visibility)
                     and report["last_proved_stage"] == "PUBLISHED" and report["delivery"] == "RECEIVED"
                     and report["release_status_state"] == "retained" and report["terminal_ref"] is not None
                     and ordered == tuple(range(1, len(ordered) + 1))
                     and all(report[phase]["count_state"] == "complete" and report[phase]["invocation_state"] == "finished"
                             for phase in ("release_frame_writes", "request_body_writes")), reason)

    @staticmethod
    def _require_exchanged_bytes_v1(report, release_wire):
        _require(type(release_wire) is bytes and report["release_frame_writes"]["observed_bytes"] == len(release_wire) + 1
                 and report["request_body_writes"]["observed_bytes"] == len(SYNTHETIC_CANDIDATE_REQUEST_V1),
                 "STATION_COMMISSIONING_PROOF_UNVERIFIED")

    def _verify_commissioning_source_rows_v1(self, rows, report):
        reason = "STATION_COMMISSIONING_PROOF_UNVERIFIED"
        for purpose in ("source_claim", "source_release"):
            _require((report[purpose + "_state"] == "present") == (rows[purpose] is not None), reason)
        if rows["source_claim"] is None:
            _require(all(value is None for value in rows.values()) and report["dispatch_ref"] is None, reason)
            return
        source, recipient = self._peer.signing_key.public_key(), self._peer.peer_key
        offer = _verified(rows["source_claim"], "synthetic_candidate_offer", source)
        _exact(offer, {**self._scope, "endorsement_fingerprint": fingerprint_v1(self._endorsement),
                       "execution_fingerprint": fingerprint_v1(self._execution)}, ("dispatch", "expires_ns", "receiver_nonce"))
        _require(_nonce(offer["dispatch"]) and report["dispatch_ref"] in (None, offer["dispatch"]), reason)
        ready = rows["source_ready"]
        if ready is not None:
            _exact(_verified(ready, "synthetic_candidate_ready", recipient), offer)
        release = _candidate_release_facts_v1(offer)
        release_wire = rows["source_release"]
        if release_wire is not None:
            _exact(_verified(release_wire, "synthetic_candidate_release", source), release)
        result = rows["source_result"]
        if result is not None:
            _exact(_verified(result, "synthetic_candidate_result", recipient), _candidate_result_facts_v1(release, self._response))
        retained = rows["source_receiver_status"]
        if retained is not None:
            _require(ready is not None and release_wire is not None and result is not None, reason)
            status = _verified(retained, "synthetic_candidate_status", recipient)
            _require(fingerprint_v1(retained) == report["release_status_fingerprint"]
                     and status["result_fingerprint"] == fingerprint_v1(result)
                     and status["claim_fingerprint"] == fingerprint_v1(ready) and _nonce(status["body_fingerprint"]), reason)
        terminal = rows["source_terminal"]
        prepared = rows["source_publication_prepared"]
        if terminal is not None:
            _require(retained is not None, reason)
            terminal_facts = _verified(terminal, "synthetic_candidate_terminal", source)
            joined = {**self._scope, "dispatch": offer["dispatch"], "result_fingerprint": fingerprint_v1(result),
                      "claim_fingerprint": terminal_facts["claim_fingerprint"]}
            _exact(terminal_facts, {**joined, "disposition": "GROUNDED", "scope": "VALIDATION_ONLY"})
            if prepared is not None:
                _exact(_verified(prepared, "synthetic_candidate_publication_prepared", source),
                       {**joined, "terminal_fingerprint": fingerprint_v1(terminal), "scope": "PREPARATION_ONLY"})
        if report["owner_disposition"] == "GROUNDED":
            _require(terminal is not None and prepared is not None and report["terminal_ref"] == fingerprint_v1(terminal), reason)
            self._require_exchanged_bytes_v1(report, release_wire)
        withheld = rows["source_withheld"]
        if withheld is not None:
            facts = _verified(withheld, "synthetic_candidate_withheld", source)
            _exact(facts, {**self._scope, "dispatch": offer["dispatch"]},
                   ("disposition", "reason", "last_proved_stage", "delivery", "validated_terminal_fingerprint"))
            _require(report["owner_disposition"] == facts["disposition"] and report["delivery"] == facts["delivery"]
                     and report["last_proved_stage"] == facts["last_proved_stage"] and report["terminal_ref"] ==
                     facts["validated_terminal_fingerprint"], reason)

    def _read_commissioning_status_material_v1(self, originals, exchange, offer):
        fields = {"ready": "ready_proof_fingerprint", "release": "release_status_fingerprint",
                  "failure_audit": "failure_audit_proof_fingerprint"}
        _require(set(originals) == {name for name, field in fields.items() if exchange.get(field) is not None},
                 "STATION_COMMISSIONING_PROOF_UNVERIFIED")
        if not originals:
            _require(all(exchange[f"receiver_{name}_fingerprint"] is None and exchange[f"receiver_{name}_state"] == "unknown"
                         for name in ("claim", "body", "result")), "STATION_COMMISSIONING_PROOF_UNVERIFIED")
            return
        source = self._peer.signing_key.public_key()
        offer_facts = _verified(offer, "synthetic_candidate_offer", source)
        challenges = set()
        statuses = {}
        for name, original in originals.items():
            purpose = "audit" if name == "failure_audit" else name
            request_wire, proof_wire = bytes.fromhex(original["request"]), bytes.fromhex(original["proof"])
            request = _verified(request_wire, "synthetic_candidate_status_request", source)
            status = _verified(proof_wire, "synthetic_candidate_status", self._peer.peer_key)
            _exact(request, {"purpose": purpose, "offer": offer.hex()}, ("challenge", "proof_expires_ns"))
            _exact(status, {**offer_facts, "purpose": purpose, "challenge": request["challenge"],
                           "proof_expires_ns": request["proof_expires_ns"], "offer_fingerprint": fingerprint_v1(offer),
                           "input_fingerprint": self._binding["input_fingerprint"]},
                   ("claim_fingerprint", "body_fingerprint", "result_fingerprint"))
            _require(_nonce(request["challenge"]) and request["challenge"] not in challenges
                     and fingerprint_v1(proof_wire) == exchange[fields[name]], "STATION_COMMISSIONING_PROOF_UNVERIFIED")
            challenge_field = "failure_audit_challenge_fingerprint" if name == "failure_audit" else f"{name}_challenge_fingerprint"
            _require(exchange[challenge_field] == fingerprint_v1(request["challenge"].encode("ascii"))
                     and type(request["proof_expires_ns"]) is int and request["proof_expires_ns"] > 0,
                     "STATION_COMMISSIONING_PROOF_UNVERIFIED")
            if name == "ready":
                _require(status["claim_fingerprint"] == exchange["source_ready_fingerprint"] is not None
                         and status["body_fingerprint"] is None and status["result_fingerprint"] is None
                         and request["proof_expires_ns"] == exchange["ready_proof_expiry"],
                         "STATION_COMMISSIONING_PROOF_UNVERIFIED")
            challenges.add(request["challenge"])
            statuses[name] = status
        latest_name = next(name for name in ("release", "failure_audit", "ready") if name in statuses)
        for name in ("claim", "body", "result"):
            observed = statuses[latest_name][name + "_fingerprint"]
            expected = "present" if observed is not None else "unknown" if latest_name == "ready" else "absent"
            _require(exchange[f"receiver_{name}_fingerprint"] == observed and exchange[f"receiver_{name}_state"] == expected,
                     "STATION_COMMISSIONING_PROOF_UNVERIFIED")

    def commissioning_proof_v1(self):
        with self._authority._lock, self._write_custody_v1(), _hold_candidate_heads_v1(self.source_ledger):
            if self._attempt_started:
                if not self._attempt_finalized or self._owner_action.worker.is_alive():
                    return None
                if not self._attempt_proof_written:
                    pending = self._attempt_pending_witness
                    if pending is not None:
                        facts = _verified(pending, "station_commissioning_proof", self._peer.signing_key.public_key())
                        observation = facts["report"]
                        _require(observation["exchange"]["owner_disposition"] != "GROUNDED",
                                 "STATION_COMMISSIONING_PROOF_UNVERIFIED")
                        return {**observation, "proof_fingerprint": fingerprint_v1(pending),
                                "retention_state": "unverified"}
                    return None
            witness, report = self._read_commissioning_proof_v1()
            if witness is not None or self._restart_audit is not None:
                if witness is None:
                    report = self._proof_report_v1()
                result = {**report, "proof_fingerprint": None if witness is None else fingerprint_v1(witness)}
                result["retention_state"] = "verified_readback" if self._attempt_started else "historical_readback"
                if self._annotation_attempted and result["exchange"] is not None:
                    result["exchange"] = {**result["exchange"], **self._annotation_observation_v1()}
                if self._restart_audit is not None:
                    restarted = _verified(self._restart_audit, "station_commissioning_proof", self._peer.signing_key.public_key())
                    result["restart"] = {**restarted["report"]["restart"], "proof_fingerprint": fingerprint_v1(self._restart_audit)}
                return result

    def _require_annotation_history_v1(self, receipt):
        with self._write_custody_v1():
            witness, report = self._read_commissioning_proof_v1()
            _require(self._attempt_finalized and self._attempt_proof_written and self._exposure and witness is not None
                     and fingerprint_v1(witness) == self._attempt_proof_fingerprint
                     and report["exchange"]["owner_disposition"] == "GROUNDED"
                     and report["exchange"]["known_exposure"] is True
                     and report["exchange"]["terminal_ref"] == receipt.terminal_ref, "CANDIDATE_ANNOTATION_CHANGED")

    def _retain_annotation_v1(self, receipt, proof):
        with self._write_custody_v1():
            self._require_annotation_history_v1(receipt)
            facts = {"dispatch_ref": receipt.dispatch_ref, "exchange_proof_fingerprint": self._attempt_proof_fingerprint,
                     "status_fingerprint": fingerprint_v1(proof.wire), "originals": self._proof_material_v1(annotation=proof)}
            witness = _signed("station_commissioning_proof", facts, self._peer.signing_key)
        proof.current_v1()
        self._annotation_proof = witness

    def _annotation_observation_v1(self):
        if self._annotation_proof is None:
            return {"annotation_state": "blocked", "annotation_proof_fingerprint": None}
        facts = _verified(self._annotation_proof, "station_commissioning_proof", self._peer.signing_key.public_key())
        return {"annotation_state": "verified", "annotation_proof_fingerprint": facts["status_fingerprint"],
                "annotation_witness_fingerprint": fingerprint_v1(self._annotation_proof)}

    def _open_exchange_v1(self):
        _require(self._owner_action is not None and self._selected_preview is not None,
                 "STATION_REHEARSAL_CONFIRMATION_REQUIRED")
        return self._spawn_bound_v1("exchange", self._owner_action.deadline_ns)

    def _spawn_bound_v1(self, purpose, deadline, offer=None):
        process = None
        try:
            with self._authority._lock, self._write_custody_v1():
                if purpose == "exchange":
                    _require(self._execution is not None and self._owner_action.disposition == "RUNNING",
                             "STATION_REHEARSAL_CONFIRMATION_REQUIRED")
                    self._current_transaction_v1(deadline)
                else:
                    with _hold_candidate_heads_v1(self.source_ledger):
                        _require(_read_record(self.source_ledger, "source_claim") == offer,
                                 "CANDIDATE_CLAIM_READBACK_FAILED")
                        if purpose == "annotation":
                            self._current_transaction_v1(deadline)
                        elif self._active_audit is not None:
                            self._current_audit_v1()
                _require(time.monotonic_ns() < deadline, "CANDIDATE_STATUS_STALE")
                process = _spawn(self._argv)
            return process
        except BaseException:
            # A failed post-spawn custody check must leave no running child.
            if process is not None:
                try:
                    if process.poll() is None:
                        process.kill()
                    process.wait(timeout=1)
                finally:
                    process.stdin.close()
                    process.stdout.close()
            raise

    def _station_open_v1(self, channel, role, expires):
        facts = {**self._scope, "role": role, "source_nonce": secrets.token_hex(32)}
        signed = _signed("station_rehearsal_open", facts, self._peer.signing_key)
        self._send_control_v1(channel, signed + b"\n", expires, role)
        return facts["source_nonce"]

    def _prepare_receiver_v1(self, channel):
        expires = self._binding["expires_ns"]
        source_nonce = self._station_open_v1(channel, "exchange", expires)
        self._send_control_v1(channel, self._execution + b"\n", expires, "exchange")
        challenge = _verified(channel.read(), "station_rehearsal_challenge", self._peer.peer_key)
        _exact(challenge, {**self._scope, "source_nonce": source_nonce,
                           "confirmation_fingerprint": fingerprint_v1(self._execution)}, ("receiver_nonce",))
        _require(_nonce(challenge["receiver_nonce"]), "INVALID_CANDIDATE_CHALLENGE")
        return {**self._scope, "receiver_nonce": challenge["receiver_nonce"]}

    def _send_supplied_fixture_v1(self, channel):
        pass

    def _send_control_v1(self, channel, data, expires_ns, purpose):
        def write(pending):
            with self._authority._lock, self._write_custody_v1(), _hold_candidate_heads_v1(self.source_ledger):
                if purpose != "audit":
                    self._current_transaction_v1(channel.deadline_ns)
                elif self._active_audit is not None:
                    self._current_audit_v1()
                if channel.source_claim is not None:
                    self._read_claims_v1(channel)
                return os.write(channel.process.stdin.fileno(), pending)

        _write_candidate_pipe_v1(channel, data, write, expires_ns)

    def _control_status_v1(self, offer, purpose, deadline_ns):
        _require(self._status_slot.acquire(blocking=False), "CANDIDATE_STATUS_BUSY")
        deadline = min(deadline_ns, time.monotonic_ns() + _CANDIDATE_STATUS_NS)
        audit_action = self._active_audit if purpose == "audit" else None
        if audit_action is not None:
            deadline = min(deadline, audit_action.deadline_ns)
        elif purpose == "audit":
            self._failure_audit_attempted = True

        def wait_reason():
            if audit_action is not None and (self._controller._closed or audit_action.cancelled.is_set()):
                return "TREASURY_ACTION_CANCELLED"
            return self._wait_reason_v1() if purpose == "annotation" else None

        try:
            with self._argv.hold_v1():
                process = self._spawn_bound_v1(purpose, deadline, offer)
                channel = _SyntheticCandidateChannelV1(process, deadline, None, None, wait_reason, control_frames=1)
                try:
                    self._station_open_v1(channel, purpose, time.time_ns() + _CANDIDATE_STATUS_NS)
                    proof = self._status_v1(channel, offer, purpose)
                finally:
                    try:
                        channel.close()
                        _require(self._child_reaped_v1(channel), "SYNTHETIC_CLEANUP_UNVERIFIED")
                    finally:
                        if audit_action is not None:
                            self._restart_audit_exit = process.returncode
                        elif purpose == "audit":
                            self._failure_audit_exit = process.returncode
                _require(process.returncode == 0, "RECIPIENT_RESULT_READBACK_FAILED")
            if audit_action is not None:
                self._restart_audit_cleanup = True
            elif purpose == "audit":
                self._failure_audit_cleanup = True
            return proof
        finally:
            self._status_slot.release()

    def _withholding_unavailable_v1(self, reason, delivery):
        observer = self._payload_observer
        release = observer.phases.get("release_frame") if type(observer) is _CommissioningPayloadWitnessV1 else None
        if delivery != "RECEIVED" and (release is None or release["invocation_state"] != "unstarted"):
            delivery = "UNKNOWN"
        return reason, delivery

    def _reconcile_v1(self):
        if self._execution is None:
            return None
        try:
            with self._write_custody_v1():
                self._read_hello_v1()
                self._reconciled_proof = None
                result = super()._reconcile_v1()
            if result is not None and self._active_audit is None:
                self._failure_audit = self._reconciled_proof
            return result
        except (TreasuryTransportError, OSError, sqlite3.Error):
            return None

    def _audit_result_v1(self, proof, dispatch, stage, delivery):
        prior = (self._ready_proof, self._release_proof)
        _require(all(previous is None or proof.facts["challenge"] != previous.facts["challenge"] for previous in prior),
                 "STATION_COMMISSIONING_AUDIT_UNVERIFIED")
        ready = _read_record(self.source_ledger, "source_ready")
        _require(ready is None or proof.facts["claim_fingerprint"] == fingerprint_v1(ready),
                 "CANDIDATE_CLAIM_READBACK_FAILED")
        result = _read_record(self.source_ledger, "source_result")
        _require(result is None or proof.facts["result_fingerprint"] == fingerprint_v1(result),
                 "RECIPIENT_RESULT_READBACK_FAILED")
        retained = _read_record(self.source_ledger, "source_receiver_status")
        if retained is not None:
            past = _verified(retained, "synthetic_candidate_status", self._peer.peer_key)
            _require(all(proof.facts[key] == past[key] for key in (
                "claim_fingerprint", "body_fingerprint", "result_fingerprint"))
                and proof.facts["challenge"] != past["challenge"], "RECIPIENT_RESULT_READBACK_FAILED")
        self._reconciled_proof = proof
        return super()._audit_result_v1(proof, dispatch, stage, delivery)

    def _current_audit_v1(self):
        action = self._active_audit
        controller = self._controller
        _require(action is not None and controller._treasury_audit is action and action.handoff is self
                 and action.disposition == "RUNNING" and not action.cancelled.is_set()
                 and time.monotonic_ns() < action.deadline_ns and controller._root.operation is None
                 and controller._root.completion_worker is None and controller._pending_ref is None,
                 "STATION_COMMISSIONING_AUDIT_UNVERIFIED")
        self._current_owner_v1()

    def require_audit_consumed_v1(self):
        with self._authority._lock, self._write_custody_v1(), _hold_candidate_heads_v1(self.source_ledger):
            self._current_owner_v1()
            self._read_hello_v1()
            source = self._peer.signing_key.public_key()
            confirmed = _station_confirmation_facts_v1(self._execution, source, self._settings, self._scope)
            _require(confirmed["process"] != self._authority._process_ref, "STATION_COMMISSIONING_RESTART_REQUIRED")
            offer = _read_record(self.source_ledger, "source_claim")
            facts = _verified(offer, "synthetic_candidate_offer", source)
            _exact(facts, {**self._scope, "endorsement_fingerprint": fingerprint_v1(self._endorsement),
                           "execution_fingerprint": fingerprint_v1(self._execution)},
                   ("dispatch", "receiver_nonce", "expires_ns"))
            _require(_nonce(facts["dispatch"]) and _nonce(facts["receiver_nonce"])
                     and type(facts["expires_ns"]) is int and 0 < facts["expires_ns"] <= confirmed["expires_ns"],
                     "STATION_COMMISSIONING_AUDIT_UNVERIFIED")
            return facts["dispatch"]

    def _receipt_snapshot_v1(self):
        with closing(sqlite3.connect(_ledger_path(self.source_ledger).as_uri() + "?mode=ro", uri=True,
                                     timeout=0.05)) as database:
            return tuple((purpose, fingerprint_v1(value)) for purpose, value in database.execute(
                "SELECT purpose, signed_text FROM receipt ORDER BY purpose"))

    def audit_consumed_v1(self):
        action = self._controller._treasury_audit
        self._active_audit = action
        try:
            with self._authority._lock, self._write_custody_v1(), _hold_candidate_heads_v1(self.source_ledger):
                self._current_audit_v1()
                dispatch = self.require_audit_consumed_v1()
                before = self._receipt_snapshot_v1()
            audit = self._reconcile_v1()
            proof = self._reconciled_proof
            _require(audit is not None and proof is not None and audit["dispatch_ref"] == dispatch
                     and self._restart_audit_cleanup and self._restart_audit_exit == 0,
                     "STATION_COMMISSIONING_AUDIT_UNVERIFIED")
            with self._authority._lock, ExitStack() as fence:
                with self._write_custody_v1():
                    fence.enter_context(_hold_candidate_heads_v1(self.source_ledger))
                    _require(self.require_audit_consumed_v1() == dispatch and self._receipt_snapshot_v1() == before,
                             "STATION_COMMISSIONING_AUDIT_UNVERIFIED")
                    evidence = self._status_observation_v1(proof)
                    _, original = self._read_commissioning_proof_v1()
                    if original is not None:
                        _require(all(evidence["challenge_fingerprint"] != original["exchange"][key] for key in (
                            "ready_challenge_fingerprint", "release_challenge_fingerprint", "failure_audit_challenge_fingerprint")),
                            "STATION_COMMISSIONING_AUDIT_UNVERIFIED")
                    restart = {**audit, "restart_action_state": "verified", "restart_scope_match": True,
                               "restart_audit_proof_fingerprint": evidence["proof_fingerprint"],
                               "restart_challenge_fingerprint": evidence["challenge_fingerprint"],
                               "restart_audit_expiry": evidence["expiry"], "audit_exit": self._restart_audit_exit,
                               "cleanup_state": "complete", "source_custody_unchanged": True,
                               "receiver_custody_unchanged": "requires_private_verification",
                               "redispatch_state": "not_attempted", "recovered_annotation_state": "absent"}
                    facts = {"report": self._proof_report_v1(restart=restart),
                             "originals": self._proof_material_v1(restart_audit=proof)}
                    witness = _signed("station_commissioning_proof", facts, self._peer.signing_key)
                    _exact(_verified(witness, "station_commissioning_proof", self._peer.signing_key.public_key()), facts)
                self._current_audit_v1()
                proof.current_v1()
                self._restart_audit = witness
                action.receipt = {**restart, "proof_fingerprint": fingerprint_v1(witness)}
                return action.receipt
        finally:
            self._active_audit = None


def _station_rehearsal_handoff_v1(controller):
    from .owner_source_use_windows import _require_native_root_v1
    from .treasury_receiver_authority import _station_rehearsal_custody_v1

    _require_native_root_v1(controller._root)
    try:
        with _station_rehearsal_custody_v1(controller._root) as custody:
            if custody is not None:
                return _StationTreasuryHandoffV1(controller, custody)
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        raise TreasuryTransportError("STATION_REHEARSAL_CUSTODY_UNVERIFIED") from exc


def _serve_commissioned_rehearsal_receiver_v1():
    """Fixed target for the separate bottomA SSH forced command."""
    import pwd

    _require(sys.platform == "linux" and sys.argv[1:] == ["rehearsal"]
             and os.uname().nodename.split(".", 1)[0].lower() == "edgexpert-7aa9"
             and os.geteuid() != 0 and pwd.getpwuid(os.geteuid()).pw_name == "qtt-l09-rehearsal",
             "WRONG_STATION_REHEARSAL_RECEIVER")
    directory = Path("/var/lib/qtt/l09-station-rehearsal")

    def read(name, maximum):
        with _ledger_path(directory / name).open("rb") as stream:
            data = stream.read(maximum + 1)
        _require(0 < len(data) <= maximum, "STATION_REHEARSAL_CONFIGURATION_INVALID")
        return data

    def ledger(fixture):
        return directory / "custody" / fixture / "rehearsal.sqlite"

    watchdog = threading.Timer(_CANDIDATE_WORKER_SECONDS, os._exit, args=(124,))
    watchdog.daemon = True
    watchdog.start()
    try:
        _serve_rehearsal_receiver_streams_v1(read, ledger, sys.stdin.buffer, sys.stdout.buffer)
    finally:
        watchdog.cancel()
        watchdog.join(timeout=0.1)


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
        if sys.argv[1:] == ["rehearsal"]:
            _serve_commissioned_rehearsal_receiver_v1()
        else:
            _serve_commissioned_receiver()
    except (OSError, ValueError, sqlite3.Error, KeyError):
        raise SystemExit(1) from None
