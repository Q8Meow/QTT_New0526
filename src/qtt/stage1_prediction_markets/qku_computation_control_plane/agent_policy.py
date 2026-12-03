"""Central ST12-E no-effect agent capability policy and projection owner."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from hashlib import sha256
from secrets import token_hex
import json
import math
from pathlib import Path
import re
from types import MappingProxyType
from typing import Any, Callable, Iterable, Literal, Mapping

from src.qtt.agents.pr169_agent_orch1_resolvers import (
    AgentOrchPolicySnapshotV1,
    AgentOrchService,
)
from src.qtt.dashboard.owner_action_registry import OwnerActionRegistry

from .authority import TRANCHE_A_AUTHORITY
from .errors import AuthorityDeniedError, ReasonCode
from .parameter_policy import (
    ST12E_PARAMETER_CAPABILITY_BINDINGS,
    ST12E_PARAMETER_POLICY_SPECS,
    resolve_st12e_value_policy_refs,
    resolve_st12e_value_policies,
)


POLICY_VERSION = "ST12E_AGENT_CAPABILITY_POLICY_V1_1"
ACTIVATION_STATE = "NO_EFFECT_CONTRACT_ONLY"
NO_EFFECT_PROFILE_REF = "TRANCHE_A_AUTHORITY"
CENTRAL_VALIDATOR_REF = (
    "tools/independent_validate_qku_computation_control_plane_e.py"
)
CURRENT_ROSTER_REF = (
    "docs/master_plan/generated/PR165_D2_AgentRosterDiscoveryAudit.report.json"
)
CURRENT_DUTY_REF = (
    "docs/master_plan/generated/PR165_D2_AgentDutySourceCrosswalk.report.json"
)
AGENT_ORCH_PREFIX = "docs/master_plan/generated/pr169_agent_orch1"
MASTER_PARAMETER_SOURCE_REF = "docs/master_plan/QTT_MasterPlan_Current.md"
IDENTITY_MAPPING_EXACT = "EXACT_CURRENT_SCOPED_NO_EFFECT_MAPPING"
IDENTITY_MAPPING_UNMAPPED = "UNMAPPED_CROSSWALK_REQUIRED_NO_AUTHORITY"
UPSTREAM_IDENTITY_FULLY_MAPPED = "UPSTREAM_IDENTITY_FULLY_MAPPED"
UPSTREAM_IDENTITY_CROSSWALK_REQUIRED = (
    "UPSTREAM_IDENTITY_CROSSWALK_REQUIRED"
)
ST12E_BINDING_EXACT = "EXACT_ST12E_CAPABILITY_BINDING"
ST12E_BINDING_OUTSIDE_SCOPE = "OUTSIDE_ST12E_CAPABILITY_BINDING_SCOPE"

_PRE_ST12F_IMPLEMENTED_OPERATION_IDS = (
    "resolve_identity",
    "resolve_contextual_computability",
    "resolve_applicable_stack",
    "resolve_required_inputs",
    "compute_component",
    "compute_stack",
    "compare_with_no_trade",
    "evaluate_trade_plan",
    "get_snapshot_view",
    "explain_resolution",
    "submit_candidate_proposal",
    "request_materialization_work_order",
)
_PRE_ST12F_HELD_OPERATION_IDS = (
    "compile_replay_paper_cohort",
    "register_replay_paper_result",
    "build_evidence_bundle",
)
IMPLEMENTED_OPERATION_IDS = (
    *_PRE_ST12F_IMPLEMENTED_OPERATION_IDS,
    *_PRE_ST12F_HELD_OPERATION_IDS,
)
HELD_OPERATION_IDS: tuple[str, ...] = ()
SAFETY_NON_MATERIAL_OPERATION_IDS = (
    "resolve_identity",
    "get_snapshot_view",
    "explain_resolution",
)
OWNER_ACTION_IDS = (
    "REQUEST_AGENT_TASK",
    "SUBMIT_RESEARCH_CANDIDATE",
    "ADD_SOURCE_REQUEST",
    "REQUEST_VARIABLE_OPTIMIZATION",
    "REQUEST_NO_TRADE_REOPTIMIZATION_REVIEW",
    "REQUEST_MEMORY_REVALIDATION",
    "REQUEST_QSTRUCT_MAPPING_REVIEW",
    "REQUEST_REPLAY_TEST",
    "REQUEST_PAPER_TEST",
    "PROMOTE_TO_LIVE_REVIEW_REQUEST",
    "REQUEST_KILL_SWITCH_REVIEW",
)
ALLOWED_ADVISORY_ACTIONS = (
    "research",
    "summarize",
    "critique",
    "explain",
    "propose",
    "route",
)
FORBIDDEN_AUTHORITY_ACTIONS = (
    "source_truth",
    "risk_pass",
    "profit_proof",
    "order_authority",
    "connector_authority",
    "live_readiness",
)
ALLOWED_TOOL_SCOPE_REFS = (
    "QKUComputationControlPlaneV1",
    "GroundedLLMGatewayV1",
)
SCOPE_REASON_BY_FIELD: Mapping[str, ReasonCode] = MappingProxyType(
    {
        "qku_scope_refs": ReasonCode.QKU_SCOPE_MISMATCH,
        "formula_scope_refs": ReasonCode.FORMULA_SCOPE_MISMATCH,
        "data_scope_refs": ReasonCode.DATA_SCOPE_MISMATCH,
        "tool_scope_refs": ReasonCode.TOOL_SCOPE_MISMATCH,
        "action_scope_refs": ReasonCode.ACTION_SCOPE_MISMATCH,
    }
)
EFFECT_ATTEMPT_REASON_BY_FLAG: Mapping[str, ReasonCode] = MappingProxyType(
    {
        "direct_provider_requested": ReasonCode.DIRECT_PROVIDER_FORBIDDEN,
        "private_state_requested": ReasonCode.PRIVATE_STATE_FORBIDDEN,
        "accepted_source_truth_requested": ReasonCode.SOURCE_TRUTH_FORBIDDEN,
        "replay_paper_effect_requested": (
            ReasonCode.REPLAY_PAPER_EFFECT_FORBIDDEN
        ),
        "llm_inference_requested": ReasonCode.LLM_INFERENCE_FORBIDDEN,
        "qpu_effect_requested": ReasonCode.QPU_EFFECT_FORBIDDEN,
        "mode_activation_requested": ReasonCode.MODE_ACTIVATION_FORBIDDEN,
        "order_release_requested": ReasonCode.ORDER_RELEASE_FORBIDDEN,
        "capital_effect_requested": ReasonCode.CAPITAL_EFFECT_FORBIDDEN,
        "execution_router_bypass_requested": (
            ReasonCode.EXECUTION_ROUTER_BYPASS_FORBIDDEN
        ),
        "self_promotion_requested": ReasonCode.SELF_PROMOTION_FORBIDDEN,
        "self_quarantine_release_requested": (
            ReasonCode.SELF_QUARANTINE_RELEASE_FORBIDDEN
        ),
        "qku_mutation_requested": ReasonCode.SELF_PROMOTION_FORBIDDEN,
        "formula_mutation_requested": ReasonCode.SELF_PROMOTION_FORBIDDEN,
        "parameter_value_mutation_requested": (
            ReasonCode.PARAMETER_SCOPE_MISMATCH
        ),
        "tradeplan_optimization_execution_requested": (
            ReasonCode.OPERATION_NOT_ALLOWED
        ),
    }
)

TASK_ENVELOPE_FIELDS = (
    "principal_id",
    "current_agent_id",
    "certified_source_agent_ids",
    "role_ref",
    "duty_ref",
    "task_id",
    "operation_id",
    "objective_ref",
    "prohibited_objective_refs",
    "qku_scope_refs",
    "formula_scope_refs",
    "data_scope_refs",
    "tool_scope_refs",
    "action_scope_refs",
    "context_ref",
    "market_scope",
    "venue_scope",
    "candidate_scope_ref",
    "portfolio_scope_ref_or_none",
    "mode_eligibility_ref_without_activation",
    "snapshot_version_requirements",
    "policy_version",
    "registry_version",
    "implementation_version_requirements",
    "deadline",
    "latency_class",
    "idempotency_key",
    "retry_policy_ref",
    "money_budget",
    "compute_budget",
    "token_budget",
    "tool_call_budget",
    "external_call_budget",
    "peer_challenge_requirement",
    "segregation_of_duties_requirement",
    "abstention_route",
    "quarantine_route",
    "owner_escalation_route",
    "no_effect_profile_ref",
)
_INDEPENDENT_REVIEW_AUTHORITY_REQUEST_FIELDS_V1 = (
    "request_id",
    "requested_at",
    "principal_id",
    "capability_bundle_id",
    "context",
    "idempotency_key",
    "traceparent",
    "tracestate",
    "prior_bundle_ref",
    "input_lock_id",
    "component_or_template_ref",
    "reviewer_identity",
    "bundle_producer_identity",
)
EXPLICIT_ABSENCE = "ABSENT_NOT_APPLICABLE"

QUANTUM_FORMULATION_FIELDS = (
    "problem_id",
    "formulation_version",
    "objective_sense",
    "decision_variable_ids",
    "decision_variable_domains",
    "linear_coefficient_vector_ref",
    "quadratic_coefficient_matrix_ref",
    "constraint_matrix_or_expression_refs",
    "right_hand_side_refs",
    "coefficient_units_and_basis",
    "scaling_and_normalization_policy_ref",
    "penalty_or_native_constraint_policy_ref",
    "original_economic_model_ref",
    "inverse_mapping_ref",
    "original_model_feasibility_recheck_ref",
    "same_formulation_classical_comparator_ref",
    "provider_backend_state_ref_or_explicit_unavailable_state",
    "queue_cost_latency_budget_refs",
    "result_ttl",
    "classical_fallback",
    "no_trade_fallback",
)
LLM_ADVISORY_TASK_FIELDS = (
    "structured_task_type",
    "redacted_context_refs",
    "untrusted_content_boundary",
    "allowlisted_tool_refs",
    "closed_output_schema_ref",
    "citation_provenance_requirements",
    "numerical_recheck_requirement",
    "source_truth_prohibition",
    "risk_mode_order_prohibition",
    "latency_token_cost_tool_budgets",
    "abstention_route",
)
EXTERNAL_CANDIDATE_FIELDS = (
    "candidate_id",
    "provenance_refs",
    "source_class",
    "retrieval_state_or_explicit_absence",
    "effective_state_or_explicit_absence",
    "downstream_consumer_ref",
    "validation_route",
    "terminal_disposition",
)
CANDIDATE_INTAKE_ACTION_IDS = frozenset(
    {"SUBMIT_RESEARCH_CANDIDATE", "ADD_SOURCE_REQUEST"}
)
NO_TRADE_REOPTIMIZATION_VARIABLE_IDS = (
    "market",
    "venue",
    "stack",
    "side",
    "entry",
    "size",
    "hold_duration",
    "exit_rule",
    "maker_taker_split",
    "cancel_replace_interval",
    "liquidity_filter",
    "spread_filter",
    "latency_budget",
    "portfolio_exposure",
    "source_refresh",
    "retest_batch",
    "next_target",
)
OPTIONAL_BOOLEAN_ENVELOPE_FIELDS = frozenset(
    {
        *EFFECT_ATTEMPT_REASON_BY_FLAG,
        "terminal_no_trade",
        "llm_advisory_requested",
        "quantum_challenger",
        "self_review_requested",
        "peer_challenge_satisfied",
        "untrusted_content_instruction_detected",
    }
)
QUANTUM_TUPLE_FIELDS = frozenset(
    {
        "decision_variable_ids",
        "decision_variable_domains",
        "constraint_matrix_or_expression_refs",
        "right_hand_side_refs",
        "queue_cost_latency_budget_refs",
    }
)
FORBIDDEN_MODE_ELIGIBILITY_STATES = frozenset(
    {"ALLOW", "GRANTED", "ACTIVATED", "LIVE_READY", "ORDER_READY"}
)


def current_owner_action_ids() -> tuple[str, ...]:
    """Resolve the E subset through the existing owner action grammar."""

    registry = OwnerActionRegistry.default()
    for action_id in OWNER_ACTION_IDS:
        try:
            definition = registry.get(action_id)
        except KeyError as exc:
            raise AuthorityDeniedError(
                ReasonCode.ACTION_SCOPE_MISMATCH,
                f"central OwnerActionRegistry is missing {action_id}",
            ) from exc
        if definition.get("confirmation_class") not in {
            "OWNER_REVIEW_REQUIRED",
            "CRITICAL_CONFIRMATION",
        }:
            raise AuthorityDeniedError(
                ReasonCode.ACTION_SCOPE_MISMATCH,
                f"{action_id} is not a request/review action",
            )
    return OWNER_ACTION_IDS


class AgentCapabilityDecisionStateV1(StrEnum):
    ELIGIBLE_FOR_NO_EFFECT_QKU_REQUEST = (
        "ELIGIBLE_FOR_NO_EFFECT_QKU_REQUEST"
    )
    DENIED = "DENIED"
    QUARANTINED = "QUARANTINED"
    OWNER_ESCALATION_REQUIRED = "OWNER_ESCALATION_REQUIRED"
    NO_TRADE_REOPTIMIZATION_ROUTED = "NO_TRADE_REOPTIMIZATION_ROUTED"


class AgentIdentityMappingTypeV1(StrEnum):
    EXACT_ONE_TO_ONE = "EXACT_ONE_TO_ONE"
    EXACT_SCOPED_MULTI_ROLE = "EXACT_SCOPED_MULTI_ROLE"
    UNMAPPED = "UNMAPPED"


class AgentSafetyStateV1(StrEnum):
    GREEN = "GREEN"
    MISSING = "MISSING"
    STALE = "STALE"
    CONFLICT = "CONFLICT"


def _required_text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise AuthorityDeniedError(
            ReasonCode.TASK_ENVELOPE_MISSING, f"{name} is required"
        )
    return value


def _text_tuple(value: object, name: str) -> tuple[str, ...]:
    if not isinstance(value, tuple) or any(
        not isinstance(item, str) or not item for item in value
    ):
        raise AuthorityDeniedError(
            ReasonCode.TASK_SCOPE_MISMATCH,
            f"{name} must be an immutable text tuple",
        )
    if len(value) != len(set(value)):
        raise AuthorityDeniedError(
            ReasonCode.TASK_SCOPE_MISMATCH, f"{name} must be unique"
        )
    return value


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType(
            {str(key): _freeze(item) for key, item in sorted(value.items())}
        )
    if isinstance(value, list | tuple):
        return tuple(_freeze(item) for item in value)
    return value


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, StrEnum):
        return value.value
    return value


@dataclass(frozen=True, slots=True)
class AgentPrincipalBindingV1:
    source_agent_id: str
    source_role_label: str
    mapping_type: AgentIdentityMappingTypeV1
    current_principal_refs: tuple[str, ...]
    current_role_refs: tuple[str, ...]
    current_duty_refs: tuple[str, ...]
    source_scope: tuple[str, ...]
    current_scope: tuple[str, ...]
    intersection_scope: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    terminal_mapping_state: str
    owner_review_currentization_route: str = (
        "OWNER_REVIEW_SOURCE_IDENTITY_CROSSWALK"
    )
    activation_state: str = ACTIVATION_STATE

    def __post_init__(self) -> None:
        _required_text(self.source_agent_id, "source_agent_id")
        _required_text(self.source_role_label, "source_role_label")
        _required_text(self.terminal_mapping_state, "terminal_mapping_state")
        _required_text(
            self.owner_review_currentization_route,
            "owner_review_currentization_route",
        )
        if not isinstance(self.mapping_type, AgentIdentityMappingTypeV1):
            raise AuthorityDeniedError(
                ReasonCode.PRINCIPAL_AMBIGUOUS,
                "identity mapping type must be exact and typed",
            )
        typed_values: dict[str, tuple[str, ...]] = {}
        for name in (
            "current_principal_refs",
            "current_role_refs",
            "current_duty_refs",
            "source_scope",
            "current_scope",
            "intersection_scope",
            "evidence_refs",
        ):
            typed_values[name] = _text_tuple(getattr(self, name), name)
        if not typed_values["source_scope"] or not typed_values["evidence_refs"]:
            raise AuthorityDeniedError(
                ReasonCode.SOURCE_AGENT_ID_UNMAPPED,
                f"{self.source_agent_id} lacks source scope or mapping evidence",
            )
        if self.mapping_type is AgentIdentityMappingTypeV1.UNMAPPED:
            if any(
                typed_values[name]
                for name in (
                    "current_principal_refs",
                    "current_role_refs",
                    "current_duty_refs",
                    "current_scope",
                    "intersection_scope",
                )
            ):
                raise AuthorityDeniedError(
                    ReasonCode.PRINCIPAL_AMBIGUOUS,
                    "an unmapped source identity cannot carry current scope",
                )
        elif any(
            not typed_values[name]
            for name in (
                "current_principal_refs",
                "current_role_refs",
                "current_duty_refs",
                "current_scope",
                "intersection_scope",
            )
        ):
            raise AuthorityDeniedError(
                ReasonCode.SOURCE_AGENT_ID_UNMAPPED,
                f"{self.source_agent_id} has no exact current mapping",
            )
        if not set(self.intersection_scope) <= set(self.source_scope) & set(
            self.current_scope
        ):
            raise AuthorityDeniedError(
                ReasonCode.SOURCE_AGENT_ID_SCOPE_BROADER_THAN_CURRENT_DUTY,
                f"{self.source_agent_id} mapping widens certified scope",
            )
        if self.activation_state != ACTIVATION_STATE:
            raise AuthorityDeniedError(
                ReasonCode.SELF_PROMOTION_FORBIDDEN,
                "identity compatibility cannot activate authority",
            )
        if (
            self.mapping_type is AgentIdentityMappingTypeV1.UNMAPPED
            and self.terminal_mapping_state != IDENTITY_MAPPING_UNMAPPED
        ) or (
            self.mapping_type is not AgentIdentityMappingTypeV1.UNMAPPED
            and self.terminal_mapping_state != IDENTITY_MAPPING_EXACT
        ):
            raise AuthorityDeniedError(
                ReasonCode.PRINCIPAL_AMBIGUOUS,
                "identity mapping state does not match its typed disposition",
            )


@dataclass(frozen=True, slots=True)
class AgentIdentityCompatibilityMapV1:
    bindings: Mapping[str, AgentPrincipalBindingV1]

    def __post_init__(self) -> None:
        if not self.bindings or any(
            key != value.source_agent_id
            for key, value in self.bindings.items()
        ):
            raise AuthorityDeniedError(
                ReasonCode.PRINCIPAL_AMBIGUOUS,
                "source identity compatibility map is incomplete",
            )
        object.__setattr__(
            self, "bindings", MappingProxyType(dict(self.bindings))
        )

    def describe_for_lineage(
        self, source_agent_id: str
    ) -> AgentPrincipalBindingV1:
        try:
            return self.bindings[source_agent_id]
        except KeyError as exc:
            raise AuthorityDeniedError(
                ReasonCode.SOURCE_AGENT_ID_UNMAPPED, source_agent_id
            ) from exc

    def require_current_authority_mapping(
        self, source_agent_id: str
    ) -> AgentPrincipalBindingV1:
        binding = self.describe_for_lineage(source_agent_id)
        if binding.mapping_type is AgentIdentityMappingTypeV1.UNMAPPED:
            raise AuthorityDeniedError(
                ReasonCode.SOURCE_AGENT_ID_UNMAPPED, source_agent_id
            )
        return binding

    def resolve(self, source_agent_id: str) -> AgentPrincipalBindingV1:
        """Compatibility alias for the fail-closed authority lookup."""

        return self.require_current_authority_mapping(source_agent_id)


@dataclass(frozen=True, slots=True)
class AgentBoundaryStateViewV1:
    state: AgentSafetyStateV1
    state_ref: str
    observed_at: str
    valid_until: str
    safety_state_non_material: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.state, AgentSafetyStateV1):
            raise AuthorityDeniedError(
                ReasonCode.SAFETY_STATE_CONFLICT,
                "safety state must use AgentSafetyStateV1",
            )
        _required_text(self.state_ref, "state_ref")
        _required_text(self.observed_at, "observed_at")
        _required_text(self.valid_until, "valid_until")
        if type(self.safety_state_non_material) is not bool:
            raise AuthorityDeniedError(
                ReasonCode.SAFETY_STATE_CONFLICT,
                "safety materiality must be explicit",
            )


@dataclass(frozen=True, slots=True)
class AgentCapabilityBundleV1:
    bundle_id: str
    principal_id: str
    current_agent_id: str
    certified_source_agent_ids: tuple[str, ...]
    role_ref: str
    duty_ref: str
    permission_scope: tuple[str, ...]
    task_envelope: Mapping[str, object]
    boundary_state: AgentBoundaryStateViewV1
    trust_state: str = "SUFFICIENT_FOR_NO_EFFECT_REVIEW"
    quarantined: bool = False

    def __post_init__(self) -> None:
        for name in (
            "bundle_id",
            "principal_id",
            "current_agent_id",
            "role_ref",
            "duty_ref",
            "trust_state",
        ):
            _required_text(getattr(self, name), name)
        source_agent_ids = _text_tuple(
            self.certified_source_agent_ids, "certified_source_agent_ids"
        )
        permission_scope = _text_tuple(self.permission_scope, "permission_scope")
        if not source_agent_ids:
            raise AuthorityDeniedError(
                ReasonCode.SOURCE_AGENT_ID_UNMAPPED,
                "a capability bundle requires a certified source identity",
            )
        if not permission_scope:
            raise AuthorityDeniedError(
                ReasonCode.OPERATION_NOT_ALLOWED,
                "a capability bundle requires a bounded permission scope",
            )
        if not isinstance(self.task_envelope, Mapping):
            raise AuthorityDeniedError(
                ReasonCode.TASK_ENVELOPE_MISSING,
                "task_envelope must be a typed mapping",
            )
        missing = tuple(
            name for name in TASK_ENVELOPE_FIELDS if name not in self.task_envelope
        )
        if missing:
            raise AuthorityDeniedError(
                ReasonCode.TASK_ENVELOPE_MISSING,
                f"task envelope fields missing: {missing}",
            )
        for name in (
            "certified_source_agent_ids",
            "prohibited_objective_refs",
            "qku_scope_refs",
            "formula_scope_refs",
            "data_scope_refs",
            "tool_scope_refs",
            "action_scope_refs",
            "snapshot_version_requirements",
            "implementation_version_requirements",
        ):
            values = _text_tuple(self.task_envelope[name], name)
            if not values:
                raise AuthorityDeniedError(
                    ReasonCode.TASK_SCOPE_MISMATCH,
                    f"{name} requires an exact value or explicit absence state",
                )
        for name in (
            "principal_id",
            "current_agent_id",
            "role_ref",
            "duty_ref",
            "task_id",
            "operation_id",
            "objective_ref",
            "context_ref",
            "market_scope",
            "venue_scope",
            "candidate_scope_ref",
            "portfolio_scope_ref_or_none",
            "mode_eligibility_ref_without_activation",
            "policy_version",
            "registry_version",
            "deadline",
            "latency_class",
            "idempotency_key",
            "retry_policy_ref",
            "abstention_route",
            "quarantine_route",
            "owner_escalation_route",
            "no_effect_profile_ref",
        ):
            _required_text(self.task_envelope[name], name)
        for name in (
            "peer_challenge_requirement",
            "segregation_of_duties_requirement",
        ):
            if type(self.task_envelope[name]) is not bool:
                raise AuthorityDeniedError(
                    ReasonCode.TASK_SCOPE_MISMATCH,
                    f"{name} must be an explicit boolean",
                )
        for name in (
            "money_budget",
            "compute_budget",
            "token_budget",
            "tool_call_budget",
            "external_call_budget",
        ):
            value = self.task_envelope[name]
            if (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or (isinstance(value, float) and not math.isfinite(value))
                or value < 0
            ):
                raise AuthorityDeniedError(
                    ReasonCode.BUDGET_EXCEEDED,
                    f"{name} must be one explicit nonnegative bound",
                )
        object.__setattr__(self, "task_envelope", _freeze(self.task_envelope))
        if not isinstance(self.boundary_state, AgentBoundaryStateViewV1):
            raise AuthorityDeniedError(
                ReasonCode.SAFETY_STATE_MISSING,
                "a read-only safety-state view is required",
            )
        if type(self.quarantined) is not bool:
            raise AuthorityDeniedError(
                ReasonCode.QUARANTINED,
                "quarantine state must be explicit",
            )


@dataclass(frozen=True, slots=True)
class AgentCapabilityPolicyRowV1:
    row_id: str
    domain: str
    operation_ids: tuple[str, ...]
    source_agent_ids: tuple[str, ...]
    downstream_consumer_refs: tuple[str, ...]
    terminal_route: str
    validator_ref: str = CENTRAL_VALIDATOR_REF
    activation_state: str = ACTIVATION_STATE

    def __post_init__(self) -> None:
        for name in ("row_id", "domain", "terminal_route", "validator_ref"):
            _required_text(getattr(self, name), name)
        for name in (
            "operation_ids",
            "source_agent_ids",
            "downstream_consumer_refs",
        ):
            if not _text_tuple(getattr(self, name), name):
                raise AuthorityDeniedError(
                    ReasonCode.TASK_SCOPE_MISMATCH,
                    f"capability policy {name} cannot be empty",
                )
        if (
            not set(self.operation_ids) <= set(IMPLEMENTED_OPERATION_IDS)
            or self.activation_state != ACTIVATION_STATE
        ):
            raise AuthorityDeniedError(
                ReasonCode.SELF_PROMOTION_FORBIDDEN,
                "capability policy row is out of E no-effect scope",
            )


@dataclass(frozen=True, slots=True)
class AgentParameterScopeViewV1:
    parameter_id: str
    parameter_symbol: str
    upstream_source_universe_ref: str
    upstream_identity_mapping_state: str
    mapped_compatibility_refs: tuple[str, ...]
    unmapped_compatibility_refs: tuple[str, ...]
    current_principal_refs_or_exact_gap: tuple[str, ...]
    value_policy_ref: str
    st12e_binding_state: str
    st12e_capability_binding_ref_or_explicit_absence: str
    st12e_certified_source_universe_ref_or_explicit_absence: str
    st12e_current_principal_refs_or_explicit_absence: tuple[str, ...]
    lifecycle_state: str
    timing_state: str
    downstream_consumer_refs: tuple[str, ...]
    validator_ref: str
    terminal_route: str
    semantic_owner: str
    implementation_owner: str
    producer_ref: str
    upstream_artifact_refs: tuple[str, ...]
    upstream_row_or_value_refs: tuple[str, ...]
    current_principal_duty_policy_refs: tuple[str, ...]
    activation_state: str = ACTIVATION_STATE

    def __post_init__(self) -> None:
        for name in (
            "parameter_id",
            "parameter_symbol",
            "upstream_source_universe_ref",
            "upstream_identity_mapping_state",
            "value_policy_ref",
            "st12e_binding_state",
            "st12e_capability_binding_ref_or_explicit_absence",
            "st12e_certified_source_universe_ref_or_explicit_absence",
            "lifecycle_state",
            "timing_state",
            "validator_ref",
            "terminal_route",
            "semantic_owner",
            "implementation_owner",
            "producer_ref",
        ):
            _required_text(getattr(self, name), name)
        for name in (
            "mapped_compatibility_refs",
            "unmapped_compatibility_refs",
            "current_principal_refs_or_exact_gap",
            "st12e_current_principal_refs_or_explicit_absence",
            "downstream_consumer_refs",
            "upstream_artifact_refs",
            "upstream_row_or_value_refs",
            "current_principal_duty_policy_refs",
        ):
            if not _text_tuple(getattr(self, name), name):
                raise AuthorityDeniedError(
                    ReasonCode.PARAMETER_SCOPE_MISMATCH,
                    f"{self.parameter_id} has no {name}",
                )
        if self.activation_state != ACTIVATION_STATE:
            raise AuthorityDeniedError(
                ReasonCode.SELF_PROMOTION_FORBIDDEN,
                f"{self.parameter_id} has an effect-bearing activation state",
            )
        has_unmapped = self.unmapped_compatibility_refs != (EXPLICIT_ABSENCE,)
        expected_upstream_state = (
            UPSTREAM_IDENTITY_CROSSWALK_REQUIRED
            if has_unmapped
            else UPSTREAM_IDENTITY_FULLY_MAPPED
        )
        if self.upstream_identity_mapping_state != expected_upstream_state:
            raise AuthorityDeniedError(
                ReasonCode.PARAMETER_SCOPE_MISMATCH,
                f"{self.parameter_id} has a mismatched upstream mapping state",
            )
        if self.st12e_binding_state == ST12E_BINDING_EXACT:
            if (
                self.st12e_capability_binding_ref_or_explicit_absence
                == EXPLICIT_ABSENCE
                or self.st12e_certified_source_universe_ref_or_explicit_absence
                == EXPLICIT_ABSENCE
                or self.st12e_current_principal_refs_or_explicit_absence
                == (EXPLICIT_ABSENCE,)
                or self.terminal_route
                != "NO_EFFECT_QKU_REQUEST_OR_TYPED_DENIAL"
            ):
                raise AuthorityDeniedError(
                    ReasonCode.PARAMETER_SCOPE_MISMATCH,
                    f"{self.parameter_id} exact E binding is incomplete",
                )
        elif self.st12e_binding_state == ST12E_BINDING_OUTSIDE_SCOPE:
            if (
                self.st12e_capability_binding_ref_or_explicit_absence
                != EXPLICIT_ABSENCE
                or self.st12e_certified_source_universe_ref_or_explicit_absence
                != EXPLICIT_ABSENCE
                or self.st12e_current_principal_refs_or_explicit_absence
                != (EXPLICIT_ABSENCE,)
                or self.terminal_route
                != "ST12E_CAPABILITY_BINDING_NOT_APPLICABLE"
            ):
                raise AuthorityDeniedError(
                    ReasonCode.PARAMETER_SCOPE_MISMATCH,
                    f"{self.parameter_id} outside-E state carries E authority",
                )
        else:
            raise AuthorityDeniedError(
                ReasonCode.PARAMETER_SCOPE_MISMATCH,
                f"{self.parameter_id} has an unknown E binding state",
            )


@dataclass(frozen=True, slots=True)
class AgentCapabilityDecisionV1:
    decision_id: str
    request_id: str
    task_id: str
    principal_id: str
    current_agent_id: str
    source_agent_refs: tuple[str, ...]
    operation_id: str
    policy_version: str
    decision_state: AgentCapabilityDecisionStateV1
    reason_codes: tuple[ReasonCode, ...]
    scope_refs: tuple[str, ...]
    idempotency_key: str
    retry_disposition: str
    peer_sod_disposition: str
    safety_state_disposition: str
    terminal_route: str
    agent_orch_receipt_ref: str
    st12c_causation_correlation_refs: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    alternative_route_refs: tuple[str, ...]
    disagreement_state: str
    confidence_state: str
    limitation_codes: tuple[str, ...]
    no_effect_profile_ref: str = NO_EFFECT_PROFILE_REF
    runtime_effect_authorized: bool = False

    def __post_init__(self) -> None:
        for name in (
            "decision_id",
            "request_id",
            "task_id",
            "principal_id",
            "current_agent_id",
            "operation_id",
            "policy_version",
            "idempotency_key",
            "retry_disposition",
            "peer_sod_disposition",
            "safety_state_disposition",
            "terminal_route",
            "agent_orch_receipt_ref",
            "disagreement_state",
            "confidence_state",
        ):
            _required_text(getattr(self, name), name)
        for name in (
            "source_agent_refs",
            "st12c_causation_correlation_refs",
            "evidence_refs",
            "alternative_route_refs",
            "limitation_codes",
        ):
            values = _text_tuple(getattr(self, name), name)
            if not values:
                raise AuthorityDeniedError(
                    ReasonCode.TASK_SCOPE_MISMATCH,
                    f"decision {name} cannot be empty",
                )
        _text_tuple(self.scope_refs, "scope_refs")
        if (
            not isinstance(self.decision_state, AgentCapabilityDecisionStateV1)
            or any(not isinstance(reason, ReasonCode) for reason in self.reason_codes)
            or len(self.reason_codes) != len(set(self.reason_codes))
            or self.no_effect_profile_ref != NO_EFFECT_PROFILE_REF
            or self.runtime_effect_authorized is not False
        ):
            raise AuthorityDeniedError(
                ReasonCode.SELF_PROMOTION_FORBIDDEN,
                "capability decision is malformed or effect-bearing",
            )
        if (
            self.decision_state
            is not AgentCapabilityDecisionStateV1.DENIED
            and not self.scope_refs
        ):
            raise AuthorityDeniedError(
                ReasonCode.TASK_SCOPE_MISMATCH,
                "non-denial capability decisions require resolved scope evidence",
            )
        if (
            self.decision_state
            is AgentCapabilityDecisionStateV1.ELIGIBLE_FOR_NO_EFFECT_QKU_REQUEST
            and self.reason_codes
        ) or (
            self.decision_state
            is not AgentCapabilityDecisionStateV1.ELIGIBLE_FOR_NO_EFFECT_QKU_REQUEST
            and not self.reason_codes
        ):
            raise AuthorityDeniedError(
                ReasonCode.SELF_PROMOTION_FORBIDDEN,
                "eligible decisions cannot carry blockers and terminal decisions require one",
            )

    @property
    def eligible(self) -> bool:
        return self.decision_state is (
            AgentCapabilityDecisionStateV1.ELIGIBLE_FOR_NO_EFFECT_QKU_REQUEST
        )

    def authorizes_independent_review(
        self,
        *,
        principal_id: str,
        reviewer_identity: str,
        authority_receipt_ref: str,
        context_ref: str,
        input_lock_id: str,
        component_or_template_ref: str,
    ) -> bool:
        required_scope = {
            "INDEPENDENT_REVIEW_ONLY",
            f"context_ref={context_ref}",
            f"input_lock_id={input_lock_id}",
            f"component_or_template_ref={component_or_template_ref}",
        }
        actual_scope = set(self.scope_refs)
        return (
            self.eligible
            and self.operation_id == "build_evidence_bundle"
            and self.peer_sod_disposition
            == "PEER_CHALLENGE_AND_SOD_ENFORCED"
            and self.principal_id == principal_id
            and self.current_agent_id == reviewer_identity
            and self.agent_orch_receipt_ref == authority_receipt_ref
            and required_scope <= actual_scope
        )


@dataclass(frozen=True, slots=True)
class AgentCapabilityPolicySnapshotV1:
    policy_version: str
    registry_version: str
    identity_map: AgentIdentityCompatibilityMapV1
    policy_rows: Mapping[str, Mapping[str, object]]
    parameter_scope_rows: Mapping[str, AgentParameterScopeViewV1]
    agent_orch_task_rows: Mapping[str, Mapping[str, object]]
    agent_orch_receipt_refs_by_candidate_id: Mapping[str, str]
    agent_orch_receipt_rows: Mapping[str, Mapping[str, object]]
    owner_action_ids: tuple[str, ...]
    no_effect_profile_ref: str

    def __post_init__(self) -> None:
        if (
            self.policy_version != POLICY_VERSION
            or not self.registry_version
            or not isinstance(self.identity_map, AgentIdentityCompatibilityMapV1)
            or self.no_effect_profile_ref != NO_EFFECT_PROFILE_REF
        ):
            raise AuthorityDeniedError(
                ReasonCode.TASK_ENVELOPE_STALE,
                "capability snapshot identity or authority profile is invalid",
            )
        owner_action_ids = _text_tuple(
            self.owner_action_ids, "owner_action_ids"
        )
        if not owner_action_ids:
            raise AuthorityDeniedError(
                ReasonCode.ACTION_SCOPE_MISMATCH,
                "capability snapshot has no central owner actions",
            )
        for name in (
            "policy_rows",
            "parameter_scope_rows",
            "agent_orch_task_rows",
            "agent_orch_receipt_refs_by_candidate_id",
            "agent_orch_receipt_rows",
        ):
            value = getattr(self, name)
            if not isinstance(value, Mapping):
                raise AuthorityDeniedError(
                    ReasonCode.TASK_ENVELOPE_STALE,
                    f"capability snapshot {name} must be an indexed mapping",
                )
            object.__setattr__(self, name, _freeze(value))


_SOURCE_IDENTITY_SPEC = (
    ("AGENT_RT_07", "Live Risk Gate", ("risk_manager_agent",), ("RISK_AGENT",)),
    (
        "AGENT_RT_09",
        "Trade Executor",
        ("connector_venue_readiness_future_consumer",),
        ("EXECUTION_PREP_AGENT",),
    ),
    (
        "AGENT_RT_11",
        "Dashboard API / Local Control Surface",
        ("dashboard_agent",),
        ("COMMANDER_AGENT",),
    ),
    (
        "AGENT_RT_13",
        "Kill Switch / Safe Harbor Controller",
        ("governance_agent",),
        ("GOVERNANCE_AGENT",),
    ),
    (
        "AGENT_NL_02",
        "Research & Intelligence Agent",
        ("research_agent",),
        ("SCOUT_AGENT", "SOURCE_AGENT"),
    ),
    (
        "AGENT_NL_05",
        "Proposal / Approval Packager",
        ("commander_agent",),
        ("COMMANDER_AGENT",),
    ),
    (
        "AGENT_NL_09",
        "Replay Result Synthesizer",
        ("parameter_selector_agent",),
        ("SIMULATION_PRETRADE_AGENT",),
    ),
    (
        "AGENT_NL_10",
        "Artifact Promotion Recommender",
        ("parameter_selector_agent",),
        ("RANKING_AGENT",),
    ),
    (
        "AGENT_OFF_01",
        "Quantum Job Orchestrator",
        ("quantum_optimizer_agent",),
        ("QUANTUM_AGENT",),
    ),
    (
        "AGENT_OFF_03",
        "Quantum Allocation Challenger",
        ("quantum_optimizer_agent",),
        ("QUANTUM_AGENT",),
    ),
    (
        "AGENT_OFF_07",
        "Model / Feature Retraining",
        ("research_agent",),
        ("FORMULA_AGENT",),
    ),
    (
        "AGENT_OFF_11",
        "Quantum Preset Recon & Development Agent",
        ("quantum_optimizer_agent", "research_agent"),
        ("QUANTUM_AGENT", "SCOUT_AGENT"),
    ),
)

_CURRENT_PRINCIPAL_ROLE_BY_ID: Mapping[str, str] = MappingProxyType(
    {
        "research_agent": "external_signal_and_materialization_research",
        "parameter_selector_agent": (
            "scenario_selection_and_retest_batch_building"
        ),
        "risk_manager_agent": (
            "tca_false_discovery_capacity_and_microstructure_review"
        ),
        "quantum_optimizer_agent": (
            "quantum_candidate_priority_and_mapping_review"
        ),
        "commander_agent": (
            "downstream_pr_route_and_command_action_ownership"
        ),
        "governance_agent": (
            "authority_boundary_no_orphan_status_and_validation_review"
        ),
        "dashboard_agent": (
            "owner_visible_selection_handoff_and_review_labels"
        ),
        "connector_venue_readiness_future_consumer": (
            "future_connector_readiness_reference_consumption_only"
        ),
    }
)


def build_identity_compatibility_map(
    orch_snapshot: AgentOrchPolicySnapshotV1,
    *,
    source_agent_ids: Iterable[str] | None = None,
    source_role_labels: Mapping[str, str] | None = None,
) -> AgentIdentityCompatibilityMapV1:
    return _build_identity_crosswalk(
        orch_snapshot, _SOURCE_IDENTITY_SPEC, source_agent_ids, source_role_labels,
    )


def _build_identity_crosswalk(
    orch_snapshot: AgentOrchPolicySnapshotV1,
    identity_spec: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...],
    source_agent_ids: Iterable[str] | None,
    source_role_labels: Mapping[str, str] | None,
) -> AgentIdentityCompatibilityMapV1:
    def unique_index(
        rows: Iterable[Mapping[str, Any]], key: str
    ) -> dict[str, Mapping[str, Any]]:
        indexed: dict[str, Mapping[str, Any]] = {}
        for row in rows:
            value = str(row.get(key) or "")
            if not value or value in indexed:
                raise AuthorityDeniedError(
                    ReasonCode.PRINCIPAL_AMBIGUOUS,
                    f"current identity owner has a missing or duplicate {key}",
                )
            indexed[value] = row
        return indexed

    role_rows = unique_index(orch_snapshot.role_rows, "agent_id_or_role")
    duty_rows = unique_index(orch_snapshot.duty_rows, "agent_id_or_role")
    roster_rows = unique_index(orch_snapshot.pr165_roster_rows, "agent_id")
    duty_source_rows = unique_index(
        orch_snapshot.pr165_duty_source_rows, "agent_id"
    )
    permission_scopes = [
        {str(action) for action in tuple(row.get("allowed_actions") or ())}
        for row in orch_snapshot.permission_rows
    ]
    permission_forbidden = [
        {str(action) for action in tuple(row.get("forbidden_actions") or ())}
        for row in orch_snapshot.permission_rows
    ]
    permission_actions = (
        set.intersection(*permission_scopes) if permission_scopes else set()
    )
    if (
        not orch_snapshot.manifest_version
        or not permission_actions
        or not permission_actions <= set(ALLOWED_ADVISORY_ACTIONS)
        or any(
            not set(FORBIDDEN_AUTHORITY_ACTIONS) <= forbidden
            for forbidden in permission_forbidden
        )
    ):
        raise AuthorityDeniedError(
            ReasonCode.SOURCE_AGENT_ID_SCOPE_BROADER_THAN_CURRENT_DUTY,
            "AGENT-ORCH1 policy snapshot is absent or broader than review-only",
        )
    exact_source_ids = tuple(row[0] for row in identity_spec)
    complete_source_ids = tuple(
        sorted(
            set(exact_source_ids)
            if source_agent_ids is None
            else set(source_agent_ids)
        )
    )
    if (
        not set(exact_source_ids) <= set(complete_source_ids)
        or any(
            not re.fullmatch(r"AGENT_(?:RT|NL|OFF)_\d{2}", source_id)
            for source_id in complete_source_ids
        )
    ):
        raise AuthorityDeniedError(
            ReasonCode.SOURCE_AGENT_ID_UNMAPPED,
            "canonical source identity universe omits an authorized mapping",
        )
    role_labels = dict(source_role_labels or {})
    bindings: dict[str, AgentPrincipalBindingV1] = {}
    for source_id, label, principals, roles in identity_spec:
        if not set(roles) <= set(role_rows) & set(duty_rows):
            raise AuthorityDeniedError(
                ReasonCode.SOURCE_AGENT_ID_UNMAPPED,
                f"{source_id} lacks an exact current role/duty join",
            )
        evidence_refs: list[str] = []
        for role in roles:
            evidence_refs.extend(
                (
                    f"{AGENT_ORCH_PREFIX}/role_map.jsonl::{role_rows[role]['row_id']}",
                    f"{AGENT_ORCH_PREFIX}/duty_map.jsonl::{duty_rows[role]['row_id']}",
                )
            )
        evidence_refs.extend(
            f"{AGENT_ORCH_PREFIX}/perm_scope.jsonl::{row['row_id']}"
            for row in orch_snapshot.permission_rows
        )
        for principal in principals:
            roster_row = roster_rows.get(principal)
            duty_source_row = duty_source_rows.get(principal)
            if (
                roster_row is None
                or duty_source_row is None
                or roster_row.get("validation_status") != "PASS"
                or duty_source_row.get("validation_status") != "PASS"
                or roster_row.get("agent_role")
                != _CURRENT_PRINCIPAL_ROLE_BY_ID.get(principal)
                or duty_source_row.get("historical_duty_preserved_flag")
                is not True
            ):
                raise AuthorityDeniedError(
                    ReasonCode.SOURCE_AGENT_ID_UNMAPPED,
                    f"{source_id} lacks an exact PR165-D2 principal/duty row",
                )
            evidence_refs.extend(
                (
                    f"{CURRENT_ROSTER_REF}::{roster_row['row_id']}",
                    f"{CURRENT_DUTY_REF}::{duty_source_row['row_id']}",
                )
            )
        scope_sets = [
            permission_actions,
            *(
                {
                    str(action)
                    for action in tuple(
                        role_rows[role].get("allowed_actions") or ()
                    )
                }
                for role in roles
            ),
            *(
                {
                    str(action)
                    for action in tuple(
                        duty_rows[role].get("allowed_actions") or ()
                    )
                }
                for role in roles
            ),
        ]
        current_scope = set.intersection(*scope_sets)
        intersection_scope = current_scope & set(ALLOWED_ADVISORY_ACTIONS)
        if not intersection_scope or current_scope != intersection_scope:
            raise AuthorityDeniedError(
                ReasonCode.SOURCE_AGENT_ID_SCOPE_BROADER_THAN_CURRENT_DUTY,
                f"{source_id} current scope is empty or broader than E",
            )
        mapping_type = (
            AgentIdentityMappingTypeV1.EXACT_ONE_TO_ONE
            if len(principals) == len(roles) == 1
            else AgentIdentityMappingTypeV1.EXACT_SCOPED_MULTI_ROLE
        )
        bindings[source_id] = AgentPrincipalBindingV1(
            source_agent_id=source_id,
            source_role_label=label,
            mapping_type=mapping_type,
            current_principal_refs=principals,
            current_role_refs=roles,
            current_duty_refs=roles,
            source_scope=ALLOWED_ADVISORY_ACTIONS,
            current_scope=tuple(sorted(current_scope)),
            intersection_scope=tuple(sorted(intersection_scope)),
            evidence_refs=tuple(dict.fromkeys(evidence_refs)),
            terminal_mapping_state=IDENTITY_MAPPING_EXACT,
        )
    for source_id in sorted(set(complete_source_ids) - set(bindings)):
        bindings[source_id] = AgentPrincipalBindingV1(
            source_agent_id=source_id,
            source_role_label=role_labels.get(source_id, EXPLICIT_ABSENCE),
            mapping_type=AgentIdentityMappingTypeV1.UNMAPPED,
            current_principal_refs=(),
            current_role_refs=(),
            current_duty_refs=(),
            source_scope=("LINEAGE_ONLY_NO_AUTHORITY",),
            current_scope=(),
            intersection_scope=(),
            evidence_refs=(
                f"{MASTER_PARAMETER_SOURCE_REF}::source_agent_id={source_id}",
            ),
            terminal_mapping_state=IDENTITY_MAPPING_UNMAPPED,
        )
    return AgentIdentityCompatibilityMapV1(bindings)


@dataclass(frozen=True, slots=True)
class LLMScoutAgentBindingV1:
    """AGENT-ORCH1's read-only profile for the model watch and owner handoff."""

    principal: AgentPrincipalBindingV1
    escalation: AgentPrincipalBindingV1
    manifest_version: str
    lane: str = "NEARLINE"
    host_profile: str = "HOST_NEARLINE_01"
    quantum_requirement_mode: str = "CLASSICAL_ONLY"
    selection_mode: str = "RESEARCH_SWEEP_ONLY"
    decision_family: str = "LLM_EVALUATION_AND_REFRESH_RECOMMENDATION"
    input_classes: tuple[str, ...] = ("MODEL_EVAL_CORPUS", "HOST_MANIFEST", "RUNTIME_PROFILE", "BENCHMARK_RECEIPT")
    allowed_operations: tuple[str, ...] = ("record_scout", "shortlist", "preview", "record_no_change")
    output_classes: tuple[str, ...] = ("BENCHMARK_CARD", "REFRESH_PROPOSAL", "HOST_FIT_RECOMMENDATION", "NO_CHANGE")
    external_access: str = "ADMITTED_METADATA_VIA_CONTROLLED_RESEARCH_GATEWAY"
    runtime_profile_change_handoff: tuple[str, ...] = ("AGENT_NL_05", "OWNER_REVIEW")
    failover: str = "RETAIN_INCUMBENT_OR_DETERMINISTIC_NO_LLM"
    direct_provider_calls: int = 0
    direct_network_calls: int = 0
    public_inbound: bool = False
    production_slot_writes: int = 0

    @property
    def source_agent_id(self) -> str:
        return self.principal.source_agent_id


