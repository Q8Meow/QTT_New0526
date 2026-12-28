"""Read-only, separately commissioned custody for the public inert receiver."""

from contextlib import closing, contextmanager
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import treasury_receiver as wire
from .treasury_public_input import TreasuryPublicInputVerifierV1
from ..stage1_prediction_markets.qku_computation_control_plane.evidence import (
    _derive_treasury_document_number_v1, _recheck_treasury_document_number_v1, _treasury_document_binding_v1,
)
from ..stage1_prediction_markets.qku_computation_control_plane.context import _native_utc_nanoseconds


_ROLES = ("receiver", "number", "review", "host")
_MANIFEST_KEYS = {"scope", "destination_ref", "keys", "tokenizer_assets", "vocabulary_fingerprint", "windows_root",
                  "host_roster"}


@contextmanager
def _native_station(root):
    from .owner_source_use_windows import (
        _object_state_v1, _open_control_object_v1, _read_control_bytes_v1, _require_native_root_v1,
    )

    _require_native_root_v1(root)
    retained = []
    path = root.control_path / "l09-receiver"
    try:
        _open_control_object_v1(root.api, path, True, root.sid, retained)

        def hold(file, directory=False):
            return _open_control_object_v1(root.api, file, directory, root.sid, retained)

        def read(file, limit):
            handle, state = hold(path / file)
            obtained = _read_control_bytes_v1(root.api, handle, state[3], limit)
            wire._require(_object_state_v1(root.api, handle, path / file, False) == state, "CUSTODY_FILE_CHANGED")
            return obtained

        yield path, hold, read
    finally:
        for handle in reversed(retained):
            root.api.kernel.CloseHandle(handle)


def _station_facts(read):
    raw = read("station.json", 8192)
    facts = json.loads(raw)
    wire._require(wire._canonical(facts) == raw and type(facts) is dict and set(facts) == _MANIFEST_KEYS
                  and facts["scope"] == wire._PUBLIC_SCOPE and type(facts["keys"]) is dict
                  and set(facts["keys"]) == set(_ROLES), "PUBLIC_STATION_NOT_COMMISSIONED")
    keys = facts["keys"]
    wire._require(len(set(keys.values())) == len(keys) and all(wire._nonce(key) for key in keys.values()),
                  "INDEPENDENT_AUTHORITY_KEYS_REQUIRED")
    return facts, {role: Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)) for role, key in keys.items()}


def _interval(row, cutoff, now):
    issued, expires = row["issued_ns"], row["expires_ns"]
    wire._require(type(issued) is int and type(expires) is int and 0 < issued <= cutoff <= now < expires,
                  "CUSTODY_RECORD_UNAVAILABLE_AT_CUTOFF_OR_RELEASE")
    return expires


def _read_original(role, key, expected_fingerprint, generation, read, cutoff, now):
    head = wire._verified(read(f"{role}.head.json", wire.FRAME_LIMIT), f"{role}_head", key)
    wire._exact(head, {**wire._PUBLIC_SCOPE, "record_fingerprint": expected_fingerprint, "state": "ACTIVE",
                       "generation": generation}, ("issued_ns", "expires_ns"))
    expiry = _interval(head, cutoff, now)
    raw = read(f"{role}.original.json", wire.FRAME_LIMIT)
    wire._require(wire.fingerprint_v1(raw) == expected_fingerprint, "CURRENT_ORIGINAL_MISMATCH")
    original = wire._verified(raw, f"{role}_original", key)
    return original, expiry, head["issued_ns"]


