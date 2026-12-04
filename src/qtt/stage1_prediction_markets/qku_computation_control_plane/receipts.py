"""Typed append-only receipt, event, and value-lineage contracts for Tranche C."""

from __future__ import annotations

import copy
import base64
import re
from dataclasses import dataclass, fields as dataclass_fields
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
import json
from types import MappingProxyType
from typing import Mapping

from .context import (
    _native_ident, _native_obj, _native_reference_reason, _native_require,
    _native_utc_receipt_pair, _public_counter_v1, _public_nanoseconds_v1,
    _public_refs_v1, _public_scalar_tree_v1, exact_decimal, parse_utc,
)
from .errors import (
    ComputationControlPlaneError, ContractValidationError, PersistenceContractError,
    PointInTimeError, ReasonCode, SerializationSafetyError,
)
from .economic_math import KalshiQuadraticTakerBuyYesFillV1, _kalshi_bounded_fraction
from .models import (
    ComputationExecutionReceiptV1,
    ModeSnapshotCandidateProposalResultV1,
    NO_EFFECTS_V1,
    NoEffectFlagsV1,
    SnapshotCandidateStateV1,
    ST12HStep12FinalHandoffV1,
    ST12HValidationCurrentizationOperationsPublicationReportV1,
    TypedValueKindV1,
    TypedValueRecordV1,
    TypedValueV1,
)
from .serialization import _native_strict_json, deterministic_json, safe_json_loads
from .source_rights import PublicDocumentSourceProfileV1, reject_secret_material
from .point_in_time import (
    compose_exact_pit_v3,
    PITAnchorStateV1,
    PITAvailabilityStateV2,
    PITContinuityStateV3,
    PITDataContractErrorV1,
    PITDepthClassV2,
    PITEventDispositionV1,
    PITEventKindV2,
    PITIntegrityStateV1,
    PITReasonCodeV1,
    PITTransportStateV1,
)
from .stage1_launch_graph import Stage1VenueProfileIdV1


def _required(value: object, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ContractValidationError(ReasonCode.INCOMPLETE_CONTRACT, f"{name} is required")


def _identifier_tuple(value: object, name: str, *, allow_empty: bool = True) -> None:
    if not isinstance(value, tuple) or any(not isinstance(item, str) or not item for item in value):
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, f"{name} must be a string tuple")
    if not allow_empty and not value:
        raise ContractValidationError(ReasonCode.INCOMPLETE_CONTRACT, f"{name} must not be empty")
    if len(value) != len(set(value)):
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, f"{name} must be unique")


def _time(value: datetime | str, name: str) -> datetime:
    return parse_utc(value, field_name=name)


def _canonical_decimal_text(value: str, name: str) -> None:
    _required(value, name)
    if str(exact_decimal(value, field_name=name)) != value:
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, f"{name} must be canonical Decimal text")


def _require_declared_scale(value: str, scale: int, name: str) -> None:
    if isinstance(scale, bool) or not isinstance(scale, int) or scale < 0:
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "scale must be nonnegative integer")
    if exact_decimal(value, field_name=name).as_tuple().exponent != -scale:
        raise ContractValidationError(
            ReasonCode.INVALID_CONTRACT,
            f"{name} precision does not match its declared scale",
        )


class EconomicRecordTypeV1(StrEnum):
    DURABLE_COMPUTATION_RECEIPT = "DURABLE_COMPUTATION_RECEIPT"
    ECONOMIC_EVENT = "ECONOMIC_EVENT"
    JOURNAL_TRANSACTION = "JOURNAL_TRANSACTION"
    JOURNAL_POSTING = "JOURNAL_POSTING"
    STATE_TRANSITION = "STATE_TRANSITION"
    IDEMPOTENCY_CLAIM = "IDEMPOTENCY_CLAIM"
    OUTBOX_INTENT = "OUTBOX_INTENT"
    REVERSAL = "REVERSAL"
    RECONCILIATION_BREAK = "RECONCILIATION_BREAK"
    ORDER_INTENT = "ORDER_INTENT"
    EXECUTION_CUSTODY = "EXECUTION_CUSTODY"
    MODE_SNAPSHOT_CONTROL = "MODE_SNAPSHOT_CONTROL"
    ST12F_EVIDENCE_CONTROL = "ST12F_EVIDENCE_CONTROL"
    LP03_EVIDENCE_CONTROL_V1 = "LP03_EVIDENCE_CONTROL_V1"
    PIT_COMMIT_INTENT = "PIT_COMMIT_INTENT"
    PIT_COMMIT_COMPLETION = "PIT_COMMIT_COMPLETION"
    PIT_AVAILABILITY = "PIT_AVAILABILITY"
    PIT_CANONICAL_EVENT = "PIT_CANONICAL_EVENT"
    PIT_CAPTURE_AND_GAP = "PIT_CAPTURE_AND_GAP"
    PIT_CHECKPOINT = "PIT_CHECKPOINT"
    PRIVATE_OBSERVATION_CLOCK = "PRIVATE_OBSERVATION_CLOCK"
    PRIVATE_EVIDENCE_WITNESS = "PRIVATE_EVIDENCE_WITNESS"
    SOURCE_USE_CONTROL = "SOURCE_USE_CONTROL"
    SOURCE_USE_ATTRIBUTED_ACTION = "SOURCE_USE_ATTRIBUTED_ACTION"
    PUBLIC_SOURCE_USE_CONTROL = "PUBLIC_SOURCE_USE_CONTROL"
    PUBLIC_NATIVE_CAPTURE = "PUBLIC_NATIVE_CAPTURE"
    PUBLIC_NATIVE_PUBLICATION = "PUBLIC_NATIVE_PUBLICATION"
    LP08_RESEARCH_CONTROL_V1 = "LP08_RESEARCH_CONTROL_V1"


class LP08ResearchRecordKindV1(StrEnum):
    STORE_ENROLLMENT = "STORE_ENROLLMENT"
    WORKFLOW_RESERVATION = "WORKFLOW_RESERVATION"
    ORIGIN_OBSERVED = "ORIGIN_OBSERVED"
    OP05_RESULT = "OP05_RESULT"
    INDEPENDENT_CHALLENGE = "INDEPENDENT_CHALLENGE"
    WORKFLOW_TERMINAL = "WORKFLOW_TERMINAL"
    RECEIVER_ACCEPTANCE = "RECEIVER_ACCEPTANCE"
    ARCHIVE_ORIGINAL = "ARCHIVE_ORIGINAL"
    SCAN_TERMINAL = "SCAN_TERMINAL"
    LP06_NO_TRADE_KERNEL_ORIGINAL = "LP06_NO_TRADE_KERNEL_ORIGINAL"
    PRIOR_METHOD_VALIDATION = "PRIOR_METHOD_VALIDATION"
    TREASURY_DOCUMENT_NUMBER = "TREASURY_DOCUMENT_NUMBER"
    TREASURY_DOCUMENT_REVIEW = "TREASURY_DOCUMENT_REVIEW"
    TREASURY_MODEL_DISPATCH = "TREASURY_MODEL_DISPATCH"
    TREASURY_MODEL_TERMINAL = "TREASURY_MODEL_TERMINAL"


@dataclass(frozen=True, slots=True)
class LP08ResearchControlReceiptRecordV1:
    """Signed research-only member carried by the existing receipt spine."""

    record_id: str
    kind: LP08ResearchRecordKindV1
    issuer_principal: str
    enrollment_ref: str
    observed_utc_ns: int
    expires_utc_ns: int
    body_json: str
    signature_hex: str

    def __post_init__(self) -> None:
        from .idempotency import validate_canonical_request_json_v1

        _native_require(type(self.kind) is LP08ResearchRecordKindV1,
                        "LP08_RESEARCH_RECEIPT_KIND")
        for identity in (self.record_id, self.issuer_principal, self.enrollment_ref):
            _native_ident(identity)
        _native_require(self.record_id.startswith("LP08_RESEARCH::" + self.kind.value + "::"),
                        "LP08_RESEARCH_RECEIPT_IDENTITY")
        _public_nanoseconds_v1(self.observed_utc_ns)
        _public_nanoseconds_v1(self.expires_utc_ns)
        _native_require(self.observed_utc_ns < self.expires_utc_ns,
                        "LP08_RESEARCH_RECEIPT_INTERVAL")
        _native_require(type(self.body_json) is str and len(self.body_json.encode("utf-8")) <= 65536,
                        "LP08_RESEARCH_RECEIPT_BODY_BOUND")
        validate_canonical_request_json_v1(self.body_json)
        _native_require(type(self.signature_hex) is str and len(self.signature_hex) == 128
                        and all(character in "0123456789abcdef" for character in self.signature_hex),
                        "LP08_RESEARCH_RECEIPT_SIGNATURE")


class ModeSnapshotControlClassV1(StrEnum):
    MODE_SNAPSHOT_EVALUATION = "MODE_SNAPSHOT_EVALUATION"
    SNAPSHOT_CANDIDATE_BUILD = "SNAPSHOT_CANDIDATE_BUILD"
    SNAPSHOT_CANDIDATE_VALIDATION = "SNAPSHOT_CANDIDATE_VALIDATION"
    SNAPSHOT_PINNING = "SNAPSHOT_PINNING"
    SNAPSHOT_ROLLBACK_PROPOSAL = "SNAPSHOT_ROLLBACK_PROPOSAL"
    SNAPSHOT_STALE_OR_RETIREMENT = "SNAPSHOT_STALE_OR_RETIREMENT"
    LATENCY_MEASUREMENT = "LATENCY_MEASUREMENT"


@dataclass(frozen=True, slots=True)
class LP03EvidenceControlReceiptRecordV1:
    """Typed append-only payload, never a store/access or execution capability."""

    record_id: str
    record: object

    def __post_init__(self) -> None:
        from .models import (EvidenceScenarioPlanV1, EvidenceAssemblyGrantRecordV1, EvidenceAssemblyStateRecordV1,
                             EvidenceInputAssemblyRecordV1, EvidenceExperimentRecordV1, EvidenceClaimRecordV1,
                             EvidenceAttemptGrantRecordV1, EvidenceAttemptStateRecordV1,
                             EvidenceDependencyExecutionRecordV1, EvidenceRecordedDrGroupMeasurementRecordV1,
                             EvidenceRecordedDrUncertaintyRecordV1, EvidenceHeldOutFoldScoreRecordV1, EvidenceHeldOutCpcvPathScoreRecordV1, EvidenceEventSegmentRecordV1, EvidenceValueProjectionRecordV1, EvidenceAnalyticBinary64ConversionRecordV1, EvidencePublicationRecordV1,
                             EvidenceLaneRegistrationRecordV1, EvidencePipelineConformanceV1, EvidenceIndependentReviewRecordV1,
                             EvidenceDeliveryRecordV1, EvidenceReceiverAckRecordV1, EvidenceRevocationRecordV1)

        _native_ident(self.record_id)
        _native_require(type(self.record) in (EvidenceScenarioPlanV1, EvidenceAssemblyGrantRecordV1,
                                              EvidenceAssemblyStateRecordV1, EvidenceInputAssemblyRecordV1,
                                              EvidenceExperimentRecordV1, EvidenceClaimRecordV1,
                                              EvidenceAttemptGrantRecordV1, EvidenceAttemptStateRecordV1,
                                              EvidenceDependencyExecutionRecordV1, EvidenceRecordedDrGroupMeasurementRecordV1,
                             EvidenceRecordedDrUncertaintyRecordV1, EvidenceHeldOutFoldScoreRecordV1, EvidenceHeldOutCpcvPathScoreRecordV1, EvidenceEventSegmentRecordV1, EvidenceValueProjectionRecordV1, EvidenceAnalyticBinary64ConversionRecordV1,
                                              EvidencePublicationRecordV1, EvidenceLaneRegistrationRecordV1,
                                              EvidencePipelineConformanceV1, EvidenceIndependentReviewRecordV1,
                                              EvidenceDeliveryRecordV1, EvidenceReceiverAckRecordV1, EvidenceRevocationRecordV1), "LP03_CONTROL_RECORD_TYPE")
        _native_require(self.record_id == self.record.record_id, "LP03_CONTROL_RECORD_ID")
        type(self.record).__post_init__(self.record)

    @classmethod
    def from_canonical_mapping(cls, value: object) -> "LP03EvidenceControlReceiptRecordV1":
        from .models import _evidence_control_record_from_mapping_v1

        data = _native_obj(value, ("record_id", "record"))
        return cls(record_id=data["record_id"], record=_evidence_control_record_from_mapping_v1(data["record"]))


class ST12FReceiptClassV1(StrEnum):
    COHORT_COMPILATION = "COHORT_COMPILATION"
    INPUT_LOCK = "INPUT_LOCK"
    REPLAY_REGISTRATION = "REPLAY_REGISTRATION"
    PAPER_REGISTRATION = "PAPER_REGISTRATION"
    DIVERGENCE_ASSESSMENT = "DIVERGENCE_ASSESSMENT"
    MODEL_RISK_ASSESSMENT = "MODEL_RISK_ASSESSMENT"
    QUANTUM_TRACE_VALIDATION = "QUANTUM_TRACE_VALIDATION"
    LLM_ANNOTATION_VALIDATION = "LLM_ANNOTATION_VALIDATION"
    EVIDENCE_BUNDLE_VERSION = "EVIDENCE_BUNDLE_VERSION"
    INDEPENDENT_REVIEW_VERSION = "INDEPENDENT_REVIEW_VERSION"
    D_EVIDENCE_REFERENCE = "D_EVIDENCE_REFERENCE"
    G_HANDOFF_REFERENCE = "G_HANDOFF_REFERENCE"


ST12F_RECEIPT_CONTRACT_ALLOWLIST: Mapping[
    ST12FReceiptClassV1, tuple[str, str]
] = MappingProxyType(
    {
        ST12FReceiptClassV1.COHORT_COMPILATION: (
            "cohort_compiler",
            "ReplayPaperCohortCompilationRecordV1",
        ),
        ST12FReceiptClassV1.INPUT_LOCK: (
            "input_lock",
            "ImmutableReplayPaperInputLockV1",
        ),
        ST12FReceiptClassV1.REPLAY_REGISTRATION: (
            "evidence",
            "ReplayResultContractV1",
        ),
        ST12FReceiptClassV1.PAPER_REGISTRATION: (
            "evidence",
            "PaperResultContractV1",
        ),
        ST12FReceiptClassV1.DIVERGENCE_ASSESSMENT: (
            "evidence",
            "DivergenceAssessmentV1",
        ),
        ST12FReceiptClassV1.MODEL_RISK_ASSESSMENT: (
            "model_risk",
            "ModelRiskEvidenceAssessmentV1",
        ),
        ST12FReceiptClassV1.QUANTUM_TRACE_VALIDATION: (
            "quantum_benchmark",
            "QuantumTraceValidationReceiptV1",
        ),
        ST12FReceiptClassV1.LLM_ANNOTATION_VALIDATION: (
            "llm_gateway",
            "DeterministicEvidenceAnnotationContractV1",
        ),
        ST12FReceiptClassV1.EVIDENCE_BUNDLE_VERSION: (
            "evidence",
            "ComputationEvidenceBundleV1",
        ),
        ST12FReceiptClassV1.INDEPENDENT_REVIEW_VERSION: (
            "evidence",
            "IndependentReviewRecordV1",
        ),
        ST12FReceiptClassV1.D_EVIDENCE_REFERENCE: (
            "models",
            "ST12FEvidenceReferenceV1",
        ),
        ST12FReceiptClassV1.G_HANDOFF_REFERENCE: (
            "evidence",
            "FToGHandoffReferencesV1",
        ),
    }
)


@dataclass(frozen=True, slots=True)
class ST12FEvidenceControlReceiptRecordV1:
    control_receipt_id: str
    receipt_class: ST12FReceiptClassV1
    operation_id: str
    request_id: str
    idempotency_key: str
    contract_type: str
    contract_id: str
    contract_version: str
    input_lock_id_or_explicit_absence: str
    parent_version_ref_or_explicit_absence: str
    canonical_contract_json: str
    source_record_refs: tuple[str, ...]
    parameter_value_refs: tuple[str, ...]
    source_epoch_refs: tuple[str, ...]
    typed_reason_codes: tuple[ReasonCode, ...]
    terminal_state: str
    fixture_only_not_evidence: bool
    no_effect_flags: NoEffectFlagsV1 = NO_EFFECTS_V1

    def __post_init__(self) -> None:
        for name in (
            "control_receipt_id",
            "operation_id",
            "request_id",
            "idempotency_key",
            "contract_type",
            "contract_id",
            "contract_version",
            "input_lock_id_or_explicit_absence",
            "parent_version_ref_or_explicit_absence",
            "canonical_contract_json",
            "terminal_state",
        ):
            _required(getattr(self, name), name)
        if type(self.receipt_class) is not ST12FReceiptClassV1:
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "ST12-F receipt_class must be the exact allowlisted enum",
            )
        expected_module, expected_type = ST12F_RECEIPT_CONTRACT_ALLOWLIST[
            self.receipt_class
        ]
        if self.contract_type != expected_type:
            raise ContractValidationError(
                ReasonCode.SCHEMA_MISMATCH,
                "ST12-F receipt class and canonical contract type differ",
            )
        for name in (
            "source_record_refs",
            "parameter_value_refs",
            "source_epoch_refs",
        ):
            _identifier_tuple(getattr(self, name), name)
        if (
            not isinstance(self.typed_reason_codes, tuple)
            or any(type(code) is not ReasonCode for code in self.typed_reason_codes)
            or len(self.typed_reason_codes) != len(set(self.typed_reason_codes))
        ):
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "typed_reason_codes must be a unique ReasonCode tuple",
            )
        if type(self.fixture_only_not_evidence) is not bool:
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "fixture_only_not_evidence must be an exact boolean",
            )
        if type(self.no_effect_flags) is not NoEffectFlagsV1:
            raise ContractValidationError(
                ReasonCode.RUNTIME_EFFECT_FORBIDDEN,
                "ST12-F receipts require the shared no-effect custody type",
            )
        payload = safe_json_loads(self.canonical_contract_json)
        if not isinstance(payload, dict) or deterministic_json(payload) != self.canonical_contract_json:
            raise ContractValidationError(
                ReasonCode.SERIALIZATION_UNSAFE,
                "canonical_contract_json must be exact deterministic object text",
            )
        if not expected_module or not expected_type:
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "ST12-F receipt allowlist entry is incomplete",
            )

    def reconstruct(self, expected_type: type[object]) -> object:
        expected_module, expected_name = ST12F_RECEIPT_CONTRACT_ALLOWLIST[
            self.receipt_class
        ]
        if (
            expected_type.__name__ != expected_name
            or expected_type.__module__.rsplit(".", 1)[-1] != expected_module
            or self.contract_type != expected_name
        ):
            raise ContractValidationError(
                ReasonCode.SCHEMA_MISMATCH,
                "receipt reconstruction type is not the exact allowlisted class",
            )
        constructor = getattr(expected_type, "from_canonical_mapping", None)
        if not callable(constructor):
            raise ContractValidationError(
                ReasonCode.SCHEMA_MISMATCH,
                "allowlisted contract lacks canonical reconstruction authority",
            )
        payload = safe_json_loads(self.canonical_contract_json)
        value = constructor(payload)
        if type(value) is not expected_type or deterministic_json(value) != self.canonical_contract_json:
            raise ContractValidationError(
                ReasonCode.SCHEMA_MISMATCH,
                "canonical contract reconstruction did not round-trip exactly",
            )
        self._validate_metadata(value)
        return value

    def _validate_metadata(self, value: object) -> None:
        """Bind receipt metadata to the reconstructed immutable contract."""

        identifier_fields = {
            ST12FReceiptClassV1.COHORT_COMPILATION: "compilation_id",
            ST12FReceiptClassV1.INPUT_LOCK: "input_lock_id",
            ST12FReceiptClassV1.REPLAY_REGISTRATION: "result_id",
            ST12FReceiptClassV1.PAPER_REGISTRATION: "result_id",
            ST12FReceiptClassV1.DIVERGENCE_ASSESSMENT: "assessment_id",
            ST12FReceiptClassV1.MODEL_RISK_ASSESSMENT: "assessment_id",
            ST12FReceiptClassV1.QUANTUM_TRACE_VALIDATION: "receipt_id",
            ST12FReceiptClassV1.LLM_ANNOTATION_VALIDATION: "annotation_id",
            ST12FReceiptClassV1.EVIDENCE_BUNDLE_VERSION: "evidence_bundle_version",
            ST12FReceiptClassV1.INDEPENDENT_REVIEW_VERSION: "review_id",
            ST12FReceiptClassV1.D_EVIDENCE_REFERENCE: "reference_id",
            ST12FReceiptClassV1.G_HANDOFF_REFERENCE: "handoff_id",
        }
        contract_id = getattr(value, identifier_fields[self.receipt_class], None)
        contract_version = getattr(value, "contract_version", None)
        input_lock_id = getattr(value, "input_lock_id", None)
        if self.receipt_class is ST12FReceiptClassV1.COHORT_COMPILATION:
            input_lock_id = getattr(getattr(value, "input_lock", None), "input_lock_id", None)
        if (
            contract_id != self.contract_id
            or contract_version != self.contract_version
            or input_lock_id != self.input_lock_id_or_explicit_absence
        ):
            raise ContractValidationError(
                ReasonCode.SCHEMA_MISMATCH,
                "ST12-F receipt identity, version, or input-lock metadata differs from its contract",
            )

        if self.receipt_class is not ST12FReceiptClassV1.EVIDENCE_BUNDLE_VERSION:
            parent = "EXPLICIT_ABSENCE"
            if self.receipt_class is ST12FReceiptClassV1.INDEPENDENT_REVIEW_VERSION:
                parent = getattr(value, "prior_bundle_ref", None)
            elif self.receipt_class is ST12FReceiptClassV1.D_EVIDENCE_REFERENCE:
                parent = getattr(value, "evidence_ref", None)
            elif self.receipt_class is ST12FReceiptClassV1.G_HANDOFF_REFERENCE:
                parent = getattr(value, "evidence_bundle_ref", None)
            if parent != self.parent_version_ref_or_explicit_absence:
                raise ContractValidationError(
                    ReasonCode.SCHEMA_MISMATCH,
                    "ST12-F receipt parent-version metadata differs from its contract",
                )

        expected_sources: tuple[str, ...] | None = None
        if self.receipt_class in {
            ST12FReceiptClassV1.COHORT_COMPILATION,
            ST12FReceiptClassV1.INPUT_LOCK,
        }:
            expected_sources = ()
        elif self.receipt_class in {
            ST12FReceiptClassV1.REPLAY_REGISTRATION,
            ST12FReceiptClassV1.PAPER_REGISTRATION,
        }:
            expected_sources = (getattr(value, "run_reference"),)
        elif self.receipt_class is ST12FReceiptClassV1.DIVERGENCE_ASSESSMENT:
            expected_sources = (
                getattr(value, "replay_result_ref"),
                getattr(value, "paper_result_ref"),
            )
        elif self.receipt_class is ST12FReceiptClassV1.MODEL_RISK_ASSESSMENT:
            expected_sources = tuple(getattr(value, "receipt_refs"))
        elif self.receipt_class is ST12FReceiptClassV1.QUANTUM_TRACE_VALIDATION:
            expected_sources = (
                getattr(value, "trace_id"),
                getattr(value, "strongest_classical_receipt_ref"),
                getattr(value, "no_trade_receipt_ref"),
            )
        elif self.receipt_class is ST12FReceiptClassV1.LLM_ANNOTATION_VALIDATION:
            expected_sources = tuple(
                dict.fromkeys(
                    (
                        *getattr(value, "evidence_bundle_refs"),
                        *(row.evidence_receipt_ref for row in getattr(value, "canonical_numeric_evidence")),
                        *getattr(value, "deterministic_numeric_recheck_receipt_refs"),
                    )
                )
            )
        elif self.receipt_class is ST12FReceiptClassV1.EVIDENCE_BUNDLE_VERSION:
            expected_sources = tuple(getattr(value, "source_and_provenance_refs"))
        elif self.receipt_class is ST12FReceiptClassV1.INDEPENDENT_REVIEW_VERSION:
            expected_sources = (
                getattr(value, "prior_bundle_ref"),
                getattr(value, "authority_receipt_ref"),
            )
        elif self.receipt_class is ST12FReceiptClassV1.D_EVIDENCE_REFERENCE:
            expected_sources = (getattr(value, "evidence_ref"),)
        elif self.receipt_class is ST12FReceiptClassV1.G_HANDOFF_REFERENCE:
            expected_sources = tuple(
                dict.fromkeys(
                    (
                        getattr(value, "evidence_bundle_ref"),
                        *getattr(value, "no_trade_blocker_refs"),
                        *getattr(value, "champion_challenger_evidence_refs"),
                        *getattr(value, "portfolio_utility_refs"),
                        getattr(value, "quantum_classical_comparison_receipt_ref"),
                    )
                )
            )
        if expected_sources != self.source_record_refs:
            raise ContractValidationError(
                ReasonCode.SCHEMA_MISMATCH,
                "ST12-F receipt source-record metadata differs from its contract",
            )

        expected_epochs: tuple[str, ...] | None = None
        source_epochs = getattr(value, "source_epochs", None)
        if isinstance(source_epochs, Mapping):
            expected_epochs = tuple(
                f"{key}={source_epochs[key]}" for key in sorted(source_epochs)
            )
        if self.receipt_class is ST12FReceiptClassV1.COHORT_COMPILATION:
            source_epochs = getattr(getattr(value, "input_lock", None), "source_epochs", None)
            if isinstance(source_epochs, Mapping):
                expected_epochs = tuple(
                    f"{key}={source_epochs[key]}" for key in sorted(source_epochs)
                )
        for field_name in ("source_epoch_refs", "reviewed_source_epoch_refs"):
            if hasattr(value, field_name):
                expected_epochs = tuple(getattr(value, field_name))
        if expected_epochs is not None and expected_epochs != self.source_epoch_refs:
            raise ContractValidationError(
                ReasonCode.SCHEMA_MISMATCH,
                "ST12-F receipt source-epoch metadata differs from its contract",
            )

        expected_parameters = getattr(value, "parameter_value_refs", None)
        if self.receipt_class is ST12FReceiptClassV1.COHORT_COMPILATION:
            expected_parameters = getattr(getattr(value, "input_lock", None), "parameter_value_refs", None)
        if expected_parameters is not None and tuple(expected_parameters) != self.parameter_value_refs:
            raise ContractValidationError(
                ReasonCode.SCHEMA_MISMATCH,
                "ST12-F receipt parameter metadata differs from its contract",
            )

        terminal = {
            ST12FReceiptClassV1.COHORT_COMPILATION: "COMPILED",
            ST12FReceiptClassV1.INPUT_LOCK: "LOCKED_IMMUTABLE",
            ST12FReceiptClassV1.REPLAY_REGISTRATION: "REPLAY_REGISTERED",
            ST12FReceiptClassV1.PAPER_REGISTRATION: "PAPER_REGISTERED",
            ST12FReceiptClassV1.LLM_ANNOTATION_VALIDATION: "ANNOTATION_VALIDATED_NO_EFFECT",
        }.get(self.receipt_class, getattr(value, "terminal_state", None))
        if hasattr(terminal, "value"):
            terminal = terminal.value
        if self.receipt_class is ST12FReceiptClassV1.DIVERGENCE_ASSESSMENT:
            terminal = getattr(value, "terminal_state").value
        if self.receipt_class is ST12FReceiptClassV1.INDEPENDENT_REVIEW_VERSION:
            terminal = getattr(value, "decision").value
        reasons = getattr(value, "blocker_codes", getattr(value, "typed_blockers", ()))
        fixture = getattr(value, "fixture_only_not_evidence", False)
        contract_no_effects = getattr(value, "no_effect_flags", NO_EFFECTS_V1)
        if (
            terminal != self.terminal_state
            or tuple(reasons) != self.typed_reason_codes
            or contract_no_effects != self.no_effect_flags
            or self.no_effect_flags != NO_EFFECTS_V1
        ):
            raise ContractValidationError(
                ReasonCode.SCHEMA_MISMATCH,
                "ST12-F receipt state, reason, or no-effect metadata differs from its contract",
            )
        if (
            self.receipt_class is ST12FReceiptClassV1.G_HANDOFF_REFERENCE
            and self.fixture_only_not_evidence is True
        ):
            raise ContractValidationError(
                ReasonCode.ST12F_FIXTURE_NOT_EVIDENCE,
                "G-handoff control receipt cannot be marked fixture-only evidence",
            )
        if fixture != self.fixture_only_not_evidence:
            raise ContractValidationError(
                ReasonCode.SCHEMA_MISMATCH,
                "ST12-F receipt fixture metadata differs from its contract",
            )


ECONOMIC_RECORD_PAYLOAD_CLASS: Mapping[EconomicRecordTypeV1, tuple[str, str]] = MappingProxyType(
    {
        EconomicRecordTypeV1.DURABLE_COMPUTATION_RECEIPT: ("receipts", "DurableComputationExecutionReceiptRecordV1"),
        EconomicRecordTypeV1.LP08_RESEARCH_CONTROL_V1: ("receipts", "LP08ResearchControlReceiptRecordV1"),
        EconomicRecordTypeV1.ECONOMIC_EVENT: ("receipts", "EconomicEventRecordV1"),
        EconomicRecordTypeV1.JOURNAL_TRANSACTION: ("accounting", "JournalTransactionV1"),
        EconomicRecordTypeV1.JOURNAL_POSTING: ("accounting", "JournalPostingV1"),
        EconomicRecordTypeV1.STATE_TRANSITION: ("lifecycle", "StateTransitionReceiptV1"),
        EconomicRecordTypeV1.IDEMPOTENCY_CLAIM: ("idempotency", "IdempotencyClaimReceiptV1"),
        EconomicRecordTypeV1.OUTBOX_INTENT: ("outbox", "OutboxIntentRecordV1"),
        EconomicRecordTypeV1.REVERSAL: ("rollback", "ReversalReceiptV1"),
        EconomicRecordTypeV1.RECONCILIATION_BREAK: ("accounting", "ReconciliationBreakReceiptV1"),
        EconomicRecordTypeV1.ORDER_INTENT: ("lifecycle", "OrderIntentRecordV1"),
        EconomicRecordTypeV1.EXECUTION_CUSTODY: ("lifecycle", "ExecutionCustodyReceiptV1"),
        EconomicRecordTypeV1.MODE_SNAPSHOT_CONTROL: (
            "receipts",
            "ModeSnapshotControlReceiptRecordV1",
        ),
        EconomicRecordTypeV1.ST12F_EVIDENCE_CONTROL: (
            "receipts",
            "ST12FEvidenceControlReceiptRecordV1",
        ),
        EconomicRecordTypeV1.LP03_EVIDENCE_CONTROL_V1: ("receipts", "LP03EvidenceControlReceiptRecordV1"),
        EconomicRecordTypeV1.PIT_COMMIT_INTENT: (
            "receipts",
            "PITCommitIntentV1",
        ),
        EconomicRecordTypeV1.PIT_COMMIT_COMPLETION: (
            "receipts",
            "PITCommitCompletionV1",
        ),
        EconomicRecordTypeV1.PIT_AVAILABILITY: (
            "receipts",
            "PITAvailabilityReceiptV1",
        ),
        EconomicRecordTypeV1.PIT_CANONICAL_EVENT: (
            "receipts",
            "PITCanonicalEventReceiptRecordV2",
        ),
        EconomicRecordTypeV1.PIT_CAPTURE_AND_GAP: (
            "receipts",
            "CaptureAndGapReceiptV2",
        ),
        EconomicRecordTypeV1.PIT_CHECKPOINT: (
            "receipts",
            "PITCheckpointV1",
        ),
        EconomicRecordTypeV1.PRIVATE_EVIDENCE_WITNESS: ("receipts", "PrivateEvidenceWitnessV1"),
        EconomicRecordTypeV1.SOURCE_USE_CONTROL: ("receipts", "SourceUseControlRecordV1"),
        EconomicRecordTypeV1.SOURCE_USE_ATTRIBUTED_ACTION: ("receipts", "SourceUseAttributedActionV1"),
        EconomicRecordTypeV1.PUBLIC_SOURCE_USE_CONTROL: ("receipts", "PublicDataSourceUseActionV1"),
        EconomicRecordTypeV1.PUBLIC_NATIVE_CAPTURE: ("receipts", "PublicNativeObservationV1"),
        EconomicRecordTypeV1.PUBLIC_NATIVE_PUBLICATION: ("receipts", "PublicPublicationRecordV1"),
        EconomicRecordTypeV1.PRIVATE_OBSERVATION_CLOCK: (
            "receipts",
            "PrivateObservationClockReceiptV1",
        ),
    }
)