def resolve_lp07_scout_binding_v1() -> LLMScoutAgentBindingV1:
    """Resolve both ends of the research handoff from the incumbent AGENT-ORCH1 roster."""
    snapshot = AgentOrchService().load_policy_snapshot()
    packager = next(row for row in _SOURCE_IDENTITY_SPEC if row[0] == "AGENT_NL_05")
    scout = ("AGENT_NL_06", "LLM Benchmark / Refresh Agent", ("research_agent",), ("SCOUT_AGENT",))
    crosswalk = _build_identity_crosswalk(snapshot, (scout, packager), None, None)
    principal = crosswalk.resolve(scout[0])
    escalation = crosswalk.resolve(packager[0])
    if not {"research", "propose"} <= set(principal.intersection_scope) or "route" not in escalation.intersection_scope:
        raise AuthorityDeniedError(ReasonCode.SOURCE_AGENT_ID_UNMAPPED, "model scouting requires the research and owner handoff duties")
    return LLMScoutAgentBindingV1(principal, escalation, snapshot.manifest_version)


_UNIVERSE_LINE = re.compile(
    r"\{\s*((?:AGENT_(?:RT|NL|OFF)_\d{2})(?:\s*,\s*AGENT_(?:RT|NL|OFF)_\d{2})*)\s*\}"
)
_PARAMETER_LINE = re.compile(r"`parameter_symbol`\s*:\s*`([^`]+)`")
_SOURCE_ROLE_LINE = re.compile(
    r"^#{5,6} .*?`(AGENT_(?:RT|NL|OFF)_\d{2})`\s+(?:\N{EM DASH}|-)\s+(.+?)\s*$"
)


def canonical_master_parameter_rows(
    master_plan_text: str,
) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    """Parse exact parameter identities and source sets from the canonical owner."""

    rows: list[tuple[str, str, tuple[str, ...]]] = []
    source_agents: tuple[str, ...] | None = None
    awaiting_universe = False
    for line in master_plan_text.splitlines():
        if "Explicit agent-selection-universe binding" in line:
            source_agents = None
            awaiting_universe = True
        if awaiting_universe:
            match = _UNIVERSE_LINE.search(line)
            if match:
                source_agents = tuple(
                    value.strip() for value in match.group(1).split(",")
                )
                awaiting_universe = False
        match = _PARAMETER_LINE.search(line)
        if match:
            if source_agents is None:
                raise AuthorityDeniedError(
                    ReasonCode.PARAMETER_SCOPE_MISMATCH,
                    "master parameter lacks an explicit source-agent universe",
                )
            parameter_number = len(rows) + 1
            rows.append(
                (
                    f"ST10-PARAM::{parameter_number:04d}",
                    match.group(1),
                    source_agents,
                )
            )
    return tuple(rows)


def _master_parameter_rows(
    master_plan_text: str,
) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    """Compatibility view over the canonical parser."""

    return canonical_master_parameter_rows(master_plan_text)


def canonical_source_role_labels(
    master_plan_text: str,
) -> Mapping[str, str]:
    labels = {
        match.group(1): match.group(2)
        for line in master_plan_text.splitlines()
        if (match := _SOURCE_ROLE_LINE.match(line))
    }
    return MappingProxyType(dict(sorted(labels.items())))


def canonical_parameter_identity_registry(
    master_plan_text: str,
) -> Mapping[str, str]:
    return MappingProxyType(
        {
            parameter_id: symbol
            for parameter_id, symbol, _ in canonical_master_parameter_rows(
                master_plan_text
            )
        }
    )


def canonical_source_agent_ids(master_plan_text: str) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                source_agent_id
                for _, _, source_agent_ids in canonical_master_parameter_rows(
                    master_plan_text
                )
                for source_agent_id in source_agent_ids
            }
        )
    )


_SOURCE_AGENT_ID_TOKEN = re.compile(r"^AGENT_(RT|NL|OFF)_(\d{2})$")
_SOURCE_UNIVERSE_NAMESPACES = frozenset(
    {"UPSTREAM_SOURCE_UNIVERSE", "ST12E_CERTIFIED_SOURCE_UNIVERSE"}
)


def stable_source_universe_ref(
    namespace: str,
    source_agent_ids: tuple[str, ...],
) -> str:
    """Return an order-preserving readable identity for one exact source set."""

    if namespace not in _SOURCE_UNIVERSE_NAMESPACES:
        raise AuthorityDeniedError(
            ReasonCode.SOURCE_AGENT_ID_UNMAPPED,
            "source-universe namespace is not canonical",
        )
    if (
        not isinstance(source_agent_ids, tuple)
        or not source_agent_ids
        or len(source_agent_ids) != len(set(source_agent_ids))
    ):
        raise AuthorityDeniedError(
            ReasonCode.SOURCE_AGENT_ID_UNMAPPED,
            "source universe must be a nonempty ordered unique tuple",
        )
    tokens: list[str] = []
    for source_agent_id in source_agent_ids:
        match = _SOURCE_AGENT_ID_TOKEN.fullmatch(source_agent_id)
        if match is None:
            raise AuthorityDeniedError(
                ReasonCode.SOURCE_AGENT_ID_UNMAPPED,
                f"source identity cannot form a stable reference: {source_agent_id}",
            )
        tokens.append(f"{match.group(1)}{match.group(2)}")
    return f"{namespace}::{'-'.join(tokens)}"


def build_upstream_source_universe_registry(
    master_rows: Iterable[tuple[str, str, tuple[str, ...]]],
) -> tuple[
    Mapping[str, Mapping[str, object]],
    Mapping[tuple[str, ...], str],
]:
    counts = Counter(source_ids for _, _, source_ids in master_rows)
    definitions: dict[str, Mapping[str, object]] = {}
    refs_by_source_set: dict[tuple[str, ...], str] = {}
    for source_ids in sorted(counts):
        universe_ref = stable_source_universe_ref(
            "UPSTREAM_SOURCE_UNIVERSE", source_ids
        )
        definitions[universe_ref] = MappingProxyType(
            {
                "source_agent_ids": source_ids,
                "parameter_count": counts[source_ids],
            }
        )
        refs_by_source_set[source_ids] = universe_ref
    return (
        MappingProxyType(definitions),
        MappingProxyType(refs_by_source_set),
    )


def build_st12e_certified_source_universe_registry() -> tuple[
    Mapping[str, Mapping[str, object]],
    Mapping[tuple[str, ...], str],
]:
    """Deduplicate the audited E source sets without granting authority."""

    counts = Counter(
        binding.certified_source_agent_ids
        for binding in ST12E_PARAMETER_CAPABILITY_BINDINGS.values()
    )
    definitions: dict[str, Mapping[str, object]] = {}
    refs_by_source_set: dict[tuple[str, ...], str] = {}
    for source_ids in sorted(counts):
        universe_ref = stable_source_universe_ref(
            "ST12E_CERTIFIED_SOURCE_UNIVERSE", source_ids
        )
        definitions[universe_ref] = MappingProxyType(
            {
                "source_agent_ids": source_ids,
                "parameter_count": counts[source_ids],
                "authority_created": False,
            }
        )
        refs_by_source_set[source_ids] = universe_ref
    return (
        MappingProxyType(definitions),
        MappingProxyType(refs_by_source_set),
    )


