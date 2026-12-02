"""External candidate source intake helpers."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..stage1_prediction_markets.qku_computation_control_plane.context import _native_ident
from ..stage1_prediction_markets.qku_computation_control_plane.errors import (
    ContractValidationError,
    ReasonCode,
)
from ..stage1_prediction_markets.qku_computation_control_plane.implementation_registry import (
    CURRENT_IMPLEMENTATION_REGISTRY,
)
from ..stage1_prediction_markets.qku_computation_control_plane.llm_gateway import (
    PromptAndToolTaintPolicyV1,
)
from ..stage1_prediction_markets.qku_computation_control_plane.specification import (
    CURRENT_FORMULA_REQUIREMENTS,
)


def candidate_source_row(
    *,
    source_id: str,
    source_url: str,
    source_class: str,
    topic: str,
    plugin_family_mapping: str,
) -> dict[str, object]:
    return {
        "source_id": source_id,
        "scout_query": topic,
        "source_url": source_url,
        "source_class": source_class,
        "topic": topic,
        "plugin_family_mapping": plugin_family_mapping,
        "source_truth_accepted": False,
        "replay_paper_route": "PR162E_ExternalCandidateToPluginMap.report.json",
        "owner_agent_route": "External Scout Agent",
        "confidence": "CANDIDATE_PROVISIONAL",
    }


class ResearchSubmissionKindV1(StrEnum):
    FORMULA = "FORMULA"
    STRATEGY = "STRATEGY"


@dataclass(frozen=True, slots=True)
class ResearchSubmissionV1:
    proposal_ref: str
    kind: ResearchSubmissionKindV1
    original_evidence_ref: str
    component_id: str
    component_version: str
    description: str

    def __post_init__(self) -> None:
        for value in (self.proposal_ref, self.original_evidence_ref, self.component_id, self.component_version):
            _native_ident(value)
        if type(self.kind) is not ResearchSubmissionKindV1 or type(self.description) is not str:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "invalid research submission")


@dataclass(frozen=True, slots=True)
class ProvisionalResearchSubmissionV1:
    proposal_ref: str
    kind: ResearchSubmissionKindV1
    original_evidence_ref: str
    actor_id: str
    actor_admission_ref: str
    component_id: str
    component_version: str
    disposition: str


def _normalize_research_submission_v1(
    submission: ResearchSubmissionV1,
    *,
    actor_id: str,
    actor_admission_ref: str,
    maximum_description_bytes: int,
) -> ProvisionalResearchSubmissionV1:
    """Record existing admitted author lineage and provisional intent, never execution."""
    _native_ident(actor_id)
    _native_ident(actor_admission_ref)
    if type(submission) is not ResearchSubmissionV1 or (
        type(maximum_description_bytes) is not int or maximum_description_bytes < 1
    ):
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "research intake scope is incomplete")
    text = submission.description
    try:
        text_bytes = text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "research proposal text is invalid") from exc
    if not text.strip() or len(text_bytes) > maximum_description_bytes:
        raise ContractValidationError(ReasonCode.BUDGET_EXCEEDED, "research proposal text exceeds its scope")
    if not PromptAndToolTaintPolicyV1.permits_text(text):
        raise ContractValidationError(ReasonCode.DATA_SCOPE_MISMATCH, "tainted research proposal text")
    implementation = CURRENT_IMPLEMENTATION_REGISTRY.get(submission.component_id)
    registered = (
        submission.kind is ResearchSubmissionKindV1.FORMULA
        and submission.component_id in CURRENT_FORMULA_REQUIREMENTS
        and implementation is not None
        and submission.component_version == implementation.contract.specification_version
    )
    return ProvisionalResearchSubmissionV1(
        proposal_ref=submission.proposal_ref,
        kind=submission.kind,
        original_evidence_ref=submission.original_evidence_ref,
        actor_id=actor_id,
        actor_admission_ref=actor_admission_ref,
        component_id=submission.component_id,
        component_version=submission.component_version,
        disposition="REGISTRY_CONTEXT_REQUIRED" if registered else "PROVISIONAL_MATERIALIZATION_BACKLOG",
    )