@dataclass(frozen=True, slots=True)
class EconomicReceiptEventSpineV1:
    record_id: str
    record_type: EconomicRecordTypeV1
    schema_version: str
    semantic_owner: str
    implementation_owner: str
    context_ref: str
    effective_at: datetime | str
    recorded_at: datetime | str
    causation_id: str
    correlation_id: str
    traceparent: str
    tracestate: str
    sequence: int
    aggregate_id: str
    aggregate_version: int
    authority_class: str
    typed_payload: object
    no_effect_flags: NoEffectFlagsV1 = NO_EFFECTS_V1

    def __post_init__(self) -> None:
        if self.record_type == EconomicRecordTypeV1.SOURCE_USE_CONTROL:
            _source_use_validate_spine_v1(self)
        if (self.record_type == EconomicRecordTypeV1.SOURCE_USE_ATTRIBUTED_ACTION
                or type(self.typed_payload) is SourceUseAttributedActionV1
                or (type(self.record_id) is str and self.record_id.startswith("SOURCE_ACTION::"))
                or (type(self.aggregate_id) is str and self.aggregate_id.startswith("SOURCE_ACTION::"))):
            _source_action_validate_spine_v1(self)
        for name in (
            "record_id", "schema_version", "semantic_owner", "implementation_owner",
            "context_ref", "causation_id", "correlation_id", "traceparent", "tracestate",
            "aggregate_id", "authority_class",
        ):
            _required(getattr(self, name), name)
        if not isinstance(self.record_type, EconomicRecordTypeV1):
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "record_type must be allowlisted")
        if self.causation_id == self.correlation_id:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "causation and correlation identities must remain distinct")
        if self.traceparent in {self.record_id, self.aggregate_id, self.causation_id, self.correlation_id}:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "trace context cannot be economic identity")
        for name in ("sequence", "aggregate_version"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ContractValidationError(ReasonCode.INVALID_CONTRACT, f"{name} must be nonnegative integer")
        expected_module, expected_class = ECONOMIC_RECORD_PAYLOAD_CLASS[self.record_type]
        if (self.record_type is EconomicRecordTypeV1.PUBLIC_SOURCE_USE_CONTROL
                and type(self.typed_payload) is PublicSourceUseOriginalV1):
            expected_class = "PublicSourceUseOriginalV1"
        if (
            type(self.typed_payload).__name__ != expected_class
            or type(self.typed_payload).__module__.rsplit(".", 1)[-1] != expected_module
        ):
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "record discriminator/payload type mismatch")
        if not isinstance(self.no_effect_flags, NoEffectFlagsV1):
            raise ContractValidationError(ReasonCode.RUNTIME_EFFECT_FORBIDDEN, "typed no-effect flags are required")
        if self.record_type is EconomicRecordTypeV1.PRIVATE_EVIDENCE_WITNESS:
            _f14_validate_witness_spine_v1(self)
        object.__setattr__(self, "effective_at", _time(self.effective_at, "effective_at"))
        object.__setattr__(self, "recorded_at", _time(self.recorded_at, "recorded_at"))

        if self.record_type is EconomicRecordTypeV1.PRIVATE_OBSERVATION_CLOCK:
            _private_clock_validate_spine_v1(self)
        if self.record_type is EconomicRecordTypeV1.LP03_EVIDENCE_CONTROL_V1:
            _lp03_validate_spine_v1(self)
        if self.record_type == EconomicRecordTypeV1.LP08_RESEARCH_CONTROL_V1:
            _native_require(self.record_id == self.typed_payload.record_id
                            and self.schema_version == "1"
                            and self.authority_class == "LP08_SOFTWARE_CONFORMANCE_RESEARCH_ONLY"
                            and self.no_effect_flags is NO_EFFECTS_V1, "LP08_RESEARCH_SPINE_JOIN")
        if self.record_type in {EconomicRecordTypeV1.PUBLIC_SOURCE_USE_CONTROL,
                                EconomicRecordTypeV1.PUBLIC_NATIVE_CAPTURE,
                                EconomicRecordTypeV1.PUBLIC_NATIVE_PUBLICATION}:
            _public_validate_spine_v1(self)


def _lp03_validate_spine_v1(spine: EconomicReceiptEventSpineV1) -> None:
    _native_require(type(spine) is EconomicReceiptEventSpineV1
                    and spine.record_type is EconomicRecordTypeV1.LP03_EVIDENCE_CONTROL_V1
                    and type(spine.typed_payload) is LP03EvidenceControlReceiptRecordV1,
                    "LP03_SPINE_PAYLOAD_TYPE")
    payload = spine.typed_payload
    record = payload.record
    _native_require(spine.record_id == payload.record_id == record.record_id
                    and spine.schema_version == "1"
                    and spine.semantic_owner == record.producing_owner
                    and spine.implementation_owner == record.producing_owner
                    and spine.context_ref == record.experiment_id
                    and spine.aggregate_id == record.experiment_id
                    and spine.causation_id == record.causation_ref
                    and spine.correlation_id == record.correlation_ref
                    and spine.authority_class == "LP03_" + record.origin.value,
                    "LP03_SPINE_RECORD_JOIN")
    for name in ("record_id", "schema_version", "semantic_owner", "implementation_owner", "context_ref",
                 "causation_id", "correlation_id", "traceparent", "tracestate", "aggregate_id", "authority_class"):
        _native_ident(getattr(spine, name))
    _public_counter_v1(spine.sequence, allow_zero=True)
    _public_counter_v1(spine.aggregate_version, allow_zero=True)
    _native_require(type(spine.no_effect_flags) is NoEffectFlagsV1 and spine.no_effect_flags == NO_EFFECTS_V1,
                    "LP03_SPINE_FORBIDDEN_EFFECT")
    seconds, nanoseconds = divmod(record.created_wall_ns, 1_000_000_000)
    utc_projection = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds, microseconds=nanoseconds // 1000)
    _native_require(spine.recorded_at == utc_projection and spine.effective_at == utc_projection,
                    "LP03_SPINE_NATIVE_TIME_PROJECTION")


def _lp03_spine_from_storage_v1(raw: bytes, *, expected_record_id: str) -> EconomicReceiptEventSpineV1:
    from .serialization import _evidence_projection_spine_object_v1

    _native_ident(expected_record_id)
    row = _evidence_projection_spine_object_v1(raw)
    data = dict(_native_obj(row, tuple(f.name for f in dataclass_fields(EconomicReceiptEventSpineV1))))
    _native_require(data["record_type"] == "LP03_EVIDENCE_CONTROL_V1"
                    and data["record_id"] == expected_record_id, "LP03_STORED_DISCRIMINATOR_OR_ID")
    data["record_type"] = EconomicRecordTypeV1.LP03_EVIDENCE_CONTROL_V1
    data["typed_payload"] = LP03EvidenceControlReceiptRecordV1.from_canonical_mapping(data["typed_payload"])
    flags = _native_obj(data["no_effect_flags"], tuple(f.name for f in dataclass_fields(NoEffectFlagsV1)))
    data["no_effect_flags"] = NoEffectFlagsV1(**flags)
    result = EconomicReceiptEventSpineV1(**data)
    _native_require(deterministic_json(result).encode("utf-8") == raw, "LP03_STORED_NONCANONICAL")
    return result


def _lp03_spine_for_record_v1(record, *, sequence: int, trace_ref: str) -> EconomicReceiptEventSpineV1:
    """One canonical wrapper; the record's original nanoseconds remain intact."""
    wall = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=record.created_wall_ns // 1000)
    return EconomicReceiptEventSpineV1(
        record_id=record.record_id, record_type=EconomicRecordTypeV1.LP03_EVIDENCE_CONTROL_V1,
        schema_version="1", semantic_owner=record.producing_owner, implementation_owner=record.producing_owner,
        context_ref=record.experiment_id, effective_at=wall, recorded_at=wall,
        causation_id=record.causation_ref, correlation_id=record.correlation_ref,
        traceparent=trace_ref, tracestate="LP03-CONTROL", sequence=sequence,
        aggregate_id=record.experiment_id, aggregate_version=sequence,
        authority_class="LP03_" + record.origin.value,
        typed_payload=LP03EvidenceControlReceiptRecordV1(record.record_id, record),
    )


def _evidence_quantum_trace_spine_from_storage_v1(raw, *, expected_record_id):
    """Strictly read the existing trace control payload from an original lane."""
    from .quantum_benchmark import QuantumTraceValidationReceiptV1
    from .serialization import _evidence_canonical_object_v1

    data = dict(_native_obj(_evidence_canonical_object_v1(raw, max_bytes=65536),
        tuple(member.name for member in dataclass_fields(EconomicReceiptEventSpineV1))))
    _native_require(data["record_type"] == "ST12F_EVIDENCE_CONTROL" and data["record_id"] == expected_record_id,
        "LP03_QUANTUM_TRACE_SPINE_DISCRIMINATOR")
    payload = dict(_native_obj(data["typed_payload"],
        tuple(member.name for member in dataclass_fields(ST12FEvidenceControlReceiptRecordV1))))
    _native_require(payload["receipt_class"] == "QUANTUM_TRACE_VALIDATION"
        and payload["operation_id"] == "ST12F-PRIVATE::REGISTER_CONTROL"
        and payload["control_receipt_id"] == expected_record_id
        and payload["typed_reason_codes"] == [] and payload["fixture_only_not_evidence"] is False,
        "LP03_QUANTUM_TRACE_CONTROL_ORIGINAL_METADATA")
    flags = tuple(member.name for member in dataclass_fields(NoEffectFlagsV1))
    for member in (payload, data):
        member["no_effect_flags"] = NoEffectFlagsV1(**_native_obj(member["no_effect_flags"], flags))
        _native_require(member["no_effect_flags"] == NO_EFFECTS_V1, "LP03_QUANTUM_TRACE_CONTROL_NO_EFFECTS")
    for key in ("source_record_refs", "parameter_value_refs", "source_epoch_refs"):
        _native_require(type(payload[key]) is list, "LP03_QUANTUM_TRACE_CONTROL_REF_ROSTER")
        payload[key] = tuple(payload[key])
    payload["receipt_class"] = ST12FReceiptClassV1.QUANTUM_TRACE_VALIDATION
    payload["typed_reason_codes"] = ()
    control = ST12FEvidenceControlReceiptRecordV1(**payload)
    control.reconstruct(QuantumTraceValidationReceiptV1)
    data["typed_payload"] = control
    data["record_type"] = EconomicRecordTypeV1.ST12F_EVIDENCE_CONTROL
    result = EconomicReceiptEventSpineV1(**data)
    _native_require(deterministic_json(result).encode("utf-8", "strict") == raw,
        "LP03_QUANTUM_TRACE_CONTROL_CANONICAL_JOIN")
    return result


def _evidence_raw_spine_from_storage_v1(raw: bytes, *, expected_record_id: str):
    """Reconstruct the unchanged raw receipt without promoting its authority."""
    from .serialization import _evidence_canonical_object_v1
    data = dict(_native_obj(_evidence_canonical_object_v1(raw, max_bytes=1048576),
                           tuple(member.name for member in dataclass_fields(EconomicReceiptEventSpineV1))))
    _native_require(data["record_type"] == "DURABLE_COMPUTATION_RECEIPT" and data["record_id"] == expected_record_id,
                    "LP03_RAW_SPINE_DISCRIMINATOR")
    payload = dict(_native_obj(data["typed_payload"], tuple(member.name for member in dataclass_fields(DurableComputationExecutionReceiptRecordV1))))
    existing = dict(_native_obj(payload["existing_receipt"], tuple(member.name for member in dataclass_fields(ComputationExecutionReceiptV1))))
    _native_require(type(existing["warnings"]) is list, "LP03_RAW_WARNING_ROSTER")
    existing["warnings"] = tuple(existing["warnings"])
    payload["existing_receipt"] = ComputationExecutionReceiptV1(**existing)
    for name in ("input_value_lineage_refs", "dependency_receipt_refs", "warning_codes"):
        _native_require(type(payload[name]) is list, "LP03_RAW_REFERENCE_ROSTER")
        payload[name] = tuple(payload[name])
    data["typed_payload"] = DurableComputationExecutionReceiptRecordV1(**payload)
    data["record_type"] = EconomicRecordTypeV1.DURABLE_COMPUTATION_RECEIPT
    data["no_effect_flags"] = NoEffectFlagsV1(**_native_obj(data["no_effect_flags"], tuple(member.name for member in dataclass_fields(NoEffectFlagsV1))))
    result = EconomicReceiptEventSpineV1(**data)
    _native_require(result.typed_payload.record_id == expected_record_id and deterministic_json(result).encode("utf-8") == raw,
                    "LP03_RAW_SPINE_CANONICAL_JOIN")
    return result


_PUBLIC_OPERATIONS_V1 = MappingProxyType({
    Stage1VenueProfileIdV1.KALSHI_US_DCM_DIRECT: frozenset({
        "K_MARKET", "K_EVENT", "K_SERIES", "K_SERIES_FEES", "K_EVENT_FEES",
        "K_STATUS", "K_HISTORY_CUTOFF", "K_HISTORY_TRADES", "K_WS"}),
    Stage1VenueProfileIdV1.POLYMARKET_US_RETAIL_DIRECT: frozenset({
        "P_MARKET", "P_BOOK", "P_SETTLEMENT", "P_WS"}),
    Stage1VenueProfileIdV1.GEMINI_TITAN_DIRECT: frozenset({"G_EVENT", "G_EVENTS", "G_WS"}),
})
PUBLIC_TERMINAL_RESEARCH_CONSUMER_V1 = "PM-SETTLEMENT-YES-V2"
PUBLIC_LP07_REDACTED_RESEARCH_CONSUMER_V1 = "QTT::LP07::REDACTED_ADVISORY_RESEARCH::V1"
PUBLIC_LP08_OFFLINE_RESEARCH_CONSUMER_V1 = "QTT::LP08::OFFLINE_RESEARCH::V1"
_PUBLIC_LP08_MATCHED_OWNER_CONSUMERS_V1 = (
    "QTT::LP08::LP03_MARKET_METHOD::V1",
    "QTT::LP08::PRIOR_METHOD_REVIEW::V1",
    "QTT::LP08::LP06_NUMERIC_USE::V1",
)
PUBLIC_TERMINAL_LEAD_NS_V1 = MappingProxyType({
    name: hours * 3_600_000_000_000 for name, hours in (
        ("LEAD_30D", 720), ("LEAD_7D", 168), ("LEAD_24H", 24), ("LEAD_6H", 6), ("LEAD_1H", 1),
    )
})
_PUBLIC_CONSUMERS_V1 = frozenset({
    PUBLIC_TERMINAL_RESEARCH_CONSUMER_V1,
    PUBLIC_LP07_REDACTED_RESEARCH_CONSUMER_V1,
    PUBLIC_LP08_OFFLINE_RESEARCH_CONSUMER_V1,
    *_PUBLIC_LP08_MATCHED_OWNER_CONSUMERS_V1,
}) | frozenset(
    "FormulaExecutionContractV1::MATH-" + number
    for number in ("01", "03", "04", "05", "06", "07", "36", "39")
)


def _public_profile_v1(profile):
    _native_require(type(profile) is Stage1VenueProfileIdV1 and profile in _PUBLIC_OPERATIONS_V1,
                    "public capture profile is outside the selected scope")
    return profile


def _parse_public_source_profile_v1(value: str):
    if value == PublicDocumentSourceProfileV1.TREASURY_FRN_91282CMX6.value:
        return PublicDocumentSourceProfileV1(value)
    return Stage1VenueProfileIdV1(value)


def _public_identity_v1(kind: str, *parts: str | int) -> str:
    _native_ident(kind)
    for part in parts:
        if type(part) is int:
            _public_counter_v1(part, allow_zero=True)
        else:
            _native_ident(part)
    return deterministic_json((kind, *parts))


def _public_canonical_frame_ref_v1(observation_ref: str) -> str:
    """A distinct injective tuple, without recursively quoting an entire ID."""
    _native_ident(observation_ref)
    parts = _native_strict_json(observation_ref.encode("utf-8"), max_bytes=2048)
    _native_require(type(parts) is list and len(parts) == 6 and parts[0] == "PUBLIC_NATIVE_CAPTURE_V1"
                    and type(parts[1]) is str and parts[1] in {profile.value for profile in _PUBLIC_OPERATIONS_V1},
                    "invalid original observation identity")
    for value in parts[2:4]:
        _native_ident(value)
    _public_counter_v1(parts[4], allow_zero=True)
    _public_counter_v1(parts[5])
    _native_require(observation_ref == _public_identity_v1(*parts), "noncanonical original observation identity")
    return _public_identity_v1("PUBLIC_CANONICAL_FRAME_V1", *parts[1:])


def _public_publication_parts_v1(*, profile_id, scope_ref, capture_session_id, partition_key, source_epoch_id, input_version):
    """Flatten the complete scope/selection tuple without quoting prior IDs."""
    _public_profile_v1(profile_id)
    scope = _native_strict_json(scope_ref.encode("utf-8"), max_bytes=2048)
    selected = _native_strict_json(partition_key.encode("utf-8"), max_bytes=2048)
    _native_require(type(scope) is list and len(scope) == 3 and scope[0] == "PUBLIC_SCOPE_V1"
                    and type(selected) is list and len(selected) > 1 and selected[0] == "PUBLIC_SELECTED_COMPONENTS_V1"
                    and all(type(item) is str for item in selected[1:])
                    and selected[1:] == sorted(set(selected[1:])), "publication scope/component identity is not canonical")
    _native_ident(scope[1])
    _public_counter_v1(scope[2], allow_zero=True)
    return (profile_id.value, scope[1], scope[2], capture_session_id, source_epoch_id, input_version, *selected[1:])


@dataclass(frozen=True, slots=True)
class PublicCaptureBudgetV1:
    max_requests: int
    max_application_messages: int
    max_application_bytes: int
    max_message_bytes: int
    max_selected_instruments: int
    max_retained_records: int
    max_retained_bytes: int
    open_timeout_ns: int
    receive_timeout_ns: int
    close_timeout_ns: int
    duration_ns: int
    max_recovery_attempts: int
    queue_high_water: int
    storage_busy_timeout_ms: int
    maximum_wall_uncertainty_ns: int
    deadline_monotonic_ns: int

    def __post_init__(self):
        for field in dataclass_fields(self):
            _public_counter_v1(getattr(self, field.name), allow_zero=field.name in {
                "max_recovery_attempts", "storage_busy_timeout_ms"})
        _native_require(self.max_message_bytes <= 1048576
                        and self.max_message_bytes <= self.max_application_bytes
                        and self.duration_ns <= 900_000_000_000
                        and self.max_selected_instruments <= 4096
                        and self.queue_high_water <= self.max_application_messages,
                        "public capture budget exceeds containment")
        _public_counter_v1(self.max_message_bytes * self.queue_high_water)


@dataclass(frozen=True, slots=True)
class PublicDataSourceUseScopeV1:
    schema_version: str
    profile_id: Stage1VenueProfileIdV1 | PublicDocumentSourceProfileV1
    source_contract_version: str
    source_ids: tuple[str, ...]
    native_operation_ids: tuple[str, ...]
    instrument_ids: tuple[str, ...]
    internal_use_class: str
    permitted_retention_class: str
    prohibited_redistribution_class: str
    account_scope_ref_or_none: str | None
    credential_alias_ref_or_none: str | None
    storage_root_ref: str
    retention_expires_at_ns: int
    permitted_consumer_ids: tuple[str, ...]
    budget: PublicCaptureBudgetV1
    scope_generation: int
    receive_scope_classes: tuple[str, ...]

    def __post_init__(self):
        from .source_policy import (
            TREASURY_CUSIP_V1, TREASURY_DOCUMENT_CONTRACT_V1,
            TREASURY_DOCUMENT_SOURCE_REFS_V1, TREASURY_DOCUMENT_STORAGE_V1,
        )

        document_profile = self.profile_id is PublicDocumentSourceProfileV1.TREASURY_FRN_91282CMX6
        if not document_profile:
            _public_profile_v1(self.profile_id)
        for name, expected in (
            ("schema_version", "QTT_PUBLIC_DATA_SOURCE_USE_SCOPE_V1"),
            ("internal_use_class", "PHASE_A_PUBLIC_DATA_INTERNAL"),
            ("permitted_retention_class", "BOUNDED_LOCAL_DURABLE"),
            ("prohibited_redistribution_class", "NO_REDISTRIBUTION_NO_EXTERNAL_AI_FORWARDING"),
        ):
            _native_require(type(getattr(self, name)) is str and getattr(self, name) == expected,
                            "public scope purpose mismatch")
        for name in ("source_contract_version", "storage_root_ref"):
            _native_ident(getattr(self, name))
        for name in ("account_scope_ref_or_none", "credential_alias_ref_or_none"):
            if getattr(self, name) is not None:
                _native_ident(getattr(self, name))
        for name in ("source_ids", "instrument_ids", "permitted_consumer_ids"):
            _public_refs_v1(getattr(self, name))
        for name in ("native_operation_ids", "receive_scope_classes"):
            _public_refs_v1(getattr(self, name), allow_empty=document_profile)
        if document_profile:
            _native_require(self.source_contract_version == TREASURY_DOCUMENT_CONTRACT_V1
                            and self.source_ids == TREASURY_DOCUMENT_SOURCE_REFS_V1
                            and self.instrument_ids == (TREASURY_CUSIP_V1,)
                            and self.storage_root_ref == TREASURY_DOCUMENT_STORAGE_V1
                            and self.permitted_consumer_ids == (PUBLIC_LP07_REDACTED_RESEARCH_CONSUMER_V1,)
                            and not self.native_operation_ids and not self.receive_scope_classes
                            and self.account_scope_ref_or_none is self.credential_alias_ref_or_none is None,
                            "Treasury source access is limited to the exact local LP07 document set")
        else:
            _native_require(not set(self.source_ids).intersection(TREASURY_DOCUMENT_SOURCE_REFS_V1)
                            and set(self.native_operation_ids) <= _PUBLIC_OPERATIONS_V1[self.profile_id]
                            and set(self.permitted_consumer_ids) <= _PUBLIC_CONSUMERS_V1
                            and set(self.receive_scope_classes) <= {
                                "SELECTED_INSTRUMENTS", "GLOBAL_PUBLIC_LIFECYCLE", "GLOBAL_PUBLIC_DISCOVERY"},
                            "public scope contains an unsupported operation/consumer/data class")
        _native_require(type(self.budget) is PublicCaptureBudgetV1, "invalid public capture budget")
        PublicCaptureBudgetV1(**{f.name: getattr(self.budget, f.name) for f in dataclass_fields(self.budget)})
        _native_require(len(self.instrument_ids) <= self.budget.max_selected_instruments,
                        "selected instruments exceed admitted budget")
        _public_nanoseconds_v1(self.retention_expires_at_ns)
        _public_counter_v1(self.scope_generation, allow_zero=True)
        if "G_EVENTS" in self.native_operation_ids:
            _native_require("GLOBAL_PUBLIC_DISCOVERY" in self.receive_scope_classes,
                            "global discovery has no explicit receive scope")
        if "K_WS" in self.native_operation_ids or "P_WS" in self.native_operation_ids:
            _native_require(self.account_scope_ref_or_none is not None
                            and self.credential_alias_ref_or_none is not None,
                            "authenticated public WebSocket requires an admitted alias/account")


@dataclass(frozen=True, slots=True)
class PublicCaptureRequestV1:
    request_id: str
    scope: PublicDataSourceUseScopeV1
    source_binding_refs: tuple[str, ...]
    account_applicability_ref_or_none: str | None
    operating_expires_at_ns: int
    requested_operation_ids: tuple[str, ...]
    requested_instrument_ids: tuple[str, ...]
    capture_session_id: str
    purpose: str

    def __post_init__(self):
        _native_ident(self.request_id)
        _native_ident(self.capture_session_id)
        _native_require(type(self.scope) is PublicDataSourceUseScopeV1, "wrong capture scope type")
        self.scope.__post_init__()
        _public_profile_v1(self.scope.profile_id)
        _native_require(type(self.purpose) is str and self.purpose == "PHASE_A_PUBLIC_CAPTURE",
                        "wrong capture purpose")
        _public_refs_v1(self.source_binding_refs)
        _public_refs_v1(self.requested_operation_ids)
        _public_refs_v1(self.requested_instrument_ids)
        _native_require(set(self.requested_operation_ids) <= set(self.scope.native_operation_ids)
                        and set(self.requested_instrument_ids) <= set(self.scope.instrument_ids),
                        "capture request exceeds reviewed scope")
        _public_nanoseconds_v1(self.operating_expires_at_ns)
        _native_require(self.operating_expires_at_ns <= self.scope.retention_expires_at_ns,
                        "capture expires after retention")
        if self.account_applicability_ref_or_none is not None:
            _native_ident(self.account_applicability_ref_or_none)


@dataclass(frozen=True, slots=True)
class PublicNativeObservationV1:
    observation_id: str
    request_ref: str
    profile_id: Stage1VenueProfileIdV1
    operation_id: str
    capture_session_id: str
    connection_epoch: int
    receive_ordinal: int
    response_status_or_none: int | None
    public_header_fields: Mapping[str, str]
    raw_body_b64: str
    received_wall_ns: int
    received_monotonic_ns: int
    process_epoch_id: str
    monotonic_clock_id: str
    clock_quality_ref: str
    wall_uncertainty_ns: int
    source_binding_refs: tuple[str, ...]
    source_use_action_ref: str
    scope_generation: int
    native_contract_version: str

    def __post_init__(self):
        _public_profile_v1(self.profile_id)
        for name in ("observation_id", "request_ref", "operation_id", "capture_session_id",
                     "process_epoch_id", "monotonic_clock_id", "clock_quality_ref",
                     "source_use_action_ref", "native_contract_version"):
            _native_ident(getattr(self, name))
        _native_require(self.operation_id in _PUBLIC_OPERATIONS_V1[self.profile_id],
                        "observation route/profile mismatch")
        for name in ("received_wall_ns", "received_monotonic_ns", "wall_uncertainty_ns"):
            _public_nanoseconds_v1(getattr(self, name))
        for name in ("connection_epoch", "scope_generation"):
            _public_counter_v1(getattr(self, name), allow_zero=True)
        _public_counter_v1(self.receive_ordinal)
        if self.response_status_or_none is not None:
            _native_require(type(self.response_status_or_none) is int
                            and 100 <= self.response_status_or_none <= 599,
                            "invalid observed HTTP status")
        _public_refs_v1(self.source_binding_refs)
        _native_require(type(self.public_header_fields) in (dict, MappingProxyType),
                        "invalid public response headers")
        headers = dict(self.public_header_fields)
        _native_require(set(headers) <= {"content-type", "content-length", "date", "retry-after"},
                        "unselected or private response header")
        for value in headers.values():
            _source_use_text_v1(value)
        object.__setattr__(self, "public_header_fields", MappingProxyType(headers))
        _source_use_b64_v1(self.raw_body_b64, maximum=1048576, minimum=0)
        # The receipt is also a persistence entry point. A caller-created data
        # candidate must pass the same original-body exclusion as the receiver.
        from ..market_data_ingest.adapter import _public_native_tree_v1

        raw = base64.urlsafe_b64decode(self.raw_body_b64 + "=" * (-len(self.raw_body_b64) % 4))
        _public_native_tree_v1(raw)


def _source_use_require_v1(condition: bool) -> None:
    if not condition:
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "invalid source-use control input")


def _source_use_text_v1(value: object, *, optional: bool = False, original: bool = False) -> None:
    if optional and value is None:
        return
    _source_use_require_v1(type(value) is str and bool(value.strip()))
    try:
        size = len(value.encode("utf-8", errors="strict"))
    except UnicodeError as exc:
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "invalid source-use text encoding") from exc
    _source_use_require_v1(size <= (65536 if original else 2048))
    _source_use_require_v1(all(
        (ord(char) >= 32 and not 127 <= ord(char) < 160)
        or (original and char in "\t\r\n") for char in value
    ))


def _source_use_stream_id_v1(value: object) -> str:
    _source_use_require_v1(type(value) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) is not None)
    return _native_ident(value)


def _source_use_record_ref_v1(value: object) -> str:
    _source_use_require_v1(type(value) is str)
    if value.startswith('["PUBLIC_SOURCE_ORIGINAL_V1",'):
        _public_control_ref_v1(value, kind="PUBLIC_SOURCE_ORIGINAL_V1")
        return value
    match = re.fullmatch(r"SOURCE_USE::([A-Za-z0-9_-]{1,64})::([0-9]{20})", value)
    _source_use_require_v1(match is not None and 1 <= int(match[2]) <= 2**63 - 1)
    return _native_ident(value)


def _source_use_utc_v1(value: object) -> datetime:
    _source_use_require_v1(type(value) is datetime and value.tzinfo is not None
                           and value.utcoffset() is not None and value.utcoffset().total_seconds() == 0)
    return parse_utc(value, field_name="source-use time")


def _source_use_fields_v1(value: object, expected: type) -> dict[str, object]:
    _source_use_require_v1(type(value) is expected)
    try:
        return {field.name: getattr(value, field.name) for field in dataclass_fields(expected)}
    except AttributeError as exc:
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "source-use fields are missing") from exc


@dataclass(frozen=True, slots=True)
class SourceUseScopeV1:
    profile_id: Stage1VenueProfileIdV1
    source_id: str
    source_contract_version: str
    internal_use_class: str
    permitted_retention_class: str
    prohibited_redistribution_class: str
    account_scope_ref: str | None

    def __post_init__(self) -> None:
        _source_use_require_v1(type(self.profile_id) is Stage1VenueProfileIdV1
                               and self.profile_id is Stage1VenueProfileIdV1.KALSHI_US_DCM_DIRECT)
        for name, expected in (
            ("source_id", "KALSHI_PUBLIC_MARKET_EVENT_SERIES"),
            ("source_contract_version", "KALSHI_PUBLIC_FEE_OBSERVATION_V1"),
            ("internal_use_class", "OBSERVED_FEE_SCENARIO_INTERNAL"),
            ("permitted_retention_class", "PROCESS_MEMORY_ONLY"),
            ("prohibited_redistribution_class", "NO_REDISTRIBUTION_NO_EXTERNAL_AI_FORWARDING"),
        ):
            value = getattr(self, name)
            _source_use_text_v1(value)
            _source_use_require_v1(value == expected)
        _source_use_text_v1(self.account_scope_ref, optional=True)


@dataclass(frozen=True, slots=True)
class SourceUseOriginalContentV1:
    original_text: str
    reported_origin_ref: str | None
    reported_principal_ref: str | None
    reported_time_kind: str
    reported_time_text: str | None
    reviewed_document_ref: str | None
    reviewed_document_version: str | None
    claimed_effective_at_utc: datetime | None
    claimed_expires_at_utc: datetime | None

    def __post_init__(self) -> None:
        _source_use_text_v1(self.original_text, original=True)
        for name in ("reported_origin_ref", "reported_principal_ref", "reported_time_text",
                     "reviewed_document_ref", "reviewed_document_version"):
            _source_use_text_v1(getattr(self, name), optional=True)
        _source_use_text_v1(self.reported_time_kind)
        _source_use_require_v1(self.reported_time_kind in {"UNKNOWN", "CALENDAR_DATE", "UTC_INSTANT"})
        text = self.reported_time_text
        if self.reported_time_kind == "UNKNOWN":
            _source_use_require_v1(text is None)
        else:
            _source_use_require_v1(type(text) is str)
            try:
                if self.reported_time_kind == "CALENDAR_DATE":
                    _source_use_require_v1(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text) is not None)
                    date.fromisoformat(text)
                else:
                    _source_use_require_v1(re.fullmatch(
                        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)", text
                    ) is not None)
                    _source_use_utc_v1(datetime.fromisoformat(text))
            except ValueError as exc:
                raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "invalid reported source-use time") from exc
        _source_use_require_v1((self.reviewed_document_ref is None) == (self.reviewed_document_version is None))
        for name in ("claimed_effective_at_utc", "claimed_expires_at_utc"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _source_use_utc_v1(getattr(self, name)))
        if self.claimed_effective_at_utc is not None and self.claimed_expires_at_utc is not None:
            _source_use_require_v1(self.claimed_expires_at_utc > self.claimed_effective_at_utc)


@dataclass(frozen=True, slots=True)
class SourceUseControlRecordV1:
    stream_id: str
    subject_kind: str
    sequence: int
    action: str
    predecessor_record_ref: str | None
    scope: SourceUseScopeV1
    content: SourceUseOriginalContentV1 | None
    reason: str | None
    input_class: str

    def __post_init__(self) -> None:
        _source_use_stream_id_v1(self.stream_id)
        _source_use_require_v1(type(self.sequence) is int and 1 <= self.sequence <= 2**63 - 1)
        for name, allowed in (
            ("subject_kind", {"OWNER_DECLARATION", "SOURCE_REVIEW"}),
            ("action", {"RECORD", "SUPERSEDE", "WITHDRAW"}),
            ("input_class", {"SYNTHETIC_TEST", "UNVERIFIED_SUBMISSION"}),
        ):
            _source_use_text_v1(getattr(self, name))
            _source_use_require_v1(getattr(self, name) in allowed)
        object.__setattr__(self, "scope", SourceUseScopeV1(**_source_use_fields_v1(self.scope, SourceUseScopeV1)))
        if self.content is not None:
            content = SourceUseOriginalContentV1(**_source_use_fields_v1(self.content, SourceUseOriginalContentV1))
            object.__setattr__(self, "content", content)
            if self.subject_kind == "SOURCE_REVIEW":
                _source_use_require_v1(content.reviewed_document_ref is not None)
        _source_use_text_v1(self.reason, optional=True)
        if self.action == "RECORD":
            _source_use_require_v1(self.sequence == 1 and self.predecessor_record_ref is None
                                   and self.content is not None and self.reason is None)
        else:
            _source_use_record_ref_v1(self.predecessor_record_ref)
            _source_use_require_v1(self.sequence > 1 and self.reason is not None
                                   and self.predecessor_record_ref == f"SOURCE_USE::{self.stream_id}::{self.sequence - 1:020d}"
                                   and (self.content is None) == (self.action == "WITHDRAW"))


def _source_use_validate_spine_v1(record: EconomicReceiptEventSpineV1) -> None:
    row = _source_use_fields_v1(record, EconomicReceiptEventSpineV1)
    _source_use_require_v1(type(record.record_type) is EconomicRecordTypeV1
                           and record.record_type is EconomicRecordTypeV1.SOURCE_USE_CONTROL)
    payload = SourceUseControlRecordV1(**_source_use_fields_v1(record.typed_payload, SourceUseControlRecordV1))
    for name in ("record_id", "schema_version", "semantic_owner", "implementation_owner", "context_ref",
                 "causation_id", "correlation_id", "traceparent", "tracestate", "aggregate_id", "authority_class"):
        _source_use_text_v1(row[name])
    for value in (record.sequence, record.aggregate_version):
        _source_use_require_v1(type(value) is int and value == payload.sequence)
    _source_use_require_v1(record.schema_version == "SOURCE_USE_CONTROL_V1"
                           and record.semantic_owner == record.implementation_owner == "QTT_SOURCE_USE_CUSTODY"
                           and record.authority_class == "RECORDED_NOT_AUTHENTICATED_NOT_ADMITTED"
                           and record.aggregate_id == "SOURCE_USE::" + payload.stream_id
                           and record.record_id == f"{record.aggregate_id}::{payload.sequence:020d}")
    _source_use_require_v1(_source_use_utc_v1(record.effective_at) == _source_use_utc_v1(record.recorded_at))
    _source_use_require_v1(record.no_effect_flags is NO_EFFECTS_V1
                           and all(getattr(record.no_effect_flags, field.name) is False
                                   for field in dataclass_fields(NoEffectFlagsV1)))
    object.__setattr__(record, "typed_payload", payload)
    _source_use_require_v1(len(deterministic_json(record).encode("utf-8")) <= 65536)


