"""Deterministic ST12-F model-risk adjudication with permanent NO_TRADE."""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import UTC, datetime
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from enum import StrEnum
from fractions import Fraction
from hashlib import sha256
from math import fsum, isfinite, log1p
from pathlib import Path
from typing import Mapping

from .context import exact_decimal, parse_utc
from .errors import ComputationControlPlaneError, ContractValidationError, ReasonCode
from .serialization import deterministic_json


TERMINAL_PROBABILITY_USE_LIMIT_V2 = "US-01::LP04::SYNTHETIC_CONFORMANCE_ONLY"
_TERMINAL_PROBABILITY_TASK = "PM-SETTLEMENT-YES-V2"
_TERMINAL_PROBABILITY_PROFILE = "KALSHI_US_DCM_DIRECT"
_TERMINAL_PROBABILITY_SLEEVE = "SLEEVE_TEMPORARY_LIQUIDITY_DISLOCATION"
_TERMINAL_PROVENANCE = "SYNTHETIC_CONFORMANCE_ONLY"
_DECIMAL34 = Context(prec=34, rounding=ROUND_HALF_EVEN)
_MAX_PROBABILITY_PROJECTIONS = 4096
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _terminal_digest_v2(prefix, payload):
    return prefix + "::" + sha256(deterministic_json(payload).encode("utf-8")).hexdigest()


def _terminal_clock_ns_v2(timestamp):
    elapsed = parse_utc(timestamp, field_name="terminal probability clock") - _EPOCH
    return (elapsed.days * 86_400 + elapsed.seconds) * 1_000_000_000 + elapsed.microseconds * 1000


def _terminal_check_v2(condition, stage, message, *, reason=ReasonCode.MODEL_ARTIFACT_REQUIRED):
    from .probability_model import ProbabilityModelError

    if not condition:
        raise ProbabilityModelError(stage, message, reason)


def _terminal_scope_v2(scope):
    from .probability_model import ProbabilityArtifactScopeV2

    _terminal_check_v2(
        type(scope) is ProbabilityArtifactScopeV2
        and scope.task_id == _TERMINAL_PROBABILITY_TASK
        and scope.profile_id == _TERMINAL_PROBABILITY_PROFILE
        and scope.sleeve_id == _TERMINAL_PROBABILITY_SLEEVE
        and scope.use_limit_ref == TERMINAL_PROBABILITY_USE_LIMIT_V2
        and scope.provenance == _TERMINAL_PROVENANCE,
        "MODEL_SCOPE_UNAVAILABLE", "scope is outside the selected terminal research cell",
        reason=ReasonCode.INPUT_SCOPE_MISMATCH,
    )


def require_selected_probability_capability_v2(*, profile_id, task_id):
    """Resolve current ingress scope for the selected three profiles and eight tasks."""
    from .models import TerminalProbabilityTaskV2

    _terminal_check_v2(
        profile_id in (_TERMINAL_PROBABILITY_PROFILE, "POLYMARKET_US_RETAIL_DIRECT", "GEMINI_TITAN_DIRECT"),
        "OWNER_EXCLUDED", "profile is outside the selected research roster",
        reason=ReasonCode.INPUT_SCOPE_MISMATCH,
    )
    missing_owner = {
        TerminalProbabilityTaskV2.QAML_FILL: "PRIVATE_ORDER_FILL_CUSTODY",
        TerminalProbabilityTaskV2.QAML_MARKOUT: "PRIVATE_FILL_AND_HORIZON_BOOK_CUSTODY",
        TerminalProbabilityTaskV2.TLD_POSITIVE_CASH: "MATURED_DELAY_EXPERIMENT_AND_ACCOUNTING",
        TerminalProbabilityTaskV2.TLD_CASH: "MATURED_DELAY_EXPERIMENT_AND_ACCOUNTING",
        TerminalProbabilityTaskV2.PORR_POSITIVE_CASH: "OFFICIAL_RELEASE_AND_MATURED_ACCOUNTING",
        TerminalProbabilityTaskV2.PORR_CASH: "OFFICIAL_RELEASE_AND_MATURED_ACCOUNTING",
    }.get(task_id)
    if missing_owner is not None:
        _terminal_check_v2(False, "UNAVAILABLE_CAPABILITY::" + missing_owner,
                           "task requires its own original admitted feature and label authority",
                           reason=ReasonCode.INPUT_OWNER_MISSING)
    _terminal_check_v2(
        task_id in (TerminalProbabilityTaskV2.SETTLEMENT_YES, TerminalProbabilityTaskV2.BINARY_FAIR_VALUE),
        "MODEL_SCOPE_UNAVAILABLE", "probability task is outside the selected task roster",
        reason=ReasonCode.INPUT_SCOPE_MISMATCH,
    )
    _terminal_check_v2(
        profile_id == _TERMINAL_PROBABILITY_PROFILE,
        "UNAVAILABLE_CAPABILITY::PROFILE_SCHEDULE_AND_TERMS_BINDING",
        "profile has no separately admitted prospective schedule and terminal model binding in this research cell",
        reason=ReasonCode.INPUT_OWNER_MISSING,
    )


def _terminal_query_v2(*, scope, source, context):
    from .models import TerminalProbabilityMarketBenchmarkV2
    from .probability_model import ProbabilityQueryV2

    _terminal_scope_v2(scope)
    _terminal_check_v2(
        scope.profile_id == context.scope.venue_scope_id
        and scope.market_scope_ref == source.market_id
        and scope.contract_terms_ref == source.terms_ref
        and scope.source_version_ref == source.source_version_ref
        and scope.source_epoch_ref == source.source_epoch_id
        and scope.source_rights_ref == source.source_rights_ref
        and scope.horizon_or_lead_bucket == source.lead_bucket
        and source.provenance == scope.provenance,
        "MODEL_SCOPE_UNAVAILABLE", "source terms, epoch or rights fall outside the artifact cell",
        reason=ReasonCode.INPUT_SCOPE_MISMATCH,
    )
    bid, ask, bid_qty, ask_qty, tick, payout = (
        Fraction(Decimal(value)) for value in (
            source.yes_bid, source.yes_ask, source.bid_contracts, source.ask_contracts,
            source.tick, source.payout,
        )
    )
    total_qty = bid_qty + ask_qty
    hours = Fraction(source.scheduled_resolution_ns - source.book_available_ns, 3_600_000_000_000)
    _terminal_check_v2(
        0 <= bid <= ask <= payout == 1 and tick > 0
        and min(bid_qty, ask_qty) >= 0 and total_qty > 0 and hours >= 0,
        "TERMINAL_FEATURE_DOMAIN", "selected two-sided book fails probability and payout domains",
        reason=ReasonCode.INVALID_NUMERIC_INPUT,
    )
    midpoint = (bid + ask) / 2
    microprice = (ask * bid_qty + bid * ask_qty) / total_qty
    try:
        values = (
            float(midpoint / payout),
            log1p(float(hours)),
            float((ask - bid) / tick),
            float((bid_qty - ask_qty) / total_qty),
            float((microprice - midpoint) / tick),
            log1p(float(total_qty)),
        )
    except (OverflowError, ValueError) as exc:
        from .probability_model import ProbabilityModelError

        raise ProbabilityModelError("TERMINAL_FEATURE_DOMAIN", "source features cannot be represented as finite binary64") from exc
    source_key = (
        source.market_id, source.event_id, source.series_id, source.instrument_id, source.snapshot_id,
        source.source_epoch_id, source.input_version, source.source_version_ref, source.source_rights_ref,
        source.schedule_revision, source.schedule_observation_ref, source.schedule_publication_ref,
        source.book_publication_ref, source.terms_ref, source.terms_version, source.decision_anchor_ns,
        source.scheduled_resolution_ns, source.book_available_ns, source.schedule_available_ns,
        source.expires_at_ns, source.yes_bid, source.yes_ask, source.bid_contracts, source.ask_contracts,
        source.tick, source.payout, source.provenance, source.no_void_proof_ref, source.lead_bucket,
    )
    lock = _terminal_digest_v2("ROLE-07-TERMINAL-INPUT-V2", (
        scope, context.execution_identity_tuple, source_key, tuple(value.hex() for value in values),
    ))
    benchmark = TerminalProbabilityMarketBenchmarkV2(
        _terminal_decimal_v2(bid / payout), _terminal_decimal_v2(midpoint / payout),
        _terminal_decimal_v2(ask / payout), source.book_publication_ref,
    )
    return ProbabilityQueryV2(scope, lock, values), benchmark


def prepare_terminal_probability_query_v2(*, scope, publication, context, schedule_publication=None):
    """Build the immutable numerical query from the existing accepted source owner."""
    from .input_resolver import resolve_public_terminal_feature_input_v1

    source = resolve_public_terminal_feature_input_v1(
        publication=publication, context=context, schedule_publication=schedule_publication,
        lead_bucket=scope.horizon_or_lead_bucket,
    )
    return _terminal_query_v2(scope=scope, source=source, context=context)[0]


def _terminal_decimal_v2(value: Fraction) -> Decimal:
    with localcontext(_DECIMAL34):
        return Decimal(value.numerator) / Decimal(value.denominator)


@dataclass(frozen=True, slots=True)
class CalibratedProbabilityPredictionReceiptV1:
    receipt_id: str
    artifact_id: str
    context: object
    query: object
    projection: object
    calibration_receipt_ref: str
    uncertainty_packet_ref: str
    source_receipt_refs: tuple[str, ...]
    valid_until_ns: int


@dataclass(frozen=True, slots=True)
class ProbabilityPayoutValidityEvidenceV2:
    receipt_id: str
    query_lock_id: str
    contract_terms_ref: str
    contract_terms_version: str
    proof_ref: str
    p_valid: Decimal
    expected_void_payout: Decimal
    void_impossible: bool
    valid_until_ns: int