def _verify_host(host, ref, roster, cutoff, now):
    wire._exact(host, {**wire._PUBLIC_SCOPE, "host_allowance_ref": ref, "hostname": "edgexpert-7aa9"},
                ("issued_ns", "expires_ns", "slot_limit_bytes", "hosts"))
    expiry = _interval(host, cutoff, now)
    ceiling, rows = host["slot_limit_bytes"], host["hosts"]
    wire._require(type(ceiling) is int and 0 < ceiling <= 40_000_000_000
                  and type(rows) is list and 1 <= len(rows) <= 8, "INVALID_S2_CAPACITY")
    expected, physical = {}, set()
    wire._require(type(roster) is list and len(roster) == len(rows), "INCOMPLETE_S2_HOST_ROSTER")
    for enrolled in roster:
        wire._require(type(enrolled) is dict and set(enrolled) == {"host_id", "hostname", "quantum", "enrolled_reserve"}
                      and type(enrolled["host_id"]) is str and enrolled["host_id"] not in expected
                      and type(enrolled["hostname"]) is str
                      and re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", enrolled["hostname"]) is not None
                      and enrolled["hostname"] not in physical
                      and type(enrolled["quantum"]) is bool and type(enrolled["enrolled_reserve"]) is int
                      and enrolled["enrolled_reserve"] > 0, "INVALID_ENROLLED_HOST")
        expected[enrolled["host_id"]] = enrolled
        physical.add(enrolled["hostname"])
    host_ids, total, quantum = set(), 0, False
    for row in rows:
        memory = ("available_bytes", "candidate_bytes", "active_reserve", "enrolled_reserve")
        wire._require(type(row) is dict and set(row) == {"host_id", "hostname", "quantum", *memory}
                      and type(row["host_id"]) is str and row["host_id"] not in host_ids
                      and type(row["quantum"]) is bool and all(type(row[key]) is int and row[key] >= 0 for key in memory)
                      and row["enrolled_reserve"] > 0, "INVALID_S2_HOST_RECORD")
        wire._require(row["host_id"] in expected, "UNENROLLED_S2_HOST")
        enrolled = expected[row["host_id"]]
        wire._require(all(type(row[key]) is type(value) and row[key] == value for key, value in enrolled.items())
                      and (row["host_id"] != "HOST_NEARLINE_01" or row["hostname"] == "edgexpert-7aa9"),
                      "SIGNED_AND_ENROLLED_HOST_ROSTER_DIFFER")
        host_ids.add(row["host_id"])
        total += row["candidate_bytes"]
        quantum = quantum or row["quantum"]
        available = row["available_bytes"] - row["candidate_bytes"] - max(row["active_reserve"], row["enrolled_reserve"])
        wire._require(available >= (76_000_000_000 if row["quantum"] else 0)
                      and (row["candidate_bytes"] > 0) == (row["host_id"] == "HOST_NEARLINE_01"),
                      "SIGNED_S2_RESERVES_INSUFFICIENT")
    wire._require(quantum and "HOST_NEARLINE_01" in host_ids and total <= ceiling, "INVALID_S2_CAPACITY")
    return expiry


def _verify_originals(*, binding, keys, read, admission, calculate, roster, time_ns):
    cutoff = _native_utc_nanoseconds(binding.advisory_cutoff.isoformat())
    number_generation, review_generation, host_generation = binding.custody_generations
    number, number_head, number_head_issued = _read_original("number", keys["number"],
        binding.numeric_original_fingerprint, number_generation, read, cutoff, time_ns)
    review, review_head, review_head_issued = _read_original("review", keys["review"],
        binding.review_original_fingerprint, review_generation, read, cutoff, time_ns)
    host, host_head, host_head_issued = _read_original("host", keys["host"], binding.host_original_fingerprint,
        host_generation, read, cutoff, time_ns)
    source_cutoff = datetime.fromisoformat(number["source_cutoff"])
    wire._require(source_cutoff.tzinfo is UTC, "SOURCE_CUTOFF_MUST_BE_UTC")
    common = {**wire._PUBLIC_SCOPE, "input_fingerprint": binding.input_fingerprint,
              "source_cutoff": source_cutoff.isoformat(), "source": admission(source_cutoff)}
    result, independent = calculate()
    wire._exact(number, {**common, "number": result, "unit": "PERCENT", "start_byte": 78, "end_byte": 91,
                         "literal_start_byte": 85, "literal_end_byte": 90}, ("issued_ns", "expires_ns"))
    wire._exact(review, {**common, "number": independent, "decision": "FIXED_SPREAD_UNCHANGED",
                         "number_fingerprint": binding.numeric_original_fingerprint}, ("issued_ns", "expires_ns"))
    result_expiry, review_expiry = _interval(number, cutoff, time_ns), _interval(review, cutoff, time_ns)
    host_expiry = _verify_host(host, binding.host_allowance_ref, roster, cutoff, time_ns)
    wire._require(result == independent and _native_utc_nanoseconds(source_cutoff.isoformat()) <= number["issued_ns"]
                  <= review["issued_ns"] and number["issued_ns"] <= number_head_issued
                  and review["issued_ns"] <= review_head_issued and host["issued_ns"] <= host_head_issued,
                  "SIGNED_ORIGINALS_OUT_OF_ORDER")
    return min(number_head, review_head, host_head, result_expiry, review_expiry, host_expiry,
               _native_utc_nanoseconds(common["source"]["source_valid_until"]))


