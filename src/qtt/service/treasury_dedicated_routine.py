"""Offline bounded local maintenance under the existing owner proof and receipt primitives.

The guard reader stands for an independently retained local custody observation.
This module supplies no installer, native enrollment, scheduler, route or worker.
Its receipt history belongs outside any restorable service snapshot.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import sqlite3
from threading import Event, Lock
import time

from . import owner_source_use as owner
from . import treasury_receiver as receipts
from ..stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError


_SCHEMA = "QTT_L09_DEDICATED_ROUTINE_V1"
_PURPOSE = "LOCAL_SAFETY_MAINTENANCE"
_CHECK = "CHECK_LOCAL_DEADLINES"
_FINALIZE = "FINALIZE_LOCAL_RECEIPT_REFERENCE"
_STATIONS = ("BOTTOMA", "WINDOWS_OWNER")
_MAX_ROSTER_BYTES = 16_384
_MAX_OCCURRENCES = 16
_MAX_PROFILE_NS = 900_000_000_000
_MAX_WORKER_NS = 10_000_000_000
_MAX_CLOCK_CHANGE_NS = 250_000_000
_MAX_GUARD_AGE_NS = 250_000_000
_HISTORY_ANCHOR = "dedicated_routine_history_v1"
_DENIED = "ROUTINE_AUTHORITY_UNAVAILABLE"


def _require(condition, reason=_DENIED):
    receipts._require(condition, reason)


def _integer(value, minimum=0, maximum=2**63 - 1):
    return type(value) is int and minimum <= value <= maximum


def _fields(row, names):
    _require(type(row) is dict and row.keys() == set(names.split()))


def _digest(value):
    return receipts.fingerprint_v1(receipts._canonical(value))


def _roster(raw):
    row = owner._closed_json_v1(raw, _MAX_ROSTER_BYTES)
    _require(receipts._canonical(row) == raw)
    _fields(row, "schema purpose nonce credential_ref release_ref settings_ref intent_ref "
                 "issued_ns expires_ns maximum_uses allocations occurrences")
    _require(row["schema"] == _SCHEMA and row["purpose"] == _PURPOSE)
    _require(all(receipts._nonce(row[name]) for name in (
        "nonce", "credential_ref", "release_ref", "settings_ref", "intent_ref")))
    issued, expires = row["issued_ns"], row["expires_ns"]
    _require(_integer(issued, 1) and _integer(expires, 1) and 0 < expires - issued <= _MAX_PROFILE_NS)

    allocations = row["allocations"]
    _require(type(allocations) is list and 0 < len(allocations) <= len(_STATIONS))
    stations = {}
    for allocation in allocations:
        _fields(allocation, "station boot_ref service_ref withdrawal_epoch history_ref")
        station = allocation["station"]
        _require(type(station) is str and station in _STATIONS and station not in stations)
        _require(all(receipts._nonce(allocation[name]) for name in ("boot_ref", "service_ref", "history_ref")))
        _require(_integer(allocation["withdrawal_epoch"]))
        stations[station] = allocation
    _require(list(stations) == sorted(stations))
    _require(len({allocation["history_ref"] for allocation in allocations}) == len(stations))

    occurrences = row["occurrences"]
    _require(type(occurrences) is list and _integer(row["maximum_uses"], 1, _MAX_OCCURRENCES)
             and len(occurrences) == row["maximum_uses"])
    slots, last = {}, {}
    for slot in occurrences:
        _fields(slot, "occurrence_ref station action starts_ns ends_ns starts_tick ends_tick worker_ns prior_ref")
        station, ref, action, prior = (slot[name] for name in ("station", "occurrence_ref", "action", "prior_ref"))
        _require(type(station) is str and station in stations and receipts._nonce(ref) and ref not in slots
                 and type(action) is str and action in (_CHECK, _FINALIZE))
        start, end, start_tick, end_tick, worker = (
            slot[name] for name in ("starts_ns", "ends_ns", "starts_tick", "ends_tick", "worker_ns"))
        _require(all(_integer(value, 1) for value in (start, end, start_tick, end_tick, worker))
                 and issued <= start < end <= expires and 0 < end - start == end_tick - start_tick <= receipts._WINDOW_NS
                 and worker <= min(_MAX_WORKER_NS, end - start))
        if station in last:
            previous = last[station]
            _require(previous["ends_ns"] <= start and previous["ends_tick"] <= start_tick)
        if action == _CHECK:
            _require(prior is None)
        else:
            _require(receipts._nonce(prior) and prior in slots and slots[prior]["station"] == station
                     and slots[prior]["action"] == _CHECK)
        slots[ref], last[station] = slot, slot
    _require(set(last) == set(stations))
    _require(occurrences == sorted(occurrences, key=lambda slot: (slot["station"], slot["starts_ns"])))
    return row, stations, slots


def _routine_challenge_v1(raw):
    """Bind the owner's exact reviewed bytes to the existing Hello challenge."""
    _roster(raw)
    return bytes.fromhex(receipts.fingerprint_v1(b"QTT/L09/LOCAL-ROUTINE-HELLO/V1\0" + raw))