class ContractualProbabilityValidityOwnerV2:
    """Separately issued synthetic contractual validity and void payout proof."""

    def __init__(self, *, terms_owner_context):
        from threading import RLock

        _terminal_check_v2(type(terms_owner_context) is object, "PAYOUT_VALIDITY_UNAVAILABLE",
                           "payout validity ownership requires the original terms context")
        self._terms_owner_context = terms_owner_context
        self._lock = RLock()
        self._records = {}

    def issue_v2(
        self, *, terms_owner_context, scope, publication, context, proof_ref,
        valid_until_ns, p_valid=None, expected_void_payout=None,
        void_impossible=False, schedule_publication=None,
    ):
        from .input_resolver import resolve_public_terminal_feature_input_v1

        _terminal_check_v2(terms_owner_context is self._terms_owner_context,
                           "PAYOUT_VALIDITY_UNAVAILABLE", "original contractual proof issuer changed")
        source = resolve_public_terminal_feature_input_v1(
            publication=publication, context=context, schedule_publication=schedule_publication,
            lead_bucket=scope.horizon_or_lead_bucket,
        )
        query, _benchmark = _terminal_query_v2(scope=scope, source=source, context=context)
        _terminal_check_v2(
            type(void_impossible) is bool and type(proof_ref) is str and bool(proof_ref)
            and type(valid_until_ns) is int
            and source.decision_anchor_ns < valid_until_ns <= source.expires_at_ns,
            "PAYOUT_VALIDITY_UNAVAILABLE", "contractual proof lacks bounded terms and validity",
        )
        if void_impossible:
            _terminal_check_v2(proof_ref == source.no_void_proof_ref and p_valid is None
                               and expected_void_payout is None,
                               "PAYOUT_VALIDITY_UNAVAILABLE", "no-void proof is not explicitly present in the original terms")
            p_valid, expected_void_payout = Decimal(1), Decimal(0)
        else:
            _terminal_check_v2(False, "PAYOUT_VALIDITY_UNAVAILABLE",
                               "no admitted producer of p_valid and expected void payout is available")
        ref = _terminal_digest_v2("ROLE-07-FAIR-VALUE-TERMS-V2", (
            query.input_lock_id, source.terms_ref, source.terms_version, proof_ref,
            p_valid, expected_void_payout, void_impossible, valid_until_ns,
        ))
        result = ProbabilityPayoutValidityEvidenceV2(
            ref, query.input_lock_id, source.terms_ref, source.terms_version, proof_ref,
            p_valid, expected_void_payout, void_impossible, valid_until_ns,
        )
        with self._lock:
            prior = self._records.get(query.input_lock_id)
            _terminal_check_v2(prior is None or prior == result,
                               "PAYOUT_VALIDITY_UNAVAILABLE", "conflicting contractual proof for the request lock")
            _terminal_check_v2(prior is not None or len(self._records) < _MAX_PROBABILITY_PROJECTIONS,
                               "PAYOUT_VALIDITY_UNAVAILABLE", "contractual proof capacity exceeded")
            return self._records.setdefault(query.input_lock_id, result)

    def require_v2(self, *, source, query_lock_id, evaluated_ns):
        with self._lock:
            record = self._records.get(query_lock_id)
            _terminal_check_v2(
                record is not None and record.contract_terms_ref == source.terms_ref
                and record.contract_terms_version == source.terms_version and evaluated_ns < record.valid_until_ns,
                "PAYOUT_VALIDITY_UNAVAILABLE", "unconditional payout lacks current independent validity or no-void proof",
            )
            return record


@dataclass(frozen=True, slots=True)
class ProbabilityModelArtifactReadbackV2:
    artifact_id: str
    artifact_bytes: bytes
    fit_input_lock_id: str
    bank_id: str
    calibration_receipt_ref: str
    use_limit_ref: str
    rollback_ref: str


@dataclass(frozen=True, slots=True)
class _InstalledTerminalProbabilityArtifactV2:
    artifact: object
    bank: object
    calibration: object
    readback: ProbabilityModelArtifactReadbackV2