def _ssh_argv(path, windows_root):
    from .owner_source_use_windows import _treasury_system_directories_v1

    wire._require(os.name == "nt", "WINDOWS_SOURCE_STATION_REQUIRED")
    try:
        installed_windows, installed_system = _treasury_system_directories_v1()
    except RuntimeError as exc:
        raise wire.TreasuryTransportError("WINDOWS_SYSTEM_FOLDER_UNAVAILABLE") from exc
    wire._require(type(windows_root) is str and Path(windows_root) == Path(os.environ["SystemRoot"])
                  == Path(os.environ["WINDIR"]) == installed_windows
                  and installed_system == installed_windows / "System32", "WINDOWS_STATION_ROOT_CHANGED")
    ssh = installed_system / "OpenSSH" / "ssh.exe"
    wire._require(ssh.resolve(strict=True) == ssh and ssh.is_file(), "PINNED_SYSTEM_SSH_UNAVAILABLE")
    options = ("HostName=10.250.0.2", "HostKeyAlias=10.250.0.2", "StrictHostKeyChecking=yes", "UpdateHostKeys=no",
               f"UserKnownHostsFile={path / 'known_hosts'}", "GlobalKnownHostsFile=NUL", "IdentitiesOnly=yes",
               "IdentityAgent=none", "BatchMode=yes", "ClearAllForwardings=yes", "ForwardAgent=no",
               "ControlMaster=no", "ConnectionAttempts=1", "ConnectTimeout=5")
    return (str(ssh), "-F", "NUL", "-T", "-b", "10.250.0.1", *(
        piece for option in options for piece in ("-o", option)), "-i", str(path / "ssh-identity"),
        "qtt-l09-receiver@bottomA", "qtt-l09-receiver")


class _StationRehearsalArgvV1(tuple):
    """The fixed command and the protected file bytes it may use."""

    def __new__(cls, argv, root, path, pins, intent_identity, intent_fingerprint):
        command = super().__new__(cls, argv)
        command.root, command.path, command.pins = root, path, pins
        command.commissioning_intent_identity = intent_identity
        command.commissioning_intent_fingerprint = intent_fingerprint
        return command

    @contextmanager
    def hold_v1(self):
        from .owner_source_use_windows import (
            _check_acl_v1, _object_state_v1, _observe_acl_v1, _open_control_object_v1,
            _read_control_bytes_v1, _require_native_root_v1,
        )

        root, path = self.root, self.path
        _require_native_root_v1(root)
        retained = []
        try:
            _open_control_object_v1(root.api, path, True, root.sid, retained)
            for name, expected in self.pins:
                member = path / name
                handle, state = _open_control_object_v1(root.api, member, False, root.sid, retained)
                raw = _read_control_bytes_v1(root.api, handle, state[3], 8192)
                wire._require(wire.fingerprint_v1(raw) == expected and
                              _object_state_v1(root.api, handle, member, False) == state,
                              "STATION_REHEARSAL_TRANSPORT_CHANGED")
            member = path / "commissioning-intent.json"
            handle, state = _open_control_object_v1(root.api, member, False, root.sid, retained)
            intent = _read_control_bytes_v1(root.api, handle, state[3], wire.FRAME_LIMIT)
            wire._require(state[:2] == self.commissioning_intent_identity and
                          wire.fingerprint_v1(intent) == self.commissioning_intent_fingerprint and
                          _object_state_v1(root.api, handle, member, False) == state,
                          "STATION_REHEARSAL_INTENT_CHANGED")
            yield
            _check_acl_v1(_observe_acl_v1(root.api, handle), root.sid, False)
            wire._require(_object_state_v1(root.api, handle, member, False) == state,
                          "STATION_REHEARSAL_INTENT_CHANGED")
        finally:
            all_closed = True
            for handle in reversed(retained):
                all_closed = bool(root.api.kernel.CloseHandle(handle)) and all_closed
            wire._require(all_closed, "STATION_REHEARSAL_CUSTODY_UNVERIFIED")