def _credential_ref(enrollment):
    return _digest([enrollment.schema_version, enrollment.root_state, enrollment.enrollment_ref,
                    enrollment.approval_sid, enrollment.owner_ref, enrollment.rp_id, enrollment.origin,
                    enrollment.user_handle_b64, enrollment.key_id_b64, enrollment.key_data_b64,
                    enrollment.key_backup_eligible, enrollment.initial_counter])


def _approval_ref(raw, assertion):
    return _digest([receipts.fingerprint_v1(raw), *(owner._b64_v1(value) for value in (
        assertion.key_id, assertion.client_data, assertion.authenticator_data, assertion.signature)),
        None if assertion.user_handle is None else owner._b64_v1(assertion.user_handle)])


@dataclass(frozen=True, slots=True)
class _RoutineGuardV1:
    station: str
    boot_ref: str
    service_ref: str
    withdrawal_epoch: int
    history_ref: str
    history_identity: tuple
    release_ref: str
    settings_ref: str
    intent_ref: str
    enrollment: owner.PublicSourceUseEnrollmentV1
    approval_ref: str
    previous_counter: int
    approved_counter: int
    observed_tick: int
    revoked: bool


@dataclass(frozen=True, slots=True)
class RoutineReceiptV1:
    occurrence_ref: str
    action: str
    status: str
    receipt_ref: str


def _history_identity(path):
    ledger = receipts._ledger_path(path)
    directory, member = ledger.parent.stat(), ledger.stat()
    _require(directory.st_ino != 0 and member.st_ino != 0)
    return (directory.st_dev, directory.st_ino, member.st_dev, member.st_ino)