class CalibratedProbabilityModelOwnerV1:
    """ROLE-07 custody of artifacts and compact offline-issued terminal scores."""

    def __init__(self, *, scope, evidence_owner, owner_context, artifact_directory,
                 payout_validity_owner=None):
        from threading import RLock
        from .evidence import ComputationEvidenceServiceV1

        _terminal_scope_v2(scope)
        _terminal_check_v2(
            type(evidence_owner) is ComputationEvidenceServiceV1 and type(owner_context) is object
            and (payout_validity_owner is None or
                 (type(payout_validity_owner) is ContractualProbabilityValidityOwnerV2
                  and payout_validity_owner._terms_owner_context is not owner_context)),
            "MODEL_ISSUER_UNAVAILABLE", "original independent model, evidence and terms owners required",
        )
        evidence_binding = evidence_owner._probability_review_v2()
        _terminal_check_v2(evidence_binding[2] is not owner_context,
                           "MODEL_ISSUER_UNAVAILABLE", "ROLE-07 cannot hold independent review authority")
        self._scope = scope
        self._evidence_owner = evidence_owner
        self._owner_context = owner_context
        self._terms_owner = payout_validity_owner
        self._store = Path(artifact_directory).resolve(strict=True)
        _terminal_check_v2(self._store.is_dir(), "MODEL_ARTIFACT_UNAVAILABLE", "model artifact directory unavailable")
        self._lock = RLock()
        self._incumbent = None
        self._artifacts = {}
        self._projections = {}
        self._projection_refusals = {}
        self._comparators = {}
        self._drift = {}
        self._maturity_watermarks = {}
        self._drift_receipts = {}

    @property
    def incumbent_artifact_id(self):
        with self._lock:
            return self._incumbent

    def _require_owner(self, owner_context):
        _terminal_check_v2(owner_context is self._owner_context, "MODEL_ISSUER_UNAVAILABLE",
                           "original ROLE-07 owner context required")

    def _record_path(self, artifact_id):
        from re import fullmatch

        _terminal_check_v2(type(artifact_id) is str and fullmatch(r"[0-9a-f]{64}", artifact_id),
                           "MODEL_ARTIFACT_UNAVAILABLE", "malformed artifact identity")
        return self._store / (artifact_id + ".json")

    @staticmethod
    def _bounded_read(path, expected):
        _terminal_check_v2(not path.is_symlink(), "MODEL_ARTIFACT_INTEGRITY",
                           "the model artifact path is not the issued data-only file")
        try:
            with path.open("rb") as stream:
                readback = stream.read(len(expected) + 1)
        except OSError as exc:
            from .probability_model import ProbabilityModelError

            raise ProbabilityModelError("MODEL_ARTIFACT_UNAVAILABLE", "immutable artifact readback is unavailable") from exc
        _terminal_check_v2(readback == expected, "MODEL_ARTIFACT_INTEGRITY", "immutable model bytes changed")
        return readback

    def _persist(self, path, raw):
        from os import fsync, link, name, rename
        from tempfile import NamedTemporaryFile

        if path.exists() or path.is_symlink():
            self._bounded_read(path, raw)
            return
        staged = None
        try:
            with NamedTemporaryFile(dir=self._store, prefix="role07-", suffix=".tmp", delete=False) as stream:
                staged = Path(stream.name)
                stream.write(raw)
                stream.flush()
                fsync(stream.fileno())
            try:
                if name == "nt":
                    rename(staged, path)
                else:
                    link(staged, path)
            except FileExistsError:
                pass
            self._bounded_read(path, raw)
        except OSError as exc:
            from .probability_model import ProbabilityModelError

            raise ProbabilityModelError("MODEL_ARTIFACT_UNAVAILABLE", "atomic model artifact persistence failed") from exc
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)

    def _quarantine_path(self, artifact_id):
        return self._record_path(artifact_id).with_suffix(".quarantine.json")

    def _quarantine_bytes(self, artifact_id):
        return deterministic_json({
            "artifact_id": artifact_id, "use_limit_ref": self._scope.use_limit_ref,
            "risk_state": "QUARANTINED", "schema": "QTT_ROLE07_RESEARCH_QUARANTINE_V2",
        }).encode("utf-8")

    def _retain_quarantine(self, artifact_id):
        self._persist(self._quarantine_path(artifact_id), self._quarantine_bytes(artifact_id))

    def install_research_artifact_v2(
        self, *, owner_context, artifact, bank, calibration_receipt,
    ) -> ProbabilityModelArtifactReadbackV2:
        from .evidence import CalibrationValidationReceiptV1
        from .probability_model import (
            ClassificationArtifactV2, ProbabilityUncertaintyBankV2,
            decode_probability_artifact, encode_probability_artifact,
        )

        self._require_owner(owner_context)
        self._evidence_owner.require_probability_evidence_v2(calibration_receipt)
        _terminal_check_v2(
            type(artifact) is ClassificationArtifactV2 and artifact.scope == self._scope
            and type(bank) is ProbabilityUncertaintyBankV2
            and bank.artifact_id == artifact.artifact_id and bank.fit_input_lock_id == artifact.fit_input_lock_id,
            "MODEL_ARTIFACT_UNAVAILABLE", "scope and ordered uncertainty bank do not bind this artifact",
        )
        _terminal_check_v2(
            type(calibration_receipt) is CalibrationValidationReceiptV1 and calibration_receipt.scope == artifact.scope
            and calibration_receipt.artifact_id == artifact.artifact_id
            and calibration_receipt.bank_id == bank.bank_id
            and calibration_receipt.fit_input_lock_id == artifact.fit_input_lock_id,
            "CALIBRATION_UNAVAILABLE", "independent calibration does not bind exact artifact and bank",
        )
        raw = encode_probability_artifact(artifact)
        decoded = decode_probability_artifact(raw)
        _terminal_check_v2(decoded == artifact and decoded.artifact_id == artifact.artifact_id,
                           "MODEL_ARTIFACT_INTEGRITY", "canonical artifact readback differs from issued artifact")
        readback = ProbabilityModelArtifactReadbackV2(
            decoded.artifact_id, raw, decoded.fit_input_lock_id, bank.bank_id, calibration_receipt.receipt_id,
            decoded.scope.use_limit_ref, decoded.scope.rollback_ref,
        )
        with self._lock:
            prior = self._artifacts.get(readback.artifact_id)
            if prior is not None:
                _terminal_check_v2(prior.readback == readback and prior.calibration is calibration_receipt,
                                   "MODEL_ARTIFACT_INTEGRITY", "conflicting immutable model artifact identity")
                return self.readback_artifact_v2(readback.artifact_id)
            _terminal_check_v2(len(self._artifacts) < 32, "MODEL_ARTIFACT_UNAVAILABLE", "research artifact capacity exceeded")
            self._persist(self._record_path(readback.artifact_id), raw)
            marker = self._quarantine_path(readback.artifact_id)
            quarantined = marker.exists() or marker.is_symlink()
            if quarantined:
                self._bounded_read(marker, self._quarantine_bytes(readback.artifact_id))
            self._artifacts[readback.artifact_id] = _InstalledTerminalProbabilityArtifactV2(
                decoded, bank, calibration_receipt, readback,
            )
            self._drift[readback.artifact_id] = ProbabilityDriftStateV2(quarantined=quarantined)
            return readback

    def readback_artifact_v2(self, artifact_id) -> ProbabilityModelArtifactReadbackV2:
        with self._lock:
            installed = self._artifacts.get(artifact_id)
            _terminal_check_v2(installed is not None, "MODEL_ARTIFACT_UNAVAILABLE", "unknown research artifact")
            self._bounded_read(self._record_path(artifact_id), installed.readback.artifact_bytes)
            return installed.readback

    def rehydrate_research_artifact_v2(self, *, owner_context, calibration_receipt, bank):
        """Cold readback from bytes plus original independent evidence and bank custody."""
        from .evidence import CalibrationValidationReceiptV1
        from .probability_model import ProbabilityModelError, decode_probability_artifact

        self._require_owner(owner_context)
        self._evidence_owner.require_probability_evidence_v2(calibration_receipt)
        _terminal_check_v2(type(calibration_receipt) is CalibrationValidationReceiptV1,
                           "CALIBRATION_UNAVAILABLE", "original independent calibration is required for cold readback")
        path = self._record_path(calibration_receipt.artifact_id)
        _terminal_check_v2(not path.is_symlink(), "MODEL_ARTIFACT_INTEGRITY", "artifact path changed")
        try:
            with path.open("rb") as stream:
                encoded = stream.read(2 * 1024 * 1024 + 1)
        except OSError as exc:
            raise ProbabilityModelError("MODEL_ARTIFACT_UNAVAILABLE", "persisted model artifact is absent") from exc
        _terminal_check_v2(sha256(encoded).hexdigest() == calibration_receipt.artifact_id,
                           "MODEL_ARTIFACT_INTEGRITY", "persisted artifact differs from original review")
        return self.install_research_artifact_v2(
            owner_context=owner_context, artifact=decode_probability_artifact(encoded),
            bank=bank, calibration_receipt=calibration_receipt,
        )

    def select_research_artifact_v2(self, *, owner_context, artifact_id, expected_incumbent, evaluated_at):
        """Explicit scoped incumbent selection and rollback share one compare-and-set owner."""
        self._require_owner(owner_context)
        evaluated_ns = _terminal_clock_ns_v2(evaluated_at)
        with self._lock:
            _terminal_check_v2(expected_incumbent == self._incumbent, "MODEL_POINTER_CONFLICT",
                               "research incumbent advanced since selection")
            self.readback_artifact_v2(artifact_id)
            self._require_current_artifact_v2(artifact_id, evaluated_ns=evaluated_ns)
            _terminal_check_v2(not self._drift[artifact_id].quarantined, "MODEL_DRIFT_QUARANTINED",
                               "a quarantined artifact cannot become the selected research incumbent")
            self._incumbent = artifact_id

    def _require_current_artifact_v2(self, artifact_id, *, evaluated_ns):
        installed = self._artifacts.get(artifact_id)
        _terminal_check_v2(installed is not None, "MODEL_ARTIFACT_UNAVAILABLE", "qualified research artifact is absent")
        try:
            calibration = self._evidence_owner.require_probability_evidence_v2(installed.calibration)
        except ComputationControlPlaneError as exc:
            from .probability_model import ProbabilityModelError

            raise ProbabilityModelError("CALIBRATION_UNAVAILABLE", "original independent calibration is unavailable") from exc
        valid_from = _terminal_clock_ns_v2(calibration.valid_from)
        valid_until = _terminal_clock_ns_v2(calibration.valid_until)
        _terminal_check_v2(valid_from <= evaluated_ns < valid_until,
                           "MODEL_ARTIFACT_EXPIRED", "artifact and independent calibration are outside their validity")
        return installed

    def issue_prediction_v2(
        self, *, owner_context, publication, context, schedule_publication=None,
    ) -> CalibratedProbabilityPredictionReceiptV1:
        """Run the scoped artifact/bank only away from the public service path."""
        from .input_resolver import resolve_public_terminal_feature_input_v1
        from .probability_model import ProbabilityModelError, score_probability_offline

        self._require_owner(owner_context)
        source = resolve_public_terminal_feature_input_v1(
            publication=publication, context=context, schedule_publication=schedule_publication,
            lead_bucket=self._scope.horizon_or_lead_bucket,
        )
        query, _benchmark = _terminal_query_v2(scope=self._scope, source=source, context=context)
        with self._lock:
            artifact_id = self._incumbent
            installed = self._require_current_artifact_v2(artifact_id, evaluated_ns=source.decision_anchor_ns)
            _terminal_check_v2(not self._drift[artifact_id].quarantined, "MODEL_DRIFT_QUARANTINED",
                               "the learned artifact is quarantined")
        try:
            projection = score_probability_offline(installed.artifact, installed.bank, query)
        except ProbabilityModelError as exc:
            if exc.probability_reason not in {"MODEL_OUT_OF_DISTRIBUTION", "UNCERTAINTY_BANK_UNAVAILABLE"}:
                raise
            current = resolve_public_terminal_feature_input_v1(
                publication=publication, context=context, schedule_publication=schedule_publication,
                lead_bucket=self._scope.horizon_or_lead_bucket,
            )
            with self._lock:
                key = artifact_id, query.input_lock_id
                if (current == source and self._incumbent == artifact_id
                        and len(self._projection_refusals) < _MAX_PROBABILITY_PROJECTIONS):
                    self._projection_refusals.setdefault(key, exc.probability_reason)
            raise
        valid_until_ns = min(source.expires_at_ns, _terminal_clock_ns_v2(installed.calibration.valid_until))
        source_refs = tuple(dict.fromkeys((
            source.book_publication_ref, source.schedule_publication_ref, source.schedule_observation_ref,
            source.source_rights_ref, source.terms_ref,
        )))
        uncertainty_ref = _terminal_digest_v2("ROLE-07-UNCERTAINTY-V2", (
            artifact_id, installed.bank.bank_id, query.input_lock_id,
            projection.epistemic_lower.hex(), projection.epistemic_upper.hex(), valid_until_ns,
        ))
        receipt_ref = _terminal_digest_v2("ROLE-07-PREDICTION-V2", (
            query.input_lock_id, artifact_id, installed.calibration.receipt_id, uncertainty_ref,
            projection.raw_margin.hex(), projection.calibrated_probability.hex(), source_refs,
        ))
        receipt = CalibratedProbabilityPredictionReceiptV1(
            receipt_ref, artifact_id, context, query, projection, installed.calibration.receipt_id,
            uncertainty_ref, source_refs, valid_until_ns,
        )
        current_source = resolve_public_terminal_feature_input_v1(
            publication=publication, context=context, schedule_publication=schedule_publication,
            lead_bucket=self._scope.horizon_or_lead_bucket,
        )
        with self._lock:
            _terminal_check_v2(current_source == source and artifact_id == self._incumbent
                               and not self._drift[artifact_id].quarantined,
                               "MODEL_POINTER_CONFLICT", "artifact or original source changed during offline prediction",
                               reason=ReasonCode.INPUT_SCOPE_MISMATCH)
            key = artifact_id, query.input_lock_id
            prior = self._projections.get(key)
            _terminal_check_v2(prior is None or prior == receipt, "MODEL_ARTIFACT_INTEGRITY",
                               "conflicting predictions for one immutable lock")
            _terminal_check_v2(prior is not None or len(self._projections) < _MAX_PROBABILITY_PROJECTIONS,
                               "MODEL_ARTIFACT_UNAVAILABLE", "bounded projection capacity")
            return self._projections.setdefault(key, receipt)

    def install_comparator_v2(self, *, owner_context, receipt):
        from .evidence import ProbabilityComparatorReceiptV2

        self._require_owner(owner_context)
        self._evidence_owner.require_probability_evidence_v2(receipt)
        _terminal_check_v2(type(receipt) is ProbabilityComparatorReceiptV2
                           and receipt.target_scope == self._scope
                           and receipt.fit_profile_id == self._scope.profile_id,
                           "MODEL_SCOPE_UNAVAILABLE", "comparator has a different profile or target scope",
                           reason=ReasonCode.INPUT_SCOPE_MISMATCH)
        slot = "EXACT_SCOPE" if receipt.broader_authority_ref is None else "BROADER_RESEARCH_SCOPE"
        with self._lock:
            prior = self._comparators.get(slot)
            _terminal_check_v2(prior is None or prior is receipt, "MODEL_POINTER_CONFLICT",
                               "comparator slot already has a different qualified prior")
            self._comparators[slot] = receipt

    def _require_projection_v2(self, *, query, context, evaluated_ns):
        artifact_id = self._incumbent
        installed = self._require_current_artifact_v2(artifact_id, evaluated_ns=evaluated_ns)
        refusal = self._projection_refusals.get((artifact_id, query.input_lock_id))
        if refusal is not None:
            _terminal_check_v2(False, refusal, "offline qualified computation refused the exact request input")
        receipt = self._projections.get((artifact_id, query.input_lock_id))
        _terminal_check_v2(
            receipt is not None and receipt.query == query and receipt.context == context
            and receipt.projection.bank_id == installed.bank.bank_id
            and receipt.projection.input_lock_id == query.input_lock_id
            and receipt.artifact_id == artifact_id
            and receipt.calibration_receipt_ref == installed.calibration.receipt_id
            and evaluated_ns < receipt.valid_until_ns,
            "REQUEST_UNCERTAINTY_UNAVAILABLE", "no current prediction interval has this immutable request-input lock",
        )
        _terminal_check_v2(receipt.projection.ood_p_value > 0.01, "MODEL_OOD",
                           "learned projection is outside calibration support")
        _terminal_check_v2(not self._drift[artifact_id].quarantined, "MODEL_DRIFT_QUARANTINED",
                           "the selected artifact is quarantined")
        return receipt

    def _read_current_artifact_integrity_v2(self, installed, context_ref):
        from .probability_model import ProbabilityModelError

        try:
            return self.readback_artifact_v2(installed.artifact.artifact_id)
        except ProbabilityModelError as exc:
            artifact_id = installed.artifact.artifact_id
            state = self._drift[artifact_id]
            if not state.quarantined:
                identity = _terminal_digest_v2("ROLE-07-HARD-INTEGRITY-V2", (artifact_id, context_ref))
                failure = ProbabilityDriftObservationV2(identity, (), confirmed_hard_failure="INTEGRITY")
                self._drift[artifact_id] = advance_probability_drift_v2(state, failure)
                self._retain_quarantine(artifact_id)
            raise ProbabilityModelError("MODEL_ARTIFACT_INTEGRITY", "current immutable artifact cannot be read") from exc

    def _read_comparator_v2(self, *, query, benchmark, source, evaluated_ns):
        from .fallback import eligible_terminal_research_comparators_v2
        from .models import ProbabilityComparatorResultV2

        for fallback_scope, comparator in eligible_terminal_research_comparators_v2(self._comparators):
            try:
                self._evidence_owner.require_probability_evidence_v2(comparator)
            except ComputationControlPlaneError:
                continue
            valid_from = _terminal_clock_ns_v2(comparator.valid_from)
            expires = min(source.expires_at_ns, _terminal_clock_ns_v2(comparator.valid_until))
            if valid_from <= evaluated_ns < expires:
                probability = _terminal_decimal_v2(Fraction(
                    2 * comparator.positive_clusters + 1, 2 * comparator.fit_clusters + 2,
                ))
                return ProbabilityComparatorResultV2(
                    comparator.receipt_id, fallback_scope, probability, benchmark,
                    query.input_lock_id, expires, self._scope.use_limit_ref,
                )
        return None

    def resolve_terminal_probability_v2(self, *, request, source):
        from .models import BinaryFairValueResultV2, ProbabilityScoreResultV2, TerminalProbabilityEstimandV2
        from .probability_model import ProbabilityModelError

        query, benchmark = _terminal_query_v2(scope=self._scope, source=source, context=request.context)
        _terminal_check_v2(
            request.expected_input_lock_id is None or request.expected_input_lock_id == query.input_lock_id,
            "REQUEST_INPUT_LOCK_MISMATCH", "requested input lock does not match the original source snapshot",
            reason=ReasonCode.INPUT_SCOPE_MISMATCH,
        )
        evaluated_ns = _terminal_clock_ns_v2(request.requested_at)
        _terminal_check_v2(source.decision_anchor_ns <= evaluated_ns < source.expires_at_ns,
                           "PIT_FRESHNESS_EXPIRED", "source or clock receipt expired at the request time",
                           reason=ReasonCode.FRESHNESS_VIOLATION)
        validity = None
        if request.estimand is TerminalProbabilityEstimandV2.UNCONDITIONAL:
            _terminal_check_v2(self._terms_owner is not None, "PAYOUT_VALIDITY_UNAVAILABLE",
                               "unconditional payout requires a separate original terms owner")
            validity = self._terms_owner.require_v2(
                source=source, query_lock_id=query.input_lock_id, evaluated_ns=evaluated_ns,
            )
        with self._lock:
            try:
                receipt = self._require_projection_v2(query=query, context=request.context, evaluated_ns=evaluated_ns)
            except ProbabilityModelError:
                result = self._read_comparator_v2(
                    query=query, benchmark=benchmark, source=source, evaluated_ns=evaluated_ns,
                )
                if result is None:
                    raise
                probability = Fraction(result.probability_yes_given_valid)
            else:
                projection = receipt.projection
                probability = Fraction(projection.calibrated_probability)
                result = ProbabilityScoreResultV2(
                    _TERMINAL_PROBABILITY_TASK, receipt.artifact_id, self._scope.scope_id, query.input_lock_id,
                    self._scope.environment_ref, receipt.receipt_id, receipt.calibration_receipt_ref,
                    receipt.uncertainty_packet_ref, self._scope.independent_review_ref, receipt.source_receipt_refs,
                    projection.raw_margin, projection.calibrated_probability, projection.epistemic_lower,
                    projection.epistemic_upper, projection.aleatoric_variance, projection.ood_p_value,
                    receipt.valid_until_ns, benchmark, self._scope.use_limit_ref,
                )
        if request.estimand is TerminalProbabilityEstimandV2.YES_GIVEN_VALID:
            return result
        conditional = probability * Fraction(Decimal(source.payout))
        expected = conditional
        if validity is not None:
            p_valid = Fraction(validity.p_valid)
            expected = p_valid * conditional + (1 - p_valid) * Fraction(validity.expected_void_payout)
        return BinaryFairValueResultV2(
            request.estimand, _terminal_decimal_v2(expected), "USD_PER_CONTRACT",
            validity.receipt_id if validity is not None else None, result,
            result.valid_until_ns if validity is None else min(result.valid_until_ns, validity.valid_until_ns),
        )

    def require_current_public_result_v2(self, result, request):
        from time import time_ns
        from .models import BinaryFairValueResultV2, ProbabilityScoreResultV2

        now = max(time_ns(), _terminal_clock_ns_v2(request.requested_at))
        score = result.probability if type(result) is BinaryFairValueResultV2 else result
        _terminal_check_v2(now < score.valid_until_ns, "MODEL_ARTIFACT_EXPIRED",
                           "the result validity ended before release", reason=ReasonCode.FRESHNESS_VIOLATION)
        if type(score) is ProbabilityScoreResultV2:
            _terminal_check_v2(score.artifact_id == self._incumbent, "MODEL_POINTER_CONFLICT",
                               "the model incumbent changed before response release")
            installed = self._require_current_artifact_v2(score.artifact_id, evaluated_ns=now)
            self._read_current_artifact_integrity_v2(installed, score.request_input_lock_id)
            record = self._projections.get((score.artifact_id, score.request_input_lock_id))
            _terminal_check_v2(record is not None and record.receipt_id == score.prediction_receipt_ref
                               and not self._drift[score.artifact_id].quarantined,
                               "MODEL_ARTIFACT_UNAVAILABLE", "prediction custody or drift changed before release")
        else:
            from .probability_model import ProbabilityModelError

            try:
                self._evidence_owner.require_probability_evidence_v2(self._comparators.get(score.fallback_scope))
            except ComputationControlPlaneError as exc:
                raise ProbabilityModelError(
                    "COMPARATOR_AUTHORITY_UNAVAILABLE", "independent comparator review expired before release",
                ) from exc
        if type(result) is BinaryFairValueResultV2 and result.qualification_receipt_ref is not None:
            with self._terms_owner._lock:
                validity = self._terms_owner._records.get(score.request_input_lock_id)
                _terminal_check_v2(
                    validity is not None and validity.receipt_id == result.qualification_receipt_ref
                    and now < validity.valid_until_ns,
                    "PAYOUT_VALIDITY_UNAVAILABLE", "contractual validity proof changed before release",
                )

    def record_drift_window_v2(self, *, owner_context, receipt, evaluated_at):
        from .evidence import ProbabilityDriftWindowReceiptV2

        self._require_owner(owner_context)
        self._evidence_owner.require_probability_evidence_v2(receipt)
        _terminal_check_v2(type(receipt) is ProbabilityDriftWindowReceiptV2,
                           "DRIFT_EVIDENCE_CONFLICT", "original independently scored maturation receipt required")
        artifact_id, observation = receipt.artifact_id, receipt.observation
        with self._lock:
            _terminal_check_v2(artifact_id in self._drift, "MODEL_ARTIFACT_UNAVAILABLE", "drift artifact is unregistered")
            key = artifact_id, observation.window_ref
            prior = self._drift_receipts.get(key)
            if prior is not None:
                _terminal_check_v2(prior is receipt, "DRIFT_EVIDENCE_CONFLICT", "same window has conflicting original receipt")
                if self._drift[artifact_id].quarantined:
                    self._retain_quarantine(artifact_id)
                return self._drift[artifact_id]
            watermark = self._maturity_watermarks.get(artifact_id)
            _terminal_check_v2(
                receipt.maturity_cutoff <= parse_utc(evaluated_at, field_name="drift evaluated_at")
                and (watermark is None or watermark < receipt.maturity_cutoff),
                "DRIFT_EVIDENCE_CONFLICT", "maturity window is not new, ordered and already mature",
            )
            next_state = advance_probability_drift_v2(self._drift[artifact_id], observation)
            self._drift[artifact_id] = next_state
            self._maturity_watermarks[artifact_id] = receipt.maturity_cutoff
            self._drift_receipts[key] = receipt
            if next_state.quarantined:
                self._retain_quarantine(artifact_id)
            return next_state

    def rearm_research_artifact_v2(self, *, owner_context, receipt, evaluated_at):
        from dataclasses import replace
        from .evidence import ProbabilityRiskRearmReceiptV2

        self._require_owner(owner_context)
        self._evidence_owner.require_probability_evidence_v2(receipt)
        evaluated_ns = _terminal_clock_ns_v2(evaluated_at)
        _terminal_check_v2(type(receipt) is ProbabilityRiskRearmReceiptV2
                           and evaluated_ns < _terminal_clock_ns_v2(receipt.valid_until),
                           "DRIFT_REARM_UNAUTHORIZED", "independent risk review has expired or is mismatched")
        with self._lock:
            self._require_current_artifact_v2(receipt.artifact_id, evaluated_ns=evaluated_ns)
            state = self._drift[receipt.artifact_id]
            reviewed_green_receipts = tuple(
                self._drift_receipts[(receipt.artifact_id, window_ref)].receipt_id
                for window_ref in state.green_window_refs
            )
            _terminal_check_v2(
                state.quarantined and receipt.recovery_window_refs == reviewed_green_receipts,
                "DRIFT_REARM_UNAUTHORIZED", "current quarantine lacks two independently reviewed green windows",
            )
            self.readback_artifact_v2(receipt.artifact_id)
            marker_path = self._quarantine_path(receipt.artifact_id)
            retained = self._bounded_read(marker_path, self._quarantine_bytes(receipt.artifact_id))
            sealed_rearm_name = sha256(receipt.receipt_id.encode("ascii")).hexdigest()
            self._persist(self._store / (sealed_rearm_name + ".rearm.json"), retained)
            marker_path.unlink()
            self._drift[receipt.artifact_id] = replace(
                state, quarantined=False, breach_streak=0, green_window_refs=(), last_rearm_ref=receipt.receipt_id,
            )
            return self._drift[receipt.artifact_id]