def prepare_station_source_v1(root):
    """Prepare one protected, disabled source. Return only a signed intent and binding digest."""
    from .owner_source_use_windows import _require_native_root_v1

    _require_native_root_v1(root)
    with root.operation_lock:
        with _station_rehearsal_custody_v1(root, prepare_disabled=True) as prepared:
            wire._require(prepared is not None, "STATION_PREPARATION_DISABLED_REQUIRED")
    return prepared


def _prepare_source_binding_v1(raw, scope, private, ledger, directory_state, ledger_state, request):
    # The administrator attests which fresh objects the ordinary owner may initialize.
    try:
        plan = json.loads(request)
    except (ValueError, RecursionError):
        raise wire.TreasuryTransportError("STATION_PREPARATION_INVALID") from None
    wire._require(type(plan) is dict and wire._canonical(plan) == request and ledger_state[3] == 0,
                  "STATION_PREPARATION_INVALID")
    wire._exact(plan, {"schema_id": "L09-SYNTHETIC-COMMISSIONING-PREPARE/1",
                       "configuration_fingerprint": scope["configuration_fingerprint"],
                       "volume": ledger_state[0], "ledger_id": ledger_state[1].hex(),
                       "directory_id": directory_state[1].hex()}, ("intent",))
    wire._require(directory_state[0] == ledger_state[0] and type(plan["intent"]) is str
                  and plan["intent"] in wire._COMMISSIONING_INTENTS, "STATION_PREPARATION_INVALID")
    signer = Ed25519PrivateKey.from_private_bytes(private)
    intent = wire._signed("station_commissioning_intent", {
        "schema_id": wire._COMMISSIONING_INTENT_SCHEMA, "role": "source",
        "assignment": scope["assignment"], "configuration_fingerprint": scope["configuration_fingerprint"],
        "intent": plan["intent"],
    }, signer)
    wire._station_commissioning_intent_v1(intent, signer.public_key(), scope)
    binding = wire._initialize_station_binding_v1(ledger, raw, signer, "source")
    return intent, binding


def _retain_station_restart_audit_v1(root, audit):
    """Use one protected handoff for the existing read-only restart audit."""
    from .owner_source_use_windows import _station_evidence_handoff_v1

    handoff = audit.handoff
    reason = "STATION_COMMISSIONING_AUDIT_UNVERIFIED"
    with (_station_evidence_handoff_v1(root, handoff._scope["fixture"], "restart-audit.json") as retain,
          handoff._write_custody_v1(), wire._hold_candidate_heads_v1(handoff.source_ledger)):
        handoff.audit_consumed_v1()
        with handoff._authority._lock:
            witness, proof = handoff._restart_audit, handoff._reconciled_proof
            wire._require(type(witness) is bytes and type(proof) is wire._CandidateStatusV1
                          and audit.receipt is not None and not audit.cancelled.is_set(), reason)
            handoff._current_owner_v1()
            # An enabled assignment remains auditable after its exchange window.
            dispatch = handoff.require_audit_consumed_v1()
            source = handoff._peer.signing_key.public_key()
            offer = wire._read_record(handoff.source_ledger, "source_claim")
            request = wire._verified(proof.request, "synthetic_candidate_status_request", source)
            response = wire._verified(proof.wire, "synthetic_candidate_status", handoff._peer.peer_key)
            wire._exact(request, {"purpose": "audit", "offer": offer.hex(), "challenge": response["challenge"],
                                  "proof_expires_ns": response["proof_expires_ns"]})
            wire._exact(response, dict(proof.facts))
            restart = dict(audit.receipt)
            evidence = handoff._status_observation_v1(proof)
            wire._require(restart.pop("proof_fingerprint") == wire.fingerprint_v1(witness)
                          and restart["dispatch_ref"] == response["dispatch"] == dispatch
                          and response["purpose"] == "audit" and response["offer_fingerprint"] == wire.fingerprint_v1(offer)
                          and restart["restart_audit_proof_fingerprint"] == evidence["proof_fingerprint"]
                          and restart["restart_challenge_fingerprint"] == evidence["challenge_fingerprint"]
                          and restart["restart_audit_expiry"] == evidence["expiry"], reason)
            verified = {"report": handoff._proof_report_v1(restart=restart),
                        "originals": handoff._proof_material_v1(restart_audit=proof)}
            wire._exact(wire._verified(witness, "station_commissioning_proof", source), verified)
            proof.current_v1()
            wire._require(retain(witness) == witness, reason)
            proof.current_v1()
    return proof