class _OfflineRoutineV1:
    """Run only the two fixed local operations against a prepositioned receipt history."""

    def __init__(self, raw, assertion, history, observe_guard):
        self._history = history
        self._observe_guard = observe_guard
        self._lock = Lock()
        self._stopped = Event()
        self._retained = {}
        self._last_clock = self._first_clock = None
        self._last_guard_tick = None
        try:
            self._roster, allocations, self._slots = _roster(raw)
            guard = self._read_guard()
            _require(type(guard) is _RoutineGuardV1 and type(guard.station) is str and guard.station in allocations
                     and type(guard.enrollment) is owner.PublicSourceUseEnrollmentV1
                     and type(assertion) is owner._RawSourceUseResponseV1 and assertion.operation == "GET")
            self._allocation = allocations[guard.station]
            self._guard = guard
            self._approval_ref = _approval_ref(raw, assertion)
            _require(self._roster["credential_ref"] == _credential_ref(guard.enrollment))
            wall, _ = self._check(guard)
            pending = owner._begin_source_use_authentication_v1(guard.enrollment, operation="GET",
                                                                challenge=_routine_challenge_v1(raw))
            proof = owner._verify_source_use_response_v1(
                pending, assertion, verified_at_utc=datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=wall // 1000))
            _require(_integer(guard.previous_counter, guard.enrollment.initial_counter, 2**32 - 1)
                     and _integer(guard.approved_counter, 0, 2**32 - 1) and proof.counter == guard.approved_counter
                     and (proof.counter > guard.previous_counter or proof.counter == guard.previous_counter == 0))
            activation = _digest([guard.station, guard.boot_ref, guard.service_ref])
            self._check()
            self._retain("dedicated-routine-activation-" + activation, receipts._canonical({
                "approval_ref": self._approval_ref, "history_ref": guard.history_ref,
                "withdrawal_epoch": guard.withdrawal_epoch,
            }))
            self._check()
        except (ComputationControlPlaneError, OSError, sqlite3.Error, TypeError, ValueError, RecursionError):
            self._stopped.set()
            raise receipts.TreasuryTransportError(_DENIED) from None

    def _read_guard(self):
        try:
            guard = self._observe_guard()
        except Exception:
            raise receipts.TreasuryTransportError(_DENIED) from None
        _require(type(guard) is _RoutineGuardV1)
        return guard

    def _clock(self):
        before, wall, after = time.monotonic_ns(), time.time_ns(), time.monotonic_ns()
        _require(all(_integer(value, 1) for value in (before, wall, after))
                 and 0 <= after - before <= _MAX_CLOCK_CHANGE_NS)
        if self._first_clock is None:
            self._first_clock = (wall, after)
        else:
            prior_wall, prior_tick = self._last_clock
            first_wall, first_tick = self._first_clock
            _require(wall >= prior_wall and before >= prior_tick
                     and abs((wall - first_wall) - (after - first_tick)) <= _MAX_CLOCK_CHANGE_NS)
        self._last_clock = (wall, after)
        return wall, after

    def _check(self, initial=None):
        _require(not self._stopped.is_set())
        guard = self._read_guard() if initial is None else initial
        _require(guard.revoked is False
                 and guard.enrollment == self._guard.enrollment and guard.enrollment.root_state == "ACTIVE"
                 and guard.approval_ref == self._approval_ref
                 and guard.history_identity == self._guard.history_identity == _history_identity(self._history)
                 and type(guard.previous_counter) is type(guard.approved_counter) is int
                 and guard.previous_counter == self._guard.previous_counter
                 and guard.approved_counter == self._guard.approved_counter)
        _require(all(type(getattr(guard, name)) is type(expected) and getattr(guard, name) == expected
                     for name, expected in self._allocation.items()))
        _require(all(getattr(guard, name) == self._roster[name]
                     for name in ("release_ref", "settings_ref", "intent_ref")))
        # The independent owner history is provisioned with its exact anchor.
        with receipts._hold_candidate_heads_v1(self._history):
            _require(receipts._read_record(self._history, _HISTORY_ANCHOR) == guard.history_ref.encode("ascii"))
            for purpose, original in self._retained.items():
                _require(receipts._read_record(self._history, purpose) == original)
        _require(guard.history_identity == _history_identity(self._history))
        wall, tick = self._clock()
        _require(_integer(guard.observed_tick, 1) and 0 <= tick - guard.observed_tick <= _MAX_GUARD_AGE_NS
                 and (self._last_guard_tick is None or guard.observed_tick >= self._last_guard_tick))
        _require(self._roster["issued_ns"] <= wall < self._roster["expires_ns"] and not self._stopped.is_set())
        self._last_guard_tick = guard.observed_tick
        return wall, tick

    def _retain(self, purpose, raw):
        _require(not self._stopped.is_set() and self._guard.history_identity == _history_identity(self._history))
        try:
            receipts._record(self._history, purpose, raw)
            self._retained[purpose] = raw
        except BaseException:
            self._stopped.set()
            raise

    def _perform(self, occurrence_ref, expected_action):
        with self._lock:
            _require(receipts._nonce(occurrence_ref), "ROUTINE_OCCURRENCE_OUTSIDE_SCOPE")
            slot = self._slots.get(occurrence_ref)
            _require(slot is not None and slot["station"] == self._guard.station and slot["action"] == expected_action,
                     "ROUTINE_OCCURRENCE_OUTSIDE_SCOPE")
            claim = "dedicated-routine-claim-" + occurrence_ref
            result = "dedicated-routine-result-" + occurrence_ref
            _require(claim not in self._retained, "ROUTINE_OCCURRENCE_SPENT")
            try:
                wall, tick = self._check()
                _require(slot["starts_ns"] <= wall < slot["ends_ns"] and slot["starts_tick"] <= tick < slot["ends_tick"],
                         "ROUTINE_OCCURRENCE_OUTSIDE_WINDOW")
                deadline = min(slot["ends_tick"], tick + slot["worker_ns"], tick + slot["ends_ns"] - wall)
                prior = slot["prior_ref"]
                prior_record = None if prior is None else self._retained.get("dedicated-routine-result-" + prior)
                _require(prior is None or prior_record is not None, "ROUTINE_PRIOR_RECEIPT_UNAVAILABLE")
                self._retain(claim, receipts._canonical({"approval_ref": self._approval_ref, "slot": slot}))
                current_wall, current_tick = self._check()
                _require(current_wall < slot["ends_ns"] and current_tick < deadline)
                status = "LOCAL_DEADLINES_CURRENT" if prior is None else "LOCAL_RECEIPT_REFERENCE_FINALIZED"
                raw = receipts._canonical({
                    "occurrence_ref": occurrence_ref, "action": expected_action, "status": status,
                    "prior_receipt_ref": None if prior_record is None else receipts.fingerprint_v1(prior_record),
                })
                self._retain(result, raw)
                current_wall, current_tick = self._check()
                _require(current_wall < slot["ends_ns"] and current_tick < deadline)
                return RoutineReceiptV1(occurrence_ref, expected_action, status, receipts.fingerprint_v1(raw))
            except (ComputationControlPlaneError, OSError, sqlite3.Error, TypeError, ValueError, RecursionError):
                self._stopped.set()
                raise receipts.TreasuryTransportError(_DENIED) from None

    def check_local_deadlines_v1(self, occurrence_ref):
        return self._perform(occurrence_ref, _CHECK)

    def finalize_local_receipt_reference_v1(self, occurrence_ref):
        return self._perform(occurrence_ref, _FINALIZE)

    def poll_v1(self):
        """Return whether routine admission remains current; fail closed on an unknown guard."""
        with self._lock:
            try:
                self._check()
                return True
            except (ComputationControlPlaneError, OSError, sqlite3.Error, TypeError, ValueError, RecursionError):
                self._stopped.set()
                return False

    def withdraw_v1(self):
        """Stop local routine admission even after expiry or loss of custody."""
        self._stopped.set()