def terminal_probability_drift_targets_v2(feature_names, *, calibration_diagnostics=False):
    """Freeze the complete TVP family before the current window is observed."""
    feature_targets = tuple(
        f"{feature}::{statistic}"
        for feature in _refs(feature_names, "TVP drift feature order", required=True)
        for statistic in ("STANDARDIZED_MEAN", "STANDARDIZED_SECOND_MOMENT", "MISSING_RATE")
    )
    calibration_targets = ("CALIBRATION_INTERCEPT", "CALIBRATION_SLOPE") if calibration_diagnostics else ()
    return feature_targets + (
        "TARGET_BASE_RATE", "BRIER", "LOG_LOSS", "RELIABILITY_ECE", *calibration_targets, "OOD_RATE",
        "SOURCE_COMPOSITION", "RIGHTS_COMPOSITION", "FRESHNESS_COMPOSITION",
        "LATENCY_COMPOSITION", "REVISION_COMPOSITION",
    )


@dataclass(frozen=True, slots=True)
class ProbabilityDriftMetricBankV2:
    """Aligned observed and resampled scalar functionals from the metric owners."""

    plan_id: str
    target_names: tuple[str, ...]
    observed_values: tuple[float, ...]
    draws: tuple[tuple[float, ...], ...]


def probability_drift_mean_bank_v2(plan, *, target_names, cluster_values):
    """Reduce mean functionals on already grouped cluster means and the shared tape."""
    from .implementation_registry import _PairedClusterPlanV36

    _terminal_check_v2(type(plan) is _PairedClusterPlanV36,
                       "DEPENDENCE_METHOD_UNAVAILABLE", "a frozen paired cluster plan is required")
    width = len(_refs(target_names, "drift mean targets", required=True))
    cluster_count = len(plan.spec.ordered_source_cluster_ids)
    _terminal_check_v2(
        type(cluster_values) is tuple and len(cluster_values) == cluster_count
        and all(type(row) is tuple and len(row) == width
                and all(type(value) is float and isfinite(value) for value in row) for row in cluster_values),
        "DRIFT_METRIC_UNAVAILABLE", "cluster values must match all declared drift mean targets",
    )
    columns = tuple(zip(*cluster_values, strict=True))
    observed = tuple(fsum(column) / cluster_count for column in columns)
    draws = tuple(
        tuple(fsum(column[index] for index in draw) / cluster_count for column in columns)
        for draw in plan.indices
    )
    return ProbabilityDriftMetricBankV2(plan.spec.plan_id, target_names, observed, draws)


