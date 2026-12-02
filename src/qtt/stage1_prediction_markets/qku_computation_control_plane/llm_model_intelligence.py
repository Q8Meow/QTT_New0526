"""Central offline model scouting, verified evidence, and no-effect owner previews."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from .agent_policy import resolve_lp07_scout_binding_v1
from .context import parse_utc
from .errors import ContractValidationError, ReasonCode
from .serialization import deterministic_json
from .sqlite_reference import SQLiteReferenceAdapterV1, _OfflineLLMStoreProfileV1


# GV-10F gives a reserve in GB. Memory evidence uses exact bytes.
QUANTUM_RESERVE_BYTES = 76_000_000_000


def _require(condition: bool, detail: str) -> None:
    if not condition:
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, detail)


def _ident(value: object) -> bool:
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/@+\-]{0,191}", value) is not None


def _digest(value: object, length: int = 64) -> bool:
    return type(value) is str and len(value) == length and re.fullmatch(r"[0-9a-f]+", value) is not None


def _count(value: object) -> bool:
    return type(value) is int and 0 <= value < 2**63


def _at(value: datetime) -> datetime:
    return parse_utc(value, field_name="LLM evidence time")


def _interval(instance) -> None:
    known_at, expires_at = _at(instance.known_at), _at(instance.expires_at)
    _require(known_at < expires_at, "LLM evidence interval must be nonempty")
    object.__setattr__(instance, "known_at", known_at)
    object.__setattr__(instance, "expires_at", expires_at)


def _sha(payload) -> str:
    return hashlib.sha256(deterministic_json(payload).encode("utf-8")).hexdigest()


class LLMModelEvidencePurposeV1(StrEnum):
    SCOUT = "SCOUT"
    HOST = "HOST"
    QUALIFICATION = "QUALIFICATION"
    BENCHMARK = "BENCHMARK"
    ARTIFACT_GATE_A = "ARTIFACT_GATE_A"
    ARTIFACT_ROLLBACK = "ARTIFACT_ROLLBACK"


@dataclass(frozen=True, slots=True)
class LLMModelEvidenceKeyV1:
    key_id: str
    purpose: LLMModelEvidencePurposeV1
    scopes: tuple[str, ...]
    public_key_hex: str
    known_at: datetime
    expires_at: datetime

    def __post_init__(self) -> None:
        _require(_ident(self.key_id) and type(self.purpose) is LLMModelEvidencePurposeV1
                 and type(self.scopes) is tuple and bool(self.scopes)
                 and all(_ident(scope) for scope in self.scopes)
                 and self.scopes == tuple(sorted(set(self.scopes))) and _digest(self.public_key_hex),
                 "LLM evidence key requires unique exact scopes and an Ed25519 public key")
        _interval(self)


@dataclass(frozen=True, slots=True)
class LLMModelEvidenceEnvelopeV1:
    key_id: str
    purpose: LLMModelEvidencePurposeV1
    scope: str
    known_at: datetime
    expires_at: datetime
    signature_hex: str

    def __post_init__(self) -> None:
        _require(_ident(self.key_id) and _ident(self.scope)
                 and type(self.purpose) is LLMModelEvidencePurposeV1 and _digest(self.signature_hex, 128),
                 "LLM evidence signature envelope is malformed")
        _interval(self)


def llm_model_evidence_bytes_v1(payload, envelope: LLMModelEvidenceEnvelopeV1) -> bytes:
    """Canonical detached signature input. Constructing an envelope grants no authority."""
    _require(type(envelope) is LLMModelEvidenceEnvelopeV1, "LLM evidence envelope required")
    body = deterministic_json((envelope.key_id, envelope.purpose, envelope.scope, envelope.known_at,
                               envelope.expires_at, payload)).encode("utf-8")
    _require(len(body) <= 262_144, "LLM evidence body exceeds its byte bound")
    return b"QTT:LP07:MODEL-EVIDENCE:V1\x00" + body


def verify_llm_model_evidence_v1(payload, envelope: LLMModelEvidenceEnvelopeV1, key: LLMModelEvidenceKeyV1, *,
                                 purpose: LLMModelEvidencePurposeV1, scope: str, evaluated_at: datetime) -> None:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    cutoff = _at(evaluated_at)
    _require(type(envelope) is LLMModelEvidenceEnvelopeV1 and type(key) is LLMModelEvidenceKeyV1
             and envelope.purpose is key.purpose is purpose and envelope.scope == scope and scope in key.scopes
             and key.key_id == envelope.key_id
             and key.known_at <= envelope.known_at <= cutoff < envelope.expires_at <= key.expires_at,
             "LLM evidence issuer, purpose, scope or validity differs from enrollment")
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key.public_key_hex)).verify(
            bytes.fromhex(envelope.signature_hex), llm_model_evidence_bytes_v1(payload, envelope)
        )
    except InvalidSignature as exc:
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "LLM evidence signature rejected") from exc


class LLMModelClassV1(StrEnum):
    DOWNLOADABLE_LOCAL_MODEL = "DOWNLOADABLE_LOCAL_MODEL"
    HOSTED_API_MODEL = "HOSTED_API_MODEL"
    HYBRID_OR_ROUTED_MODEL = "HYBRID_OR_ROUTED_MODEL"
    EMBEDDED_OR_SPECIALIZED_MODEL = "EMBEDDED_OR_SPECIALIZED_MODEL"
    NOT_ADMISSIBLE = "NOT_ADMISSIBLE"


class LLMModelSlotV1(StrEnum):
    S1_CLUSTER_DEEP_REASONING_HOTSWAP = "S1_CLUSTER_DEEP_REASONING_HOTSWAP"
    S2_CLUSTER_FAST_REASONING_RESIDENT = "S2_CLUSTER_FAST_REASONING_RESIDENT"
    S3_HOST_LIVE_01_RESIDENT_FAST_LANE = "S3_HOST_LIVE_01_RESIDENT_FAST_LANE"
    S4_HOST_LIVE_01_RESIDENT_UTILITY_HELPER = "S4_HOST_LIVE_01_RESIDENT_UTILITY_HELPER"
    S5_HOST_LIVE_01_REASONING_HOTSWAP = "S5_HOST_LIVE_01_REASONING_HOTSWAP"
    S6_HOST_LIVE_01_CODING_HOTSWAP = "S6_HOST_LIVE_01_CODING_HOTSWAP"
    S7_CLUSTER_MULTIMODAL_CHALLENGER_NONRESIDENT = "S7_CLUSTER_MULTIMODAL_CHALLENGER_NONRESIDENT"


class LLMScoutDomainV1(StrEnum):
    MAJOR_LAB_RELEASES = "MAJOR_LAB_RELEASES"
    MODEL_LEADERBOARDS_AND_BENCHMARKS = "MODEL_LEADERBOARDS_AND_BENCHMARKS"
    QUANTIZATION_AND_OPTIMIZATION_ADVANCES = "QUANTIZATION_AND_OPTIMIZATION_ADVANCES"
    COMMUNITY_PERFORMANCE_REPORTS = "COMMUNITY_PERFORMANCE_REPORTS"
    ACADEMIC_PUBLICATIONS = "ACADEMIC_PUBLICATIONS"
    EXISTING_MODEL_UPDATES_AND_CHECKPOINTS = "EXISTING_MODEL_UPDATES_AND_CHECKPOINTS"
    QUARTERLY_OWNER_REVIEW = "QUARTERLY_OWNER_REVIEW"


_CADENCE = {
    LLMScoutDomainV1.MAJOR_LAB_RELEASES: timedelta(hours=48),
    LLMScoutDomainV1.MODEL_LEADERBOARDS_AND_BENCHMARKS: timedelta(weeks=1),
    LLMScoutDomainV1.QUANTIZATION_AND_OPTIMIZATION_ADVANCES: timedelta(weeks=1),
    LLMScoutDomainV1.COMMUNITY_PERFORMANCE_REPORTS: timedelta(weeks=1),
    LLMScoutDomainV1.ACADEMIC_PUBLICATIONS: timedelta(weeks=2),
}
_ARTIFACT_MODELS = {LLMModelClassV1.DOWNLOADABLE_LOCAL_MODEL, LLMModelClassV1.HYBRID_OR_ROUTED_MODEL}
_PROVIDER_MODELS = {LLMModelClassV1.HOSTED_API_MODEL, LLMModelClassV1.HYBRID_OR_ROUTED_MODEL}
_CLUSTER_SLOTS = {
    LLMModelSlotV1.S1_CLUSTER_DEEP_REASONING_HOTSWAP, LLMModelSlotV1.S2_CLUSTER_FAST_REASONING_RESIDENT,
    LLMModelSlotV1.S7_CLUSTER_MULTIMODAL_CHALLENGER_NONRESIDENT,
}


# GV-10F seed ceilings in decimal bytes. Slot 7 has only an explicit owner budget.
_SLOT_MEMORY_MAX_BYTES = {
    LLMModelSlotV1.S1_CLUSTER_DEEP_REASONING_HOTSWAP: 180_000_000_000,
    LLMModelSlotV1.S2_CLUSTER_FAST_REASONING_RESIDENT: 40_000_000_000,
    LLMModelSlotV1.S3_HOST_LIVE_01_RESIDENT_FAST_LANE: 20_000_000_000,
    LLMModelSlotV1.S4_HOST_LIVE_01_RESIDENT_UTILITY_HELPER: 9_000_000_000,
    LLMModelSlotV1.S5_HOST_LIVE_01_REASONING_HOTSWAP: 20_000_000_000,
    LLMModelSlotV1.S6_HOST_LIVE_01_CODING_HOTSWAP: 20_000_000_000,
}


class LLMSourceKindV1(StrEnum):
    OFFICIAL = "OFFICIAL"
    OWNER_APPROVED = "OWNER_APPROVED"


class LLMReviewResultV1(StrEnum):
    QUALIFIED = "QUALIFIED"
    UNKNOWN = "UNKNOWN"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class LLMModelSourceV1:
    source_id: str
    uri: str
    kind: LLMSourceKindV1
    domains: tuple[LLMScoutDomainV1, ...]
    rights_ref: str
    quarantine_rights_ref: str | None = None

    def __post_init__(self) -> None:
        _require(_ident(self.source_id) and _ident(self.rights_ref)
                 and (self.quarantine_rights_ref is None or _ident(self.quarantine_rights_ref))
                 and type(self.uri) is str
                 and len(self.uri) <= 2048 and re.fullmatch(r"https://[A-Za-z0-9.-]+(?:/[^?#\s]*)?", self.uri)
                 is not None and type(self.kind) is LLMSourceKindV1 and type(self.domains) is tuple
                 and bool(self.domains) and all(type(domain) is LLMScoutDomainV1 for domain in self.domains)
                 and self.domains == tuple(sorted(set(self.domains))),
                 "LLM model source requires an exact approved source, domains and rights reference")


@dataclass(frozen=True, slots=True)
class LLMModelSlotBindingV1:
    slot: LLMModelSlotV1
    host_ids: tuple[str, ...]
    quantum_host_ids: tuple[str, ...]
    incumbent_ref: str
    rollback_ref: str
    binding_ref: str
    host_hotpath_reserves: tuple[tuple[str, int], ...] = ()
    slot_memory_limit_bytes: int | None = None

    def __post_init__(self) -> None:
        _require(type(self.slot) is LLMModelSlotV1 and type(self.host_ids) is tuple and 0 < len(self.host_ids) <= 64
                 and all(_ident(host) for host in self.host_ids) and self.host_ids == tuple(sorted(set(self.host_ids)))
                 and type(self.quantum_host_ids) is tuple and all(_ident(host) for host in self.quantum_host_ids)
                 and self.quantum_host_ids == tuple(sorted(set(self.quantum_host_ids)))
                 and set(self.quantum_host_ids) <= set(self.host_ids)
                 and (self.slot not in _CLUSTER_SLOTS or bool(self.quantum_host_ids))
                 and type(self.host_hotpath_reserves) is tuple
                 and all(type(entry) is tuple and len(entry) == 2 and entry[0] in self.host_ids
                         and _count(entry[1]) and entry[1] > 0 for entry in self.host_hotpath_reserves)
                 and tuple(host_id for host_id, _ in self.host_hotpath_reserves)
                 in ((), self.host_ids)
                 and (self.slot_memory_limit_bytes is None
                      or _count(self.slot_memory_limit_bytes) and self.slot_memory_limit_bytes > 0)
                 and all(_ident(ref) for ref in (self.incumbent_ref, self.rollback_ref, self.binding_ref)),
                 "LLM slot binding requires exact affected and quantum hosts with incumbent rollback")
        seed_maximum = _SLOT_MEMORY_MAX_BYTES.get(self.slot)
        if self.slot_memory_limit_bytes is not None and seed_maximum is not None:
            _require(self.slot_memory_limit_bytes <= seed_maximum, "LLM slot memory ceiling exceeds the GV-10F maximum")


@dataclass(frozen=True, slots=True)
class LLMModelIntelligenceAuthorityV1:
    """Pinned enrollment supplied at composition, never by an operation caller."""

    keys: tuple[LLMModelEvidenceKeyV1, ...]
    sources: tuple[LLMModelSourceV1, ...]
    slots: tuple[LLMModelSlotBindingV1, ...]
    evaluation_protocol_ref: str
    corpus_sha256: str
    no_llm_comparator_ref: str

    def __post_init__(self) -> None:
        _require(type(self.keys) is tuple and all(type(key) is LLMModelEvidenceKeyV1 for key in self.keys)
                 and len({key.key_id for key in self.keys}) == len(self.keys)
                 and len({key.public_key_hex for key in self.keys}) == len(self.keys)
                 and type(self.sources) is tuple and all(type(source) is LLMModelSourceV1 for source in self.sources)
                 and len({source.source_id for source in self.sources}) == len(self.sources)
                 and type(self.slots) is tuple and all(type(slot) is LLMModelSlotBindingV1 for slot in self.slots)
                 and len({slot.slot for slot in self.slots}) == len(self.slots)
                 and _ident(self.evaluation_protocol_ref) and _digest(self.corpus_sha256)
                 and _ident(self.no_llm_comparator_ref), "LLM intelligence enrollment is malformed")
        object.__setattr__(self, "keys", tuple(sorted(self.keys, key=lambda key: key.key_id)))
        object.__setattr__(self, "sources", tuple(sorted(self.sources, key=lambda source: source.source_id)))
        object.__setattr__(self, "slots", tuple(sorted(self.slots, key=lambda slot: slot.slot)))


@dataclass(frozen=True, slots=True)
class LLMModelCandidateFactsV1:
    namespace: str
    model: str
    revision: str
    model_class: LLMModelClassV1
    source_document_sha256: str
    artifact_sha256: str | None = None
    artifact_bytes: int | None = None
    quarantine_rights_ref: str | None = None
    license_ref: str | None = None
    supply_chain_review_ref: str | None = None

    def __post_init__(self) -> None:
        _require(type(self.model_class) is LLMModelClassV1
                 and all(_ident(value) for value in (self.namespace, self.model, self.revision))
                 and _digest(self.source_document_sha256), "LLM candidate identity or source digest is malformed")
        if self.model_class in _ARTIFACT_MODELS or self.artifact_sha256 is not None or self.artifact_bytes is not None:
            _require((_digest(self.artifact_sha256) and _count(self.artifact_bytes) and self.artifact_bytes > 0)
                     and (self.model_class in _ARTIFACT_MODELS
                          or self.model_class is LLMModelClassV1.EMBEDDED_OR_SPECIALIZED_MODEL),
                     "LLM candidate requires an exact artifact digest and byte count")
        admission_refs = (self.quarantine_rights_ref, self.license_ref, self.supply_chain_review_ref)
        if any(ref is not None for ref in admission_refs):
            _require(self.model_class in _ARTIFACT_MODELS and all(_ident(ref) for ref in admission_refs),
                     "LLM artifact source admission requires complete exact quarantine, license and supply-chain refs")

    @property
    def candidate_id(self) -> str:
        return "LP07-MODEL:" + _sha((self.namespace, self.model, self.revision))

    @property
    def artifact_identity(self) -> tuple:
        return self.model_class, self.artifact_sha256, self.artifact_bytes


@dataclass(frozen=True, slots=True)
class LLMScoutBatchV1:
    batch_id: str
    source_id: str
    source_uri: str
    rights_ref: str
    domain: LLMScoutDomainV1
    candidates: tuple[LLMModelCandidateFactsV1, ...]

    def __post_init__(self) -> None:
        _require(_ident(self.batch_id) and _ident(self.source_id) and _ident(self.rights_ref)
                 and type(self.source_uri) is str and len(self.source_uri) <= 2048
                 and type(self.domain) is LLMScoutDomainV1 and type(self.candidates) is tuple
                 and len(self.candidates) <= 256 and all(type(row) is LLMModelCandidateFactsV1 for row in self.candidates)
                 and len({row.candidate_id for row in self.candidates}) == len(self.candidates),
                 "LLM scout batch requires a closed unique candidate roster")


@dataclass(frozen=True, slots=True)
class LLMReleaseScoutScheduleV1:
    source_id: str
    domain: LLMScoutDomainV1
    previous_observation_at: datetime | None
    due_at: datetime | None
    is_due: bool
    trigger: str


@dataclass(frozen=True, slots=True)
class LLMCandidateModelCardV1:
    candidate_id: str
    facts: LLMModelCandidateFactsV1
    source_id: str
    source_rights_ref: str
    source_batch_ref: str
    known_at: datetime
    expires_at: datetime
    disposition: str
    source_conflict: bool


@dataclass(frozen=True, slots=True)
class LLMHostFitAndCapacityReceiptV1:
    host_id: str
    candidate_id: str
    slot: LLMModelSlotV1
    host_manifest_ref: str
    available_memory_bytes: int
    incremental_model_bytes: int
    hotpath_reserve_bytes: int
    status: LLMReviewResultV1

    def __post_init__(self) -> None:
        _require(all(_ident(value) for value in (self.host_id, self.candidate_id, self.host_manifest_ref))
                 and type(self.slot) is LLMModelSlotV1 and type(self.status) is LLMReviewResultV1
                 and all(_count(value) for value in (self.available_memory_bytes, self.incremental_model_bytes,
                                                    self.hotpath_reserve_bytes)) and self.hotpath_reserve_bytes > 0,
                 "LLM host fit requires exact signed bytes and a protected hotpath reserve")


@dataclass(frozen=True, slots=True)
class LLMModelQualificationV1:
    candidate_id: str
    slot: LLMModelSlotV1
    source_batch_ref: str
    source_document_sha256: str
    artifact_sha256: str | None
    license_status: LLMReviewResultV1
    supply_chain_status: LLMReviewResultV1
    runtime_status: LLMReviewResultV1
    quantization_status: LLMReviewResultV1
    provider_status: LLMReviewResultV1
    license_ref: str
    supply_chain_ref: str
    runtime_ref: str
    quantization_ref: str
    provider_boundary_ref: str
    quarantine_integrity_ref: str | None = None
    quarantine_host_id: str | None = None
    quarantine_store_id: str | None = None

    def __post_init__(self) -> None:
        _require(type(self.slot) is LLMModelSlotV1 and _digest(self.source_document_sha256)
                 and (self.artifact_sha256 is None or _digest(self.artifact_sha256))
                 and all(_ident(value) for value in (
                     self.candidate_id, self.source_batch_ref, self.license_ref, self.supply_chain_ref,
                     self.runtime_ref, self.quantization_ref, self.provider_boundary_ref,
                 )) and (
                     (self.quarantine_integrity_ref, self.quarantine_host_id, self.quarantine_store_id) == (None, None, None)
                     or _ident(self.quarantine_integrity_ref) and _ident(self.quarantine_host_id)
                     and _digest(self.quarantine_store_id)
                 )
                 and all(type(result) is LLMReviewResultV1 for result in (
                     self.license_status, self.supply_chain_status, self.runtime_status,
                     self.quantization_status, self.provider_status,
                 )), "LLM qualification must bind its source, rights, supply chain, runtime and provider evidence")


class LLMModelEvidenceScopeV1(StrEnum):
    SOFTWARE_ONLY = "SOFTWARE_ONLY"
    AUTHORIZED_ISOLATED_RESEARCH = "AUTHORIZED_ISOLATED_RESEARCH"


@dataclass(frozen=True, slots=True)
class LLMModelBenchmarkEvidenceV1:
    candidate_id: str
    artifact_sha256: str | None
    slot: LLMModelSlotV1
    evaluation_protocol_ref: str
    corpus_sha256: str
    incumbent_ref: str
    no_llm_ref: str
    research_receipt_ref: str
    evidence_scope: LLMModelEvidenceScopeV1
    candidate_score: int
    incumbent_score: int
    no_llm_score: int
    cases: int
    failed_hard_cases: int

    def __post_init__(self) -> None:
        _require(type(self.slot) is LLMModelSlotV1 and type(self.evidence_scope) is LLMModelEvidenceScopeV1
                 and (self.artifact_sha256 is None or _digest(self.artifact_sha256)) and _digest(self.corpus_sha256)
                 and all(_ident(value) for value in (
                     self.candidate_id, self.evaluation_protocol_ref, self.incumbent_ref,
                     self.no_llm_ref, self.research_receipt_ref,
                 )) and _count(self.cases) and self.cases > 0
                 and all(_count(score) and score <= self.cases for score in (
                     self.candidate_score, self.incumbent_score, self.no_llm_score, self.failed_hard_cases,
                 )), "LLM benchmark must bind the frozen corpus, comparators and bounded scores")


@dataclass(frozen=True, slots=True)
class LLMSoftwareReferenceComparisonV1:
    candidate_id: str
    artifact_sha256: str | None
    evaluation_protocol_ref: str
    corpus_sha256: str
    recorded_case_ref: str
    recorded_report_ref: str
    no_llm_report_ref: str
    recorded_cases_passed: int
    no_llm_cases_passed: int
    corpus_cases: int
    evidence_scope: str = "SOFTWARE_ONLY"


@lru_cache(maxsize=32)
def _software_reference_comparison(candidate_id, artifact_sha256, evaluation_protocol_ref, corpus_sha256):
    from .llm_gateway import (
        GroundedLLMGatewayV1,
        LLMModelEvaluationSubmissionV1,
        LLMRecordedEvaluationCaseV1,
        lp07_frozen_evaluation_corpus_v1,
    )

    corpus = lp07_frozen_evaluation_corpus_v1()
    if (evaluation_protocol_ref, corpus_sha256) != (corpus.evaluation_protocol_ref, corpus.corpus_sha256):
        return None
    # Feed one fixed, redacted reference response into the actual evaluator. The other
    # cases intentionally have no detached response and remain visible in the denominator.
    case = corpus.cases[0]
    source = next(row for row in corpus.reference_sources if row.evidence_ref == case.task.sources[0].evidence_ref)
    start, end = source.approved_spans[0]
    output = deterministic_json({
        "disposition": "GROUNDED", "abstention_code": None,
        "claims": [{
            "source_ref": source.evidence_ref, "source_sha256": source.redacted_sha256,
            "start_byte": start, "end_byte": end,
            "text": source.redacted_bytes[start:end].decode("utf-8"), "numeric_quote": None,
        }],
    }).encode("utf-8")
    supplied = LLMRecordedEvaluationCaseV1(case.case_ref, output)
    gateway = GroundedLLMGatewayV1.for_lp07_software_v1()
    cutoff = case.task.decision_cutoff + timedelta(seconds=1)
    no_llm = gateway.evaluate_lp07_v1(
        LLMModelEvaluationSubmissionV1(candidate_id, artifact_sha256, ()), evaluated_at=cutoff,
    )
    recorded = gateway.evaluate_lp07_v1(
        LLMModelEvaluationSubmissionV1(candidate_id, artifact_sha256, (supplied,)), evaluated_at=cutoff,
    )
    _require(
        all(report.candidate_ref == candidate_id and report.artifact_sha256_or_none == artifact_sha256
            and report.evaluation_protocol_ref == evaluation_protocol_ref and report.corpus_sha256 == corpus_sha256
            and report.evidence_scope == "SOFTWARE_ONLY"
            and report.no_hotpath_proof.provider_calls == report.no_hotpath_proof.model_tokens_consumed == 0
            for report in (recorded, no_llm)),
        "LLM software reference evaluator returned a different candidate, corpus or execution scope",
    )
    return LLMSoftwareReferenceComparisonV1(
        candidate_id, artifact_sha256, evaluation_protocol_ref, corpus_sha256, case.case_ref,
        recorded.report_ref, no_llm.report_ref, sum(result.passed for result in recorded.case_results),
        sum(result.passed for result in no_llm.case_results), len(corpus.cases),
    )

@dataclass(frozen=True, slots=True)
class LLMRefreshProposalV1:
    candidate_id: str
    slot: LLMModelSlotV1
    candidate_class: LLMModelClassV1
    source_batch_ref: str
    gate_a: str
    gate_b: str
    reasons: tuple[str, ...]
    fallback_ref: str
    rollback_ref: str | None
    quantum_headroom_bytes: tuple[tuple[str, int], ...]
    quarantine_integrity_ref: str | None
    quarantine_host_id: str | None
    quarantine_store_id: str | None
    quarantine_verified: bool
    software_evaluation_state: str
    software_reference_comparison: LLMSoftwareReferenceComparisonV1 | None
    promotion_authorized: bool = False
    artifact_acquisition_authorized: bool = False
    inference_authorized: bool = False


@dataclass(frozen=True, slots=True)
class LLMOwnerResearchViewV1:
    candidate_id: str
    slot: LLMModelSlotV1
    disposition: str
    candidate_class: LLMModelClassV1 | None
    source_id: str | None
    source_batch_ref: str | None
    source_rights_ref: str | None
    source_known_at: datetime | None
    source_expires_at: datetime | None
    incumbent_ref: str | None
    fallback_ref: str
    rollback_ref: str | None
    latest_preview: LLMRefreshProposalV1 | None
    review_evidence_state: str
    runtime_effect_authorized: bool = False


class LLMModelIntelligenceControlPlaneV1:
    """Single durable model watch, slot owner, and no-effect review projection."""

    def __init__(self, database: str | Path, authority: LLMModelIntelligenceAuthorityV1) -> None:
        _require(type(authority) is LLMModelIntelligenceAuthorityV1, "LLM intelligence enrollment required")
        requested_path = Path(database).absolute()
        _require(os.name != "nt" or (not requested_path.anchor.startswith("\\")
                    and ":" not in str(requested_path)[2:]),
                 "LLM model watch requires a local database path")
        self._database = requested_path.resolve()
        _require(self._database == requested_path, "LLM model watch requires a canonical local database path")
        self._authority = authority
        self._enrollment_id = _sha(authority)
        self._keys = {key.key_id: key for key in authority.keys}
        self._sources = {source.source_id: source for source in authority.sources}
        self._slots = {slot.slot: slot for slot in authority.slots}
        self._artifact_manager = None
        try:
            self._database.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            new_watch = False
        except OSError as exc:
            raise ContractValidationError(ReasonCode.PERSISTENCE_UNAVAILABLE,
                                          "LLM watch initialization could not create its local file") from exc
        else:
            new_watch = True
        self._database_identity = self._database_file_identity()
        self._custody_id = _sha((str(self._database), self._database_identity, self.enrollment_id))
        self._watch_enrolled = False
        self._watch_bootstrap = new_watch
        if new_watch:
            try:
                self._initialize_watch()
            finally:
                self._watch_bootstrap = False
        with self._connect() as connection:
            schema = connection.execute(
                "SELECT type, name FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'",
            ).fetchall()
            _require(set(schema) == {
                ("table", "lp07_intelligence_root"), ("table", "lp07_scout_batches"), ("table", "lp07_candidates"),
                ("table", "lp07_candidate_observations"), ("table", "lp07_candidate_slot_dispositions"),
                ("index", "lp07_batch_schedule"),
            }, "LLM watch database has no exact initialized schema")
            trusted = connection.execute("SELECT enrollment FROM lp07_intelligence_root WHERE singleton = 1").fetchone()
            _require(trusted == (self.enrollment_id,), "LLM watch enrollment cannot be replaced on reopen")
        self._watch_enrolled = True

    def _initialize_watch(self) -> None:
        schema = (
            """CREATE TABLE lp07_intelligence_root (
                    singleton INTEGER PRIMARY KEY CHECK(singleton = 1), enrollment TEXT NOT NULL
                )""",
            """CREATE TABLE lp07_scout_batches (
                    batch_id TEXT PRIMARY KEY, source_id TEXT NOT NULL, domain TEXT NOT NULL,
                    known_at TEXT NOT NULL, body TEXT NOT NULL, envelope TEXT NOT NULL
                )""",
            "CREATE TABLE lp07_candidates (candidate_id TEXT PRIMARY KEY)",
            """CREATE TABLE lp07_candidate_observations (
                    candidate_id TEXT NOT NULL REFERENCES lp07_candidates(candidate_id),
                    batch_id TEXT NOT NULL REFERENCES lp07_scout_batches(batch_id),
                    PRIMARY KEY(candidate_id, batch_id)
                )""",
            """CREATE TABLE lp07_candidate_slot_dispositions (
                    candidate_id TEXT NOT NULL REFERENCES lp07_candidates(candidate_id), slot TEXT NOT NULL,
                    projected_at TEXT NOT NULL, signed_inputs TEXT NOT NULL,
                    PRIMARY KEY(candidate_id, slot)
                )""",
            "CREATE INDEX lp07_batch_schedule ON lp07_scout_batches(source_id, domain, known_at)",
        )
        with self._connect(_OfflineLLMStoreProfileV1.WATCH_BOOTSTRAP) as connection:
            connection.execute("BEGIN IMMEDIATE")
            _require(connection.execute("SELECT name FROM sqlite_schema LIMIT 1").fetchone() is None,
                     "LLM watch initialization requires its newly created empty database")
            for statement in schema:
                connection.execute(statement)
            connection.execute("INSERT INTO lp07_intelligence_root VALUES (1, ?)", (self.enrollment_id,))

    def _database_file_identity(self) -> tuple[int, int]:
        try:
            info = self._database.lstat()
            canonical = self._database.resolve(strict=True)
        except OSError as exc:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "LLM watch database is unavailable") from exc
        _require(canonical == self._database and stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and bool(info.st_ino)
                 and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                 "LLM model watch must be one unlinked regular database file")
        return info.st_dev, info.st_ino

    @property
    def custody_id(self) -> str:
        self._require_custody()
        return self._custody_id

    def _require_custody(self) -> None:
        _require(self._database_file_identity() == self._database_identity, "LLM watch database identity changed")

    @property
    def enrollment_id(self) -> str:
        return self._enrollment_id

    def _offline_watch_path_v1(self, profile: _OfflineLLMStoreProfileV1) -> Path:
        _require(
            profile is _OfflineLLMStoreProfileV1.WATCH_READ
            or (profile is _OfflineLLMStoreProfileV1.WATCH_BOOTSTRAP and self._watch_bootstrap)
            or (profile is _OfflineLLMStoreProfileV1.WATCH_WRITE and self._watch_enrolled),
            "LLM watch owner cannot open the requested offline profile",
        )
        self._require_custody()
        return self._database

    def _connect(self, profile: _OfflineLLMStoreProfileV1 = _OfflineLLMStoreProfileV1.WATCH_READ):
        return SQLiteReferenceAdapterV1._offline_llm_store_v1(self, profile)

    def bind_artifact_manager_v1(self, manager) -> None:
        """Attach one independently provisioned read owner at composition."""
        from .llm_artifact_manager import LLMArtifactManagerV1

        _require(type(manager) is LLMArtifactManagerV1
                 and manager.binding.model_enrollment_id == self.enrollment_id
                 and manager.binding.model_custody_id == self.custody_id
                 and (self._artifact_manager is None or self._artifact_manager is manager),
                 "LLM intelligence requires its exact canonical artifact manager")
        self._artifact_manager = manager

    def _quarantine_is_current(self, candidate, quarantine_ref, quarantine_host_id, quarantine_store_id) -> bool:
        manager = self._artifact_manager
        if manager is None or quarantine_ref is None:
            return False
        receipt = manager.read_current_quarantine_v1(
            candidate_id=candidate.candidate_id, revision=candidate.facts.revision,
            sha256=candidate.facts.artifact_sha256, total_bytes=candidate.facts.artifact_bytes,
            host_id=quarantine_host_id, store_id=quarantine_store_id, quarantine_ref=quarantine_ref,
        )
        return receipt is not None

    def slot_registry(self) -> tuple[tuple[LLMModelSlotV1, LLMModelSlotBindingV1 | None], ...]:
        return tuple((slot, self._slots.get(slot)) for slot in LLMModelSlotV1)

    def source_registry(self) -> tuple[LLMModelSourceV1, ...]:
        return self._authority.sources

    def _verify(self, payload, envelope, *, purpose, scope, evaluated_at):
        _require(type(envelope) is LLMModelEvidenceEnvelopeV1, "LLM signed evidence envelope required")
        verify_llm_model_evidence_v1(payload, envelope, self._keys.get(envelope.key_id),
                                     purpose=purpose, scope=scope, evaluated_at=evaluated_at)

    def verify_artifact_owner_evidence_v1(self, payload, envelope, *, purpose, scope, evaluated_at) -> None:
        """Verify the external artifact owner's proof without issuing a permit."""
        _require(type(purpose) is LLMModelEvidencePurposeV1 and purpose in {
            LLMModelEvidencePurposeV1.ARTIFACT_GATE_A, LLMModelEvidencePurposeV1.ARTIFACT_ROLLBACK,
        }, "LLM artifact owner verification purpose rejected")
        self._require_custody()
        self._verify(payload, envelope, purpose=purpose, scope=scope, evaluated_at=evaluated_at)

    @staticmethod
    def _scout_operation(operation: str) -> None:
        binding = resolve_lp07_scout_binding_v1()
        _require(binding.source_agent_id == "AGENT_NL_06" and binding.lane == "NEARLINE"
                 and binding.principal.current_principal_refs == ("research_agent",)
                 and operation in binding.allowed_operations and binding.escalation.source_agent_id == "AGENT_NL_05"
                 and binding.external_access == "ADMITTED_METADATA_VIA_CONTROLLED_RESEARCH_GATEWAY"
                 and not (binding.direct_provider_calls or binding.direct_network_calls or binding.public_inbound
                          or binding.production_slot_writes), "AGENT_NL_06 has no scoped offline authority")

    def _source_for(self, batch: LLMScoutBatchV1) -> LLMModelSourceV1:
        source = self._sources.get(batch.source_id)
        _require(source is not None and source.uri == batch.source_uri and source.rights_ref == batch.rights_ref
                 and batch.domain in source.domains, "LLM scouting source, rights or domain differs from enrollment")
        _require(all(candidate.quarantine_rights_ref is None
                     or candidate.quarantine_rights_ref == source.quarantine_rights_ref
                     for candidate in batch.candidates), "LLM artifact rights differ from the enrolled source scope")
        return source

    def record_scout(self, batch: LLMScoutBatchV1, envelope: LLMModelEvidenceEnvelopeV1, *,
                     evaluated_at: datetime) -> tuple[str, ...]:
        self._scout_operation("record_scout")
        _require(type(batch) is LLMScoutBatchV1, "LLM watch requires a closed signed scout batch")
        source = self._source_for(batch)
        self._verify(batch, envelope, purpose=LLMModelEvidencePurposeV1.SCOUT,
                     scope=source.source_id, evaluated_at=evaluated_at)
        body, proof = deterministic_json(batch), deterministic_json(envelope)
        candidate_ids = tuple(sorted(candidate.candidate_id for candidate in batch.candidates))
        cutoff = envelope.known_at.isoformat(timespec="microseconds")
        with self._connect(_OfflineLLMStoreProfileV1.WATCH_WRITE) as connection:
            connection.execute("BEGIN IMMEDIATE")
            previous = connection.execute(
                "SELECT body, envelope FROM lp07_scout_batches WHERE batch_id = ?", (batch.batch_id,),
            ).fetchone()
            if previous is not None:
                _require(previous == (body, proof), "LLM scout batch identity has conflicting evidence")
                return candidate_ids
            latest = connection.execute(
                "SELECT max(known_at) FROM lp07_scout_batches WHERE source_id = ? AND domain = ?",
                (source.source_id, batch.domain),
            ).fetchone()[0]
            _require(latest is None or latest < cutoff, "LLM scout observation did not advance its source clock")
            connection.execute("INSERT INTO lp07_scout_batches VALUES (?, ?, ?, ?, ?, ?)",
                               (batch.batch_id, batch.source_id, batch.domain, cutoff, body, proof))
            for candidate_id in candidate_ids:
                connection.execute("INSERT OR IGNORE INTO lp07_candidates VALUES (?)", (candidate_id,))
                connection.execute("INSERT INTO lp07_candidate_observations VALUES (?, ?)",
                                   (candidate_id, batch.batch_id))
        return candidate_ids

    def scout_due(self, source_id: str, domain: LLMScoutDomainV1, *,
                  evaluated_at: datetime) -> LLMReleaseScoutScheduleV1:
        now = _at(evaluated_at)
        source = self._sources.get(source_id)
        _require(source is not None and type(domain) is LLMScoutDomainV1 and domain in source.domains,
                 "LLM scout schedule source and domain are outside enrollment")
        with self._connect() as connection:
            value = connection.execute("""
                SELECT max(known_at) FROM lp07_scout_batches
                WHERE source_id = ? AND domain = ? AND known_at <= ?
            """, (source_id, domain, now.isoformat(timespec="microseconds"))).fetchone()[0]
        last = _at(datetime.fromisoformat(value)) if value is not None else None
        if domain is LLMScoutDomainV1.EXISTING_MODEL_UPDATES_AND_CHECKPOINTS:
            return LLMReleaseScoutScheduleV1(source_id, domain, last, None, True, "EVENT_DRIVEN")
        if last is None:
            due = now
        elif domain is LLMScoutDomainV1.QUARTERLY_OWNER_REVIEW:
            month = ((last.month - 1) // 3 + 1) * 3 + 1
            due = last.replace(year=last.year + (month == 13), month=month if month < 13 else 1,
                               day=1, hour=0, minute=0, second=0, microsecond=0)
        else:
            due = last + _CADENCE[domain]
        return LLMReleaseScoutScheduleV1(source_id, domain, last, due, now >= due, "CALENDAR")

    def due_scouts(self, *, evaluated_at: datetime) -> tuple[LLMReleaseScoutScheduleV1, ...]:
        """Return due observations to the existing research scheduler without fetching."""
        schedules = (self.scout_due(source.source_id, domain, evaluated_at=evaluated_at)
                     for source in self._authority.sources for domain in source.domains)
        return tuple(schedule for schedule in schedules if schedule.is_due)

    def _current_candidate(self, connection, candidate_id, evaluated_at) -> LLMCandidateModelCardV1 | None:
        rows = connection.execute("""
            SELECT b.batch_id, b.source_id, b.known_at, b.body, b.envelope FROM lp07_candidate_observations o
            JOIN lp07_scout_batches b ON o.batch_id = b.batch_id
            WHERE o.candidate_id = ?
            ORDER BY b.known_at DESC, b.source_id, b.batch_id
        """, (candidate_id,)).fetchall()
        cards = []
        artifact_identities = set()
        for batch_id, source_id, known_at, body, envelope_body in rows:
            _require(type(body) is str and len(body.encode("utf-8")) <= 262_144
                     and type(envelope_body) is str and len(envelope_body) <= 2048,
                     "LLM watch evidence exceeds its bounded size")
            signature = json.loads(envelope_body)
            _require(type(signature) is dict and deterministic_json(signature) == envelope_body,
                     "LLM watch evidence envelope is not canonical")
            signature["purpose"] = LLMModelEvidencePurposeV1(signature["purpose"])
            for field in ("known_at", "expires_at"):
                signature[field] = datetime.fromisoformat(signature[field])
            envelope = LLMModelEvidenceEnvelopeV1(**signature)
            _require(known_at == envelope.known_at.isoformat(timespec="microseconds"),
                     "LLM watch index disagrees with signed time")
            data = json.loads(body)
            _require(type(data) is dict and deterministic_json(data) == body, "LLM watch evidence body is not canonical")
            data["candidates"] = tuple(LLMModelCandidateFactsV1(
                **(row | {"model_class": LLMModelClassV1(row["model_class"])}),
            ) for row in data["candidates"])
            data["domain"] = LLMScoutDomainV1(data["domain"])
            batch = LLMScoutBatchV1(**data)
            _require((batch.batch_id, batch.source_id) == (batch_id, source_id),
                     "LLM watch index disagrees with its signed source")
            if envelope.known_at > evaluated_at:
                continue
            self._verify(batch, envelope, purpose=LLMModelEvidencePurposeV1.SCOUT,
                         scope=batch.source_id, evaluated_at=envelope.known_at)
            source = self._source_for(batch)
            facts = next((candidate for candidate in batch.candidates if candidate.candidate_id == candidate_id), None)
            _require(facts is not None, "LLM watch candidate index differs from signed source")
            artifact_identities.add(facts.artifact_identity)
            cards.append(LLMCandidateModelCardV1(
                candidate_id, facts, source.source_id, source.rights_ref, batch.batch_id,
                envelope.known_at, envelope.expires_at, "WATCH_ONLY", False,
            ))
        # A newer original supersedes earlier material for this identity, even after expiry.
        if not cards or evaluated_at >= cards[0].expires_at:
            return None
        conflict = len(artifact_identities) > 1
        return replace(cards[0], source_conflict=True, disposition="NO_CHANGE") if conflict else cards[0]

    def candidate(self, candidate_id: str, *, evaluated_at: datetime) -> LLMCandidateModelCardV1 | None:
        _require(_ident(candidate_id), "LLM candidate lookup requires an exact identity")
        with self._connect() as connection:
            return self._current_candidate(connection, candidate_id, _at(evaluated_at))

    def require_acquisition_candidate_v1(self, candidate_id: str, revision: str, sha256: str, *,
                                         evaluated_at: datetime) -> LLMCandidateModelCardV1:
        """Verify current signed model source for the separate artifact owner."""
        card = self.candidate(candidate_id, evaluated_at=evaluated_at)
        _require(card is not None and not card.source_conflict and card.facts.model_class in _ARTIFACT_MODELS
                 and card.facts.revision == revision and _digest(sha256) and card.facts.artifact_sha256 == sha256
                 and card.facts.quarantine_rights_ref is not None,
                 "Current signed artifact identity and source are required")
        return card

    def shortlist(self, *, evaluated_at: datetime) -> tuple[LLMCandidateModelCardV1, ...]:
        self._scout_operation("shortlist")
        now = _at(evaluated_at)
        with self._connect() as connection:
            connection.execute("BEGIN")
            identities = connection.execute("SELECT candidate_id FROM lp07_candidates ORDER BY candidate_id")
            cards = (self._current_candidate(connection, row[0], now) for row in identities)
            return tuple(card for card in cards if card is not None and not card.source_conflict
                         and card.facts.model_class is not LLMModelClassV1.NOT_ADMISSIBLE)

    def preview(
        self, candidate_id: str, slot: LLMModelSlotV1, *, evaluated_at: datetime,
        qualification: tuple[LLMModelQualificationV1, LLMModelEvidenceEnvelopeV1] | None = None,
        hosts: tuple[tuple[LLMHostFitAndCapacityReceiptV1, LLMModelEvidenceEnvelopeV1], ...] = (),
        benchmark: tuple[LLMModelBenchmarkEvidenceV1, LLMModelEvidenceEnvelopeV1] | None = None,
    ) -> LLMRefreshProposalV1:
        self._scout_operation("preview")
        _require(_ident(candidate_id) and type(slot) is LLMModelSlotV1 and type(hosts) is tuple and len(hosts) <= 64
                 and all(type(pair) is tuple and len(pair) == 2 for pair in hosts)
                 and (qualification is None or type(qualification) is tuple and len(qualification) == 2)
                 and (benchmark is None or type(benchmark) is tuple and len(benchmark) == 2),
                 "LLM preview requires a typed candidate, slot and bounded evidence")
        now = _at(evaluated_at)
        candidate = self.candidate(candidate_id, evaluated_at=now)
        _require(candidate is not None, "LLM candidate has no current signed observation")
        proposal = self._project(candidate, slot, qualification, hosts, benchmark, now)
        self._scout_operation("record_no_change")
        with self._connect(_OfflineLLMStoreProfileV1.WATCH_WRITE) as connection:
            connection.execute("BEGIN IMMEDIATE")
            _require(self._current_candidate(connection, candidate_id, now) == candidate,
                     "LLM candidate evidence changed while computing its owner preview")
            stamp = now.isoformat(timespec="microseconds")
            inputs = deterministic_json({
                "qualification": qualification,
                "hosts": tuple(sorted(hosts, key=lambda pair: pair[0].host_id)),
                "benchmark": benchmark,
            })
            _require(len(inputs.encode("utf-8")) <= 262_144, "LLM review proof set exceeds its bounded size")
            previous = connection.execute("""
                SELECT projected_at, signed_inputs FROM lp07_candidate_slot_dispositions
                WHERE candidate_id = ? AND slot = ?
            """, (candidate_id, slot)).fetchone()
            _require(previous is None or previous[0] < stamp or previous == (stamp, inputs),
                     "LLM disposition time regressed or conflicted")
            connection.execute("""
                INSERT INTO lp07_candidate_slot_dispositions VALUES (?, ?, ?, ?)
                ON CONFLICT(candidate_id, slot) DO UPDATE SET
                    projected_at = excluded.projected_at, signed_inputs = excluded.signed_inputs
            """, (candidate_id, slot, stamp, inputs))
            return proposal

    @staticmethod
    def _restore_pair(raw, record_type, states: tuple[str, ...] = ()):
        if raw is None:
            return None
        _require(type(raw) is list and len(raw) == 2 and all(type(part) is dict for part in raw),
                 "LLM retained evidence must be an exact signed pair")
        payload, envelope = raw
        payload["slot"] = LLMModelSlotV1(payload["slot"])
        for field in states:
            payload[field] = LLMReviewResultV1(payload[field])
        if record_type is LLMModelBenchmarkEvidenceV1:
            payload["evidence_scope"] = LLMModelEvidenceScopeV1(payload["evidence_scope"])
        envelope["purpose"] = LLMModelEvidencePurposeV1(envelope["purpose"])
        for field in ("known_at", "expires_at"):
            envelope[field] = _at(envelope[field])
        return record_type(**payload), LLMModelEvidenceEnvelopeV1(**envelope)

    @classmethod
    def _read_retained_inputs(cls, serialized):
        _require(type(serialized) is str and len(serialized.encode("utf-8")) <= 262_144,
                 "LLM retained evidence exceeds its bounded size")
        raw = json.loads(serialized)
        _require(type(raw) is dict and set(raw) == {"qualification", "hosts", "benchmark"}
                 and type(raw["hosts"]) is list and len(raw["hosts"]) <= 64
                 and all(pair is not None for pair in raw["hosts"])
                 and deterministic_json(raw) == serialized, "LLM retained evidence has a noncanonical shape")
        qualification = cls._restore_pair(raw["qualification"], LLMModelQualificationV1, (
            "license_status", "supply_chain_status", "runtime_status", "quantization_status", "provider_status",
        ))
        hosts = tuple(cls._restore_pair(pair, LLMHostFitAndCapacityReceiptV1, ("status",)) for pair in raw["hosts"])
        benchmark = cls._restore_pair(raw["benchmark"], LLMModelBenchmarkEvidenceV1)
        return qualification, hosts, benchmark

    def _project(self, candidate, slot, qualification, hosts, benchmark, now):
        slot_binding = self._slots.get(slot)
        reasons = []
        headroom = []
        facts = candidate.facts
        if candidate.source_conflict:
            reasons.append("CONFLICTING_CURRENT_MODEL_SOURCES")
        if facts.model_class in _ARTIFACT_MODELS and facts.quarantine_rights_ref is None:
            reasons.append("ARTIFACT_QUARANTINE_RIGHTS_UNAVAILABLE")
        if facts.model_class is LLMModelClassV1.NOT_ADMISSIBLE:
            reasons.append("MODEL_CLASS_NOT_ADMISSIBLE")
        if slot_binding is None:
            reasons.append("SLOT_BINDING_UNAVAILABLE")
        elif slot_binding.slot_memory_limit_bytes is None:
            reasons.append("OWNER_SLOT_MEMORY_LIMIT_UNAVAILABLE")

        quarantine_ref = quarantine_host_id = quarantine_store_id = None
        if qualification is None:
            reasons.append("RIGHTS_SECURITY_RUNTIME_QUALIFICATION_UNAVAILABLE")
        else:
            review, evidence = qualification
            _require(type(review) is LLMModelQualificationV1 and review.slot is slot
                     and review.candidate_id == candidate.candidate_id and review.artifact_sha256 == facts.artifact_sha256
                     and review.source_batch_ref == candidate.source_batch_ref
                     and review.source_document_sha256 == facts.source_document_sha256,
                     "LLM model qualification must join the current candidate source and slot")
            self._verify(review, evidence, purpose=LLMModelEvidencePurposeV1.QUALIFICATION,
                         scope=slot.value, evaluated_at=now)
            quarantine_ref = review.quarantine_integrity_ref
            quarantine_host_id = review.quarantine_host_id
            quarantine_store_id = review.quarantine_store_id
            if facts.quarantine_rights_ref is not None and (
                review.license_ref != facts.license_ref or review.supply_chain_ref != facts.supply_chain_review_ref
            ):
                reasons.append("QUARANTINE_SOURCE_ADMISSION_DIFFERS_FROM_QUALIFICATION")
            for status, reason in (
                (review.license_status, "LICENSE_RIGHTS_UNQUALIFIED"),
                (review.supply_chain_status, "SUPPLY_CHAIN_UNQUALIFIED"),
                (review.runtime_status, "INFERENCE_RUNTIME_UNQUALIFIED"),
                (review.quantization_status, "QUANTIZATION_UNQUALIFIED"),
            ):
                if status is not LLMReviewResultV1.QUALIFIED:
                    reasons.append(reason)
            if facts.model_class in _PROVIDER_MODELS and review.provider_status is not LLMReviewResultV1.QUALIFIED:
                reasons.append("PROVIDER_BOUNDARY_UNQUALIFIED")

        observed_hosts = set()
        total_slot_demand = 0
        reserves = dict(slot_binding.host_hotpath_reserves) if slot_binding is not None else {}
        if slot_binding is not None and not reserves:
            reasons.append("OWNER_HOTPATH_RESERVE_POLICY_UNAVAILABLE")
        for receipt, evidence in hosts:
            _require(type(receipt) is LLMHostFitAndCapacityReceiptV1 and receipt.slot is slot
                     and receipt.candidate_id == candidate.candidate_id and receipt.host_id not in observed_hosts
                     and slot_binding is not None and receipt.host_id in slot_binding.host_ids,
                     "LLM host receipt must identify a unique affected host and exact candidate slot")
            self._verify(receipt, evidence, purpose=LLMModelEvidencePurposeV1.HOST,
                         scope=receipt.host_id, evaluated_at=now)
            observed_hosts.add(receipt.host_id)
            if receipt.status is not LLMReviewResultV1.QUALIFIED:
                reasons.append(f"HOST_FIT_UNVERIFIED:{receipt.host_id}")
                continue
            total_slot_demand += receipt.incremental_model_bytes
            remaining = receipt.available_memory_bytes - receipt.incremental_model_bytes
            required_hotpath_reserve = max(receipt.hotpath_reserve_bytes, reserves.get(receipt.host_id, 0))
            if remaining < required_hotpath_reserve:
                reasons.append(f"HOTPATH_RESERVE_INSUFFICIENT:{receipt.host_id}")
            if receipt.host_id in slot_binding.quantum_host_ids:
                quantum_bytes = remaining - required_hotpath_reserve
                headroom.append((receipt.host_id, quantum_bytes))
                if quantum_bytes < QUANTUM_RESERVE_BYTES:
                    reasons.append(f"QUANTUM_RESERVE_INSUFFICIENT:{receipt.host_id}")
        if slot_binding is not None:
            reasons.extend(f"CURRENT_HOST_EVIDENCE_UNAVAILABLE:{host_id}" for host_id in slot_binding.host_ids
                           if host_id not in observed_hosts)

        if slot_binding is not None and slot_binding.slot_memory_limit_bytes is not None:
            if total_slot_demand > slot_binding.slot_memory_limit_bytes:
                reasons.append("OWNER_SLOT_MEMORY_LIMIT_EXCEEDED")

        gate_a = "NO_CHANGE"
        if not reasons:
            gate_a = ("OWNER_ACQUISITION_REVIEW_PREVIEW" if facts.model_class in _ARTIFACT_MODELS
                      else "ARTIFACT_ACQUISITION_NOT_APPLICABLE")
        quarantine_verified = False
        if facts.model_class in _ARTIFACT_MODELS:
            quarantine_verified = self._quarantine_is_current(
                candidate, quarantine_ref, quarantine_host_id, quarantine_store_id,
            )
            if not quarantine_verified:
                reasons.append("CURRENT_SEALED_QUARANTINE_UNAVAILABLE")
        if benchmark is None:
            reasons.append("AUTHENTIC_BENCHMARK_EVIDENCE_UNAVAILABLE")
        else:
            from .llm_gateway import lp07_frozen_evaluation_corpus_v1

            corpus = lp07_frozen_evaluation_corpus_v1()
            review, evidence = benchmark
            _require(type(review) is LLMModelBenchmarkEvidenceV1 and slot_binding is not None and review.slot is slot
                     and review.candidate_id == candidate.candidate_id and review.artifact_sha256 == facts.artifact_sha256
                     and review.evaluation_protocol_ref == self._authority.evaluation_protocol_ref
                     and review.corpus_sha256 == self._authority.corpus_sha256 == corpus.corpus_sha256
                     and review.evaluation_protocol_ref == corpus.evaluation_protocol_ref
                     and review.cases == len(corpus.cases)
                     and review.incumbent_ref == slot_binding.incumbent_ref
                     and review.no_llm_ref == self._authority.no_llm_comparator_ref,
                     "LLM benchmark must bind the exact slot, frozen corpus and comparator references")
            self._verify(review, evidence, purpose=LLMModelEvidencePurposeV1.BENCHMARK,
                         scope=slot.value, evaluated_at=now)
            if review.evidence_scope is not LLMModelEvidenceScopeV1.AUTHORIZED_ISOLATED_RESEARCH:
                reasons.append("SOFTWARE_ONLY_EVIDENCE_CANNOT_SUPPORT_PROMOTION")
            if review.failed_hard_cases or review.candidate_score <= max(review.incumbent_score, review.no_llm_score):
                reasons.append("CHALLENGER_DID_NOT_BEAT_INCUMBENT_AND_NO_LLM")
        software = _software_reference_comparison(
            candidate.candidate_id, facts.artifact_sha256, self._authority.evaluation_protocol_ref,
            self._authority.corpus_sha256,
        )
        return LLMRefreshProposalV1(
            candidate.candidate_id, slot, facts.model_class, candidate.source_batch_ref, gate_a,
            "G1_PENDING", tuple(sorted((*reasons, "G1_INDEPENDENT_RESEARCH_AND_SLOT_UTILITY_UNAVAILABLE"))),
            self._authority.no_llm_comparator_ref, slot_binding.rollback_ref if slot_binding is not None else None,
            tuple(sorted(headroom)), quarantine_ref, quarantine_host_id, quarantine_store_id, quarantine_verified,
            "SOFTWARE_REFERENCE_VECTOR_ONLY" if software is not None else "SOFTWARE_EVALUATOR_RECEIPT_UNAVAILABLE",
            software,
        )

    def read_owner_view_v1(self, candidate_id: str, slot: LLMModelSlotV1, *,
                           evaluated_at: datetime) -> LLMOwnerResearchViewV1:
        """Reverify the original signed inputs and current quarantine before showing outcomes."""
        _require(_ident(candidate_id) and type(slot) is LLMModelSlotV1, "LLM owner view requires exact identities")
        now = _at(evaluated_at)
        stamp = now.isoformat(timespec="microseconds")
        slot_binding = self._slots.get(slot)
        projection = None
        candidate = None
        review_state = "OBSERVATION_UNAVAILABLE"
        disposition = "SOURCE_UNAVAILABLE_OR_EXPIRED"
        try:
            with self._connect() as connection:
                connection.execute("BEGIN")
                candidate = self._current_candidate(connection, candidate_id, now)
                row = connection.execute("""
                    SELECT projected_at, signed_inputs FROM lp07_candidate_slot_dispositions
                    WHERE candidate_id = ? AND slot = ? AND projected_at <= ?
                """, (candidate_id, slot, stamp)).fetchone()
            if candidate is not None:
                disposition = candidate.disposition
                review_state = "AWAITING_TYPED_EVIDENCE"
                if row is not None:
                    original_time = _at(row[0])
                    _require(original_time <= now, "LLM review timestamp cannot be after the requested cutoff")
                    qualification, hosts, benchmark = self._read_retained_inputs(row[1])
                    all_inputs = (*hosts, *(pair for pair in (qualification, benchmark) if pair is not None))
                    _require(all(proof.known_at <= original_time for _, proof in all_inputs),
                             "LLM review timestamp predates its evidence")
                    projection = self._project(candidate, slot, qualification, hosts, benchmark, now)
                    disposition = "NO_CHANGE"
                    review_state = "REVERIFIED"
        except (KeyError, TypeError, ValueError):
            disposition = "NO_CHANGE"
            review_state = "RETAINED_EVIDENCE_UNAVAILABLE_OR_INVALID"

        return LLMOwnerResearchViewV1(
            candidate_id, slot, disposition, candidate.facts.model_class if candidate is not None else None,
            candidate.source_id if candidate is not None else None,
            candidate.source_batch_ref if candidate is not None else None,
            candidate.source_rights_ref if candidate is not None else None,
            candidate.known_at if candidate is not None else None, candidate.expires_at if candidate is not None else None,
            slot_binding.incumbent_ref if slot_binding is not None else None, self._authority.no_llm_comparator_ref,
            slot_binding.rollback_ref if slot_binding is not None else None, projection, review_state,
        )