def _source_use_reconstruct_spine_v1(value: object) -> EconomicReceiptEventSpineV1:
    row = _source_use_fields_v1(value, EconomicReceiptEventSpineV1)
    _source_use_require_v1(row["record_type"] is EconomicRecordTypeV1.SOURCE_USE_CONTROL
                           or (row["record_type"] is EconomicRecordTypeV1.PUBLIC_SOURCE_USE_CONTROL
                               and type(row["typed_payload"]) is PublicSourceUseOriginalV1))
    return EconomicReceiptEventSpineV1(**row)


def _source_use_mapping_v1(value: object, expected: type) -> dict[str, object]:
    _source_use_require_v1(type(value) is dict and set(value) == {field.name for field in dataclass_fields(expected)})
    return dict(value)


def _source_use_stored_utc_v1(value: object) -> datetime:
    _source_use_text_v1(value)
    try:
        parsed = _source_use_utc_v1(datetime.fromisoformat(value))
    except ValueError as exc:
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "invalid stored source-use time") from exc
    _source_use_require_v1(parsed.isoformat() == value)
    return parsed


def _source_use_from_storage_v1(
    value: object, *, record_id: str, columns: tuple[object, ...] | None = None,
) -> EconomicReceiptEventSpineV1:
    """Closed reconstruction of this kind only; no locator is ever followed."""
    try:
        if type(value) is EconomicReceiptEventSpineV1:
            rebuilt = _source_use_reconstruct_spine_v1(value)
        else:
            _source_use_require_v1(type(value) is str and len(value.encode("utf-8", errors="strict")) <= 65536)
            # The original codec rejects duplicate keys, unsafe fields and nonfinite numbers.
            row = _source_use_mapping_v1(safe_json_loads(value), EconomicReceiptEventSpineV1)
            _source_use_require_v1(type(row["record_type"]) is str and row["record_type"] == "SOURCE_USE_CONTROL")
            payload = _source_use_mapping_v1(row["typed_payload"], SourceUseControlRecordV1)
            scope = _source_use_mapping_v1(payload["scope"], SourceUseScopeV1)
            _source_use_require_v1(type(scope["profile_id"]) is str and scope["profile_id"] == "KALSHI_US_DCM_DIRECT")
            scope["profile_id"] = Stage1VenueProfileIdV1.KALSHI_US_DCM_DIRECT
            payload["scope"] = SourceUseScopeV1(**scope)
            if payload["content"] is not None:
                content = _source_use_mapping_v1(payload["content"], SourceUseOriginalContentV1)
                for name in ("claimed_effective_at_utc", "claimed_expires_at_utc"):
                    if content[name] is not None:
                        content[name] = _source_use_stored_utc_v1(content[name])
                payload["content"] = SourceUseOriginalContentV1(**content)
            flags = _source_use_mapping_v1(row["no_effect_flags"], NoEffectFlagsV1)
            _source_use_require_v1(all(item is False for item in flags.values()))
            row.update(record_type=EconomicRecordTypeV1.SOURCE_USE_CONTROL,
                       typed_payload=SourceUseControlRecordV1(**payload), no_effect_flags=NO_EFFECTS_V1)
            for name in ("effective_at", "recorded_at"):
                row[name] = _source_use_stored_utc_v1(row[name])
            rebuilt = EconomicReceiptEventSpineV1(**row)
            _source_use_require_v1(deterministic_json(rebuilt) == value)
        _source_use_require_v1(type(record_id) is str and rebuilt.record_id == record_id)
        if columns is not None:
            _source_use_require_v1(type(columns) is tuple and len(columns) == 4
                                   and all(type(item) is str for item in columns)
                                   and columns == (rebuilt.record_id, rebuilt.effective_at.isoformat(),
                                                   rebuilt.recorded_at.isoformat(), rebuilt.aggregate_id))
        return rebuilt
    except (ContractValidationError, AttributeError, TypeError, UnicodeError, RecursionError) as exc:
        raise PersistenceContractError(ReasonCode.PERSISTENCE_CONFLICT, "invalid stored source-use control record") from exc


def _source_action_ref_v1(value: object) -> str:
    _source_use_require_v1(type(value) is str)
    if value.startswith('["PUBLIC_SOURCE_ACTION_V1",'):
        _public_control_ref_v1(value, kind="PUBLIC_SOURCE_ACTION_V1")
        return value
    match = re.fullmatch(r"SOURCE_ACTION::([A-Za-z0-9_-]{1,64})::([0-9]{20})", value)
    _source_use_require_v1(match is not None and 1 <= int(match[2]) <= 2**63 - 1)
    return _native_ident(value)


def _source_use_b64_v1(value: object, *, maximum: int, minimum: int = 1) -> bytes:
    _source_use_require_v1(type(value) is str and len(value) <= (maximum * 4 + 2) // 3
                           and re.fullmatch(r"[A-Za-z0-9_-]*", value) is not None)
    try:
        raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except ValueError as exc:
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "invalid public proof encoding") from exc
    _source_use_require_v1(minimum <= len(raw) <= maximum
                           and base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii") == value)
    return raw


def _source_use_text_tuple_v1(value: object, *, minimum: int) -> None:
    _source_use_require_v1(type(value) is tuple and minimum <= len(value) <= 32)
    for item in value:
        _source_use_text_v1(item)
    _source_use_require_v1(len(set(value)) == len(value))


@dataclass(frozen=True, slots=True)
class SourceUseReviewFactsV1:
    document_ref: str
    document_version: str
    agreement_id: str
    agreement_version: str
    factual_checked_at_utc: datetime
    available_at_utc: datetime
    source_effective_at_utc: datetime
    source_expires_at_utc: datetime
    recheck_triggers: tuple[str, ...]
    reviewed_claims: tuple[str, ...]
    limitations: tuple[str, ...]

    def __post_init__(self) -> None:
        for name in ("document_ref", "document_version", "agreement_id", "agreement_version"):
            _source_use_text_v1(getattr(self, name))
        for name in ("factual_checked_at_utc", "available_at_utc", "source_effective_at_utc", "source_expires_at_utc"):
            object.__setattr__(self, name, _source_use_utc_v1(getattr(self, name)))
        _source_use_require_v1(self.available_at_utc <= self.factual_checked_at_utc
                               and self.source_effective_at_utc <= self.factual_checked_at_utc
                               and self.factual_checked_at_utc < self.source_expires_at_utc)
        _source_use_text_tuple_v1(self.recheck_triggers, minimum=1)
        _source_use_text_tuple_v1(self.reviewed_claims, minimum=1)
        _source_use_text_tuple_v1(self.limitations, minimum=0)


@dataclass(frozen=True, slots=True)
class SourceUseProofV1:
    key_ref: str
    client_data_b64: str
    authenticator_data_b64: str
    signature_b64: str
    returned_user_handle_b64: str | None
    counter: int
    verified_at_utc: datetime

    def __post_init__(self) -> None:
        _native_ident(self.key_ref)
        sizes = sum(len(_source_use_b64_v1(getattr(self, name), maximum=65536)) for name in (
            "client_data_b64", "authenticator_data_b64", "signature_b64"))
        _source_use_require_v1(sizes <= 65536)
        if self.returned_user_handle_b64 is not None:
            handle = _source_use_b64_v1(self.returned_user_handle_b64, maximum=32, minimum=32)
            _source_use_require_v1(sizes + len(handle) <= 65536)
        _source_use_require_v1(type(self.counter) is int and 0 <= self.counter <= 2**32 - 1)
        object.__setattr__(self, "verified_at_utc", _source_use_utc_v1(self.verified_at_utc))


@dataclass(frozen=True, slots=True)
class SourceUseObservationRequestV1:
    market_ticker: str
    fills: tuple[KalshiQuadraticTakerBuyYesFillV1, ...]
    balance_increment: Decimal
    prior_rounding_overpayment: Decimal
    expires_at_utc: datetime
    maximum_duration_ns: int

    def __post_init__(self) -> None:
        from .source_policy import _kalshi_observation_target

        _kalshi_observation_target("MARKET", self.market_ticker)
        _source_use_require_v1(type(self.fills) is tuple and 1 <= len(self.fills) <= 4096)
        object.__setattr__(self, "fills", tuple(KalshiQuadraticTakerBuyYesFillV1(
            **_source_use_fields_v1(row, KalshiQuadraticTakerBuyYesFillV1)) for row in self.fills))
        _kalshi_bounded_fraction(self.balance_increment, "balance_increment", nonnegative=True)
        _source_use_require_v1(self.balance_increment in (Decimal("0.0001"), Decimal("0.01")))
        _kalshi_bounded_fraction(self.prior_rounding_overpayment, "prior_rounding_overpayment",
                                nonnegative=True, microdollars=True)
        object.__setattr__(self, "expires_at_utc", _source_use_utc_v1(self.expires_at_utc))
        _source_use_require_v1(type(self.maximum_duration_ns) is int and 1 <= self.maximum_duration_ns <= 60_000_000_000)


@dataclass(frozen=True, slots=True)
class SourceUseAttributedActionV1:
    process_ref: str
    sequence: int
    predecessor_event_ref: str | None
    action: str
    scope: SourceUseScopeV1
    owner_ref: str
    key_ref: str
    request_ref: str
    proof: SourceUseProofV1
    generation_before: int
    generation_after: int
    expected_declaration_ref: str | None
    expected_review_ref: str | None
    declaration_ref: str | None
    review_ref: str | None
    review_event_ref: str | None
    use_event_ref: str | None
    original_event_refs: tuple[str, ...]
    review_facts: SourceUseReviewFactsV1 | None
    starts_at_utc: datetime
    expires_at_utc: datetime
    observation: SourceUseObservationRequestV1 | None
    reason: str | None

    def __post_init__(self) -> None:
        _source_use_stream_id_v1(self.process_ref)
        _source_use_require_v1(type(self.sequence) is int and 1 <= self.sequence <= 2**63 - 1)
        predecessor = None if self.sequence == 1 else f"SOURCE_ACTION::{self.process_ref}::{self.sequence - 1:020d}"
        if self.predecessor_event_ref is not None:
            _source_action_ref_v1(self.predecessor_event_ref)
        _source_use_require_v1(self.predecessor_event_ref == predecessor)
        _source_use_text_v1(self.action)
        _source_use_require_v1(self.action in {"REVIEW_ACCEPT", "USE_ADMIT", "OBSERVE_ONCE", "WITHDRAW_USE", "INVALIDATE_REVIEW"})
        object.__setattr__(self, "scope", SourceUseScopeV1(**_source_use_fields_v1(self.scope, SourceUseScopeV1)))
        _source_use_require_v1(self.scope.account_scope_ref is not None)
        for name in ("owner_ref", "key_ref", "request_ref"):
            _native_ident(getattr(self, name))
        object.__setattr__(self, "proof", SourceUseProofV1(**_source_use_fields_v1(self.proof, SourceUseProofV1)))
        _source_use_require_v1(self.proof.key_ref == self.key_ref)
        for value in (self.generation_before, self.generation_after):
            _source_use_require_v1(type(value) is int and 0 <= value <= 2**63 - 1)
        _source_use_require_v1(self.generation_after == self.generation_before + (self.action != "OBSERVE_ONCE"))
        if self.sequence == 1:
            _source_use_require_v1(self.generation_before == 0 and self.action == "REVIEW_ACCEPT")
        for name in ("expected_declaration_ref", "expected_review_ref", "declaration_ref", "review_ref"):
            if getattr(self, name) is not None:
                _source_use_record_ref_v1(getattr(self, name))
        for name in ("review_event_ref", "use_event_ref"):
            value = getattr(self, name)
            if value is not None:
                _source_action_ref_v1(value)
                _source_use_require_v1(value.startswith(f"SOURCE_ACTION::{self.process_ref}::")
                                       and int(value.rsplit("::", 1)[1]) < self.sequence)
        _source_use_require_v1(type(self.original_event_refs) is tuple and len(self.original_event_refs) <= 1)
        for value in self.original_event_refs:
            _source_use_record_ref_v1(value)
            _source_use_require_v1(value in (self.declaration_ref, self.review_ref))
        if self.review_facts is not None:
            object.__setattr__(self, "review_facts", SourceUseReviewFactsV1(
                **_source_use_fields_v1(self.review_facts, SourceUseReviewFactsV1)))
            _source_use_require_v1(self.review_facts.factual_checked_at_utc <= self.proof.verified_at_utc)
        if self.observation is not None:
            object.__setattr__(self, "observation", SourceUseObservationRequestV1(
                **_source_use_fields_v1(self.observation, SourceUseObservationRequestV1)))
        for name in ("starts_at_utc", "expires_at_utc"):
            object.__setattr__(self, name, _source_use_utc_v1(getattr(self, name)))
        _source_use_require_v1(self.proof.verified_at_utc <= self.starts_at_utc)
        negative = self.action in {"WITHDRAW_USE", "INVALIDATE_REVIEW"}
        _source_use_require_v1(self.starts_at_utc == self.expires_at_utc if negative
                               else self.starts_at_utc < self.expires_at_utc)
        _source_use_text_v1(self.reason, optional=True)
        if self.action == "REVIEW_ACCEPT":
            _source_use_require_v1(self.review_ref is not None and self.review_facts is not None
                                   and self.review_event_ref is self.use_event_ref is self.observation is self.reason is None
                                   and self.expires_at_utc <= self.review_facts.source_expires_at_utc)
        elif self.action == "USE_ADMIT":
            _source_use_require_v1(self.declaration_ref is not None and self.review_ref is not None
                                   and self.review_event_ref is not None
                                   and self.review_facts is self.use_event_ref is self.observation is self.reason is None)
        elif self.action == "OBSERVE_ONCE":
            _source_use_require_v1(all(value is not None for value in (
                self.declaration_ref, self.review_ref, self.review_event_ref, self.use_event_ref, self.observation))
                and self.review_facts is self.reason is None and not self.original_event_refs
                and self.starts_at_utc < self.observation.expires_at_utc <= self.expires_at_utc)
        else:
            _source_use_require_v1(self.reason is not None and self.review_facts is self.observation is None
                                   and (self.declaration_ref is not None if self.action == "WITHDRAW_USE" else self.review_ref is not None))


def _public_control_ref_v1(value, *, kind=None):
    _native_require(type(value) is str and len(value.encode("utf-8")) <= 1024, "invalid public control reference")
    row = _native_strict_json(value.encode("utf-8"), max_bytes=1024)
    _native_require(type(row) is list and len(row) == 3 and row[0] in {
        "PUBLIC_SOURCE_ORIGINAL_V1", "PUBLIC_SOURCE_ACTION_V1"}, "wrong public control identity")
    _native_require(kind is None or row[0] == kind, "cross-purpose public identity")
    _source_use_stream_id_v1(row[1])
    _public_counter_v1(row[2])
    _native_require(value == _public_identity_v1(*row), "noncanonical public control identity")
    return tuple(row)


@dataclass(frozen=True, slots=True)
class PublicSourceUseOriginalV1:
    schema_version: str
    stream_id: str
    sequence: int
    subject_kind: str
    action: str
    predecessor_record_ref_or_none: str | None
    scope: PublicDataSourceUseScopeV1
    content_or_none: SourceUseOriginalContentV1 | None
    reason_or_none: str | None
    input_class: str

    @property
    def content(self):
        return self.content_or_none

    @property
    def predecessor_record_ref(self):
        return self.predecessor_record_ref_or_none

    @property
    def reason(self):
        return self.reason_or_none

    def __post_init__(self):
        _native_require(type(self.schema_version) is str and self.schema_version == "PUBLIC_SOURCE_ORIGINAL_V1",
                        "wrong public original schema")
        _source_use_stream_id_v1(self.stream_id)
        _public_counter_v1(self.sequence)
        _native_require(type(self.scope) is PublicDataSourceUseScopeV1, "wrong public original scope")
        self.scope.__post_init__()
        for value, allowed in ((self.subject_kind, {"OWNER_DECLARATION", "SOURCE_REVIEW"}),
                               (self.action, {"RECORD", "SUPERSEDE", "WITHDRAW"}),
                               (self.input_class, {"SYNTHETIC_TEST", "UNVERIFIED_SUBMISSION"})):
            _native_require(type(value) is str and value in allowed, "invalid public original discriminator")
        if self.content_or_none is not None:
            from .source_policy import validate_treasury_original_v1

            SourceUseOriginalContentV1(**_source_use_fields_v1(self.content_or_none, SourceUseOriginalContentV1))
            _native_require(self.subject_kind != "SOURCE_REVIEW"
                            or self.content_or_none.reviewed_document_ref is not None, "source review has no document")
            if self.scope.profile_id is PublicDocumentSourceProfileV1.TREASURY_FRN_91282CMX6:
                validate_treasury_original_v1(self.content_or_none, review=self.subject_kind == "SOURCE_REVIEW")
        _source_use_text_v1(self.reason_or_none, optional=True)
        if self.action == "RECORD":
            _native_require(self.sequence == 1 and self.predecessor_record_ref_or_none is None
                            and self.content_or_none is not None and self.reason_or_none is None,
                            "invalid first public original")
        else:
            _public_control_ref_v1(self.predecessor_record_ref_or_none, kind="PUBLIC_SOURCE_ORIGINAL_V1")
            _native_require(self.sequence > 1 and self.predecessor_record_ref_or_none == _public_identity_v1(
                "PUBLIC_SOURCE_ORIGINAL_V1", self.stream_id, self.sequence - 1)
                and self.reason_or_none is not None and (self.content_or_none is None) == (self.action == "WITHDRAW"),
                "invalid public original successor")


@dataclass(frozen=True, slots=True)
class PublicDataSourceUseActionV1:
    schema_version: str
    process_ref: str
    sequence: int
    predecessor_event_ref: str | None
    action: str
    scope: PublicDataSourceUseScopeV1
    owner_ref: str
    key_ref: str
    request_ref: str
    proof: SourceUseProofV1
    generation_before: int
    generation_after: int
    expected_declaration_ref: str | None
    expected_review_ref: str | None
    declaration_ref: str | None
    review_ref: str | None
    review_event_ref: str | None
    use_event_ref: str | None
    original_event_refs: tuple[str, ...]
    review_facts: SourceUseReviewFactsV1 | None
    starts_at_utc: datetime
    expires_at_utc: datetime
    capture: PublicCaptureRequestV1 | None
    reason: str | None

    def __post_init__(self):
        from .context import _native_utc_nanoseconds

        _native_require(type(self.schema_version) is str and self.schema_version == "PUBLIC_SOURCE_USE_ACTION_V1",
                        "wrong public action schema")
        _source_use_stream_id_v1(self.process_ref)
        _public_counter_v1(self.sequence)
        predecessor = None if self.sequence == 1 else _public_identity_v1(
            "PUBLIC_SOURCE_ACTION_V1", self.process_ref, self.sequence - 1)
        _native_require(self.predecessor_event_ref == predecessor, "wrong public action predecessor")
        _native_require(type(self.action) is str and self.action in {
            "REVIEW_ACCEPT", "USE_ADMIT", "OBSERVE_ONCE", "WITHDRAW_USE", "INVALIDATE_REVIEW"}, "invalid public action")
        _native_require(type(self.scope) is PublicDataSourceUseScopeV1, "wrong public action scope")
        self.scope.__post_init__()
        for name in ("owner_ref", "key_ref", "request_ref"):
            _native_ident(getattr(self, name))
        SourceUseProofV1(**_source_use_fields_v1(self.proof, SourceUseProofV1))
        _native_require(self.proof.key_ref == self.key_ref, "proof key mismatch")
        for value in (self.generation_before, self.generation_after):
            _public_counter_v1(value, allow_zero=True)
        _native_require(self.generation_after == self.generation_before + (self.action != "OBSERVE_ONCE"),
                        "invalid public generation transition")
        if self.sequence == 1:
            _native_require(self.generation_before == 0 and self.action == "REVIEW_ACCEPT", "invalid initial public action")
        for name in ("expected_declaration_ref", "expected_review_ref", "declaration_ref", "review_ref"):
            if getattr(self, name) is not None:
                _public_control_ref_v1(getattr(self, name), kind="PUBLIC_SOURCE_ORIGINAL_V1")
        for name in ("review_event_ref", "use_event_ref"):
            value = getattr(self, name)
            if value is not None:
                _, process, sequence = _public_control_ref_v1(value, kind="PUBLIC_SOURCE_ACTION_V1")
                _native_require(process == self.process_ref and sequence < self.sequence, "foreign/future public action")
        _native_require(type(self.original_event_refs) is tuple and len(self.original_event_refs) <= 1,
                        "invalid original public action vector")
        for value in self.original_event_refs:
            _public_control_ref_v1(value, kind="PUBLIC_SOURCE_ORIGINAL_V1")
            _native_require(value in (self.declaration_ref, self.review_ref), "unbound public original")
        if self.review_facts is not None:
            from .source_policy import validate_treasury_review_facts_v1

            SourceUseReviewFactsV1(**_source_use_fields_v1(self.review_facts, SourceUseReviewFactsV1))
            _native_require(self.review_facts.factual_checked_at_utc <= self.proof.verified_at_utc,
                            "review facts postdate authentication")
            if self.scope.profile_id is PublicDocumentSourceProfileV1.TREASURY_FRN_91282CMX6:
                validate_treasury_review_facts_v1(self.review_facts)
        if self.capture is not None:
            _native_require(type(self.capture) is PublicCaptureRequestV1 and self.capture.scope == self.scope,
                            "capture scope differs from authenticated action")
            self.capture.__post_init__()
        for name in ("starts_at_utc", "expires_at_utc"):
            _source_use_utc_v1(getattr(self, name))
        _native_require(self.proof.verified_at_utc <= self.starts_at_utc, "public action predates authentication")
        negative = self.action in {"WITHDRAW_USE", "INVALIDATE_REVIEW"}
        _native_require(self.starts_at_utc == self.expires_at_utc if negative else self.starts_at_utc < self.expires_at_utc,
                        "invalid public action lifetime")
        _source_use_text_v1(self.reason, optional=True)
        if self.action == "REVIEW_ACCEPT":
            _native_require(self.review_ref is not None and self.review_facts is not None
                            and self.review_event_ref is self.use_event_ref is self.capture is self.reason is None
                            and self.expires_at_utc <= self.review_facts.source_expires_at_utc, "invalid public review acceptance")
        elif self.action == "USE_ADMIT":
            _native_require(self.declaration_ref is not None and self.review_ref is not None
                            and self.review_event_ref is not None
                            and self.review_facts is self.use_event_ref is self.capture is self.reason is None,
                            "invalid public use admission")
        elif self.action == "OBSERVE_ONCE":
            _native_require(all(v is not None for v in (self.declaration_ref, self.review_ref, self.review_event_ref,
                                                       self.use_event_ref, self.capture))
                            and self.review_facts is self.reason is None and not self.original_event_refs,
                            "invalid public capture action")
            _native_require(_native_utc_nanoseconds(self.starts_at_utc.isoformat()) < self.capture.operating_expires_at_ns
                            <= _native_utc_nanoseconds(self.expires_at_utc.isoformat()), "capture lifetime exceeds action")
        else:
            _native_require(self.reason is not None and self.review_facts is self.capture is None
                            and (self.declaration_ref is not None if self.action == "WITHDRAW_USE" else self.review_ref is not None),
                            "invalid public negative action")


@dataclass(frozen=True, slots=True)
class PublicPublicationRecordV1:
    schema_version: str
    publication_id: str
    profile_id: Stage1VenueProfileIdV1
    scope_ref: str
    capture_session_id: str
    partition_key: str
    partition_ordinal: int
    candidate_event_refs: tuple[str, ...]
    original_observation_refs: tuple[str, ...]
    metadata_refs: tuple[str, ...]
    continuity_witness_refs: tuple[str, ...]
    data_transaction_ref: str
    commit_evidence: Mapping[str, object]
    internal_publication_wall_ns: int
    internal_publication_monotonic_ns: int
    issuance_observation_or_none: Mapping[str, object] | None
    source_use_action_ref: str
    source_use_generation: int
    source_epoch_id: str
    input_version: str
    disposition: str
    failure_reason_or_none: str | None

    def __post_init__(self):
        _public_profile_v1(self.profile_id)
        _native_require(self.schema_version == "PUBLIC_NATIVE_PUBLICATION_V1", "wrong public publication schema")
        for name in ("publication_id", "scope_ref", "capture_session_id", "partition_key",
                     "data_transaction_ref", "source_use_action_ref", "source_epoch_id", "input_version"):
            _native_ident(getattr(self, name))
        for name in ("candidate_event_refs", "original_observation_refs", "metadata_refs", "continuity_witness_refs"):
            _public_refs_v1(getattr(self, name), allow_empty=name in {"candidate_event_refs", "continuity_witness_refs"})
        _public_counter_v1(self.partition_ordinal)
        _public_counter_v1(self.source_use_generation, allow_zero=True)
        for name in ("internal_publication_wall_ns", "internal_publication_monotonic_ns"):
            _public_nanoseconds_v1(getattr(self, name))
        _native_require(type(self.disposition) is str and self.disposition in {
            "STAGED_NOT_AVAILABLE", "OBSERVED_PUBLICATION", "OBSERVED_ISSUANCE", "FAILED_INCOMPLETE"},
            "invalid publication disposition")
        _native_require(type(self.commit_evidence) in (dict, MappingProxyType), "invalid commit evidence")
        object.__setattr__(self, "commit_evidence", _public_scalar_tree_v1(self.commit_evidence))
        if not self.candidate_event_refs:
            _native_require(self.commit_evidence.get("reconstructed_state_json") == "{}",
                            "reference-only publication cannot claim reconstructed economic state")
        _source_use_text_v1(self.failure_reason_or_none, optional=True)
        _native_require((self.failure_reason_or_none is not None) == (self.disposition == "FAILED_INCOMPLETE"),
                        "publication failure reason/disposition mismatch")
        issuance = self.issuance_observation_or_none
        _native_require((issuance is not None) == (self.disposition == "OBSERVED_ISSUANCE"),
                        "issuance must describe an observed issuance")
        if issuance is not None:
            _native_require(type(issuance) in (dict, MappingProxyType) and set(issuance) == {
                "handle_ref", "issued_wall_ns", "issued_monotonic_ns", "process_epoch_id", "monotonic_clock_id",
                "scope_generation", "observed_by_receipt_ref"}, "invalid issuance observation fields")
            for name in ("handle_ref", "process_epoch_id", "monotonic_clock_id", "observed_by_receipt_ref"):
                _native_ident(issuance[name])
            for name in ("issued_wall_ns", "issued_monotonic_ns"):
                _public_nanoseconds_v1(issuance[name])
            _public_counter_v1(issuance["scope_generation"], allow_zero=True)
            _native_require(issuance["scope_generation"] == self.source_use_generation
                            and issuance["issued_wall_ns"] >= self.internal_publication_wall_ns
                            and issuance["issued_monotonic_ns"] >= self.internal_publication_monotonic_ns,
                            "issuance predates publication or changes generation")
            object.__setattr__(self, "issuance_observation_or_none", _public_scalar_tree_v1(issuance))


def _public_validate_spine_v1(record: EconomicReceiptEventSpineV1) -> None:
    payload = record.typed_payload
    types = {
        EconomicRecordTypeV1.PUBLIC_SOURCE_USE_CONTROL: (PublicSourceUseOriginalV1, PublicDataSourceUseActionV1),
        EconomicRecordTypeV1.PUBLIC_NATIVE_CAPTURE: (PublicNativeObservationV1,),
        EconomicRecordTypeV1.PUBLIC_NATIVE_PUBLICATION: (PublicPublicationRecordV1,),
    }
    _native_require(type(record.record_type) is EconomicRecordTypeV1
                    and type(payload) in types[record.record_type], "public spine payload mismatch")
    payload.__post_init__()
    _native_require(record.no_effect_flags is NO_EFFECTS_V1, "public spine cannot grant effects")
    _native_require(record.semantic_owner == record.implementation_owner == "QTT_PUBLIC_DATA_SOURCE_USE",
                    "wrong public spine owner")
    if type(payload) is PublicSourceUseOriginalV1:
        schema = "PUBLIC_SOURCE_ORIGINAL_V1"
        aggregate = _public_identity_v1(schema, payload.stream_id)
        identity = _public_identity_v1(schema, payload.stream_id, payload.sequence)
        sequence = payload.sequence
    elif type(payload) is PublicDataSourceUseActionV1:
        schema = "PUBLIC_SOURCE_USE_ACTION_V1"
        aggregate = _public_identity_v1("PUBLIC_SOURCE_ACTION_V1", payload.process_ref)
        identity = _public_identity_v1("PUBLIC_SOURCE_ACTION_V1", payload.process_ref, payload.sequence)
        sequence = payload.sequence
        _native_require(record.effective_at == record.recorded_at == payload.starts_at_utc,
                        "public action spine time mismatch")
    elif type(payload) is PublicNativeObservationV1:
        schema = "PUBLIC_NATIVE_CAPTURE_V1"
        parts = (payload.profile_id.value, payload.source_use_action_ref, payload.capture_session_id, payload.connection_epoch)
        aggregate = _public_identity_v1(schema, *parts)
        identity = _public_identity_v1(schema, *parts, payload.receive_ordinal)
        sequence = payload.receive_ordinal
        _native_require(payload.observation_id == identity, "capture identity differs from original tuple")
    else:
        schema = "PUBLIC_NATIVE_PUBLICATION_V1"
        parts = _public_publication_parts_v1(profile_id=payload.profile_id, scope_ref=payload.scope_ref,
            capture_session_id=payload.capture_session_id, partition_key=payload.partition_key,
            source_epoch_id=payload.source_epoch_id, input_version=payload.input_version)
        aggregate = _public_identity_v1(schema, *parts)
        identity = _public_identity_v1(schema, *parts, payload.partition_ordinal)
        sequence = payload.partition_ordinal
        _native_require(payload.publication_id == identity, "publication identity differs from original tuple")
    _native_require(record.schema_version == schema and record.aggregate_id == aggregate
                    and record.record_id == identity and record.sequence == record.aggregate_version == sequence,
                    "public spine identity/ordinal mismatch")
    _native_require(record.authority_class == "PUBLIC_DATA_CANDIDATE_NO_OPERATING_AUTHORITY",
                    "serialized public data cannot grant operating authority")
    _native_require(len(deterministic_json(record).encode("utf-8")) <= 65536,
                    "complete encoded public receipt exceeds selected envelope bound")


def _public_spine_from_json_v1(text: str) -> EconomicReceiptEventSpineV1:
    """Closed restoration of data candidates; no process token is deserialized."""
    def closed(row, cls):
        _native_require(type(row) is dict and set(row) == {f.name for f in dataclass_fields(cls)},
                        "stored public record has missing or extra fields")
        return dict(row)

    def scope(row):
        value = closed(row, PublicDataSourceUseScopeV1)
        value["profile_id"] = _parse_public_source_profile_v1(value["profile_id"])
        value["budget"] = PublicCaptureBudgetV1(**closed(value["budget"], PublicCaptureBudgetV1))
        for key in ("source_ids", "native_operation_ids", "instrument_ids", "permitted_consumer_ids", "receive_scope_classes"):
            _native_require(type(value[key]) is list, "stored public tuple must be an array")
            value[key] = tuple(value[key])
        return PublicDataSourceUseScopeV1(**value)

    def dates(row, cls):
        value = closed(row, cls)
        for key, item in value.items():
            if key.endswith("_utc") and item is not None:
                _native_require(type(item) is str, "stored UTC must be text")
                value[key] = parse_utc(item, field_name=key)
            if key in {"recheck_triggers", "reviewed_claims", "limitations"}:
                _native_require(type(item) is list, "stored review tuple must be an array")
                value[key] = tuple(item)
        return cls(**value)

    try:
        _native_require(type(text) is str, "stored public receipt must be text")
        value = closed(_native_strict_json(text.encode("utf-8")), EconomicReceiptEventSpineV1)
        record_type = EconomicRecordTypeV1(value["record_type"])
        payload = value["typed_payload"]
        if record_type is EconomicRecordTypeV1.PUBLIC_SOURCE_USE_CONTROL:
            _native_require(type(payload) is dict, "invalid public control storage")
            cls = PublicSourceUseOriginalV1 if payload.get("schema_version") == "PUBLIC_SOURCE_ORIGINAL_V1" else PublicDataSourceUseActionV1
            payload = closed(payload, cls)
            payload["scope"] = scope(payload["scope"])
            if cls is PublicSourceUseOriginalV1:
                if payload["content_or_none"] is not None:
                    payload["content_or_none"] = dates(payload["content_or_none"], SourceUseOriginalContentV1)
            else:
                payload["proof"] = dates(payload["proof"], SourceUseProofV1)
                if payload["review_facts"] is not None:
                    payload["review_facts"] = dates(payload["review_facts"], SourceUseReviewFactsV1)
                payload["original_event_refs"] = tuple(payload["original_event_refs"])
                for key in ("starts_at_utc", "expires_at_utc"):
                    payload[key] = parse_utc(payload[key], field_name=key)
                if payload["capture"] is not None:
                    capture = closed(payload["capture"], PublicCaptureRequestV1)
                    capture["scope"] = scope(capture["scope"])
                    for key in ("source_binding_refs", "requested_operation_ids", "requested_instrument_ids"):
                        _native_require(type(capture[key]) is list, "invalid stored capture tuple")
                        capture[key] = tuple(capture[key])
                    payload["capture"] = PublicCaptureRequestV1(**capture)
        elif record_type in {EconomicRecordTypeV1.PUBLIC_NATIVE_CAPTURE, EconomicRecordTypeV1.PUBLIC_NATIVE_PUBLICATION}:
            cls = PublicNativeObservationV1 if record_type is EconomicRecordTypeV1.PUBLIC_NATIVE_CAPTURE else PublicPublicationRecordV1
            payload = closed(payload, cls)
            payload["profile_id"] = Stage1VenueProfileIdV1(payload["profile_id"])
            for key in ("source_binding_refs",) if cls is PublicNativeObservationV1 else (
                    "candidate_event_refs", "original_observation_refs", "metadata_refs", "continuity_witness_refs"):
                _native_require(type(payload[key]) is list, "invalid stored lineage tuple")
                payload[key] = tuple(payload[key])
        else:
            # Reuse the existing closed PIT registry for native state records.
            # Restoring a record never restores its issuing transaction.
            value["typed_payload"] = _pit_reconstruct_receipt_payload_v1(record_type, payload)
        if record_type in {EconomicRecordTypeV1.PUBLIC_SOURCE_USE_CONTROL,
                           EconomicRecordTypeV1.PUBLIC_NATIVE_CAPTURE, EconomicRecordTypeV1.PUBLIC_NATIVE_PUBLICATION}:
            value["typed_payload"] = cls(**payload)
        value["record_type"] = record_type
        _native_require(value["no_effect_flags"] == json.loads(deterministic_json(NO_EFFECTS_V1)),
                        "stored public record has effect authority")
        value["no_effect_flags"] = NO_EFFECTS_V1
        result = EconomicReceiptEventSpineV1(**value)
        _native_require(deterministic_json(result) == text, "noncanonical stored public receipt")
        return result
    except (ValueError, TypeError, AttributeError, KeyError, UnicodeError) as exc:
        raise PersistenceContractError(ReasonCode.PERSISTENCE_CONFLICT, "invalid stored public receipt") from exc


def _public_observation_spine_v1(*, observation, scope_ref):
    """Build the complete bounded envelope of one already received original."""
    from datetime import timedelta

    _native_require(type(observation) is PublicNativeObservationV1, "untyped original observation")
    observation.__post_init__()
    _native_ident(scope_ref)
    moment = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=observation.received_wall_ns // 1000)
    parts = (observation.profile_id.value, observation.source_use_action_ref,
             observation.capture_session_id, observation.connection_epoch)
    return EconomicReceiptEventSpineV1(
        record_id=observation.observation_id, record_type=EconomicRecordTypeV1.PUBLIC_NATIVE_CAPTURE,
        schema_version="PUBLIC_NATIVE_CAPTURE_V1", semantic_owner="QTT_PUBLIC_DATA_SOURCE_USE",
        implementation_owner="QTT_PUBLIC_DATA_SOURCE_USE", context_ref=scope_ref,
        effective_at=moment, recorded_at=moment,
        causation_id=_public_identity_v1("PUBLIC_RECEIVE_CAUSE_V1", *parts, observation.receive_ordinal),
        correlation_id=_public_identity_v1("PUBLIC_CAPTURE_CORRELATION_V1", *parts),
        traceparent="TRACE::PHASE_A_PUBLIC_RECEIVE", tracestate="PUBLIC_DATA_CANDIDATE",
        sequence=observation.receive_ordinal, aggregate_id=_public_identity_v1("PUBLIC_NATIVE_CAPTURE_V1", *parts),
        aggregate_version=observation.receive_ordinal, authority_class="PUBLIC_DATA_CANDIDATE_NO_OPERATING_AUTHORITY",
        typed_payload=observation)


def _source_action_validate_spine_v1(record: EconomicReceiptEventSpineV1) -> None:
    row = _source_use_fields_v1(record, EconomicReceiptEventSpineV1)
    _source_use_require_v1(type(record.record_type) is EconomicRecordTypeV1
                           and record.record_type is EconomicRecordTypeV1.SOURCE_USE_ATTRIBUTED_ACTION)
    payload = SourceUseAttributedActionV1(**_source_use_fields_v1(record.typed_payload, SourceUseAttributedActionV1))
    for name in ("record_id", "schema_version", "semantic_owner", "implementation_owner", "context_ref",
                 "causation_id", "correlation_id", "traceparent", "tracestate", "aggregate_id", "authority_class"):
        _source_use_text_v1(row[name])
    for value in (record.sequence, record.aggregate_version):
        _source_use_require_v1(type(value) is int and value == payload.sequence)
    _source_use_require_v1(record.schema_version == "SOURCE_USE_ATTRIBUTED_ACTION_V1"
                           and record.semantic_owner == record.implementation_owner == "QTT_SOURCE_USE_POLICY"
                           and record.authority_class == "PROCESS_SCOPED_SOURCE_USE_EVENT"
                           and record.aggregate_id == "SOURCE_ACTION::" + payload.process_ref
                           and record.record_id == f"{record.aggregate_id}::{payload.sequence:020d}")
    _source_use_require_v1(_source_use_utc_v1(record.effective_at) == _source_use_utc_v1(record.recorded_at) == payload.starts_at_utc)
    _source_use_require_v1(record.no_effect_flags is NO_EFFECTS_V1
                           and all(getattr(record.no_effect_flags, field.name) is False for field in dataclass_fields(NoEffectFlagsV1)))
    object.__setattr__(record, "typed_payload", payload)
    _source_use_require_v1(len(deterministic_json(record).encode("utf-8")) <= 65536)


def _source_action_reconstruct_spine_v1(value: object) -> EconomicReceiptEventSpineV1:
    row = _source_use_fields_v1(value, EconomicReceiptEventSpineV1)
    _source_use_require_v1(row["record_type"] is EconomicRecordTypeV1.SOURCE_USE_ATTRIBUTED_ACTION
                           or (row["record_type"] is EconomicRecordTypeV1.PUBLIC_SOURCE_USE_CONTROL
                               and type(row["typed_payload"]) is PublicDataSourceUseActionV1))
    return EconomicReceiptEventSpineV1(**row)


def _source_action_from_storage_v1(value: object, *, record_id: str) -> EconomicReceiptEventSpineV1:
    """Detached strict reconstruction; the operational adapter stores typed rows only."""
    try:
        _source_action_ref_v1(record_id)
        rebuilt = _source_action_reconstruct_spine_v1(value)
        _source_use_require_v1(rebuilt.record_id == record_id)
        return rebuilt
    except (ContractValidationError, AttributeError, TypeError, UnicodeError, RecursionError) as exc:
        raise PersistenceContractError(ReasonCode.PERSISTENCE_CONFLICT, "invalid stored source-use action") from exc


def _source_use_append_disposition_v1(
    record: EconomicReceiptEventSpineV1, head: EconomicReceiptEventSpineV1 | None,
    existing: EconomicReceiptEventSpineV1 | None,
) -> str:
    """Shared serialized transition rule, used by the UOW and direct inserts."""
    def conflict() -> None:
        raise PersistenceContractError(ReasonCode.PERSISTENCE_CONFLICT, "source-use identity or head conflict")

    payload = record.typed_payload
    if head is not None:
        current = head.typed_payload
        if (head.aggregate_id != record.aggregate_id or current.scope != payload.scope
                or current.subject_kind != payload.subject_kind or current.input_class != payload.input_class):
            conflict()
    if existing is not None:
        if (deterministic_json(existing) != deterministic_json(record) or head is None
                or head.sequence < record.sequence or head.recorded_at < record.recorded_at):
            conflict()
        return "EXACT_DUPLICATE"
    if head is None:
        if payload.action != "RECORD" or payload.sequence != 1 or payload.predecessor_record_ref is not None:
            conflict()
    elif (head.typed_payload.action == "WITHDRAW" or payload.sequence != head.sequence + 1
          or payload.predecessor_record_ref != head.record_id or record.recorded_at < head.recorded_at):
        conflict()
    return "APPENDED"


@dataclass(frozen=True, slots=True)
class DurableComputationExecutionReceiptRecordV1:
    record_id: str
    existing_receipt: ComputationExecutionReceiptV1
    execution_context_ref: str
    input_snapshot_ref: str
    input_value_lineage_refs: tuple[str, ...]
    dependency_receipt_refs: tuple[str, ...]
    started_at: datetime | str
    completed_at: datetime | str
    latency_ns: int
    output_unit: str
    output_basis: str
    accounting_class: str
    fallback_used: bool
    warning_codes: tuple[str, ...]
    failure_code: str | None
    consumer_ref: str
    mode_ref: str
    no_order_authority_flag: bool = True

    def __post_init__(self) -> None:
        for name in (
            "record_id", "execution_context_ref", "input_snapshot_ref", "output_unit",
            "output_basis", "accounting_class", "consumer_ref", "mode_ref",
        ):
            _required(getattr(self, name), name)
        if type(self.existing_receipt) is not ComputationExecutionReceiptV1:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "existing_receipt must be exact ComputationExecutionReceiptV1")
        _identifier_tuple(self.input_value_lineage_refs, "input_value_lineage_refs", allow_empty=False)
        _identifier_tuple(self.dependency_receipt_refs, "dependency_receipt_refs")
        _identifier_tuple(self.warning_codes, "warning_codes")
        if self.failure_code is not None:
            _required(self.failure_code, "failure_code")
        if isinstance(self.latency_ns, bool) or not isinstance(self.latency_ns, int) or self.latency_ns < 0:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "latency_ns must be nonnegative integer")
        if type(self.fallback_used) is not bool or self.no_order_authority_flag is not True:
            raise ContractValidationError(ReasonCode.RUNTIME_EFFECT_FORBIDDEN, "receipt must retain no-order authority")
        started = _time(self.started_at, "started_at")
        completed = _time(self.completed_at, "completed_at")
        if completed < started:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "completed_at precedes started_at")
        object.__setattr__(self, "started_at", started)
        object.__setattr__(self, "completed_at", completed)