@dataclass(frozen=True, slots=True)
class ProbabilityDriftMetricResultV2:
    name: str
    reference_value: float
    current_value: float
    p_value: Fraction
    reference_lower: float
    reference_upper: float
    by_rejected: bool
    material_breach: bool
    strict_exceedance_count: int
    tie_count: int


@dataclass(frozen=True, slots=True)
class ProbabilityDriftAssessmentV2:
    artifact_id: str
    cluster_ids: tuple[str, ...]
    reference_plan_ref: str
    current_plan_ref: str
    reference_cutoff: datetime
    current_cutoff: datetime
    metrics: tuple[ProbabilityDriftMetricResultV2, ...]


def assess_probability_drift_v2(
    *, artifact_id, feature_names, reference_plan, current_plan, reference_bank, current_bank,
    calibration_diagnostics=False,
) -> ProbabilityDriftAssessmentV2:
    from .implementation_registry import _PairedClusterPlanV36, compute_math_13_benjamini_yekutieli

    _terminal_check_v2(
        type(reference_plan) is type(current_plan) is _PairedClusterPlanV36
        and reference_plan.spec.partition == "METRIC_REFERENCE"
        and current_plan.spec.partition == "METRIC_CURRENT"
        and len(current_plan.spec.ordered_source_cluster_ids) == 200
        and not set(reference_plan.spec.ordered_source_cluster_ids).intersection(current_plan.spec.ordered_source_cluster_ids)
        and reference_plan.spec.replicate_count == current_plan.spec.replicate_count == 1000
        and reference_plan.spec.dependence_acceptance_ref == current_plan.spec.dependence_acceptance_ref
        and reference_plan.spec.method == current_plan.spec.method
        and reference_plan.spec.block_length == current_plan.spec.block_length
        and reference_plan.spec.master_seed == current_plan.spec.master_seed
        and reference_plan.spec.resource_policy_ref == current_plan.spec.resource_policy_ref
        and reference_plan.spec.fit_or_evaluation_cutoff < current_plan.spec.fit_or_evaluation_cutoff,
        "DEPENDENCE_METHOD_UNAVAILABLE", "drift needs disjoint, ordered matched plans and 200 mature clusters",
    )
    names = terminal_probability_drift_targets_v2(feature_names, calibration_diagnostics=calibration_diagnostics)
    for plan, bank in ((reference_plan, reference_bank), (current_plan, current_bank)):
        _terminal_check_v2(
            type(bank) is ProbabilityDriftMetricBankV2
            and bank.plan_id == plan.spec.plan_id and bank.target_names == names
            and type(bank.draws) is tuple and len(bank.draws) == 1000
            and all(type(row) is tuple and len(row) == len(names)
                    and all(type(value) is float and isfinite(value) for value in row)
                    for row in (bank.observed_values, *bank.draws)),
            "DRIFT_METRIC_UNAVAILABLE", "a mandatory drift statistic or replicate is missing",
        )
    ref_columns = tuple(zip(*reference_bank.draws, strict=True))
    current_columns = tuple(zip(*current_bank.draws, strict=True))
    statistics = []
    for name, ref, cur, ref_samples, cur_samples in zip(
        names, reference_bank.observed_values, current_bank.observed_values,
        ref_columns, current_columns, strict=True,
    ):
        difference = Fraction(cur) - Fraction(ref)
        centered = tuple(
            abs(Fraction(cur_value) - Fraction(ref_value) - difference)
            for ref_value, cur_value in zip(ref_samples, cur_samples, strict=True)
        )
        absolute_difference = abs(difference)
        exceeded = sum(value > absolute_difference for value in centered)
        tied = centered.count(absolute_difference)
        ranked_reference = sorted(ref_samples)
        p_value = Fraction(1 + exceeded + tied, 1001)
        lower, upper = ranked_reference[24], ranked_reference[974]
        statistics.append((name, ref, cur, p_value, lower, upper, exceeded, tied))
    rejected = compute_math_13_benjamini_yekutieli(
        tuple(float(row[3]) for row in statistics), q=0.05,
    ).rejected_original_indices
    metrics = tuple(
        ProbabilityDriftMetricResultV2(
            name, ref, cur, p_value, lower, upper, index in rejected,
            index in rejected and (cur < lower or cur > upper), exceeded, tied,
        )
        for index, (name, ref, cur, p_value, lower, upper, exceeded, tied) in enumerate(statistics)
    )
    return ProbabilityDriftAssessmentV2(
        artifact_id, current_plan.spec.ordered_source_cluster_ids,
        reference_plan.spec.plan_id, current_plan.spec.plan_id,
        reference_plan.spec.fit_or_evaluation_cutoff, current_plan.spec.fit_or_evaluation_cutoff, metrics,
    )


@dataclass(frozen=True, slots=True)
class ProbabilityDriftObservationV2:
    window_ref: str
    cluster_ids: tuple[str, ...]
    assessment: ProbabilityDriftAssessmentV2 | None = None
    unavailable_reason: str | None = None
    confirmed_hard_failure: str | None = None

    def __post_init__(self):
        _refs((self.window_ref,), "drift window identity", required=True)
        _refs(self.cluster_ids, "drift maturity cluster identities")
        _terminal_check_v2(
            len(self.cluster_ids) <= 200 and sum(
                value is not None for value in (
                    self.assessment, self.unavailable_reason, self.confirmed_hard_failure,
                )
            ) == 1,
            "DRIFT_EVIDENCE_CONFLICT", "drift window must have one bounded outcome",
        )
        if self.assessment is not None:
            _terminal_check_v2(
                type(self.assessment) is ProbabilityDriftAssessmentV2 and len(self.cluster_ids) == 200
                and self.assessment.cluster_ids == self.cluster_ids and bool(self.assessment.metrics),
                "DRIFT_EVIDENCE_CONFLICT", "statistical drift requires an assessment of 200 mature clusters",
            )
        elif self.confirmed_hard_failure is not None:
            _terminal_check_v2(
                self.confirmed_hard_failure in {
                    "SOURCE", "RIGHTS", "SCHEMA", "ENVIRONMENT", "INTEGRITY", "CALIBRATION", "USE_LIMIT",
                },
                "DRIFT_EVIDENCE_CONFLICT", "unregistered hard drift failure class",
            )
        else:
            _refs((self.unavailable_reason,), "drift unavailable reason", required=True)


def _require_terminal_probability_drift_assessment_v2(assessment):
    from .implementation_registry import compute_math_13_benjamini_yekutieli
    from .probability_model import TVP_01_FEATURES

    names = terminal_probability_drift_targets_v2(TVP_01_FEATURES, calibration_diagnostics=True)
    _terminal_check_v2(
        type(assessment) is ProbabilityDriftAssessmentV2
        and type(assessment.reference_cutoff) is datetime and type(assessment.current_cutoff) is datetime
        and assessment.reference_cutoff.tzinfo is not None and assessment.current_cutoff.tzinfo is not None
        and assessment.reference_cutoff < assessment.current_cutoff
        and assessment.reference_plan_ref != assessment.current_plan_ref
        and type(assessment.metrics) is tuple and len(assessment.metrics) == len(names)
        and all(type(row) is ProbabilityDriftMetricResultV2 and row.name == name
                for row, name in zip(assessment.metrics, names, strict=True)),
        "DRIFT_METRIC_UNAVAILABLE", "assessment lacks the exact preregistered TVP family and cutoff",
    )
    _refs((assessment.artifact_id, assessment.reference_plan_ref, assessment.current_plan_ref),
          "drift artifact and plan identities", required=True)
    for row in assessment.metrics:
        values = (row.reference_value, row.current_value, row.reference_lower, row.reference_upper)
        _terminal_check_v2(
            all(type(value) is float and isfinite(value) for value in values)
            and row.reference_lower <= row.reference_upper
            and type(row.p_value) is Fraction
            and type(row.by_rejected) is bool and type(row.material_breach) is bool
            and type(row.strict_exceedance_count) is int and row.strict_exceedance_count >= 0
            and type(row.tie_count) is int and row.tie_count >= 0
            and row.strict_exceedance_count + row.tie_count <= 1000
            and row.p_value == Fraction(1 + row.strict_exceedance_count + row.tie_count, 1001)
            and (row.reference_value != row.current_value or row.p_value == 1),
            "DRIFT_METRIC_UNAVAILABLE", "drift metric values or centered-bootstrap ties are malformed",
        )
        if (row.name.endswith(("RATE", "COMPOSITION"))
                or row.name in {"BRIER", "RELIABILITY_ECE"}):
            _terminal_check_v2(all(0.0 <= value <= 1.0 for value in values), "DRIFT_METRIC_UNAVAILABLE",
                               "drift rate or bounded score lies outside its declared domain")
        elif row.name.endswith("SECOND_MOMENT") or row.name == "LOG_LOSS":
            _terminal_check_v2(all(value >= 0.0 for value in values), "DRIFT_METRIC_UNAVAILABLE",
                               "drift loss or second moment cannot be negative")
    rejected = set(compute_math_13_benjamini_yekutieli(
        tuple(float(row.p_value) for row in assessment.metrics), q=0.05,
    ).rejected_original_indices)
    for index, row in enumerate(assessment.metrics):
        by_rejected = index in rejected
        outside = row.current_value < row.reference_lower or row.current_value > row.reference_upper
        _terminal_check_v2(row.by_rejected is by_rejected and row.material_breach is (by_rejected and outside),
                           "DRIFT_METRIC_UNAVAILABLE", "drift flags differ from the frozen BY and effect gates")