def _bottoma_preparation_grant_v1(root, grant_raw, pending, intent):
    from .owner_source_use import _source_use_b64_v1, _validate_public_key_v1

    try:
        release = json.loads(grant_raw)["release_digest"]
    except (KeyError, TypeError, ValueError, RecursionError):
        raise wire.TreasuryTransportError("BOTTOMA_PREPARATION_GRANT_INVALID") from None
    grant = wire._station_prepare_hello_grant_v1(grant_raw, pending, intent, release)
    enrollment = root.enrollment
    key = _validate_public_key_v1(_source_use_b64_v1(enrollment.key_data_b64, maximum=4096))
    wire._require(grant["enrollment_ref"] == enrollment.enrollment_ref
                  and grant["owner_ref"] == enrollment.owner_ref and grant["credential_id"] == enrollment.key_id_b64
                  and grant["public_key_x"] == key.public_key[-2].hex()
                  and grant["public_key_y"] == key.public_key[-3].hex()
                  and grant["backup_eligible"] is enrollment.key_backup_eligible
                  and grant["counter_floor"] >= enrollment.initial_counter,
                  "BOTTOMA_PREPARATION_GRANT_ENROLLMENT_MISMATCH")
    return grant


@contextmanager
def _bottoma_preparation_custody_v1(root):
    with _station_rehearsal_custody_v1(root, authorize_bottoma=True) as custody:
        wire._require(custody is not None, "BOTTOMA_PREPARATION_CUSTODY_UNAVAILABLE")
        yield custody


