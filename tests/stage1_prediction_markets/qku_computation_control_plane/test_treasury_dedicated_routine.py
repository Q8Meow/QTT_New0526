"""Disposable routine cases with synthetic WebAuthn assertions and local receipt history."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
import sqlite3
from threading import Barrier, Event
from types import SimpleNamespace

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fido2.cose import ES256
from fido2.webauthn import AttestedCredentialData
import pytest

from src.qtt.service import owner_source_use as owner
from src.qtt.service import treasury_dedicated_routine as routine
from src.qtt.service import treasury_receiver as history


_WALL = 1_800_000_000_000_000_000
_TICK = 9_000_000_000
_SECOND = 1_000_000_000
_WINDOWS = "WINDOWS_OWNER"
_BOTTOMA = "BOTTOMA"


class _Clock:
    def __init__(self):
        self.wall = _WALL
        self.tick = _TICK

    def time_ns(self):
        return self.wall

    def monotonic_ns(self):
        return self.tick

    def advance(self, amount):
        self.wall += amount
        self.tick += amount


def _test_ref(label):
    return history.fingerprint_v1(label.encode("ascii"))


def _test_ledger(directory, history_ref):
    directory.mkdir(mode=0o700)
    path = directory / "routine.sqlite"
    path.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(path)) as database, database:
        database.execute(history._LEDGER_SCHEMA)
    history._record(path, routine._HISTORY_ANCHOR, history_ref.encode("ascii"))
    return path


@pytest.fixture
def local_case(tmp_path, monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(routine, "time", clock)
    key = ec.generate_private_key(ec.SECP256R1())
    credential_id = b"synthetic-routine-credential"
    credential = AttestedCredentialData.create(
        bytes(16), credential_id, ES256.from_cryptography_key(key.public_key()))
    enrollment = owner.PublicSourceUseEnrollmentV1(
        "QTT_OWNER_SOURCE_USE_ROOT_V1", "ACTIVE", "QTT::TEST::ROUTINE_ENROLLMENT",
        "S-1-5-21-100-200-300-1001", "QTT::TEST::ROUTINE_OWNER", "localhost",
        "https://localhost", owner._b64_v1(bytes(32)), owner._b64_v1(credential_id),
        owner._b64_v1(bytes(credential)), 0, False, datetime(2026, 1, 1, tzinfo=UTC),
        ("REVIEW_ACCEPT", "USE_ADMIT", "OBSERVE_ONCE"),
    )
    roster = {
        "schema": routine._SCHEMA, "purpose": routine._PURPOSE, "nonce": _test_ref("roster nonce"),
        "credential_ref": routine._credential_ref(enrollment), "release_ref": _test_ref("release"),
        "settings_ref": _test_ref("settings"), "intent_ref": _test_ref("intent"),
        "issued_ns": _WALL - _SECOND, "expires_ns": _WALL + 3 * _SECOND, "maximum_uses": 4,
        "allocations": [], "occurrences": [],
    }
    stations = {}
    for station in (_BOTTOMA, _WINDOWS):
        allocation = {
            "station": station, "boot_ref": _test_ref(station + " boot"),
            "service_ref": _test_ref(station + " service"), "withdrawal_epoch": 1,
            "history_ref": _test_ref(station + " owner receipt history"),
        }
        roster["allocations"].append(allocation)
        path = _test_ledger(tmp_path / station, allocation["history_ref"])
        check, finalize = (_test_ref(station + action) for action in (routine._CHECK, routine._FINALIZE))
        for index, (ref, action, prior) in enumerate(
            ((check, routine._CHECK, None), (finalize, routine._FINALIZE, check))
        ):
            roster["occurrences"].append({
                "occurrence_ref": ref, "action": action, "prior_ref": prior, "station": station,
                "starts_ns": _WALL + index * _SECOND, "ends_ns": _WALL + (index + 1) * _SECOND,
                "starts_tick": _TICK + index * _SECOND, "ends_tick": _TICK + (index + 1) * _SECOND,
                "worker_ns": _SECOND // 2,
            })
        stations[station] = SimpleNamespace(allocation=allocation, path=path, check=check, finalize=finalize)

    def sign(raw, counter=7, flags=0x05, rp_id=b"localhost"):
        pending = owner._begin_source_use_authentication_v1(
            enrollment, operation="GET", challenge=routine._routine_challenge_v1(raw))
        auth_data = sha256(rp_id).digest() + bytes((flags,)) + counter.to_bytes(4, "big")
        signature = key.sign(auth_data + sha256(pending.client_data).digest(), ec.ECDSA(hashes.SHA256()))
        return owner._RawSourceUseResponseV1("GET", credential_id, pending.client_data, auth_data,
                                            signature, None, None)

    raw = history._canonical(roster)
    assertion = sign(raw)
    for state in stations.values():
        state.guard = routine._RoutineGuardV1(
            **state.allocation, history_identity=routine._history_identity(state.path),
            **{name: roster[name] for name in ("release_ref", "settings_ref", "intent_ref")},
            enrollment=enrollment, approval_ref=routine._approval_ref(raw, assertion),
            previous_counter=6, approved_counter=7, observed_tick=clock.tick, revoked=False,
        )

    def open_routine(station=_WINDOWS, *, original=raw, proof=assertion, reader=None):
        state = stations[station]
        if reader is None:
            reader = lambda: replace(state.guard, observed_tick=clock.tick)
        return routine._OfflineRoutineV1(original, proof, state.path, reader)

    return SimpleNamespace(clock=clock, roster=roster, raw=raw, assertion=assertion, sign=sign,
                           open=open_routine, windows=stations[_WINDOWS], bottoma=stations[_BOTTOMA])


def test_one_owner_proof_binds_disjoint_preassigned_occurrences(local_case, monkeypatch):
    case = local_case
    windows, bottoma = case.open(), case.open(_BOTTOMA)

    def unexpected_prompt(*args, **kwargs):
        pytest.fail("A scheduled routine item tried to start another authentication")

    monkeypatch.setattr(owner, "_begin_source_use_authentication_v1", unexpected_prompt)
    with pytest.raises(history.TreasuryTransportError, match="OUTSIDE_SCOPE"):
        windows.check_local_deadlines_v1(case.bottoma.check)
    with pytest.raises(history.TreasuryTransportError, match="OUTSIDE_SCOPE"):
        windows.finalize_local_receipt_reference_v1(case.windows.check)

    check = windows.check_local_deadlines_v1(case.windows.check)
    assert check.status == "LOCAL_DEADLINES_CURRENT"
    assert bottoma.check_local_deadlines_v1(case.bottoma.check).status == check.status
    assert history._read_record(case.windows.path, "dedicated-routine-claim-" + case.bottoma.check) is None
    case.clock.advance(_SECOND)
    final = windows.finalize_local_receipt_reference_v1(case.windows.finalize)
    raw = history._read_record(case.windows.path, "dedicated-routine-result-" + case.windows.finalize)
    assert final.status == "LOCAL_RECEIPT_REFERENCE_FINALIZED"
    assert final.receipt_ref == history.fingerprint_v1(raw)
    assert b'"prior_receipt_ref":"' + check.receipt_ref.encode("ascii") + b'"' in raw
    assert windows.poll_v1()


def test_first_guard_observation_cannot_be_replaced_by_a_later_healthy_read(local_case):
    current = local_case.windows.guard
    for first in (replace(current, revoked=True), replace(current, observed_tick=0)):
        observations = [first]
        with pytest.raises(history.TreasuryTransportError, match="ROUTINE_AUTHORITY_UNAVAILABLE"):
            local_case.open(reader=lambda: observations.pop() if observations else current)
        assert not observations
    assert local_case.open().poll_v1()


def test_competing_activations_and_occurrence_claims_have_one_winner(local_case):
    case = local_case
    simultaneous = Barrier(2)

    def compete(operation):
        simultaneous.wait(timeout=5)
        try:
            return operation()
        except history.TreasuryTransportError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        sessions = list(pool.map(compete, (case.open, case.open)))
        assert sum(session is not None for session in sessions) == 1
        active = next(session for session in sessions if session is not None)

        def check():
            return active.check_local_deadlines_v1(case.windows.check)

        results = list(pool.map(compete, (check, check)))
    assert sum(result is not None for result in results) == 1
    with pytest.raises(history.TreasuryTransportError, match="ROUTINE_AUTHORITY_UNAVAILABLE"):
        case.open()


@pytest.mark.parametrize("fault", ("noncanonical", "changed_roster", "old_counter", "no_uv", "wrong_rp", "wrong_grant"))
def test_invalid_owner_binding_cannot_activate(local_case, fault):
    case = local_case
    original, assertion = case.raw, case.assertion
    if fault == "noncanonical":
        original += b"\n"
    elif fault == "changed_roster":
        original = history._canonical({**case.roster, "nonce": _test_ref("different roster")})
    elif fault == "old_counter":
        assertion = case.sign(original, counter=6)
        case.windows.guard = replace(case.windows.guard, approved_counter=6)
    elif fault == "no_uv":
        assertion = case.sign(original, flags=0x01)
    elif fault == "wrong_rp":
        assertion = case.sign(original, rp_id=b"other.invalid")
    else:
        case.windows.guard = replace(case.windows.guard, release_ref=_test_ref("unapproved release"))

    case.windows.guard = replace(case.windows.guard, approval_ref=routine._approval_ref(original, assertion))
    with pytest.raises(history.TreasuryTransportError, match="ROUTINE_AUTHORITY_UNAVAILABLE"):
        case.open(original=original, proof=assertion)
    with closing(sqlite3.connect(case.windows.path)) as database:
        assert database.execute("SELECT purpose FROM receipt").fetchall() == [(routine._HISTORY_ANCHOR,)]


@pytest.mark.parametrize("fault", ("clock", "clock_jump", "expired", "revocation", "generation", "stale_evidence", "missing_evidence", "rollback"))
def test_local_guard_closes_and_cannot_be_reopened_in_place(local_case, fault):
    case = local_case
    state = case.windows
    initial = state.guard
    stale = missing = False

    def reader():
        if missing:
            raise RuntimeError("Synthetic local custody read failure")
        return state.guard if stale else replace(state.guard, observed_tick=case.clock.tick)

    active = case.open(reader=reader)
    active.check_local_deadlines_v1(state.check)
    if fault == "clock":
        case.clock.wall -= 1
    elif fault == "clock_jump":
        case.clock.wall += _SECOND
    elif fault == "expired":
        case.clock.advance(3 * _SECOND)
    elif fault == "revocation":
        state.guard = replace(state.guard, revoked=True, withdrawal_epoch=2)
    elif fault == "generation":
        state.guard = replace(state.guard, service_ref=_test_ref("other generation"))
    elif fault == "stale_evidence":
        stale = True
        case.clock.advance(_SECOND)
    elif fault == "missing_evidence":
        missing = True
    else:
        with closing(sqlite3.connect(state.path)) as database, database:
            database.execute("DELETE FROM receipt WHERE purpose = ?", ("dedicated-routine-claim-" + state.check,))

    assert active.poll_v1() is False
    state.guard = initial
    assert active.poll_v1() is False
    with pytest.raises(history.TreasuryTransportError, match="ROUTINE_AUTHORITY_UNAVAILABLE"):
        case.open()
    active.withdraw_v1()


def test_replaced_history_is_rejected_even_with_the_original_anchor(local_case, tmp_path):
    case = local_case
    session = case.open()
    replacement = _test_ledger(tmp_path / "replacement", case.windows.allocation["history_ref"])
    replacement.replace(case.windows.path)
    assert session.poll_v1() is False
    with pytest.raises(history.TreasuryTransportError):
        case.open()


@pytest.mark.parametrize("failure", ("withdraw", "expire", "receipt_uncertain"))
def test_claim_remains_spent_when_effect_cannot_be_confirmed(local_case, monkeypatch, failure):
    case = local_case
    session = case.open()
    record = history._record
    claimed, resume = Event(), Event()

    def record_with_fault(path, purpose, raw):
        record(path, purpose, raw)
        if purpose == "dedicated-routine-claim-" + case.windows.check:
            claimed.set()
            assert resume.wait(timeout=5)
            if failure == "receipt_uncertain":
                raise sqlite3.OperationalError("Synthetic readback failure")

    monkeypatch.setattr(history, "_record", record_with_fault)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(session.check_local_deadlines_v1, case.windows.check)
        try:
            assert claimed.wait(timeout=5)
            if failure == "withdraw":
                session.withdraw_v1()
            elif failure == "expire":
                case.clock.advance(_SECOND // 2)
        finally:
            resume.set()
        with pytest.raises(history.TreasuryTransportError, match="ROUTINE_AUTHORITY_UNAVAILABLE"):
            pending.result(timeout=5)
    assert history._read_record(case.windows.path, "dedicated-routine-claim-" + case.windows.check)
    assert history._read_record(case.windows.path, "dedicated-routine-result-" + case.windows.check) is None
    assert session.poll_v1() is False
    with pytest.raises(history.TreasuryTransportError, match="ROUTINE_AUTHORITY_UNAVAILABLE"):
        case.open()