@dataclass(frozen=True, slots=True)
class ModeSnapshotControlReceiptRecordV1:
    """One typed D control payload carried by the existing receipt spine."""

    control_receipt_id: str
    control_class: ModeSnapshotControlClassV1
    request_id: str
    task_id: str
    principal_id: str
    capability_decision_ref: str
    context_ref: str
    snapshot_candidate_ref_or_explicit_absence: str
    mode_snapshot_decision_ref: str
    transition_proposal_ref: str
    transition_id: str
    source_state: str
    destination_state: str
    target_candidate_version: str
    implementation_pin_refs: tuple[str, ...]
    parameter_value_refs: tuple[str, ...]
    source_epoch_refs: tuple[str, ...]
    predecessor_transition_receipt_refs: tuple[str, ...]
    state_before_refs: tuple[str, ...]
    state_after_refs: tuple[str, ...]
    typed_reason_codes: tuple[ReasonCode, ...]
    fallback_route: str
    owner_review_route: str
    latency_measurement_ref_or_explicit_absence: str
    owner_action_policy_ref: str
    no_mutation_flag: bool = True
    no_activation_flag: bool = True
    no_order_authority_flag: bool = True

    def __post_init__(self) -> None:
        for name in (
            "control_receipt_id",
            "request_id",
            "task_id",
            "principal_id",
            "capability_decision_ref",
            "context_ref",
            "snapshot_candidate_ref_or_explicit_absence",
            "mode_snapshot_decision_ref",
            "transition_proposal_ref",
            "transition_id",
            "source_state",
            "destination_state",
            "target_candidate_version",
            "fallback_route",
            "owner_review_route",
            "latency_measurement_ref_or_explicit_absence",
            "owner_action_policy_ref",
        ):
            _required(getattr(self, name), name)
        if type(self.control_class) is not ModeSnapshotControlClassV1:
            raise ContractValidationError(
                ReasonCode.CONTRACT_OR_TYPE_INVALID,
                "control_class must use the single D control-class enum",
            )
        for name in ("implementation_pin_refs", "parameter_value_refs"):
            _identifier_tuple(getattr(self, name), name)
        _identifier_tuple(
            self.predecessor_transition_receipt_refs,
            "predecessor_transition_receipt_refs",
        )
        for name in ("source_epoch_refs", "state_before_refs", "state_after_refs"):
            _identifier_tuple(getattr(self, name), name, allow_empty=False)
        if (
            not isinstance(self.typed_reason_codes, tuple)
            or not self.typed_reason_codes
            or any(type(reason) is not ReasonCode for reason in self.typed_reason_codes)
            or len(self.typed_reason_codes) != len(set(self.typed_reason_codes))
        ):
            raise ContractValidationError(
                ReasonCode.CONTRACT_OR_TYPE_INVALID,
                "typed_reason_codes must be a nonempty unique ReasonCode tuple",
            )
        if (
            self.no_mutation_flag is not True
            or self.no_activation_flag is not True
            or self.no_order_authority_flag is not True
        ):
            raise ContractValidationError(
                ReasonCode.ORDER_RELEASE_FORBIDDEN,
                "D control receipts must retain no-mutation/no-activation/no-order authority",
            )


def materialize_mode_snapshot_control_receipts(
    result: ModeSnapshotCandidateProposalResultV1,
    *,
    parameter_value_refs: tuple[str, ...],
    effective_at: datetime | str,
    recorded_at: datetime | str,
    traceparent: str,
    tracestate: str,
) -> tuple[EconomicReceiptEventSpineV1, ...]:
    """Materialize only the D stages that were actually executed."""

    if type(result) is not ModeSnapshotCandidateProposalResultV1:
        raise ContractValidationError(
            ReasonCode.CONTRACT_OR_TYPE_INVALID,
            "D receipt materialization requires an exact proposal result",
        )
    _identifier_tuple(parameter_value_refs, "parameter_value_refs")
    decision = result.mode_snapshot_decision
    trace = result.executed_transition_trace
    proposal = trace.final_proposal
    candidate = result.snapshot_candidate_or_explicit_absence
    candidate_ref = (
        candidate.snapshot_candidate_id
        if candidate is not None
        else proposal.target_candidate_ref
        if decision.snapshot_candidate_state is not SnapshotCandidateStateV1.ABSENT
        else "EXPLICIT_ABSENCE"
    )
    implementation_refs = tuple(
        f"{pin.math_spec_id}::{pin.implementation_id}"
        for pin in decision.implementation_pins
    )
    proposal_by_transition_id = {
        row.transition_id: row for row in trace.proposals
    }
    stage_proposals = [
        (ModeSnapshotControlClassV1.MODE_SNAPSHOT_EVALUATION, proposal),
    ]
    if "T08" in proposal_by_transition_id:
        stage_proposals.append(
            (
                ModeSnapshotControlClassV1.SNAPSHOT_CANDIDATE_BUILD,
                proposal_by_transition_id["T08"],
            )
        )
    validation_proposal = next(
        (
            proposal_by_transition_id[transition_id]
            for transition_id in ("T09", "T10")
            if transition_id in proposal_by_transition_id
        ),
        None,
    )
    if validation_proposal is not None:
        stage_proposals.append(
            (
                ModeSnapshotControlClassV1.SNAPSHOT_CANDIDATE_VALIDATION,
                validation_proposal,
            )
        )
    stage_proposal_tuple = tuple(stage_proposals)
    suffix_by_class = {
        ModeSnapshotControlClassV1.MODE_SNAPSHOT_EVALUATION: "EVALUATION",
        ModeSnapshotControlClassV1.SNAPSHOT_CANDIDATE_BUILD: "BUILD",
        ModeSnapshotControlClassV1.SNAPSHOT_CANDIDATE_VALIDATION: "VALIDATION",
    }
    expected_refs = tuple(
        f"MODE-SNAPSHOT-CONTROL::{decision.request_id}::{suffix_by_class[row]}"
        for row, _proposal in stage_proposal_tuple
    )
    if result.control_receipt_refs and result.control_receipt_refs != expected_refs:
        raise ContractValidationError(
            ReasonCode.CONTRACT_OR_TYPE_INVALID,
            "D result/control receipt identities differ from executed stages",
        )
    rows: list[EconomicReceiptEventSpineV1] = []
    from .mode_snapshot_policy import TRANSITION_BY_ID

    for index, (receipt_ref, (control_class, stage_proposal)) in enumerate(
        zip(expected_refs, stage_proposal_tuple, strict=True)
    ):
        stage_rule = TRANSITION_BY_ID[stage_proposal.transition_id]
        payload = ModeSnapshotControlReceiptRecordV1(
            control_receipt_id=receipt_ref,
            control_class=control_class,
            request_id=decision.request_id,
            task_id=decision.task_id,
            principal_id=decision.principal_id,
            capability_decision_ref=decision.capability_decision_ref,
            context_ref=decision.context_ref,
            snapshot_candidate_ref_or_explicit_absence=candidate_ref,
            mode_snapshot_decision_ref=decision.decision_id,
            transition_proposal_ref=stage_proposal.proposal_id,
            transition_id=stage_proposal.transition_id,
            source_state=stage_proposal.source_state,
            destination_state=stage_proposal.destination_state,
            target_candidate_version=stage_proposal.target_candidate_version,
            implementation_pin_refs=implementation_refs,
            parameter_value_refs=parameter_value_refs,
            source_epoch_refs=decision.source_epoch_refs,
            predecessor_transition_receipt_refs=(
                stage_proposal.predecessor_transition_receipt_refs
            ),
            state_before_refs=tuple(
                dict.fromkeys(
                    (
                        stage_proposal.source_state,
                        stage_proposal.expected_owner_state_ref,
                        stage_proposal.source_candidate_ref_or_explicit_absence,
                        *stage_proposal.predecessor_transition_receipt_refs,
                    )
                )
            ),
            state_after_refs=tuple(
                dict.fromkeys(
                    (
                        stage_proposal.destination_state,
                        stage_proposal.target_candidate_ref,
                    )
                )
            ),
            typed_reason_codes=stage_proposal.typed_reason_codes,
            fallback_route=stage_rule.terminal_route,
            owner_review_route=decision.owner_review_route,
            latency_measurement_ref_or_explicit_absence=(
                decision.latency_measurement_ref_or_explicit_absence
            ),
            owner_action_policy_ref=decision.owner_action_policy_ref,
        )
        rows.append(
            EconomicReceiptEventSpineV1(
                record_id=receipt_ref,
                record_type=EconomicRecordTypeV1.MODE_SNAPSHOT_CONTROL,
                schema_version="ST12D_MODE_SNAPSHOT_CONTROL_V1",
                semantic_owner="QKUComputationControlPlaneV1",
                implementation_owner="QKUComputationControlPlaneV1",
                context_ref=decision.context_ref,
                effective_at=effective_at,
                recorded_at=recorded_at,
                causation_id=stage_proposal.causation_id,
                correlation_id=stage_proposal.correlation_id,
                traceparent=traceparent,
                tracestate=tracestate,
                sequence=index,
                aggregate_id=f"MODE-SNAPSHOT::{decision.request_id}",
                aggregate_version=index,
                authority_class="NO_EFFECT_MODE_SNAPSHOT_CONTROL_ONLY",
                typed_payload=payload,
            )
        )
    return tuple(rows)


@dataclass(frozen=True, slots=True)
class TypedEconomicAmountV1:
    amount_text: str
    currency_or_asset: str
    ledger_unit: str
    basis: str
    scale: int
    rounding_policy_ref: str

    def __post_init__(self) -> None:
        for name in ("amount_text", "currency_or_asset", "ledger_unit", "basis", "rounding_policy_ref"):
            _required(getattr(self, name), name)
        _canonical_decimal_text(self.amount_text, "amount_text")
        _require_declared_scale(self.amount_text, self.scale, "amount_text")


@dataclass(frozen=True, slots=True)
class EconomicEventRecordV1:
    economic_event_id: str
    event_class: str
    semantic_owner: str
    aggregate_id: str
    event_sequence: int
    effective_at: datetime | str
    recorded_at: datetime | str
    source_record_refs: tuple[str, ...]
    typed_amounts: tuple[TypedEconomicAmountV1, ...]
    lifecycle_state_before: str
    lifecycle_state_after: str
    authority_class: str

    def __post_init__(self) -> None:
        for name in ("economic_event_id", "event_class", "semantic_owner", "aggregate_id", "lifecycle_state_before", "lifecycle_state_after", "authority_class"):
            _required(getattr(self, name), name)
        if isinstance(self.event_sequence, bool) or not isinstance(self.event_sequence, int) or self.event_sequence < 0:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "event_sequence must be nonnegative integer")
        _identifier_tuple(self.source_record_refs, "source_record_refs")
        if not isinstance(self.typed_amounts, tuple) or any(not isinstance(row, TypedEconomicAmountV1) for row in self.typed_amounts):
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "typed_amounts must contain typed amounts")
        if not self.source_record_refs:
            raise ContractValidationError(ReasonCode.INCOMPLETE_CONTRACT, "economic event source lineage is required")
        if self.event_class not in {"NO_FILL", "PREFLIGHT_BLOCKED", "NO_ECONOMIC_EFFECT", "ORDER_INTENT"} and not self.typed_amounts:
            raise ContractValidationError(ReasonCode.INCOMPLETE_CONTRACT, "economic-effect event requires at least one typed amount")
        if "PROVIDER" in self.authority_class.upper():
            raise ContractValidationError(ReasonCode.CAPABILITY_DENIED, "Tranche C cannot manufacture provider-origin economic truth")
        object.__setattr__(self, "effective_at", _time(self.effective_at, "effective_at"))
        object.__setattr__(self, "recorded_at", _time(self.recorded_at, "recorded_at"))


@dataclass(frozen=True, slots=True)
class ValueLineageNodeV1:
    value_node_id: str
    record_ref: str
    field_id: str
    value_text: str
    value_kind: str
    unit: str
    basis: str
    currency_or_asset: str
    scale: int
    effective_at: datetime | str
    recorded_at: datetime | str
    source_authority_class: str

    def __post_init__(self) -> None:
        for name in ("value_node_id", "record_ref", "field_id", "value_text", "value_kind", "unit", "basis", "currency_or_asset", "source_authority_class"):
            _required(getattr(self, name), name)
        _canonical_decimal_text(self.value_text, "value_text")
        _require_declared_scale(self.value_text, self.scale, "value_text")
        object.__setattr__(self, "effective_at", _time(self.effective_at, "effective_at"))
        object.__setattr__(self, "recorded_at", _time(self.recorded_at, "recorded_at"))


@dataclass(frozen=True, slots=True)
class ValueLineageEdgeV1:
    lineage_edge_id: str
    producer_record_id: str
    producer_field_id: str
    consumer_record_id: str
    consumer_field_id: str
    source_value_text: str
    target_value_text: str
    source_unit: str
    target_unit: str
    source_basis: str
    target_basis: str
    transformation_id: str
    materiality_class: str
    effective_at: datetime | str
    recorded_at: datetime | str
    causation_id: str
    correlation_id: str
    producer_node_id: str
    consumer_node_id: str
    conversion_policy_ref: str

    def __post_init__(self) -> None:
        for name in (
            "lineage_edge_id", "producer_record_id", "producer_field_id", "consumer_record_id",
            "consumer_field_id", "source_value_text", "target_value_text", "source_unit",
            "target_unit", "source_basis", "target_basis", "transformation_id",
            "materiality_class", "causation_id", "correlation_id",
        ):
            _required(getattr(self, name), name)
        _canonical_decimal_text(self.source_value_text, "source_value_text")
        _canonical_decimal_text(self.target_value_text, "target_value_text")
        for name in ("producer_node_id", "consumer_node_id", "conversion_policy_ref"):
            _required(getattr(self, name), name)
        if self.producer_record_id == self.consumer_record_id and self.producer_field_id == self.consumer_field_id:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "lineage self-cycle is forbidden")
        if self.causation_id == self.correlation_id:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "causation and correlation must be distinct")
        transformation_class = VALUE_TRANSFORMATION_REGISTRY_V1.get(self.transformation_id)
        if transformation_class is None:
            raise ContractValidationError(ReasonCode.UNKNOWN_IMPLEMENTATION, "lineage transformation is not centrally registered")
        if transformation_class == "IDENTITY":
            if (
                self.source_value_text != self.target_value_text
                or self.source_unit != self.target_unit
                or self.source_basis != self.target_basis
                or self.conversion_policy_ref != "IDENTITY_NO_CONVERSION"
            ):
                raise ContractValidationError(ReasonCode.UNIT_BASIS_MISMATCH, "identity lineage cannot convert or mutate a value")
        elif transformation_class == "UNIT_CONVERSION" and (
            self.source_unit == self.target_unit or self.source_basis != self.target_basis
        ):
            raise ContractValidationError(ReasonCode.UNIT_BASIS_MISMATCH, "unit conversion lineage must change only the declared unit")
        elif transformation_class == "BASIS_CONVERSION" and (
            self.source_basis == self.target_basis or self.source_unit != self.target_unit
        ):
            raise ContractValidationError(ReasonCode.UNIT_BASIS_MISMATCH, "basis conversion lineage must change only the declared basis")
        object.__setattr__(self, "effective_at", _time(self.effective_at, "effective_at"))
        object.__setattr__(self, "recorded_at", _time(self.recorded_at, "recorded_at"))


@dataclass(frozen=True, slots=True)
class CausalLineageV1:
    causation_id: str
    correlation_id: str
    traceparent: str
    tracestate: str
    linked_record_refs: tuple[str, ...]
    relationship_classes: tuple[str, ...]

    def __post_init__(self) -> None:
        for name in ("causation_id", "correlation_id", "traceparent", "tracestate"):
            _required(getattr(self, name), name)
        if self.causation_id == self.correlation_id or self.traceparent in {self.causation_id, self.correlation_id}:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "trace/correlation/causation identities must remain distinct")
        _identifier_tuple(self.linked_record_refs, "linked_record_refs", allow_empty=False)
        _identifier_tuple(self.relationship_classes, "relationship_classes", allow_empty=False)


@dataclass(frozen=True, slots=True)
class BitemporalLineageV1:
    record_id: str
    effective_at: datetime | str
    recorded_at: datetime | str
    supersedes_ref: str | None = None
    correction_ref: str | None = None
    source_revision_ref: str | None = None

    def __post_init__(self) -> None:
        _required(self.record_id, "record_id")
        for name in ("supersedes_ref", "correction_ref", "source_revision_ref"):
            value = getattr(self, name)
            if value is not None:
                _required(value, name)
        object.__setattr__(self, "effective_at", _time(self.effective_at, "effective_at"))
        object.__setattr__(self, "recorded_at", _time(self.recorded_at, "recorded_at"))


@dataclass(frozen=True, slots=True)
class LineageReconstructionV1:
    reconstruction_id: str
    effective_cutoff: datetime | str
    recorded_cutoff: datetime | str
    aggregate_scope: tuple[str, ...]
    included_record_refs: tuple[str, ...]
    excluded_late_record_refs: tuple[str, ...]
    projection_version: str

    def __post_init__(self) -> None:
        _required(self.reconstruction_id, "reconstruction_id")
        _required(self.projection_version, "projection_version")
        _identifier_tuple(self.aggregate_scope, "aggregate_scope", allow_empty=False)
        _identifier_tuple(self.included_record_refs, "included_record_refs")
        _identifier_tuple(self.excluded_late_record_refs, "excluded_late_record_refs")
        if set(self.included_record_refs) & set(self.excluded_late_record_refs):
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "a record cannot be included and excluded")
        object.__setattr__(self, "effective_cutoff", _time(self.effective_cutoff, "effective_cutoff"))
        object.__setattr__(self, "recorded_cutoff", _time(self.recorded_cutoff, "recorded_cutoff"))


def validate_lineage_acyclic_v1(edges: tuple[ValueLineageEdgeV1, ...]) -> None:
    """Reject a cyclic producer-to-consumer value graph deterministically."""

    adjacency: dict[str, set[str]] = {}
    for edge in edges:
        producer = edge.producer_node_id
        consumer = edge.consumer_node_id
        adjacency.setdefault(producer, set()).add(consumer)
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "value-lineage graph is cyclic")
        if node in visited:
            return
        visiting.add(node)
        for child in sorted(adjacency.get(node, ())):
            visit(child)
        visiting.remove(node)
        visited.add(node)

    for node in sorted(adjacency):
        visit(node)


VALUE_TRANSFORMATION_REGISTRY_V1: Mapping[str, str] = MappingProxyType(
    {
        "IDENTITY": "IDENTITY",
        "EXPLICIT_UNIT_CONVERSION": "UNIT_CONVERSION",
        "EXPLICIT_BASIS_CONVERSION": "BASIS_CONVERSION",
        "QUANTIZATION": "QUANTIZATION",
        **{f"MATH-{number}": "REGISTERED_FORMULA" for number in range(26, 39)},
    }
)


def _st12h_required_text(value: object, name: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or any(ord(character) < 0x20 for character in value)
    ):
        raise ContractValidationError(
            ReasonCode.INVALID_CONTRACT,
            f"{name} must be canonical nonempty text",
        )
    return value


def _st12h_refs(
    value: object,
    name: str,
    *,
    allow_empty: bool = False,
) -> tuple[str, ...]:
    if not isinstance(value, tuple) or (not allow_empty and not value):
        raise ContractValidationError(
            ReasonCode.INVALID_CONTRACT,
            f"{name} must be an immutable ordered tuple",
        )
    for index, item in enumerate(value):
        _st12h_required_text(item, f"{name}[{index}]")
    if len(set(value)) != len(value):
        raise ContractValidationError(
            ReasonCode.INVALID_CONTRACT,
            f"{name} must contain unique values",
        )
    return value


def _st12h_count(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ContractValidationError(
            ReasonCode.INVALID_CONTRACT,
            f"{name} must be an exact nonnegative integer",
        )
    return value


@dataclass(frozen=True, slots=True)
class ST12HReceiptCustodyV1:
    schema_version: str
    terminal_state: str
    reason_code_or_none: ReasonCode | None
    required_reference_ids: tuple[str, ...]
    evaluated_at: datetime
    valid_until: datetime
    custody_state: str
    no_effect_flags: NoEffectFlagsV1

    def __post_init__(self) -> None:
        _st12h_required_text(self.schema_version, "schema_version")
        _st12h_required_text(self.terminal_state, "terminal_state")
        _st12h_required_text(self.custody_state, "custody_state")
        if self.reason_code_or_none is not None and type(self.reason_code_or_none) is not ReasonCode:
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "reason_code_or_none must be an exact ReasonCode or None",
            )
        _st12h_refs(self.required_reference_ids, "required_reference_ids")
        evaluated = parse_utc(self.evaluated_at, field_name="evaluated_at")
        valid_until = parse_utc(self.valid_until, field_name="valid_until")
        if evaluated > valid_until:
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "evaluated_at must not be after valid_until",
            )
        object.__setattr__(self, "evaluated_at", evaluated)
        object.__setattr__(self, "valid_until", valid_until)
        if self.no_effect_flags is not NO_EFFECTS_V1:
            raise ContractValidationError(
                ReasonCode.RUNTIME_EFFECT_FORBIDDEN,
                "receipt custody must use the shared NO_EFFECTS_V1",
            )


@dataclass(frozen=True, slots=True)
class ST12HBackupRestoreReceiptV1(ST12HReceiptCustodyV1):
    receipt_id: str
    stage_id: str
    artifact_refs: tuple[str, ...]
    artifact_member_count: int
    restored_member_count: int
    byte_parity_count: int
    validation_markers: tuple[str, ...]
    repository_copy_count: int
    copied_git_index_count: int
    scratch_logical_bytes: int
    scratch_allocated_bytes: int
    scratch_file_count: int
    cleanup_state: str

    def __post_init__(self) -> None:
        ST12HReceiptCustodyV1.__post_init__(self)
        for name in ("receipt_id", "stage_id", "cleanup_state"):
            _st12h_required_text(getattr(self, name), name)
        _st12h_refs(self.artifact_refs, "artifact_refs")
        _st12h_refs(self.validation_markers, "validation_markers")
        for name in (
            "artifact_member_count",
            "restored_member_count",
            "byte_parity_count",
            "repository_copy_count",
            "copied_git_index_count",
            "scratch_logical_bytes",
            "scratch_allocated_bytes",
            "scratch_file_count",
        ):
            _st12h_count(getattr(self, name), name)
        if not (
            self.artifact_member_count
            == self.restored_member_count
            == self.byte_parity_count
        ):
            raise ContractValidationError(
                ReasonCode.RECONCILIATION_REQUIRED,
                "backup, restore, and byte-parity member counts must agree",
            )
        if self.repository_copy_count != 0 or self.copied_git_index_count != 0:
            raise ContractValidationError(
                ReasonCode.RUNTIME_EFFECT_FORBIDDEN,
                "repository and Git-index copies are forbidden",
            )


@dataclass(frozen=True, slots=True)
class ST12HControlReceiptV1(ST12HReceiptCustodyV1):
    receipt_id: str
    closure_id: str
    control_id: str
    case_id: str
    domain: str
    owner_path: str
    owner_symbol: str
    input_fixture_ref: str
    mutation_operation: str
    control_payload: TypedValueRecordV1
    assertion_results: TypedValueRecordV1
    source_receipt_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        ST12HReceiptCustodyV1.__post_init__(self)
        for name in (
            "receipt_id",
            "closure_id",
            "control_id",
            "case_id",
            "domain",
            "owner_path",
            "owner_symbol",
            "input_fixture_ref",
            "mutation_operation",
        ):
            _st12h_required_text(getattr(self, name), name)
        if type(self.control_payload) is not TypedValueRecordV1 or type(self.assertion_results) is not TypedValueRecordV1:
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "control payload and assertion results must be exact typed records",
            )
        _st12h_refs(
            self.source_receipt_refs,
            "source_receipt_refs",
            allow_empty=True,
        )


@dataclass(frozen=True, slots=True)
class ST12HFinalizationReceiptV1(ST12HReceiptCustodyV1):
    receipt_id: str
    control_id: str
    predecessor_receipt_refs: tuple[str, ...]
    evidence_refs: tuple[str, ...]

    def __post_init__(self) -> None:
        ST12HReceiptCustodyV1.__post_init__(self)
        _st12h_required_text(self.receipt_id, "receipt_id")
        _st12h_required_text(self.control_id, "control_id")
        _st12h_refs(
            self.predecessor_receipt_refs,
            "predecessor_receipt_refs",
            allow_empty=True,
        )
        _st12h_refs(self.evidence_refs, "evidence_refs")