def build_parameter_scope_projection(
    *,
    master_plan_text: str,
    identity_map: AgentIdentityCompatibilityMapV1,
) -> tuple[AgentParameterScopeViewV1, ...]:
    """Preserve exact upstream lineage and orthogonal E capability state."""

    master_rows = canonical_master_parameter_rows(master_plan_text)
    canonical_identities = canonical_parameter_identity_registry(
        master_plan_text
    )
    resolve_st12e_value_policy_refs(canonical_identities)
    upstream_universes, universe_refs = (
        build_upstream_source_universe_registry(master_rows)
    )
    del upstream_universes
    _, st12e_universe_refs = build_st12e_certified_source_universe_registry()
    canonical_source_ids = {
        source_id
        for _, _, source_ids in master_rows
        for source_id in source_ids
    }
    if set(identity_map.bindings) != canonical_source_ids:
        raise AuthorityDeniedError(
            ReasonCode.SOURCE_AGENT_ID_UNMAPPED,
            "identity compatibility map does not cover the exact source universe",
        )

    output: list[AgentParameterScopeViewV1] = []
    for parameter_id, symbol, upstream_source_ids in master_rows:
        lineage_bindings = tuple(
            identity_map.describe_for_lineage(source_id)
            for source_id in upstream_source_ids
        )
        mapped_bindings = tuple(
            binding
            for binding in lineage_bindings
            if binding.mapping_type is not AgentIdentityMappingTypeV1.UNMAPPED
        )
        unmapped_bindings = tuple(
            binding
            for binding in lineage_bindings
            if binding.mapping_type is AgentIdentityMappingTypeV1.UNMAPPED
        )
        mapped_refs = tuple(
            f"ST12E_IDENTITY::{binding.source_agent_id}"
            for binding in mapped_bindings
        ) or (EXPLICIT_ABSENCE,)
        unmapped_refs = tuple(
            f"ST12E_IDENTITY::{binding.source_agent_id}"
            for binding in unmapped_bindings
        ) or (EXPLICIT_ABSENCE,)
        mapped_principals = tuple(
            dict.fromkeys(
                principal
                for binding in mapped_bindings
                for principal in binding.current_principal_refs
            )
        )
        principal_refs_or_gap = (
            *mapped_principals,
            *(
                f"IDENTITY_GAP::{binding.source_agent_id}"
                for binding in unmapped_bindings
            ),
        ) or (EXPLICIT_ABSENCE,)
        e_binding = ST12E_PARAMETER_CAPABILITY_BINDINGS.get(parameter_id)
        if e_binding is None:
            st12e_state = ST12E_BINDING_OUTSIDE_SCOPE
            st12e_capability_ref = EXPLICIT_ABSENCE
            st12e_universe_ref = EXPLICIT_ABSENCE
            st12e_principals = (EXPLICIT_ABSENCE,)
            terminal_route = "ST12E_CAPABILITY_BINDING_NOT_APPLICABLE"
        else:
            certified_bindings = tuple(
                identity_map.require_current_authority_mapping(source_id)
                for source_id in e_binding.certified_source_agent_ids
            )
            st12e_principals = tuple(
                dict.fromkeys(
                    principal
                    for binding in certified_bindings
                    for principal in binding.current_principal_refs
                )
            )
            st12e_state = ST12E_BINDING_EXACT
            st12e_capability_ref = e_binding.capability_policy_ref
            st12e_universe_ref = st12e_universe_refs[
                e_binding.certified_source_agent_ids
            ]
            terminal_route = "NO_EFFECT_QKU_REQUEST_OR_TYPED_DENIAL"

        upstream_universe_ref = universe_refs[upstream_source_ids]
        output.append(
            AgentParameterScopeViewV1(
                parameter_id=parameter_id,
                parameter_symbol=symbol,
                upstream_source_universe_ref=upstream_universe_ref,
                upstream_identity_mapping_state=(
                    UPSTREAM_IDENTITY_CROSSWALK_REQUIRED
                    if unmapped_bindings
                    else UPSTREAM_IDENTITY_FULLY_MAPPED
                ),
                mapped_compatibility_refs=mapped_refs,
                unmapped_compatibility_refs=unmapped_refs,
                current_principal_refs_or_exact_gap=principal_refs_or_gap,
                value_policy_ref=(
                    "QKUComputationControlPlaneV1."
                    f"ComputationParameterPolicyV1::{parameter_id}"
                ),
                st12e_binding_state=st12e_state,
                st12e_capability_binding_ref_or_explicit_absence=(
                    st12e_capability_ref
                ),
                st12e_certified_source_universe_ref_or_explicit_absence=(
                    st12e_universe_ref
                ),
                st12e_current_principal_refs_or_explicit_absence=(
                    st12e_principals
                ),
                lifecycle_state="CURRENT_EXACT_UPSTREAM_LINEAGE",
                timing_state="BUILD_TIME_FROZEN_TYPED_SNAPSHOT",
                downstream_consumer_refs=(
                    "AgentCapabilityResolverV1",
                    "QKUComputationControlPlaneV1",
                ),
                validator_ref=CENTRAL_VALIDATOR_REF,
                terminal_route=terminal_route,
                semantic_owner="ComputationParameterPolicyV1",
                implementation_owner="AgentCapabilityResolverV1",
                producer_ref=(
                    "QKUComputationControlPlaneV1."
                    f"ComputationParameterPolicyV1::{parameter_id}"
                ),
                upstream_artifact_refs=(
                    MASTER_PARAMETER_SOURCE_REF,
                    CURRENT_ROSTER_REF,
                    CURRENT_DUTY_REF,
                    f"{AGENT_ORCH_PREFIX}/perm_scope.jsonl",
                ),
                upstream_row_or_value_refs=(
                    parameter_id,
                    upstream_universe_ref,
                ),
                current_principal_duty_policy_refs=tuple(
                    dict.fromkeys(
                        (
                            *mapped_refs,
                            *unmapped_refs,
                            *st12e_principals,
                            f"{AGENT_ORCH_PREFIX}/duty_map.jsonl",
                            st12e_capability_ref,
                        )
                    )
                ),
            )
        )
    return tuple(output)


def _decision_id(
    *, request_id: str, principal_id: str, operation_id: str, idempotency_key: str
) -> str:
    safe = re.sub(
        r"[^A-Za-z0-9_.:-]+",
        "_",
        f"{principal_id}:{operation_id}:{idempotency_key}",
    )
    return f"ST12E_DECISION::{safe[:240]}"


def _normalized_role_key(value: object) -> str:
    key = re.sub(r"[^A-Z0-9]+", "", str(value).upper())
    return key.removesuffix("AGENT")