@contextmanager
def _station_rehearsal_custody_v1(root, *, prepare_disabled=False, authorize_bottoma=False):
    """Read and pin the separate Windows rehearsal enrollment and assignment ledger."""
    from .owner_source_use_windows import (
        _check_acl_v1, _check_principal_v1, _check_public_data_acl_v1, _object_state_v1, _observe_acl_v1,
        _observe_principal_v1, _open_control_object_v1, _open_retained_public_data_object_v1,
        _read_control_bytes_v1, _require_native_root_v1, _station_evidence_handoff_v1,
    )

    _require_native_root_v1(root)
    wire._require(type(prepare_disabled) is bool and type(authorize_bottoma) is bool
                  and not (prepare_disabled and authorize_bottoma), "STATION_PREPARATION_INVALID")
    if prepare_disabled or authorize_bottoma:
        wire._require(root.enrollment.root_state == "ACTIVE" and root.enrollment.approval_sid == root.sid
                      and root.operation is None and root.completion_worker is None,
                      "STATION_PREPARATION_NOT_IDLE")
    path = root.control_path / "l09-station-rehearsal"
    if not path.exists() and not path.is_symlink():
        yield None
        return

    api, sid = root.api, root.sid
    wire._require(_check_principal_v1(_observe_principal_v1(api)) == sid, "STATION_REHEARSAL_PRINCIPAL_CHANGED")
    retained = []
    try:
        path_handle, path_state = _open_control_object_v1(api, path, True, sid, retained)
        controls = [(path, path_handle, path_state, True)]

        def read(name, maximum):
            member = path / name
            handle, state = _open_control_object_v1(api, member, False, sid, retained)
            raw = _read_control_bytes_v1(api, handle, state[3], maximum)
            wire._require(_object_state_v1(api, handle, member, False) == state, "STATION_REHEARSAL_CUSTODY_CHANGED")
            if authorize_bottoma:
                controls.append((member, handle, state, False))
            return raw

        raw = read("station.json", wire.FRAME_LIMIT)
        if prepare_disabled or authorize_bottoma:
            disabled = raw
            pending = read("pending-station.json", wire.FRAME_LIMIT)
            enabled = wire._pending_station_v1(disabled, pending)
            raw = pending
        else:
            enabled = wire._station_rehearsal_manifest_v1(raw)
        if enabled is None:
            yield None
            return
        settings, scope = enabled
        wire._require((settings["enrollment_ref"], settings["owner_ref"], settings["approval_sid"])
                      == (root.enrollment.enrollment_ref, root.enrollment.owner_ref, sid),
                      "STATION_REHEARSAL_ENROLLMENT_MISMATCH")
        source_key = read("source.ed25519", 32)
        wire._require(len(source_key) == 32, "STATION_REHEARSAL_KEY_MISMATCH")
        source = Ed25519PrivateKey.from_private_bytes(source_key).public_key()
        wire._require(source.public_bytes_raw().hex() == settings["source_key"], "STATION_REHEARSAL_KEY_MISMATCH")
        intent_path = path / ("pending-intent.json" if prepare_disabled else "commissioning-intent.json")
        intent_handle, intent_state = _open_control_object_v1(api, intent_path, False, sid, retained)
        intent = _read_control_bytes_v1(api, intent_handle, intent_state[3], wire.FRAME_LIMIT)
        wire._require(_object_state_v1(api, intent_handle, intent_path, False) == intent_state,
                      "STATION_REHEARSAL_INTENT_CHANGED")
        if authorize_bottoma:
            intent_facts = wire._station_commissioning_intent_v1(intent, source, scope)
            controls.append((intent_path, intent_handle, intent_state, False))
            grant_raw = read("bottoma-preparation-grant.json", wire.FRAME_LIMIT)
            grant = _bottoma_preparation_grant_v1(root, grant_raw, raw, intent)
        elif not prepare_disabled:
            wire._station_commissioning_intent_v1(intent, source, scope)
            pins = tuple((name, wire.fingerprint_v1(read(name, 8192))) for name in ("known_hosts", "ssh-identity"))
            public_argv = _ssh_argv(path, os.environ.get("SystemRoot"))
            argv = _StationRehearsalArgvV1(
                (*public_argv[:-2], "qtt-l09-rehearsal@bottomA", "qtt-l09-station-rehearsal"), root, path, pins,
                intent_state[:2], wire.fingerprint_v1(intent))
        custody = path / "custody"
        custody_handle, custody_state = _open_control_object_v1(api, custody, True, sid, retained)
        directory = custody / settings["fixture"]
        ledger = directory / "rehearsal.sqlite"
        directory_handle, directory_state = _open_retained_public_data_object_v1(
            root, directory, True, retained, pin_rename=True)
        ledger_handle, ledger_state = _open_retained_public_data_object_v1(
            root, ledger, False, retained, pin_rename=True)
        if authorize_bottoma:
            controls.append((custody, custody_handle, custody_state, True))

            def check():
                _require_native_root_v1(root)
                wire._pending_station_v1(disabled, raw)
                now = time.time_ns()
                wire._require(settings["issued_ns"] <= now and grant["issued_ns"] <= now < grant["expires_ns"]
                              and _check_principal_v1(_observe_principal_v1(api)) == sid,
                              "BOTTOMA_PREPARATION_CUSTODY_CHANGED")
                for member, handle, state, is_directory in controls:
                    _check_acl_v1(_observe_acl_v1(api, handle), sid, is_directory)
                    wire._require(_object_state_v1(api, handle, member, is_directory) == state,
                                  "BOTTOMA_PREPARATION_CUSTODY_CHANGED")
                for member, handle, state, is_directory in (
                    (directory, directory_handle, directory_state, True), (ledger, ledger_handle, ledger_state, False),
                ):
                    _check_public_data_acl_v1(_observe_acl_v1(api, handle), sid, is_directory)
                    wire._require(_object_state_v1(api, handle, member, is_directory) == state,
                                  "BOTTOMA_PREPARATION_CUSTODY_CHANGED")

            wire._require(list(directory.iterdir()) == [ledger], "BOTTOMA_PREPARATION_SOURCE_NOT_FRESH")
            with closing(sqlite3.connect(wire._ledger_path(ledger).as_uri() + "?mode=ro", uri=True, timeout=0)) as database:
                database.execute("BEGIN")
                rows = database.execute("SELECT purpose, signed_text FROM receipt LIMIT 2").fetchall()
                wire._require(database.execute("PRAGMA journal_mode").fetchone() == ("delete",)
                              and len(rows) == 1 and rows[0][0] == "station_binding",
                              "BOTTOMA_PREPARATION_SOURCE_NOT_FRESH")
                signed_binding = rows[0][1]
                wire._exact(wire._verified(signed_binding, "station_rehearsal_ledger", source), {**scope, "role": "source"})
                with _station_evidence_handoff_v1(root, scope["fixture"], "bottoma-preparation.json") as retain:
                    check()
                    binding = wire.fingerprint_v1(signed_binding)
                    identity = (raw, intent, grant_raw, binding, *(state[:2] for _, _, state, _ in controls),
                                directory_state[:2], ledger_state[:2])
                    yield SimpleNamespace(identity=identity, check=check, retain=retain, pending=raw, intent=intent,
                        grant=grant_raw, recipient=Ed25519PublicKey.from_public_bytes(bytes.fromhex(settings["recipient_key"])),
                        expires_ns=min(settings["expires_ns"], grant["expires_ns"]), preview={
                            "action": "BOTTOMA_PREPARE_RECEIVER_ONCE", "assignment": scope["assignment"],
                            "recipient": scope["recipient"], "configuration_fingerprint": scope["configuration_fingerprint"],
                            "intent": intent_facts["intent"], "source_intent_fingerprint": wire.fingerprint_v1(intent),
                            "source_binding_fingerprint": binding, "release_digest": grant["release_digest"],
                            "authorization_fingerprint": wire.fingerprint_v1(grant_raw),
                        })
                    check()
        elif prepare_disabled:
            wire._require(ledger_state[3] == 0, "STATION_FRESH_STORAGE_REQUIRED")
            with _station_evidence_handoff_v1(root, scope["fixture"], "source-preparation.json") as retain:
                signed_intent, binding = _prepare_source_binding_v1(
                    raw, scope, source_key, ledger, directory_state, ledger_state, intent)
                with wire._hold_candidate_heads_v1(ledger):
                    signed_binding = wire._read_record(ledger, "station_binding")
                    wire._exact(wire._verified(signed_binding, "station_rehearsal_ledger", source),
                                {**scope, "role": "source"})
                    wire._require(wire.fingerprint_v1(signed_binding) == binding, "STATION_BINDING_READBACK_FAILED")
                    handoff = wire._canonical({"schema_id": "L09-SYNTHETIC-COMMISSIONING-SOURCE-PREPARATION/1",
                        "assignment": scope["assignment"], "configuration_fingerprint": scope["configuration_fingerprint"],
                        "intent": signed_intent.decode("ascii"), "binding_fingerprint": binding})
                    wire._pending_station_v1(disabled, raw)
                    wire._require(retain(handoff) == handoff, "STATION_PREPARATION_HANDOFF_UNVERIFIED")
                    wire._pending_station_v1(disabled, raw)
                    yield signed_intent, binding
        else:
            argv.source_custody_identity = (directory_state[:2], ledger_state[:2])
            yield raw, source_key, ledger, argv, intent
        _require_native_root_v1(root)
        wire._require(_check_principal_v1(_observe_principal_v1(api)) == sid, "STATION_REHEARSAL_PRINCIPAL_CHANGED")
        _check_acl_v1(_observe_acl_v1(api, intent_handle), sid, False)
        wire._require(_object_state_v1(api, intent_handle, intent_path, False) == intent_state,
                      "STATION_REHEARSAL_INTENT_CHANGED")
        for member, handle, state, directory_flag in (
            (directory, directory_handle, directory_state, True), (ledger, ledger_handle, ledger_state, False),
        ):
            current = _object_state_v1(api, handle, member, directory_flag)
            wire._require(current[:2] == state[:2] and current[4:] == state[4:]
                          and (current[2] & ~0x20) == (state[2] & ~0x20), "STATION_REHEARSAL_CUSTODY_CHANGED")
            _check_public_data_acl_v1(_observe_acl_v1(api, handle), sid, directory_flag)
    finally:
        all_closed = True
        for handle in reversed(retained):
            all_closed = bool(api.kernel.CloseHandle(handle)) and all_closed
        wire._require(all_closed, "STATION_REHEARSAL_CUSTODY_UNVERIFIED")