@dataclass(frozen=True, slots=True)
class ST12HPublicationReceiptV1(ST12HReceiptCustodyV1):
    publication_id: str
    artifact_refs: tuple[str, ...]
    validation_receipt_refs: tuple[str, ...]
    independent_audit_receipt_ref: str
    validation_campaign_receipt_ref: str
    completion_denominators: Mapping[str, int]
    active_implementation_path_count: int
    read_only_predecessor_path_count: int
    grouped_test_module_count: int
    grouped_test_function_count: int
    stale_receipt_count: int
    stale_receipt_rejection_count: int
    authority_non_effects: tuple[str, ...]
    next_owner_action: str

    def __post_init__(self) -> None:
        ST12HReceiptCustodyV1.__post_init__(self)
        for name in (
            "publication_id",
            "independent_audit_receipt_ref",
            "validation_campaign_receipt_ref",
            "next_owner_action",
        ):
            _st12h_required_text(getattr(self, name), name)
        _st12h_refs(self.artifact_refs, "artifact_refs")
        _st12h_refs(self.validation_receipt_refs, "validation_receipt_refs")
        _st12h_refs(self.authority_non_effects, "authority_non_effects")
        if len(self.artifact_refs) != 2 or len(self.authority_non_effects) != 15:
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "publication requires exactly two artifacts and fifteen held authorities",
            )
        if not isinstance(self.completion_denominators, Mapping) or not self.completion_denominators:
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "completion_denominators must be a nonempty mapping",
            )
        normalized: dict[str, int] = {}
        for key, value in self.completion_denominators.items():
            _st12h_required_text(key, "completion_denominators.key")
            normalized[key] = _st12h_count(value, f"completion_denominators[{key}]")
        object.__setattr__(
            self,
            "completion_denominators",
            MappingProxyType(dict(sorted(normalized.items()))),
        )
        exact = (
            self.active_implementation_path_count,
            self.read_only_predecessor_path_count,
            self.grouped_test_module_count,
            self.grouped_test_function_count,
            self.stale_receipt_count,
            self.stale_receipt_rejection_count,
        )
        if exact[:4] != (25, 66, 1, 6) or self.stale_receipt_rejection_count < self.stale_receipt_count:
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "publication custody counts or stale-receipt rejection are invalid",
            )


@dataclass(frozen=True, slots=True)
class ST12HValidationCommandReceiptV1(ST12HReceiptCustodyV1):
    receipt_id: str
    campaign_id: str
    command_id: str
    execution_order: int
    command_argv: tuple[str, ...]
    cwd_policy: str
    environment_id: str
    environment_class: str
    started_at: datetime
    finished_at: datetime
    elapsed_seconds: Decimal
    returncode: int
    terminal_marker: str
    stdout_ref: str
    stderr_ref: str
    stdout_line_count: int
    stderr_line_count: int
    tracked_paths_before: tuple[str, ...]
    tracked_paths_after: tuple[str, ...]
    staged_paths_before: tuple[str, ...]
    staged_paths_after: tuple[str, ...]
    ordinary_untracked_paths_before: tuple[str, ...]
    ordinary_untracked_paths_after: tuple[str, ...]
    scratch_logical_bytes: int
    scratch_allocated_bytes: int
    scratch_file_count: int
    attempt_count: int

    def __post_init__(self) -> None:
        ST12HReceiptCustodyV1.__post_init__(self)
        for name in (
            "receipt_id",
            "campaign_id",
            "command_id",
            "cwd_policy",
            "environment_id",
            "environment_class",
            "terminal_marker",
            "stdout_ref",
            "stderr_ref",
        ):
            _st12h_required_text(getattr(self, name), name)
        _st12h_refs(self.command_argv, "command_argv")
        for name in (
            "tracked_paths_before",
            "tracked_paths_after",
            "staged_paths_before",
            "staged_paths_after",
            "ordinary_untracked_paths_before",
            "ordinary_untracked_paths_after",
        ):
            _st12h_refs(getattr(self, name), name, allow_empty=True)
        started = parse_utc(self.started_at, field_name="started_at")
        finished = parse_utc(self.finished_at, field_name="finished_at")
        if started > finished:
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "started_at must not be after finished_at",
            )
        object.__setattr__(self, "started_at", started)
        object.__setattr__(self, "finished_at", finished)
        if type(self.elapsed_seconds) is not Decimal or not self.elapsed_seconds.is_finite() or self.elapsed_seconds < 0:
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "elapsed_seconds must be a finite nonnegative Decimal",
            )
        for name in (
            "execution_order",
            "returncode",
            "stdout_line_count",
            "stderr_line_count",
            "scratch_logical_bytes",
            "scratch_allocated_bytes",
            "scratch_file_count",
            "attempt_count",
        ):
            _st12h_count(getattr(self, name), name)
        if self.execution_order < 1 or self.attempt_count != 1:
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "execution order must be positive and attempt count exact one",
            )


@dataclass(frozen=True, slots=True)
class ST12HValidationCampaignReceiptV1(ST12HReceiptCustodyV1):
    campaign_id: str
    environment_receipt_refs: tuple[str, ...]
    environment_class: str
    command_receipts: tuple[ST12HValidationCommandReceiptV1, ...]
    phase_receipt_refs: tuple[str, ...]
    command_count: int
    pass_count: int
    fail_count: int
    full_campaign_count: int
    scratch_logical_bytes: int
    scratch_allocated_bytes: int
    scratch_file_count: int
    tracked_state_stable: bool
    scratch_budget_pass: bool
    network_policy_pass: bool
    final_custody_state: str

    def __post_init__(self) -> None:
        ST12HReceiptCustodyV1.__post_init__(self)
        _st12h_required_text(self.campaign_id, "campaign_id")
        _st12h_required_text(self.environment_class, "environment_class")
        _st12h_required_text(self.final_custody_state, "final_custody_state")
        _st12h_refs(self.environment_receipt_refs, "environment_receipt_refs")
        _st12h_refs(self.phase_receipt_refs, "phase_receipt_refs")
        if not isinstance(self.command_receipts, tuple) or any(
            type(receipt) is not ST12HValidationCommandReceiptV1
            for receipt in self.command_receipts
        ):
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "command_receipts must contain exact command receipts",
            )
        for name in (
            "command_count",
            "pass_count",
            "fail_count",
            "full_campaign_count",
            "scratch_logical_bytes",
            "scratch_allocated_bytes",
            "scratch_file_count",
        ):
            _st12h_count(getattr(self, name), name)
        if self.command_count != len(self.command_receipts) or self.pass_count + self.fail_count != self.command_count:
            raise ContractValidationError(
                ReasonCode.RECONCILIATION_REQUIRED,
                "campaign command counts do not reconcile",
            )
        if self.full_campaign_count != 1:
            raise ContractValidationError(
                ReasonCode.RESOURCE_BOUND_EXCEEDED,
                "full_campaign_count must be exact one",
            )
        if any(
            type(getattr(self, name)) is not bool or getattr(self, name) is not True
            for name in (
                "tracked_state_stable",
                "scratch_budget_pass",
                "network_policy_pass",
            )
        ):
            raise ContractValidationError(
                ReasonCode.VALIDATION_FAILED,
                "campaign custody and budget flags must be exact true",
            )


_ST12H_SEMANTIC_REVISION_PREFIX = "ST12H-SEMANTIC-REVISION::"
_ST12H_SEMANTIC_VALIDATOR_REVISION = (
    _ST12H_SEMANTIC_REVISION_PREFIX
    + "PR286-POST-PR287-INHERITED-ROW-RECEIPT-CURRENTIZATION-V3"
)
_ST12H_CURRENT_CUSTODY_STATES = frozenset(
    {
        "CURRENT_EXECUTED_VALIDATED",
        "CURRENT_EXECUTED_HELD",
    }
)


def _validate_st12h_receipt_currentness_v1(
    receipt: ST12HReceiptCustodyV1,
    *,
    evaluated_at: datetime,
    required_reference_ids: tuple[str, ...] = (),
) -> None:
    """Reject expired, superseded, mismatched, or pre-correction H receipts."""

    if not isinstance(receipt, ST12HReceiptCustodyV1):
        raise ContractValidationError(
            ReasonCode.INVALID_CONTRACT,
            "receipt currentness requires one typed ST12-H receipt",
        )
    evaluated = parse_utc(evaluated_at, field_name="evaluated_at")
    if evaluated < receipt.evaluated_at:
        raise ContractValidationError(
            ReasonCode.SOURCE_EPOCH_STALE,
            "ST12-H receipt cannot be evaluated before its observed execution time",
        )
    if evaluated > receipt.valid_until:
        raise ContractValidationError(
            ReasonCode.SOURCE_EPOCH_STALE,
            "ST12-H receipt validity expired before evaluation",
        )
    semantic_revisions = tuple(
        reference
        for reference in receipt.required_reference_ids
        if reference.startswith(_ST12H_SEMANTIC_REVISION_PREFIX)
    )
    if semantic_revisions != (_ST12H_SEMANTIC_VALIDATOR_REVISION,):
        raise ContractValidationError(
            ReasonCode.SOURCE_EPOCH_STALE,
            "ST12-H receipt semantic validator revision is not exact-current V3",
        )
    missing = tuple(
        reference
        for reference in required_reference_ids
        if reference not in receipt.required_reference_ids
    )
    if missing:
        raise ContractValidationError(
            ReasonCode.RECONCILIATION_REQUIRED,
            "ST12-H receipt required-reference set is mismatched",
        )
    if receipt.custody_state not in _ST12H_CURRENT_CUSTODY_STATES:
        raise ContractValidationError(
            ReasonCode.SOURCE_EPOCH_STALE,
            f"ST12-H receipt custody is not current: {receipt.custody_state}",
        )


_ST12H_SERIALIZED_FIELD_ORDER: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "ST12H-SERIALIZED-CONTRACT::01": (
            "provider_connection_allowed",
            "private_state_read_allowed",
            "replay_or_paper_execution_allowed",
            "llm_inference_allowed",
            "qpu_execution_allowed",
            "mode_or_allow_activation_allowed",
            "order_release_allowed",
            "capital_mutation_allowed",
        ),
        "ST12H-SERIALIZED-CONTRACT::02": (
            "schema_version",
            "terminal_state",
            "reason_code_or_none",
            "required_reference_ids",
            "evaluated_at",
            "valid_until",
            "custody_state",
            "no_effect_flags",
            "receipt_id",
            "stage_id",
            "artifact_refs",
            "artifact_member_count",
            "restored_member_count",
            "byte_parity_count",
            "validation_markers",
            "repository_copy_count",
            "copied_git_index_count",
            "scratch_logical_bytes",
            "scratch_allocated_bytes",
            "scratch_file_count",
            "cleanup_state",
        ),
        "ST12H-SERIALIZED-CONTRACT::03": (
            "schema_version",
            "terminal_state",
            "reason_code_or_none",
            "required_reference_ids",
            "evaluated_at",
            "valid_until",
            "custody_state",
            "no_effect_flags",
            "receipt_id",
            "closure_id",
            "control_id",
            "case_id",
            "domain",
            "owner_path",
            "owner_symbol",
            "input_fixture_ref",
            "mutation_operation",
            "control_payload",
            "assertion_results",
            "source_receipt_refs",
        ),
        "ST12H-SERIALIZED-CONTRACT::04": (
            "schema_version",
            "terminal_state",
            "reason_code_or_none",
            "required_reference_ids",
            "evaluated_at",
            "valid_until",
            "custody_state",
            "no_effect_flags",
            "receipt_id",
            "control_id",
            "predecessor_receipt_refs",
            "evidence_refs",
        ),
        "ST12H-SERIALIZED-CONTRACT::05": (
            "schema_version",
            "terminal_state",
            "reason_code_or_none",
            "required_reference_ids",
            "evaluated_at",
            "valid_until",
            "custody_state",
            "no_effect_flags",
            "publication_id",
            "artifact_refs",
            "validation_receipt_refs",
            "independent_audit_receipt_ref",
            "validation_campaign_receipt_ref",
            "completion_denominators",
            "active_implementation_path_count",
            "read_only_predecessor_path_count",
            "grouped_test_module_count",
            "grouped_test_function_count",
            "stale_receipt_count",
            "stale_receipt_rejection_count",
            "authority_non_effects",
            "next_owner_action",
        ),
        "ST12H-SERIALIZED-CONTRACT::06": (
            "schema_version",
            "terminal_state",
            "reason_code_or_none",
            "required_reference_ids",
            "evaluated_at",
            "valid_until",
            "custody_state",
            "no_effect_flags",
        ),
        "ST12H-SERIALIZED-CONTRACT::07": (
            "schema_version",
            "handoff_id",
            "tranche",
            "frozen_denominators",
            "final_control_refs",
            "validation_campaign_receipt_ref",
            "publication_receipt_ref",
            "active_implementation_path_count",
            "read_only_predecessor_path_count",
            "grouped_test_module_count",
            "grouped_test_function_count",
            "stale_receipt_count",
            "held_authorities",
            "terminal_state",
            "next_owner_action",
            "no_effect_flags",
        ),
        "ST12H-SERIALIZED-CONTRACT::08": (
            "schema_version",
            "terminal_state",
            "reason_code_or_none",
            "required_reference_ids",
            "evaluated_at",
            "valid_until",
            "custody_state",
            "no_effect_flags",
            "campaign_id",
            "environment_receipt_refs",
            "environment_class",
            "command_receipts",
            "phase_receipt_refs",
            "command_count",
            "pass_count",
            "fail_count",
            "full_campaign_count",
            "scratch_logical_bytes",
            "scratch_allocated_bytes",
            "scratch_file_count",
            "tracked_state_stable",
            "scratch_budget_pass",
            "network_policy_pass",
            "final_custody_state",
        ),
        "ST12H-SERIALIZED-CONTRACT::09": (
            "schema_version",
            "terminal_state",
            "reason_code_or_none",
            "required_reference_ids",
            "evaluated_at",
            "valid_until",
            "custody_state",
            "no_effect_flags",
            "receipt_id",
            "campaign_id",
            "command_id",
            "execution_order",
            "command_argv",
            "cwd_policy",
            "environment_id",
            "environment_class",
            "started_at",
            "finished_at",
            "elapsed_seconds",
            "returncode",
            "terminal_marker",
            "stdout_ref",
            "stderr_ref",
            "stdout_line_count",
            "stderr_line_count",
            "tracked_paths_before",
            "tracked_paths_after",
            "staged_paths_before",
            "staged_paths_after",
            "ordinary_untracked_paths_before",
            "ordinary_untracked_paths_after",
            "scratch_logical_bytes",
            "scratch_allocated_bytes",
            "scratch_file_count",
            "attempt_count",
        ),
        "ST12H-SERIALIZED-CONTRACT::10": (
            "schema_version",
            "tranche",
            "generated_projection_only",
            "master_plan_source_authority",
            "closure_counts",
            "path_counts",
            "parameter_count",
            "math_counts",
            "test_topology",
            "validation_command_count",
            "validation_campaign_phase_count",
            "environment_classes",
            "validation_command_receipt_refs",
            "validation_campaign_receipt_ref",
            "budget_usage",
            "source_currentness_evidence_refs",
            "source_binding_count",
            "stale_receipt_class_count",
            "stale_receipt_rejection_count",
            "backup_restore_stage_count",
            "finalization_control_count",
            "serialized_contract_binding_count",
            "schema_file_count",
            "schema_owner_consumer_binding_count",
            "schema_cardinality_binding_count",
            "reason_code_binding_count",
            "held_authorities",
            "authority_effects",
            "terminal_state",
            "next_owner_action",
        ),
    }
)

_ST12H_NO_EFFECT_FIELD_ORDER = _ST12H_SERIALIZED_FIELD_ORDER[
    "ST12H-SERIALIZED-CONTRACT::01"
]

_ST12H_SERIALIZED_BINDINGS: Mapping[str, tuple[type[object], tuple[str, ...]]] = MappingProxyType(
    {
        "ST12H-SERIALIZED-CONTRACT::01": (
            NoEffectFlagsV1,
            _ST12H_SERIALIZED_FIELD_ORDER["ST12H-SERIALIZED-CONTRACT::01"],
        ),
        "ST12H-SERIALIZED-CONTRACT::02": (
            ST12HBackupRestoreReceiptV1,
            _ST12H_SERIALIZED_FIELD_ORDER["ST12H-SERIALIZED-CONTRACT::02"],
        ),
        "ST12H-SERIALIZED-CONTRACT::03": (
            ST12HControlReceiptV1,
            _ST12H_SERIALIZED_FIELD_ORDER["ST12H-SERIALIZED-CONTRACT::03"],
        ),
        "ST12H-SERIALIZED-CONTRACT::04": (
            ST12HFinalizationReceiptV1,
            _ST12H_SERIALIZED_FIELD_ORDER["ST12H-SERIALIZED-CONTRACT::04"],
        ),
        "ST12H-SERIALIZED-CONTRACT::05": (
            ST12HPublicationReceiptV1,
            _ST12H_SERIALIZED_FIELD_ORDER["ST12H-SERIALIZED-CONTRACT::05"],
        ),
        "ST12H-SERIALIZED-CONTRACT::06": (
            ST12HReceiptCustodyV1,
            _ST12H_SERIALIZED_FIELD_ORDER["ST12H-SERIALIZED-CONTRACT::06"],
        ),
        "ST12H-SERIALIZED-CONTRACT::07": (
            ST12HStep12FinalHandoffV1,
            _ST12H_SERIALIZED_FIELD_ORDER["ST12H-SERIALIZED-CONTRACT::07"],
        ),
        "ST12H-SERIALIZED-CONTRACT::08": (
            ST12HValidationCampaignReceiptV1,
            _ST12H_SERIALIZED_FIELD_ORDER["ST12H-SERIALIZED-CONTRACT::08"],
        ),
        "ST12H-SERIALIZED-CONTRACT::09": (
            ST12HValidationCommandReceiptV1,
            _ST12H_SERIALIZED_FIELD_ORDER["ST12H-SERIALIZED-CONTRACT::09"],
        ),
        "ST12H-SERIALIZED-CONTRACT::10": (
            ST12HValidationCurrentizationOperationsPublicationReportV1,
            _ST12H_SERIALIZED_FIELD_ORDER["ST12H-SERIALIZED-CONTRACT::10"],
        ),
    }
)


def _st12h_decimal_text(value: Decimal) -> str:
    if type(value) is not Decimal or not value.is_finite():
        raise ContractValidationError(
            ReasonCode.INVALID_CONTRACT,
            "Decimal serialization requires a finite exact Decimal",
        )
    return format(value, "f")


def _st12h_datetime_text(value: datetime) -> str:
    parsed = parse_utc(value, field_name="serialized datetime")
    return parsed.isoformat().replace("+00:00", "Z")


def _st12h_typed_value(value: TypedValueV1) -> dict[str, object]:
    if type(value) is not TypedValueV1:
        raise ContractValidationError(
            ReasonCode.INVALID_CONTRACT,
            "typed record contains a non-TypedValueV1 row",
        )
    normalized: object
    if value.kind is TypedValueKindV1.DECIMAL:
        normalized = _st12h_decimal_text(value.value)  # type: ignore[arg-type]
    else:
        normalized = value.value
    return {
        "name": value.name,
        "kind": value.kind.value,
        "value": normalized,
        "unit": value.unit,
        "basis": value.basis,
    }


def _st12h_normalize_serialized_value(value: object) -> object:
    if type(value) in {str, int, bool, float} or value is None:
        return value
    if type(value) is Decimal:
        return _st12h_decimal_text(value)
    if type(value) is datetime:
        return _st12h_datetime_text(value)
    if type(value) is ReasonCode:
        return value.value
    if type(value) is NoEffectFlagsV1:
        if value is not NO_EFFECTS_V1:
            raise ContractValidationError(
                ReasonCode.RUNTIME_EFFECT_FORBIDDEN,
                "only the shared NO_EFFECTS_V1 may be serialized",
            )
        return {name: False for name in _ST12H_NO_EFFECT_FIELD_ORDER}
    if type(value) is TypedValueRecordV1:
        return {"fields": [_st12h_typed_value(item) for item in value.fields]}
    if isinstance(value, tuple):
        return [_st12h_normalize_serialized_value(item) for item in value]
    if isinstance(value, Mapping):
        normalized: dict[str, object] = {}
        for key in sorted(value):
            _st12h_required_text(key, "serialized mapping key")
            normalized[key] = _st12h_count(value[key], f"serialized mapping[{key}]")
        return normalized
    for expected_type, field_order in _ST12H_SERIALIZED_BINDINGS.values():
        if type(value) is expected_type:
            return {
                name: _st12h_normalize_serialized_value(getattr(value, name))
                for name in field_order
            }
    raise ContractValidationError(
        ReasonCode.INVALID_CONTRACT,
        f"no explicit ST12-H serialization transform for {type(value).__name__}",
    )


def serialize_st12h_contract_v1(value: object, *, binding_id: str) -> str:
    """Serialize one of the ten closed ST12-H bindings explicitly."""

    _st12h_required_text(binding_id, "binding_id")
    try:
        expected_type, field_order = _ST12H_SERIALIZED_BINDINGS[binding_id]
    except KeyError as exc:
        raise ContractValidationError(
            ReasonCode.INVALID_CONTRACT,
            f"unknown ST12-H serialized binding {binding_id}",
        ) from exc
    if type(value) is not expected_type:
        raise ContractValidationError(
            ReasonCode.SCHEMA_MISMATCH,
            f"{binding_id} requires exact {expected_type.__name__}",
        )
    if tuple(field.name for field in dataclass_fields(value)) != field_order:
        raise ContractValidationError(
            ReasonCode.SCHEMA_MISMATCH,
            f"{binding_id} field roster or order drifted",
        )
    payload = {
        name: _st12h_normalize_serialized_value(getattr(value, name))
        for name in field_order
    }
    return json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=False,
    )


class PITCommitEvidenceClassV1(StrEnum):
    ADAPTER_CONFIRMED_SYNC_UPPER_BOUND = "ADAPTER_CONFIRMED_SYNC_UPPER_BOUND"
    STORAGE_ASSIGNED_ATOMIC_COMMIT_EVIDENCE = (
        "STORAGE_ASSIGNED_ATOMIC_COMMIT_EVIDENCE"
    )
    COORDINATOR_POST_RETURN_UPPER_BOUND_REFERENCE_ONLY = (
        "COORDINATOR_POST_RETURN_UPPER_BOUND_REFERENCE_ONLY"
    )


def _pit_receipt_text(value: object, name: str) -> str:
    if (
        type(value) is not str
        or not value
        or value != value.strip()
        or any(ord(character) < 0x20 for character in value)
    ):
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
            f"{name} must be canonical nonempty text",
        )
    return value


def _pit_receipt_utc(value: object, name: str) -> datetime:
    if (
        type(value) is not datetime
        or value.tzinfo is None
        or value.utcoffset() is None
        or value.utcoffset().total_seconds() != 0
    ):
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_CLOCK_DOMAIN_MISMATCH,
            f"{name} must be an aware UTC datetime",
        )
    return value.astimezone(UTC)


def _pit_receipt_text_tuple(
    value: object,
    name: str,
    *,
    allow_empty: bool = True,
) -> tuple[str, ...]:
    if type(value) is not tuple or (not allow_empty and not value):
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
            f"{name} must be an exact tuple",
        )
    result = tuple(_pit_receipt_text(item, name) for item in value)
    if len(result) != len(set(result)):
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_CONFLICTING_DUPLICATE,
            f"{name} contains duplicate identities",
        )
    return result


def _pit_receipt_ordinal(value: object, name: str, *, positive: bool) -> int:
    if type(value) is not int or value < (1 if positive else 0):
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
            f"{name} must be an exact {'positive' if positive else 'nonnegative'} integer",
        )
    return value


def _pit_receipt_profile(value: object) -> Stage1VenueProfileIdV1:
    if type(value) is not Stage1VenueProfileIdV1 or value not in {
        Stage1VenueProfileIdV1.GEMINI_TITAN_DIRECT,
        Stage1VenueProfileIdV1.POLYMARKET_US_RETAIL_DIRECT,
        Stage1VenueProfileIdV1.KALSHI_US_DCM_DIRECT,
    }:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCOPE_NOT_SELECTED,
            "profile_id must be an exact selected Stage1VenueProfileIdV1",
        )
    return value


def _pit_receipt_no_effects(value: object) -> None:
    if type(value) is not NoEffectFlagsV1 or value != NO_EFFECTS_V1:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_EFFECT_AUTHORITY_FORBIDDEN,
            "PIT receipt must carry the shared exact NO_EFFECTS_V1",
        )


@dataclass(frozen=True, slots=True)
class PITStorageCommitEvidenceV1:
    adapter_identity: str
    transaction_identity: str
    committed_record_refs: tuple[str, ...]
    commit_evidence_class: PITCommitEvidenceClassV1
    storage_commit_time_utc_or_none: datetime | None
    backend_identity_or_none: str | None
    backend_sequence_or_revision_or_none: int | str | None
    coordinator_post_return_observed_at_utc: datetime
    no_effect_flags: NoEffectFlagsV1 = NO_EFFECTS_V1

    def __post_init__(self) -> None:
        _pit_receipt_text(self.adapter_identity, "adapter_identity")
        _pit_receipt_text(self.transaction_identity, "transaction_identity")
        _pit_receipt_text_tuple(
            self.committed_record_refs,
            "committed_record_refs",
            allow_empty=False,
        )
        if type(self.commit_evidence_class) is not PITCommitEvidenceClassV1:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE,
                "commit_evidence_class must be exact PITCommitEvidenceClassV1",
            )
        observed = _pit_receipt_utc(
            self.coordinator_post_return_observed_at_utc,
            "coordinator_post_return_observed_at_utc",
        )
        object.__setattr__(
            self,
            "coordinator_post_return_observed_at_utc",
            observed,
        )
        if self.storage_commit_time_utc_or_none is not None:
            object.__setattr__(
                self,
                "storage_commit_time_utc_or_none",
                _pit_receipt_utc(
                    self.storage_commit_time_utc_or_none,
                    "storage_commit_time_utc_or_none",
                ),
            )
        if self.backend_identity_or_none is not None:
            _pit_receipt_text(self.backend_identity_or_none, "backend_identity_or_none")
        if isinstance(self.backend_sequence_or_revision_or_none, bool):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE,
                "backend sequence/revision cannot be Boolean",
            )
        if self.backend_sequence_or_revision_or_none is not None and type(
            self.backend_sequence_or_revision_or_none
        ) not in {int, str}:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE,
                "backend sequence/revision must be exact integer, text, or absent",
            )
        if type(self.backend_sequence_or_revision_or_none) is str:
            _pit_receipt_text(
                self.backend_sequence_or_revision_or_none,
                "backend_sequence_or_revision_or_none",
            )
        if (
            type(self.backend_sequence_or_revision_or_none) is int
            and self.backend_sequence_or_revision_or_none < 0
        ):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE,
                "backend sequence/revision integer must be nonnegative",
            )
        if self.commit_evidence_class is (
            PITCommitEvidenceClassV1.STORAGE_ASSIGNED_ATOMIC_COMMIT_EVIDENCE
        ):
            if (
                self.storage_commit_time_utc_or_none is None
                or self.backend_identity_or_none is None
                or self.backend_sequence_or_revision_or_none is None
            ):
                raise PITDataContractErrorV1(
                    PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE,
                    "storage-assigned evidence requires storage time, backend identity, and backend revision",
                )
            if self.storage_commit_time_utc_or_none > observed:
                raise PITDataContractErrorV1(
                    PITReasonCodeV1.PIT_CLOCK_DOMAIN_MISMATCH,
                    "storage commit time cannot follow post-return observation",
                )
        elif (
            self.storage_commit_time_utc_or_none is not None
            or self.backend_identity_or_none is not None
            or self.backend_sequence_or_revision_or_none is not None
        ):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE,
                "coordinator-only evidence cannot claim backend-assigned fields",
            )
        _pit_receipt_no_effects(self.no_effect_flags)


@dataclass(frozen=True, slots=True)
class PITCommitIntentV1:
    intent_id: str
    profile_id: Stage1VenueProfileIdV1
    partition_id: str
    candidate_event_record_id: str
    capture_session_id: str
    connection_epoch: str
    created_at_utc: datetime
    candidate_ordinal_allocated: bool
    validation_receipt_ref: str
    no_effect_flags: NoEffectFlagsV1 = NO_EFFECTS_V1

    def __post_init__(self) -> None:
        _pit_receipt_profile(self.profile_id)
        for name in (
            "intent_id",
            "partition_id",
            "candidate_event_record_id",
            "capture_session_id",
            "connection_epoch",
            "validation_receipt_ref",
        ):
            _pit_receipt_text(getattr(self, name), name)
        object.__setattr__(
            self, "created_at_utc", _pit_receipt_utc(self.created_at_utc, "created_at_utc")
        )
        if type(self.candidate_ordinal_allocated) is not bool or self.candidate_ordinal_allocated:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE,
                "a commit intent must not allocate a committed ordinal",
            )
        _pit_receipt_no_effects(self.no_effect_flags)


def _public_native_candidate_body_v1(value, *, receipt=None):
    """Closed data restoration; this check never issues a publication or permit."""
    from ..market_data_ingest.adapter import (
        PITCanonicalEventCandidateV2, _pit_payload_types_for_event_kind_v2,
        _public_translation_from_storage_v1,
    )

    _native_require(type(value) is dict and set(value) == {"record_type", "candidate", "translation", "transition"}
                    and value["record_type"] == "PIT_PUBLIC_NATIVE_CANDIDATE_V1", "invalid native candidate record closure")
    candidate, transition = value["candidate"], value["transition"]
    _native_require(type(candidate) is dict and set(candidate) == {item.name for item in dataclass_fields(PITCanonicalEventCandidateV2)},
                    "native candidate fields differ from the existing candidate type")
    _native_require(type(transition) is dict and set(transition) == {
        "pre_state_ref_or_none", "post_state_ref", "candidate_ordinal"}, "invalid native candidate transition closure")
    for name in ("pre_state_ref_or_none", "post_state_ref"):
        if transition[name] is not None:
            _pit_receipt_text(transition[name], name)
    _native_require(transition["post_state_ref"] is not None, "native candidate has no predicted post-state")
    _pit_receipt_ordinal(transition["candidate_ordinal"], "candidate_ordinal", positive=True)
    translation = _public_translation_from_storage_v1(value["translation"])
    frame = translation.normalized_frame
    _native_require(translation.stream_disposition["kind"] == "MARKET_DATA", "control is not a native state candidate")
    try:
        kind, depth = PITEventKindV2(candidate["event_kind"]), PITDepthClassV2(candidate["depth_class"])
    except (TypeError, ValueError) as exc:
        raise PITDataContractErrorV1(PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                                     "unknown native candidate kind/depth") from exc
    payload = candidate["payload"]
    _native_require(type(payload) is dict and any(set(payload) == {item.name for item in dataclass_fields(cls)}
                    for cls in _pit_payload_types_for_event_kind_v2(kind)), "native payload has missing or extra typed fields")
    if "event_kind" in payload:
        _native_require(payload["event_kind"] == kind.value, "native payload kind differs")
    expected = dict(profile_id=frame.profile_id.value, raw_frame_ref=frame.frame_id,
        event_record_id=frame.frame_id+"::CANONICAL-EVENT-V2", capture_session_id=frame.capture_session_id,
        connection_epoch=frame.connection_epoch, channel=frame.channel, wire_dialect=frame.wire_dialect,
        process_epoch_id=frame.process_epoch_id, monotonic_clock_id=frame.monotonic_clock_id,
        wall_clock_source_id=frame.wall_clock_source_id, clock_quality_receipt_ref=frame.clock_quality_receipt_ref,
        wall_clock_uncertainty_ns=frame.wall_clock_uncertainty_ns,
        qtt_received_monotonic_ns=frame.qtt_received_monotonic_ns,
        qtt_received_at_utc=json.loads(deterministic_json(frame.qtt_received_at_utc)),
        instrument_id=translation.stream_disposition["instrument_id"],
        event_kind=translation.stream_disposition["event_kind"], schema_version="PIT_CANONICAL_EVENT_V2",
        provider_publication_time_utc_or_none=None)
    _native_require(all(candidate[name] == item for name, item in expected.items())
                    and frame.source_contract_refs == (translation.canonical_contract_ref,) and translation.metadata_refs,
                    "native candidate/translation identity or receive clocks differ")
    for name in ("market_id", "instrument_id", "source_currentization_version", "source_receipt_ref", "rights_receipt_ref"):
        _pit_receipt_text(candidate[name], name)
    for name in ("provider_trade_id_or_none", "provider_subscription_id_or_none"):
        if candidate[name] is not None:
            _pit_receipt_text(candidate[name], name)
    received = _pit_serialized_utc(candidate["qtt_received_at_utc"], "native received")
    parsed = _pit_serialized_utc(candidate["qtt_parse_completed_at_utc"], "native parsed")
    _public_nanoseconds_v1(candidate["qtt_parse_completed_monotonic_ns"])
    _native_require(parsed >= received and candidate["qtt_parse_completed_monotonic_ns"] >= frame.qtt_received_monotonic_ns,
                    "native candidate parse clocks precede receipt")
    event_clock = translation.exact_clock_companion["provider_event_or_none"]
    _native_require(candidate["provider_event_time_utc_or_none"] == (
        None if event_clock is None else json.loads(deterministic_json(parse_utc(
            event_clock["receipt_utc_floor"], field_name="native provider event projection")))),
        "native candidate provider clock differs from exact companion")
    sequence = (candidate["provider_sequence_start_or_none"], candidate["provider_sequence_end_or_none"])
    _native_require((sequence[0] is None) == (sequence[1] is None), "incomplete native provider interval")
    if sequence[0] is not None:
        for number in sequence:
            _public_counter_v1(number, allow_zero=True)
        _native_require(sequence[0] <= sequence[1], "reversed native provider interval")
    for name in ("no_private_state_authority", "no_order_authority", "no_profit_claim", "no_qpu_effect", "no_llm_effect"):
        _native_require(candidate[name] is True, "native candidate cannot carry effect authority")
    _native_require(candidate["no_effect_flags"] == json.loads(deterministic_json(NO_EFFECTS_V1)),
                    "native candidate has invalid no-effect flags")
    if receipt is not None:
        _native_require(candidate["event_record_id"] == receipt.event_record_id
                        and candidate["profile_id"] == receipt.profile_id.value
                        and candidate["capture_session_id"] == receipt.capture_session_id
                        and candidate["connection_epoch"] == receipt.connection_epoch
                        and candidate["source_receipt_ref"] == receipt.source_receipt_ref
                        and candidate["rights_receipt_ref"] == receipt.rights_receipt_ref
                        and transition["candidate_ordinal"] == receipt.committed_event_ordinal,
                        "native candidate differs from its outer PIT receipt")
    return translation