def probability_drift_review_record_v2(artifact_id, observation, maturity_cutoff):
    """Keep exact score, ordered window, and cutoff in the signed review body."""
    assessment = observation.assessment
    metrics = ()
    plans = ()
    if assessment is not None:
        _require_terminal_probability_drift_assessment_v2(assessment)
        plans = (
            assessment.reference_plan_ref, assessment.current_plan_ref,
            assessment.reference_cutoff, assessment.current_cutoff,
        )
        metrics = tuple(
            (row.name, row.reference_value.hex(), row.current_value.hex(),
             row.p_value.numerator, row.p_value.denominator, row.reference_lower.hex(), row.reference_upper.hex(),
             row.by_rejected, row.material_breach, row.strict_exceedance_count, row.tie_count)
            for row in assessment.metrics
        )
    return (
        artifact_id, observation.window_ref, observation.cluster_ids, maturity_cutoff, plans, metrics,
        observation.unavailable_reason, observation.confirmed_hard_failure,
    )


@dataclass(frozen=True, slots=True)
class ProbabilityDriftStateV2:
    history: tuple[ProbabilityDriftObservationV2, ...] = ()
    quarantined: bool = False
    breach_streak: int = 0
    green_window_refs: tuple[str, ...] = ()
    last_rearm_ref: str | None = None

    def __post_init__(self):
        _terminal_check_v2(
            type(self.history) is tuple and len(self.history) <= 10_000
            and all(type(row) is ProbabilityDriftObservationV2 for row in self.history)
            and type(self.quarantined) is bool and type(self.breach_streak) is int
            and 0 <= self.breach_streak <= 2 and len(self.green_window_refs) <= 2,
            "DRIFT_RESOURCE_BOUND", "drift state exceeds its bounded history or streak",
        )


def advance_probability_drift_v2(state, observation) -> ProbabilityDriftStateV2:
    """Update once per versioned maturity window and keep quarantine latched."""
    _terminal_check_v2(
        type(state) is ProbabilityDriftStateV2 and type(observation) is ProbabilityDriftObservationV2,
        "DRIFT_EVIDENCE_CONFLICT", "typed drift state and observation required",
    )
    cluster_set = set(observation.cluster_ids)
    for prior in state.history:
        if prior.window_ref == observation.window_ref:
            _terminal_check_v2(prior == observation, "DRIFT_EVIDENCE_CONFLICT", "same maturity window has different content")
            return state
    _terminal_check_v2(len(state.history) < 10_000, "DRIFT_RESOURCE_BOUND", "drift history is at capacity")
    _terminal_check_v2(
        not any(cluster_set.intersection(prior.cluster_ids) for prior in state.history),
        "DRIFT_EVIDENCE_CONFLICT", "the maturity window reuses previously consumed dependence clusters",
    )
    quarantined = state.quarantined or observation.confirmed_hard_failure is not None
    breach_streak = 0
    green_refs = ()
    if observation.assessment is not None:
        _require_terminal_probability_drift_assessment_v2(observation.assessment)
        if any(metric.material_breach for metric in observation.assessment.metrics):
            breach_streak = min(2, state.breach_streak + 1)
            quarantined |= breach_streak == 2
        else:
            green_refs = (*state.green_window_refs, observation.window_ref)[-2:]
    return ProbabilityDriftStateV2(
        (*state.history, observation), quarantined, breach_streak, green_refs, state.last_rearm_ref,
    )


MODEL_RISK_CONTROL_IDS_V1 = tuple(
    f"ST12-CLOSURE::ST11-MODEL-RISK::{number:03d}" for number in range(9, 21)
)
NO_TRADE_CONDITION_IDS_V1 = (
    "NEGATIVE_OR_ZERO_EXECUTION_ADJUSTED_LCB",
    "MISSING_OR_STALE_REQUIRED_EVIDENCE",
    "REPLAY_OR_PAPER_LANE_MISSING",
    "LOCK_OR_SCOPE_CONFLICT",
    "UNCERTAINTY_OR_MODEL_RISK_DOMINATES_EDGE",
    "CAPACITY_OR_LIQUIDITY_HARD_VETO",
    "STRONGEST_CLASSICAL_OR_NO_TRADE_DOMINATES",
    "INDEPENDENT_REVIEW_NOT_CLOSED",
)


def _refs(value: object, name: str, *, required: bool = False) -> tuple[str, ...]:
    if (
        not isinstance(value, tuple)
        or any(not isinstance(item, str) or not item for item in value)
        or len(value) != len(set(value))
        or (required and not value)
    ):
        raise ContractValidationError(
            ReasonCode.CONTRACT_OR_TYPE_INVALID,
            f"{name} must be a unique typed reference tuple",
        )
    return value


class ModelRiskControlStateV1(StrEnum):
    PASS_RECEIPTED = "PASS_RECEIPTED"
    BLOCKED_WITH_TYPED_REASON = "BLOCKED_WITH_TYPED_REASON"
    NOT_APPLICABLE_WITH_PROOF = "NOT_APPLICABLE_WITH_PROOF"


@dataclass(frozen=True, slots=True)
class ModelRiskControlEvidenceV1:
    control_id: str
    state: ModelRiskControlStateV1
    evidence_receipt_refs: tuple[str, ...]
    blocker_codes: tuple[ReasonCode, ...]
    limitation_refs: tuple[str, ...]
    current: bool

    def __post_init__(self) -> None:
        if self.control_id not in MODEL_RISK_CONTROL_IDS_V1 or type(self.state) is not ModelRiskControlStateV1:
            raise ContractValidationError(
                ReasonCode.ST12F_EVIDENCE_IDENTITY_INVALID,
                "model-risk control identity or state is not owner-certified",
            )
        _refs(self.evidence_receipt_refs, "evidence_receipt_refs")
        _refs(self.limitation_refs, "limitation_refs")
        if (
            not isinstance(self.blocker_codes, tuple)
            or any(type(code) is not ReasonCode for code in self.blocker_codes)
            or len(self.blocker_codes) != len(set(self.blocker_codes))
            or type(self.current) is not bool
        ):
            raise ContractValidationError(
                ReasonCode.CONTRACT_OR_TYPE_INVALID,
                "model-risk control evidence must be exact and typed",
            )
        if self.state is ModelRiskControlStateV1.PASS_RECEIPTED and (
            not self.evidence_receipt_refs or self.blocker_codes or not self.current
        ):
            raise ContractValidationError(
                ReasonCode.ST12F_MODEL_RISK_VETO,
                "a passing control requires current receipts and zero blockers",
            )
        if self.state is ModelRiskControlStateV1.BLOCKED_WITH_TYPED_REASON and not self.blocker_codes:
            raise ContractValidationError(
                ReasonCode.ST12F_MODEL_RISK_VETO,
                "a blocked control requires a typed reason",
            )
        if self.state is ModelRiskControlStateV1.NOT_APPLICABLE_WITH_PROOF and not self.evidence_receipt_refs:
            raise ContractValidationError(
                ReasonCode.ST12F_MODEL_RISK_VETO,
                "not-applicable control disposition requires proof",
            )

    @classmethod
    def from_canonical_mapping(cls, value: object) -> "ModelRiskControlEvidenceV1":
        if not isinstance(value, Mapping):
            raise ContractValidationError(ReasonCode.SCHEMA_MISMATCH, "control payload must be a mapping")
        payload = dict(value)
        payload["state"] = ModelRiskControlStateV1(payload["state"])
        payload["evidence_receipt_refs"] = tuple(payload["evidence_receipt_refs"])
        payload["blocker_codes"] = tuple(ReasonCode(code) for code in payload["blocker_codes"])
        payload["limitation_refs"] = tuple(payload["limitation_refs"])
        return cls(**payload)


@dataclass(frozen=True, slots=True)
class NoTradeConditionOutcomeV1:
    condition_id: str
    active: bool
    evidence_receipt_refs: tuple[str, ...]
    reason_codes: tuple[ReasonCode, ...]

    def __post_init__(self) -> None:
        if self.condition_id not in NO_TRADE_CONDITION_IDS_V1 or type(self.active) is not bool:
            raise ContractValidationError(
                ReasonCode.ST12F_EVIDENCE_IDENTITY_INVALID,
                "NO_TRADE condition identity or activity is invalid",
            )
        _refs(self.evidence_receipt_refs, "evidence_receipt_refs")
        if (
            not isinstance(self.reason_codes, tuple)
            or any(type(code) is not ReasonCode for code in self.reason_codes)
            or len(self.reason_codes) != len(set(self.reason_codes))
        ):
            raise ContractValidationError(
                ReasonCode.CONTRACT_OR_TYPE_INVALID,
                "NO_TRADE reason codes must be a unique typed tuple",
            )
        if self.active and not self.reason_codes:
            raise ContractValidationError(
                ReasonCode.ST12F_MODEL_RISK_VETO,
                "an active NO_TRADE condition requires a typed reason",
            )

    @classmethod
    def from_canonical_mapping(cls, value: object) -> "NoTradeConditionOutcomeV1":
        if not isinstance(value, Mapping):
            raise ContractValidationError(ReasonCode.SCHEMA_MISMATCH, "condition payload must be a mapping")
        payload = dict(value)
        payload["evidence_receipt_refs"] = tuple(payload["evidence_receipt_refs"])
        payload["reason_codes"] = tuple(ReasonCode(code) for code in payload["reason_codes"])
        return cls(**payload)