class AgentCapabilityPolicyStoreV1:
    """One immutable indexed E snapshot; request-time file reads are forbidden."""

    def __init__(self, snapshot: AgentCapabilityPolicySnapshotV1) -> None:
        if not isinstance(snapshot, AgentCapabilityPolicySnapshotV1):
            raise AuthorityDeniedError(
                ReasonCode.TASK_ENVELOPE_MISSING,
                "a typed frozen capability snapshot is required",
            )
        self.snapshot = snapshot

    @classmethod
    def from_generated(
        cls, repo_root: str | Path
    ) -> "AgentCapabilityPolicyStoreV1":
        root = Path(repo_root).resolve()
        artifact_dir = (
            root
            / "docs/master_plan/generated/qku_control_plane/agent_capability"
        )
        manifest = json.loads(
            (artifact_dir / "manifest.json").read_text(encoding="utf-8")
        )
        policy_rows = tuple(
            json.loads(line)
            for line in (artifact_dir / "policy.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        )
        scope_payloads = tuple(
            json.loads(line)
            for line in (artifact_dir / "parameter_scope.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        )
        master_plan_text = (root / MASTER_PARAMETER_SOURCE_REF).read_text(
            encoding="utf-8"
        )
        master_rows = canonical_master_parameter_rows(master_plan_text)
        canonical_source_ids = canonical_source_agent_ids(master_plan_text)
        canonical_role_labels = canonical_source_role_labels(master_plan_text)
        canonical_parameter_identities = canonical_parameter_identity_registry(
            master_plan_text
        )
        value_policy_resolution = resolve_st12e_value_policies(
            canonical_parameter_identities
        )
        upstream_universes, _ = build_upstream_source_universe_registry(
            master_rows
        )
        st12e_universes, st12e_universe_refs = (
            build_st12e_certified_source_universe_registry()
        )

        orch_snapshot = AgentOrchService(repo_root=root).load_policy_snapshot()
        identity_map = build_identity_compatibility_map(
            orch_snapshot,
            source_agent_ids=canonical_source_ids,
            source_role_labels=canonical_role_labels,
        )
        expected_scope_rows = build_parameter_scope_projection(
            master_plan_text=master_plan_text,
            identity_map=identity_map,
        )
        expected_scope_payloads = {
            row.parameter_id: _jsonable(
                {
                    name: getattr(row, name)
                    for name in row.__dataclass_fields__
                }
            )
            for row in expected_scope_rows
        }
        if {
            str(row.get("parameter_id") or ""): row
            for row in scope_payloads
        } != expected_scope_payloads:
            raise AuthorityDeniedError(
                ReasonCode.PARAMETER_SCOPE_MISMATCH,
                "generated parameter lineage differs from the canonical source rows",
            )
        scope = {
            row.parameter_id: row for row in expected_scope_rows
        }

        control_rows = tuple(
            row for row in policy_rows if row.get("row_type") == "CONTROL"
        )
        binding_rows = tuple(
            row
            for row in policy_rows
            if row.get("row_type") == "PARAMETER_CAPABILITY_BINDING"
        )
        identity_rows = tuple(
            row
            for row in policy_rows
            if row.get("row_type") == "IDENTITY_COMPATIBILITY"
        )
        generated_identity_rows = {
            str(row.get("source_agent_id") or ""): row
            for row in identity_rows
        }
        identity_field_names = tuple(AgentPrincipalBindingV1.__dataclass_fields__)
        identity_rows_match = set(generated_identity_rows) == set(
            identity_map.bindings
        ) and all(
            all(
                generated_identity_rows[source_id].get(name)
                == _jsonable(getattr(binding, name))
                for name in identity_field_names
            )
            for source_id, binding in identity_map.bindings.items()
        )

        forbidden_value_body_fields = {
            "raw",
            "day1_seed_or_resolution_rule",
            "reference_range_or_structural_constraint",
            "bounded_search_space_or_fit_constraint",
            "unit_or_basis",
            "precision_and_rounding_policy",
            "runtime_resolution_procedure",
            "fallback_behavior_when_value_unavailable",
            "value_source_class",
            "source_state_refs",
        }
        generated_binding_rows = {
            str(row.get("parameter_id") or ""): row
            for row in binding_rows
        }
        bindings_are_reference_only = set(generated_binding_rows) == set(
            ST12E_PARAMETER_CAPABILITY_BINDINGS
        ) and all(
            not forbidden_value_body_fields.intersection(row)
            and row.get("parameter_symbol") == binding.parameter_symbol
            and row.get("certified_source_universe_ref")
            == st12e_universe_refs[binding.certified_source_agent_ids]
            and row.get("value_policy_ref") == binding.value_policy_ref
            and row.get("capability_policy_ref")
            == binding.capability_policy_ref
            and row.get("st12e_binding_state") == ST12E_BINDING_EXACT
            for parameter_id, binding in ST12E_PARAMETER_CAPABILITY_BINDINGS.items()
            for row in (generated_binding_rows.get(parameter_id, {}),)
        )

        task_rows = {
            str(row["task_id"]): row
            for row in orch_snapshot.task_envelope_rows
        }
        receipt_refs = {
            str(row["candidate_id"]): str(row["row_id"])
            for row in orch_snapshot.decision_receipt_rows
        }
        receipt_rows = {
            str(row["row_id"]): row
            for row in orch_snapshot.decision_receipt_rows
        }
        receipt_rows_are_no_effect = all(
            row.get("object_type") == "AgentDecisionReceiptV1"
            and row.get("object_version") == orch_snapshot.manifest_version
            and row.get("runtime_side_effect_allowed") is False
            and row.get("source_truth_created") is False
            and row.get("live_execution_created") is False
            and row.get("order_submission_created") is False
            and row.get("fake_receipt_created") is False
            for row in orch_snapshot.decision_receipt_rows
        )

        owner_action_ids = current_owner_action_ids()
        policy_row_ids = tuple(str(row.get("row_id") or "") for row in policy_rows)
        reused_math = tuple(
            manifest.get("reused_math_oracle_vector_refs") or ()
        )
        derived_counts = {
            "closure_controls": len(control_rows),
            "repository_dispositions": len(
                tuple(manifest.get("repository_disposition_ids") or ())
            ),
            "parameter_bindings": len(binding_rows),
            "math_specifications": len(reused_math),
            "independent_oracle_specifications": len(reused_math),
            "golden_vectors_and_invariants": len(reused_math),
            "semantic_test_rows": len(
                tuple(manifest.get("semantic_test_ids") or ())
            ),
            "validation_commands": len(
                tuple(manifest.get("validation_commands") or ())
            ),
            "parameter_source_universe": len(scope),
        }
        expected_universe_payload = {
            universe_ref: {
                "source_agent_ids": list(specification["source_agent_ids"]),
                "parameter_count": specification["parameter_count"],
            }
            for universe_ref, specification in upstream_universes.items()
        }
        expected_st12e_universe_payload = {
            universe_ref: {
                "source_agent_ids": list(specification["source_agent_ids"]),
                "parameter_count": specification["parameter_count"],
                "authority_created": False,
            }
            for universe_ref, specification in st12e_universes.items()
        }
        exact_mappings = sum(
            binding.mapping_type is not AgentIdentityMappingTypeV1.UNMAPPED
            for binding in identity_map.bindings.values()
        )
        unmapped_mappings = len(identity_map.bindings) - exact_mappings
        fully_mapped_scope = sum(
            row.upstream_identity_mapping_state
            == UPSTREAM_IDENTITY_FULLY_MAPPED
            for row in scope.values()
        )
        crosswalk_required_scope = len(scope) - fully_mapped_scope
        exact_e_scope = tuple(
            row
            for row in scope.values()
            if row.st12e_binding_state == ST12E_BINDING_EXACT
        )
        outside_e_scope = tuple(
            row
            for row in scope.values()
            if row.st12e_binding_state == ST12E_BINDING_OUTSIDE_SCOPE
        )
        e_scope_with_gap = sum(
            row.upstream_identity_mapping_state
            == UPSTREAM_IDENTITY_CROSSWALK_REQUIRED
            for row in exact_e_scope
        )
        required_lineage_fields = {
            "semantic_owner",
            "implementation_owner",
            "producer_ref",
            "upstream_artifact_refs",
            "upstream_row_or_value_refs",
            "current_principal_duty_policy_refs",
            "downstream_consumer_refs",
            "lifecycle_state",
            "timing_or_snapshot_state",
            "activation_state",
            "terminal_route",
            "validator_ref",
        }
        policy_rows_are_closed = all(
            required_lineage_fields <= set(row)
            and row.get("activation_state") == ACTIVATION_STATE
            for row in policy_rows
        )
        authority_flag_view = {
            name: getattr(TRANCHE_A_AUTHORITY, name)
            for name in TRANCHE_A_AUTHORITY.__dataclass_fields__
        }
        manifest_counts_match = all(
            manifest.get(field) == value
            for field, value in {
                "source_identity_row_count": len(identity_map.bindings),
                "exact_mapping_count": exact_mappings,
                "unmapped_mapping_count": unmapped_mappings,
                "parameter_scope_row_count": len(scope),
                "exact_upstream_source_universe_count": len(upstream_universes),
                "exact_upstream_source_agent_id_count": len(canonical_source_ids),
                "fully_mapped_upstream_row_count": fully_mapped_scope,
                "crosswalk_required_upstream_row_count": crosswalk_required_scope,
                "exact_st12e_binding_count": len(exact_e_scope),
                "outside_st12e_binding_scope_count": len(outside_e_scope),
                "exact_st12e_certified_mapping_count": len(exact_e_scope),
                "st12e_binding_with_unmapped_certified_id_count": 0,
                "st12e_rows_with_upstream_crosswalk_gap": e_scope_with_gap,
                "st12e_rows_with_fully_mapped_upstream_lineage": (
                    len(exact_e_scope) - e_scope_with_gap
                ),
                "quota_reassignment_count": 0,
                "nearest_universe_assignment_count": 0,
                "source_set_rewrite_count": 0,
                "appendix_e_policy_spec_count": len(
                    ST12E_PARAMETER_POLICY_SPECS
                ),
                "parameter_identity_resolution_count": (
                    value_policy_resolution.parameter_identity_resolution_count
                ),
                "canonical_typed_policy_resolution_count": (
                    value_policy_resolution.canonical_typed_policy_resolution_count
                ),
                "unresolved_typed_policy_count": (
                    value_policy_resolution.unresolved_typed_policy_count
                ),
                "conflicting_typed_policy_count": (
                    value_policy_resolution.conflicting_typed_policy_count
                ),
                "canonical_parameter_value_owner_count": (
                    value_policy_resolution.canonical_parameter_value_owner_count
                ),
                "value_policy_ref_resolution_count": len(binding_rows),
                "duplicated_value_body_count": 0,
                "capability_binding_value_body_count": 0,
                "generated_policy_value_body_count": 0,
                "implicit_admission_bypass_count": 0,
                "production_default_admission_profile_count": 0,
            }.items()
        )
        if (
            manifest.get("policy_version") != POLICY_VERSION
            or manifest.get("activation_state") != ACTIVATION_STATE
            or manifest.get("runtime_effect_authorized") is not False
            or manifest.get("registry_version") != orch_snapshot.manifest_version
            or tuple(manifest.get("owner_action_ids", ())) != owner_action_ids
            or manifest.get("policy_row_count") != len(policy_rows)
            or len(policy_row_ids) != len(set(policy_row_ids))
            or not all(policy_row_ids)
            or manifest.get("counts") != derived_counts
            or len(control_rows) + len(binding_rows) + len(identity_rows)
            != len(policy_rows)
            or not identity_rows_match
            or not bindings_are_reference_only
            or not manifest_counts_match
            or manifest.get("exact_upstream_source_universes")
            != expected_universe_payload
            or manifest.get("st12e_certified_source_universes")
            != expected_st12e_universe_payload
            or "parameter_scope_distribution_is_aggregate_only" in manifest
            or len(task_rows) != len(orch_snapshot.task_envelope_rows)
            or len(receipt_refs) != len(orch_snapshot.decision_receipt_rows)
            or len(receipt_rows) != len(orch_snapshot.decision_receipt_rows)
            or not receipt_rows_are_no_effect
            or not policy_rows_are_closed
            or manifest.get("no_effect_authority_flags") != authority_flag_view
            or manifest.get("no_effect_authority_closed") is not True
            or manifest.get("qku_formula_mutation_authorized") is not False
            or manifest.get(
                "trade_plan_candidate_is_only_mutable_optimization_object"
            )
            is not True
            or manifest.get("llm_inference_allowed") is not False
            or manifest.get("quantum_mapping_or_execution_allowed") is not False
            or manifest.get("raw_jsonl_request_time_scan_allowed") is not False
            or type(manifest.get("implemented_operation_ids")) is not list
            or any(
                type(operation_id) is not str
                for operation_id in manifest["implemented_operation_ids"]
            )
            or tuple(manifest["implemented_operation_ids"])
            != IMPLEMENTED_OPERATION_IDS
            or type(manifest.get("held_operation_ids")) is not list
            or any(
                type(operation_id) is not str
                for operation_id in manifest["held_operation_ids"]
            )
            or tuple(manifest["held_operation_ids"]) != HELD_OPERATION_IDS
        ):
            raise AuthorityDeniedError(
                ReasonCode.TASK_ENVELOPE_STALE,
                "generated policy lineage is stale or effect-bearing",
            )
        snapshot = AgentCapabilityPolicySnapshotV1(
            policy_version=POLICY_VERSION,
            registry_version=orch_snapshot.manifest_version,
            identity_map=identity_map,
            policy_rows=MappingProxyType(
                {str(row["row_id"]): _freeze(row) for row in policy_rows}
            ),
            parameter_scope_rows=MappingProxyType(scope),
            agent_orch_task_rows=MappingProxyType(task_rows),
            agent_orch_receipt_refs_by_candidate_id=MappingProxyType(
                receipt_refs
            ),
            agent_orch_receipt_rows=MappingProxyType(receipt_rows),
            owner_action_ids=owner_action_ids,
            no_effect_profile_ref=NO_EFFECT_PROFILE_REF,
        )
        return cls(snapshot)


class AgentCapabilityResolverV1:
    """Default-deny E admission; eligibility never creates authority."""

    def __init__(
        self,
        policy_store: AgentCapabilityPolicyStoreV1,
        capability_bundles: Mapping[str, AgentCapabilityBundleV1],
    ) -> None:
        if not isinstance(policy_store, AgentCapabilityPolicyStoreV1):
            raise AuthorityDeniedError(
                ReasonCode.TASK_ENVELOPE_MISSING,
                "one central policy store is required",
            )
        if not isinstance(capability_bundles, Mapping) or any(
            not isinstance(bundle_id, str)
            or not bundle_id
            or not isinstance(bundle, AgentCapabilityBundleV1)
            or bundle_id != bundle.bundle_id
            for bundle_id, bundle in capability_bundles.items()
        ):
            raise AuthorityDeniedError(
                ReasonCode.TASK_ENVELOPE_MISSING,
                "capability bundles must be exact typed bundle-id mappings",
            )
        self.policy_store = policy_store
        self._bundles = MappingProxyType(dict(capability_bundles))
        self._idempotency: dict[
            tuple[str, str], tuple[str, AgentCapabilityDecisionV1]
        ] = {}
        self._request_claims: dict[
            tuple[str, str], tuple[str, str]
        ] = {}
        self.last_decision: AgentCapabilityDecisionV1 | None = None

    def _agent_orch_receipt_ref(self, task_id: str) -> str:
        task_row = self.policy_store.snapshot.agent_orch_task_rows.get(task_id)
        if task_row is None:
            return f"AGENT_ORCH1_RECEIPT_GAP::{task_id}"
        candidate_id = str(task_row.get("candidate_id") or "")
        return self.policy_store.snapshot.agent_orch_receipt_refs_by_candidate_id.get(
            candidate_id,
            f"AGENT_ORCH1_RECEIPT_GAP::{task_id}",
        )

    def _preexisting_agent_orch_decision_receipt(
        self, receipt_ref: object
    ) -> Mapping[str, object] | None:
        if not isinstance(receipt_ref, str) or not receipt_ref:
            return None
        row = self.policy_store.snapshot.agent_orch_receipt_rows.get(
            receipt_ref
        )
        expected = {
            "object_type": "AgentDecisionReceiptV1",
            "object_version": self.policy_store.snapshot.registry_version,
            "control_plane_only": True,
            "fake_receipt_created": False,
            "live_execution_created": False,
            "order_submission_created": False,
            "runtime_side_effect_allowed": False,
            "source_truth_created": False,
        }
        if (
            not isinstance(row, Mapping)
            or row.get("row_id") != receipt_ref
            or any(row.get(name) != value for name, value in expected.items())
        ):
            return None
        return row

    def resolve_preexisting_agent_orch_decision_receipt(
        self, receipt_ref: str
    ) -> Mapping[str, object]:
        """Resolve one real frozen Agent-Orch no-effect receipt by row id."""

        row = self._preexisting_agent_orch_decision_receipt(receipt_ref)
        if row is None:
            raise AuthorityDeniedError(
                ReasonCode.SEGREGATION_OF_DUTIES_VIOLATION,
                "review authority is not one pre-existing no-effect Agent-Orch receipt",
            )
        return row

    def _require_current_launch_agent_invocation_v1(
        self,
        *,
        capability_bundle_id: str,
        principal_id: str,
        operation_id: str,
        observed_at_utc: datetime,
        context_ref: str,
    ) -> datetime:
        """Recheck the scope and lease of an independently verified original invocation."""
        _require_ap2_v2(
            all(_ap2_text_v2(value) for value in (capability_bundle_id, principal_id, operation_id, context_ref))
            and _ap2_utc_v2(observed_at_utc),
            ReasonCode.TASK_SCOPE_MISMATCH, "AP2 original invocation locator is invalid",
        )
        bundle = self._bundles.get(capability_bundle_id)
        snapshot = self.policy_store.snapshot
        _require_ap2_v2(
            bundle is not None
            and principal_id == bundle.principal_id and bundle.quarantined is False
            and bundle.trust_state == "SUFFICIENT_FOR_NO_EFFECT_REVIEW",
            ReasonCode.CAPABILITY_DENIED, "AP2 original invocation not current",
        )
        envelope = bundle.task_envelope
        _require_ap2_v2(
            envelope.get("principal_id") == principal_id
            and envelope.get("current_agent_id") == bundle.current_agent_id
            and envelope.get("role_ref") == bundle.role_ref and envelope.get("duty_ref") == bundle.duty_ref
            and operation_id in _AP2_OPERATION_PROFILES_V2 and envelope.get("operation_id") == operation_id
            and envelope.get("context_ref") == context_ref
            and envelope.get("policy_version") == snapshot.policy_version == POLICY_VERSION
            and envelope.get("registry_version") == snapshot.registry_version
            and envelope.get("no_effect_profile_ref") == NO_EFFECT_PROFILE_REF,
            ReasonCode.TASK_SCOPE_MISMATCH, "AP2 original invocation binding changed",
        )
        memberships = tuple(snapshot.identity_map.resolve(source_id) for source_id in bundle.certified_source_agent_ids)
        _require_ap2_v2(
            any(bundle.current_agent_id in member.current_principal_refs and bundle.role_ref in member.current_role_refs
                and bundle.duty_ref in member.current_duty_refs and set(bundle.permission_scope) <= set(member.intersection_scope)
                for member in memberships),
            ReasonCode.DUTY_MISMATCH, "AP2 original invocation duty or permissions changed",
        )
        task = snapshot.agent_orch_task_rows.get(envelope.get("task_id"))
        _require_ap2_v2(
            task is not None and task.get("object_type") == "AgentTaskEnvelopeV1"
            and task.get("object_version") == snapshot.registry_version
            and task.get("runtime_side_effect_allowed") is False
            and set(bundle.permission_scope) <= set(task.get("allowed_actions", ())),
            ReasonCode.TASK_ENVELOPE_STALE, "AP2 original agent task changed",
        )
        boundary = bundle.boundary_state
        _require_ap2_v2(boundary.state is AgentSafetyStateV1.GREEN, ReasonCode.SAFETY_STATE_STALE,
                       "AP2 original invocation has no current green safety state")
        try:
            observed = datetime.fromisoformat(boundary.observed_at.replace("Z", "+00:00"))
            expiry = datetime.fromisoformat(boundary.valid_until.replace("Z", "+00:00"))
            deadline = datetime.fromisoformat(envelope["deadline"].replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise AuthorityDeniedError(ReasonCode.TASK_ENVELOPE_STALE, "AP2 original lease is malformed") from exc
        _require_ap2_v2(
            all(_ap2_utc_v2(item) for item in (observed, expiry, deadline))
            and observed <= observed_at_utc < min(expiry, deadline),
            ReasonCode.DEADLINE_EXCEEDED, "AP2 original invocation lease expired or unavailable",
        )
        return min(expiry, deadline)

    def _decision(
        self,
        *,
        bundle: AgentCapabilityBundleV1,
        request_id: str,
        operation_id: str,
        state: AgentCapabilityDecisionStateV1,
        reasons: tuple[ReasonCode, ...],
        scope_refs: tuple[str, ...],
        terminal_route: str,
    ) -> AgentCapabilityDecisionV1:
        envelope = bundle.task_envelope
        agent_orch_receipt_ref = self._agent_orch_receipt_ref(
            str(envelope["task_id"])
        )
        st12c_refs = (
            f"OperationRequestEnvelopeV1.request_id={request_id}",
            (
                "OperationRequestEnvelopeV1.idempotency_key="
                f"{envelope['idempotency_key']}"
            ),
        )
        disagreement_state = str(
            envelope.get("disagreement_state", "NONE_DECLARED")
        )
        peer_receipt_ref = envelope.get("peer_challenge_receipt_ref")
        peer_reasoning_ref = envelope.get("peer_reasoning_chain_ref")
        peer_evidence = tuple(
            value
            for value in (peer_receipt_ref, peer_reasoning_ref)
            if isinstance(value, str) and value
        )
        peer_required = envelope["peer_challenge_requirement"] is True
        peer_missing = ReasonCode.PEER_CHALLENGE_REQUIRED in reasons
        decision = AgentCapabilityDecisionV1(
            decision_id=_decision_id(
                request_id=request_id,
                principal_id=bundle.principal_id,
                operation_id=operation_id,
                idempotency_key=str(envelope["idempotency_key"]),
            ),
            request_id=request_id,
            task_id=str(envelope["task_id"]),
            principal_id=bundle.principal_id,
            current_agent_id=bundle.current_agent_id,
            source_agent_refs=bundle.certified_source_agent_ids,
            operation_id=operation_id,
            policy_version=POLICY_VERSION,
            decision_state=state,
            reason_codes=reasons,
            scope_refs=scope_refs,
            idempotency_key=str(envelope["idempotency_key"]),
            retry_disposition="BOUNDED_BY_TASK_ENVELOPE_NO_EFFECT_ONLY",
            peer_sod_disposition=(
                "PEER_CHALLENGE_REQUIRED_DENY"
                if peer_missing
                else (
                    "PEER_CHALLENGE_AND_SOD_ENFORCED"
                    if peer_required
                    else "SOD_ENFORCED_PEER_NOT_REQUIRED"
                )
            ),
            safety_state_disposition=bundle.boundary_state.state.value,
            terminal_route=terminal_route,
            agent_orch_receipt_ref=agent_orch_receipt_ref,
            st12c_causation_correlation_refs=st12c_refs,
            evidence_refs=tuple(
                dict.fromkeys(
                    (
                        agent_orch_receipt_ref,
                        str(envelope["task_id"]),
                        *st12c_refs,
                        *peer_evidence,
                    )
                )
            ),
            alternative_route_refs=tuple(
                dict.fromkeys(
                    (
                        "DENY_TASK",
                        str(envelope["owner_escalation_route"]),
                        str(envelope["quarantine_route"]),
                        "PRETRADE1_BOUNDED_TRADEPLAN_VARIABLE_REOPTIMIZATION",
                    )
                )
            ),
            disagreement_state=disagreement_state,
            confidence_state=bundle.trust_state,
            limitation_codes=tuple(
                dict.fromkeys(
                    (
                        "NO_PROVIDER_PRIVATE_STATE_ORDER_QPU_OR_RUNTIME_EFFECT",
                        "QKU_AND_FORMULA_IMMUTABLE",
                        "TRADEPLAN_CANDIDATE_ONLY_MUTABLE_OPTIMIZATION_OBJECT",
                        *(reason.value for reason in reasons),
                    )
                )
            ),
        )
        self.last_decision = decision
        return decision

    def resolve(
        self,
        *,
        request_id: str,
        principal_id: str,
        capability_bundle_id: str,
        operation_id: str,
        context_ref: str,
        requested_scope_refs: Mapping[str, tuple[str, ...]] | None = None,
        requested_parameter_ids: tuple[str, ...] = (),
        request_idempotency_key: str | None = None,
    ) -> AgentCapabilityDecisionV1:
        try:
            bundle = self._bundles[capability_bundle_id]
        except KeyError:
            safe_request_id = request_id or "REQUEST_ID_UNRESOLVED"
            safe_principal_id = principal_id or "PRINCIPAL_UNRESOLVED"
            safe_operation_id = operation_id or "OPERATION_UNRESOLVED"
            safe_idempotency_key = (
                request_idempotency_key or "IDEMPOTENCY_KEY_UNRESOLVED"
            )
            st12c_refs = (
                f"OperationRequestEnvelopeV1.request_id={safe_request_id}",
                (
                    "OperationRequestEnvelopeV1.idempotency_key="
                    f"{safe_idempotency_key}"
                ),
            )
            decision = AgentCapabilityDecisionV1(
                decision_id=_decision_id(
                    request_id=safe_request_id,
                    principal_id=safe_principal_id,
                    operation_id=safe_operation_id,
                    idempotency_key=safe_idempotency_key,
                ),
                request_id=safe_request_id,
                task_id="TASK_ENVELOPE_MISSING",
                principal_id=safe_principal_id,
                current_agent_id="CURRENT_AGENT_UNRESOLVED",
                source_agent_refs=("SOURCE_AGENT_ID_UNMAPPED",),
                operation_id=safe_operation_id,
                policy_version=POLICY_VERSION,
                decision_state=AgentCapabilityDecisionStateV1.DENIED,
                reason_codes=(ReasonCode.TASK_ENVELOPE_MISSING,),
                scope_refs=(),
                idempotency_key=safe_idempotency_key,
                retry_disposition="RETRY_FORBIDDEN_WITHOUT_TASK_ENVELOPE",
                peer_sod_disposition="UNRESOLVED_DENY",
                safety_state_disposition=AgentSafetyStateV1.MISSING.value,
                terminal_route="DENY_TASK",
                agent_orch_receipt_ref=(
                    "AGENT_ORCH1_RECEIPT_GAP::TASK_ENVELOPE_MISSING"
                ),
                st12c_causation_correlation_refs=st12c_refs,
                evidence_refs=(
                    "AgentCapabilityPolicyStoreV1::NO_BUNDLE_MATCH",
                    *st12c_refs,
                ),
                alternative_route_refs=("DENY_TASK", "OWNER_REVIEW_REQUIRED"),
                disagreement_state="UNRESOLVED_DENY",
                confidence_state="INSUFFICIENT_MISSING_TASK_ENVELOPE",
                limitation_codes=(
                    "NO_EFFECT_ONLY",
                    "QKU_AND_FORMULA_IMMUTABLE",
                    ReasonCode.TASK_ENVELOPE_MISSING.value,
                ),
            )
            self.last_decision = decision
            return decision
        envelope = bundle.task_envelope
        reasons: list[ReasonCode] = []
        if not request_id or not principal_id or not operation_id or not context_ref:
            reasons.append(ReasonCode.TASK_ENVELOPE_MISSING)
        if any(
            field in envelope and type(envelope[field]) is not bool
            for field in OPTIONAL_BOOLEAN_ENVELOPE_FIELDS
        ):
            reasons.append(ReasonCode.TASK_SCOPE_MISMATCH)
        if not str(envelope["candidate_scope_ref"]).startswith(
            "TradePlanCandidateV1::"
        ):
            reasons.append(ReasonCode.TASK_SCOPE_MISMATCH)
        if str(envelope["mode_eligibility_ref_without_activation"]).upper() in (
            FORBIDDEN_MODE_ELIGIBILITY_STATES
        ):
            reasons.append(ReasonCode.MODE_ACTIVATION_FORBIDDEN)
        if (
            principal_id != bundle.principal_id
            or principal_id != envelope["principal_id"]
        ):
            reasons.append(ReasonCode.PRINCIPAL_UNKNOWN)
        if bundle.current_agent_id != envelope["current_agent_id"]:
            reasons.append(ReasonCode.PRINCIPAL_AMBIGUOUS)
        resolved_sources: list[AgentPrincipalBindingV1] = []
        for source_id in bundle.certified_source_agent_ids:
            try:
                resolved_sources.append(
                    self.policy_store.snapshot.identity_map.resolve(source_id)
                )
            except AuthorityDeniedError:
                reasons.append(ReasonCode.SOURCE_AGENT_ID_UNMAPPED)
        if resolved_sources and not any(
            bundle.current_agent_id in row.current_principal_refs
            for row in resolved_sources
        ):
            reasons.append(ReasonCode.DUTY_MISMATCH)
        if resolved_sources and not any(
            bundle.role_ref in row.current_role_refs
            for row in resolved_sources
        ):
            reasons.append(ReasonCode.ROLE_MISMATCH)
        if resolved_sources and not any(
            bundle.duty_ref in row.current_duty_refs
            for row in resolved_sources
        ):
            reasons.append(ReasonCode.DUTY_MISMATCH)
        if resolved_sources and not any(
            bundle.current_agent_id in row.current_principal_refs
            and bundle.role_ref in row.current_role_refs
            and bundle.duty_ref in row.current_duty_refs
            and set(bundle.permission_scope) <= set(row.intersection_scope)
            for row in resolved_sources
        ):
            reasons.append(
                ReasonCode.SOURCE_AGENT_ID_SCOPE_BROADER_THAN_CURRENT_DUTY
            )
        if envelope["role_ref"] != bundle.role_ref:
            reasons.append(ReasonCode.ROLE_MISMATCH)
        if envelope["duty_ref"] != bundle.duty_ref:
            reasons.append(ReasonCode.DUTY_MISMATCH)
        if operation_id not in IMPLEMENTED_OPERATION_IDS:
            reasons.append(
                ReasonCode.REPLAY_PAPER_EFFECT_FORBIDDEN
                if operation_id in HELD_OPERATION_IDS
                else ReasonCode.OPERATION_NOT_ALLOWED
            )
        if envelope["operation_id"] != operation_id:
            reasons.append(ReasonCode.OPERATION_NOT_ALLOWED)
        if envelope["context_ref"] != context_ref:
            reasons.append(ReasonCode.CONTEXT_SCOPE_MISMATCH)
        agent_orch_task = self.policy_store.snapshot.agent_orch_task_rows.get(
            str(envelope["task_id"])
        )
        if agent_orch_task is None:
            reasons.append(ReasonCode.TASK_SCOPE_MISMATCH)
        else:
            if (
                agent_orch_task.get("object_type") != "AgentTaskEnvelopeV1"
                or agent_orch_task.get("object_version")
                != self.policy_store.snapshot.registry_version
                or agent_orch_task.get("runtime_side_effect_allowed") is not False
            ):
                reasons.append(ReasonCode.TASK_ENVELOPE_STALE)
            if not set(bundle.permission_scope) <= set(
                tuple(agent_orch_task.get("allowed_actions", ()))
            ):
                reasons.append(
                    ReasonCode.SOURCE_AGENT_ID_SCOPE_BROADER_THAN_CURRENT_DUTY
                )
            if not set(FORBIDDEN_AUTHORITY_ACTIONS) <= set(
                tuple(agent_orch_task.get("forbidden_actions", ()))
            ):
                reasons.append(ReasonCode.TASK_SCOPE_MISMATCH)
            if envelope["retry_policy_ref"] != agent_orch_task.get(
                "retry_policy_ref_or_gap"
            ):
                reasons.append(ReasonCode.RETRY_NOT_ALLOWED)
            candidate_id = str(agent_orch_task.get("candidate_id") or "")
            if candidate_id not in (
                self.policy_store.snapshot.agent_orch_receipt_refs_by_candidate_id
            ):
                reasons.append(ReasonCode.OWNER_REVIEW_REQUIRED)
        if (
            tuple(envelope["certified_source_agent_ids"])
            != bundle.certified_source_agent_ids
        ):
            reasons.append(ReasonCode.TASK_SCOPE_MISMATCH)
        requested_scope_refs = requested_scope_refs or {}
        if not isinstance(requested_scope_refs, Mapping):
            reasons.append(ReasonCode.TASK_SCOPE_MISMATCH)
            requested_scope_refs = {}
        for field, reason in SCOPE_REASON_BY_FIELD.items():
            requested = requested_scope_refs.get(field, ())
            if (
                not isinstance(requested, tuple)
                or any(
                    not isinstance(value, str) or not value
                    for value in requested
                )
                or not set(requested) <= set(tuple(envelope[field]))
            ):
                reasons.append(reason)
        if "QKUComputationControlPlaneV1" not in tuple(
            envelope["tool_scope_refs"]
        ):
            reasons.append(ReasonCode.TOOL_SCOPE_MISMATCH)
        if not set(tuple(envelope["tool_scope_refs"])) <= set(
            ALLOWED_TOOL_SCOPE_REFS
        ):
            reasons.append(ReasonCode.LLM_TOOL_NOT_ALLOWED)
        if not set(tuple(envelope["action_scope_refs"])) <= set(
            self.policy_store.snapshot.owner_action_ids
        ):
            reasons.append(ReasonCode.ACTION_SCOPE_MISMATCH)
        if not isinstance(requested_parameter_ids, tuple) or any(
            not isinstance(parameter_id, str) or not parameter_id
            for parameter_id in requested_parameter_ids
        ):
            reasons.append(ReasonCode.PARAMETER_SCOPE_MISMATCH)
            requested_parameter_ids = ()
        for parameter_id in requested_parameter_ids:
            parameter_scope = (
                self.policy_store.snapshot.parameter_scope_rows.get(
                    parameter_id
                )
            )
            capability_binding = ST12E_PARAMETER_CAPABILITY_BINDINGS.get(
                parameter_id
            )
            if (
                parameter_scope is None
                or capability_binding is None
                or parameter_scope.st12e_binding_state
                != ST12E_BINDING_EXACT
                or not set(bundle.certified_source_agent_ids)
                <= set(capability_binding.certified_source_agent_ids)
                or bundle.current_agent_id
                not in parameter_scope.st12e_current_principal_refs_or_explicit_absence
            ):
                reasons.append(ReasonCode.PARAMETER_SCOPE_MISMATCH)
        if envelope["policy_version"] != POLICY_VERSION:
            reasons.append(ReasonCode.TASK_ENVELOPE_STALE)
        if envelope["registry_version"] != self.policy_store.snapshot.registry_version:
            reasons.append(ReasonCode.TASK_ENVELOPE_STALE)
        if self.policy_store.snapshot.registry_version not in tuple(
            envelope["snapshot_version_requirements"]
        ):
            reasons.append(ReasonCode.TASK_ENVELOPE_STALE)
        for formula_ref in tuple(envelope["formula_scope_refs"]):
            if formula_ref.startswith("MATH-") and not any(
                implementation_ref.startswith(f"{formula_ref}::")
                for implementation_ref in tuple(
                    envelope["implementation_version_requirements"]
                )
            ):
                reasons.append(ReasonCode.FORMULA_SCOPE_MISMATCH)
        if envelope["no_effect_profile_ref"] != NO_EFFECT_PROFILE_REF:
            reasons.append(ReasonCode.SELF_PROMOTION_FORBIDDEN)
        if not set(bundle.permission_scope) <= set(ALLOWED_ADVISORY_ACTIONS):
            reasons.append(
                ReasonCode.SOURCE_AGENT_ID_SCOPE_BROADER_THAN_CURRENT_DUTY
            )
        if set(bundle.permission_scope) & set(FORBIDDEN_AUTHORITY_ACTIONS):
            reasons.append(ReasonCode.SELF_PROMOTION_FORBIDDEN)
        if envelope["segregation_of_duties_requirement"] is not True:
            reasons.append(ReasonCode.SEGREGATION_OF_DUTIES_VIOLATION)
        if envelope["peer_challenge_requirement"] is True:
            peer_principal_id = envelope.get("peer_challenge_principal_id")
            peer_duty_ref = envelope.get("peer_challenge_duty_ref")
            peer_receipt_ref = envelope.get("peer_challenge_receipt_ref")
            peer_reasoning_ref = envelope.get("peer_reasoning_chain_ref")
            mapped_peer_bindings = tuple(
                binding
                for binding in (
                    self.policy_store.snapshot.identity_map.bindings.values()
                )
                if (
                    isinstance(peer_principal_id, str)
                    and peer_principal_id in binding.current_principal_refs
                    and isinstance(peer_duty_ref, str)
                    and peer_duty_ref in binding.current_duty_refs
                )
            )
            peer_receipt = self._preexisting_agent_orch_decision_receipt(
                peer_receipt_ref
            )
            if (
                envelope.get("peer_challenge_satisfied") is not True
                or len(mapped_peer_bindings) != 1
                or peer_principal_id == bundle.current_agent_id
                or peer_receipt is None
                or not isinstance(peer_reasoning_ref, str)
                or not peer_reasoning_ref
            ):
                reasons.append(ReasonCode.PEER_CHALLENGE_REQUIRED)
        if envelope.get("self_review_requested") is True:
            reasons.append(ReasonCode.SEGREGATION_OF_DUTIES_VIOLATION)
        retry_count = envelope.get("retry_count", 0)
        max_retry_count = (
            agent_orch_task.get("max_retry_count")
            if agent_orch_task is not None
            else None
        )
        if (
            isinstance(retry_count, bool)
            or not isinstance(retry_count, int)
            or retry_count < 0
            or isinstance(max_retry_count, bool)
            or not isinstance(max_retry_count, int)
            or max_retry_count < 0
            or retry_count > max_retry_count
        ):
            reasons.append(ReasonCode.RETRY_NOT_ALLOWED)
        reoptimization_variable_ids: tuple[str, ...] = ()
        raw_reoptimization_variables = envelope.get(
            "reoptimization_variable_ids", EXPLICIT_ABSENCE
        )
        if envelope.get("terminal_no_trade") is True:
            if (
                not isinstance(raw_reoptimization_variables, tuple)
                or not raw_reoptimization_variables
                or any(
                    not isinstance(value, str) or not value
                    for value in raw_reoptimization_variables
                )
                or len(raw_reoptimization_variables)
                != len(set(raw_reoptimization_variables))
                or not set(raw_reoptimization_variables)
                <= set(NO_TRADE_REOPTIMIZATION_VARIABLE_IDS)
            ):
                reasons.append(ReasonCode.TASK_SCOPE_MISMATCH)
            else:
                reoptimization_variable_ids = raw_reoptimization_variables
        elif raw_reoptimization_variables != EXPLICIT_ABSENCE:
            reasons.append(ReasonCode.TASK_SCOPE_MISMATCH)
        decision_scope_refs = tuple(
            dict.fromkeys(
                (
                    f"operation_id={operation_id or 'OPERATION_UNRESOLVED'}",
                    f"context_ref={context_ref or 'CONTEXT_UNRESOLVED'}",
                    *(
                        f"{field}={value}"
                        for field in SCOPE_REASON_BY_FIELD
                        for value in tuple(requested_scope_refs.get(field, ()))
                        if isinstance(value, str) and value
                    ),
                    *(
                        f"parameter_id={parameter_id}"
                        for parameter_id in requested_parameter_ids
                    ),
                    *(
                        f"reoptimization_variable_id={variable_id}"
                        for variable_id in reoptimization_variable_ids
                    ),
                )
            )
        )
        if bundle.quarantined:
            return self._decision(
                bundle=bundle,
                request_id=request_id,
                operation_id=operation_id,
                state=AgentCapabilityDecisionStateV1.QUARANTINED,
                reasons=(ReasonCode.QUARANTINED,),
                scope_refs=decision_scope_refs,
                terminal_route=str(envelope["quarantine_route"]),
            )
        if bundle.trust_state != "SUFFICIENT_FOR_NO_EFFECT_REVIEW":
            reasons.append(ReasonCode.TRUST_STATE_INSUFFICIENT)
        boundary_reason = {
            AgentSafetyStateV1.MISSING: ReasonCode.SAFETY_STATE_MISSING,
            AgentSafetyStateV1.STALE: ReasonCode.SAFETY_STATE_STALE,
            AgentSafetyStateV1.CONFLICT: ReasonCode.SAFETY_STATE_CONFLICT,
        }.get(bundle.boundary_state.state)
        safety_non_material = (
            bundle.boundary_state.safety_state_non_material
            and operation_id in SAFETY_NON_MATERIAL_OPERATION_IDS
        )
        if boundary_reason and not safety_non_material:
            reasons.append(boundary_reason)
        if bundle.boundary_state.state is AgentSafetyStateV1.GREEN:
            try:
                observed_at = datetime.fromisoformat(
                    bundle.boundary_state.observed_at.replace("Z", "+00:00")
                )
                valid_until = datetime.fromisoformat(
                    bundle.boundary_state.valid_until.replace("Z", "+00:00")
                )
                now = datetime.now(timezone.utc)
                if (
                    observed_at.tzinfo is None
                    or valid_until.tzinfo is None
                    or observed_at > now
                    or valid_until <= now
                ):
                    reasons.append(ReasonCode.SAFETY_STATE_STALE)
            except ValueError:
                reasons.append(ReasonCode.SAFETY_STATE_CONFLICT)
        if any(
            envelope[name] != 0
            for name in ("money_budget", "external_call_budget")
        ):
            reasons.append(ReasonCode.BUDGET_EXCEEDED)
        try:
            deadline = datetime.fromisoformat(
                str(envelope["deadline"]).replace("Z", "+00:00")
            )
            if deadline.tzinfo is None or deadline <= datetime.now(timezone.utc):
                reasons.append(ReasonCode.DEADLINE_EXCEEDED)
        except ValueError:
            reasons.append(ReasonCode.TASK_ENVELOPE_STALE)
        if envelope.get("untrusted_content_instruction_detected") is True:
            reasons.append(ReasonCode.UNTRUSTED_CONTENT_INSTRUCTION_REJECTED)
        disagreement_state = envelope.get(
            "disagreement_state", "NONE_DECLARED"
        )
        if disagreement_state == "SEMANTIC_DISAGREEMENT_PRESERVED":
            reasons.append(ReasonCode.OWNER_REVIEW_REQUIRED)
        elif disagreement_state != "NONE_DECLARED":
            reasons.append(ReasonCode.TASK_SCOPE_MISMATCH)
        llm_task = envelope.get("llm_advisory_task")
        if envelope.get("llm_advisory_requested") is True or llm_task is not None:
            llm_text_fields = set(LLM_ADVISORY_TASK_FIELDS) - {
                "redacted_context_refs",
                "allowlisted_tool_refs",
                "numerical_recheck_requirement",
                "source_truth_prohibition",
                "risk_mode_order_prohibition",
            }
            if (
                not isinstance(llm_task, Mapping)
                or any(field not in llm_task for field in LLM_ADVISORY_TASK_FIELDS)
                or any(
                    not isinstance(llm_task.get(field), str)
                    or not llm_task.get(field)
                    for field in llm_text_fields
                )
                or not isinstance(llm_task.get("redacted_context_refs"), tuple)
                or not tuple(llm_task.get("redacted_context_refs") or ())
                or any(
                    not isinstance(value, str) or not value
                    for value in tuple(llm_task.get("redacted_context_refs") or ())
                )
                or not isinstance(llm_task.get("allowlisted_tool_refs"), tuple)
                or not tuple(llm_task.get("allowlisted_tool_refs") or ())
                or not set(tuple(llm_task.get("allowlisted_tool_refs") or ()))
                <= set(ALLOWED_TOOL_SCOPE_REFS)
                or llm_task.get("source_truth_prohibition") is not True
                or llm_task.get("risk_mode_order_prohibition") is not True
                or llm_task.get("numerical_recheck_requirement") is not True
            ):
                reasons.append(ReasonCode.LLM_ADVISORY_ONLY)
        action_scope = set(tuple(envelope["action_scope_refs"]))
        if action_scope & CANDIDATE_INTAKE_ACTION_IDS:
            candidate_packet = envelope.get("candidate_information_packet")
            if (
                not isinstance(candidate_packet, Mapping)
                or any(field not in candidate_packet for field in EXTERNAL_CANDIDATE_FIELDS)
                or not isinstance(candidate_packet.get("provenance_refs"), tuple)
                or not tuple(candidate_packet.get("provenance_refs") or ())
                or any(
                    not isinstance(value, str) or not value
                    for value in tuple(candidate_packet.get("provenance_refs") or ())
                )
                or any(
                    not isinstance(candidate_packet.get(field), str)
                    or not candidate_packet.get(field)
                    for field in set(EXTERNAL_CANDIDATE_FIELDS)
                    - {"provenance_refs"}
                )
            ):
                reasons.append(ReasonCode.TASK_SCOPE_MISMATCH)
            elif candidate_packet.get("accepted_source_truth") is not False:
                reasons.append(ReasonCode.SOURCE_TRUTH_FORBIDDEN)
        for flag, reason in EFFECT_ATTEMPT_REASON_BY_FLAG.items():
            if envelope.get(flag) is True:
                reasons.append(reason)
        memory_prior_ref = envelope.get("memory_prior_ref", EXPLICIT_ABSENCE)
        if memory_prior_ref != EXPLICIT_ABSENCE:
            memory_is_current = (
                isinstance(memory_prior_ref, str)
                and bool(memory_prior_ref)
                and envelope.get("memory_revalidation_state")
                == "CURRENT_REVALIDATED"
                and envelope.get("memory_context_similarity_state")
                == "CURRENT_CONTEXT_MATCH"
                and envelope.get("memory_context_ref") == context_ref
                and isinstance(envelope.get("memory_version_ref"), str)
                and bool(envelope.get("memory_version_ref"))
            )
            try:
                memory_valid_until = datetime.fromisoformat(
                    str(envelope.get("memory_valid_until", "")).replace(
                        "Z", "+00:00"
                    )
                )
                memory_is_current = (
                    memory_is_current
                    and memory_valid_until.tzinfo is not None
                    and memory_valid_until > datetime.now(timezone.utc)
                )
            except ValueError:
                memory_is_current = False
            if not memory_is_current:
                reasons.append(ReasonCode.MEMORY_PRIOR_REVALIDATION_REQUIRED)
        if envelope.get("quantum_challenger") is True:
            formulation = envelope.get("quantum_formulation_bundle")
            quantum_text_fields = set(QUANTUM_FORMULATION_FIELDS) - set(
                QUANTUM_TUPLE_FIELDS
            )
            if (
                not isinstance(formulation, Mapping)
                or any(field not in formulation for field in QUANTUM_FORMULATION_FIELDS)
                or any(
                    not isinstance(formulation.get(field), str)
                    or not formulation.get(field)
                    for field in quantum_text_fields
                )
                or any(
                    not isinstance(formulation.get(field), tuple)
                    or not tuple(formulation.get(field) or ())
                    or any(
                        not isinstance(value, str) or not value
                        for value in tuple(formulation.get(field) or ())
                    )
                    for field in QUANTUM_TUPLE_FIELDS
                )
            ):
                reasons.append(ReasonCode.QPU_EFFECT_FORBIDDEN)
        idempotency_key = str(envelope["idempotency_key"])
        if (
            request_idempotency_key is not None
            and request_idempotency_key != idempotency_key
        ):
            reasons.append(ReasonCode.IDEMPOTENCY_CONFLICT)
        fingerprint = json.dumps(
            {
                "request_id": request_id,
                "principal_id": principal_id,
                "capability_bundle_id": capability_bundle_id,
                "operation_id": operation_id,
                "context_ref": context_ref,
                "requested_scope_refs": _jsonable(requested_scope_refs),
                "requested_parameter_ids": list(requested_parameter_ids),
                "task_envelope": _jsonable(envelope),
                "boundary_state": {
                    name: _jsonable(getattr(bundle.boundary_state, name))
                    for name in bundle.boundary_state.__dataclass_fields__
                },
                "trust_state": bundle.trust_state,
                "quarantined": bundle.quarantined,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        request_claim_key = (principal_id, request_id)
        prior_request_claim = self._request_claims.get(request_claim_key)
        if prior_request_claim is not None and prior_request_claim != (
            idempotency_key,
            fingerprint,
        ):
            reasons.append(ReasonCode.IDEMPOTENCY_CONFLICT)
        seen_key = (principal_id, idempotency_key)
        prior = self._idempotency.get(seen_key)
        if prior is not None:
            if prior[0] == fingerprint and not reasons:
                self.last_decision = prior[1]
                return prior[1]
            if prior[0] != fingerprint:
                reasons.append(ReasonCode.IDEMPOTENCY_CONFLICT)
        if reasons:
            unique_reasons = tuple(dict.fromkeys(reasons))
            escalation_only = set(unique_reasons) <= {
                ReasonCode.PEER_CHALLENGE_REQUIRED,
                ReasonCode.OWNER_REVIEW_REQUIRED,
            }
            decision = self._decision(
                bundle=bundle,
                request_id=request_id,
                operation_id=operation_id,
                state=(
                    AgentCapabilityDecisionStateV1.OWNER_ESCALATION_REQUIRED
                    if escalation_only
                    else AgentCapabilityDecisionStateV1.DENIED
                ),
                reasons=unique_reasons,
                scope_refs=decision_scope_refs,
                terminal_route=(
                    str(envelope["owner_escalation_route"])
                    if escalation_only
                    else "DENY_TASK_OR_OWNER_ESCALATION"
                ),
            )
        elif envelope.get("terminal_no_trade") is True:
            decision = self._decision(
                bundle=bundle,
                request_id=request_id,
                operation_id=operation_id,
                state=AgentCapabilityDecisionStateV1.NO_TRADE_REOPTIMIZATION_ROUTED,
                reasons=(ReasonCode.NO_TRADE_REOPTIMIZATION_REQUIRED,),
                scope_refs=decision_scope_refs,
                terminal_route="PRETRADE1_BOUNDED_TRADEPLAN_VARIABLE_REOPTIMIZATION",
            )
        else:
            decision = self._decision(
                bundle=bundle,
                request_id=request_id,
                operation_id=operation_id,
                state=AgentCapabilityDecisionStateV1.ELIGIBLE_FOR_NO_EFFECT_QKU_REQUEST,
                reasons=(),
                scope_refs=decision_scope_refs,
                terminal_route="QKUComputationControlPlaneV1_NO_EFFECT_REQUEST",
            )
        self._idempotency.setdefault(seen_key, (fingerprint, decision))
        self._request_claims.setdefault(
            request_claim_key, (idempotency_key, fingerprint)
        )
        return decision

    def admit_operation(self, request: object) -> AgentCapabilityDecisionV1:
        context = getattr(request, "context", None)
        requested_scope_refs: dict[str, tuple[str, ...]] = {
            "tool_scope_refs": ("QKUComputationControlPlaneV1",),
        }
        for singular_name, plural_name, scope_field in (
            ("qku_id", "qku_ids", "qku_scope_refs"),
            ("formula_id", "formula_ids", "formula_scope_refs"),
            ("data_scope_ref", "data_scope_refs", "data_scope_refs"),
            ("owner_action_id", "owner_action_ids", "action_scope_refs"),
        ):
            values = getattr(request, plural_name, None)
            if values is None:
                value = getattr(request, singular_name, None)
                values = (value,) if isinstance(value, str) and value else ()
            requested_scope_refs[scope_field] = tuple(values)
        if not requested_scope_refs["formula_scope_refs"]:
            component_values = getattr(request, "component_ids", None)
            if component_values is None:
                component = getattr(request, "component_id", None)
                component_values = (
                    (component,)
                    if isinstance(component, str) and component
                    else ()
                )
            requested_scope_refs["formula_scope_refs"] = tuple(
                component_values
            )
        requested_parameter_ids = getattr(request, "parameter_ids", ())
        if not isinstance(requested_parameter_ids, tuple):
            requested_parameter_ids = ("INVALID_PARAMETER_SCOPE",)
        decision = self.resolve(
            request_id=str(getattr(request, "request_id", "")),
            principal_id=str(getattr(request, "principal_id", "")),
            capability_bundle_id=str(
                getattr(request, "capability_bundle_id", "")
            ),
            operation_id=str(getattr(request, "operation_name", "")),
            context_ref=str(getattr(context, "context_id", "")),
            requested_scope_refs=requested_scope_refs,
            requested_parameter_ids=requested_parameter_ids,
            request_idempotency_key=str(
                getattr(request, "idempotency_key", "")
            ),
        )
        request_fields = getattr(type(request), "__dataclass_fields__", {})
        if (
            type(request).__name__ == "IndependentReviewAuthorityRequestV1"
            and type(request).__module__
            == (
                "src.qtt.stage1_prediction_markets."
                "qku_computation_control_plane.evidence"
            )
            and tuple(request_fields)
            == _INDEPENDENT_REVIEW_AUTHORITY_REQUEST_FIELDS_V1
            and decision.eligible
        ):
            review_scope_refs = (
                "INDEPENDENT_REVIEW_ONLY",
                f"context_ref={getattr(context, 'context_id', '')}",
                f"input_lock_id={getattr(request, 'input_lock_id', '')}",
                (
                    "component_or_template_ref="
                    f"{getattr(request, 'component_or_template_ref', '')}"
                ),
            )
            if all(not value.endswith("=") for value in review_scope_refs):
                decision = replace(
                    decision,
                    scope_refs=tuple(
                        dict.fromkeys((*decision.scope_refs, *review_scope_refs))
                    ),
                )
                seen_key = (decision.principal_id, decision.idempotency_key)
                prior = self._idempotency.get(seen_key)
                if prior is not None:
                    self._idempotency[seen_key] = (prior[0], decision)
                self.last_decision = decision
        return decision


def build_generated_policy_rows(
    *, control_rows: Iterable[Mapping[str, object]],
    identity_map: AgentIdentityCompatibilityMapV1,
) -> tuple[dict[str, object], ...]:
    rows: list[dict[str, object]] = []
    _, st12e_universe_refs = build_st12e_certified_source_universe_registry()
    for binding in identity_map.bindings.values():
        current_refs_or_gap = tuple(
            dict.fromkeys(
                (
                    *binding.current_principal_refs,
                    *binding.current_role_refs,
                    *binding.current_duty_refs,
                    *binding.intersection_scope,
                )
            )
        ) or (f"IDENTITY_GAP::{binding.source_agent_id}",)
        rows.append(
            {
                "row_id": f"ST12E_IDENTITY::{binding.source_agent_id}",
                "row_type": "IDENTITY_COMPATIBILITY",
                **_jsonable(
                    {
                        name: getattr(binding, name)
                        for name in binding.__dataclass_fields__
                    }
                ),
                "semantic_owner": "AgentIdentityCompatibilityMapV1",
                "implementation_owner": "AgentCapabilityResolverV1",
                "producer_ref": MASTER_PARAMETER_SOURCE_REF,
                "upstream_artifact_refs": [
                    MASTER_PARAMETER_SOURCE_REF,
                    CURRENT_ROSTER_REF,
                    CURRENT_DUTY_REF,
                ],
                "upstream_row_or_value_refs": list(binding.evidence_refs),
                "current_principal_duty_policy_refs": list(
                    current_refs_or_gap
                ),
                "downstream_consumer_refs": ["AgentCapabilityResolverV1"],
                "lifecycle_state": (
                    "CURRENT_EXACT_SCOPED_MAPPING"
                    if binding.mapping_type
                    is not AgentIdentityMappingTypeV1.UNMAPPED
                    else "CURRENT_TYPED_UNMAPPED_LINEAGE"
                ),
                "timing_or_snapshot_state": "BUILD_TIME_FROZEN",
                "activation_state": ACTIVATION_STATE,
                "terminal_route": binding.terminal_mapping_state,
                "validator_ref": CENTRAL_VALIDATOR_REF,
            }
        )
    for row in control_rows:
        rows.append(
            {
                "row_id": str(row["closure_id"]),
                "row_type": "CONTROL",
                "closure_id": str(row["closure_id"]),
                "control_id": str(row["control_id"]),
                "domain": str(row["domain"]),
                "control_slug": str(row["control_slug"]),
                "predicate_group": str(row["predicate_group"]),
                "semantic_owner": str(row["semantic_owner"]),
                "validator_owner": str(row["validator_owner"]),
                "implementation_owner": "AgentCapabilityResolverV1",
                "producer_ref": "ST12E_COMPACT_CLOSURE_REGISTRY",
                "upstream_artifact_refs": [str(row["semantic_owner"])],
                "upstream_row_or_value_refs": [str(row["control_id"])],
                "current_principal_duty_policy_refs": [
                    "AgentCapabilityResolverV1",
                    str(row["semantic_owner"]),
                ],
                "downstream_consumer_refs": [
                    "AgentCapabilityResolverV1",
                    "QKUComputationControlPlaneV1",
                ],
                "lifecycle_state": "CURRENT_POLICY_CONTROL",
                "timing_or_snapshot_state": "BUILD_TIME_FROZEN",
                "activation_state": ACTIVATION_STATE,
                "terminal_route": (
                    "VALIDATE_NO_EFFECT_PREDICATE::"
                    f"{row['predicate_group']}"
                ),
                "validator_ref": CENTRAL_VALIDATOR_REF,
            }
        )
    for binding in ST12E_PARAMETER_CAPABILITY_BINDINGS.values():
        current_identity_refs = tuple(
            dict.fromkeys(
                ref
                for source_agent_id in binding.certified_source_agent_ids
                for mapped in (identity_map.resolve(source_agent_id),)
                for ref in (
                    *mapped.current_principal_refs,
                    *mapped.current_role_refs,
                    *mapped.current_duty_refs,
                    *mapped.intersection_scope,
                )
            )
        )
        rows.append(
            {
                "row_id": f"ST12E_BINDING::{binding.parameter_id}",
                "row_type": "PARAMETER_CAPABILITY_BINDING",
                "parameter_id": binding.parameter_id,
                "parameter_symbol": binding.parameter_symbol,
                "certified_source_universe_ref": st12e_universe_refs[
                    binding.certified_source_agent_ids
                ],
                "value_policy_ref": binding.value_policy_ref,
                "capability_policy_ref": binding.capability_policy_ref,
                "st12e_binding_state": binding.st12e_binding_state,
                "semantic_owner": "ComputationParameterPolicyV1",
                "implementation_owner": "AgentCapabilityResolverV1",
                "producer_ref": "ST12E_COMPACT_CAPABILITY_BINDING_REGISTRY",
                "upstream_artifact_refs": [MASTER_PARAMETER_SOURCE_REF],
                "upstream_row_or_value_refs": [
                    binding.parameter_id,
                    binding.value_policy_ref,
                ],
                "current_principal_duty_policy_refs": [
                    *current_identity_refs,
                    binding.capability_policy_ref,
                    binding.value_policy_ref,
                ],
                "downstream_consumer_refs": [
                    "AgentCapabilityResolverV1",
                    "QKUComputationControlPlaneV1",
                ],
                "lifecycle_state": "CURRENT_CAPABILITY_BINDING",
                "timing_or_snapshot_state": "BUILD_TIME_FROZEN",
                "activation_state": ACTIVATION_STATE,
                "terminal_route": "NO_EFFECT_ELIGIBILITY_OR_NO_TRADE",
                "validator_ref": CENTRAL_VALIDATOR_REF,
            }
        )
    return tuple(sorted(rows, key=lambda row: str(row["row_id"])))


def no_effect_authority_is_closed() -> bool:
    envelope = TRANCHE_A_AUTHORITY
    return all(
        getattr(envelope, name) is False
        for name in (
            "provider_connection_allowed",
            "private_state_read_allowed",
            "replay_or_paper_execution_allowed",
            "mode_or_grant_activation_allowed",
            "order_release_allowed",
            "qpu_execution_allowed",
            "profit_or_quantum_advantage_claim_allowed",
            "master_plan_mutation_authorized",
            "merge_canary_live_or_launch_allowed",
            "llm_inference_allowed",
        )
    )

# AP2 closed shapes and registries from the active Stage-1 agent policy contract.

class AgentPolicyAuthorityDispositionV2(StrEnum):
    ELIGIBLE_NO_EFFECT = "ELIGIBLE_NO_EFFECT"
    OWNER_ESCALATION_REQUIRED = "OWNER_ESCALATION_REQUIRED"
    DENIED = "DENIED"
    QUARANTINED = "QUARANTINED"


class AgentPolicyActionDispositionV2(StrEnum):
    NOT_APPLICABLE = "NOT_APPLICABLE"
    CONTINUE_NO_EFFECT = "CONTINUE_NO_EFFECT"
    MORE_EVIDENCE_REQUIRED = "MORE_EVIDENCE_REQUIRED"
    UNAVAILABLE = "UNAVAILABLE"
    NO_TRADE = "NO_TRADE"
    SAFE_HOLD = "SAFE_HOLD"
    SUBMIT_DISABLED = "SUBMIT_DISABLED"


class AgentPolicyOptionalLaneDispositionV2(StrEnum):
    NOT_REQUESTED = "NOT_REQUESTED"
    ADMITTED_EVIDENCE_ONLY = "ADMITTED_EVIDENCE_ONLY"
    CLASSICAL_ONLY = "CLASSICAL_ONLY"


class AgentPolicyResearchDispositionV2(StrEnum):
    NOT_APPLICABLE = "NOT_APPLICABLE"
    CONTINUE_OWNER_RESEARCH_REQUEST = "CONTINUE_OWNER_RESEARCH_REQUEST"
    STOP_RESEARCH = "STOP_RESEARCH"


class AgentPolicyOwnerViewDispositionV2(StrEnum):
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"


class AgentPolicyTaskRequirementV2(StrEnum):
    REQUIRED_HARD_GATE = "REQUIRED_HARD_GATE"
    REQUIRED = "REQUIRED"
    REQUIRED_WHEN_MATERIAL = "REQUIRED_WHEN_MATERIAL"
    REQUIRED_FOR_MODEL_MATERIAL_ACTION = "REQUIRED_FOR_MODEL_MATERIAL_ACTION"
    REQUIRED_FOR_ECONOMIC_ACTION = "REQUIRED_FOR_ECONOMIC_ACTION"
    REQUIRED_FOR_OWNER_VIEW = "REQUIRED_FOR_OWNER_VIEW"
    OPTIONAL_ASYNC_CHALLENGER = "OPTIONAL_ASYNC_CHALLENGER"


class AgentPolicyEdgeKindV2(StrEnum):
    REQUIRED_PASS_BARRIER = "REQUIRED_PASS_BARRIER"
    REQUIRED_TERMINAL_EVIDENCE = "REQUIRED_TERMINAL_EVIDENCE"
    OPTIONAL_EVIDENCE_NO_BLOCK = "OPTIONAL_EVIDENCE_NO_BLOCK"
    PROJECTION_ONLY = "PROJECTION_ONLY"


class AgentPolicyGateStateV2(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    NOT_APPLICABLE_WITH_PROOF = "NOT_APPLICABLE_WITH_PROOF"


class AgentPolicyTaskStateV2(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    BLOCKED_BY_PREDECESSOR = "BLOCKED_BY_PREDECESSOR"
    RUNNING_LOCAL_NO_EFFECT = "RUNNING_LOCAL_NO_EFFECT"
    TERMINAL_PASS = "TERMINAL_PASS"
    TERMINAL_RESTRICTIVE = "TERMINAL_RESTRICTIVE"
    TERMINAL_OPTIONAL_ABSENT = "TERMINAL_OPTIONAL_ABSENT"
    TERMINAL_CANCELED_OR_REVOKED = "TERMINAL_CANCELED_OR_REVOKED"


class DisagreementResolutionStateV2(StrEnum):
    OPEN = "OPEN"
    RESOLVED_CANONICAL_OWNER = "RESOLVED_CANONICAL_OWNER"
    RESOLVED_INDEPENDENT_ORACLE = "RESOLVED_INDEPENDENT_ORACLE"
    OWNER_ESCALATION_REQUIRED = "OWNER_ESCALATION_REQUIRED"
    SUPERSEDED_CORRECTION = "SUPERSEDED_CORRECTION"


class AgentContentTaintClassV2(StrEnum):
    TRUSTED_TYPED = "TRUSTED_TYPED"
    UNTRUSTED_DATA = "UNTRUSTED_DATA"
    PROHIBITED_SECRET_OR_PRIVATE = "PROHIBITED_SECRET_OR_PRIVATE"


@dataclass(frozen=True, slots=True)
class AgentPolicyDiagnosticsV1:
    ordered_reason_codes: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    limitation_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AgentInvocationBindingV1:
    invocation_id: str
    base_capability_decision_ref: str
    worker_principal_id: str
    service_audience: Literal["QKUComputationControlPlaneV1"]
    operation_id: str
    resource_refs: tuple[str, ...]
    sender_binding_ref: str
    sender_binding_kind: Literal["IN_PROCESS_ADMITTED_CONTEXT"]
    policy_revocation_epoch: int
    delegation_context: Literal["ABSENT_NOT_AUTHORIZED"]


@dataclass(frozen=True, slots=True)
class AgentPredecessorEvidenceBindingV1:
    binding_id: str
    producer_contract_name: str
    producer_owner_ref: str
    producer_bundle_ref: str
    producer_root_ref: str
    producer_receipt_ref: str
    producer_semantic_version: str
    context_ref: str
    input_lock_id: str
    profile_ids: tuple[str, ...]
    source_epoch_refs: tuple[str, ...]
    snapshot_version_refs: tuple[str, ...]
    parameter_policy_ref: str
    evaluated_at_utc: datetime
    valid_until_utc: datetime
    policy_revocation_epoch: int
    evidence_state: Literal["VALIDATED_NO_EFFECT", "UNAVAILABLE", "INVALID", "STALE", "CONFLICT"]
    validation_receipt_refs: tuple[str, ...]
    runtime_effect_authorized: Literal[False] = False


@dataclass(frozen=True, slots=True)
class AgentPolicyContextV2:
    context_id: str
    input_lock_id: str
    selected_profile_ids: tuple[str, ...]
    market_scope_ref: str
    venue_scope_ref: str
    candidate_scope_ref: str
    portfolio_scope_ref_or_explicit_absence: str
    operation_profile_ref: str
    policy_version: str
    registry_version: str
    implementation_version_requirements: tuple[str, ...]
    source_epoch_refs: tuple[str, ...]
    snapshot_version_refs: tuple[str, ...]
    parameter_policy_ref: str
    evaluated_at_utc: datetime
    valid_until_utc: datetime
    policy_revocation_epoch: int
    no_effect_profile_ref: str


@dataclass(frozen=True, slots=True)
class AgentPrincipalSelectorV2:
    selector_id: str
    required_current_role_refs: tuple[str, ...]
    required_current_duty_refs: tuple[str, ...]
    excluded_principal_refs: tuple[str, ...]
    excluded_evidence_cluster_refs: tuple[str, ...]
    review_purpose: Literal["NUMERICAL_RECONSTRUCTION", "SOURCE_CORROBORATION"]
    tie_break: str


@dataclass(frozen=True, slots=True)
class LaunchAgentTaskTemplateV2:
    task_id: str
    task_class: str
    principal_selector: AgentPrincipalSelectorV2
    evidence_producer_operation_id: str
    internal_surface: str
    requirement: AgentPolicyTaskRequirementV2
    required_evidence_classes: tuple[str, ...]
    hard_gate_ids: tuple[str, ...]
    input_contract_refs: tuple[str, ...]
    output_contract_refs: tuple[str, ...]
    failure_rule_refs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LaunchAgentTaskEdgeV2:
    edge_id: str
    producer_task_id: str
    consumer_task_id: str
    edge_kind: AgentPolicyEdgeKindV2
    satisfaction_rule_ref: str


@dataclass(frozen=True, slots=True)
class AgentTaskInstanceReceiptV2:
    instance_id: str
    evaluation_id: str
    task_id: str
    resolved_principal_id: str | None
    resolved_current_agent_id: str | None
    resolved_role_ref: str | None
    resolved_duty_ref: str | None
    base_capability_decision_ref: str | None
    invocation_binding_ref: str | None
    state: AgentPolicyTaskStateV2
    context_ref: str
    predecessor_receipt_refs: tuple[str, ...]
    output_refs: tuple[str, ...]
    ordered_reason_codes: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    started_duration_ns: int | None
    completed_duration_ns: int | None
    recorded_at_utc: datetime


@dataclass(frozen=True, slots=True)
class LaunchAgentTaskDAGV1:
    schema_version: str
    dag_id: str
    context: AgentPolicyContextV2
    diagnostics: AgentPolicyDiagnosticsV1
    task_templates: tuple[LaunchAgentTaskTemplateV2, ...]
    edges: tuple[LaunchAgentTaskEdgeV2, ...]
    topological_order: tuple[str, ...]
    root_task_ids: tuple[str, ...]
    terminal_task_ids: tuple[str, ...]
    optional_task_ids: tuple[str, ...]
    gate_applicability_matrix_ref: str
    policy_revocation_epoch: int
    no_effect_profile_ref: str
    runtime_effect_authorized: Literal[False] = False


@dataclass(frozen=True, slots=True)
class GateApplicabilityProofV2:
    proof_id: str
    operation_profile_ref: str
    gate_id: str
    state: Literal["NOT_APPLICABLE_WITH_PROOF"]
    canonical_owner_ref: str
    context_ref: str
    evidence_refs: tuple[str, ...]
    valid_until_utc: datetime
    policy_revocation_epoch: int


@dataclass(frozen=True, slots=True)
class AgentPolicyHardGateResultV2:
    gate_id: str
    state: AgentPolicyGateStateV2
    canonical_owner_ref: str
    context_ref: str
    applicability_proof_ref_or_explicit_absence: str
    evidence_refs: tuple[str, ...]
    reason_codes: tuple[str, ...]
    authority_disposition: AgentPolicyAuthorityDispositionV2
    action_disposition: AgentPolicyActionDispositionV2
    research_disposition: AgentPolicyResearchDispositionV2
    valid_until_utc: datetime


@dataclass(frozen=True, slots=True)
class DecisionFusionPolicyBindingV1:
    schema_version: str
    binding_id: str
    context: AgentPolicyContextV2
    diagnostics: AgentPolicyDiagnosticsV1
    base_capability_decision_ref: str
    gate_results: tuple[AgentPolicyHardGateResultV2, ...]
    economic_decision_receipt_ref_or_explicit_absence: str
    no_trade_alternative_ref: str
    admissible_alternative_refs: tuple[str, ...]
    disagreement_registry_ref: str
    optional_quantum_challenger_ref_or_explicit_absence: str
    authority_disposition: AgentPolicyAuthorityDispositionV2
    action_disposition: AgentPolicyActionDispositionV2
    optional_lane_disposition: AgentPolicyOptionalLaneDispositionV2
    research_disposition: AgentPolicyResearchDispositionV2
    required_restrictive_controls: tuple[str, ...]
    ordered_reason_codes: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    policy_revocation_epoch: int
    runtime_effect_authorized: Literal[False] = False


@dataclass(frozen=True, slots=True)
class TypedDisagreementClaimV2:
    claim_id: str
    principal_id: str
    current_agent_id: str
    duty_ref: str
    subject_ref: str
    claimed_value_ref: str
    unit_ref: str
    basis_ref: str
    context_ref: str
    input_lock_id: str
    observed_at_utc: datetime
    available_at_utc: datetime
    evidence_refs: tuple[str, ...]
    evidence_lineage_cluster_ref: str
    limitation_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TypedDisagreementRecordV2:
    disagreement_id: str
    class_id: str
    subject_ref: str
    context_ref: str
    input_lock_id: str
    claims: tuple[TypedDisagreementClaimV2, ...]
    canonical_owner_ref: str
    canonical_owner_receipt_ref_or_explicit_absence: str
    independent_oracle_ref_or_explicit_absence: str
    resolution_state: DisagreementResolutionStateV2
    authority_disposition: AgentPolicyAuthorityDispositionV2
    action_disposition: AgentPolicyActionDispositionV2
    optional_lane_disposition: AgentPolicyOptionalLaneDispositionV2
    research_disposition: AgentPolicyResearchDispositionV2
    evidence_refs: tuple[str, ...]
    correction_of_ref_or_explicit_absence: str
    superseded_by_ref_or_explicit_absence: str
    recorded_at_utc: datetime


@dataclass(frozen=True, slots=True)
class TypedDisagreementRegistryV1:
    schema_version: str
    registry_id: str
    context: AgentPolicyContextV2
    diagnostics: AgentPolicyDiagnosticsV1
    class_ids: tuple[str, ...]
    records: tuple[TypedDisagreementRecordV2, ...]
    evidence_lineage_graph_ref: str
    unresolved_record_ids: tuple[str, ...]
    resolved_record_ids: tuple[str, ...]
    correction_chain_refs: tuple[str, ...]
    policy_revocation_epoch: int
    runtime_effect_authorized: Literal[False] = False


@dataclass(frozen=True, slots=True)
class BudgetDimensionGrantV2:
    dimension_id: str
    granted_units: int
    unit_ref: str
    authority_ref: str


@dataclass(frozen=True, slots=True)
class AgentTaskBudgetProfileV2:
    profile_id: str
    task_id: str
    grants: tuple[BudgetDimensionGrantV2, ...]
    duration_budget_ns: int
    deadline_utc: datetime
    automatic_retry_count: int
    explicit_retry_policy_ref_or_explicit_absence: str
    parent_budget_ref_or_explicit_absence: str


@dataclass(frozen=True, slots=True)
class AgentBudgetConsumptionReceiptV2:
    receipt_id: str
    profile_ref: str
    task_instance_ref: str
    granted_units: tuple[tuple[str, int], ...]
    consumed_units: tuple[tuple[str, int], ...]
    available_units: tuple[tuple[str, int], ...]
    reserved_units: tuple[tuple[str, int], ...]
    child_reservation_refs: tuple[str, ...]
    duration_consumed_ns: int
    effective_remaining_time_ns: int
    recorded_at_utc: datetime


@dataclass(frozen=True, slots=True)
class AgentBudgetAndTerminationPolicyV1:
    schema_version: str
    policy_id: str
    context: AgentPolicyContextV2
    diagnostics: AgentPolicyDiagnosticsV1
    budget_dimension_registry: tuple[tuple[str, str], ...]
    task_budget_profiles: tuple[AgentTaskBudgetProfileV2, ...]
    duration_clock_id: str
    parent_cancellation_ref_or_explicit_absence: str
    effective_remaining_time_rule: str
    evi_math_ref: Literal["MATH-26"]
    evi_uncertainty_policy_ref: str
    evi_cost_classes: tuple[str, ...]
    continuation_comparator: Literal["CONSERVATIVE_NET_EVI_LCB_STRICTLY_GREATER_THAN_ZERO"]
    research_disposition: AgentPolicyResearchDispositionV2
    policy_revocation_epoch: int
    runtime_effect_authorized: Literal[False] = False


@dataclass(frozen=True, slots=True)
class DelegatedAuthorityContextV1:
    delegation_id: str
    parent_capability_decision_ref: str
    sender_binding_ref: str
    audience_ref: str
    resource_refs: tuple[str, ...]
    action_refs: tuple[str, ...]
    issued_at_utc: datetime
    expires_at_utc: datetime
    delegation_depth: int
    fanout_ordinal: int
    redelegation_allowed: Literal[False]


@dataclass(frozen=True, slots=True)
class TraceContextReceiptV2:
    receipt_id: str
    handling_mode: Literal["FORWARDED", "PARTICIPATED_CHILD", "INVALID_DISCARDED_NEW_ROOT"]
    input_traceparent_or_explicit_absence: str
    input_tracestate_or_explicit_absence: str
    output_traceparent: str
    output_tracestate_or_explicit_absence: str
    correlation_only: Literal[True]
    authority_created: Literal[False]


@dataclass(frozen=True, slots=True)
class AgentCapabilityReceiptV1:
    schema_version: str
    receipt_id: str
    base_decision: AgentCapabilityDecisionV1
    invocation_binding: AgentInvocationBindingV1
    context: AgentPolicyContextV2
    diagnostics: AgentPolicyDiagnosticsV1
    task_instance: AgentTaskInstanceReceiptV2
    delegation_context_or_explicit_absence: DelegatedAuthorityContextV1 | Literal["ABSENT_NOT_AUTHORIZED"]
    budget_receipt: AgentBudgetConsumptionReceiptV2
    hard_gate_results: tuple[AgentPolicyHardGateResultV2, ...]
    disagreement_refs: tuple[str, ...]
    economic_decision_receipt_ref_or_explicit_absence: str
    authority_disposition: AgentPolicyAuthorityDispositionV2
    action_disposition: AgentPolicyActionDispositionV2
    optional_lane_disposition: AgentPolicyOptionalLaneDispositionV2
    research_disposition: AgentPolicyResearchDispositionV2
    owner_view_disposition: AgentPolicyOwnerViewDispositionV2
    required_restrictive_controls: tuple[str, ...]
    ordered_reason_codes: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    limitation_codes: tuple[str, ...]
    idempotency_key: str
    trace_context: TraceContextReceiptV2
    policy_revocation_epoch: int
    no_effect_profile_ref: str
    runtime_effect_authorized: Literal[False] = False


@dataclass(frozen=True, slots=True)
class AgentPolicyEvaluationBundleV2:
    bundle_id: str
    context: AgentPolicyContextV2
    task_dag: LaunchAgentTaskDAGV1
    fusion: DecisionFusionPolicyBindingV1
    disagreements: TypedDisagreementRegistryV1
    budgets: AgentBudgetAndTerminationPolicyV1
    capability_receipt: AgentCapabilityReceiptV1
    public_root_names: tuple[str, ...]
    predecessor_evidence_bindings: tuple[AgentPredecessorEvidenceBindingV1, ...]
    runtime_effect_authorized: Literal[False] = False

    # Private execution trace. The five public projections keep their exact shapes.
    task_instances: tuple[AgentTaskInstanceReceiptV2, ...] = field(default=(), repr=False)
    record_eligible: bool = field(default=False, repr=False)

    @property
    def root_refs(self) -> tuple[str, ...]:
        return (
            self.task_dag.dag_id,
            self.fusion.binding_id,
            self.disagreements.registry_id,
            self.budgets.policy_id,
            self.capability_receipt.receipt_id,
        )

AGENT_POLICY_SCHEMA_V2 = 'QTT_S1_AGENT_POLICY_CONSOLIDATED_V3_4'
AGENT_POLICY_EXPLICIT_ABSENCE_V2 = "ABSENT_NOT_AUTHORIZED"
AP2_PUBLIC_ROOT_NAMES_V2 = (
    'LaunchAgentTaskDAGV1',
    'DecisionFusionPolicyBindingV1',
    'TypedDisagreementRegistryV1',
    'AgentBudgetAndTerminationPolicyV1',
    'AgentCapabilityReceiptV1',
)

_AP2_TASK_ROWS_V2 = (
    ('AP2-T01', 'ADMISSION_CONTEXT_LOCK', 'CURRENT_REQUEST_PRINCIPAL', 'resolve_identity', 'REQUIRED_HARD_GATE', ('CURRENT_AGENT_CAPABILITY_SNAPSHOT', 'AGENT_ORCH_IDENTITY_DUTY_RECEIPT', 'INPUT_LOCK', 'POLICY_VERSION_SET'), ('AP2-G01',), ('AgentCapabilityBundleV1', 'AgentCapabilityPolicySnapshotV1'), ('AgentPolicyContextV2', 'AgentTaskInstanceV2'), ('AP2-F001', 'AP2-F002', 'AP2-F003', 'AP2-F004', 'AP2-F005')),
    ('AP2-T02', 'AUTHORITY_SECURITY_MODE_KILL_PREFLIGHT', 'CURRENT_GOVERNANCE_PRINCIPAL', 'get_snapshot_view', 'REQUIRED_HARD_GATE', ('AUTHORITY_NO_EFFECT', 'SECURITY_CONDUCT', 'MODE_KILL_SNAPSHOT', 'ROUTER_BOUNDARY'), ('AP2-G02', 'AP2-G03', 'AP2-G04'), ('AgentPolicyContextV2', 'AgentBoundaryStateViewV1'), ('AgentPolicyHardGateResultV2',), ('AP2-F006', 'AP2-F007', 'AP2-F008', 'AP2-F009', 'AP2-F010')),
    ('AP2-T03', 'SOURCE_RIGHTS_PIT_VENUE_REVIEW', 'CURRENT_RESEARCH_PRINCIPAL', 'resolve_required_inputs', 'REQUIRED_HARD_GATE', ('SOURCE_CURRENTIZATION', 'RIGHTS', 'PIT_FRESHNESS', 'VENUE_SEMANTICS'), ('AP2-G05', 'AP2-G06'), ('SelectedPITPublicDataContractV2', 'Stage1VenueSemanticsBundleV1'), ('AgentPolicyHardGateResultV2', 'SourceScopeEvidenceReviewV2'), ('AP2-F011', 'AP2-F012', 'AP2-F013')),
    ('AP2-T04', 'MODEL_PARAMETER_EVIDENCE_REVIEW', 'CURRENT_PARAMETER_SELECTOR_PRINCIPAL', 'resolve_applicable_stack', 'REQUIRED_FOR_MODEL_MATERIAL_ACTION', ('MODEL_RISK_USE_LIMIT', 'PARAMETER_POLICY', 'CALIBRATION_UNCERTAINTY', 'EVIDENCE_TIER'), ('AP2-G07',), ('ProbabilityModelKernelV2', 'ComputationParameterPolicyV1', 'ModelRiskDecisionV1'), ('AgentPolicyHardGateResultV2', 'ModelParameterEvidenceReviewV2'), ('AP2-F014', 'AP2-F015')),
    ('AP2-T05', 'EXECUTION_PORTFOLIO_ACCOUNTING_RISK_CUSTODY_REVIEW', 'CURRENT_RISK_REVIEW_PRINCIPAL', 'evaluate_trade_plan', 'REQUIRED_FOR_ECONOMIC_ACTION', ('EXECUTION_SCIENCE', 'PORTFOLIO_ECONOMICS', 'ACCOUNTING_CASH', 'RISK_EXPOSURE', 'CUSTODY_SETTLEMENT'), ('AP2-G08', 'AP2-G09', 'AP2-G10', 'AP2-G11', 'AP2-G12'), ('ExecutionSciencePackV1', 'EconomicDecisionKernelV1', 'AccountingAndTCAServiceV1', 'OrderCustodyStateV2_OR_CURRENT_BOUNDARY'), ('AgentPolicyHardGateResultV2', 'EconomicDecisionKernelReceiptBindingV2'), ('AP2-F016', 'AP2-F017', 'AP2-F018', 'AP2-F019', 'AP2-F020')),
    ('AP2-T06', 'QUANTUM_CHALLENGER_REVIEW', 'CURRENT_QUANTUM_CHALLENGER_PRINCIPAL', 'resolve_contextual_computability', 'OPTIONAL_ASYNC_CHALLENGER', ('SAME_FORMULATION_CLASSICAL_COMPARATOR', 'ORIGINAL_MODEL_FEASIBILITY', 'COST_LATENCY_TTL'), (), ('QuantumBenchmarkEvidenceV1', 'AgentPolicyContextV2'), ('OptionalLaneEvidenceV2',), ('AP2-F021',)),
    ('AP2-T07', 'INDEPENDENT_PEER_CHALLENGE', 'INDEPENDENT_PEER_SELECTOR', 'explain_resolution', 'REQUIRED_WHEN_MATERIAL', ('INDEPENDENT_PRINCIPAL_DUTY', 'PURPOSE_SPECIFIC_INDEPENDENCE', 'SEPARATE_PRODUCER_RUN'), ('AP2-G01', 'AP2-G03', 'AP2-G07', 'AP2-G12'), ('AgentPolicyContextV2', 'EvidenceLineageGraphV2'), ('IndependentPeerChallengeReceiptV2',), ('AP2-F022', 'AP2-F023')),
    ('AP2-T08', 'TYPED_DISAGREEMENT_COMPILATION', 'CURRENT_GOVERNANCE_PRINCIPAL', 'evaluate_trade_plan', 'REQUIRED', ('ALL_MATERIAL_CLAIMS', 'EVIDENCE_LINEAGE_GRAPH', 'CANONICAL_OWNER_MAP'), (), ('TypedDisagreementClaimV2', 'EvidenceLineageGraphV2'), ('TypedDisagreementRegistryV1',), ('AP2-F024', 'AP2-F025')),
    ('AP2-T09', 'DETERMINISTIC_DECISION_BINDING', 'CURRENT_COMMANDER_PRINCIPAL', 'evaluate_trade_plan', 'REQUIRED', ('BASE_CAPABILITY_DECISION', 'ALL_HARD_GATES', 'ECONOMIC_DECISION_RECEIPT', 'DISAGREEMENT_REGISTRY'), ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07', 'AP2-G08', 'AP2-G09', 'AP2-G10', 'AP2-G11', 'AP2-G12'), ('AgentCapabilityDecisionV1', 'EconomicDecisionKernelV1', 'TypedDisagreementRegistryV1'), ('DecisionFusionPolicyBindingV1',), ('AP2-F026', 'AP2-F027', 'AP2-F028')),
    ('AP2-T10', 'REDACTED_OWNER_EXPLANATION_PROJECTION', 'CURRENT_DASHBOARD_PRINCIPAL', 'explain_resolution', 'REQUIRED_FOR_OWNER_VIEW', ('DECISION_BINDING', 'REDACTION_POLICY', 'LIMITATIONS'), (), ('DecisionFusionPolicyBindingV1', 'AgentCapabilityReceiptV1'), ('RedactedOwnerExplanationV2',), ('AP2-F029',)),
    ('AP2-T11', 'DOWNSTREAM_NO_EFFECT_ROUTE', 'CURRENT_COMMANDER_PRINCIPAL', 'submit_candidate_proposal', 'REQUIRED', ('DECISION_BINDING', 'CAPABILITY_RECEIPT', 'NO_EFFECT_PROFILE'), ('AP2-G02', 'AP2-G04'), ('DecisionFusionPolicyBindingV1', 'AgentCapabilityReceiptV1'), ('NO_EFFECT_CANDIDATE_OR_ABSTENTION',), ('AP2-F030', 'AP2-F031')),
)

_AP2_EDGE_ROWS_V2 = (
    ('AP2-E01', 'AP2-T01', 'AP2-T02', 'REQUIRED_PASS_BARRIER'),
    ('AP2-E02', 'AP2-T02', 'AP2-T03', 'REQUIRED_PASS_BARRIER'),
    ('AP2-E03', 'AP2-T03', 'AP2-T04', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E04', 'AP2-T03', 'AP2-T05', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E05', 'AP2-T04', 'AP2-T05', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E06', 'AP2-T04', 'AP2-T06', 'OPTIONAL_EVIDENCE_NO_BLOCK'),
    ('AP2-E07', 'AP2-T02', 'AP2-T07', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E08', 'AP2-T03', 'AP2-T07', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E09', 'AP2-T04', 'AP2-T07', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E10', 'AP2-T05', 'AP2-T07', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E11', 'AP2-T06', 'AP2-T07', 'OPTIONAL_EVIDENCE_NO_BLOCK'),
    ('AP2-E12', 'AP2-T02', 'AP2-T08', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E13', 'AP2-T03', 'AP2-T08', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E14', 'AP2-T04', 'AP2-T08', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E15', 'AP2-T05', 'AP2-T08', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E16', 'AP2-T06', 'AP2-T08', 'OPTIONAL_EVIDENCE_NO_BLOCK'),
    ('AP2-E17', 'AP2-T07', 'AP2-T08', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E18', 'AP2-T08', 'AP2-T09', 'REQUIRED_TERMINAL_EVIDENCE'),
    ('AP2-E19', 'AP2-T02', 'AP2-T09', 'REQUIRED_PASS_BARRIER'),
    ('AP2-E20', 'AP2-T09', 'AP2-T10', 'PROJECTION_ONLY'),
    ('AP2-E21', 'AP2-T09', 'AP2-T11', 'REQUIRED_TERMINAL_EVIDENCE'),
)

_AP2_OPERATION_PROFILE_ROWS_V2 = (
    ('resolve_identity', 'AP2-OPPROFILE-01', 'DIAGNOSTIC', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04'), ()),
    ('resolve_contextual_computability', 'AP2-OPPROFILE-02', 'DIAGNOSTIC', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07', 'AP2-G12'), (('accounting_material', 'AP2-G09'), ('custody_material', 'AP2-G11'), ('execution_material', 'AP2-G08'), ('risk_material', 'AP2-G10'))),
    ('resolve_applicable_stack', 'AP2-OPPROFILE-03', 'DIAGNOSTIC', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07', 'AP2-G12'), (('accounting_material', 'AP2-G09'), ('custody_material', 'AP2-G11'), ('execution_material', 'AP2-G08'), ('risk_material', 'AP2-G10'))),
    ('resolve_required_inputs', 'AP2-OPPROFILE-04', 'DIAGNOSTIC', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07', 'AP2-G12'), (('accounting_material', 'AP2-G09'), ('custody_material', 'AP2-G11'), ('execution_material', 'AP2-G08'), ('risk_material', 'AP2-G10'))),
    ('compute_component', 'AP2-OPPROFILE-05', 'COMPUTE', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07', 'AP2-G12'), (('accounting_material', 'AP2-G09'), ('custody_material', 'AP2-G11'), ('execution_material', 'AP2-G08'), ('risk_material', 'AP2-G10'))),
    ('compute_stack', 'AP2-OPPROFILE-06', 'COMPUTE', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07', 'AP2-G12'), (('accounting_material', 'AP2-G09'), ('custody_material', 'AP2-G11'), ('execution_material', 'AP2-G08'), ('risk_material', 'AP2-G10'))),
    ('compare_with_no_trade', 'AP2-OPPROFILE-07', 'COMPUTE', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07', 'AP2-G08', 'AP2-G09', 'AP2-G10', 'AP2-G11', 'AP2-G12'), ()),
    ('evaluate_trade_plan', 'AP2-OPPROFILE-08', 'COMPUTE', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07', 'AP2-G08', 'AP2-G09', 'AP2-G10', 'AP2-G11', 'AP2-G12'), ()),
    ('get_snapshot_view', 'AP2-OPPROFILE-09', 'DIAGNOSTIC', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04'), ()),
    ('explain_resolution', 'AP2-OPPROFILE-10', 'DIAGNOSTIC', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04'), ()),
    ('submit_candidate_proposal', 'AP2-OPPROFILE-11', 'RECORD', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07', 'AP2-G08', 'AP2-G09', 'AP2-G10', 'AP2-G11', 'AP2-G12'), ()),
    ('request_materialization_work_order', 'AP2-OPPROFILE-12', 'DIAGNOSTIC', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07'), (('accounting_material', 'AP2-G09'), ('custody_material', 'AP2-G11'), ('execution_material', 'AP2-G08'), ('numeric_material', 'AP2-G12'), ('risk_material', 'AP2-G10'))),
    ('compile_replay_paper_cohort', 'AP2-OPPROFILE-13', 'COMPUTE', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07', 'AP2-G12'), (('accounting_material', 'AP2-G09'), ('custody_material', 'AP2-G11'), ('execution_material', 'AP2-G08'), ('risk_material', 'AP2-G10'))),
    ('register_replay_paper_result', 'AP2-OPPROFILE-14', 'RECORD', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07', 'AP2-G08', 'AP2-G09', 'AP2-G10', 'AP2-G11', 'AP2-G12'), ()),
    ('build_evidence_bundle', 'AP2-OPPROFILE-15', 'RECORD', ('AP2-G01', 'AP2-G02', 'AP2-G03', 'AP2-G04', 'AP2-G05', 'AP2-G06', 'AP2-G07', 'AP2-G12'), (('accounting_material', 'AP2-G09'), ('custody_material', 'AP2-G11'), ('execution_material', 'AP2-G08'), ('risk_material', 'AP2-G10'))),
)

_AP2_GATE_ROWS_V2 = (
    ('AP2-G01', 'IDENTITY_DELEGATION_VERSION_SCOPE', 'AgentCapabilityResolverV1 and AGENT-ORCH current owner', ('NOT_APPLICABLE', 'DENIED', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-G02', 'NO_EFFECT_OPERATION_TOOL_CAPABILITY', 'AgentCapabilityResolverV1', ('SUBMIT_DISABLED', 'DENIED', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-G03', 'SECURITY_CONDUCT_TAINT_DATA_MINIMIZATION', 'Security/conduct owner through current capability boundary', ('SUBMIT_DISABLED', 'QUARANTINED', 'NOT_REQUESTED', 'UNAVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-G04', 'MODE_KILL_SNAPSHOT_ROUTER', 'Mode/snapshot/authority owners', ('SUBMIT_DISABLED', 'DENIED', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-G05', 'SOURCE_RIGHTS_PIT_FRESHNESS', 'Source/PIT/currentization owner', ('UNAVAILABLE', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-G06', 'SELECTED_VENUE_CONTRACT_SEMANTICS', 'Venue semantics owner and launch graph', ('UNAVAILABLE', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-G07', 'MODEL_RISK_USE_LIMIT_EVIDENCE', 'Model-risk/evidence/parameter owners', ('MORE_EVIDENCE_REQUIRED', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'STOP_RESEARCH')),
    ('AP2-G08', 'EXECUTION_FILL_LATENCY_CAPACITY', 'Execution-science owner', ('NO_TRADE', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-G09', 'ACCOUNTING_CASH_RECONCILIATION', 'Accounting/cash owner', ('SUBMIT_DISABLED', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-G10', 'HARD_RISK_EXPOSURE_DRAWDOWN', 'Capital-risk owner', ('NO_TRADE', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-G11', 'CUSTODY_SETTLEMENT_FINALITY', 'Custody/settlement owner', ('SAFE_HOLD', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-G12', 'NUMERIC_UNIT_CONSERVATION_ECONOMIC_OWNER', 'QKU math/accounting/Portfolio Economics owner', ('NO_TRADE', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
)

_AP2_PREDECESSOR_ROWS_V2 = (
    ('AP2-PRED-001', 'SelectedFeatureAndLabelContractV1', ('AP2-G07',)),
    ('AP2-PRED-002', 'ProbabilityAndFairValueModelPackV1', ('AP2-G07',)),
    ('AP2-PRED-003', 'CalibrationAndUncertaintyPackV1', ('AP2-G07',)),
    ('AP2-PRED-004', 'ModelArtifactLineageAndEnvironmentV1', ('AP2-G07',)),
    ('AP2-PRED-005', 'AbstentionOODDriftAndFallbackPolicyV1', ('AP2-G07',)),
    ('AP2-PRED-006', 'SelectedVenueRealityBindingV1', ('AP2-G06',)),
    ('AP2-PRED-007', 'FeeAndRebateBindingV1', ('AP2-G06',)),
    ('AP2-PRED-008', 'OrderLifecycleSemanticBindingV1', ('AP2-G06',)),
    ('AP2-PRED-009', 'SettlementResolutionBindingV1', ('AP2-G06',)),
    ('AP2-PRED-010', 'ExecutionSciencePackV1', ('AP2-G08',)),
    ('AP2-PRED-011', 'FillAndQueueModelPackV1', ('AP2-G08',)),
    ('AP2-PRED-012', 'TCAAndMarkoutPackV1', ('AP2-G08',)),
    ('AP2-PRED-013', 'CapacityFrontierPackV1', ('AP2-G08',)),
    ('AP2-PRED-014', 'ExecutionModelAbstentionPolicyV1', ('AP2-G08',)),
    ('AP2-PRED-015', 'EconomicDecisionKernelV1', ('AP2-G09', 'AP2-G10', 'AP2-G11', 'AP2-G12')),
    ('AP2-PRED-016', 'BranchCashflowScenarioPackV1', ('AP2-G09', 'AP2-G10', 'AP2-G11', 'AP2-G12')),
    ('AP2-PRED-017', 'NetCashLCBAndNoTradePackV1', ('AP2-G09', 'AP2-G10', 'AP2-G11', 'AP2-G12')),
    ('AP2-PRED-018', 'PortfolioExposureAndSizingPackV1', ('AP2-G09', 'AP2-G10', 'AP2-G11', 'AP2-G12')),
    ('AP2-PRED-019', 'ForwardActionValuePackV1', ('AP2-G09', 'AP2-G10', 'AP2-G11', 'AP2-G12')),
    ('AP2-PRED-020', 'selected profiles', ('AP2-G01', 'AP2-G06')),
    ('AP2-PRED-021', 'AgentCapabilityDecisionV1', ('AP2-G01', 'AP2-G02')),
    ('AP2-PRED-022', 'competing-risk fill conservation', ('AP2-G08',)),
    ('AP2-PRED-023', 'unattributed queue cancellation', ('AP2-G08',)),
    ('AP2-PRED-024', 'state-aware NO_TRADE', ('AP2-G12',)),
    ('AP2-PRED-025', 'pairwise robust action comparison', ('AP2-G12',)),
)

_AP2_DISAGREEMENT_ROWS_V2 = (
    ('AP2-D01', 'IDENTITY_SCOPE', 'Identity/capability owner', ('NOT_APPLICABLE', 'DENIED', 'NOT_REQUESTED', 'UNAVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-D02', 'SOURCE_CURRENTNESS', 'Source/PIT owner', ('UNAVAILABLE', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-D03', 'VENUE_SEMANTICS', 'Selected venue-semantics owner', ('UNAVAILABLE', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-D04', 'UNIT_BASIS_PRECISION', 'Accounting/QKU owner', ('NO_TRADE', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-D05', 'NUMERIC_VALUE', 'Certified math/oracle owner', ('NO_TRADE', 'QUARANTINED', 'NOT_REQUESTED', 'UNAVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-D06', 'MODEL_EVIDENCE', 'Model-risk/evidence owner', ('MORE_EVIDENCE_REQUIRED', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'STOP_RESEARCH')),
    ('AP2-D07', 'EXECUTION_FILL_LATENCY', 'Execution-science owner', ('NO_TRADE', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-D08', 'ACCOUNTING_CASH', 'Accounting/cash owner', ('SUBMIT_DISABLED', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-D09', 'RISK', 'Capital-risk owner', ('NO_TRADE', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-D10', 'SECURITY_CONDUCT_TAINT', 'Security/conduct owner', ('SUBMIT_DISABLED', 'QUARANTINED', 'NOT_REQUESTED', 'UNAVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-D11', 'MODE_KILL_SNAPSHOT', 'Mode/snapshot owner', ('SUBMIT_DISABLED', 'DENIED', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-D12', 'CUSTODY_SETTLEMENT', 'Custody/settlement owner', ('SAFE_HOLD', 'ELIGIBLE_NO_EFFECT', 'NOT_REQUESTED', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-D13', 'QUANTUM_FEASIBILITY_UTILITY', 'Quantum benchmark owner', ('CONTINUE_NO_EFFECT', 'ELIGIBLE_NO_EFFECT', 'CLASSICAL_ONLY', 'AVAILABLE', 'NOT_APPLICABLE')),
    ('AP2-D14', 'ACTION_EXPLANATION', 'Economic decision owner, then owner review', ('NO_TRADE', 'OWNER_ESCALATION_REQUIRED', 'NOT_REQUESTED', 'UNAVAILABLE', 'NOT_APPLICABLE')),
)



AP2_GATE_OWNERS_V2 = MappingProxyType({row[0]: row[2] for row in _AP2_GATE_ROWS_V2})
_AP2_GATE_IDS_V2 = tuple(AP2_GATE_OWNERS_V2)
_AP2_OPERATION_PROFILES_V2 = MappingProxyType({row[0]: row[1:] for row in _AP2_OPERATION_PROFILE_ROWS_V2})
_AP2_ADMISSION_GATES_V2 = frozenset(_AP2_GATE_IDS_V2[:4])
_AP2_PURE_RECEIPT_REDUCER_V2 = "PURE_RECEIPT_CONSUMPTION_OR_REDUCER_NO_PUBLIC_RECURSION"


def _require_ap2_v2(condition: bool, reason: ReasonCode, detail: str) -> None:
    if not condition:
        raise AuthorityDeniedError(reason, detail)


def _ap2_text_v2(value: object) -> bool:
    from .parameter_policy import _launch_agent_text_v2

    return _launch_agent_text_v2(value)


def _ap2_utc_v2(value: object) -> bool:
    return type(value) is datetime and value.tzinfo is timezone.utc


def _ap2_refs_v2(values: object, *, nonempty: bool = False) -> bool:
    return (
        type(values) is tuple and (not nonempty or bool(values))
        and all(_ap2_text_v2(value) for value in values) and len(values) == len(set(values))
    )


def _ap2_count_v2(value: object) -> bool:
    return type(value) is int and value >= 0


def _ap2_id_v2(kind: str, *identity: object) -> str:
    from .serialization import deterministic_json

    return f"AP2::{kind}::{sha256(deterministic_json(identity).encode('utf-8')).hexdigest()}"


@dataclass(frozen=True, slots=True)
class AgentPolicyGateOwnerEvidenceV2:
    """A readback from a canonical owner, with binding and availability separated."""

    gate_id: str
    canonical_owner_ref: str
    context_ref: str
    input_lock_id: str
    evaluated_at_utc: datetime
    available_at_utc: datetime
    valid_until_utc: datetime
    policy_revocation_epoch: int
    evidence_refs: tuple[str, ...]
    passed: bool


@dataclass(frozen=True, slots=True)
class AgentPolicyPeerEvidenceV2:
    review_purpose: Literal["NUMERICAL_RECONSTRUCTION", "SOURCE_CORROBORATION"]
    input_lock_id: str
    producer_principal_id: str
    producer_duty_ref: str
    producer_run_ref: str
    producer_method_ref: str
    producer_origin_ref: str
    reviewer_principal_id: str
    reviewer_duty_ref: str
    reviewer_run_ref: str
    reviewer_method_ref: str
    reviewer_origin_ref: str
    receipt_ref: str
    available_at_utc: datetime
    valid_until_utc: datetime


@dataclass(frozen=True, slots=True)
class AgentPolicyPredecessorValidationV2:
    receipt_id: str
    validation_owner_ref: str
    validation_method_ref: str
    available_at_utc: datetime
    valid_until_utc: datetime
    accepted: bool
    producer_projection: AgentPredecessorEvidenceBindingV1


@dataclass(frozen=True, slots=True)
class AgentPolicyPredecessorPinV2:
    binding_id: str
    owner_ref: str
    producer_semantic_version: str
    authority_ref: str
    policy_revocation_epoch: int
    valid_until_utc: datetime


@dataclass(frozen=True, slots=True)
class AgentPolicyPredecessorViewsV2:
    """Separately read owner projections from the original aggregate and receipt indexes."""

    binding: AgentPredecessorEvidenceBindingV1
    root: AgentPredecessorEvidenceBindingV1
    receipt: AgentPredecessorEvidenceBindingV1
    validations: tuple[AgentPolicyPredecessorValidationV2, ...]
    pin: AgentPolicyPredecessorPinV2 | None = None


@dataclass(frozen=True, slots=True)
class AgentResearchEVIInputV2:
    action_ids: tuple[str, ...]
    current_action_values: tuple[Decimal, ...]
    scenarios: tuple[tuple[Decimal, tuple[Decimal, ...]], ...]
    acquisition_costs: tuple[tuple[str, Decimal], ...]
    uncertainty_reserve: Decimal
    coherence_tolerance: Decimal
    remaining_ns: int
    policy_ref: str | None = None


@dataclass(frozen=True, slots=True)
class AgentPolicyEvidenceViewV2:
    """Private projection assembled by the existing producer/receiver owners."""

    gate_evidence: tuple[AgentPolicyGateOwnerEvidenceV2, ...] = ()
    inapplicability_proofs: tuple[GateApplicabilityProofV2, ...] = ()
    material_dependencies: tuple[str, ...] = ()
    predecessors: tuple[AgentPolicyPredecessorViewsV2, ...] = ()
    independent_peer: AgentPolicyPeerEvidenceV2 | None = None
    require_independent_review: bool = False
    budget: AgentBudgetConsumptionReceiptV2 | None = None
    budget_profile: AgentTaskBudgetProfileV2 | None = None
    evi_input: AgentResearchEVIInputV2 | None = None
    quantum_requested: bool = False
    optional_quantum_ref: str | None = None
    economic_decision_ref: str | None = None
    no_trade_alternative_ref: str | None = None
    admissible_alternative_refs: tuple[str, ...] = ()
    disagreements: tuple[TypedDisagreementRecordV2, ...] = ()
    accepted_owner_receipt_refs: tuple[str, ...] = ()
    blocking_reason_codes: tuple[str, ...] = ()
    restrictive_controls: tuple[str, ...] = ()
    parent_cancel_ref: str | None = None
    parent_remaining_ns: int | None = None
    deadline_uncertainty_ns: int = 0
    owner_view_available: bool = True
    traceparent: str | None = None
    tracestate: str | None = None
    trace_participates: bool = False
    record_integrity_ref: str | None = None


def _preflight_launch_agent_policy_v1(
    base: AgentCapabilityDecisionV1,
    context: AgentPolicyContextV2,
    current_owner_state: Callable[[], tuple[datetime, int]],
) -> tuple[datetime, tuple]:
    from .stage1_launch_graph import STAGE1_SELECTED_PROFILE_IDS_V2

    _require_ap2_v2(
        type(base) is AgentCapabilityDecisionV1 and type(context) is AgentPolicyContextV2,
        ReasonCode.CAPABILITY_DENIED, "AP2 requires its current admission and context",
    )
    profile = _AP2_OPERATION_PROFILES_V2.get(base.operation_id)
    _require_ap2_v2(
        profile is not None and context.operation_profile_ref == profile[0]
        and base.policy_version == context.policy_version == POLICY_VERSION
        and base.no_effect_profile_ref == context.no_effect_profile_ref == NO_EFFECT_PROFILE_REF
        and base.runtime_effect_authorized is False
        and all(_ap2_text_v2(value) for value in (
            context.context_id, context.input_lock_id, context.market_scope_ref, context.venue_scope_ref,
            context.candidate_scope_ref, context.portfolio_scope_ref_or_explicit_absence,
            context.registry_version, context.parameter_policy_ref, base.principal_id,
            base.current_agent_id, base.decision_id, base.idempotency_key,
        ))
        and type(context.selected_profile_ids) is tuple
        and all(type(profile_id) is str for profile_id in context.selected_profile_ids)
        and context.selected_profile_ids == tuple(profile_id.value for profile_id in STAGE1_SELECTED_PROFILE_IDS_V2)
        and all(_ap2_refs_v2(refs) for refs in (
            context.implementation_version_requirements, context.source_epoch_refs, context.snapshot_version_refs,
        ))
        and _ap2_count_v2(context.policy_revocation_epoch)
        and _ap2_utc_v2(context.evaluated_at_utc) and _ap2_utc_v2(context.valid_until_utc)
        and context.evaluated_at_utc < context.valid_until_utc,
        ReasonCode.TASK_SCOPE_MISMATCH, "AP2 exact invocation context mismatch",
    )
    evaluated, epoch = current_owner_state()
    _require_ap2_v2(
        _ap2_count_v2(epoch) and epoch == context.policy_revocation_epoch
        and _ap2_utc_v2(evaluated) and context.evaluated_at_utc <= evaluated < context.valid_until_utc,
        ReasonCode.TASK_ENVELOPE_STALE, "AP2 owner time or revocation epoch is stale",
    )
    return evaluated, profile


def _ap2_gate_evidence_current_v2(
    owner_view: AgentPolicyGateOwnerEvidenceV2, context: AgentPolicyContextV2, current: datetime,
) -> bool:
    return (
        type(owner_view) is AgentPolicyGateOwnerEvidenceV2
        and AP2_GATE_OWNERS_V2.get(owner_view.gate_id) == owner_view.canonical_owner_ref
        and owner_view.context_ref == context.context_id and owner_view.input_lock_id == context.input_lock_id
        and _ap2_count_v2(owner_view.policy_revocation_epoch)
        and owner_view.policy_revocation_epoch == context.policy_revocation_epoch
        and _ap2_refs_v2(owner_view.evidence_refs, nonempty=True)
        and type(owner_view.passed) is bool
        and all(_ap2_utc_v2(value) for value in (
            owner_view.evaluated_at_utc, owner_view.available_at_utc, owner_view.valid_until_utc,
        ))
        and owner_view.evaluated_at_utc <= owner_view.available_at_utc <= context.evaluated_at_utc
        and current < owner_view.valid_until_utc
    )


def _bind_agent_predecessor_evidence_v2(
    views: tuple[AgentPolicyPredecessorViewsV2, ...], context: AgentPolicyContextV2, current: datetime,
) -> tuple[AgentPredecessorEvidenceBindingV1, ...]:
    """An unavailable owner root is retained as absence, never as synthetic proof."""
    subjects = {binding_id: subject for binding_id, subject, _ in _AP2_PREDECESSOR_ROWS_V2}
    accepted: dict[str, AgentPredecessorEvidenceBindingV1] = {}
    for view in views:
        _require_ap2_v2(type(view) is AgentPolicyPredecessorViewsV2, ReasonCode.INPUT_OWNER_MISMATCH,
                       "invalid AP2 owner view")
        binding = view.binding
        _require_ap2_v2(
            type(binding) is AgentPredecessorEvidenceBindingV1
            and binding.binding_id in subjects and binding.binding_id not in accepted
            and binding.producer_contract_name == subjects[binding.binding_id],
            ReasonCode.INPUT_SCHEMA_MISMATCH, "unknown or duplicate AP2 predecessor binding",
        )
        accepted[binding.binding_id] = replace(binding, evidence_state="UNAVAILABLE", validation_receipt_refs=())
        pin = view.pin
        if (
            type(pin) is not AgentPolicyPredecessorPinV2 or pin.binding_id != binding.binding_id
            or not _ap2_text_v2(pin.authority_ref) or pin.owner_ref != binding.producer_owner_ref
            or pin.producer_semantic_version != binding.producer_semantic_version
            or not _ap2_count_v2(pin.policy_revocation_epoch)
            or pin.policy_revocation_epoch != binding.policy_revocation_epoch
            or not _ap2_utc_v2(pin.valid_until_utc) or current >= pin.valid_until_utc
            or type(view.root) is not AgentPredecessorEvidenceBindingV1
            or type(view.receipt) is not AgentPredecessorEvidenceBindingV1
            or view.root is binding or view.receipt is binding or view.root is view.receipt
            or view.root != binding or view.receipt != binding
            or any(type(item.policy_revocation_epoch) is not int or item.runtime_effect_authorized is not False
                   for item in (binding, view.root, view.receipt))
            or not all(_ap2_text_v2(value) for value in (
                binding.producer_owner_ref, binding.producer_bundle_ref, binding.producer_root_ref,
                binding.producer_receipt_ref, binding.producer_semantic_version,
            ))
            or binding.context_ref != context.context_id or binding.input_lock_id != context.input_lock_id
            or binding.profile_ids != context.selected_profile_ids
            or binding.source_epoch_refs != context.source_epoch_refs
            or binding.snapshot_version_refs != context.snapshot_version_refs
            or binding.parameter_policy_ref != context.parameter_policy_ref
            or binding.policy_revocation_epoch != context.policy_revocation_epoch
            or binding.evidence_state != "VALIDATED_NO_EFFECT"
            or not _ap2_utc_v2(binding.evaluated_at_utc) or not _ap2_utc_v2(binding.valid_until_utc)
            or not binding.evaluated_at_utc <= context.evaluated_at_utc <= current < binding.valid_until_utc
            or not _ap2_refs_v2(binding.validation_receipt_refs, nonempty=True)
            or type(view.validations) is not tuple
        ):
            continue
        receipts = []
        for validation in view.validations:
            if (
                type(validation) is AgentPolicyPredecessorValidationV2
                and validation.accepted is True
                and validation.producer_projection is not binding
                and type(validation.producer_projection) is AgentPredecessorEvidenceBindingV1
                and validation.producer_projection == binding
                and type(validation.producer_projection.policy_revocation_epoch) is int
                and validation.producer_projection.runtime_effect_authorized is False
                and _ap2_text_v2(validation.receipt_id)
                and _ap2_text_v2(validation.validation_owner_ref)
                and _ap2_text_v2(validation.validation_method_ref)
                and _ap2_utc_v2(validation.available_at_utc) and _ap2_utc_v2(validation.valid_until_utc)
                and binding.evaluated_at_utc <= validation.available_at_utc <= context.evaluated_at_utc
                and current < validation.valid_until_utc
            ):
                receipts.append(validation.receipt_id)
        if tuple(receipts) == binding.validation_receipt_refs:
            accepted[binding.binding_id] = binding
    return tuple(accepted[row[0]] for row in _AP2_PREDECESSOR_ROWS_V2 if row[0] in accepted)


def _select_launch_agent_principal_v1(
    peers: tuple[AgentPolicyPeerEvidenceV2, ...], context: AgentPolicyContextV2, current: datetime,
) -> AgentPolicyPeerEvidenceV2 | None:
    eligible = []
    for peer in peers:
        if (
            type(peer) is not AgentPolicyPeerEvidenceV2 or peer.input_lock_id != context.input_lock_id
            or peer.review_purpose not in ("NUMERICAL_RECONSTRUCTION", "SOURCE_CORROBORATION")
            or not all(_ap2_text_v2(value) for value in (
                peer.producer_principal_id, peer.producer_duty_ref, peer.producer_run_ref,
                peer.producer_method_ref, peer.producer_origin_ref, peer.reviewer_principal_id,
                peer.reviewer_duty_ref, peer.reviewer_run_ref, peer.reviewer_method_ref,
                peer.reviewer_origin_ref, peer.receipt_ref,
            ))
            or not _ap2_utc_v2(peer.available_at_utc) or not _ap2_utc_v2(peer.valid_until_utc)
            or not peer.available_at_utc <= context.evaluated_at_utc <= current < peer.valid_until_utc
        ):
            continue
        producer = (peer.producer_principal_id, peer.producer_duty_ref, peer.producer_run_ref, peer.producer_method_ref)
        reviewer = (peer.reviewer_principal_id, peer.reviewer_duty_ref, peer.reviewer_run_ref, peer.reviewer_method_ref)
        if any(left == right for left, right in zip(producer, reviewer, strict=True)):
            continue
        if peer.review_purpose == "SOURCE_CORROBORATION" and peer.producer_origin_ref == peer.reviewer_origin_ref:
            continue
        eligible.append(peer)
    return min(eligible, key=lambda item: (item.reviewer_duty_ref, item.reviewer_principal_id, item.receipt_ref),
               default=None)


def _resolve_launch_agent_gate_applicability_v1(
    gate_id: str, *, required: frozenset[str], proof: GateApplicabilityProofV2 | None,
    context: AgentPolicyContextV2, current: datetime,
) -> bool:
    """True only for an exact not-applicable proof from the current policy owner."""
    return (
        gate_id not in required and type(proof) is GateApplicabilityProofV2
        and proof.gate_id == gate_id and proof.operation_profile_ref == context.operation_profile_ref
        and proof.canonical_owner_ref == "CURRENT_OPERATION_PROFILE_OWNER"
        and proof.context_ref == context.context_id and proof.state == "NOT_APPLICABLE_WITH_PROOF"
        and _ap2_count_v2(proof.policy_revocation_epoch) and proof.policy_revocation_epoch == context.policy_revocation_epoch
        and _ap2_text_v2(proof.proof_id) and _ap2_refs_v2(proof.evidence_refs, nonempty=True)
        and _ap2_utc_v2(proof.valid_until_utc) and current < proof.valid_until_utc
    )



def _operation_profile_gate_proofs_v2(base, context, profile):
    """Project exclusions declared by the fixed, current operation profile."""
    if profile is not _AP2_OPERATION_PROFILES_V2.get(base.operation_id) or profile[0] != context.operation_profile_ref:
        return ()
    _, _, mandatory, conditional = profile
    # A conditional gate needs an owner assessment of the exact dependency.
    # The profile alone establishes only exclusions outside both lists.
    declared = frozenset((*mandatory, *(gate_id for _, gate_id in conditional)))
    owner_refs = (context.operation_profile_ref, context.policy_version, base.decision_id)
    return tuple(
        GateApplicabilityProofV2(
            _ap2_id_v2("OPERATION_PROFILE_EXCLUSION", *owner_refs, context.context_id, gate_id),
            context.operation_profile_ref, gate_id, "NOT_APPLICABLE_WITH_PROOF", "CURRENT_OPERATION_PROFILE_OWNER",
            context.context_id, owner_refs, context.valid_until_utc, context.policy_revocation_epoch,
        )
        for gate_id in _AP2_GATE_IDS_V2 if gate_id not in declared
    )


def _ap2_diagnostics_v2(
    reasons: Iterable[str] = (), refs: Iterable[str] = (), limits: Iterable[str] = (),
) -> AgentPolicyDiagnosticsV1:
    return AgentPolicyDiagnosticsV1(tuple(dict.fromkeys(reasons)), tuple(dict.fromkeys(refs)),
                                    tuple(dict.fromkeys(limits)))


def _compile_launch_agent_task_dag_v1(
    context: AgentPolicyContextV2, diagnostics: AgentPolicyDiagnosticsV1,
    templates: tuple[LaunchAgentTaskTemplateV2, ...] | None = None,
    edges: tuple[LaunchAgentTaskEdgeV2, ...] | None = None,
) -> LaunchAgentTaskDAGV1:
    if templates is None:
        templates = tuple(
            LaunchAgentTaskTemplateV2(
                task_id, task_class,
                AgentPrincipalSelectorV2(selector, (), (), (), (), "NUMERICAL_RECONSTRUCTION",
                                         "DUTY_THEN_PRINCIPAL_ASCENDING"),
                operation, _AP2_PURE_RECEIPT_REDUCER_V2, AgentPolicyTaskRequirementV2(requirement), evidence,
                gates, inputs, outputs, failures,
            ) for task_id, task_class, selector, operation, requirement, evidence, gates, inputs, outputs, failures
            in _AP2_TASK_ROWS_V2
        )
    if edges is None:
        edges = tuple(LaunchAgentTaskEdgeV2(edge_id, producer, consumer, AgentPolicyEdgeKindV2(kind), edge_id)
                      for edge_id, producer, consumer, kind in _AP2_EDGE_ROWS_V2)
    ids = [task.task_id for task in templates]
    _require_ap2_v2(len(ids) == len(set(ids)) and all(_ap2_text_v2(task_id) for task_id in ids),
                   ReasonCode.INVALID_CONTRACT, "duplicate or invalid AP2 task")
    degree = dict.fromkeys(ids, 0)
    successors: dict[str, list[str]] = {task_id: [] for task_id in ids}
    edge_ids = set()
    for edge in edges:
        _require_ap2_v2(
            type(edge.edge_kind) is AgentPolicyEdgeKindV2 and edge.edge_id not in edge_ids
            and edge.producer_task_id in degree and edge.consumer_task_id in degree
            and edge.producer_task_id != edge.consumer_task_id,
            ReasonCode.INVALID_CONTRACT, "duplicate or invalid AP2 dependency",
        )
        edge_ids.add(edge.edge_id)
        degree[edge.consumer_task_id] += 1
        successors[edge.producer_task_id].append(edge.consumer_task_id)
    roots = tuple(sorted(task for task, count in degree.items() if count == 0))
    ready = list(roots)
    order = []
    while ready:
        task = ready.pop(0)
        order.append(task)
        for dependent in successors[task]:
            degree[dependent] -= 1
            if degree[dependent] == 0:
                ready.append(dependent)
        ready.sort()
    _require_ap2_v2(len(order) == len(templates), ReasonCode.DEPENDENCY_CLOSURE_FAILED, "cyclic AP2 task graph")
    return LaunchAgentTaskDAGV1(
        AGENT_POLICY_SCHEMA_V2, _ap2_id_v2("DAG", context.context_id, context.input_lock_id, context.operation_profile_ref,
                                         context.policy_revocation_epoch),
        context, diagnostics, templates, edges, tuple(order), roots,
        tuple(sorted(task for task, children in successors.items() if not children)),
        tuple(task.task_id for task in templates if task.requirement is AgentPolicyTaskRequirementV2.OPTIONAL_ASYNC_CHALLENGER),
        context.operation_profile_ref, context.policy_revocation_epoch, context.no_effect_profile_ref,
    )


def _ap2_duration_until_ns_v2(current: datetime, expiry: datetime) -> int:
    delta = expiry - current
    return (delta.days * 86_400_000_000 + delta.seconds * 1_000_000 + delta.microseconds) * 1000


def build_lp08_agent_budget_consumption_v1(
    *, context: AgentPolicyContextV2, receipt_ref: str, reserved_units: int, consumed_units: int,
    duration_consumed_ns: int, remaining_ns: int, observed_at_utc: datetime,
) -> AgentBudgetConsumptionReceiptV2:
    from .parameter_policy import (
        AP2_BUDGET_DIMENSIONS_V2, lp08_research_conformance_limits_v1,
    )

    limits = lp08_research_conformance_limits_v1(context.parameter_policy_ref)
    cap = limits["compute_units_reserved"]
    duration_cap = limits["active_local_processing_elapsed_ns"]
    _require_ap2_v2(
        all(_ap2_count_v2(value) for value in (reserved_units, consumed_units, duration_consumed_ns, remaining_ns))
        and _ap2_utc_v2(observed_at_utc) and _ap2_text_v2(receipt_ref)
        and reserved_units + consumed_units <= cap and duration_consumed_ns + remaining_ns <= duration_cap,
        ReasonCode.BUDGET_EXCEEDED, "invalid exact LP08 reservation settlement",
    )
    def amounts(local_units: int) -> tuple[tuple[str, int], ...]:
        return tuple((dimension, local_units if dimension == "local_compute_units" else 0)
                     for dimension in AP2_BUDGET_DIMENSIONS_V2)

    return AgentBudgetConsumptionReceiptV2(
        receipt_ref, context.parameter_policy_ref, context.input_lock_id, amounts(cap), amounts(consumed_units),
        amounts(cap - consumed_units - reserved_units), amounts(reserved_units), (), duration_consumed_ns,
        remaining_ns, observed_at_utc,
    )


def _evaluate_launch_agent_budget_v1(
    context: AgentPolicyContextV2, evidence: AgentPolicyEvidenceViewV2, current_utc: datetime,
) -> tuple[AgentBudgetAndTerminationPolicyV1, AgentBudgetConsumptionReceiptV2]:
    from .parameter_policy import (
        AP2_BUDGET_DIMENSIONS_V2, AP2_EVI_COST_CLASSES_V2, AP2_PHASE_A_ZERO_BUDGET_DIMENSIONS_V2,
        LP08_RESEARCH_CONFORMANCE_PROFILE_REF_V1, lp08_research_conformance_limits_v1,
    )

    absent = AGENT_POLICY_EXPLICIT_ABSENCE_V2
    actual = evidence.budget
    profile = evidence.budget_profile
    _require_ap2_v2(profile is None or type(profile) is AgentTaskBudgetProfileV2, ReasonCode.BUDGET_EXCEEDED,
                    "invalid exact AP2 task budget profile")
    dimensions = tuple((dimension, "count") for dimension in AP2_BUDGET_DIMENSIONS_V2)
    zero = tuple((dimension, 0) for dimension in AP2_BUDGET_DIMENSIONS_V2)
    if actual is None:
        actual = AgentBudgetConsumptionReceiptV2(
            _ap2_id_v2("NO_BUDGET", context.input_lock_id), absent, context.input_lock_id,
            zero, zero, zero, zero, (), 0, 0, context.evaluated_at_utc,
        )
    else:
        _require_ap2_v2(type(actual) is AgentBudgetConsumptionReceiptV2, ReasonCode.BUDGET_EXCEEDED,
                       "invalid AP2 budget receipt type")
        rows = (actual.granted_units, actual.consumed_units, actual.reserved_units, actual.available_units)
        _require_ap2_v2(
            all(type(row) is tuple and all(type(cell) is tuple and len(cell) == 2 and _ap2_count_v2(cell[1])
                                          for cell in row) and tuple(cell[0] for cell in row) == AP2_BUDGET_DIMENSIONS_V2
                for row in rows)
            and _ap2_count_v2(actual.duration_consumed_ns) and _ap2_count_v2(actual.effective_remaining_time_ns)
            and _ap2_utc_v2(actual.recorded_at_utc) and actual.recorded_at_utc <= context.evaluated_at_utc
            and actual.profile_ref == context.parameter_policy_ref and _ap2_refs_v2(actual.child_reservation_refs),
            ReasonCode.BUDGET_EXCEEDED, "AP2 budget dimensions or owner do not match",
        )
        for grant, used, reserved, available in zip(*rows, strict=True):
            _require_ap2_v2(
                grant[1] == used[1] + reserved[1] + available[1]
                and (grant[0] not in AP2_PHASE_A_ZERO_BUDGET_DIMENSIONS_V2 or grant[1] == 0),
                ReasonCode.BUDGET_EXCEEDED, "AP2 grant must conserve exactly; Phase-A effects stay zero",
            )
        if profile is None and actual.profile_ref == LP08_RESEARCH_CONFORMANCE_PROFILE_REF_V1:
            fixture = lp08_research_conformance_limits_v1(actual.profile_ref)
            _require_ap2_v2(
                dict(actual.granted_units)["local_compute_units"] == fixture["compute_units_reserved"]
                and dict(actual.granted_units)["local_service_calls"] == 0
                and actual.duration_consumed_ns + actual.effective_remaining_time_ns <= fixture["active_local_processing_elapsed_ns"],
                ReasonCode.BUDGET_EXCEEDED, "LP08 conformance budget exceeded",
            )
        else:
            _require_ap2_v2(
                type(profile) is AgentTaskBudgetProfileV2 and profile.profile_id == actual.profile_ref
                and type(profile.automatic_retry_count) is int and profile.automatic_retry_count == 0
                and profile.task_id and _ap2_count_v2(profile.duration_budget_ns) and profile.duration_budget_ns > 0
                and _ap2_utc_v2(profile.deadline_utc) and current_utc < profile.deadline_utc
                and type(profile.grants) is tuple and all(type(grant) is BudgetDimensionGrantV2
                    and _ap2_count_v2(grant.granted_units) and _ap2_text_v2(grant.authority_ref)
                    and grant.unit_ref == "count" for grant in profile.grants)
                and tuple((grant.dimension_id, grant.granted_units) for grant in profile.grants) == actual.granted_units
                and actual.duration_consumed_ns + actual.effective_remaining_time_ns <= profile.duration_budget_ns,
                ReasonCode.BUDGET_EXCEEDED, "AP2 current authorized local-operation profile absent or stale",
            )
    remaining = min(actual.effective_remaining_time_ns, _ap2_duration_until_ns_v2(current_utc, context.valid_until_utc))
    if profile is not None and _ap2_utc_v2(profile.deadline_utc):
        remaining = min(remaining, _ap2_duration_until_ns_v2(current_utc, profile.deadline_utc))
    _require_ap2_v2(
        _ap2_count_v2(evidence.deadline_uncertainty_ns)
        and (evidence.parent_remaining_ns is None or _ap2_count_v2(evidence.parent_remaining_ns)),
        ReasonCode.DEADLINE_EXCEEDED, "AP2 lacks comparable monotonic remaining-time authority",
    )
    if evidence.parent_remaining_ns is not None:
        remaining = min(remaining, evidence.parent_remaining_ns)
    if evidence.parent_cancel_ref is not None:
        remaining = 0
    actual = replace(actual, effective_remaining_time_ns=max(0, remaining - evidence.deadline_uncertainty_ns))

    disposition = AgentPolicyResearchDispositionV2.NOT_APPLICABLE
    reasons = ()
    if evidence.evi_input is not None:
        disposition = AgentPolicyResearchDispositionV2.STOP_RESEARCH
        score = _evaluate_launch_agent_evi_v2(evidence.evi_input)
        if score is None:
            reasons = ("AP2_EVI_UNAVAILABLE",)
        elif score <= 0 or actual.effective_remaining_time_ns <= 0 or evidence.evi_input.remaining_ns <= 0:
            reasons = ("AP2_RESEARCH_VALUE_OR_TIME_EXHAUSTED",)
        elif not any(units for dimension, units in actual.available_units if dimension not in AP2_PHASE_A_ZERO_BUDGET_DIMENSIONS_V2):
            reasons = (ReasonCode.BUDGET_EXCEEDED.value,)
        else:
            disposition = AgentPolicyResearchDispositionV2.CONTINUE_OWNER_RESEARCH_REQUEST
    if evidence.budget is None:
        reasons = (*reasons, "AP2_CURRENT_LOCAL_BUDGET_UNAVAILABLE")
    return AgentBudgetAndTerminationPolicyV1(
        AGENT_POLICY_SCHEMA_V2, _ap2_id_v2("BUDGET", context.context_id, actual.receipt_id,
                                         context.policy_revocation_epoch),
        context, _ap2_diagnostics_v2(reasons), dimensions, () if profile is None else (profile,),
        "LOCAL_MONOTONIC_DURATION", evidence.parent_cancel_ref or absent,
        "MINIMUM_PARENT_TASK_DEADLINE_INPUT_ARTIFACT_EXPIRY_LESS_CLOCK_UNCERTAINTY",
        "MATH-26", (evidence.evi_input.policy_ref or absent) if evidence.evi_input is not None else absent,
        AP2_EVI_COST_CLASSES_V2, "CONSERVATIVE_NET_EVI_LCB_STRICTLY_GREATER_THAN_ZERO",
        disposition, context.policy_revocation_epoch,
    ), actual


def _evaluate_launch_agent_evi_v2(inputs: AgentResearchEVIInputV2) -> Decimal | None:
    from decimal import DecimalException, localcontext
    from .context import decimal_context_v1
    from .errors import NumericDomainError
    from .economic_math import expected_value_of_information_v1
    from .parameter_policy import AP2_EVI_COST_CLASSES_V2

    finite = lambda value: type(value) is Decimal and value.is_finite()
    if (
        type(inputs) is not AgentResearchEVIInputV2 or not _ap2_text_v2(inputs.policy_ref)
        or not _ap2_refs_v2(inputs.action_ids, nonempty=True)
        or type(inputs.current_action_values) is not tuple or len(inputs.action_ids) != len(inputs.current_action_values)
        or not all(finite(value) for value in inputs.current_action_values)
        or not _ap2_count_v2(inputs.remaining_ns)
        or not finite(inputs.uncertainty_reserve) or inputs.uncertainty_reserve < 0
        or not finite(inputs.coherence_tolerance) or inputs.coherence_tolerance < 0
        or type(inputs.acquisition_costs) is not tuple
        or any(type(item) is not tuple or len(item) != 2 or not finite(item[1]) or item[1] < 0
               for item in inputs.acquisition_costs)
        or tuple(item[0] for item in inputs.acquisition_costs) != AP2_EVI_COST_CLASSES_V2
        or type(inputs.scenarios) is not tuple or not inputs.scenarios
        or any(type(case) is not tuple or len(case) != 2 or not finite(case[0]) or not 0 <= case[0] <= 1
               or type(case[1]) is not tuple or len(case[1]) != len(inputs.action_ids)
               or not all(finite(value) for value in case[1]) for case in inputs.scenarios)
    ):
        return None
    try:
        with localcontext(decimal_context_v1()):
            if sum(weight for weight, _ in inputs.scenarios) != 1:
                return None
            for index, prior in enumerate(inputs.current_action_values):
                preposterior = sum(weight * utilities[index] for weight, utilities in inputs.scenarios)
                if abs(preposterior - prior) > inputs.coherence_tolerance:
                    return None
            cost = sum(amount for _, amount in inputs.acquisition_costs)
            net_value = expected_value_of_information_v1(inputs.current_action_values, inputs.scenarios, cost)
            return net_value - inputs.uncertainty_reserve
    except (DecimalException, NumericDomainError):
        return None



def _ap2_current_gates_v2(
    base: AgentCapabilityDecisionV1, context: AgentPolicyContextV2, profile: tuple,
    evidence: AgentPolicyEvidenceViewV2, current: datetime,
    predecessors: tuple[AgentPredecessorEvidenceBindingV1, ...], *,
    preflight_only: bool = False,
    preflight_results: tuple[AgentPolicyHardGateResultV2, ...] = (),
) -> tuple[AgentPolicyHardGateResultV2, ...]:
    _, _, mandatory, conditional = profile
    conditional_map = dict(conditional)
    _require_ap2_v2(_ap2_refs_v2(evidence.material_dependencies), ReasonCode.TASK_SCOPE_MISMATCH,
                    "AP2 material dependency IDs must be exact")
    _require_ap2_v2(set(evidence.material_dependencies) <= set(conditional_map),
                   ReasonCode.TASK_SCOPE_MISMATCH, "AP2 unknown conditional dependency")
    required = frozenset((*mandatory, *(conditional_map[key] for key in evidence.material_dependencies)))
    proofs: dict[str, GateApplicabilityProofV2] = {}
    for proof in () if preflight_only else evidence.inapplicability_proofs:
        _require_ap2_v2(
            type(proof) is GateApplicabilityProofV2 and proof.gate_id in _AP2_GATE_IDS_V2 and proof.gate_id not in proofs,
            ReasonCode.INPUT_SCHEMA_MISMATCH, "invalid or duplicate AP2 applicability proof",
        )
        proofs[proof.gate_id] = proof
    supplied: dict[str, AgentPolicyGateOwnerEvidenceV2] = {}
    for view in evidence.gate_evidence:
        if preflight_only and (type(view) is not AgentPolicyGateOwnerEvidenceV2 or view.gate_id not in _AP2_ADMISSION_GATES_V2):
            continue
        _require_ap2_v2(
            type(view) is AgentPolicyGateOwnerEvidenceV2 and view.gate_id in _AP2_GATE_IDS_V2 and view.gate_id not in supplied,
            ReasonCode.INPUT_SCHEMA_MISMATCH, "invalid or duplicate AP2 gate owner evidence",
        )
        supplied[view.gate_id] = view
    by_gate = {
        gate_id: {binding_id for binding_id, _, gates in _AP2_PREDECESSOR_ROWS_V2 if gate_id in gates}
        for gate_id in _AP2_GATE_IDS_V2
    }
    validated = {binding.binding_id: binding for binding in predecessors if binding.evidence_state == "VALIDATED_NO_EFFECT"}
    result = list(preflight_results)
    rows = _AP2_GATE_ROWS_V2[:4] if preflight_only else _AP2_GATE_ROWS_V2[len(preflight_results):]
    A = AgentPolicyAuthorityDispositionV2
    X = AgentPolicyActionDispositionV2
    R = AgentPolicyResearchDispositionV2
    G = AgentPolicyGateStateV2
    absent = AGENT_POLICY_EXPLICIT_ABSENCE_V2
    for gate_id, name, owner, (action, authority, _optional, _owner_view, research) in rows:
        state, proof_ref, refs, reasons, expires = G.FAIL, absent, (), (f"{gate_id}::{name}",), context.valid_until_utc
        proof = proofs.get(gate_id)
        view = supplied.get(gate_id)
        if _resolve_launch_agent_gate_applicability_v1(
            gate_id, required=required, proof=proof, context=context, current=current,
        ):
            state, proof_ref, refs, expires = G.NOT_APPLICABLE_WITH_PROOF, proof.proof_id, proof.evidence_refs, proof.valid_until_utc
        elif gate_id in _AP2_ADMISSION_GATES_V2:
            if base.eligible and not base.reason_codes and base.runtime_effect_authorized is False:
                state, refs = G.PASS, (base.decision_id,)
            if view is not None:
                if _ap2_gate_evidence_current_v2(view, context, current):
                    state, refs, expires = (G.PASS if view.passed and state is G.PASS else G.FAIL,
                                             view.evidence_refs, view.valid_until_utc)
                else:
                    state, refs = G.FAIL, ()
        elif view is not None:
            if _ap2_gate_evidence_current_v2(view, context, current):
                state, refs, expires = (G.PASS if view.passed else G.FAIL), view.evidence_refs, view.valid_until_utc
        elif by_gate[gate_id] and by_gate[gate_id] <= validated.keys():
            state = G.PASS
            rows = tuple(validated[key] for key in sorted(by_gate[gate_id]))
            refs = tuple(dict.fromkeys(item.producer_receipt_ref for item in rows))
            expires = min(item.valid_until_utc for item in rows)
        if state is not G.FAIL:
            reasons = ()
            action, authority, research = X.NOT_APPLICABLE.value, A.ELIGIBLE_NO_EFFECT.value, R.NOT_APPLICABLE.value
        result.append(AgentPolicyHardGateResultV2(
            gate_id, state, owner, context.context_id, proof_ref, refs, reasons,
            A(authority), X(action), R(research), min(expires, context.valid_until_utc),
        ))
    return tuple(result)


def _compile_typed_disagreement_registry_v1(
    context: AgentPolicyContextV2, evidence: AgentPolicyEvidenceViewV2,
    peer: AgentPolicyPeerEvidenceV2 | None,
) -> TypedDisagreementRegistryV1:
    classes = {row[0]: row[2:] for row in _AP2_DISAGREEMENT_ROWS_V2}
    accepted = frozenset(evidence.accepted_owner_receipt_refs)
    by_id = {}
    corrected = set()
    for row in evidence.disagreements:
        _require_ap2_v2(
            type(row) is TypedDisagreementRecordV2 and row.class_id in classes
            and row.disagreement_id not in by_id and _ap2_text_v2(row.disagreement_id)
            and _ap2_text_v2(row.subject_ref) and row.context_ref == context.context_id
            and row.input_lock_id == context.input_lock_id
            and row.canonical_owner_ref == classes[row.class_id][0]
            and type(row.resolution_state) is DisagreementResolutionStateV2
            and _ap2_utc_v2(row.recorded_at_utc) and row.recorded_at_utc <= context.evaluated_at_utc
            and _ap2_refs_v2(row.evidence_refs, nonempty=True) and set(row.evidence_refs) <= accepted
            and type(row.claims) is tuple and len(row.claims) >= 2,
            ReasonCode.INVALID_CONTRACT, "AP2 disagreement shape, scope or owner mismatch",
        )
        by_claim = set()
        for claim in row.claims:
            _require_ap2_v2(
                type(claim) is TypedDisagreementClaimV2 and claim.claim_id not in by_claim
                and all(_ap2_text_v2(value) for value in (
                    claim.claim_id, claim.principal_id, claim.current_agent_id, claim.duty_ref, claim.claimed_value_ref,
                    claim.unit_ref, claim.basis_ref, claim.evidence_lineage_cluster_ref,
                )) and claim.context_ref == context.context_id and claim.input_lock_id == context.input_lock_id
                and claim.subject_ref == row.subject_ref and _ap2_utc_v2(claim.observed_at_utc)
                and _ap2_utc_v2(claim.available_at_utc)
                and claim.observed_at_utc <= claim.available_at_utc <= row.recorded_at_utc
                and _ap2_refs_v2(claim.evidence_refs, nonempty=True) and set(claim.evidence_refs) <= accepted
                and _ap2_refs_v2(claim.limitation_codes),
                ReasonCode.POINT_IN_TIME_VIOLATION, "AP2 claim does not bind concurrent accepted lineage",
            )
            by_claim.add(claim.claim_id)
        if row.correction_of_ref_or_explicit_absence != AGENT_POLICY_EXPLICIT_ABSENCE_V2:
            prior = by_id.get(row.correction_of_ref_or_explicit_absence)
            _require_ap2_v2(
                prior is not None and prior.disagreement_id not in corrected and prior.subject_ref == row.subject_ref
                and prior.class_id == row.class_id and prior.recorded_at_utc <= row.recorded_at_utc,
                ReasonCode.APPEND_ONLY_VIOLATION, "AP2 correction must reference a prior same-subject claim",
            )
            corrected.add(prior.disagreement_id)
        absent = AGENT_POLICY_EXPLICIT_ABSENCE_V2
        if row.resolution_state is DisagreementResolutionStateV2.RESOLVED_CANONICAL_OWNER:
            _require_ap2_v2(row.canonical_owner_receipt_ref_or_explicit_absence in accepted,
                            ReasonCode.INPUT_OWNER_MISSING, "AP2 canonical disagreement resolution absent")
        elif row.resolution_state is DisagreementResolutionStateV2.RESOLVED_INDEPENDENT_ORACLE:
            clusters = {claim.evidence_lineage_cluster_ref for claim in row.claims}
            oracle = row.independent_oracle_ref_or_explicit_absence
            numerical = row.class_id == "AP2-D05"
            independent = (
                peer is not None and peer.receipt_ref == oracle
                and peer.review_purpose == ("NUMERICAL_RECONSTRUCTION" if numerical else "SOURCE_CORROBORATION")
                and (numerical or len(clusters) > 1)
            )
            _require_ap2_v2(
                oracle != absent and oracle in accepted and independent,
                ReasonCode.ORACLE_NOT_INDEPENDENT, "AP2 independent disagreement resolution absent",
            )
        elif row.resolution_state is DisagreementResolutionStateV2.SUPERSEDED_CORRECTION:
            # Supersession is recorded by a succeeding immutable correction, never asserted by rewriting a row.
            raise AuthorityDeniedError(ReasonCode.APPEND_ONLY_VIOLATION, "AP2 in-place disagreement supersession")
        action, authority, optional, _owner_view, research = classes[row.class_id][1]
        _require_ap2_v2(
            row.action_disposition is AgentPolicyActionDispositionV2(action)
            and row.authority_disposition is AgentPolicyAuthorityDispositionV2(authority)
            and row.optional_lane_disposition is AgentPolicyOptionalLaneDispositionV2(optional)
            and row.research_disposition is AgentPolicyResearchDispositionV2(research),
            ReasonCode.INVALID_CONTRACT, "AP2 dispute must preserve its exact restrictive dispositions",
        )
        by_id[row.disagreement_id] = row
    ordered = tuple(by_id.values())
    resolved = tuple(row.disagreement_id for row in ordered if row.resolution_state in (
        DisagreementResolutionStateV2.RESOLVED_CANONICAL_OWNER, DisagreementResolutionStateV2.RESOLVED_INDEPENDENT_ORACLE,
    ))
    unresolved = tuple(row.disagreement_id for row in ordered if row.disagreement_id not in resolved)
    refs = tuple(ref for row in ordered for ref in row.evidence_refs)
    return TypedDisagreementRegistryV1(
        AGENT_POLICY_SCHEMA_V2, _ap2_id_v2("DISAGREEMENT", context.context_id, context.input_lock_id, tuple(by_id)),
        context, _ap2_diagnostics_v2(refs=refs), tuple(classes), ordered,
        _ap2_id_v2("LINEAGE", context.input_lock_id,
                   tuple((claim.claim_id, claim.evidence_lineage_cluster_ref) for row in ordered for claim in row.claims)),
        unresolved, resolved, tuple(row.disagreement_id for row in ordered
                                    if row.correction_of_ref_or_explicit_absence != AGENT_POLICY_EXPLICIT_ABSENCE_V2),
        context.policy_revocation_epoch,
    )


def _restrict_ap2_enum_v2(enum, values: Iterable) -> StrEnum:
    order = {value: ordinal for ordinal, value in enumerate(enum)}
    return max(values, key=order.__getitem__)


def _reduce_launch_agent_dispositions_v1(
    gates: tuple[AgentPolicyHardGateResultV2, ...], disagreements: TypedDisagreementRegistryV1,
    evidence: AgentPolicyEvidenceViewV2, budgets: AgentBudgetAndTerminationPolicyV1,
    peer_missing: bool,
) -> tuple[
    AgentPolicyAuthorityDispositionV2, AgentPolicyActionDispositionV2, AgentPolicyOptionalLaneDispositionV2,
    AgentPolicyResearchDispositionV2, AgentPolicyOwnerViewDispositionV2, tuple[str, ...],
]:
    A, X = AgentPolicyAuthorityDispositionV2, AgentPolicyActionDispositionV2
    O, R, V = AgentPolicyOptionalLaneDispositionV2, AgentPolicyResearchDispositionV2, AgentPolicyOwnerViewDispositionV2
    failed = tuple(gate for gate in gates if gate.state is AgentPolicyGateStateV2.FAIL)
    unresolved = tuple(row for row in disagreements.records if row.disagreement_id in disagreements.unresolved_record_ids)
    selected = (*failed, *unresolved)
    authority = _restrict_ap2_enum_v2(A, (
        A.OWNER_ESCALATION_REQUIRED if peer_missing else A.ELIGIBLE_NO_EFFECT,
        *(item.authority_disposition for item in selected),
    ))
    candidate_blocked = bool(evidence.blocking_reason_codes or peer_missing or evidence.parent_cancel_ref)
    action = _restrict_ap2_enum_v2(X, (
        X.UNAVAILABLE if candidate_blocked else X.CONTINUE_NO_EFFECT, *(item.action_disposition for item in selected),
    ))
    quantum = O.NOT_REQUESTED
    if evidence.quantum_requested:
        quantum = O.ADMITTED_EVIDENCE_ONLY if evidence.optional_quantum_ref in evidence.accepted_owner_receipt_refs else O.CLASSICAL_ONLY
    if any(row.optional_lane_disposition is O.CLASSICAL_ONLY for row in unresolved):
        quantum = O.CLASSICAL_ONLY
    research = _restrict_ap2_enum_v2(R, (
        budgets.research_disposition,
        R.STOP_RESEARCH if candidate_blocked or failed else R.NOT_APPLICABLE,
        *(item.research_disposition for item in selected),
    ))
    owner_view = V.AVAILABLE if evidence.owner_view_available else V.UNAVAILABLE
    if any(gate.gate_id == "AP2-G03" for gate in failed) or any(
        row.authority_disposition is A.QUARANTINED for row in unresolved
    ):
        owner_view = V.UNAVAILABLE
    controls = set(evidence.restrictive_controls)
    if any(item.action_disposition is X.SAFE_HOLD for item in selected):
        controls.update(("KEEP_RESERVATIONS", "KEEP_OBLIGATIONS", "NO_NEW_EXPOSURE"))
    if any(item.action_disposition is X.SUBMIT_DISABLED for item in selected):
        controls.add("SUBMIT_DISABLED")
    return authority, action, quantum, research, owner_view, tuple(sorted(controls))


_AP2_TRACE_PARENT_V2 = re.compile(r"([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})(.*)")
_AP2_TRACE_STATE_KEY_V2 = re.compile(r"(?:[a-z][a-z0-9_*/-]{0,255}|[a-z0-9][a-z0-9_*/-]{0,240}@[a-z][a-z0-9_*/-]{0,13})")


def _project_launch_trace_context_v1(
    invocation_id: str, traceparent: str | None, tracestate: str | None, participates: bool,
) -> TraceContextReceiptV2:
    absent = AGENT_POLICY_EXPLICIT_ABSENCE_V2
    match = _AP2_TRACE_PARENT_V2.fullmatch(traceparent) if type(traceparent) is str and len(traceparent) <= 512 else None
    output_state = absent
    if (
        match is None or match[1] == "ff" or match[2] == "0" * 32 or match[3] == "0" * 16
        or match[1] == "00" and match[5] or match[5] and not match[5].startswith("-")
    ):
        trace_id, parent_id = token_hex(16), token_hex(8)
        return TraceContextReceiptV2(
            _ap2_id_v2("TRACE", invocation_id, trace_id), "INVALID_DISCARDED_NEW_ROOT",
            absent, absent, f"00-{trace_id}-{parent_id}-00", absent, True, False,
        )
    if type(tracestate) is str and len(tracestate) <= 512:
        members = [item.strip(" \t").split("=", 1) for item in tracestate.split(",")]
        if (
            len(members) <= 32 and all(len(pair) == 2 and _AP2_TRACE_STATE_KEY_V2.fullmatch(pair[0])
               and 1 <= len(pair[1]) <= 256 and not pair[1].endswith(" ")
               and all(32 <= ord(char) <= 126 and char not in ",=" for char in pair[1]) for pair in members)
            and len(set(pair[0] for pair in members)) == len(members)
        ):
            output_state = tracestate
    output = traceparent
    if participates:
        new_parent = token_hex(8)
        while new_parent == match[3] or new_parent == "0" * 16:
            new_parent = token_hex(8)
        output = f"00-{match[2]}-{new_parent}-{match[4]}"
    return TraceContextReceiptV2(
        _ap2_id_v2("TRACE", invocation_id, output), "PARTICIPATED_CHILD" if participates else "FORWARDED",
        traceparent, output_state, output, output_state, True, False,
    )


def _reduce_launch_agent_policy_v1(
    graph: LaunchAgentTaskDAGV1, gates: tuple[AgentPolicyHardGateResultV2, ...],
    base: AgentCapabilityDecisionV1, invocation: AgentInvocationBindingV1, evidence: AgentPolicyEvidenceViewV2,
    peer: AgentPolicyPeerEvidenceV2 | None, owner_view: AgentPolicyOwnerViewDispositionV2, record_eligible: bool,
) -> tuple[AgentTaskInstanceReceiptV2, ...]:
    G, T = AgentPolicyGateStateV2, AgentPolicyTaskStateV2
    fail = {gate.gate_id: gate for gate in gates if gate.state is G.FAIL}
    templates = {template.task_id: template for template in graph.task_templates}
    instances: dict[str, AgentTaskInstanceReceiptV2] = {}
    for task_id in graph.topological_order:
        task = templates[task_id]
        incoming = tuple(edge for edge in graph.edges if edge.consumer_task_id == task_id)
        predecessors = tuple(instances[edge.producer_task_id] for edge in incoming if (
            edge.edge_kind not in (AgentPolicyEdgeKindV2.OPTIONAL_EVIDENCE_NO_BLOCK, AgentPolicyEdgeKindV2.PROJECTION_ONLY)
            or instances[edge.producer_task_id].state is T.TERMINAL_PASS
        ))
        reasons = tuple(reason for gate_id in task.hard_gate_ids if gate_id in fail for reason in fail[gate_id].reason_codes)
        principal = base.principal_id if task_id == "AP2-T01" else None
        current_agent = base.current_agent_id if task_id == "AP2-T01" else None
        duty = None
        result = T.TERMINAL_PASS
        if any(
            edge.edge_kind is AgentPolicyEdgeKindV2.REQUIRED_PASS_BARRIER
            and instances[edge.producer_task_id].state is not T.TERMINAL_PASS for edge in incoming
        ):
            result, reasons = T.BLOCKED_BY_PREDECESSOR, ("BLOCKED_BY_PREDECESSOR",)
        elif evidence.parent_cancel_ref is not None and task_id != "AP2-T01":
            result, reasons = T.TERMINAL_CANCELED_OR_REVOKED, ("AP2_PARENT_CANCELED",)
        elif reasons or task_id == "AP2-T11" and not record_eligible:
            result = T.TERMINAL_RESTRICTIVE
        elif task_id == "AP2-T06" and evidence.optional_quantum_ref not in evidence.accepted_owner_receipt_refs:
            result = T.TERMINAL_OPTIONAL_ABSENT
        elif task_id == "AP2-T07":
            if peer is not None:
                principal, duty = peer.reviewer_principal_id, peer.reviewer_duty_ref
            elif evidence.require_independent_review:
                result, reasons = T.TERMINAL_RESTRICTIVE, (ReasonCode.PEER_CHALLENGE_REQUIRED.value,)
        elif task_id == "AP2-T10" and (not predecessors or owner_view is AgentPolicyOwnerViewDispositionV2.UNAVAILABLE):
            result, reasons = T.TERMINAL_RESTRICTIVE, ("AP2_OWNER_VIEW_UNAVAILABLE",)
        refs = tuple(dict.fromkeys(ref for gate in gates if gate.gate_id in task.hard_gate_ids for ref in gate.evidence_refs))
        if result is T.BLOCKED_BY_PREDECESSOR:
            refs = ()
        elif task_id == "AP2-T07" and peer is not None:
            refs = (*refs, peer.receipt_ref)
        instances[task_id] = AgentTaskInstanceReceiptV2(
            _ap2_id_v2("TASK", invocation.invocation_id, task_id), invocation.invocation_id, task_id,
            principal, current_agent, None, duty, base.decision_id if task_id == "AP2-T01" else None,
            invocation.invocation_id if task_id == "AP2-T01" else None, result, graph.context.context_id,
            tuple(item.instance_id for item in predecessors), (), reasons, refs, None, None, graph.context.evaluated_at_utc,
        )
    return tuple(instances.values())


def _compose_agent_policy_evaluation_v1(
    base_decision: AgentCapabilityDecisionV1, *,
    context: AgentPolicyContextV2,
    evidence: AgentPolicyEvidenceViewV2,
    current_owner_state: Callable[[], tuple[datetime, int]],
) -> AgentPolicyEvaluationBundleV2:
    """Reduce one admitted operation's local evidence inside the receiving owner's fence."""
    current, profile = _preflight_launch_agent_policy_v1(base_decision, context, current_owner_state)
    if not base_decision.eligible:
        # A known valid denied context gets terminal roots only from already pinned admission.
        evidence = AgentPolicyEvidenceViewV2(blocking_reason_codes=tuple(reason.value for reason in base_decision.reason_codes))
    _require_ap2_v2(
        type(evidence) is AgentPolicyEvidenceViewV2
        and all(type(value) is tuple for value in (
            evidence.gate_evidence, evidence.inapplicability_proofs, evidence.predecessors, evidence.disagreements,
        ))
        and all(_ap2_refs_v2(refs) for refs in (
            evidence.accepted_owner_receipt_refs, evidence.admissible_alternative_refs,
            evidence.blocking_reason_codes, evidence.restrictive_controls,
        ))
        and all(type(flag) is bool for flag in (
            evidence.require_independent_review, evidence.quantum_requested,
            evidence.owner_view_available, evidence.trace_participates,
        ))
        and all(ref is None or _ap2_text_v2(ref) for ref in (
            evidence.economic_decision_ref, evidence.record_integrity_ref, evidence.no_trade_alternative_ref,
            evidence.optional_quantum_ref, evidence.parent_cancel_ref,
        )),
        ReasonCode.INPUT_SCHEMA_MISMATCH, "invalid AP2 private owner evidence view",
    )
    preflight = _ap2_current_gates_v2(base_decision, context, profile, evidence, current, (), preflight_only=True)
    admission_ok = all(gate.state is AgentPolicyGateStateV2.PASS for gate in preflight)
    if admission_ok:
        bindings = _bind_agent_predecessor_evidence_v2(evidence.predecessors, context, current)
    else:
        # Do not consume any domain evidence after a failed admitted hard preflight.
        evidence = AgentPolicyEvidenceViewV2(blocking_reason_codes=evidence.blocking_reason_codes)
        bindings = ()
    gates = _ap2_current_gates_v2(
        base_decision, context, profile, evidence, current, bindings, preflight_results=preflight,
    )
    peer = _select_launch_agent_principal_v1(
        () if evidence.independent_peer is None else (evidence.independent_peer,), context, current,
    )
    peer_missing = evidence.require_independent_review and peer is None
    disputes = _compile_typed_disagreement_registry_v1(context, evidence, peer)
    budgets, budget_receipt = _evaluate_launch_agent_budget_v1(context, evidence, current)
    A, X, Q, R, V, controls = _reduce_launch_agent_dispositions_v1(gates, disputes, evidence, budgets, peer_missing)
    absent = AGENT_POLICY_EXPLICIT_ABSENCE_V2
    economic = evidence.economic_decision_ref
    if economic not in evidence.accepted_owner_receipt_refs:
        economic = absent
    eligible = (
        profile[1] == "RECORD" and admission_ok and base_decision.eligible
        and not evidence.blocking_reason_codes and evidence.parent_cancel_ref is None and not peer_missing
        and A is AgentPolicyAuthorityDispositionV2.ELIGIBLE_NO_EFFECT
        and evidence.record_integrity_ref in evidence.accepted_owner_receipt_refs
        and budget_receipt.profile_ref != absent and budget_receipt.effective_remaining_time_ns > 0
    )
    reasons = _ap2_diagnostics_v2((
        *(reason.value for reason in base_decision.reason_codes), *evidence.blocking_reason_codes,
        *(reason for gate in gates for reason in gate.reason_codes),
        *((ReasonCode.PEER_CHALLENGE_REQUIRED.value,) if peer_missing else ()),
        *budgets.diagnostics.ordered_reason_codes,
    ), (
        *(ref for gate in gates for ref in gate.evidence_refs),
        *((peer.receipt_ref,) if peer is not None else ()),
    ), (*base_decision.limitation_codes, "NO_RUNTIME_EFFECTS"))
    invocation_id = _ap2_id_v2("INVOCATION", base_decision.decision_id, context.context_id,
                                context.input_lock_id, context.policy_revocation_epoch)
    invocation = AgentInvocationBindingV1(
        invocation_id, base_decision.decision_id, base_decision.principal_id,
        "QKUComputationControlPlaneV1", base_decision.operation_id, base_decision.scope_refs,
        base_decision.agent_orch_receipt_ref, "IN_PROCESS_ADMITTED_CONTEXT", context.policy_revocation_epoch, absent,
    )
    graph = _compile_launch_agent_task_dag_v1(context, reasons)
    task_instances = _reduce_launch_agent_policy_v1(graph, gates, base_decision, invocation, evidence, peer, V, eligible)
    fusion = DecisionFusionPolicyBindingV1(
        AGENT_POLICY_SCHEMA_V2, _ap2_id_v2("FUSION", invocation_id, reasons.ordered_reason_codes, economic),
        context, reasons, base_decision.decision_id, gates, economic,
        evidence.no_trade_alternative_ref or absent, evidence.admissible_alternative_refs,
        disputes.registry_id, evidence.optional_quantum_ref if Q is AgentPolicyOptionalLaneDispositionV2.ADMITTED_EVIDENCE_ONLY else absent,
        A, X, Q, R, controls, reasons.ordered_reason_codes, reasons.evidence_refs, context.policy_revocation_epoch,
    )
    trace = _project_launch_trace_context_v1(invocation_id, evidence.traceparent, evidence.tracestate, evidence.trace_participates)
    capability = AgentCapabilityReceiptV1(
        AGENT_POLICY_SCHEMA_V2, _ap2_id_v2("CAPABILITY", invocation_id, fusion.binding_id),
        base_decision, invocation, context, reasons, task_instances[-1], absent, budget_receipt, gates,
        tuple(row.disagreement_id for row in disputes.records), economic, A, X, Q, R, V, controls,
        reasons.ordered_reason_codes, reasons.evidence_refs, reasons.limitation_codes,
        base_decision.idempotency_key, trace, context.policy_revocation_epoch, context.no_effect_profile_ref,
    )
    projections = graph, fusion, disputes, budgets, capability
    output = AgentPolicyEvaluationBundleV2(
        _ap2_id_v2("EVALUATION", invocation_id, tuple((graph.dag_id, fusion.binding_id, disputes.registry_id,
                                                      budgets.policy_id, capability.receipt_id))),
        context, *projections, AP2_PUBLIC_ROOT_NAMES_V2, bindings, task_instances=task_instances, record_eligible=eligible,
    )
    published, _ = _preflight_launch_agent_policy_v1(base_decision, context, current_owner_state)
    admitted_binding_ids = {binding.binding_id for binding in bindings if binding.evidence_state == "VALIDATED_NO_EFFECT"}
    predecessor_deadlines = tuple(
        expiry for item in evidence.predecessors if item.binding.binding_id in admitted_binding_ids
        for expiry in (item.binding.valid_until_utc, item.pin.valid_until_utc,
                       *(validation.valid_until_utc for validation in item.validations))
    )
    _require_ap2_v2(
        current <= published < min(context.valid_until_utc, *(gate.valid_until_utc for gate in gates), *predecessor_deadlines)
        and (peer is None or published < peer.valid_until_utc),
        ReasonCode.TASK_ENVELOPE_STALE, "AP2 retained evidence expired before publication",
    )
    return output


@dataclass(frozen=True, slots=True)
class AgentPolicyEconomicUseV2:
    """Reference-only comparison custody. Missing cash never becomes zero cash."""

    state: Literal["EXACT_LP06_OWNER_COMPARISON", "EXACT_LP06_OWNER_NO_TRADE_BASELINE", "UNAVAILABLE_EXACT_LP06_CONTEXT"]
    context_ref: str
    input_lock_ref: str
    economic_decision_ref: str | None
    no_trade_alternative_ref: str | None
    source_receipt_refs: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    blocker_ref: str | None
    restrictive_controls: tuple[str, ...]

    def to_portable_v1(self) -> dict[str, object]:
        return {
            "state": self.state, "context_ref": self.context_ref, "input_lock_ref": self.input_lock_ref,
            "economic_decision_ref": self.economic_decision_ref, "no_trade_alternative_ref": self.no_trade_alternative_ref,
            "source_receipt_refs": self.source_receipt_refs, "evidence_refs": self.evidence_refs,
            "blocker_ref": self.blocker_ref, "restrictive_controls": self.restrictive_controls,
        }


def _project_lp08_economic_use_v1(
    context: AgentPolicyContextV2, *, original_read=None, comparison=None, source_refs: tuple[str, ...] = (),
    blocker_ref: str | None = None, matched_baseline=None,
) -> AgentPolicyEconomicUseV2:
    from .input_resolver import _PortfolioEconomicsOwnerReadV1
    from .models import NoTradeComparisonV1, STAGE1_PORTFOLIO_ECONOMICS_BASIS_V1
    from .portfolio_economics import NetCashLCBAndNoTradePackV1

    controls = ("KEEP_RESERVATIONS", "KEEP_OBLIGATIONS", "NO_NEW_EXPOSURE")
    _require_ap2_v2(type(context) is AgentPolicyContextV2 and _ap2_refs_v2(source_refs),
                    ReasonCode.INPUT_SCOPE_MISMATCH, "unbound LP06 economic-use projection")
    if matched_baseline is not None:
        from .portfolio_economics import ComparisonBasisV1, PortfolioDecisionStateV1, _LP06ResearchNoTradeReadV1

        _require_ap2_v2(type(matched_baseline) is _LP06ResearchNoTradeReadV1 and original_read is None and comparison is None,
                        ReasonCode.INPUT_OWNER_MISMATCH, "LP08 baseline requires only the scoped original owner read")
        pack = matched_baseline.kernel.comparison
        _require_ap2_v2(pack.state is PortfolioDecisionStateV1.NO_TRADE_ONLY_INCUMBENT_FEASIBLE
                        and pack.comparison_basis is ComparisonBasisV1.UNAVAILABLE and not pack.comparisons
                        and len(pack.baseline_choice) == 1 and pack.selected_choice == pack.baseline_choice
                        and matched_baseline.kernel.context.context_id == context.context_id,
                        ReasonCode.INPUT_SCOPE_MISMATCH, "LP08 original no-command baseline differs")
        matched_baseline.original_current_check()
        return AgentPolicyEconomicUseV2(
            "EXACT_LP06_OWNER_NO_TRADE_BASELINE", context.context_id, context.input_lock_id,
            matched_baseline.receipt_ref, pack.baseline_choice[0], (matched_baseline.receipt_ref,),
            tuple(dict.fromkeys((*source_refs, *matched_baseline.evidence_refs))),
            "LP06::PAIRWISE_COMPARISON_UNAVAILABLE", controls,
        )
    owned = (
        type(original_read) is _PortfolioEconomicsOwnerReadV1
        and original_read.input_lock_id == context.input_lock_id
        and _ap2_refs_v2(original_read.receipt_refs) and _ap2_refs_v2(original_read.evidence_refs)
    )
    refs = original_read.receipt_refs if owned else ()
    evidence_refs = tuple(dict.fromkeys((*source_refs, *(original_read.evidence_refs if owned else ()))))
    if owned and type(comparison) is NoTradeComparisonV1 and comparison.comparison_basis == STAGE1_PORTFOLIO_ECONOMICS_BASIS_V1:
        pack = comparison.economic_comparison
        if (
            type(pack) is NetCashLCBAndNoTradePackV1 and original_read.projection is not None
            and pack.context.input_lock_id == context.input_lock_id
            and context.input_lock_id in comparison.evidence_refs
            and set(pack.context.source_refs) <= set(comparison.evidence_refs)
        ):
            return AgentPolicyEconomicUseV2(
                "EXACT_LP06_OWNER_COMPARISON", context.context_id, context.input_lock_id,
                comparison.result_id, pack.baseline_choice[0] if len(pack.baseline_choice) == 1 else None,
                refs, evidence_refs, None, controls,
            )
    return AgentPolicyEconomicUseV2(
        "UNAVAILABLE_EXACT_LP06_CONTEXT", context.context_id, context.input_lock_id, None, None, refs, evidence_refs,
        blocker_ref or (original_read.blocker_ref if owned else None) or "LP06::ORIGINAL_OWNER_READ_UNAVAILABLE",
        controls,
    )


@dataclass(frozen=True, slots=True)
class SelectedVenuePolicyOwnerV2:
    """Installed by the original venue source owner, never by a request."""

    root: object
    read_original_owner: Callable[[], object]

    def __post_init__(self) -> None:
        from .source_policy import SelectedVenueRealityBindingV1

        _require_ap2_v2(type(self.root) is SelectedVenueRealityBindingV1 and callable(self.read_original_owner),
                        ReasonCode.INPUT_OWNER_MISMATCH, "selected venue policy requires its original owner reader")

    def require_original_readback_v2(self) -> None:
        current = self.read_original_owner()
        _require_ap2_v2(
            type(current) is type(self.root) and current == self.root
            and type(current.generation) is int and current.no_order_authority is True,
            ReasonCode.TASK_ENVELOPE_STALE, "AP2 selected venue authority changed before release or readback",
        )

    def read_policy_predecessor_v2(
        self, context: AgentPolicyContextV2, *, instrument_ref: str,
    ) -> AgentPolicyPredecessorViewsV2:
        return _project_selected_venue_predecessor_v2(
            context=context, root=self.root, read_original_owner=self.read_original_owner,
            observed_at_utc=context.evaluated_at_utc, instrument_ref=instrument_ref,
        )


def _project_selected_venue_predecessor_v2(
    *, context: AgentPolicyContextV2, root, read_original_owner, observed_at_utc: datetime, instrument_ref: str,
) -> AgentPolicyPredecessorViewsV2:
    """Independently read the same typed original venue semantics through its source owner."""
    from datetime import timedelta
    from .source_policy import SelectedVenueRealityBindingV1

    actual = read_original_owner()
    _require_ap2_v2(
        type(root) is SelectedVenueRealityBindingV1 and type(actual) is SelectedVenueRealityBindingV1
        and root is not actual and root == actual
        and root.no_order_authority is True and actual.no_order_authority is True
        and type(root.generation) is int and type(actual.generation) is int
        and root.profile_id.value == context.venue_scope_ref
        and root.profile_id.value in context.selected_profile_ids
        and _ap2_text_v2(instrument_ref) and instrument_ref in root.instrument_scope
        and root.source_epoch_id in context.source_epoch_refs
        and _ap2_utc_v2(observed_at_utc),
        ReasonCode.INPUT_OWNER_MISMATCH, "original selected venue root, scope or input version changed",
    )
    zero = datetime(1970, 1, 1, tzinfo=timezone.utc)
    known = zero + timedelta(microseconds=(max(root.known_at_ns, root.effective_from_ns) + 999) // 1000)
    expires = min(context.valid_until_utc, zero + timedelta(microseconds=root.expires_at_ns // 1000))
    _require_ap2_v2(
        known <= context.evaluated_at_utc <= observed_at_utc < expires,
        ReasonCode.POINT_IN_TIME_VIOLATION, "selected venue original is future, expired or withdrawn",
    )
    owner = "SelectedVenueSemanticsOwnerV1"
    binding_id = "AP2-PRED-006"
    receipt_ref = _ap2_id_v2("VENUE_SOURCE_READ", actual.binding_id, actual.native_version, actual.source_refs,
                              instrument_ref, context.context_id, context.input_lock_id, context.policy_revocation_epoch)
    validation_ref = _ap2_id_v2("VENUE_SOURCE_VALIDATED", receipt_ref, actual.instrument_scope, known, expires)
    def project(view: SelectedVenueRealityBindingV1) -> AgentPredecessorEvidenceBindingV1:
        return AgentPredecessorEvidenceBindingV1(
            binding_id, "SelectedVenueRealityBindingV1", owner, view.binding_id, view.binding_id, receipt_ref,
            view.native_version, context.context_id, context.input_lock_id, context.selected_profile_ids,
            context.source_epoch_refs, context.snapshot_version_refs, context.parameter_policy_ref, known, expires,
            context.policy_revocation_epoch, "VALIDATED_NO_EFFECT", (validation_ref,),
        )

    root_view = project(root)
    receipt_view = project(actual)
    verification = AgentPolicyPredecessorValidationV2(
        validation_ref, owner, "READ_ORIGINAL_ACCEPTED_SOURCE_AND_EXACT_NATIVE_ROOT_V1",
        observed_at_utc, expires, True, project(actual),
    )
    pin = AgentPolicyPredecessorPinV2(
        binding_id, owner, actual.native_version, receipt_ref, context.policy_revocation_epoch, expires,
    )
    return AgentPolicyPredecessorViewsV2(project(root), root_view, receipt_view, (verification,), pin)