def _public_native_candidate_json_v1(*, candidate, translation, contract, metadata,
        pre_state_ref_or_none, post_state_ref, candidate_ordinal):
    from ..market_data_ingest.adapter import (
        PITCanonicalEventCandidateV2, PublicCanonicalTranslationV1, _public_candidate_from_translation_v1,
    )

    _native_require(type(candidate) is PITCanonicalEventCandidateV2 and type(translation) is PublicCanonicalTranslationV1,
                    "native receipt construction requires exact candidate/translation")
    candidate.__post_init__()
    reconstructed = _public_candidate_from_translation_v1(translation=translation, contract=contract, metadata=metadata,
        parse_completed_at_utc=candidate.qtt_parse_completed_at_utc,
        parse_completed_monotonic_ns=candidate.qtt_parse_completed_monotonic_ns)
    _native_require(deterministic_json(reconstructed) == deterministic_json(candidate),
                    "native candidate differs from the existing decoder")
    text = deterministic_json(dict(record_type="PIT_PUBLIC_NATIVE_CANDIDATE_V1", candidate=candidate,
        translation=translation, transition=dict(pre_state_ref_or_none=pre_state_ref_or_none,
            post_state_ref=post_state_ref, candidate_ordinal=candidate_ordinal)))
    _public_native_candidate_load_v1(text)
    return text


def _public_native_candidate_load_v1(text, *, receipt=None):
    """Bounded closed hydration of the native branch, without generic exemptions."""
    _native_require(type(text) is str, "native candidate JSON must be exact text")
    value = _native_strict_json(text.encode("utf-8"))
    translation = _public_native_candidate_body_v1(value, receipt=receipt)
    canonical = dict(value, translation=translation)
    _native_require(deterministic_json(canonical) == text, "noncanonical native candidate JSON")
    return value, translation


def _public_restore_native_candidate_v1(*, receipt, contract, metadata):
    from ..market_data_ingest.adapter import _public_candidate_from_translation_v1

    _native_require(type(receipt) is PITCanonicalEventReceiptRecordV2, "native restoration requires its exact PIT receipt")
    receipt.__post_init__()
    value, translation = _public_native_candidate_load_v1(receipt.canonical_event_json, receipt=receipt)
    candidate = _public_candidate_from_translation_v1(translation=translation, contract=contract, metadata=metadata,
        parse_completed_at_utc=_pit_serialized_utc(value["candidate"]["qtt_parse_completed_at_utc"], "stored native parsed"),
        parse_completed_monotonic_ns=value["candidate"]["qtt_parse_completed_monotonic_ns"])
    _native_require(deterministic_json(candidate) == deterministic_json(value["candidate"]),
                    "stored native candidate differs after decoder reconstruction")
    return candidate, translation


@dataclass(frozen=True, slots=True)
class PITCanonicalEventReceiptRecordV2:
    record_id: str
    event_record_id: str
    schema_version: str
    profile_id: Stage1VenueProfileIdV1
    partition_id: str
    capture_session_id: str
    connection_epoch: str
    committed_event_ordinal: int
    canonical_event_json: str
    validation_receipt_ref: str
    prior_event_ref_or_none: str | None
    checkpoint_ref_or_none: str | None
    source_receipt_ref: str
    rights_receipt_ref: str
    commit_intent_ref: str
    no_effect_flags: NoEffectFlagsV1 = NO_EFFECTS_V1

    def __post_init__(self) -> None:
        if self.schema_version != "PIT_CANONICAL_EVENT_RECEIPT_RECORD_V2":
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "canonical event receipt schema version is not exact V2",
            )
        _pit_receipt_profile(self.profile_id)
        for name in (
            "record_id",
            "event_record_id",
            "schema_version",
            "partition_id",
            "capture_session_id",
            "connection_epoch",
            "validation_receipt_ref",
            "source_receipt_ref",
            "rights_receipt_ref",
            "commit_intent_ref",
        ):
            _pit_receipt_text(getattr(self, name), name)
        for name in ("prior_event_ref_or_none", "checkpoint_ref_or_none"):
            value = getattr(self, name)
            if value is not None:
                _pit_receipt_text(value, name)
        _pit_receipt_ordinal(
            self.committed_event_ordinal,
            "committed_event_ordinal",
            positive=True,
        )
        _pit_receipt_text(self.canonical_event_json, "canonical_event_json")
        try:
            loaded = safe_json_loads(self.canonical_event_json)
        except SerializationSafetyError as exc:
            native_candidate = _native_strict_json(self.canonical_event_json.encode("utf-8"))
            if type(native_candidate) is dict and native_candidate.get("record_type") == "PIT_PUBLIC_NATIVE_CANDIDATE_V1":
                _public_native_candidate_load_v1(self.canonical_event_json, receipt=self)
                _pit_receipt_no_effects(self.no_effect_flags)
                return
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "canonical_event_json is not safe canonical JSON",
            ) from exc
        if type(loaded) is not dict or deterministic_json(loaded) != self.canonical_event_json:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "canonical_event_json must be exact deterministic object JSON",
            )
        expected_event_keys = {
            "record_type",
            "schema_version",
            "event_record_id",
            "profile_id",
            "market_id",
            "instrument_id",
            "channel",
            "connection_epoch",
            "capture_session_id",
            "raw_frame_ref",
            "committed_event_ordinal",
            "event_kind",
            "wire_dialect",
            "source_currentization_version",
            "provider_sequence_start_or_none",
            "provider_sequence_end_or_none",
            "provider_trade_id_or_none",
            "provider_subscription_id_or_none",
            "payload",
            "depth_class",
            "clocks",
            "pre_state_ref_or_none",
            "post_state_ref",
            "event_disposition",
            "failure_reason_or_none",
            "rights_receipt_ref",
            "source_receipt_ref",
            "commit_completion_ref",
            "prior_event_ref_or_none",
            "checkpoint_ref_or_none",
            "recovery_receipt_ref_or_none",
            "commit_evidence_class",
            "strategy_availability",
            "strategy_unavailability_reason",
            "no_private_state_authority",
            "no_order_authority",
            "no_profit_claim",
            "no_qpu_effect",
            "no_llm_effect",
            "no_effect_flags",
        }
        if set(loaded) != expected_event_keys:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "canonical_event_json key set is not exact",
            )
        clocks = loaded.get("clocks")
        expected_clock_keys = {
            "provider_event_time_utc_or_none",
            "provider_publication_time_utc_or_none",
            "qtt_received_at_utc",
            "qtt_received_monotonic_ns",
            "qtt_parse_completed_at_utc",
            "qtt_parse_completed_monotonic_ns",
            "durable_commit_completed_at_utc",
            "durable_commit_completed_monotonic_ns",
            "strategy_available_at_utc",
            "strategy_available_monotonic_ns",
            "revision_effective_time_utc_or_none",
            "settlement_finality_time_utc_or_none",
            "process_epoch_id",
            "monotonic_clock_id",
            "wall_clock_source_id",
            "clock_quality_receipt_ref",
            "wall_clock_uncertainty_ns",
        }
        if type(clocks) is not dict or set(clocks) != expected_clock_keys:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "canonical_event_json clock key set is not exact",
            )
        for name in (
            "market_id",
            "instrument_id",
            "channel",
            "wire_dialect",
            "source_currentization_version",
            "post_state_ref",
            "commit_completion_ref",
            "raw_frame_ref",
        ):
            _pit_receipt_text(loaded[name], f"canonical_event_json.{name}")
        for name in (
            "provider_trade_id_or_none",
            "provider_subscription_id_or_none",
            "pre_state_ref_or_none",
            "prior_event_ref_or_none",
            "checkpoint_ref_or_none",
            "recovery_receipt_ref_or_none",
        ):
            if loaded[name] is not None:
                _pit_receipt_text(loaded[name], f"canonical_event_json.{name}")
        try:
            PITEventKindV2(loaded["event_kind"])
            PITDepthClassV2(loaded["depth_class"])
        except (TypeError, ValueError) as exc:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "canonical_event_json event/depth discriminator is unknown",
            ) from exc
        sequence_values = (
            loaded["provider_sequence_start_or_none"],
            loaded["provider_sequence_end_or_none"],
        )
        if any(
            value is not None and (type(value) is not int or value < 0)
            for value in sequence_values
        ) or ((sequence_values[0] is None) != (sequence_values[1] is None)):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "canonical_event_json provider range has the wrong exact type",
            )
        if (
            sequence_values[0] is not None
            and sequence_values[0] > sequence_values[1]
        ):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SEQUENCE_GAP,
                "canonical_event_json provider range is reversed",
            )
        if type(loaded["payload"]) is not dict:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "canonical_event_json payload must be an exact typed object",
            )
        _pit_serialized_optional_utc(
            clocks["provider_event_time_utc_or_none"],
            "canonical_event_json.provider_event_time_utc_or_none",
        )
        _pit_serialized_optional_utc(
            clocks["revision_effective_time_utc_or_none"],
            "canonical_event_json.revision_effective_time_utc_or_none",
        )
        _pit_serialized_optional_utc(
            clocks["settlement_finality_time_utc_or_none"],
            "canonical_event_json.settlement_finality_time_utc_or_none",
        )
        if (
            clocks["provider_publication_time_utc_or_none"] is not None
            or clocks["durable_commit_completed_at_utc"] is not None
            or clocks["durable_commit_completed_monotonic_ns"] is not None
            or clocks["strategy_available_at_utc"] is not None
            or clocks["strategy_available_monotonic_ns"] is not None
        ):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE,
                "reference event cannot claim unavailable commit/publication clocks",
            )
        _pit_serialized_utc(
            clocks["qtt_received_at_utc"],
            "canonical_event_json.qtt_received_at_utc",
        )
        _pit_serialized_utc(
            clocks["qtt_parse_completed_at_utc"],
            "canonical_event_json.qtt_parse_completed_at_utc",
        )
        for name in (
            "qtt_received_monotonic_ns",
            "qtt_parse_completed_monotonic_ns",
            "wall_clock_uncertainty_ns",
        ):
            _pit_receipt_ordinal(
                clocks[name],
                f"canonical_event_json.{name}",
                positive=False,
            )
        if (
            clocks["qtt_parse_completed_monotonic_ns"]
            < clocks["qtt_received_monotonic_ns"]
        ):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_CLOCK_DOMAIN_MISMATCH,
                "canonical_event_json parse clock precedes receive clock",
            )
        for name in (
            "process_epoch_id",
            "monotonic_clock_id",
            "wall_clock_source_id",
            "clock_quality_receipt_ref",
        ):
            _pit_receipt_text(clocks[name], f"canonical_event_json.{name}")
        if (
            loaded["failure_reason_or_none"] is not None
            or loaded["commit_evidence_class"]
            != PITCommitEvidenceClassV1.COORDINATOR_POST_RETURN_UPPER_BOUND_REFERENCE_ONLY.value
            or loaded["strategy_availability"] != "UNAVAILABLE"
            or loaded["strategy_unavailability_reason"]
            != PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE.value
        ):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE,
                "reference event overstates completion or strategy availability",
            )
        for name in (
            "no_private_state_authority",
            "no_order_authority",
            "no_profit_claim",
            "no_qpu_effect",
            "no_llm_effect",
        ):
            if loaded[name] is not True:
                raise PITDataContractErrorV1(
                    PITReasonCodeV1.PIT_EFFECT_AUTHORITY_FORBIDDEN,
                    f"canonical_event_json.{name} must be exact true",
                )
        _pit_serialized_no_effects(loaded["no_effect_flags"])
        if loaded.get("event_record_id") != self.event_record_id:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_CONFLICTING_DUPLICATE,
                "event JSON identity does not match the receipt identity",
            )
        if loaded.get("committed_event_ordinal") != self.committed_event_ordinal:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_CONFLICTING_DUPLICATE,
                "event JSON ordinal does not match the receipt ordinal",
            )
        expected_lineage = {
            "record_type": "PIT_CANONICAL_EVENT_REFERENCE_COMPLETED_V2",
            "schema_version": "PIT_CANONICAL_EVENT_V2",
            "profile_id": self.profile_id.value,
            "capture_session_id": self.capture_session_id,
            "connection_epoch": self.connection_epoch,
            "source_receipt_ref": self.source_receipt_ref,
            "rights_receipt_ref": self.rights_receipt_ref,
            "event_disposition": PITEventDispositionV1.COMMITTED.value,
            "prior_event_ref_or_none": self.prior_event_ref_or_none,
            "checkpoint_ref_or_none": self.checkpoint_ref_or_none,
        }
        if any(loaded.get(key) != value for key, value in expected_lineage.items()):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_CONFLICTING_DUPLICATE,
                "event JSON identity, version, disposition, or lineage differs from receipt",
            )
        _pit_receipt_no_effects(self.no_effect_flags)


@dataclass(frozen=True, slots=True)
class CaptureAndGapReceiptV2:
    receipt_id: str
    event_record_id: str
    profile_id: Stage1VenueProfileIdV1
    connection_epoch: str
    provider_identity_or_none: str | None
    pre_state_ref: str
    post_state_ref: str
    event_disposition: PITEventDispositionV1
    continuity_result: PITContinuityStateV3
    integrity_result: PITIntegrityStateV1
    failure_reason_or_none: PITReasonCodeV1 | None
    recovery_required: bool
    commit_completion_ref_or_none: str | None
    no_effect_flags: NoEffectFlagsV1 = NO_EFFECTS_V1

    def __post_init__(self) -> None:
        _pit_receipt_profile(self.profile_id)
        for name in (
            "receipt_id",
            "event_record_id",
            "connection_epoch",
            "pre_state_ref",
            "post_state_ref",
        ):
            _pit_receipt_text(getattr(self, name), name)
        for name in ("provider_identity_or_none", "commit_completion_ref_or_none"):
            value = getattr(self, name)
            if value is not None:
                _pit_receipt_text(value, name)
        for name, enum_type in (
            ("event_disposition", PITEventDispositionV1),
            ("continuity_result", PITContinuityStateV3),
            ("integrity_result", PITIntegrityStateV1),
        ):
            if type(getattr(self, name)) is not enum_type:
                raise PITDataContractErrorV1(
                    PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                    f"{name} has the wrong exact enum type",
                )
        if self.failure_reason_or_none is not None and type(
            self.failure_reason_or_none
        ) is not PITReasonCodeV1:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "failure_reason_or_none has the wrong exact enum type",
            )
        if type(self.recovery_required) is not bool:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "recovery_required must be an exact boolean",
            )
        if self.event_disposition is PITEventDispositionV1.COMMITTED:
            if self.failure_reason_or_none is not None or self.recovery_required:
                raise PITDataContractErrorV1(
                    PITReasonCodeV1.PIT_CONFLICTING_DUPLICATE,
                    "a committed event cannot carry failure/recovery state",
                )
        elif self.failure_reason_or_none is None:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_CAPABILITY_UNAVAILABLE,
                "a noncommitted event requires a specific failure reason",
            )
        _pit_receipt_no_effects(self.no_effect_flags)


@dataclass(frozen=True, slots=True)
class PITCommitCompletionV1:
    completion_id: str
    intent_ref: str
    profile_id: Stage1VenueProfileIdV1
    partition_id: str
    final_event_record_ref: str
    capture_and_gap_receipt_ref: str
    committed_event_ordinal: int
    commit_evidence: PITStorageCommitEvidenceV1
    completed_at_utc: datetime
    recovered_after_crash: bool
    no_effect_flags: NoEffectFlagsV1 = NO_EFFECTS_V1

    def __post_init__(self) -> None:
        _pit_receipt_profile(self.profile_id)
        for name in (
            "completion_id",
            "intent_ref",
            "partition_id",
            "final_event_record_ref",
            "capture_and_gap_receipt_ref",
        ):
            _pit_receipt_text(getattr(self, name), name)
        _pit_receipt_ordinal(
            self.committed_event_ordinal,
            "committed_event_ordinal",
            positive=True,
        )
        if type(self.commit_evidence) is not PITStorageCommitEvidenceV1:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE,
                "commit_evidence must be exact PITStorageCommitEvidenceV1",
            )
        required_refs = {
            self.final_event_record_ref,
            self.capture_and_gap_receipt_ref,
        }
        if (
            set(self.commit_evidence.committed_record_refs) != required_refs
            or len(self.commit_evidence.committed_record_refs) != 2
        ):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE,
                "commit evidence must bind exactly the final event and capture receipt",
            )
        object.__setattr__(
            self,
            "completed_at_utc",
            _pit_receipt_utc(self.completed_at_utc, "completed_at_utc"),
        )
        expected_completion_time = (
            self.commit_evidence.storage_commit_time_utc_or_none
            if self.commit_evidence.commit_evidence_class
            is PITCommitEvidenceClassV1.STORAGE_ASSIGNED_ATOMIC_COMMIT_EVIDENCE
            else self.commit_evidence.coordinator_post_return_observed_at_utc
        )
        if self.completed_at_utc != expected_completion_time:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_CLOCK_DOMAIN_MISMATCH,
                "completion time must equal its exact storage or reference evidence time",
            )
        if type(self.recovered_after_crash) is not bool:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "recovered_after_crash must be an exact boolean",
            )
        _pit_receipt_no_effects(self.no_effect_flags)


@dataclass(frozen=True, slots=True)
class PITAvailabilityReceiptV1:
    receipt_id: str
    profile_id: Stage1VenueProfileIdV1
    partition_id: str
    snapshot_ref: str
    commit_completion_ref: str
    availability: PITAvailabilityStateV2
    reason_or_none: PITReasonCodeV1 | None
    strategy_available_at_utc_or_none: datetime | None
    storage_commit_evidence_ref_or_none: str | None
    published_pointer: bool
    no_effect_flags: NoEffectFlagsV1 = NO_EFFECTS_V1

    def __post_init__(self) -> None:
        _pit_receipt_profile(self.profile_id)
        for name in (
            "receipt_id",
            "partition_id",
            "snapshot_ref",
            "commit_completion_ref",
        ):
            _pit_receipt_text(getattr(self, name), name)
        if self.storage_commit_evidence_ref_or_none is not None:
            _pit_receipt_text(
                self.storage_commit_evidence_ref_or_none,
                "storage_commit_evidence_ref_or_none",
            )
        if type(self.availability) is not PITAvailabilityStateV2:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_CAPABILITY_UNAVAILABLE,
                "availability must be exact PITAvailabilityStateV2",
            )
        if self.reason_or_none is not None and type(
            self.reason_or_none
        ) is not PITReasonCodeV1:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_CAPABILITY_UNAVAILABLE,
                "reason_or_none has the wrong exact type",
            )
        if self.strategy_available_at_utc_or_none is not None:
            object.__setattr__(
                self,
                "strategy_available_at_utc_or_none",
                _pit_receipt_utc(
                    self.strategy_available_at_utc_or_none,
                    "strategy_available_at_utc_or_none",
                ),
            )
        if type(self.published_pointer) is not bool:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_CAPABILITY_UNAVAILABLE,
                "published_pointer must be an exact boolean",
            )
        available_states = {
            PITAvailabilityStateV2.AVAILABLE_CURRENT_STATE,
            PITAvailabilityStateV2.AVAILABLE_CHANGE_LEVEL,
        }
        if self.availability in available_states:
            if (
                self.reason_or_none is not None
                or self.strategy_available_at_utc_or_none is None
                or self.storage_commit_evidence_ref_or_none is None
                or not self.published_pointer
            ):
                raise PITDataContractErrorV1(
                    PITReasonCodeV1.PIT_DURABLE_COMMIT_INCOMPLETE,
                    "available state requires storage evidence and publication time",
                )
        elif (
            self.reason_or_none is None
            or self.strategy_available_at_utc_or_none is not None
            or self.storage_commit_evidence_ref_or_none is not None
            or self.published_pointer
        ):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_CAPABILITY_UNAVAILABLE,
                "unavailable state requires a reason and cannot claim availability evidence",
            )
        _pit_receipt_no_effects(self.no_effect_flags)


@dataclass(frozen=True, slots=True)
class PITCheckpointV1:
    checkpoint_id: str
    profile_id: Stage1VenueProfileIdV1
    market_or_instrument_id: str
    capture_session_id: str
    connection_epoch: str
    wire_dialect: str
    anchor_event_ref: str
    last_completed_event_ordinal: int
    last_provider_range_or_sequence_or_none: str | int | None
    ordered_bid_levels: tuple[tuple[str, str], ...]
    ordered_offer_levels: tuple[tuple[str, str], ...]
    depth_class: PITDepthClassV2
    transport_state: PITTransportStateV1
    anchor_state: PITAnchorStateV1
    continuity_state: PITContinuityStateV3
    integrity_state: PITIntegrityStateV1
    availability_state: PITAvailabilityStateV2
    lifecycle_state: str
    lifecycle_version_ref: str
    settlement_version_ref_or_none: str | None
    source_currentization_receipt_ref: str
    rights_receipt_ref: str
    previous_checkpoint_ref_or_none: str | None
    serializer_version: str
    reconstruction_receipt_ref: str
    no_effect_flags: NoEffectFlagsV1 = NO_EFFECTS_V1

    def __post_init__(self) -> None:
        _pit_receipt_profile(self.profile_id)
        for name in (
            "checkpoint_id",
            "market_or_instrument_id",
            "capture_session_id",
            "connection_epoch",
            "wire_dialect",
            "anchor_event_ref",
            "lifecycle_state",
            "lifecycle_version_ref",
            "source_currentization_receipt_ref",
            "rights_receipt_ref",
            "serializer_version",
            "reconstruction_receipt_ref",
        ):
            _pit_receipt_text(getattr(self, name), name)
        if self.serializer_version != "QKU_DETERMINISTIC_JSON_V1":
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "checkpoint serializer version is not exact",
            )
        for name in (
            "settlement_version_ref_or_none",
            "previous_checkpoint_ref_or_none",
        ):
            value = getattr(self, name)
            if value is not None:
                _pit_receipt_text(value, name)
        _pit_receipt_ordinal(
            self.last_completed_event_ordinal,
            "last_completed_event_ordinal",
            positive=True,
        )
        if isinstance(self.last_provider_range_or_sequence_or_none, bool) or type(
            self.last_provider_range_or_sequence_or_none
        ) not in {str, int, type(None)}:
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "provider range/sequence must be exact text, integer, or absent",
            )
        if type(self.last_provider_range_or_sequence_or_none) is str:
            _pit_receipt_text(
                self.last_provider_range_or_sequence_or_none,
                "last_provider_range_or_sequence_or_none",
            )
        if (
            type(self.last_provider_range_or_sequence_or_none) is int
            and self.last_provider_range_or_sequence_or_none < 0
        ):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                "provider range/sequence integer must be nonnegative",
            )
        for name in ("ordered_bid_levels", "ordered_offer_levels"):
            levels = getattr(self, name)
            if type(levels) is not tuple or any(
                type(level) is not tuple
                or len(level) != 2
                or any(type(value) is not str for value in level)
                for level in levels
            ):
                raise PITDataContractErrorV1(
                    PITReasonCodeV1.PIT_DECIMAL_OR_SCALE_INVALID,
                    f"{name} must contain exact (price, quantity) text pairs",
                )
            prices = []
            for price_text, quantity_text in levels:
                _canonical_decimal_text(price_text, f"{name}.price")
                _canonical_decimal_text(quantity_text, f"{name}.quantity")
                price = exact_decimal(price_text, field_name=name)
                quantity = exact_decimal(quantity_text, field_name=name)
                prices.append(price)
                if quantity <= 0:
                    raise PITDataContractErrorV1(
                        PITReasonCodeV1.PIT_QUANTITY_GRID_INVALID,
                        f"{name} must contain positive retained state quantities",
                    )
            if len(prices) != len(set(prices)):
                raise PITDataContractErrorV1(
                    PITReasonCodeV1.PIT_CONFLICTING_DUPLICATE,
                    f"{name} contains duplicate price identity",
                )
            expected_prices = sorted(
                prices,
                reverse=name == "ordered_bid_levels",
            )
            if prices != expected_prices:
                raise PITDataContractErrorV1(
                    PITReasonCodeV1.PIT_RECONSTRUCTION_DIVERGENCE,
                    f"{name} is not in exact canonical book order",
                )
        if (
            self.profile_id is not Stage1VenueProfileIdV1.KALSHI_US_DCM_DIRECT
            and self.ordered_bid_levels
            and self.ordered_offer_levels
            and exact_decimal(
                self.ordered_bid_levels[0][0], field_name="ordered_bid_levels"
            )
            > exact_decimal(
                self.ordered_offer_levels[0][0],
                field_name="ordered_offer_levels",
            )
        ):
            raise PITDataContractErrorV1(
                PITReasonCodeV1.PIT_BOOK_CROSSED_INVALID,
                "checkpoint book is crossed",
            )
        for name, enum_type in (
            ("depth_class", PITDepthClassV2),
            ("transport_state", PITTransportStateV1),
            ("anchor_state", PITAnchorStateV1),
            ("continuity_state", PITContinuityStateV3),
            ("integrity_state", PITIntegrityStateV1),
            ("availability_state", PITAvailabilityStateV2),
        ):
            if type(getattr(self, name)) is not enum_type:
                raise PITDataContractErrorV1(
                    PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
                    f"{name} has the wrong exact enum type",
                )
        _pit_receipt_no_effects(self.no_effect_flags)


def _pit_serialized_mapping(
    value: object,
    expected_type: type[object],
) -> dict[str, object]:
    if type(value) is not dict:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
            f"serialized {expected_type.__name__} must be an exact object",
        )
    expected_fields = tuple(field.name for field in dataclass_fields(expected_type))
    if len(value) != len(expected_fields) or set(value) != set(expected_fields):
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
            f"serialized {expected_type.__name__} field set is not exact",
        )
    return value


def _pit_serialized_utc(value: object, name: str) -> datetime:
    if type(value) is not str:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_CLOCK_DOMAIN_MISMATCH,
            f"serialized {name} must be canonical UTC text",
        )
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_CLOCK_DOMAIN_MISMATCH,
            f"serialized {name} is not canonical UTC text",
        ) from exc
    if (
        parsed.tzinfo is None
        or parsed.utcoffset() is None
        or parsed.utcoffset().total_seconds() != 0
        or parsed.isoformat() != value
    ):
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_CLOCK_DOMAIN_MISMATCH,
            f"serialized {name} is not exact aware UTC text",
        )
    return parsed.astimezone(UTC)


def _pit_serialized_optional_utc(value: object, name: str) -> datetime | None:
    return None if value is None else _pit_serialized_utc(value, name)


def _pit_serialized_tuple(value: object, name: str) -> tuple[object, ...]:
    if type(value) is not list:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
            f"serialized {name} must be an exact array",
        )
    return tuple(value)


def _pit_serialized_text_pairs(
    value: object,
    name: str,
) -> tuple[tuple[str, str], ...]:
    rows = _pit_serialized_tuple(value, name)
    if any(
        type(row) is not list
        or len(row) != 2
        or any(type(item) is not str for item in row)
        for row in rows
    ):
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
            f"serialized {name} must contain exact two-text arrays",
        )
    return tuple((row[0], row[1]) for row in rows)


def _pit_serialized_no_effects(value: object) -> NoEffectFlagsV1:
    expected = safe_json_loads(deterministic_json(NO_EFFECTS_V1))
    if type(value) is not dict or value != expected:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_EFFECT_AUTHORITY_FORBIDDEN,
            "serialized PIT receipt no-effect flags are not exact",
        )
    return NO_EFFECTS_V1


def _pit_serialized_profile(value: object) -> Stage1VenueProfileIdV1:
    if type(value) is not str:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCOPE_NOT_SELECTED,
            "serialized profile identity must be exact text",
        )
    try:
        profile_id = Stage1VenueProfileIdV1(value)
    except ValueError as exc:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCOPE_NOT_SELECTED,
            "serialized profile identity is unknown",
        ) from exc
    return _pit_receipt_profile(profile_id)


def _pit_serialized_enum(
    enum_type: type[StrEnum],
    value: object,
    name: str,
) -> StrEnum:
    if type(value) is not str:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
            f"serialized {name} must be exact enum text",
        )
    try:
        return enum_type(value)
    except ValueError as exc:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
            f"serialized {name} is not an admitted enum value",
        ) from exc


def _pit_reconstruct_receipt_payload_v1(
    record_type: EconomicRecordTypeV1,
    value: object,
) -> object:
    """Reconstruct one exact PIT receipt payload from deterministic JSON."""

    if type(record_type) is not EconomicRecordTypeV1:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
            "receipt reconstruction requires an exact record discriminator",
        )
    type_by_record = {
        EconomicRecordTypeV1.PIT_COMMIT_INTENT: PITCommitIntentV1,
        EconomicRecordTypeV1.PIT_CANONICAL_EVENT: PITCanonicalEventReceiptRecordV2,
        EconomicRecordTypeV1.PIT_CAPTURE_AND_GAP: CaptureAndGapReceiptV2,
        EconomicRecordTypeV1.PIT_COMMIT_COMPLETION: PITCommitCompletionV1,
        EconomicRecordTypeV1.PIT_AVAILABILITY: PITAvailabilityReceiptV1,
        EconomicRecordTypeV1.PIT_CHECKPOINT: PITCheckpointV1,
    }
    expected_type = type_by_record.get(record_type)
    if expected_type is None:
        raise PITDataContractErrorV1(
            PITReasonCodeV1.PIT_SCHEMA_OR_WIRE_DIALECT_INVALID,
            "record discriminator is not a PIT receipt payload",
        )
    row = _pit_serialized_mapping(value, expected_type)
    common_no_effects = _pit_serialized_no_effects(row["no_effect_flags"])

    if expected_type is PITCommitIntentV1:
        return PITCommitIntentV1(
            intent_id=row["intent_id"],
            profile_id=_pit_serialized_profile(row["profile_id"]),
            partition_id=row["partition_id"],
            candidate_event_record_id=row["candidate_event_record_id"],
            capture_session_id=row["capture_session_id"],
            connection_epoch=row["connection_epoch"],
            created_at_utc=_pit_serialized_utc(row["created_at_utc"], "created_at_utc"),
            candidate_ordinal_allocated=row["candidate_ordinal_allocated"],
            validation_receipt_ref=row["validation_receipt_ref"],
            no_effect_flags=common_no_effects,
        )
    if expected_type is PITCanonicalEventReceiptRecordV2:
        return PITCanonicalEventReceiptRecordV2(
            record_id=row["record_id"],
            event_record_id=row["event_record_id"],
            schema_version=row["schema_version"],
            profile_id=_pit_serialized_profile(row["profile_id"]),
            partition_id=row["partition_id"],
            capture_session_id=row["capture_session_id"],
            connection_epoch=row["connection_epoch"],
            committed_event_ordinal=row["committed_event_ordinal"],
            canonical_event_json=row["canonical_event_json"],
            validation_receipt_ref=row["validation_receipt_ref"],
            prior_event_ref_or_none=row["prior_event_ref_or_none"],
            checkpoint_ref_or_none=row["checkpoint_ref_or_none"],
            source_receipt_ref=row["source_receipt_ref"],
            rights_receipt_ref=row["rights_receipt_ref"],
            commit_intent_ref=row["commit_intent_ref"],
            no_effect_flags=common_no_effects,
        )
    if expected_type is CaptureAndGapReceiptV2:
        return CaptureAndGapReceiptV2(
            receipt_id=row["receipt_id"],
            event_record_id=row["event_record_id"],
            profile_id=_pit_serialized_profile(row["profile_id"]),
            connection_epoch=row["connection_epoch"],
            provider_identity_or_none=row["provider_identity_or_none"],
            pre_state_ref=row["pre_state_ref"],
            post_state_ref=row["post_state_ref"],
            event_disposition=_pit_serialized_enum(
                PITEventDispositionV1, row["event_disposition"], "event_disposition"
            ),
            continuity_result=_pit_serialized_enum(
                PITContinuityStateV3, row["continuity_result"], "continuity_result"
            ),
            integrity_result=_pit_serialized_enum(
                PITIntegrityStateV1, row["integrity_result"], "integrity_result"
            ),
            failure_reason_or_none=(
                None
                if row["failure_reason_or_none"] is None
                else _pit_serialized_enum(
                    PITReasonCodeV1,
                    row["failure_reason_or_none"],
                    "failure_reason_or_none",
                )
            ),
            recovery_required=row["recovery_required"],
            commit_completion_ref_or_none=row["commit_completion_ref_or_none"],
            no_effect_flags=common_no_effects,
        )
    if expected_type is PITCommitCompletionV1:
        evidence_row = _pit_serialized_mapping(
            row["commit_evidence"], PITStorageCommitEvidenceV1
        )
        evidence = PITStorageCommitEvidenceV1(
            adapter_identity=evidence_row["adapter_identity"],
            transaction_identity=evidence_row["transaction_identity"],
            committed_record_refs=tuple(
                _pit_serialized_tuple(
                    evidence_row["committed_record_refs"], "committed_record_refs"
                )
            ),
            commit_evidence_class=_pit_serialized_enum(
                PITCommitEvidenceClassV1,
                evidence_row["commit_evidence_class"],
                "commit_evidence_class",
            ),
            storage_commit_time_utc_or_none=_pit_serialized_optional_utc(
                evidence_row["storage_commit_time_utc_or_none"],
                "storage_commit_time_utc_or_none",
            ),
            backend_identity_or_none=evidence_row["backend_identity_or_none"],
            backend_sequence_or_revision_or_none=evidence_row[
                "backend_sequence_or_revision_or_none"
            ],
            coordinator_post_return_observed_at_utc=_pit_serialized_utc(
                evidence_row["coordinator_post_return_observed_at_utc"],
                "coordinator_post_return_observed_at_utc",
            ),
            no_effect_flags=_pit_serialized_no_effects(
                evidence_row["no_effect_flags"]
            ),
        )
        return PITCommitCompletionV1(
            completion_id=row["completion_id"],
            intent_ref=row["intent_ref"],
            profile_id=_pit_serialized_profile(row["profile_id"]),
            partition_id=row["partition_id"],
            final_event_record_ref=row["final_event_record_ref"],
            capture_and_gap_receipt_ref=row["capture_and_gap_receipt_ref"],
            committed_event_ordinal=row["committed_event_ordinal"],
            commit_evidence=evidence,
            completed_at_utc=_pit_serialized_utc(
                row["completed_at_utc"], "completed_at_utc"
            ),
            recovered_after_crash=row["recovered_after_crash"],
            no_effect_flags=common_no_effects,
        )
    if expected_type is PITAvailabilityReceiptV1:
        return PITAvailabilityReceiptV1(
            receipt_id=row["receipt_id"],
            profile_id=_pit_serialized_profile(row["profile_id"]),
            partition_id=row["partition_id"],
            snapshot_ref=row["snapshot_ref"],
            commit_completion_ref=row["commit_completion_ref"],
            availability=_pit_serialized_enum(
                PITAvailabilityStateV2, row["availability"], "availability"
            ),
            reason_or_none=(
                None
                if row["reason_or_none"] is None
                else _pit_serialized_enum(
                    PITReasonCodeV1, row["reason_or_none"], "reason_or_none"
                )
            ),
            strategy_available_at_utc_or_none=_pit_serialized_optional_utc(
                row["strategy_available_at_utc_or_none"],
                "strategy_available_at_utc_or_none",
            ),
            storage_commit_evidence_ref_or_none=row[
                "storage_commit_evidence_ref_or_none"
            ],
            published_pointer=row["published_pointer"],
            no_effect_flags=common_no_effects,
        )

    return PITCheckpointV1(
        checkpoint_id=row["checkpoint_id"],
        profile_id=_pit_serialized_profile(row["profile_id"]),
        market_or_instrument_id=row["market_or_instrument_id"],
        capture_session_id=row["capture_session_id"],
        connection_epoch=row["connection_epoch"],
        wire_dialect=row["wire_dialect"],
        anchor_event_ref=row["anchor_event_ref"],
        last_completed_event_ordinal=row["last_completed_event_ordinal"],
        last_provider_range_or_sequence_or_none=row[
            "last_provider_range_or_sequence_or_none"
        ],
        ordered_bid_levels=_pit_serialized_text_pairs(
            row["ordered_bid_levels"], "ordered_bid_levels"
        ),
        ordered_offer_levels=_pit_serialized_text_pairs(
            row["ordered_offer_levels"], "ordered_offer_levels"
        ),
        depth_class=_pit_serialized_enum(
            PITDepthClassV2, row["depth_class"], "depth_class"
        ),
        transport_state=_pit_serialized_enum(
            PITTransportStateV1, row["transport_state"], "transport_state"
        ),
        anchor_state=_pit_serialized_enum(
            PITAnchorStateV1, row["anchor_state"], "anchor_state"
        ),
        continuity_state=_pit_serialized_enum(
            PITContinuityStateV3, row["continuity_state"], "continuity_state"
        ),
        integrity_state=_pit_serialized_enum(
            PITIntegrityStateV1, row["integrity_state"], "integrity_state"
        ),
        availability_state=_pit_serialized_enum(
            PITAvailabilityStateV2,
            row["availability_state"],
            "availability_state",
        ),
        lifecycle_state=row["lifecycle_state"],
        lifecycle_version_ref=row["lifecycle_version_ref"],
        settlement_version_ref_or_none=row["settlement_version_ref_or_none"],
        source_currentization_receipt_ref=row[
            "source_currentization_receipt_ref"
        ],
        rights_receipt_ref=row["rights_receipt_ref"],
        previous_checkpoint_ref_or_none=row["previous_checkpoint_ref_or_none"],
        serializer_version=row["serializer_version"],
        reconstruction_receipt_ref=row["reconstruction_receipt_ref"],
        no_effect_flags=common_no_effects,
    )