def run_public_preflight(*, authority, binding, endorsement_ref, preflight_ref, snapshots):
    from .owner_source_use_windows import _treasury_ledger_custody_v1

    deadline = time.monotonic_ns() + 60_000_000_000
    root = authority._root

    def current(read, keys, roster):
        wire._require(time.monotonic_ns() < deadline, "TRANSPORT_TIMEOUT")
        source = authority.require_treasury_local_receiver_v1(binding=binding, endorsement_ref=endorsement_ref,
                                                              preflight_ref=preflight_ref)
        now = datetime.now(UTC)

        def admission(cutoff):
            current_source = _treasury_document_binding_v1(authority, snapshots, cutoff, now)
            wire._require((current_source["source_review_ref"], current_source["source_use_ref"]) == source
                          and current_source["input_lock_ref"] == binding.input_lock_ref
                          and tuple(current_source["source_epoch_refs"]) == binding.source_epoch_refs,
                          "SOURCE_HEAD_CHANGED")
            return current_source

        return min(_verify_originals(binding=binding, keys=keys, read=read, admission=admission,
            calculate=lambda: (_derive_treasury_document_number_v1(snapshots), _recheck_treasury_document_number_v1(snapshots)),
            roster=roster, time_ns=time.time_ns()), _native_utc_nanoseconds(binding.expires_at.isoformat()))

    with _native_station(root) as (path, hold, read):
        settings, keys = _station_facts(read)
        argv = _ssh_argv(path, settings["windows_root"])
        roster = settings["host_roster"]
        signing = Ed25519PrivateKey.from_private_bytes(read("sender.ed25519", 32))
        wire._require(settings["destination_ref"] == binding.receipt_destination_ref
                      and settings["keys"]["receiver"] == binding.recipient_key_hex
                      and signing.public_key().public_bytes_raw().hex() == binding.source_key_hex
                      and binding.source_key_hex not in settings["keys"].values(), "WRONG_COMMISSIONED_STATION")
        for name in ("known_hosts", "ssh-identity"):
            hold(path / name)
        with _treasury_ledger_custody_v1(root) as ledger:
            peer = wire._Peer(signing, keys["receiver"], ledger)
            tokenizer = path / "tokenizer"
            hold(tokenizer, True)
            assets = tuple(map(tuple, settings["tokenizer_assets"]))
            for name, _ in assets:
                wire._require(type(name) is str and name == Path(name).name and name not in {".", ".."}, "TOKENIZER_ASSET_PATH")
                hold(tokenizer / name)
            vocabulary = path / "nemotron-f42033d1-vocab-only.gguf"
            hold(vocabulary)
            verifier = TreasuryPublicInputVerifierV1(tokenizer, assets, vocabulary, settings["vocabulary_fingerprint"])
            with authority._lock, _native_station(root) as (_, _, status):
                current(status, keys, roster)
            verified = verifier.verify_v1(snapshots=snapshots, deadline_monotonic_ns=deadline)
            wire._require(type(verified.token_count) is int and 0 < verified.token_count <= 2048
                          and wire.fingerprint_v1(verified.rendered) == binding.input_fingerprint, "REVIEWED_INPUT_CHANGED")
            with authority._lock, _native_station(root) as (_, _, status):
                expiry = min(current(status, keys, roster), time.time_ns() + 59_000_000_000)
            channel = wire._Channel(wire._spawn(argv), deadline)
            try:
                offer = wire._begin_exchange(peer, channel, expiry, scope=wire._PUBLIC_SCOPE)
                with authority._lock, _native_station(root) as (_, _, status):
                    wire._require(expiry <= current(status, keys, roster), "SIGNED_WINDOW_SHORTENED")
                    release = wire._release(peer, channel, offer, verified.rendered, verified.token_count)
                reply = wire._read_reply(peer, channel, release)
                with authority._lock, _native_station(root) as (_, _, status):
                    current(status, keys, roster)
                    wire._require(reply == wire.SYNTHETIC_REPLY, "INERT_REPLY_REQUIRED")
                    return offer["dispatch"]
            finally:
                channel.close()
