"""One-case Treasury stdio transport. The receiver has no model entry point."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import blake2b
import json
import os
from pathlib import Path
from queue import Empty, Queue
import secrets
import sqlite3
import stat
import subprocess
import threading
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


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


def _serve_commissioned_receiver():
    """Fixed OpenSSH forced-command target. Protected configuration is provisioned separately."""
    import socket
    import sys

    _require(sys.platform == "linux" and len(sys.argv) == 1
             and socket.gethostname().split(".", 1)[0].lower() == "edgexpert-7aa9", "WRONG_RECEIVER_HOST")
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