# F13 informational private-clock representation; no source or commit authority.
_PRIVATE_CLOCK_REFERENCE_REASONS_V1 = frozenset({
    "CLOCK_COMPANION_CLOCKS", "CLOCK_COMPANION_COMMIT_CLASS",
    "CLOCK_COMPANION_ENVELOPE_BUDGET", "CLOCK_COMPANION_EVENT_POINTER",
    "CLOCK_COMPANION_ID_TYPE", "CLOCK_COMPANION_ISSUANCE_ORDER",
    "CLOCK_COMPANION_PROFILE", "CLOCK_COMPANION_PROOF_PRESENCE",
    "CLOCK_COMPANION_RAW_BODY", "CLOCK_COMPANION_RAW_BUDGET",
    "CLOCK_COMPANION_RAW_CLOCK_MISMATCH", "CLOCK_COMPANION_RAW_OBJECT",
    "CLOCK_COMPANION_REFERENCE_ALIAS", "CLOCK_COMPANION_SERIALIZATION",
    "CLOCK_COMPANION_VERSION", "CLOCK_REPLAY_DECISION_REQUIRED",
    "CLOCK_REPLAY_DUPLICATE_KEY", "CLOCK_REPLAY_ENVELOPE",
    "CLOCK_REPLAY_NONCANONICAL", "CLOCK_REPLAY_NONFINITE",
    "CLOCK_REPLAY_RAW_BYTES", "CLOCK_REPLAY_RAW_TYPE",
    "CLOCK_REPLAY_RECORDED_AFTER_CUTOFF", "CLOCK_REPLAY_SCOPE",
    "DUPLICATE_JSON_KEY", "IDENTITY", "JSON", "JSON_BOUND", "JSON_BUDGET",
    "JSON_DEPTH", "JSON_NODES", "NATIVE_FIELDS", "NONFINITE", "NUMBER",
    "NUMBER_BOUND", "PIT_TIME_PROJECTION_MISMATCH", "SURROGATE", "TEXT",
    "UTC_NANOSECONDS",
})


def _private_clock_raise_mapped_error_v1(
    error: ContractValidationError, *, stored: bool = False,
) -> None:
    reason = _native_reference_reason(error, _PRIVATE_CLOCK_REFERENCE_REASONS_V1)
    if reason is None:
        return
    if stored and reason in {
        "NATIVE_FIELDS", "CLOCK_COMPANION_VERSION", "CLOCK_COMPANION_ID_TYPE",
        "CLOCK_COMPANION_CLOCKS", "CLOCK_COMPANION_PROFILE",
        "CLOCK_COMPANION_REFERENCE_ALIAS",
    }:
        raise PersistenceContractError(ReasonCode.SCHEMA_MISMATCH, reason) from error
    if reason == "CLOCK_REPLAY_RAW_BYTES":
        raise PersistenceContractError(ReasonCode.PERSISTENCE_CONFLICT, reason) from error
    if reason in {
        "CLOCK_COMPANION_ISSUANCE_ORDER", "CLOCK_REPLAY_RECORDED_AFTER_CUTOFF",
        "CLOCK_REPLAY_DECISION_REQUIRED",
    }:
        raise PointInTimeError(ReasonCode.POINT_IN_TIME_VIOLATION, reason) from error
    if reason.startswith("JSON") or reason in {
        "DUPLICATE_JSON_KEY", "CLOCK_REPLAY_ENVELOPE", "CLOCK_REPLAY_DUPLICATE_KEY",
        "CLOCK_REPLAY_NONFINITE", "CLOCK_REPLAY_NONCANONICAL",
        "CLOCK_COMPANION_SERIALIZATION", "CLOCK_COMPANION_ENVELOPE_BUDGET",
    }:
        raise SerializationSafetyError(ReasonCode.SERIALIZATION_UNSAFE, reason) from error


def _native_retail_clock_companion(record):
    """Validate exact informational clocks; authenticate no source or witness."""
    try:
        fields = (
            "schema_version", "record_id", "scope", "raw_record_ref", "raw_body_utf8",
            "raw_byte_limit", "provider_event_pointer_or_none", "clock_proof_refs",
            "clocks", "capture_commit_ref", "publication_witness_ref",
            "commit_evidence_class", "issued_at", "issued_monotonic_ns",
        )
        _native_obj(record, fields)
        _native_require(type(record["schema_version"]) is str and record["schema_version"] == "1",
                        "CLOCK_COMPANION_VERSION")
        scope = record["scope"]
        _native_obj(scope, (
            "profile", "ledger_account_ref", "source_binding_ref", "source_context_ref",
            "capture_epoch_ref", "partition_ref",
        ))
        for value in scope.values():
            _native_require(type(value) is str, "CLOCK_COMPANION_ID_TYPE")
            _native_ident(value)
        _native_require(scope["profile"] == "POLYMARKET_US_RETAIL_DIRECT", "CLOCK_COMPANION_PROFILE")
        ids = ("record_id", "raw_record_ref", "capture_commit_ref", "publication_witness_ref")
        for name in ids:
            _native_require(type(record[name]) is str, "CLOCK_COMPANION_ID_TYPE")
            _native_ident(record[name])
        _native_require(len({record[name] for name in ids}) == len(ids), "CLOCK_COMPANION_REFERENCE_ALIAS")
        limit = record["raw_byte_limit"]
        _native_require(type(limit) is int and 0 < limit <= 1048576, "CLOCK_COMPANION_RAW_BUDGET")
        raw = record["raw_body_utf8"]
        _native_require(type(raw) is str and 0 < len(raw) <= limit, "CLOCK_COMPANION_RAW_BODY")
        try:
            raw_bytes = raw.encode("utf-8")
        except UnicodeError as exc:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "CLOCK_COMPANION_RAW_BODY") from exc
        _native_require(len(raw_bytes) <= limit, "CLOCK_COMPANION_RAW_BUDGET")
        parsed = _native_strict_json(raw_bytes, limit)
        _native_require(type(parsed) is dict, "CLOCK_COMPANION_RAW_OBJECT")
        reject_secret_material("raw_body_utf8", parsed)
        proof_names = (
            "provider_publication_time_utc_or_none", "revision_effective_time_utc_or_none",
            "settlement_finality_time_utc_or_none",
        )
        _native_obj(record["clock_proof_refs"], proof_names)
        _native_require(type(record["clocks"]) is dict, "CLOCK_COMPANION_CLOCKS")
        clocks = record["clocks"]
        requirements = {name: False for name in (
            "requires_cross_clock_comparison", "requires_provider_event_time",
            "requires_provider_publication_time", "requires_revision_at_decision",
            "requires_finality_at_decision", "provider_publication_time_is_source_proven",
        )}
        requirements.update(
            maximum_wall_clock_uncertainty_ns_or_none=None,
            required_process_epoch_id_or_none=None, required_monotonic_clock_id_or_none=None,
        )
        requirements["provider_publication_time_is_source_proven"] = (
            record["clock_proof_refs"][proof_names[0]] is not None
        )
        bridge = compose_exact_pit_v3(
            clocks, requirements, decision_time=None, receipt_id=record["record_id"],
        ).to_payload()["companion"]
        for name in proof_names:
            ref = record["clock_proof_refs"][name]
            _native_require((ref is None) == (clocks[name] is None), "CLOCK_COMPANION_PROOF_PRESENCE")
            if ref is not None:
                _native_require(type(ref) is str, "CLOCK_COMPANION_ID_TYPE")
                _native_ident(ref)
                _native_require(ref != record["record_id"], "CLOCK_COMPANION_REFERENCE_ALIAS")
        pointer = record["provider_event_pointer_or_none"]
        event = clocks["provider_event_time_utc_or_none"]
        _native_require((pointer is None) == (event is None), "CLOCK_COMPANION_EVENT_POINTER")
        if pointer is not None:
            _native_require(
                type(pointer) is str and 0 < len(pointer) <= 1024 and pointer.startswith("/"),
                "CLOCK_COMPANION_EVENT_POINTER",
            )
            parts = pointer[1:].split("/")
            _native_require(len(parts) <= 16, "CLOCK_COMPANION_EVENT_POINTER")
            value = parsed
            for part in parts:
                _native_require(re.search(r"~(?![01])", part) is None, "CLOCK_COMPANION_EVENT_POINTER")
                token = part.replace("~1", "/").replace("~0", "~")
                if type(value) is list:
                    _native_require(
                        re.fullmatch(r"0|[1-9][0-9]*", token, re.ASCII) is not None and len(token) <= 10,
                        "CLOCK_COMPANION_EVENT_POINTER",
                    )
                    index = int(token)
                    _native_require(index < len(value), "CLOCK_COMPANION_EVENT_POINTER")
                    value = value[index]
                else:
                    _native_require(type(value) is dict and token in value, "CLOCK_COMPANION_EVENT_POINTER")
                    value = value[token]
            _native_require(type(value) is str and value == event, "CLOCK_COMPANION_RAW_CLOCK_MISMATCH")
        _native_require(
            type(record["commit_evidence_class"]) is str and record["commit_evidence_class"] in (
                "COORDINATOR_POST_RETURN_UPPER_BOUND_REFERENCE_ONLY",
                "STORAGE_ASSIGNED_ATOMIC_COMMIT_EVIDENCE",
            ), "CLOCK_COMPANION_COMMIT_CLASS",
        )
        issued = _native_utc_receipt_pair(record["issued_at"])
        _native_require(
            type(record["issued_monotonic_ns"]) is int
            and record["issued_monotonic_ns"] >= clocks["strategy_available_monotonic_ns"],
            "CLOCK_COMPANION_ISSUANCE_ORDER",
        )
        try:
            canonical = deterministic_json(record)
            encoded = canonical.encode("utf-8")
        except ComputationControlPlaneError:
            raise
        except (ValueError, TypeError, OverflowError, UnicodeError) as exc:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "CLOCK_COMPANION_SERIALIZATION") from exc
        _native_require(len(encoded) <= 8 * limit + 65536, "CLOCK_COMPANION_ENVELOPE_BUDGET")
        return {
            "state": "PRIVATE_CLOCK_PAYLOAD_VALIDATED_NOT_ACCEPTED",
            "canonical_payload_json": canonical, "record_id": record["record_id"],
            "issued_pair": issued, "clock_pairs": bridge["clock_pairs"],
            "raw_byte_count": len(raw_bytes), "source_accepted": False,
            "durable_commit_proven": False, "strategy_availability_proven": False,
            "receipt_emitted": False, "posts_cash": False, "releases_reservation": False,
            "runtime_effect_authorized": False,
        }
    except ContractValidationError as exc:
        _private_clock_raise_mapped_error_v1(exc)
        raise


def _private_clock_body_from_canonical_v1(canonical_payload_json: str) -> dict[str, object]:
    """Revalidate one complete canonical body without applying raw-number bounds."""
    try:
        _native_require(
            type(canonical_payload_json) is str and 0 < len(canonical_payload_json) <= 8 * 1048576 + 65536,
            "CLOCK_REPLAY_ENVELOPE",
        )
        try:
            encoded = canonical_payload_json.encode("utf-8")
        except UnicodeError as exc:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "CLOCK_REPLAY_ENVELOPE") from exc
        _native_require(len(encoded) <= 8 * 1048576 + 65536, "CLOCK_REPLAY_ENVELOPE")

        def unique(items):
            result = {}
            for key, value in items:
                _native_require(key not in result, "CLOCK_REPLAY_DUPLICATE_KEY")
                result[key] = value
            return result

        def nonfinite(_token):
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "CLOCK_REPLAY_NONFINITE")

        try:
            record = json.loads(canonical_payload_json, object_pairs_hook=unique, parse_constant=nonfinite)
        except ComputationControlPlaneError:
            raise
        except (ValueError, RecursionError, UnicodeError) as exc:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "CLOCK_REPLAY_ENVELOPE") from exc
        restored = _native_retail_clock_companion(record)
        _native_require(restored["canonical_payload_json"] == canonical_payload_json, "CLOCK_REPLAY_NONCANONICAL")
        return record
    except ContractValidationError as exc:
        _private_clock_raise_mapped_error_v1(exc)
        raise


def _native_retail_clock_replay(
    canonical_payload_json, *, expected_record_id, expected_scope,
    original_raw_body, requirements, decision_time, recorded_cutoff,
):
    """Check separate exact cutoffs after committed typed reference readback."""
    try:
        record = _private_clock_body_from_canonical_v1(canonical_payload_json)
        _native_require(type(expected_record_id) is str, "CLOCK_REPLAY_SCOPE")
        _native_ident(expected_record_id)
        _native_obj(expected_scope, (
            "profile", "ledger_account_ref", "source_binding_ref", "source_context_ref",
            "capture_epoch_ref", "partition_ref",
        ))
        for value in expected_scope.values():
            _native_require(type(value) is str, "CLOCK_REPLAY_SCOPE")
            _native_ident(value)
        _native_require(
            record["record_id"] == expected_record_id and record["scope"] == expected_scope,
            "CLOCK_REPLAY_SCOPE",
        )
        _native_require(type(original_raw_body) is bytes, "CLOCK_REPLAY_RAW_TYPE")
        _native_require(record["raw_body_utf8"].encode("utf-8") == original_raw_body, "CLOCK_REPLAY_RAW_BYTES")
        issued = _native_utc_receipt_pair(record["issued_at"])
        cutoff = _native_utc_receipt_pair(recorded_cutoff)
        _native_require(
            int(issued["utc_ns_text"]) <= int(cutoff["utc_ns_text"]),
            "CLOCK_REPLAY_RECORDED_AFTER_CUTOFF",
        )
        _native_require(decision_time is not None, "CLOCK_REPLAY_DECISION_REQUIRED")
        checked = compose_exact_pit_v3(
            record["clocks"], requirements, decision_time=decision_time, receipt_id=record["record_id"],
        ).to_payload()["companion"]
        return {
            "state": "EXACT_CLOCK_REPLAY_CHECKED_NOT_ADMISSION", "record_id": record["record_id"],
            "raw_record_ref": record["raw_record_ref"], "scope": copy.deepcopy(record["scope"]),
            "clock_result": checked, "issued_pair": issued, "recorded_cutoff_pair": cutoff,
            "commit_evidence_class": record["commit_evidence_class"], "source_accepted": False,
            "durable_commit_proven": False, "strategy_availability_proven": False,
            "full_pit_v3_admitted": False, "receipt_emitted": False, "posts_cash": False,
            "releases_reservation": False, "runtime_effect_authorized": False,
        }
    except ContractValidationError as exc:
        _private_clock_raise_mapped_error_v1(exc)
        raise


@dataclass(frozen=True, slots=True)
class PrivateObservationClockReceiptV1:
    record_id: str
    canonical_payload_json: str

    def __post_init__(self) -> None:
        _native_require(type(self.record_id) is str, "CLOCK_COMPANION_ID_TYPE")
        _native_ident(self.record_id)
        body = _private_clock_body_from_canonical_v1(self.canonical_payload_json)
        _native_require(self.record_id == body["record_id"], "CLOCK_REPLAY_SCOPE")


def _private_clock_schema_require_v1(value: bool, detail: str) -> None:
    if not value:
        raise PersistenceContractError(ReasonCode.SCHEMA_MISMATCH, detail)


def _private_clock_validate_spine_v1(record: EconomicReceiptEventSpineV1) -> None:
    """Bind only this discriminator to the exact payload, flags and issuance floor."""
    _private_clock_schema_require_v1(
        type(record) is EconomicReceiptEventSpineV1
        and type(record.record_type) is EconomicRecordTypeV1
        and record.record_type is EconomicRecordTypeV1.PRIVATE_OBSERVATION_CLOCK
        and type(record.typed_payload) is PrivateObservationClockReceiptV1
        and type(record.no_effect_flags) is NoEffectFlagsV1,
        "F13_SPINE_TYPES_INVALID",
    )
    try:
        _private_clock_schema_require_v1(
            all(type(getattr(record.no_effect_flags, field.name)) is bool
                and getattr(record.no_effect_flags, field.name) is False
                for field in dataclass_fields(NoEffectFlagsV1)),
            "F13_NO_EFFECT_FLAGS_INVALID",
        )
        payload = record.typed_payload
        _private_clock_schema_require_v1(
            type(payload.record_id) is str and type(payload.canonical_payload_json) is str,
            "F13_PAYLOAD_TYPES_INVALID",
        )
        body = _private_clock_body_from_canonical_v1(payload.canonical_payload_json)
        _private_clock_schema_require_v1(
            type(record.schema_version) is str and record.schema_version == "1"
            and type(record.record_id) is str and record.record_id == payload.record_id == body["record_id"]
            and type(record.aggregate_id) is str and record.aggregate_id == body["scope"]["ledger_account_ref"]
            and type(record.context_ref) is str and record.context_ref == body["scope"]["source_context_ref"],
            "F13_SPINE_IDENTITY_OR_SCOPE_MISMATCH",
        )
        issued_floor = parse_utc(
            _native_utc_receipt_pair(body["issued_at"])["receipt_utc_floor"], field_name="issued_at",
        )
        _private_clock_schema_require_v1(
            all(type(value) is datetime and value.tzinfo is not None
                and value.isoformat() == issued_floor.isoformat()
                for value in (record.effective_at, record.recorded_at)),
            "F13_SPINE_TIME_METADATA_MISMATCH",
        )
    except AttributeError as exc:
        raise PersistenceContractError(ReasonCode.SCHEMA_MISMATCH, "F13_SPINE_FIELDS_MISSING") from exc
    except ContractValidationError as exc:
        _private_clock_raise_mapped_error_v1(exc, stored=True)
        raise


def _private_clock_reconstruct_spine_v1(
    value: object, *, expected_record_id: str,
) -> EconomicReceiptEventSpineV1:
    """Inspect exact stored types before constructing fresh genuine typed records."""
    outer_fields = {field.name for field in dataclass_fields(EconomicReceiptEventSpineV1)}
    flag_fields = {field.name for field in dataclass_fields(NoEffectFlagsV1)}
    payload_fields = {field.name for field in dataclass_fields(PrivateObservationClockReceiptV1)}
    if type(value) is EconomicReceiptEventSpineV1:
        try:
            row = {name: getattr(value, name) for name in outer_fields}
            _private_clock_schema_require_v1(
                type(value.record_type) is EconomicRecordTypeV1
                and value.record_type is EconomicRecordTypeV1.PRIVATE_OBSERVATION_CLOCK
                and type(value.typed_payload) is PrivateObservationClockReceiptV1
                and type(value.no_effect_flags) is NoEffectFlagsV1,
                "F13_STORED_RUNTIME_TYPES_INVALID",
            )
            _private_clock_schema_require_v1(
                all(type(item) is datetime and item.tzinfo is not None
                    for item in (value.effective_at, value.recorded_at)),
                "F13_STORED_TIME_TYPES_INVALID",
            )
            row["record_type"] = value.record_type.value
            row["typed_payload"] = {name: getattr(value.typed_payload, name) for name in payload_fields}
            row["no_effect_flags"] = {name: getattr(value.no_effect_flags, name) for name in flag_fields}
            row["effective_at"] = value.effective_at.isoformat()
            row["recorded_at"] = value.recorded_at.isoformat()
        except AttributeError as exc:
            raise PersistenceContractError(ReasonCode.SCHEMA_MISMATCH, "F13_SPINE_FIELDS_MISSING") from exc
    else:
        _private_clock_schema_require_v1(type(value) is dict, "F13_STORED_ENVELOPE_TYPE_INVALID")
        row = value
    _private_clock_schema_require_v1(set(row) == outer_fields, "F13_STORED_ENVELOPE_FIELDS_INVALID")
    for name in outer_fields - {"sequence", "aggregate_version", "typed_payload", "no_effect_flags"}:
        _private_clock_schema_require_v1(
            type(row[name]) is str and bool(row[name].strip()), "F13_STORED_SCALAR_TYPE_INVALID",
        )
    for name in ("sequence", "aggregate_version"):
        _private_clock_schema_require_v1(
            type(row[name]) is int and row[name] >= 0, "F13_STORED_INTEGER_INVALID",
        )
    _private_clock_schema_require_v1(
        row["record_type"] == "PRIVATE_OBSERVATION_CLOCK" and row["schema_version"] == "1"
        and type(expected_record_id) is str and row["record_id"] == expected_record_id,
        "F13_STORED_DISCRIMINATOR_OR_ID_MISMATCH",
    )
    inner, flags = row["typed_payload"], row["no_effect_flags"]
    _private_clock_schema_require_v1(
        type(inner) is dict and set(inner) == payload_fields
        and all(type(item) is str for item in inner.values()), "F13_STORED_PAYLOAD_INVALID",
    )
    _private_clock_schema_require_v1(
        type(flags) is dict and set(flags) == flag_fields
        and all(type(item) is bool and item is False for item in flags.values()),
        "F13_STORED_NO_EFFECT_FLAGS_INVALID",
    )
    _private_clock_schema_require_v1(
        row["causation_id"] != row["correlation_id"]
        and row["traceparent"] not in {
            row["record_id"], row["aggregate_id"], row["causation_id"], row["correlation_id"],
        }, "F13_STORED_TRACE_IDENTITY_INVALID",
    )
    try:
        body = _private_clock_body_from_canonical_v1(inner["canonical_payload_json"])
        _private_clock_schema_require_v1(
            row["record_id"] == inner["record_id"] == body["record_id"]
            and row["aggregate_id"] == body["scope"]["ledger_account_ref"]
            and row["context_ref"] == body["scope"]["source_context_ref"],
            "F13_STORED_PAYLOAD_BINDING_MISMATCH",
        )
        issued_floor = parse_utc(
            _native_utc_receipt_pair(body["issued_at"])["receipt_utc_floor"], field_name="issued_at",
        )
        _private_clock_schema_require_v1(
            row["effective_at"] == row["recorded_at"] == issued_floor.isoformat(),
            "F13_STORED_TIME_METADATA_MISMATCH",
        )
        rebuilt = EconomicReceiptEventSpineV1(**{
            **row, "record_type": EconomicRecordTypeV1.PRIVATE_OBSERVATION_CLOCK,
            "typed_payload": PrivateObservationClockReceiptV1(**inner),
            "no_effect_flags": NoEffectFlagsV1(**flags),
        })
    except ContractValidationError as exc:
        _private_clock_raise_mapped_error_v1(exc, stored=True)
        raise
    if deterministic_json(rebuilt) != deterministic_json(row):
        raise PersistenceContractError(ReasonCode.PERSISTENCE_CONFLICT, "F13_STORED_CANONICAL_MISMATCH")
    return rebuilt


# F14 seven-route value/evidence conformance; no source or runtime authority.
from fractions import Fraction
from .context import (
    _native_text, _native_utc_nanoseconds, _native_retail_known_v1,
    _native_retail_rows_v1, _native_retail_scalar_v1, _native_retail_nonnegative_v1,
    _native_retail_exact_text_v1,
)
from .serialization import _native_retail_wire_encode_v1, _native_retail_strict_equal_v1


def _native_retail_cursor_step_v1(page, request_cursor, seen_cursors, remaining_requests):
    """Retail activities known-field projection; EOF is traversal only, not cash finality."""
    _native_obj(page, ('activities', 'eof'), ('nextCursor',))
    _native_require(type(page['activities']) is list and type(page['eof']) is bool, 'PAGE')
    _native_require(type(remaining_requests) is int and remaining_requests >= 0, 'BUDGET')
    seen = _native_retail_scalar_v1(seen_cursors, 'ids')
    if request_cursor is not None:
        _native_ident(request_cursor)
        _native_require(request_cursor not in seen, 'CURSOR_REUSE')
    if page['eof']:
        return {'state': 'TRAVERSAL_END_NOT_COVERAGE', 'next': None, 'cash_finality': False}
    nxt = page.get('nextCursor')
    _native_ident(nxt)
    _native_require(nxt != request_cursor and nxt not in seen, 'CURSOR_CYCLE')
    return {'state': 'NEXT_PAGE' if remaining_requests else 'INCOMPLETE_REQUEST_BUDGET', 'next': nxt if remaining_requests else None, 'cash_finality': False}


def _native_retail_position_projection_v1(profile, payload, *, max_rows=10000):
    """Presence-sensitive projection only; no position ledger mutation."""
    if profile == 'POLYMARKET_US_RETAIL_DIRECT':
        _native_require(type(payload) is dict, 'POSITION')
        out = {}
        for f in ('netPosition', 'qtyBought', 'qtySold', 'bodPosition', 'qtyAvailable'):
            precise = f + 'Decimal'
            if precise in payload:
                value = _native_retail_scalar_v1(payload[precise], 'decimal')
                if f in ('qtyBought', 'qtySold'):
                    _native_require(value >= 0, 'NONNEGATIVE')
                out[f] = str(value)
        _native_require('netPosition' in out, 'PRECISE_POSITION_REQUIRED')
        reported = {}
        for f in ('cost', 'realized', 'cashValue'):
            if f in payload:
                reported[f] = {'value': str(_native_retail_money_value_v1(payload[f], 'USD')), 'currency': 'USD'}
        if 'expired' in payload:
            reported['expired'] = _native_retail_scalar_v1(payload['expired'], 'bool')
        if 'updateTime' in payload:
            _native_utc_nanoseconds(payload['updateTime'])
            reported['updateTime'] = payload['updateTime']
        if 'marketMetadata' in payload:
            _native_retail_known_v1(payload['marketMetadata'], ())
            metadata = {}
            for f in ('slug', 'icon', 'title', 'outcome', 'eventSlug'):
                if f not in payload['marketMetadata']:
                    continue
                value = payload['marketMetadata'][f]
                if f in ('slug', 'eventSlug'):
                    _native_ident(value)
                else:
                    _native_require(type(value) is str, 'RETAIL_DIAGNOSTIC_TEXT')
                    _native_retail_wire_encode_v1(value)
                metadata[f] = value
            reported['marketMetadata'] = metadata
        return {'position': out, 'reported_fields': reported, 'rounded_legacy_compared_for_equality': False, 'settlement_final': False, 'runtime_effect_authorized': False, 'cash_posting_proven': False, 'releases_reservation': False}
    raise ContractValidationError(ReasonCode.INVALID_CONTRACT, 'POSITION_PROFILE')


def _native_retail_money_value_v1(value, currency):
    _native_retail_known_v1(value, ('value', 'currency'))
    _native_require(value['currency'] == currency, 'CURRENCY')
    return _native_retail_scalar_v1(value['value'], 'decimal')


def _native_retail_private_v1(kind, payload, request_id, markets, max_rows):
    _native_require(type(kind) is str and kind in ('POSITION', 'BALANCE_SNAPSHOT', 'BALANCE_UPDATE'), 'PRIVATE_VARIANT')
    _native_ident(request_id)
    allowed = set(_native_retail_scalar_v1(markets, 'ids'))
    if kind not in ('BALANCE_SNAPSHOT', 'BALANCE_UPDATE'):
        _native_require(bool(allowed), 'MARKET_SCOPE')
    variants = {'ORDER_SNAPSHOT': ('SUBSCRIPTION_TYPE_ORDER', 'orderSubscriptionSnapshot'), 'ORDER_UPDATE': ('SUBSCRIPTION_TYPE_ORDER', 'orderSubscriptionUpdate'), 'POSITION': ('SUBSCRIPTION_TYPE_POSITION', 'positionSubscription'), 'BALANCE_SNAPSHOT': ('SUBSCRIPTION_TYPE_ACCOUNT_BALANCE', 'accountBalancesSnapshot'), 'BALANCE_UPDATE': ('SUBSCRIPTION_TYPE_ACCOUNT_BALANCE', 'accountBalancesUpdate')}
    _native_require(kind in variants, 'PRIVATE_VARIANT')
    tag, key = variants[kind]
    _native_retail_known_v1(payload, ('requestId', 'subscriptionType', key))
    _native_require(payload['requestId'] == request_id, 'SUBSCRIPTION_SCOPE')
    _native_require(payload['subscriptionType'] == tag or (kind == 'ORDER_SNAPSHOT' and payload['subscriptionType'] == 'SUBSCRIPTION_TYPE_ORDER_SNAPSHOT'), 'SUBSCRIPTION_TYPE')
    _native_require(sum((k in payload for _, k in variants.values())) == 1, 'AMBIGUOUS_PRIVATE_VARIANT')
    v = payload[key]
    _native_require(type(v) is dict, 'PRIVATE_BODY')
    result = {'kind': kind, 'cash_posting_proven': False, 'sequence_proven': False, 'releases_reservation': False}
    if kind == 'POSITION':
        _native_retail_known_v1(v, ('beforePosition', 'afterPosition', 'updateTime', 'entryType'))
        _native_utc_nanoseconds(v['updateTime'])
        _native_ident(v['entryType'])
        before_projection = _native_retail_position_projection_v1('POLYMARKET_US_RETAIL_DIRECT', v['beforePosition'], max_rows=max_rows)
        after_projection = _native_retail_position_projection_v1('POLYMARKET_US_RETAIL_DIRECT', v['afterPosition'], max_rows=max_rows)
        b = before_projection['position']
        a = after_projection['position']
        slugs = []
        for state in (v['beforePosition'], v['afterPosition']):
            metadata = state.get('marketMetadata', {})
            if type(metadata) is dict and 'slug' in metadata:
                slugs.append(_native_ident(metadata['slug']))
        if slugs:
            _native_require((len(allowed) == 1 or len(slugs) == 2) and len(set(slugs)) == 1 and (slugs[0] in allowed), 'MARKET_SCOPE')
            slug = slugs[0]
        else:
            _native_require(len(allowed) == 1, 'MARKET_IDENTITY_UNRESOLVED')
            slug = next(iter(allowed))
        reported = {'entryType': v['entryType'], 'updateTime': v['updateTime']}
        if 'tradeId' in v:
            reported['tradeId'] = _native_ident(v['tradeId'])
        result.update(market=slug, before=b, after=a, before_reported_fields=before_projection['reported_fields'], after_reported_fields=after_projection['reported_fields'], reported_fields=reported, position_delta=_native_retail_exact_text_v1(Fraction(Decimal(a['netPosition'])) - Fraction(Decimal(b['netPosition']))))
    else:

        def balance(b):
            return _native_retail_portfolio_v1('BALANCES', {'balances': [b]}, [], max_rows)['rows'][0]
        if kind == 'BALANCE_SNAPSHOT':
            projected = _native_retail_portfolio_v1('BALANCES', v, [], max_rows)
            result.update(rows=projected['rows'], buying_power_diagnostics=projected['buying_power_diagnostics'])
        else:
            b = _native_retail_known_v1(v.get('balanceChange'), ('beforeBalance', 'afterBalance', 'updateTime', 'entryType'))
            _native_utc_nanoseconds(b['updateTime'])
            _native_ident(b['entryType'])
            before = balance(b['beforeBalance'])
            after = balance(b['afterBalance'])
            _native_require(before['currency'] == after['currency'], 'CURRENCY')
            reported = {'entryType': b['entryType'], 'updateTime': b['updateTime']}
            if 'description' in b:
                _native_require(type(b['description']) is str, 'RETAIL_DIAGNOSTIC_TEXT')
                _native_retail_wire_encode_v1(b['description'])
                reported['description'] = b['description']
            result.update(before=before, after=after, reported_fields=reported, balance_delta=_native_retail_exact_text_v1(Fraction(Decimal(after['currentBalance'])) - Fraction(Decimal(before['currentBalance']))))
    return result