@dataclass(frozen=True, slots=True)
class PermanentNoTradeEvidenceComparisonV1:
    comparison_id: str
    input_lock_id: str
    execution_adjusted_lcb: Decimal
    candidate_utility: Decimal
    strongest_classical_utility: Decimal
    no_trade_utility: Decimal
    strongest_comparator: str
    permanent_no_trade_present: bool = True

    def __post_init__(self) -> None:
        for name in ("comparison_id", "input_lock_id", "strongest_comparator"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                raise ContractValidationError(ReasonCode.INCOMPLETE_CONTRACT, f"{name} is required")
        for name in (
            "execution_adjusted_lcb",
            "candidate_utility",
            "strongest_classical_utility",
            "no_trade_utility",
        ):
            object.__setattr__(self, name, exact_decimal(getattr(self, name), field_name=name))
        if type(self.permanent_no_trade_present) is not bool or not self.permanent_no_trade_present:
            raise ContractValidationError(
                ReasonCode.ST12F_MODEL_RISK_VETO,
                "permanent NO_TRADE comparator cannot be removed",
            )
        utilities = {
            "CANDIDATE": self.candidate_utility,
            "STRONGEST_CLASSICAL": self.strongest_classical_utility,
            "NO_TRADE": self.no_trade_utility,
        }
        conservative_priority = {
            "NO_TRADE": 0,
            "STRONGEST_CLASSICAL": 1,
            "CANDIDATE": 2,
        }
        expected = sorted(
            utilities,
            key=lambda key: (-utilities[key], conservative_priority[key]),
        )[0]
        if self.strongest_comparator != expected:
            raise ContractValidationError(
                ReasonCode.ST12F_MODEL_RISK_VETO,
                "strongest comparator is not the deterministic same-basis winner",
            )

    @classmethod
    def from_canonical_mapping(cls, value: object) -> "PermanentNoTradeEvidenceComparisonV1":
        if not isinstance(value, Mapping):
            raise ContractValidationError(ReasonCode.SCHEMA_MISMATCH, "comparison payload must be a mapping")
        return cls(**dict(value))


@dataclass(frozen=True, slots=True)
class ModelRiskLaneEvidenceV1:
    lane: str
    result_receipt_ref: str
    input_lock_id: str
    component_or_template_ref: str
    observed_at: datetime
    valid_until: datetime

    def __post_init__(self) -> None:
        if self.lane not in {"REPLAY", "PAPER"}:
            raise ContractValidationError(
                ReasonCode.ST12F_LANE_SUBSTITUTION_FORBIDDEN,
                "model-risk lane evidence must be exact REPLAY or PAPER",
            )
        for name in (
            "result_receipt_ref",
            "input_lock_id",
            "component_or_template_ref",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                raise ContractValidationError(
                    ReasonCode.ST12F_EVIDENCE_INCOMPLETE,
                    f"{name} is required for model-risk lane evidence",
                )
        observed = parse_utc(self.observed_at, field_name="observed_at")
        valid_until = parse_utc(self.valid_until, field_name="valid_until")
        object.__setattr__(self, "observed_at", observed)
        object.__setattr__(self, "valid_until", valid_until)
        if observed > valid_until:
            raise ContractValidationError(
                ReasonCode.ST12F_EVIDENCE_INCOMPLETE,
                "model-risk lane validity precedes observation",
            )

    @classmethod
    def from_canonical_mapping(cls, value: object) -> "ModelRiskLaneEvidenceV1":
        if not isinstance(value, Mapping) or set(value) != {field.name for field in fields(cls)}:
            raise ContractValidationError(
                ReasonCode.SCHEMA_MISMATCH,
                "model-risk lane evidence fields differ",
            )
        return cls(**dict(value))


@dataclass(frozen=True, slots=True)
class ModelRiskAdjudicationBasisV1:
    expected_component_or_template_ref: str
    evaluated_at: datetime
    required_evidence_valid_until: datetime
    required_evidence_receipt_refs: tuple[str, ...]
    replay_lane: ModelRiskLaneEvidenceV1 | None
    paper_lane: ModelRiskLaneEvidenceV1 | None
    uncertainty_reserve: Decimal
    model_risk_reserve: Decimal
    capacity_hard_veto: bool
    liquidity_hard_veto: bool
    capacity_liquidity_receipt_refs: tuple[str, ...]
    independent_review_state: str
    independent_review_receipt_ref: str

    def __post_init__(self) -> None:
        for name in (
            "expected_component_or_template_ref",
            "independent_review_state",
            "independent_review_receipt_ref",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                raise ContractValidationError(
                    ReasonCode.ST12F_EVIDENCE_INCOMPLETE,
                    f"{name} is required for model-risk adjudication",
                )
        _refs(
            self.required_evidence_receipt_refs,
            "required_evidence_receipt_refs",
            required=True,
        )
        _refs(
            self.capacity_liquidity_receipt_refs,
            "capacity_liquidity_receipt_refs",
            required=True,
        )
        for name, lane in (("replay_lane", self.replay_lane), ("paper_lane", self.paper_lane)):
            if lane is not None and type(lane) is not ModelRiskLaneEvidenceV1:
                raise ContractValidationError(
                    ReasonCode.ST12F_EVIDENCE_INCOMPLETE,
                    f"{name} must be exact typed lane evidence or explicit absence",
                )
        if self.replay_lane is not None and self.replay_lane.lane != "REPLAY":
            raise ContractValidationError(
                ReasonCode.ST12F_LANE_SUBSTITUTION_FORBIDDEN,
                "replay model-risk evidence carries another lane",
            )
        if self.paper_lane is not None and self.paper_lane.lane != "PAPER":
            raise ContractValidationError(
                ReasonCode.ST12F_LANE_SUBSTITUTION_FORBIDDEN,
                "paper model-risk evidence carries another lane",
            )
        evaluated = parse_utc(self.evaluated_at, field_name="evaluated_at")
        valid_until = parse_utc(
            self.required_evidence_valid_until,
            field_name="required_evidence_valid_until",
        )
        object.__setattr__(self, "evaluated_at", evaluated)
        object.__setattr__(self, "required_evidence_valid_until", valid_until)
        for name in ("uncertainty_reserve", "model_risk_reserve"):
            value = exact_decimal(getattr(self, name), field_name=name)
            if value < 0:
                raise ContractValidationError(
                    ReasonCode.ST12F_MODEL_RISK_VETO,
                    f"{name} must be nonnegative",
                )
            object.__setattr__(self, name, value)
        if type(self.capacity_hard_veto) is not bool or type(self.liquidity_hard_veto) is not bool:
            raise ContractValidationError(
                ReasonCode.ST12F_MODEL_RISK_VETO,
                "capacity and liquidity vetoes must be exact booleans",
            )

    @classmethod
    def from_canonical_mapping(cls, value: object) -> "ModelRiskAdjudicationBasisV1":
        if not isinstance(value, Mapping) or set(value) != {field.name for field in fields(cls)}:
            raise ContractValidationError(
                ReasonCode.SCHEMA_MISMATCH,
                "model-risk adjudication basis fields differ",
            )
        payload = dict(value)
        payload["required_evidence_receipt_refs"] = tuple(
            payload["required_evidence_receipt_refs"]
        )
        payload["capacity_liquidity_receipt_refs"] = tuple(
            payload["capacity_liquidity_receipt_refs"]
        )
        for name in ("replay_lane", "paper_lane"):
            if payload[name] is not None:
                payload[name] = ModelRiskLaneEvidenceV1.from_canonical_mapping(
                    payload[name]
                )
        return cls(**payload)


@dataclass(frozen=True, slots=True)
class ModelRiskEvidenceAssessmentV1:
    assessment_id: str
    schema_version: str
    contract_version: str
    input_lock_id: str
    control_evidence: tuple[ModelRiskControlEvidenceV1, ...]
    no_trade_condition_outcomes: tuple[NoTradeConditionOutcomeV1, ...]
    permanent_no_trade_comparison: PermanentNoTradeEvidenceComparisonV1
    adjudication_basis: ModelRiskAdjudicationBasisV1
    blocker_codes: tuple[ReasonCode, ...]
    limitations: tuple[str, ...]
    receipt_refs: tuple[str, ...]
    permanent_no_trade_wins: bool
    champion_challenger_evidence_only: bool
    automatic_promotion_allowed: bool
    terminal_state: str

    def __post_init__(self) -> None:
        if self.schema_version != "QTT_ST12F_MODEL_RISK_ASSESSMENT_V1_4" or self.contract_version != "1.4":
            raise ContractValidationError(ReasonCode.SCHEMA_MISMATCH, "model-risk schema differs")
        if tuple(row.control_id for row in self.control_evidence) != MODEL_RISK_CONTROL_IDS_V1:
            raise ContractValidationError(
                ReasonCode.ST12F_EVIDENCE_IDENTITY_INVALID,
                "model-risk assessment must carry exactly 12 ordered controls",
            )
        if tuple(row.condition_id for row in self.no_trade_condition_outcomes) != NO_TRADE_CONDITION_IDS_V1:
            raise ContractValidationError(
                ReasonCode.ST12F_EVIDENCE_IDENTITY_INVALID,
                "model-risk assessment must carry exactly eight ordered conditions",
            )
        if type(self.permanent_no_trade_comparison) is not PermanentNoTradeEvidenceComparisonV1 or self.permanent_no_trade_comparison.input_lock_id != self.input_lock_id:
            raise ContractValidationError(ReasonCode.ST12F_INPUT_LOCK_MISMATCH, "comparison lock differs")
        if type(self.adjudication_basis) is not ModelRiskAdjudicationBasisV1:
            raise ContractValidationError(
                ReasonCode.ST12F_EVIDENCE_INCOMPLETE,
                "model-risk assessment lacks its typed adjudication basis",
            )
        _refs(self.limitations, "limitations")
        _refs(self.receipt_refs, "receipt_refs")
        if (
            not isinstance(self.blocker_codes, tuple)
            or any(type(code) is not ReasonCode for code in self.blocker_codes)
            or len(self.blocker_codes) != len(set(self.blocker_codes))
            or type(self.permanent_no_trade_wins) is not bool
            or type(self.champion_challenger_evidence_only) is not bool
            or type(self.automatic_promotion_allowed) is not bool
            or not self.champion_challenger_evidence_only
            or self.automatic_promotion_allowed
        ):
            raise ContractValidationError(
                ReasonCode.ST12F_MODEL_RISK_VETO,
                "assessment may create evidence but never promotion authority",
            )
        active = any(row.active for row in self.no_trade_condition_outcomes)
        non_review_veto = any(
            row.active and row.condition_id != "INDEPENDENT_REVIEW_NOT_CLOSED"
            for row in self.no_trade_condition_outcomes
        )
        review_pending = next(
            row.active
            for row in self.no_trade_condition_outcomes
            if row.condition_id == "INDEPENDENT_REVIEW_NOT_CLOSED"
        )
        if self.permanent_no_trade_wins != active or (
            non_review_veto and self.terminal_state != "NO_TRADE"
        ):
            raise ContractValidationError(
                ReasonCode.ST12F_MODEL_RISK_VETO,
                "NO_TRADE terminal result must preserve every active veto",
            )
        if not non_review_veto and review_pending and self.terminal_state != "READY_FOR_INDEPENDENT_REVIEW":
            raise ContractValidationError(
                ReasonCode.ST12F_INDEPENDENT_REVIEW_REQUIRED,
                "veto-free evidence remains pending independent review",
            )
        if not active and self.terminal_state != "CLOSED_INDEPENDENTLY_VALIDATED":
            raise ContractValidationError(
                ReasonCode.ST12F_INDEPENDENT_REVIEW_REQUIRED,
                "review-closed model-risk evidence requires its closed terminal state",
            )

    @classmethod
    def from_canonical_mapping(cls, value: object) -> "ModelRiskEvidenceAssessmentV1":
        if not isinstance(value, Mapping) or set(value) != {field.name for field in fields(cls)}:
            raise ContractValidationError(ReasonCode.SCHEMA_MISMATCH, "assessment payload fields differ")
        payload = dict(value)
        payload["control_evidence"] = tuple(
            ModelRiskControlEvidenceV1.from_canonical_mapping(row)
            for row in payload["control_evidence"]
        )
        payload["no_trade_condition_outcomes"] = tuple(
            NoTradeConditionOutcomeV1.from_canonical_mapping(row)
            for row in payload["no_trade_condition_outcomes"]
        )
        payload["permanent_no_trade_comparison"] = PermanentNoTradeEvidenceComparisonV1.from_canonical_mapping(
            payload["permanent_no_trade_comparison"]
        )
        payload["adjudication_basis"] = ModelRiskAdjudicationBasisV1.from_canonical_mapping(
            payload["adjudication_basis"]
        )
        payload["blocker_codes"] = tuple(ReasonCode(code) for code in payload["blocker_codes"])
        payload["limitations"] = tuple(payload["limitations"])
        payload["receipt_refs"] = tuple(payload["receipt_refs"])
        return cls(**payload)

    def canonical_json(self) -> str:
        return deterministic_json(self)

    def assert_independent_review_join(
        self,
        *,
        assessment_receipt_ref: str,
        parent_ready_bundle_ref: str,
        reviewed_parent_bundle_ref: str,
        candidate_bundle_version: str,
        reviewed_candidate_bundle_version: str,
        review_receipt_ref: str,
        reviewer_authority_receipt_ref: str,
        input_lock_id: str,
        component_or_template_ref: str,
        source_epoch_refs: tuple[str, ...],
        reviewed_source_epoch_refs: tuple[str, ...],
        effective_cutoff: datetime,
        recorded_cutoff: datetime,
        review_recorded_at: datetime,
    ) -> None:
        effective = parse_utc(effective_cutoff, field_name="effective_cutoff")
        recorded = parse_utc(recorded_cutoff, field_name="recorded_cutoff")
        review_recorded = parse_utc(
            review_recorded_at,
            field_name="review_recorded_at",
        )
        expected_assessment_ref = (
            f"ST12F-RECEIPT::{self.assessment_id}::MODEL_RISK_ASSESSMENT"
        )
        required_receipts = {
            parent_ready_bundle_ref,
            review_receipt_ref,
            reviewer_authority_receipt_ref,
        }
        non_review_conditions = tuple(
            row
            for row in self.no_trade_condition_outcomes
            if row.condition_id != "INDEPENDENT_REVIEW_NOT_CLOSED"
        )
        if (
            assessment_receipt_ref != expected_assessment_ref
            or parent_ready_bundle_ref != reviewed_parent_bundle_ref
            or candidate_bundle_version != reviewed_candidate_bundle_version
            or self.input_lock_id != input_lock_id
            or self.adjudication_basis.expected_component_or_template_ref
            != component_or_template_ref
            or self.adjudication_basis.independent_review_receipt_ref
            != review_receipt_ref
            or self.adjudication_basis.independent_review_state
            != "CLOSED_INDEPENDENTLY_VALIDATED"
            or source_epoch_refs != reviewed_source_epoch_refs
            or not required_receipts <= set(self.receipt_refs)
            or effective != recorded
            or review_recorded > recorded
            or not self.adjudication_basis.evaluated_at
            <= effective
            <= self.adjudication_basis.required_evidence_valid_until
            or len(non_review_conditions) != 7
            or any(row.active for row in non_review_conditions)
        ):
            raise ContractValidationError(
                ReasonCode.ST12F_MODEL_RISK_VETO,
                "model-risk review closure differs from the exact assessment, parent, candidate, review, authority, lock, epoch, or cutoff join",
            )


class ModelRiskEvidenceAdjudicatorV1:
    def adjudicate(
        self,
        *,
        assessment_id: str,
        input_lock_id: str,
        controls: tuple[ModelRiskControlEvidenceV1, ...],
        conditions: tuple[NoTradeConditionOutcomeV1, ...],
        comparison: PermanentNoTradeEvidenceComparisonV1,
        adjudication_basis: ModelRiskAdjudicationBasisV1,
        limitations: tuple[str, ...],
        receipt_refs: tuple[str, ...],
    ) -> ModelRiskEvidenceAssessmentV1:
        if tuple(row.control_id for row in controls) != MODEL_RISK_CONTROL_IDS_V1 or tuple(row.condition_id for row in conditions) != NO_TRADE_CONDITION_IDS_V1:
            raise ContractValidationError(
                ReasonCode.ST12F_EVIDENCE_INCOMPLETE,
                "adjudication requires exact 12-control and eight-condition inputs",
            )
        if (
            type(comparison) is not PermanentNoTradeEvidenceComparisonV1
            or type(adjudication_basis) is not ModelRiskAdjudicationBasisV1
            or comparison.input_lock_id != input_lock_id
        ):
            raise ContractValidationError(
                ReasonCode.ST12F_INPUT_LOCK_MISMATCH,
                "model-risk comparison and adjudication basis must share one exact lock",
            )
        mutable = {row.condition_id: row for row in conditions}

        def activate(
            condition_id: str,
            derived: bool,
            *,
            evidence_refs: tuple[str, ...],
            reason_code: ReasonCode,
        ) -> None:
            prior = mutable[condition_id]
            active = prior.active or derived
            mutable[condition_id] = NoTradeConditionOutcomeV1(
                condition_id=condition_id,
                active=active,
                evidence_receipt_refs=tuple(
                    dict.fromkeys((*prior.evidence_receipt_refs, *evidence_refs))
                ),
                reason_codes=(
                    tuple(dict.fromkeys((*prior.reason_codes, reason_code)))
                    if derived
                    else prior.reason_codes
                ),
            )

        lane_rows = tuple(
            row
            for row in (adjudication_basis.replay_lane, adjudication_basis.paper_lane)
            if row is not None
        )
        lane_refs = tuple(row.result_receipt_ref for row in lane_rows)
        missing_or_stale = (
            adjudication_basis.evaluated_at
            > adjudication_basis.required_evidence_valid_until
            or any(
                not row.observed_at
                <= adjudication_basis.evaluated_at
                <= row.valid_until
                for row in lane_rows
            )
            or any(
                row.state is ModelRiskControlStateV1.BLOCKED_WITH_TYPED_REASON
                or not row.current
                for row in controls
            )
        )
        lanes_missing = (
            adjudication_basis.replay_lane is None
            or adjudication_basis.paper_lane is None
        )
        lock_or_scope_conflict = any(
            row.input_lock_id != input_lock_id
            or row.component_or_template_ref
            != adjudication_basis.expected_component_or_template_ref
            for row in lane_rows
        )
        reserve_dominates = (
            adjudication_basis.uncertainty_reserve
            + adjudication_basis.model_risk_reserve
            >= comparison.candidate_utility
        )
        capacity_or_liquidity_veto = (
            adjudication_basis.capacity_hard_veto
            or adjudication_basis.liquidity_hard_veto
        )
        comparator_dominates = comparison.candidate_utility <= max(
            comparison.strongest_classical_utility,
            comparison.no_trade_utility,
        )
        review_not_closed = (
            adjudication_basis.independent_review_state
            != "CLOSED_INDEPENDENTLY_VALIDATED"
        )

        activate(
            "NEGATIVE_OR_ZERO_EXECUTION_ADJUSTED_LCB",
            comparison.execution_adjusted_lcb <= 0,
            evidence_refs=(comparison.comparison_id,),
            reason_code=ReasonCode.ST12F_MODEL_RISK_VETO,
        )
        activate(
            "MISSING_OR_STALE_REQUIRED_EVIDENCE",
            missing_or_stale,
            evidence_refs=adjudication_basis.required_evidence_receipt_refs,
            reason_code=ReasonCode.STALE_CONTEXT,
        )
        activate(
            "REPLAY_OR_PAPER_LANE_MISSING",
            lanes_missing,
            evidence_refs=lane_refs,
            reason_code=ReasonCode.ST12F_EVIDENCE_INCOMPLETE,
        )
        activate(
            "LOCK_OR_SCOPE_CONFLICT",
            lock_or_scope_conflict,
            evidence_refs=lane_refs,
            reason_code=ReasonCode.ST12F_INPUT_LOCK_MISMATCH,
        )
        activate(
            "UNCERTAINTY_OR_MODEL_RISK_DOMINATES_EDGE",
            reserve_dominates,
            evidence_refs=adjudication_basis.required_evidence_receipt_refs,
            reason_code=ReasonCode.ST12F_MODEL_RISK_VETO,
        )
        activate(
            "CAPACITY_OR_LIQUIDITY_HARD_VETO",
            capacity_or_liquidity_veto,
            evidence_refs=adjudication_basis.capacity_liquidity_receipt_refs,
            reason_code=ReasonCode.ST12F_MODEL_RISK_VETO,
        )
        activate(
            "STRONGEST_CLASSICAL_OR_NO_TRADE_DOMINATES",
            comparator_dominates,
            evidence_refs=(comparison.comparison_id,),
            reason_code=ReasonCode.ST12F_MODEL_RISK_VETO,
        )
        activate(
            "INDEPENDENT_REVIEW_NOT_CLOSED",
            review_not_closed,
            evidence_refs=(adjudication_basis.independent_review_receipt_ref,),
            reason_code=ReasonCode.ST12F_INDEPENDENT_REVIEW_REQUIRED,
        )
        active_conditions = tuple(mutable[row_id] for row_id in NO_TRADE_CONDITION_IDS_V1)
        blockers = tuple(
            dict.fromkeys(
                code
                for condition in active_conditions
                for code in condition.reason_codes
                if condition.active
            )
        )
        no_trade = any(row.active for row in active_conditions)
        non_review_veto = any(
            row.active and row.condition_id != "INDEPENDENT_REVIEW_NOT_CLOSED"
            for row in active_conditions
        )
        terminal_state = (
            "NO_TRADE"
            if non_review_veto
            else "READY_FOR_INDEPENDENT_REVIEW"
            if review_not_closed
            else "CLOSED_INDEPENDENTLY_VALIDATED"
        )
        return ModelRiskEvidenceAssessmentV1(
            assessment_id=assessment_id,
            schema_version="QTT_ST12F_MODEL_RISK_ASSESSMENT_V1_4",
            contract_version="1.4",
            input_lock_id=input_lock_id,
            control_evidence=controls,
            no_trade_condition_outcomes=active_conditions,
            permanent_no_trade_comparison=comparison,
            adjudication_basis=adjudication_basis,
            blocker_codes=blockers,
            limitations=limitations,
            receipt_refs=receipt_refs,
            permanent_no_trade_wins=no_trade,
            champion_challenger_evidence_only=True,
            automatic_promotion_allowed=False,
            terminal_state=terminal_state,
        )


if len(MODEL_RISK_CONTROL_IDS_V1) != 12 or len(NO_TRADE_CONDITION_IDS_V1) != 8:
    raise ContractValidationError(
        ReasonCode.SCHEMA_MISMATCH,
        "model-risk and permanent NO_TRADE denominators differ",
    )