def _native_retail_portfolio_v1(kind, payload, markets, max_rows, *, http_status=None, response_received=True, expected_market=None, request_cursor=None, seen_cursors=(), remaining_requests=0):
    """Retail read projections inside the existing native owner, never ledger writes.

    Shape-only calls omit http_status. Native field absence is not zero; native
    transport, private source acceptance and account identity are separate gates.
    """
    _native_require(type(kind) is str and kind in ('POSITIONS', 'ACTIVITIES', 'BALANCES'), 'RETAIL_READ_KIND')
    _native_retail_rows_v1([], max_rows)
    allowed = set(_native_retail_scalar_v1(markets, 'ids'))
    if expected_market is not None:
        _native_ident(expected_market)
        _native_require(expected_market in allowed, 'MARKET_SCOPE')
    if kind == 'BALANCES':
        _native_require(expected_market is None, 'UNUSED_MARKET_CONTEXT')
    if kind == 'POSITIONS':
        _native_require(bool(allowed), 'MARKET_SCOPE')
    _native_require(type(response_received) is bool, 'BOOLEAN')
    _native_require(type(seen_cursors) in (tuple, list), 'CURSOR_HISTORY')
    _native_require(type(remaining_requests) is int and remaining_requests >= 0, 'BUDGET')
    if kind not in ('POSITIONS', 'ACTIVITIES'):
        _native_require(request_cursor is None and (not seen_cursors) and (remaining_requests == 0), 'UNUSED_PAGE_CONTEXT')
    result = {'kind': kind, 'runtime_effect_authorized': False, 'cash_posting_proven': False, 'releases_reservation': False, 'settlement_final': False, 'coverage_proven': False, 'cash_only_spendable_proven': False, 'automatic_mutation_retry_allowed': False}
    _native_require(response_received is True, 'BOOLEAN')
    if http_status is not None:
        _native_require(type(http_status) is int and http_status == 200, 'UNDOCUMENTED_RETAIL_SUCCESS_STATUS')
        result['http_status'] = http_status
    _native_retail_known_v1(payload, ())
    if kind == 'BALANCES':
        _native_retail_known_v1(payload, ('balances',))
        rows = []
        seen = set()
        withdrawal_count = 0
        for raw in _native_retail_rows_v1(payload['balances'], max_rows):
            _native_retail_known_v1(raw, ('currency', 'currentBalance', 'buyingPower'))
            currency = _native_ident(raw['currency'])
            _native_require(currency not in seen, 'DUPLICATE_ASSET')
            seen.add(currency)
            row = {'currency': currency}
            for field in ('currentBalance', 'buyingPower', 'assetNotional', 'assetAvailable', 'pendingCredit', 'openOrders', 'unsettledFunds', 'marginRequirement', 'balanceReservation'):
                if field in raw:
                    row[field] = str(_native_retail_scalar_v1(raw[field], 'number'))
            if 'lastUpdated' in raw:
                _native_utc_nanoseconds(raw['lastUpdated'])
                row['lastUpdated'] = raw['lastUpdated']
            if 'pendingWithdrawals' in raw:
                withdrawals = []
                ids = set()
                for item in _native_retail_rows_v1(raw['pendingWithdrawals'], max_rows):
                    withdrawal_count += 1
                    _native_require(withdrawal_count <= max_rows, 'TOTAL_WITHDRAWAL_BOUND')
                    _native_retail_known_v1(item, ('id', 'balance'))
                    identity = _native_ident(item['id'])
                    _native_require(identity not in ids, 'DUPLICATE_WITHDRAWAL')
                    ids.add(identity)
                    w = {'id': identity, 'balance': str(_native_retail_scalar_v1(item['balance'], 'number'))}
                    for field in ('name', 'description', 'bankId', 'destinationAccountName'):
                        if field in item:
                            _native_require(type(item[field]) is str, 'RETAIL_DIAGNOSTIC_TEXT')
                            _native_retail_wire_encode_v1(item[field])
                            w[field] = item[field]
                    if 'acknowledged' in item:
                        w['acknowledged'] = _native_retail_scalar_v1(item['acknowledged'], 'bool')
                    if 'creationTime' in item:
                        _native_utc_nanoseconds(item['creationTime'])
                        w['creationTime'] = item['creationTime']
                    withdrawals.append(w)
                row['pendingWithdrawals'] = withdrawals
            rows.append(row)
        diagnostics = []
        for row in rows:
            complete = all((f in row for f in ('assetAvailable', 'openOrders', 'marginRequirement')))
            residual = None
            if complete:
                residual = _native_retail_exact_text_v1(Fraction(Decimal(row['buyingPower'])) - Fraction(Decimal(row['currentBalance'])) - Fraction(Decimal(row['assetAvailable'])) + Fraction(Decimal(row['openOrders'])) + Fraction(Decimal(row['marginRequirement'])))
            diagnostics.append({'currency': row['currency'], 'published_identity_components_complete': complete, 'published_identity_residual': residual, 'is_cash_only_spendable_limit': False})
        result.update(rows=rows, buying_power_diagnostics=diagnostics)
        return result
    field = 'positions' if kind == 'POSITIONS' else 'activities'
    _native_retail_known_v1(payload, (field, 'eof'))
    _native_retail_scalar_v1(payload['eof'], 'bool')
    if 'nextCursor' in payload:
        _native_require(type(payload['nextCursor']) is str, 'CURSOR_TYPE')
        if payload['nextCursor']:
            _native_ident(payload['nextCursor'])
    page = {'activities': [], 'eof': payload['eof']}
    if 'nextCursor' in payload:
        page['nextCursor'] = payload['nextCursor']
    pagination = _native_retail_cursor_step_v1(page, request_cursor, list(seen_cursors), remaining_requests)
    result['pagination'] = pagination
    if 'nextCursor' in payload:
        result['reported_next_cursor'] = payload['nextCursor']
    result['eof'] = payload['eof']
    if kind == 'POSITIONS':
        raw = payload['positions']
        _native_require(type(raw) is dict and len(raw) <= max_rows, 'POSITION_MAP')
        rows = {}
        for slug, value in raw.items():
            _native_ident(slug)
            _native_require(slug in allowed and (expected_market is None or slug == expected_market), 'MARKET_SCOPE')
            projected = _native_retail_position_projection_v1('POLYMARKET_US_RETAIL_DIRECT', value, max_rows=max_rows)
            metadata = projected.get('reported_fields', {}).get('marketMetadata', {})
            if 'slug' in metadata:
                _native_require(metadata['slug'] == slug, 'MARKET_SCOPE')
            rows[slug] = projected
        result['positions'] = rows
        if 'availablePositions' in payload:
            legacy = _native_retail_rows_v1(payload['availablePositions'], max_rows)
            for value in legacy:
                _native_require(type(value) is str and re.fullmatch('-?(?:0|[1-9][0-9]{0,18})', value) is not None, 'LEGACY_INT64')
                _native_require(-2 ** 63 <= int(value) < 2 ** 63, 'LEGACY_INT64')
            result['reported_legacy_available_positions'] = list(legacy)
        result['missing_market_means_zero'] = False
        return result
    rows = []
    seen = set()
    repeated = False
    account_types = ('ACTIVITY_TYPE_ACCOUNT_DEPOSIT', 'ACTIVITY_TYPE_ACCOUNT_ADVANCED_DEPOSIT', 'ACTIVITY_TYPE_ACCOUNT_WITHDRAWAL', 'ACTIVITY_TYPE_TRANSFER', 'ACTIVITY_TYPE_REFERRAL_BONUS', 'ACTIVITY_TYPE_TAKER_FEE_REBATE', 'ACTIVITY_TYPE_LIQUIDITY_PROGRAM')
    trade_states = ('TRADE_STATE_NEW', 'TRADE_STATE_CLEARED', 'TRADE_STATE_BUSTED', 'TRADE_STATE_INFLIGHT', 'TRADE_STATE_PENDING_RISK', 'TRADE_STATE_PENDING_CLEARED', 'TRADE_STATE_REJECTED', 'TRADE_STATE_CLEARING_ACKNOWLEDGED', 'TRADE_STATE_RETRY_REQUEST')
    for raw in _native_retail_rows_v1(payload['activities'], max_rows):
        _native_retail_known_v1(raw, ('type',))
        activity_type = _native_ident(raw['type'])
        _native_require(activity_type in ('ACTIVITY_TYPE_TRADE', 'ACTIVITY_TYPE_POSITION_RESOLUTION', *account_types), 'ACTIVITY_TYPE')
        nested = 'trade' if activity_type == 'ACTIVITY_TYPE_TRADE' else 'positionResolution' if activity_type == 'ACTIVITY_TYPE_POSITION_RESOLUTION' else 'accountBalanceChange'
        _native_require({k for k in ('trade', 'positionResolution', 'accountBalanceChange') if k in raw} == {nested}, 'ACTIVITY_VARIANT')
        item = _native_retail_known_v1(raw[nested], ())
        out = {}
        row = {'type': activity_type}
        if nested == 'trade':
            _native_retail_known_v1(item, ('id', 'marketSlug'))
            out['id'] = _native_ident(item['id'])
            out['marketSlug'] = _native_ident(item['marketSlug'])
            _native_require(out['marketSlug'] in allowed and (expected_market is None or out['marketSlug'] == expected_market), 'MARKET_SCOPE')
            if 'state' in item:
                out['state'] = _native_ident(item['state'])
            if 'qtyDecimal' in item:
                out['qtyDecimal'] = str(_native_retail_nonnegative_v1(item['qtyDecimal']))
            if 'qty' in item:
                _native_require(type(item['qty']) is str, 'LEGACY_QUANTITY_TYPE')
                _native_retail_wire_encode_v1(item['qty'])
                out['qty'] = item['qty']
            if 'isAggressor' in item:
                out['isAggressor'] = _native_retail_scalar_v1(item['isAggressor'], 'bool')
            for f in ('price', 'costBasis', 'realizedPnl'):
                if f in item:
                    value = _native_retail_money_value_v1(item[f], 'USD')
                    if f == 'price':
                        _native_require(0 <= value <= 1, 'UNIT_PAYOUT_TRADE_PRICE_DOMAIN')
                    out[f] = {'value': str(value), 'currency': 'USD'}
            state = out.get('state')
            classification = 'REVERSED_TRADE_RECONCILIATION_REQUIRED' if state == 'TRADE_STATE_BUSTED' else 'CLEARED_TRADE_OBSERVATION_NOT_CASH' if state == 'TRADE_STATE_CLEARED' else 'REJECTED_TRADE_RECONCILIATION_REQUIRED' if state == 'TRADE_STATE_REJECTED' else 'NONFINAL_TRADE_OBSERVATION' if state in trade_states else 'UNKNOWN_TRADE_STATE'
            row.update(trade_state_class=classification, precise_quantity_available='qtyDecimal' in out, requires_prior_trade_reconciliation=state == 'TRADE_STATE_BUSTED', automatically_reverses_ledger=False, creates_additional_fill=False)
            identity = (nested, out['id'])
        elif nested == 'positionResolution':
            _native_retail_known_v1(item, ('marketSlug', 'beforePosition', 'afterPosition', 'updateTime'))
            out['marketSlug'] = _native_ident(item['marketSlug'])
            _native_require(out['marketSlug'] in allowed and (expected_market is None or out['marketSlug'] == expected_market), 'MARKET_SCOPE')
            for f in ('beforePosition', 'afterPosition'):
                out[f] = _native_retail_position_projection_v1('POLYMARKET_US_RETAIL_DIRECT', item[f], max_rows=max_rows)
                meta = out[f].get('reported_fields', {}).get('marketMetadata', {})
                if 'slug' in meta:
                    _native_require(meta['slug'] == out['marketSlug'], 'MARKET_SCOPE')
            if 'tradeId' in item:
                out['tradeId'] = _native_ident(item['tradeId'])
            if 'side' in item:
                out['side'] = _native_ident(item['side'])
            row['position_delta'] = _native_retail_exact_text_v1(Fraction(Decimal(out['afterPosition']['position']['netPosition'])) - Fraction(Decimal(out['beforePosition']['position']['netPosition'])))
            row['account_payout_computed'] = False
            identity = (nested, out['marketSlug'], out.get('tradeId'), item['updateTime'])
        else:
            _native_retail_known_v1(item, ('transactionId',))
            out['transactionId'] = _native_ident(item['transactionId'])
            _native_require('transactions' not in item, 'RETAIL_ACCOUNT_CHANGE_SCHEMA_CONFLICT')
            if 'status' in item:
                out['status'] = _native_ident(item['status'])
            if 'amount' in item:
                value = _native_retail_money_value_v1(item['amount'], 'USD')
                out['amount'] = {'value': str(value), 'currency': 'USD'}
            _native_require(expected_market is None, 'MARKET_FILTER_ACCOUNT_ACTIVITY_CONFLICT')
            row.update(native_status_is_posting_proof=False, amount_sign_reinterpreted=False, is_advanced_deposit=activity_type == 'ACTIVITY_TYPE_ACCOUNT_ADVANCED_DEPOSIT', trading_profit_computed=False)
            identity = (nested, out['transactionId'])
        for f in ('createTime', 'updateTime'):
            if f in item:
                _native_utc_nanoseconds(item[f])
                out[f] = item[f]
        if 'createTime' in out and 'updateTime' in out:
            _native_require(_native_utc_nanoseconds(out['createTime']) <= _native_utc_nanoseconds(out['updateTime']), 'ACTIVITY_TIME_ORDER')
        if identity in seen:
            repeated = True
        seen.add(identity)
        row[nested] = out
        rows.append(row)
    result.update(rows=rows, identity_repetition_observed=repeated, updates_deduplicated=False, raw_trade_and_execution_addition_forbidden=True)
    return result


def _native_retail_private_evidence_join_v1(record, witnesses, consumer, *, expected_record_id, expected_scope, expected_source_snapshot_ref, expected_credential_binding_ref, expected_session_ref, expected_revocation_epoch, requirements, decision_time, recorded_cutoff, original_raw_body):
    """Check a selected private proof chain and derive values; grant no authority.

    Production resolves every witness from its existing owner under one pinned
    read snapshot. A caller-created dictionary, even a passing one, is not an
    authenticated source, a commit observation, or a capability admission.
    """
    checked = _native_retail_clock_companion(record)
    scope = record['scope']
    clocks = record['clocks']
    _native_obj(witnesses, ('source', 'transport', 'capture_commit', 'publication', 'companion_commit', 'clock_proofs'))
    _native_obj(consumer, ('operation', 'item_key', 'request_ref', 'markets', 'max_rows', 'request_cursor', 'seen_cursors', 'remaining_requests'))

    def text(value):
        _native_require(type(value) is str, 'PRIVATE_JOIN_TEXT')
        return _native_ident(value)

    def integer(value):
        _native_require(type(value) is int and 0 <= value <= 2 ** 63 - 1, 'PRIVATE_JOIN_INTEGER')
        return value

    def scoped(value, fields):
        _native_obj(value, ('record_id', 'scope') + fields)
        text(value['record_id'])
        _native_require(type(value['scope']) is dict and _native_retail_strict_equal_v1(value['scope'], scope), 'PRIVATE_JOIN_SCOPE')
        return value

    def domain(value):
        for name in ('process_epoch_id', 'monotonic_clock_id'):
            _native_require(text(value[name]) == clocks[name], 'PRIVATE_JOIN_CLOCK_DOMAIN')

    def same_time(actual, expected):
        _native_require(_native_utc_nanoseconds(actual) == _native_utc_nanoseconds(expected), 'PRIVATE_JOIN_CLOCK_VALUE')
    source = scoped(witnesses['source'], ('source_snapshot_ref', 'revocation_epoch', 'valid_from', 'valid_until', 'rights_receipt_ref', 'currentization_receipt_ref'))
    transport = scoped(witnesses['transport'], ('raw_record_ref', 'source_binding_ref', 'source_snapshot_ref', 'revocation_epoch', 'operation', 'request_ref', 'credential_binding_ref', 'endpoint', 'method', 'response_status', 'tls_peer_verified', 'request_authentication_verified', 'session_ref', 'response_received', 'received_at', 'received_monotonic_ns', 'parse_completed_at', 'parse_completed_monotonic_ns', 'process_epoch_id', 'monotonic_clock_id'))
    commit_fields = ('committed_record_refs', 'evidence_class', 'completed_at', 'completed_monotonic_ns', 'process_epoch_id', 'monotonic_clock_id')
    commit = scoped(witnesses['capture_commit'], commit_fields)
    seal = scoped(witnesses['companion_commit'], commit_fields)
    publication = scoped(witnesses['publication'], ('raw_record_ref', 'capture_commit_ref', 'source_snapshot_ref', 'revocation_epoch', 'published_at', 'published_monotonic_ns', 'process_epoch_id', 'monotonic_clock_id'))
    ids = [record['record_id'], record['raw_record_ref'], source['record_id'], transport['record_id'], commit['record_id'], publication['record_id'], seal['record_id']]
    _native_require(len(ids) == len(set(ids)), 'PRIVATE_JOIN_REFERENCE_ALIAS')
    _native_require(source['record_id'] == scope['source_binding_ref'] and text(transport['source_binding_ref']) == source['record_id'], 'PRIVATE_JOIN_BINDING')
    _native_require(text(transport['raw_record_ref']) == record['raw_record_ref'], 'PRIVATE_JOIN_RAW_BINDING')
    text(source['rights_receipt_ref'])
    text(source['currentization_receipt_ref'])
    snapshot = text(expected_source_snapshot_ref)
    epoch = integer(expected_revocation_epoch)
    for value in (source, transport, publication):
        _native_require(text(value['source_snapshot_ref']) == snapshot and integer(value['revocation_epoch']) == epoch, 'PRIVATE_JOIN_REVOKED_OR_CHANGED')
    start = _native_utc_nanoseconds(source['valid_from'])
    end = _native_utc_nanoseconds(source['valid_until'])
    _native_require(start < end and start <= _native_utc_nanoseconds(transport['received_at']) < end and (start <= _native_utc_nanoseconds(publication['published_at']) < end), 'PRIVATE_JOIN_SOURCE_VALIDITY')
    for name in ('tls_peer_verified', 'request_authentication_verified', 'response_received'):
        _native_require(type(transport[name]) is bool and transport[name] is True, 'PRIVATE_JOIN_TRANSPORT')
    for name in ('credential_binding_ref', 'session_ref', 'request_ref'):
        text(transport[name])
    _native_require(transport['credential_binding_ref'] == text(expected_credential_binding_ref) and transport['session_ref'] == text(expected_session_ref), 'PRIVATE_JOIN_AUTHENTICATION_BINDING')
    domain(transport)
    domain(commit)
    domain(publication)
    domain(seal)
    for t, c in (('received_at', 'qtt_received_at_utc'), ('parse_completed_at', 'qtt_parse_completed_at_utc')):
        same_time(transport[t], clocks[c])
    for t, c in (('received_monotonic_ns', 'qtt_received_monotonic_ns'), ('parse_completed_monotonic_ns', 'qtt_parse_completed_monotonic_ns')):
        _native_require(integer(transport[t]) == clocks[c], 'PRIVATE_JOIN_CLOCK_VALUE')
    for row, required in ((commit, {record['raw_record_ref'], transport['record_id']}), (seal, {record['record_id']})):
        refs = row['committed_record_refs']
        _native_require(type(refs) is list and 1 <= len(refs) <= 100, 'PRIVATE_JOIN_COMMIT_REFS')
        for ref in refs:
            text(ref)
        _native_require(len(refs) == len(set(refs)) and required <= set(refs) and (row['record_id'] not in refs), 'PRIVATE_JOIN_COMMIT_REFS')
        _native_require(type(row['evidence_class']) is str and row['evidence_class'] in ('COORDINATOR_POST_RETURN_UPPER_BOUND_REFERENCE_ONLY', 'STORAGE_ASSIGNED_ATOMIC_COMMIT_EVIDENCE'), 'PRIVATE_JOIN_COMMIT_CLASS')
        _native_utc_nanoseconds(row['completed_at'])
        integer(row['completed_monotonic_ns'])
    _native_require(commit['record_id'] == record['capture_commit_ref'] and commit['evidence_class'] == record['commit_evidence_class'], 'PRIVATE_JOIN_CAPTURE_COMMIT')
    same_time(commit['completed_at'], clocks['durable_commit_completed_at_utc'])
    _native_require(commit['completed_monotonic_ns'] == clocks['durable_commit_completed_monotonic_ns'], 'PRIVATE_JOIN_CLOCK_VALUE')
    _native_require(publication['record_id'] == record['publication_witness_ref'] and text(publication['capture_commit_ref']) == commit['record_id'] and (text(publication['raw_record_ref']) == record['raw_record_ref']), 'PRIVATE_JOIN_PUBLICATION')
    same_time(publication['published_at'], clocks['strategy_available_at_utc'])
    _native_require(integer(publication['published_monotonic_ns']) == clocks['strategy_available_monotonic_ns'] and integer(record['issued_monotonic_ns']) <= seal['completed_monotonic_ns'], 'PRIVATE_JOIN_COMMIT_ORDER')
    _native_require(_native_utc_nanoseconds(seal['completed_at']) <= _native_utc_nanoseconds(recorded_cutoff), 'PRIVATE_JOIN_COMPANION_COMMITTED_AFTER_CUTOFF')
    proofs = witnesses['clock_proofs']
    _native_require(type(proofs) is dict, 'PRIVATE_JOIN_PROOFS')
    needed = {k for k, v in record['clock_proof_refs'].items() if v is not None}
    _native_require(set(proofs) == needed, 'PRIVATE_JOIN_PROOFS')
    for name in sorted(needed):
        proof = scoped(proofs[name], ('subject_raw_record_ref', 'source_binding_ref', 'value'))
        _native_require(proof['record_id'] == record['clock_proof_refs'][name] and text(proof['subject_raw_record_ref']) == record['raw_record_ref'] and (text(proof['source_binding_ref']) == source['record_id']), 'PRIVATE_JOIN_PROOF_BINDING')
        _native_require(proof['record_id'] not in ids, 'PRIVATE_JOIN_REFERENCE_ALIAS')
        ids.append(proof['record_id'])
        _native_require(type(proof['value']) is str and proof['value'] == clocks[name], 'PRIVATE_JOIN_PROOF_VALUE')
    replay = _native_retail_clock_replay(checked['canonical_payload_json'], expected_record_id=expected_record_id, expected_scope=expected_scope, original_raw_body=original_raw_body, requirements=requirements, decision_time=decision_time, recorded_cutoff=recorded_cutoff)
    op = text(consumer['operation'])
    _native_require(text(transport['operation']) == op, 'PRIVATE_JOIN_OPERATION')
    routes = {'ACTIVITY_TRADE': ('/v1/portfolio/activities', 'trade'), 'ACTIVITY_RESOLUTION': ('/v1/portfolio/activities', 'positionResolution'), 'ACTIVITY_FUNDING': ('/v1/portfolio/activities', 'accountBalanceChange'), 'POSITIONS': ('/v1/portfolio/positions', 'positions'), 'BALANCES': ('/v1/account/balances', 'balances'), 'WS_POSITION': ('/v1/ws/private', 'positionSubscription'), 'WS_BALANCE': ('/v1/ws/private', 'accountBalancesUpdate')}
    _native_require(op in routes, 'PRIVATE_JOIN_OPERATION')
    path, nested = routes[op]
    ws = op.startswith('WS_')
    _native_require(type(transport['endpoint']) is str and transport['endpoint'] == ('wss' if ws else 'https') + '://api.polymarket.us' + path and (type(transport['method']) is str) and (transport['method'] == 'GET') and (type(transport['response_status']) is int) and (transport['response_status'] == (101 if ws else 200)), 'PRIVATE_JOIN_ENDPOINT_OR_STATUS')
    _native_require(text(consumer['request_ref']) == transport['request_ref'], 'PRIVATE_JOIN_REQUEST')
    _native_retail_rows_v1([], consumer['max_rows'])
    _native_retail_scalar_v1(consumer['markets'], 'ids')
    if not ws:
        integer(consumer['remaining_requests'])
        _native_require(type(consumer['seen_cursors']) is list, 'PRIVATE_JOIN_CURSOR_HISTORY')
        _native_retail_scalar_v1(consumer['seen_cursors'], 'ids')
    key = consumer['item_key']
    raw = _native_strict_json(original_raw_body, record['raw_byte_limit'])
    if op.startswith('ACTIVITY_') or op == 'BALANCES':
        _native_require(type(key) is int and 0 <= key < consumer['max_rows'], 'PRIVATE_JOIN_ITEM')
        field = 'activities' if op.startswith('ACTIVITY_') else 'balances'
        _native_require(type(raw.get(field)) is list and key < len(raw[field]), 'PRIVATE_JOIN_ITEM')
        tokens = [field, str(key)] + ([nested, 'updateTime'] if field == 'activities' else ['lastUpdated'])
        if field == 'activities':
            _native_require(nested in raw[field][key], 'PRIVATE_JOIN_VARIANT')
    elif op == 'POSITIONS':
        text(key)
        _native_require(type(raw.get('positions')) is dict and key in raw['positions'], 'PRIVATE_JOIN_ITEM')
        tokens = ['positions', key, 'updateTime']
    else:
        _native_require(key is None, 'PRIVATE_JOIN_ITEM')
        tokens = ['positionSubscription', 'updateTime'] if op == 'WS_POSITION' else ['accountBalancesUpdate', 'balanceChange', 'updateTime']
    pointer = '/' + '/'.join((t.replace('~', '~0').replace('/', '~1') for t in tokens))
    selected = raw
    for token in tokens:
        if type(selected) is list:
            selected = selected[int(token)]
        elif type(selected) is dict and token in selected:
            selected = selected[token]
        else:
            selected = None
            break
    if selected is None:
        _native_require(record['provider_event_pointer_or_none'] is None and clocks['provider_event_time_utc_or_none'] is None, 'PRIVATE_JOIN_SELECTOR')
    else:
        _native_require(type(selected) is str and record['provider_event_pointer_or_none'] == pointer and (clocks['provider_event_time_utc_or_none'] == selected), 'PRIVATE_JOIN_SELECTOR')
    if ws:
        _native_require(consumer['request_cursor'] is None and type(consumer['seen_cursors']) is list and (consumer['seen_cursors'] == []) and (type(consumer['remaining_requests']) is int) and (consumer['remaining_requests'] == 0), 'PRIVATE_JOIN_UNUSED_PAGE_CONTEXT')
        decoded = _native_retail_private_v1('POSITION' if op == 'WS_POSITION' else 'BALANCE_UPDATE', raw, consumer['request_ref'], consumer['markets'], consumer['max_rows'])
    else:
        kind = 'ACTIVITIES' if op.startswith('ACTIVITY_') else op
        decoded = _native_retail_portfolio_v1(kind, raw, consumer['markets'], consumer['max_rows'], http_status=200, request_cursor=consumer['request_cursor'], seen_cursors=consumer['seen_cursors'], remaining_requests=consumer['remaining_requests'])
        decoded = decoded['positions'][key] if op == 'POSITIONS' else decoded['rows'][key]
    return {'state': 'PRIVATE_EVIDENCE_CHAIN_CONFORMANCE_ONLY', 'operation': op, 'record_id': record['record_id'], 'raw_record_ref': record['raw_record_ref'], 'source_snapshot_ref': snapshot, 'revocation_epoch': epoch, 'selected_values': copy.deepcopy(decoded), 'exact_clock_result': replay, 'companion_commit_ref': seal['record_id'], 'source_accepted': False, 'witnesses_authenticated': False, 'durability_qualified': False, 'complete_account_state': False, 'receipt_emitted': False, 'posts_cash': False, 'releases_reservation': False, 'runtime_effect_authorized': False}



@dataclass(frozen=True, slots=True)
class PrivateEvidenceWitnessV1:
    record_id: str
    phase: str
    canonical_payload_json: str

    def __post_init__(self) -> None:
        from .serialization import _F14_ID, _F14_PHASES, _f14_validate_v1, _f14_require_v1, _f14_load_canonical_v1
        _f14_validate_v1(_F14_ID, self.record_id)
        _f14_require_v1(type(self.phase) is str and self.phase in _F14_PHASES, "F14_STORAGE_PHASE")
        _f14_load_canonical_v1(self.canonical_payload_json, _F14_PHASES[self.phase])


def _f14_witness_v1(record_id: str, phase: str, body: dict[str, object]) -> PrivateEvidenceWitnessV1:
    from .serialization import _F14_ID, _F14_PHASES, _F14_ROUTES, _f14_validate_v1, _f14_require_v1, _f14_secret_keys_v1, _f14_dumps_v1
    _f14_validate_v1(_F14_ID, record_id)
    _f14_require_v1(type(phase) is str and phase in _F14_PHASES, 'F14_STORAGE_PHASE')
    _f14_validate_v1(_F14_PHASES[phase], body)
    _f14_secret_keys_v1(body)
    _f14_require_v1(body['scope']['profile'] == 'POLYMARKET_US_RETAIL_DIRECT', 'F14_STORAGE_SCOPE')
    if 'record_id' in body:
        _f14_require_v1(body['record_id'] == record_id, 'F14_STORAGE_ID_BINDING')
    if phase in ('CAPTURE_COMMIT', 'COMPANION_COMMIT'):
        _f14_require_v1(record_id not in body['committed_record_refs'], 'F14_STORAGE_SELF_COMMIT')
    if phase == 'TRANSPORT':
        op = body['operation']
        ws = op.startswith('WS_')
        _f14_require_v1(body['endpoint'] == ('wss' if ws else 'https') + '://api.polymarket.us' + _F14_ROUTES[op] and body['response_status'] == (101 if ws else 200), 'F14_STORAGE_ROUTE')
        _f14_require_v1(body['received_monotonic_ns'] <= body['parse_completed_monotonic_ns'], 'F14_STORAGE_CLOCK_ORDER')
    return PrivateEvidenceWitnessV1(record_id, phase, _f14_dumps_v1(copy.deepcopy(body)))



def _f14_validate_witness_spine_v1(record: EconomicReceiptEventSpineV1) -> None:
    from .serialization import _f14_require_v1, _f14_reconstruct_v1, _f14_load_canonical_v1, _F14_PHASES
    _f14_require_v1(type(record) is EconomicReceiptEventSpineV1
        and type(record.record_type) is EconomicRecordTypeV1
        and record.record_type is EconomicRecordTypeV1.PRIVATE_EVIDENCE_WITNESS
        and type(record.typed_payload) is PrivateEvidenceWitnessV1
        and type(record.no_effect_flags) is NoEffectFlagsV1, "F14_STORAGE_FIELDS")
    row = {field.name: getattr(record, field.name) for field in dataclass_fields(record)}
    for name in ("effective_at", "recorded_at"):
        value = row[name]
        _f14_require_v1(type(value) in (str, datetime), "F14_STORAGE_TIME")
        if type(value) is datetime:
            row[name] = value.isoformat()
    row["record_type"] = record.record_type.value
    row["typed_payload"] = {field.name: getattr(record.typed_payload, field.name)
        for field in dataclass_fields(PrivateEvidenceWitnessV1)}
    row["no_effect_flags"] = {field.name: getattr(record.no_effect_flags, field.name)
        for field in dataclass_fields(NoEffectFlagsV1)}
    body = _f14_load_canonical_v1(record.typed_payload.canonical_payload_json,
        _F14_PHASES[record.typed_payload.phase])
    _f14_reconstruct_v1(row, record.record_id, record.typed_payload.phase, body["scope"])


def _f14_typed_spine_v1(text, expected_id, phase, expected_scope):
    """Reconstruct a new-profile spine using the same closed storage predicates."""
    from .serialization import (_f14_hydrate_v1, _f14_hydrate_clock_v1,
        _f14_load_canonical_v1, _f14_spine_shape_v1, _F14_CLOCK_SPINE,
        _f14_dumps_v1, _f14_require_v1)
    if phase is None:
        _f14_hydrate_clock_v1(text, expected_id, expected_scope)
        row = _f14_load_canonical_v1(text, _F14_CLOCK_SPINE)
        payload = PrivateObservationClockReceiptV1(**row['typed_payload'])
        kind = EconomicRecordTypeV1.PRIVATE_OBSERVATION_CLOCK
    else:
        payload, body = _f14_hydrate_v1(text, expected_id, phase, expected_scope)
        row = _f14_load_canonical_v1(text, _f14_spine_shape_v1(phase))
        kind = EconomicRecordTypeV1.PRIVATE_EVIDENCE_WITNESS
    fields = dict(row)
    fields['typed_payload'] = payload
    fields['record_type'] = kind
    fields['no_effect_flags'] = NoEffectFlagsV1(**row['no_effect_flags'])
    record = EconomicReceiptEventSpineV1(**fields)
    _f14_require_v1(deterministic_json(record) == text, 'F14_STORAGE_NONCANONICAL')
    return record


def _f14_singleton_witness_v1(value, expected_id):
    """Bound the closed witness union before allocation; reject non-witnesses."""
    from .serialization import (_F14_PHASES, _F14_SHAPE_LIMITS,
        _f14_spine_shape_v1, _f14_shape_scan_v1, _f14_require_v1,
        _f14_load_canonical_v1)
    if type(value) is EconomicReceiptEventSpineV1:
        _f14_validate_witness_spine_v1(value)
        text = deterministic_json(value)
        phase = value.typed_payload.phase
    else:
        _f14_require_v1(type(value) is str, 'F14_STORAGE_TEXT')
        text = value
        limits = tuple(_F14_SHAPE_LIMITS[_f14_spine_shape_v1(p)] for p in _F14_PHASES)
        _f14_require_v1(len(text.encode('utf-8')) <= max(x[0] for x in limits), 'F14_STORAGE_ENVELOPE_BOUND')
        _f14_shape_scan_v1(text, max(x[2] for x in limits), max(x[1] for x in limits))
        row = safe_json_loads(text)
        _f14_require_v1(type(row) is dict and type(row.get('typed_payload')) is dict,
            'F14_STORAGE_FIELDS')
        phase = row['typed_payload'].get('phase')
        _f14_require_v1(type(phase) is str and phase in _F14_PHASES, 'F14_STORAGE_PHASE')
    row = _f14_load_canonical_v1(text, _f14_spine_shape_v1(phase))
    body = _f14_load_canonical_v1(row['typed_payload']['canonical_payload_json'], _F14_PHASES[phase])
    return _f14_typed_spine_v1(text, expected_id, phase, body['scope'])
