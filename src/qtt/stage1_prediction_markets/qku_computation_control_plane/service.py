"""The one centralized QKUComputationControlPlaneV1 service extension."""

from __future__ import annotations

from contextvars import ContextVar

from dataclasses import dataclass, fields, is_dataclass, replace
from functools import wraps
from types import MappingProxyType
from typing import Mapping

from .contextual_computability import (
    FrozenContextualComputabilityResolverV1,
)
from .errors import (
    AuthorityDeniedError,
    ComputationControlPlaneError,
    ContractValidationError,
    InputAuthorityError,
    NoTradeReoptimizationRouteError,
    OwnerAdapterError,
    ParameterPolicyError,
    ReasonCode,
    StackResolutionError,
)
from .agent_policy import (
    AgentCapabilityDecisionStateV1,
    AgentCapabilityDecisionV1,
    POLICY_VERSION,
    SelectedVenuePolicyOwnerV2,
    _AP2_OPERATION_PROFILES_V2,
)
from .fallback import (
    EXPECTED_PUBLIC_OPERATION_ERRORS,
    PublicFallbackBoundaryV1,
)
from .implementation_registry import (
    CURRENT_IMPLEMENTATION_REGISTRY,
    IMPLEMENTATION_REGISTRY,
    invoke_current_formula,
    invoke_formula_v34,
)
from .latency_policy import (
    ResourceUsageV1,
    build_latency_measurement,
    evaluate_latency_profile,
    local_duration_now_ns,
    validate_resource_bounds,
)
from .mode_snapshot_policy import (
    MODE_SNAPSHOT_CANDIDATE_KIND,
    ModeSnapshotCandidateInputsV1,
    ModeSnapshotPreconstructionGateV1,
    evaluate_mode_snapshot_candidate,
    evaluate_mode_snapshot_preconstruction_gate,
    finalize_mode_snapshot_latency_block,
)
from .identity_adapter import RP5CIdentityAdapterV1
from .persistence import LP08ResearchStoreV1, PersistenceAdapterV1, PersistenceAvailabilityV1
from .receipts import materialize_mode_snapshot_control_receipts
from .protocols import (
    AgentCapabilityAdmissionProtocolV1,
    ComputationEvidenceServiceProtocolV1,
    ModeSnapshotCandidateInputProtocolV1,
    ModeSnapshotOwnerProjectionProtocolV1,
    PreloadedOwnerProjectionBundleV1,
    ReplayPaperCohortCompilerProtocolV1,
)
from .input_resolver import (
    CanonicalOwnerPacketRegistryV1,
    CurrentModeSnapshotInputResolverV1,
    FormulaInputResolverV1,
    _PUBLIC_RESPONSE_DEPENDENCIES_V1,
    _admit_public_packet_custody_v1,
    _read_portfolio_economics_sources_v1,
)
from .source_policy import _public_response_fence_v1
from .model_risk import require_selected_probability_capability_v2
from .models import (
    BinaryFairValueResultV2,
    BuildEvidenceBundleRequestV1,
    BuildEvidenceBundleResponseV1,
    CandidateProposalV1,
    CompareWithNoTradeRequestV1,
    CompareWithNoTradeResponseV1,
    CompileReplayPaperCohortRequestV1,
    CompileReplayPaperCohortResponseV1,
    ComponentResultV1,
    ComputeComponentRequestV1,
    ComputeComponentResponseV1,
    ComputeStackRequestV1,
    ComputeStackResponseV1,
    ComputeTerminalProbabilityStackRequestV2,
    ComputabilityBlockerCodeV1,
    ComputabilityClassV1,
    ComputationExecutionContextV1,
    EvaluateTradePlanRequestV1,
    EvaluateTradePlanResponseV1,
    EvidenceBundleResultV1,
    ExplainResolutionRequestV1,
    ExplainResolutionResponseV1,
    FrozenFormulaOutputV1,
    GetSnapshotViewRequestV1,
    GetSnapshotViewResponseV1,
    IdentityResolutionV1,
    InputResolutionV1,
    ImplementationVersionPinV1,
    MaterializationWorkOrderV1,
    LatencyBudgetProfileV1,
    LatencyMeasurementLabelsV1,
    LatencyMeasurementV1,
    ModeSnapshotCandidateProposalResultV1,
    NoTradeComparisonV1,
    NO_EFFECTS_V1,
    OperationBlockerCodeV1,
    OperationRequestEnvelopeV1,
    OperationStatusV1,
    ProbabilityModelAbstentionV2,
    RequestMaterializationWorkOrderRequestV1,
    RequestMaterializationWorkOrderResponseV1,
    RegisterReplayPaperResultRequestV1,
    RegisterReplayPaperResultResponseV1,
    ReplayPaperCohortCompilationV1,
    ReplayPaperResultRegistrationV1,
    ResourceBoundsProfileV1,
    ResolveApplicableStackRequestV1,
    ResolveApplicableStackResponseV1,
    ResolveContextualComputabilityRequestV1,
    ResolveContextualComputabilityResponseV1,
    ResolveIdentityRequestV1,
    ResolveIdentityResponseV1,
    ResolveRequiredInputsRequestV1,
    ResolveRequiredInputsResponseV1,
    ResolutionExplanationV1,
    SnapshotViewV1,
    StackResolutionV1,
    StackResultV1,
    TerminalProbabilityStackResultV2,
    ST12FEvidenceReferenceV1,
    ST12FEvidenceStateV1,
    STAGE1_PORTFOLIO_ECONOMICS_BASIS_V1,
    SubmitCandidateProposalRequestV1,
    SubmitCandidateProposalResponseV1,
    TradePlanEvaluationV1,
    TypedValueRecordV1,
)
from .specification import (
    CURRENT_FORMULA_REQUIREMENTS,
    CURRENT_NAMED_OUTPUT_CONTRACTS,
    FROZEN_FORMULA_REQUIREMENTS,
    FROZEN_NAMED_OUTPUT_CONTRACTS,
)
from .stack_resolver import (
    ApplicableStackResolverV1,
    REGISTERED_FORMULA_STACKS,
)


_PUBLIC_RESULT_DEPENDENCIES_V1: dict[str, dict[object, tuple]] = {}
_PUBLIC_OPERATION_ADMITTED_V1: ContextVar[object] = ContextVar("public_operation_admitted_v1", default=None)
_PUBLIC_AP2_READBACK_V1: ContextVar[tuple | None] = ContextVar("public_ap2_readback_v1", default=None)
_PUBLIC_AP2_COMPUTE_BLOCKED_V1: ContextVar[bool] = ContextVar("public_ap2_compute_blocked_v1", default=False)
_PUBLIC_MATCHED_COMPUTE_V1: ContextVar[tuple | None] = ContextVar("public_matched_compute_v1", default=None)


def _public_receipt_references_v1(value):
    """Inspect bounded typed results before acquiring a publication fence."""
    refs = set()
    pending = [value]
    visited = 0
    while pending:
        item = pending.pop()
        visited += 1
        if visited > 4096:
            raise ContractValidationError(ReasonCode.INVALID_CONTRACT, "public result projection exceeds its bound")
        if is_dataclass(item) and not isinstance(item, type):
            for field in fields(item):
                child = getattr(item, field.name)
                if "receipt" in field.name and (field.name.endswith("_id") or "ref" in field.name):
                    if type(child) is str:
                        refs.add(child)
                    elif type(child) is tuple:
                        refs.update(ref for ref in child if type(ref) is str)
                if is_dataclass(child) or type(child) is tuple:
                    pending.append(child)
        elif type(item) is tuple:
            pending.extend(child for child in item if is_dataclass(child) or type(child) is tuple)
    return tuple(sorted(refs))


def _require_public_ap2_projection_current_v1(policy, current_owner_state):
    current, epoch = current_owner_state()
    deadlines = (
        policy.context.valid_until_utc,
        *(gate.valid_until_utc for gate in policy.fusion.gate_results),
        *(binding.valid_until_utc for binding in policy.predecessor_evidence_bindings
          if binding.evidence_state == "VALIDATED_NO_EFFECT"),
    )
    if type(epoch) is not int or epoch != policy.context.policy_revocation_epoch or current >= min(deadlines):
        raise AuthorityDeniedError(ReasonCode.TASK_ENVELOPE_STALE, "AP2 response projection is no longer current")


def _read_public_agent_policy_evaluation_v1(response):
    """Read the current caller's sole matching operation result and its AP2 projection."""
    retained = _PUBLIC_AP2_READBACK_V1.get()
    if retained is None or retained[0] is not response:
        return None
    _, policy, economics, current_owner_state = retained
    _require_public_ap2_projection_current_v1(policy, current_owner_state)
    return policy, economics


def _observe_public_agent_policy_clock_v1():
    from datetime import UTC, datetime

    return datetime.now(UTC)


def _capture_public_agent_policy_v1(service, request, decision):
    from datetime import datetime
    from .agent_policy import AgentCapabilityResolverV1, AgentPolicyContextV2, NO_EFFECT_PROFILE_REF
    from .stage1_launch_graph import STAGE1_SELECTED_PROFILE_IDS_V2

    resolver = service.agent_capability_resolver
    if type(resolver) is not AgentCapabilityResolverV1 or not isinstance(request, OperationRequestEnvelopeV1):
        return None
    if type(request) is SubmitCandidateProposalRequestV1 and request.candidate_kind in (
        "LP08_OWNER_THESIS", "LP08_RESEARCH_SCAN",
    ):
        # Existing research owner accepts the typed terminal within its stronger source fence.
        return None
    snapshot = resolver.policy_store.snapshot
    bundle = resolver._bundles[request.capability_bundle_id]
    envelope = bundle.task_envelope
    moment = _observe_public_agent_policy_clock_v1()

    def current_owner_state():
        # Ordinary QKU owns one immutable resolver snapshot, not a numbered
        # source epoch. Zero is local to that exact snapshot and bundle pair.
        if resolver.policy_store.snapshot is not snapshot or resolver._bundles.get(bundle.bundle_id) is not bundle:
            raise AuthorityDeniedError(ReasonCode.TASK_ENVELOPE_STALE, "AP2 incumbent snapshot or capability bundle changed")
        return _observe_public_agent_policy_clock_v1(), 0

    # The base owner already admits these bounded read-only contexts under its
    # explicitly declared narrow nonmaterial safety exception.
    if bundle.boundary_state.safety_state_non_material:
        deadline = datetime.fromisoformat(envelope["deadline"].replace("Z", "+00:00"))
    else:
        deadline = resolver._require_current_launch_agent_invocation_v1(
            capability_bundle_id=bundle.bundle_id, principal_id=decision.principal_id,
            operation_id=decision.operation_id, observed_at_utc=moment, context_ref=request.context.context_id,
        )
    context = AgentPolicyContextV2(
        request.context.context_id, getattr(request, "input_lock_id", "ABSENT_NOT_AUTHORIZED"),
        tuple(profile.value for profile in STAGE1_SELECTED_PROFILE_IDS_V2),
        envelope["market_scope"], envelope["venue_scope"], envelope["candidate_scope_ref"],
        envelope["portfolio_scope_ref_or_none"], _AP2_OPERATION_PROFILES_V2[decision.operation_id][0],
        decision.policy_version, snapshot.registry_version, envelope["implementation_version_requirements"],
        (request.context.source_epoch_id,) if type(request.context) is ComputationExecutionContextV1 else (),
        envelope["snapshot_version_requirements"], "ABSENT_NOT_AUTHORIZED",
        moment, deadline, 0, NO_EFFECT_PROFILE_REF,
    )
    venue_scope = request.context.scope if type(request.context) is ComputationExecutionContextV1 else None
    return decision, context, current_owner_state, service.selected_venue_policy_owner, venue_scope



def _require_public_compute_policy_v1(*, original_economics=None):
    """Enforce current domain gates before dependent computation or owner value reads."""
    from .agent_policy import (
        AgentPolicyEvidenceViewV2, AgentPolicyGateStateV2, _ap2_current_gates_v2,
        _bind_agent_predecessor_evidence_v2, _operation_profile_gate_proofs_v2, _preflight_launch_agent_policy_v1,
    )

    captured = _PUBLIC_OPERATION_ADMITTED_V1.get()
    if type(captured) is not tuple:
        # An externally bound diagnostic admission has no incumbent AP2 snapshot.
        # Its native domain owner still controls the existing no-effect operation.
        return
    admission, context, current_owner_state, _, _ = captured
    matched = _PUBLIC_MATCHED_COMPUTE_V1.get()
    if matched is None:
        current, profile = _preflight_launch_agent_policy_v1(admission, context, current_owner_state)
        if original_economics is not None:
            context = replace(context, input_lock_id=original_economics.input_lock_id)
        evidence = AgentPolicyEvidenceViewV2(
            inapplicability_proofs=_operation_profile_gate_proofs_v2(admission, context, profile),
            gate_evidence=_portfolio_economics_gate_views_v1(context, original_economics),
        )
    else:
        context, evidence, _, _ = matched
        current, profile = _preflight_launch_agent_policy_v1(admission, context, current_owner_state)
    predecessors = _bind_agent_predecessor_evidence_v2(evidence.predecessors, context, current)
    gates = _ap2_current_gates_v2(admission, context, profile, evidence, current, predecessors)
    failed = tuple(gate.gate_id for gate in gates if gate.state is AgentPolicyGateStateV2.FAIL)
    if failed:
        _PUBLIC_AP2_COMPUTE_BLOCKED_V1.set(True)
        raise InputAuthorityError(ReasonCode.INPUT_OWNER_MISSING, f"AP2 requires current producer evidence for {', '.join(failed)}")


def _prepare_lp08_compute_policy_v1(service, request, admission):
    from .agent_policy import (
        AgentPolicyEvidenceViewV2, AgentPolicyGateStateV2, _ap2_current_gates_v2, _preflight_launch_agent_policy_v1,
    )
    from .persistence import _lp08_ref_v1, _lp08_utc_v1

    store = service.lp08_research_store
    if store is None:
        return None, None
    captured = _PUBLIC_OPERATION_ADMITTED_V1.get()
    if type(captured) is not tuple:
        _PUBLIC_AP2_COMPUTE_BLOCKED_V1.set(True)
        raise InputAuthorityError(ReasonCode.INPUT_OWNER_MISSING, "matched compute requires incumbent AP2 admission")
    _, context, current_owner_state, _, _ = captured
    now, profile = _preflight_launch_agent_policy_v1(admission, context, current_owner_state)
    if any(gate.state is not AgentPolicyGateStateV2.PASS for gate in _ap2_current_gates_v2(
        admission, context, profile, AgentPolicyEvidenceViewV2(), now, (), preflight_only=True,
    )):
        _PUBLIC_AP2_COMPUTE_BLOCKED_V1.set(True)
        raise InputAuthorityError(ReasonCode.CAPABILITY_DENIED, "LP08 hard admission did not pass")
    decision = store._component_decision_v1(service, request)
    if decision is None:
        return None, None
    try:
        store._require_lp08_compute_scope_v1(decision, request)
        original = store._read_lp08_match_v1(decision)
    except EXPECTED_PUBLIC_OPERATION_ERRORS:
        _PUBLIC_AP2_COMPUTE_BLOCKED_V1.set(True)
        raise
    if original is None:
        return decision, None
    expires = min(context.valid_until_utc, _lp08_utc_v1(original.expires_ns))
    context = replace(
        context,
        input_lock_id=_lp08_ref_v1("MATCH_PRECOMPUTE", decision, original.subject.subject_ref, admission.decision_id),
        market_scope_ref=request.context.scope.market_scope_id, venue_scope_ref=request.context.scope.venue_scope_id,
        parameter_policy_ref=store._profile_ref, evaluated_at_utc=_lp08_utc_v1(original.observed_ns),
        valid_until_utc=expires,
    )
    evidence = store._lp08_match_policy_evidence_v1(original, context, admission, profile)

    def require_original():
        store._recheck_lp08_match_v1(decision, original, validate_parents=True)

    def resident_current():
        store._require_lp08_match_resident_v1(decision, original)
        return current_owner_state()

    _PUBLIC_MATCHED_COMPUTE_V1.set((context, evidence, require_original, resident_current))
    return decision, original



def _portfolio_economics_gate_views_v1(context, original):
    """Project the exact matched LP06 synthetic sources while their original fences are held."""
    from datetime import UTC, datetime, timedelta
    from .agent_policy import AP2_GATE_OWNERS_V2, AgentPolicyGateOwnerEvidenceV2
    from .input_resolver import _PortfolioEconomicsOwnerReadV1
    from .serialization import safe_json_loads

    if (
        type(original) is not _PortfolioEconomicsOwnerReadV1 or original.projection is None
        or original.matched_execution_read is None or original.probability_read is None
        or (original.projection.context.context_id, original.input_lock_id)
        != (context.context_id, context.input_lock_id)
    ):
        return ()
    _, _, signed, fixture = original.matched_execution_read
    _, score, _ = original.probability_read
    scope, execution, cash, risk = fixture.scope, fixture.execution, fixture.cash, fixture.risk
    utc_epoch = datetime(1970, 1, 1, tzinfo=UTC)
    signed_start_ns = safe_json_loads(signed.canonical_message)["valid_from_wall_ns"]
    available = utc_epoch + timedelta(microseconds=(signed_start_ns + 999) // 1000)
    expiry = min(context.valid_until_utc, utc_epoch + timedelta(microseconds=fixture.expiry_wall_ns // 1000))
    receipts = {
        "AP2-G05": (scope.book_publication_ref, scope.schedule_publication_ref, scope.source_rights_ref,
                    scope.source_version_ref, scope.source_epoch_id),
        "AP2-G06": (scope.book_publication_ref, scope.terms_ref, scope.no_void_proof_ref, execution.capability_ref,
                    execution.fee_ref, fixture.position.exit.fee_ref),
        "AP2-G07": (score.comparator_receipt_ref, score.request_input_lock_id, score.use_limit_ref),
        "AP2-G08": (fixture.transaction_ref, execution.order_ref, execution.quote_ref, execution.fee_ref,
                    fixture.position.exit.quote_ref),
        "AP2-G09": (fixture.transaction_ref, cash.cash_ref, cash.partition_ref, cash.reserve_policy_ref,
                    fixture.position.reconciliation_ref),
        "AP2-G10": (fixture.transaction_ref, risk.risk_ref, risk.hurdle_ref, risk.stress_completeness_ref,
                    *(ref for _, ref in risk.constraint_evidence)),
        "AP2-G11": (fixture.transaction_ref, fixture.position.lot_ref, fixture.position.reconciliation_ref,
                    cash.obligation_ref, *(row.settlement_ref for row in fixture.scenarios)),
        "AP2-G12": (fixture.transaction_ref, original.input_lock_id, risk.scenario_law_ref, cash.cash_ref,
                    scope.terms_ref, scope.no_void_proof_ref, score.comparator_receipt_ref),
    }
    return tuple(
        AgentPolicyGateOwnerEvidenceV2(
            gate_id, AP2_GATE_OWNERS_V2[gate_id], context.context_id, context.input_lock_id,
            available, available, expiry, context.policy_revocation_epoch,
            tuple(dict.fromkeys(ref for ref in refs if ref is not None)), True,
        )
        for gate_id, refs in receipts.items()
    )


def _compose_public_agent_policy_v1(response, *, original_economics=None):
    from .agent_policy import (
        AgentPolicyEvidenceViewV2, _compose_agent_policy_evaluation_v1, _operation_profile_gate_proofs_v2,
        _project_lp08_economic_use_v1,
    )

    captured = _PUBLIC_OPERATION_ADMITTED_V1.get()
    if type(captured) is not tuple:
        return
    admission, context, current_owner_state, venue_owner, venue_scope = captured
    profile = _AP2_OPERATION_PROFILES_V2[admission.operation_id]
    blockers = (
        (response.reason_code.value,) if isinstance(response, ComputationControlPlaneError)
        else tuple(dict.fromkeys(reason.value for reason in response.blocker_codes))
    )
    matched = _PUBLIC_MATCHED_COMPUTE_V1.get()
    if matched is not None:
        context, evidence, require_original, _ = matched
        policy = _compose_agent_policy_evaluation_v1(
            admission, context=context, current_owner_state=current_owner_state,
            evidence=replace(evidence, blocking_reason_codes=tuple(dict.fromkeys((*evidence.blocking_reason_codes, *blockers)))),
        )

        def release_matched():
            if not isinstance(response, ComputationControlPlaneError) and response.status is OperationStatusV1.SUCCEEDED:
                require_original()
            return current_owner_state()

        return response, policy, None, release_matched
    economics = None
    if type(response) is CompareWithNoTradeResponseV1 and response.comparison.comparison_basis == STAGE1_PORTFOLIO_ECONOMICS_BASIS_V1:
        if original_economics is not None:
            # The caller holds the verified LP06 producer fences across this publication.
            context = replace(context, input_lock_id=original_economics.input_lock_id)
        economics = _project_lp08_economic_use_v1(
            context, original_read=original_economics, comparison=response.comparison,
            source_refs=response.receipt_refs, blocker_ref=response.comparison.downstream_blocker_ref,
        )
    predecessors = ()
    if (
        venue_owner is not None and venue_scope is not None and context.source_epoch_refs
        and "AP2-G06" in profile[2] and not _PUBLIC_AP2_COMPUTE_BLOCKED_V1.get()
        and not isinstance(response, ComputationControlPlaneError)
    ):
        try:
            predecessors = (venue_owner.read_policy_predecessor_v2(
                context, instrument_ref=venue_scope.instrument_or_contract_scope_id,
            ),)
        except ComputationControlPlaneError as exc:
            blockers = (*blockers, exc.reason_code.value)
    policy = _compose_agent_policy_evaluation_v1(
        admission, context=context, current_owner_state=current_owner_state,
        evidence=AgentPolicyEvidenceViewV2(
            predecessors=predecessors,
            inapplicability_proofs=_operation_profile_gate_proofs_v2(admission, context, profile),
            gate_evidence=_portfolio_economics_gate_views_v1(context, original_economics),
            blocking_reason_codes=tuple(dict.fromkeys(blockers)), traceparent=None, tracestate=None,
            economic_decision_ref=None if economics is None else economics.economic_decision_ref,
            no_trade_alternative_ref=None if economics is None else economics.no_trade_alternative_ref,
            accepted_owner_receipt_refs=(
                () if economics is None or economics.economic_decision_ref is None else
                (economics.economic_decision_ref,)
            ),
            restrictive_controls=() if economics is None else economics.restrictive_controls,
        ),
    )
    def current_release_state():
        current, epoch = current_owner_state()
        if any(binding.evidence_state == "VALIDATED_NO_EFFECT" for binding in policy.predecessor_evidence_bindings):
            venue_owner.require_original_readback_v2()
        if original_economics is not None:
            original_economics.require_current_before_release()
        return current, epoch

    return response, policy, economics, current_release_state


def _release_public_response_v1(response, entries, receipt_keys, index=0, *, ap2_projection=None, readback_current=None):
    # The response and policy bundle are complete. Revalidate the bound
    # custody before exposing either root under the incumbent release fence.
    if index == len(entries):
        if ap2_projection is not None:
            _, policy, _, current_owner_state = ap2_projection
            _require_public_ap2_projection_current_v1(policy, current_owner_state)
            _PUBLIC_AP2_READBACK_V1.set(
                ap2_projection if readback_current is None else (*ap2_projection[:3], readback_current),
            )
        for key, dependencies in receipt_keys:
            context, ref = key
            _PUBLIC_RESULT_DEPENDENCIES_V1.setdefault(ref, {})[context] = dependencies
        return response
    with _public_response_fence_v1(entries[index][1]):
        return _release_public_response_v1(
            response, entries, receipt_keys, index+1, ap2_projection=ap2_projection, readback_current=readback_current,
        )


def _finalize_public_response_v1(*, response, dependencies, context, retain_receipts=True, original_economics=None):
    from ..orderbook_event_state_snapshot.handoff import _require_public_publication_custody_v1

    refs = _public_receipt_references_v1(response) if dependencies else ()
    for ref in refs:
        for entry, fence in _PUBLIC_RESULT_DEPENDENCIES_V1.get(ref, {}).get(context, ()):
            dependencies[(id(entry[0]), id(fence))] = (entry, fence)
    entries = tuple(dependencies[key] for key in sorted(dependencies))
    receipt_keys = tuple(((context, ref), entries) for ref in refs) if retain_receipts else ()
    for entry, _fence in entries:
        if _require_public_publication_custody_v1(publication=entry[0]) is not entry:
            raise InputAuthorityError(ReasonCode.INPUT_PACKET_MISMATCH, "public result publication changed")
    ap2_projection = _compose_public_agent_policy_v1(response, original_economics=original_economics)
    matched = _PUBLIC_MATCHED_COMPUTE_V1.get()
    if matched is not None and ap2_projection is not None and response.status is OperationStatusV1.SUCCEEDED:
        _, policy, _, verified_owner = ap2_projection
        _require_public_ap2_projection_current_v1(policy, verified_owner)
        return _release_public_response_v1(
            response, entries, receipt_keys, ap2_projection=(*ap2_projection[:3], matched[3]),
            readback_current=verified_owner,
        )
    return _release_public_response_v1(response, entries, receipt_keys, ap2_projection=ap2_projection)


def _finalize_public_operation_v1(operation):
    """Preserve each operation's one admission and its original result type."""
    @wraps(operation)
    def guarded(self, request):
        dependencies = {}
        token = _PUBLIC_RESPONSE_DEPENDENCIES_V1.set(dependencies)
        admission_token = _PUBLIC_OPERATION_ADMITTED_V1.set(False)
        compute_blocked_token = _PUBLIC_AP2_COMPUTE_BLOCKED_V1.set(False)
        matched_token = _PUBLIC_MATCHED_COMPUTE_V1.set(None)
        _PUBLIC_AP2_READBACK_V1.set(None)
        try:
            response = operation(self, request)
            if not _PUBLIC_OPERATION_ADMITTED_V1.get():
                # Rejected requests must not re-enter owner registries or inspect material references.
                return response
            if operation.__name__ == "resolve_identity" or _PUBLIC_AP2_COMPUTE_BLOCKED_V1.get():
                # Identity and precompute denials have no value-packet publication dependencies.
                projection = _compose_public_agent_policy_v1(response)
                return _release_public_response_v1(response, (), (), ap2_projection=projection)
            if (type(request) is CompareWithNoTradeRequestV1
                    and request.comparison_basis == STAGE1_PORTFOLIO_ECONOMICS_BASIS_V1):
                # The offline comparison releases inside its combined owner fence.
                # An original-read failure still has an admitted restrictive projection.
                if _read_public_agent_policy_evaluation_v1(response) is None:
                    ap2_projection = _compose_public_agent_policy_v1(response)
                    return _release_public_response_v1(response, (), (), ap2_projection=ap2_projection)
                return response
            context = getattr(request, "context", None)
            # Receipt-only operations retain prior public dependency custody.
            for ref in _public_receipt_references_v1(request):
                contexts = _PUBLIC_RESULT_DEPENDENCIES_V1.get(ref)
                if contexts is not None and context not in contexts:
                    raise InputAuthorityError(ReasonCode.INPUT_SCOPE_MISMATCH,
                                              "public result receipt belongs to another execution context")
                for entry, fence in (() if contexts is None else contexts[context]):
                    dependencies[(id(entry[0]), id(fence))] = (entry, fence)
            # Plan/eligibility projections may select inputs without extracting
            # numbers. Guard only the bindings of those selected components.
            if type(context) is ComputationExecutionContextV1:
                selected = getattr(request, "component_ids", ()) or getattr(request, "required_launch_roles", ())
                component = getattr(request, "component_id", None)
                if component is not None:
                    selected = (*selected, component)
                if selected:
                    for packet in self.owner_registry.packets:
                        if (packet.scope == context.scope and packet.context_id == context.context_id
                                and packet.clocks.as_of_time == context.as_of
                                and any(binding.startswith("FIVAB::"+component_id+"::")
                                        for binding in packet.authorized_binding_ids for component_id in selected)):
                            _admit_public_packet_custody_v1(registry=self.owner_registry, packet=packet, context=context)
            if type(request) is ComputeTerminalProbabilityStackRequestV2:
                if response.status is not OperationStatusV1.SUCCEEDED:
                    return response
                model = self.owner_registry.terminal_probability_owner_v2()
                try:
                    with model._lock, model._evidence_owner._probability_review_v2()[3]:
                        model.require_current_public_result_v2(response.stack_result.probability_result, request)
                        return _finalize_public_response_v1(
                            response=response, dependencies=dependencies, context=context,
                        )
                except EXPECTED_PUBLIC_OPERATION_ERRORS as exc:
                    return _terminal_probability_abstention(request, exc, model=model, gate="RESPONSE_RELEASE")
            return _finalize_public_response_v1(response=response, dependencies=dependencies, context=context)
        except EXPECTED_PUBLIC_OPERATION_ERRORS as exc:
            # Preserve existing typed failures while exposing a valid admitted
            # diagnostic through the same bounded response-identity readback.
            if type(request) is ComputeComponentRequestV1 and _PUBLIC_MATCHED_COMPUTE_V1.get() is not None:
                _PUBLIC_MATCHED_COMPUTE_V1.set(None)
                _PUBLIC_AP2_COMPUTE_BLOCKED_V1.set(True)
                response = _blocked_component(request, exc)
                projection = _compose_public_agent_policy_v1(response)
                return _release_public_response_v1(response, (), (), ap2_projection=projection)
            projection = _compose_public_agent_policy_v1(exc)
            if projection is not None:
                _release_public_response_v1(exc, (), (), ap2_projection=projection)
            raise
        finally:
            _PUBLIC_MATCHED_COMPUTE_V1.reset(matched_token)
            _PUBLIC_AP2_COMPUTE_BLOCKED_V1.reset(compute_blocked_token)
            _PUBLIC_OPERATION_ADMITTED_V1.reset(admission_token)
            _PUBLIC_RESPONSE_DEPENDENCIES_V1.reset(token)
    return guarded


def _assertions(record: TypedValueRecordV1) -> Mapping[str, object]:
    return MappingProxyType({field.name: field.value for field in record.fields})


_D_PROPOSAL_FIELDS = (
    "candidate_contract_id",
    "computation_bundle_ref",
    "context_ref",
    "formula_spec_refs",
    "implementation_version_pins",
    "binding_profile_ref",
    "parameter_policy_snapshot_ref",
    "parameter_value_refs",
    "source_epoch_refs",
    "receipt_lineage_refs",
    "readiness_state_ref",
    "pretrade_state_ref",
    "owner_action_policy_ref",
    "current_mode",
    "requested_mode",
    "expected_owner_state_ref",
    "candidate_version",
)


def _d_text_tuple(value: object, field_name: str) -> tuple[str, ...]:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ContractValidationError(
            ReasonCode.CONTRACT_OR_TYPE_INVALID,
            f"{field_name} must be canonical comma-delimited text",
        )
    values = tuple(value.split(","))
    if (
        any(not item or item != item.strip() for item in values)
        or len(values) != len(set(values))
    ):
        raise ContractValidationError(
            ReasonCode.CONTRACT_OR_TYPE_INVALID,
            f"{field_name} must contain unique canonical identities",
        )
    return values


def _validate_d_proposed_specification(
    request: SubmitCandidateProposalRequestV1,
    inputs: ModeSnapshotCandidateInputsV1,
) -> None:
    fields = _assertions(request.proposed_specification)
    if tuple(fields) != _D_PROPOSAL_FIELDS or set(fields) != set(_D_PROPOSAL_FIELDS):
        raise ContractValidationError(
            ReasonCode.CONTRACT_OR_TYPE_INVALID,
            "D proposal must contain exactly the frozen typed field roster",
        )
    if any(not isinstance(value, str) for value in fields.values()):
        raise ContractValidationError(
            ReasonCode.CONTRACT_OR_TYPE_INVALID,
            "D proposal fields must be typed canonical text references",
        )
    if fields["candidate_contract_id"] != MODE_SNAPSHOT_CANDIDATE_KIND:
        raise ContractValidationError(
            ReasonCode.CONTRACT_OR_TYPE_INVALID,
            "candidate contract identity does not match the allowlisted D kind",
        )
    pin_tokens = _d_text_tuple(
        fields["implementation_version_pins"],
        "implementation_version_pins",
    )
    try:
        proposed_pins = tuple(
            ImplementationVersionPinV1(*token.split("=", 1))
            for token in pin_tokens
            if token.count("=") == 1
        )
    except (TypeError, ValueError) as exc:
        raise ContractValidationError(
            ReasonCode.PARAMETER_POLICY_OR_PIN_INVALID,
            "implementation pins must use exact math_spec_id=implementation_id text",
        ) from exc
    comparisons = (
        (fields["computation_bundle_ref"], inputs.computation_bundle_ref),
        (fields["context_ref"], inputs.context_ref),
        (_d_text_tuple(fields["formula_spec_refs"], "formula_spec_refs"), inputs.formula_spec_refs),
        (proposed_pins, inputs.implementation_version_pins),
        (fields["binding_profile_ref"], inputs.binding_profile_ref),
        (fields["parameter_policy_snapshot_ref"], inputs.parameter_policy_snapshot_ref),
        (_d_text_tuple(fields["parameter_value_refs"], "parameter_value_refs"), inputs.parameter_value_refs),
        (_d_text_tuple(fields["source_epoch_refs"], "source_epoch_refs"), inputs.source_epoch_refs),
        (_d_text_tuple(fields["receipt_lineage_refs"], "receipt_lineage_refs"), inputs.receipt_lineage_refs),
        (fields["readiness_state_ref"], inputs.readiness_state_ref),
        (fields["pretrade_state_ref"], inputs.pretrade_state_ref),
        (fields["owner_action_policy_ref"], inputs.owner_action_policy_ref),
        (fields["current_mode"], inputs.current_mode),
        (fields["requested_mode"], inputs.requested_mode),
        (fields["expected_owner_state_ref"], inputs.expected_owner_state_ref),
        (fields["candidate_version"], inputs.candidate_version),
    )
    if len(proposed_pins) != len(pin_tokens) or any(
        proposed != resolved for proposed, resolved in comparisons
    ):
        raise ContractValidationError(
            ReasonCode.SNAPSHOT_PIN_CONFLICT,
            "caller proposal differs from exact current-owner resolved pins",
        )


def _common_response(
    request: OperationRequestEnvelopeV1,
    *,
    status: OperationStatusV1,
    blocker_codes: tuple[OperationBlockerCodeV1, ...] = (),
    receipt_refs: tuple[str, ...] = (),
) -> dict[str, object]:
    return {
        "response_id": f"RESPONSE::{request.request_id}",
        "operation_name": request.operation_name,
        "request_id": request.request_id,
        "completed_at": request.requested_at,
        "status": status,
        "context": request.context,
        "warnings": (),
        "blocker_codes": blocker_codes,
        "receipt_refs": receipt_refs,
        "traceparent": request.traceparent,
        "tracestate": request.tracestate,
    }


def _result_common(
    request: OperationRequestEnvelopeV1,
    *,
    terminal_route: str,
    evidence_refs: tuple[str, ...] = (),
) -> dict[str, object]:
    return {
        "result_id": f"RESULT::{request.request_id}",
        "terminal_route": terminal_route,
        "evidence_refs": evidence_refs,
    }


def _portfolio_economics_no_trade_v1(service, request, admission):
    from .portfolio_economics import (
        PortfolioDecisionStateV1, PortfolioEconomicSensitivityV1, evaluate_portfolio_economics_v1,
    )
    from .serialization import deterministic_json

    def blocked(blocker, blocker_ref, *, receipt_refs=(), evidence_refs=()):
        return CompareWithNoTradeResponseV1(
            **_common_response(request, status=OperationStatusV1.BLOCKED,
                               blocker_codes=(blocker,), receipt_refs=receipt_refs),
            comparison=NoTradeComparisonV1(
                **_result_common(request, terminal_route="NO_TRADE_KEEP_OBLIGATIONS", evidence_refs=evidence_refs),
                comparison_basis=request.comparison_basis,
                downstream_blocker_ref=blocker_ref,
            ),
        )

    try:
        with _read_portfolio_economics_sources_v1(
            registry=service.owner_registry, request=request, admission=admission,
        ) as original:
            evidence_refs = tuple(dict.fromkeys((original.input_lock_id, *original.receipt_refs, *original.evidence_refs)))
            if original.projection is None:
                blocker = (
                    OperationBlockerCodeV1.INPUT_SCOPE_MISMATCH
                    if original.blocker is ReasonCode.INPUT_SCOPE_MISMATCH
                    else OperationBlockerCodeV1.INPUT_OWNER_MISSING
                )
                response = blocked(blocker, original.blocker_ref, receipt_refs=original.receipt_refs,
                                   evidence_refs=evidence_refs)
            else:
                _require_public_compute_policy_v1(original_economics=original)
                kernel = evaluate_portfolio_economics_v1(original.projection)
                sensitivities = []
                for arm_id, assumption_ref, projection in original.sensitivity_projections:
                    conditional = evaluate_portfolio_economics_v1(projection)
                    result = conditional.comparison
                    expected_by_choice = {row.choice: row.expected_net_cash for row in conditional.forward_values.values}
                    candidate = (request.trade_plan_candidate_id,)
                    incremental = expected_by_choice[candidate] - expected_by_choice[result.baseline_choice]
                    candidate_feasibility, = (row for row in conditional.exposure.choices if row.choice == candidate)
                    reasons = tuple(dict.fromkeys((*result.reasons, *candidate_feasibility.failures)))
                    if result.state is PortfolioDecisionStateV1.NO_TRADE and not reasons:
                        reasons = ("STRICT_CASH_HURDLE_NOT_MET",)
                    sensitivities.append(PortfolioEconomicSensitivityV1(
                        arm_id, assumption_ref, result.state, result.selected_choice, incremental, reasons,
                    ))
                comparison = replace(kernel.comparison, conditional_sensitivities=tuple(sensitivities))
                response = CompareWithNoTradeResponseV1(
                    **_common_response(request, status=OperationStatusV1.SUCCEEDED, receipt_refs=original.receipt_refs),
                    comparison=NoTradeComparisonV1(
                        **_result_common(request, terminal_route=comparison.state.value, evidence_refs=evidence_refs),
                        comparison_basis=request.comparison_basis, economic_comparison=comparison,
                    ),
                )
                deterministic_json(response)
            original.require_current_before_release()
            return _finalize_public_response_v1(
                response=response, dependencies=_PUBLIC_RESPONSE_DEPENDENCIES_V1.get(),
                context=request.context, retain_receipts=False, original_economics=original,
            )
    except ComputationControlPlaneError as exc:
        disposition = PublicFallbackBoundaryV1.translate(exc)
        return blocked(disposition.blocker_code, "LP06::ORIGINAL_OWNER_READ_UNAVAILABLE")



def _read_existing_public_lane_result_v1(evidence_owner, request):
    """Retain an already owner-recorded lane result without undertaking promotion."""
    from .evidence import ComputationEvidenceServiceV1, lane_packet_from_typed_record_v1

    if type(evidence_owner) is not ComputationEvidenceServiceV1:
        raise InputAuthorityError(ReasonCode.INPUT_OWNER_MISSING, "AP2 OP14 requires the original lane owner")
    asserted = lane_packet_from_typed_record_v1(request.result_packet, lane=request.lane)
    original = evidence_owner.resolve_lane_result(asserted.result_id, request.lane, decision_cutoff=request.requested_at)
    slot = evidence_owner._cohort_resolver.resolve_expected_slot(
        request.cohort_instance_id, request.lane, original.expected_result_contract_id,
        decision_cutoff=request.requested_at,
    )
    if (original != asserted or original.fixture_only_not_evidence
            or original.input_lock_id != request.input_lock_id or slot.input_lock_id != original.input_lock_id
            or slot.cohort_template_id != original.cohort_template_id):
        raise InputAuthorityError(ReasonCode.INPUT_SCOPE_MISMATCH, "AP2 OP14 original lane packet or scope changed")
    return (f"ST12F-RECEIPT::{original.result_id}::{request.lane}_REGISTRATION",)


def _frozen_output(
    math_spec_id: str,
    value: object,
    *,
    execution_context: ComputationExecutionContextV1,
    receipt_refs: tuple[str, ...],
) -> FrozenFormulaOutputV1:
    implementation = CURRENT_IMPLEMENTATION_REGISTRY[math_spec_id]
    requirement = CURRENT_FORMULA_REQUIREMENTS[math_spec_id]
    schema = CURRENT_NAMED_OUTPUT_CONTRACTS[math_spec_id]
    return FrozenFormulaOutputV1(
        math_spec_id=math_spec_id,
        implementation_id=implementation.contract.implementation_id,
        mathematical_semantic_version=(
            requirement.mathematical_semantic_version
        ),
        repository_specification_version=(
            implementation.contract.specification_version
        ),
        output_schema_ref=schema.schema_id,
        output_schema_version=schema.schema_version,
        output_name=schema.output_name,
        value=value,
        execution_context=execution_context,
        receipt_refs=receipt_refs,
    )


def _blocked_component(
    request: ComputeComponentRequestV1,
    exc: ComputationControlPlaneError,
) -> ComputeComponentResponseV1:
    disposition = PublicFallbackBoundaryV1.translate(exc)
    result = ComponentResultV1(
        **_result_common(
            request,
            terminal_route=disposition.terminal_route,
            evidence_refs=(disposition.reason_code,),
        ),
        component_id=request.component_id,
    )
    return ComputeComponentResponseV1(
        **_common_response(
            request,
            status=disposition.status,
            blocker_codes=(disposition.blocker_code,),
            receipt_refs=(disposition.reason_code,),
        ),
        component_result=result,
    )


def _blocked_stack(
    request: ComputeStackRequestV1,
    exc: ComputationControlPlaneError,
) -> ComputeStackResponseV1:
    disposition = PublicFallbackBoundaryV1.translate(exc)
    result = StackResultV1(
        **_result_common(
            request,
            terminal_route=disposition.terminal_route,
            evidence_refs=(disposition.reason_code,),
        ),
        stack_id=request.stack_id,
    )
    return ComputeStackResponseV1(
        **_common_response(
            request,
            status=disposition.status,
            blocker_codes=(disposition.blocker_code,),
            receipt_refs=(disposition.reason_code,),
        ),
        stack_result=result,
    )


def _terminal_probability_abstention(request, exc, *, model, gate):
    disposition = PublicFallbackBoundaryV1.translate(exc)
    probability_reason = getattr(exc, "probability_reason", None)
    pit_reason = getattr(exc, "pit_reason_code", None)
    reason = probability_reason or (pit_reason.value if pit_reason is not None else disposition.reason_code)
    receipt = "ROLE-07-ABSTENTION-V2::" + request.request_id
    result = ProbabilityModelAbstentionV2(
        reason, gate, model.incumbent_artifact_id if model is not None else None,
        None, "ABSTAIN", receipt, str(exc),
    )
    return ComputeStackResponseV1(
        **_common_response(request, status=disposition.status, blocker_codes=(disposition.blocker_code,),
                           receipt_refs=(receipt,)),
        stack_result=TerminalProbabilityStackResultV2(
            **_result_common(request, terminal_route="ABSTAIN", evidence_refs=(receipt,)),
            stack_id=request.stack_id, probability_result=result,
        ),
    )


def _compute_terminal_probability_stack(service, request):
    from .input_resolver import resolve_public_terminal_feature_input_v1
    from .probability_model import ProbabilityModelError

    model = service.owner_registry.terminal_probability_owner_v2()
    try:
        require_selected_probability_capability_v2(
            profile_id=request.context.scope.venue_scope_id, task_id=request.task,
        )
    except EXPECTED_PUBLIC_OPERATION_ERRORS as exc:
        return _terminal_probability_abstention(request, exc, model=model, gate="TASK_CAPABILITY")
    try:
        source = resolve_public_terminal_feature_input_v1(
            publication=request.publication, context=request.context, schedule_publication=request.schedule_publication,
            lead_bucket=request.lead_bucket.value,
        )
    except EXPECTED_PUBLIC_OPERATION_ERRORS as exc:
        return _terminal_probability_abstention(request, exc, model=model, gate="SOURCE_PIT_AND_TERMS")

    try:
        if model is None:
            raise ProbabilityModelError("MODEL_ARTIFACT_UNAVAILABLE", "the qualified ROLE-07 research owner is unavailable")
        result = model.resolve_terminal_probability_v2(request=request, source=source)
    except EXPECTED_PUBLIC_OPERATION_ERRORS as exc:
        reason = getattr(exc, "probability_reason", "")
        gate = {
            "REQUEST_INPUT_LOCK_MISMATCH": "REQUEST_INPUT_LOCK",
            "REQUEST_UNCERTAINTY_UNAVAILABLE": "CALIBRATION_AND_UNCERTAINTY",
            "PIT_FRESHNESS_EXPIRED": "SOURCE_PIT_AND_TERMS",
            "TERMINAL_FEATURE_DOMAIN": "FEATURE_CONTRACT",
            "PAYOUT_VALIDITY_UNAVAILABLE": "PAYOUT_VALIDITY",
            "MODEL_OOD": "OOD",
            "MODEL_OUT_OF_DISTRIBUTION": "OOD",
            "UNCERTAINTY_BANK_UNAVAILABLE": "CALIBRATION_AND_UNCERTAINTY",
            "MODEL_DRIFT_QUARANTINED": "DRIFT",
        }.get(reason, "ARTIFACT_AND_USE_LIMIT")
        return _terminal_probability_abstention(request, exc, model=model, gate=gate)

    score = result.probability if type(result) is BinaryFairValueResultV2 else result
    receipts = _public_receipt_references_v1(result)
    return ComputeStackResponseV1(
        **_common_response(request, status=OperationStatusV1.SUCCEEDED, receipt_refs=receipts),
        stack_result=TerminalProbabilityStackResultV2(
            **_result_common(request, terminal_route=score.result_state, evidence_refs=receipts),
            stack_id=request.stack_id, probability_result=result,
        ),
    )


_COMPUTABILITY_TO_OPERATION_BLOCKER = MappingProxyType(
    {
        ComputabilityBlockerCodeV1.SPECIFICATION_SEMANTICS_INCOMPLETE: (
            OperationBlockerCodeV1.SPECIFICATION_INCOMPLETE
        ),
        ComputabilityBlockerCodeV1.IMPLEMENTATION_CALLABLE_MISSING: (
            OperationBlockerCodeV1.FIXTURE_UNAVAILABLE
        ),
        ComputabilityBlockerCodeV1.INDEPENDENT_ORACLE_MISSING: (
            OperationBlockerCodeV1.ORACLE_UNAVAILABLE
        ),
        ComputabilityBlockerCodeV1.INDEPENDENT_VECTOR_MISSING: (
            OperationBlockerCodeV1.FIXTURE_UNAVAILABLE
        ),
        ComputabilityBlockerCodeV1.INPUT_OWNER_MISSING: (
            OperationBlockerCodeV1.INPUT_OWNER_MISSING
        ),
        ComputabilityBlockerCodeV1.INPUT_OWNER_MISMATCH: (
            OperationBlockerCodeV1.INPUT_OWNER_MISMATCH
        ),
        ComputabilityBlockerCodeV1.INPUT_PACKET_MISMATCH: (
            OperationBlockerCodeV1.INPUT_PACKET_MISMATCH
        ),
        ComputabilityBlockerCodeV1.INPUT_SCHEMA_MISMATCH: (
            OperationBlockerCodeV1.INPUT_SCHEMA_MISMATCH
        ),
        ComputabilityBlockerCodeV1.INPUT_SCOPE_MISMATCH: (
            OperationBlockerCodeV1.INPUT_SCOPE_MISMATCH
        ),
        ComputabilityBlockerCodeV1.INPUT_VALUE_CONFLICT: (
            OperationBlockerCodeV1.INPUT_VALUE_CONFLICT
        ),
        ComputabilityBlockerCodeV1.POINT_IN_TIME_VIOLATION: (
            OperationBlockerCodeV1.POINT_IN_TIME_VIOLATION
        ),
        ComputabilityBlockerCodeV1.FRESHNESS_VIOLATION: (
            OperationBlockerCodeV1.FRESHNESS_VIOLATION
        ),
        ComputabilityBlockerCodeV1.SOURCE_CONFLICT: (
            OperationBlockerCodeV1.SOURCE_CONFLICT
        ),
        ComputabilityBlockerCodeV1.NO_APPLICABLE_STACK: (
            OperationBlockerCodeV1.NO_APPLICABLE_STACK
        ),
        ComputabilityBlockerCodeV1.CONTEXT_BINDING_MISMATCH: (
            OperationBlockerCodeV1.CONTEXT_BINDING_INVALID
        ),
        ComputabilityBlockerCodeV1.PARAMETER_BINDING_MISMATCH: (
            OperationBlockerCodeV1.PARAMETER_BINDING_MISMATCH
        ),
        ComputabilityBlockerCodeV1.DEPENDENCY_CLOSURE_INCOMPLETE: (
            OperationBlockerCodeV1.DEPENDENCY_UNRESOLVED
        ),
    }
)


ST12B_FROZEN_PACKAGE_VERSION = "3.4"


def _contextual_admission_blockers(
    exc: ComputationControlPlaneError,
) -> tuple[
    ComputabilityBlockerCodeV1 | None,
    ComputabilityBlockerCodeV1 | None,
]:
    if exc.reason_code is ReasonCode.NO_APPLICABLE_STACK:
        return None, ComputabilityBlockerCodeV1.NO_APPLICABLE_STACK
    if exc.reason_code is ReasonCode.PARAMETER_BINDING_MISMATCH:
        return ComputabilityBlockerCodeV1.PARAMETER_BINDING_MISMATCH, None
    if exc.reason_code is ReasonCode.DEPENDENCY_CLOSURE_FAILED:
        return ComputabilityBlockerCodeV1.DEPENDENCY_CLOSURE_INCOMPLETE, None
    return ComputabilityBlockerCodeV1.CONTEXT_BINDING_MISMATCH, None


def _admit_computation_plan(
    *,
    execution_context: ComputationExecutionContextV1,
    ordered_component_ids: tuple[str, ...],
    selected_stack_id: str | None,
) -> None:
    """The service's sole typed admission path for an exact computation plan."""

    if not isinstance(execution_context, ComputationExecutionContextV1):
        raise InputAuthorityError(
            ReasonCode.INPUT_SCOPE_MISMATCH,
            "computation admission requires the execution-context subtype",
        )
    if (
        not isinstance(ordered_component_ids, tuple)
        or not ordered_component_ids
        or any(
            not isinstance(component_id, str) or not component_id
            for component_id in ordered_component_ids
        )
        or len(set(ordered_component_ids)) != len(ordered_component_ids)
    ):
        raise ContractValidationError(
            ReasonCode.INVALID_CONTRACT,
            "computation admission requires an ordered unique component tuple",
        )
    unknown = tuple(
        component_id
        for component_id in ordered_component_ids
        if component_id not in CURRENT_IMPLEMENTATION_REGISTRY
    )
    if unknown:
        raise ContractValidationError(
            ReasonCode.UNKNOWN_IMPLEMENTATION,
            f"unknown registered components: {unknown}",
        )
    if (
        execution_context.binding_profile_version
        != ST12B_FROZEN_PACKAGE_VERSION
    ):
        raise InputAuthorityError(
            ReasonCode.INPUT_PACKET_MISMATCH,
            "binding profile version differs from frozen package 3.4",
        )
    if (
        execution_context.parameter_policy_version
        != ST12B_FROZEN_PACKAGE_VERSION
    ):
        raise ParameterPolicyError(
            ReasonCode.PARAMETER_BINDING_MISMATCH,
            "parameter policy version differs from frozen package 3.4",
        )
    if selected_stack_id is None:
        if (
            execution_context.dependency_graph_id is not None
            or execution_context.dependency_graph_version is not None
        ):
            raise StackResolutionError(
                ReasonCode.NO_APPLICABLE_STACK,
                "a standalone plan cannot carry a dependency graph",
            )
    else:
        if execution_context.dependency_graph_id != selected_stack_id:
            raise StackResolutionError(
                ReasonCode.NO_APPLICABLE_STACK,
                "selected stack differs from the execution-context graph",
            )
        try:
            stack = REGISTERED_FORMULA_STACKS[selected_stack_id]
        except KeyError as exc:
            raise StackResolutionError(
                ReasonCode.NO_APPLICABLE_STACK,
                f"no registered stack exists for {selected_stack_id}",
            ) from exc
        if (
            execution_context.dependency_graph_version != stack.stack_version
            or ordered_component_ids != stack.component_ids
        ):
            raise StackResolutionError(
                ReasonCode.NO_APPLICABLE_STACK,
                "stack version or ordered component membership differs",
            )
    expected_pins = tuple(
        ImplementationVersionPinV1(
            math_spec_id=component_id,
            implementation_id=CURRENT_IMPLEMENTATION_REGISTRY[
                component_id
            ].contract.implementation_id,
        )
        for component_id in ordered_component_ids
    )
    if execution_context.implementation_versions != expected_pins:
        raise StackResolutionError(
            ReasonCode.DEPENDENCY_CLOSURE_FAILED,
            "implementation pins do not exactly match the operation plan",
        )


def _admit_agent_request(
    service: "QKUComputationControlPlaneV1",
    request: OperationRequestEnvelopeV1,
) -> AgentCapabilityDecisionV1:
    """The single mandatory fail-closed admission path for all public methods."""

    resolver = service.agent_capability_resolver
    if not isinstance(resolver, AgentCapabilityAdmissionProtocolV1):
        raise AuthorityDeniedError(
            ReasonCode.TASK_ENVELOPE_MISSING,
            "a typed ST12-E admission owner is required before operation work",
        )
    decision = resolver.admit_operation(request)
    if not isinstance(decision, AgentCapabilityDecisionV1):
        raise AuthorityDeniedError(
            ReasonCode.TASK_ENVELOPE_MISSING,
            "the admission owner returned no compatible typed decision",
        )
    if (
        decision.request_id != request.request_id
        or decision.principal_id != request.principal_id
        or decision.operation_id != request.operation_name
        or decision.operation_id not in _AP2_OPERATION_PROFILES_V2
        or decision.idempotency_key != request.idempotency_key
        or decision.policy_version != POLICY_VERSION
        or decision.runtime_effect_authorized is not False
    ):
        raise AuthorityDeniedError(
            ReasonCode.TASK_SCOPE_MISMATCH,
            "the typed admission decision does not bind the exact request",
        )
    if decision.decision_state is (
        AgentCapabilityDecisionStateV1.ELIGIBLE_FOR_NO_EFFECT_QKU_REQUEST
    ):
        if _PUBLIC_OPERATION_ADMITTED_V1.get() is False:
            captured = _capture_public_agent_policy_v1(service, request, decision)
            _PUBLIC_OPERATION_ADMITTED_V1.set(captured or True)
        return decision
    if decision.decision_state is (
        AgentCapabilityDecisionStateV1.NO_TRADE_REOPTIMIZATION_ROUTED
    ):
        raise NoTradeReoptimizationRouteError(decision)
    reason = (
        decision.reason_codes[0]
        if decision.reason_codes
        else ReasonCode.CAPABILITY_DENIED
    )
    raise AuthorityDeniedError(reason, decision.decision_id)


def _require_current_mode_snapshot_resolver(
    service: "QKUComputationControlPlaneV1",
) -> CurrentModeSnapshotInputResolverV1:
    resolver = service.mode_snapshot_input_resolver
    if type(resolver) is not CurrentModeSnapshotInputResolverV1:
        raise OwnerAdapterError(
            ReasonCode.OWNER_DATA_MALFORMED,
            "current production D requires the exact canonical current resolver",
        )
    if resolver.owner_registry is not service.owner_registry:
        raise OwnerAdapterError(
            ReasonCode.OWNER_DATA_MALFORMED,
            "D resolver and service must share one immutable owner registry",
        )
    return resolver


def _submit_mode_snapshot_candidate(
    self,
    request: SubmitCandidateProposalRequestV1,
    capability_decision: AgentCapabilityDecisionV1,
    *,
    admission_ns: int,
) -> SubmitCandidateProposalResponseV1:
    """Gate-first D body with one bounded full-latency finalization."""

    resolver = _require_current_mode_snapshot_resolver(self)
    stage_values = {
        name: 0
        for name in (
            "central_capability_admission_ns",
            "request_validation_ns",
            "identity_and_context_resolution_ns",
            "parameter_and_source_binding_ns",
            "snapshot_candidate_resolution_ns",
            "formula_compute_ns",
            "output_validation_ns",
            "receipt_materialization_ns",
            "owner_projection_ns",
        )
    }
    stage_values["central_capability_admission_ns"] = admission_ns
    measurement_ref = f"LATENCY-MEASUREMENT::{request.request_id}"

    identity_started = local_duration_now_ns()
    gate = resolver.resolve_mode_snapshot_preconstruction_gate(
        request,
        capability_decision,
    )
    stage_values["identity_and_context_resolution_ns"] += (
        local_duration_now_ns() - identity_started
    )
    if type(gate) is not ModeSnapshotPreconstructionGateV1 or (
        gate.request_id != request.request_id
        or gate.principal_id != request.principal_id
        or gate.task_id != capability_decision.task_id
        or gate.current_agent_id != capability_decision.current_agent_id
        or gate.capability_decision_ref != capability_decision.decision_id
        or gate.context_ref != request.context.context_id
    ):
        raise ContractValidationError(
            ReasonCode.IDENTITY_OR_VERSION_UNRESOLVED,
            "D preconstruction gate does not bind the admitted request and task",
        )
    evidence = gate.evidence_reference
    if evidence.evidence_state is ST12FEvidenceStateV1.EVIDENCE_REFERENCE_AVAILABLE:
        evidence_receipt_ref = (
            f"ST12F-RECEIPT::{evidence.reference_id}::D_EVIDENCE_REFERENCE"
        )
        if (
            type(evidence) is not ST12FEvidenceReferenceV1
            or self.computation_evidence_service is None
            or resolver.canonical_f_evidence_owner
            is not self.computation_evidence_service
            or getattr(
                self.computation_evidence_service,
                "supports_typed_reference_query",
                False,
            )
            is not True
            or evidence.reference_id == "EXPLICIT_ABSENCE"
            or evidence.evidence_ref == "EXPLICIT_ABSENCE"
            or evidence.contract_version != "1.4"
            or evidence.lane != "REPLAY_PAPER"
            or evidence.terminal_state != "CLOSED_INDEPENDENTLY_VALIDATED"
            or evidence.no_effect_flags != NO_EFFECTS_V1
            or evidence_receipt_ref not in gate.receipt_lineage_refs
            or any(epoch not in gate.source_epoch_refs for epoch in evidence.source_epoch_refs)
            or not evidence.observed_at
            <= request.context.as_of
            <= evidence.valid_until
        ):
            raise OwnerAdapterError(
                ReasonCode.OWNER_DATA_MALFORMED,
                "available F evidence does not retain canonical read-only custody",
            )

    candidate_started = local_duration_now_ns()
    mode_snapshot_result = evaluate_mode_snapshot_preconstruction_gate(
        gate,
        latency_measurement_ref=measurement_ref,
    )
    stage_values["snapshot_candidate_resolution_ns"] += (
        local_duration_now_ns() - candidate_started
    )
    inputs: ModeSnapshotCandidateInputsV1 | None = None
    source_candidate_refs: tuple[str, ...] = ()
    if mode_snapshot_result is None:
        binding_started = local_duration_now_ns()
        owner_projections = self.mode_snapshot_projection_bundle
        if type(owner_projections) is not PreloadedOwnerProjectionBundleV1:
            raise OwnerAdapterError(
                ReasonCode.OWNER_DATA_MISSING,
                "nonterminal D enrichment requires one preloaded owner-projection bundle",
            )
        inputs = resolver.enrich_mode_snapshot_candidate(
            request,
            capability_decision,
            gate,
            owner_projections,
        )
        stage_values["parameter_and_source_binding_ns"] += (
            local_duration_now_ns() - binding_started
        )
        if type(inputs) is not ModeSnapshotCandidateInputsV1 or (
            inputs.request_id != gate.request_id
            or inputs.capability_decision_ref != gate.capability_decision_ref
            or inputs.context_ref != gate.context_ref
            or inputs.evidence_reference is not gate.evidence_reference
            or inputs.kill_submit_state is not gate.kill_submit_state
        ):
            raise ContractValidationError(
                ReasonCode.IDENTITY_OR_VERSION_UNRESOLVED,
                "D enriched inputs do not preserve the exact early gate identity",
            )
        validation_started = local_duration_now_ns()
        _validate_d_proposed_specification(request, inputs)
        source_candidate_refs = request.source_candidate_refs
        usage = ResourceUsageV1(
            input_cardinality=len(request.proposed_specification.fields),
            input_bytes=sum(
                len(field.name) + len(str(field.value))
                for field in request.proposed_specification.fields
            ),
            dependency_depth=len(inputs.formula_spec_refs),
            bootstrap_repetitions=0,
            concurrency=1,
        )
        if validate_resource_bounds(usage, self.resource_bounds_profile):
            raise ContractValidationError(
                ReasonCode.RESOURCE_BOUND_EXCEEDED,
                "D proposal body exceeds the exact owner-supplied resource bounds",
            )
        stage_values["request_validation_ns"] += (
            local_duration_now_ns() - validation_started
        )
        inputs = replace(
            inputs,
            latency_profile_present=self.latency_budget_profile is not None,
            latency_measurement_ref_or_explicit_absence=measurement_ref,
        )
        candidate_started = local_duration_now_ns()
        mode_snapshot_result = evaluate_mode_snapshot_candidate(inputs)
        stage_values["snapshot_candidate_resolution_ns"] += (
            local_duration_now_ns() - candidate_started
        )

    output_started = local_duration_now_ns()
    if type(mode_snapshot_result) is not ModeSnapshotCandidateProposalResultV1:
        raise ContractValidationError(
            ReasonCode.CONTRACT_OR_TYPE_INVALID,
            "D policy returned no exact typed proposal result",
        )
    stage_values["output_validation_ns"] += (
        local_duration_now_ns() - output_started
    )

    def build_measurement(
        result: ModeSnapshotCandidateProposalResultV1,
    ) -> LatencyMeasurementV1:
        decision = result.mode_snapshot_decision
        return build_latency_measurement(
            measurement_ref=measurement_ref,
            stage_values_ns=stage_values,
            labels=LatencyMeasurementLabelsV1(
                cold_or_warm="WARM",
                concurrency_level=1,
                platform_profile_id=(
                    self.latency_budget_profile.profile_id
                    if self.latency_budget_profile is not None
                    else "EXPLICIT_ABSENCE"
                ),
                operation_id=request.operation_name,
                success_or_blocker=decision.allow_candidate_state.value,
                fallback_used=(
                    decision.fallback_route
                    not in {"CONTINUE_NO_EFFECT", "RETURN_DECISION_NO_EFFECT"}
                ),
            ),
            rejection_count=(
                0
                if decision.allow_candidate_state.value == "ELIGIBLE_NOT_ACTIVATED"
                else 1
            ),
        )

    def build_surfaces(
        result: ModeSnapshotCandidateProposalResultV1,
    ) -> ModeSnapshotCandidateProposalResultV1:
        projection = None
        if inputs is not None:
            projection_adapter = self.mode_snapshot_owner_projection_adapter
            owner_projections = self.mode_snapshot_projection_bundle
            if (
                projection_adapter is None
                or not isinstance(
                    projection_adapter,
                    ModeSnapshotOwnerProjectionProtocolV1,
                )
                or type(owner_projections) is not PreloadedOwnerProjectionBundleV1
            ):
                raise OwnerAdapterError(
                    ReasonCode.OWNER_DATA_MISSING,
                    "D final projection requires the injected adapter and preloaded bundle",
                )
            owner_started = local_duration_now_ns()
            projection = projection_adapter.project_mode_snapshot(
                result.mode_snapshot_decision,
                inputs.evidence_reference,
                inputs.kill_submit_state,
                snapshot_version=inputs.candidate_version,
                svc_view=owner_projections.svc,
            )
            stage_values["owner_projection_ns"] += (
                local_duration_now_ns() - owner_started
            )
            result = replace(
                result,
                owner_projection_or_explicit_absence=projection,
            )
        receipt_started = local_duration_now_ns()
        control_receipts = materialize_mode_snapshot_control_receipts(
            result,
            parameter_value_refs=(inputs.parameter_value_refs if inputs is not None else ()),
            effective_at=request.requested_at,
            recorded_at=request.requested_at,
            traceparent=request.traceparent,
            tracestate=request.tracestate,
        )
        stage_values["receipt_materialization_ns"] += (
            local_duration_now_ns() - receipt_started
        )
        return replace(
            result,
            control_receipt_refs=tuple(row.record_id for row in control_receipts),
            control_receipt_proposals=control_receipts,
        )

    # Pass 1: every executed stage, including projection and receipts, is complete.
    mode_snapshot_result = build_surfaces(mode_snapshot_result)
    measurement = build_measurement(mode_snapshot_result)
    early_terminal = inputs is None
    latency_decision = evaluate_latency_profile(
        measurement,
        self.latency_budget_profile,
    )
    latency_already_terminal = ReasonCode.LATENCY_PROFILE_REQUIRED in (
        mode_snapshot_result.mode_snapshot_decision.reason_codes
    )
    if (
        not early_terminal
        and latency_decision.promotion_sensitive_allow_blocked
        and not latency_already_terminal
    ):
        # Pass 2: preserve the executed build/validation rows and replace only
        # the final decision transition before rebuilding its surfaces once.
        candidate_started = local_duration_now_ns()
        mode_snapshot_result = finalize_mode_snapshot_latency_block(
            mode_snapshot_result
        )
        stage_values["snapshot_candidate_resolution_ns"] += (
            local_duration_now_ns() - candidate_started
        )
        output_started = local_duration_now_ns()
        if type(mode_snapshot_result) is not ModeSnapshotCandidateProposalResultV1:
            raise ContractValidationError(
                ReasonCode.CONTRACT_OR_TYPE_INVALID,
                "latency finalization returned no exact typed proposal result",
            )
        stage_values["output_validation_ns"] += (
            local_duration_now_ns() - output_started
        )
        mode_snapshot_result = build_surfaces(mode_snapshot_result)
        measurement = build_measurement(mode_snapshot_result)

    mode_snapshot_result = replace(
        mode_snapshot_result,
        latency_measurement_or_explicit_absence=measurement,
    )
    control_receipts = mode_snapshot_result.control_receipt_proposals
    if (
        self.persistence_adapter is not None
        and self.persistence_adapter.availability
        is PersistenceAvailabilityV1.AVAILABLE_REFERENCE
    ):
        transaction = self.persistence_adapter.begin_transaction()
        try:
            for row in control_receipts:
                self.persistence_adapter.insert_receipt_record(transaction, row)
            transaction.commit()
        except ComputationControlPlaneError:
            transaction.rollback()
            raise
        if any(
            self.persistence_adapter.get_record(row.record_id) != row
            for row in control_receipts
        ):
            raise ContractValidationError(
                ReasonCode.PERSISTENCE_CONFLICT,
                "persisted D control receipt is not exactly resolvable",
            )

    control_refs = mode_snapshot_result.control_receipt_refs
    decision = mode_snapshot_result.mode_snapshot_decision
    succeeded = decision.allow_candidate_state.value == "ELIGIBLE_NOT_ACTIVATED"
    blocker = () if succeeded else (
        OperationBlockerCodeV1.EVIDENCE_REFERENCE_UNAVAILABLE
        if decision.allow_candidate_state.value == "EVIDENCE_UNAVAILABLE"
        else OperationBlockerCodeV1.KILL_OR_SUBMIT_DISABLED
        if decision.reason_codes[0]
        in {ReasonCode.KILL_OR_SUBMIT_DISABLED, ReasonCode.KILL_SUBMIT_DISABLED_OR_SAFETY_BLOCK}
        else OperationBlockerCodeV1.LATENCY_PROFILE_REQUIRED
        if ReasonCode.LATENCY_PROFILE_REQUIRED in decision.reason_codes
        else OperationBlockerCodeV1.MODE_SNAPSHOT_BLOCKED,
    )
    proposal = CandidateProposalV1(
        **_result_common(
            request,
            terminal_route=decision.fallback_route,
            evidence_refs=(
                *source_candidate_refs,
                *control_refs,
                measurement.measurement_ref,
            ),
        ),
        candidate_id=(
            mode_snapshot_result.snapshot_transition_proposal.target_candidate_ref
        ),
        proposal_state=decision.allow_candidate_state.value,
        mode_snapshot_result=mode_snapshot_result,
    )
    return SubmitCandidateProposalResponseV1(
        **_common_response(
            request,
            status=(
                OperationStatusV1.SUCCEEDED
                if succeeded
                else OperationStatusV1.BLOCKED
            ),
            blocker_codes=blocker,
            receipt_refs=(*control_refs, measurement.measurement_ref),
        ),
        proposal=proposal,
    )

@dataclass(frozen=True, slots=True)
class QKUComputationControlPlaneV1:
    """One bounded service; it owns no provider, private state, LLM, or QPU."""

    owner_registry: CanonicalOwnerPacketRegistryV1
    agent_capability_resolver: AgentCapabilityAdmissionProtocolV1
    identity_adapter: RP5CIdentityAdapterV1 | None = None
    persistence_adapter: PersistenceAdapterV1 | None = None
    mode_snapshot_input_resolver: ModeSnapshotCandidateInputProtocolV1 | None = None
    mode_snapshot_owner_projection_adapter: ModeSnapshotOwnerProjectionProtocolV1 | None = None
    mode_snapshot_projection_bundle: PreloadedOwnerProjectionBundleV1 | None = None
    latency_budget_profile: LatencyBudgetProfileV1 | None = None
    resource_bounds_profile: ResourceBoundsProfileV1 | None = None
    replay_paper_cohort_compiler: ReplayPaperCohortCompilerProtocolV1 | None = None
    computation_evidence_service: ComputationEvidenceServiceProtocolV1 | None = None
    lp08_research_store: LP08ResearchStoreV1 | None = None
    selected_venue_policy_owner: SelectedVenuePolicyOwnerV2 | None = None

    def __post_init__(self) -> None:
        if self.selected_venue_policy_owner is not None and type(self.selected_venue_policy_owner) is not SelectedVenuePolicyOwnerV2:
            raise ContractValidationError(ReasonCode.INPUT_OWNER_MISMATCH, "AP2 requires the exact venue source owner")
        if not isinstance(
            self.owner_registry, CanonicalOwnerPacketRegistryV1
        ) or (
            self.identity_adapter is not None
            and not isinstance(self.identity_adapter, RP5CIdentityAdapterV1)
        ) or (
            self.persistence_adapter is not None
            and not isinstance(self.persistence_adapter, PersistenceAdapterV1)
        ) or not isinstance(
            self.agent_capability_resolver,
            AgentCapabilityAdmissionProtocolV1,
        ) or (
            self.mode_snapshot_input_resolver is not None
            and not isinstance(
                self.mode_snapshot_input_resolver,
                ModeSnapshotCandidateInputProtocolV1,
            )
        ) or (
            self.mode_snapshot_owner_projection_adapter is not None
            and not isinstance(
                self.mode_snapshot_owner_projection_adapter,
                ModeSnapshotOwnerProjectionProtocolV1,
            )
        ) or (
            self.mode_snapshot_projection_bundle is not None
            and type(self.mode_snapshot_projection_bundle)
            is not PreloadedOwnerProjectionBundleV1
        ) or (
            self.latency_budget_profile is not None
            and type(self.latency_budget_profile) is not LatencyBudgetProfileV1
        ) or (
            self.resource_bounds_profile is not None
            and type(self.resource_bounds_profile) is not ResourceBoundsProfileV1
        ) or (
            self.replay_paper_cohort_compiler is not None
            and not isinstance(
                self.replay_paper_cohort_compiler,
                ReplayPaperCohortCompilerProtocolV1,
            )
        ) or (
            self.computation_evidence_service is not None
            and not isinstance(
                self.computation_evidence_service,
                ComputationEvidenceServiceProtocolV1,
            )
        ) or (
            self.computation_evidence_service is not None
            and self.mode_snapshot_input_resolver is not None
            and self.mode_snapshot_input_resolver.canonical_f_evidence_owner
            is not self.computation_evidence_service
        ):
            raise ContractValidationError(
                ReasonCode.INVALID_CONTRACT,
                "service requires canonical packets and one typed admission owner",
            )
        if self.lp08_research_store is not None:
            from .agent_policy import AgentCapabilityResolverV1

            if (type(self.lp08_research_store) is not LP08ResearchStoreV1
                    or type(self.agent_capability_resolver) is not AgentCapabilityResolverV1):
                raise ContractValidationError(
                    ReasonCode.INVALID_CONTRACT, "LP08 requires its original research store and exact admission owner",
                )
            self.lp08_research_store._bind_qku_v1(self)

    @_finalize_public_operation_v1
    def resolve_identity(
        self, request: ResolveIdentityRequestV1
    ) -> ResolveIdentityResponseV1:
        _admit_agent_request(self, request)
        fields = {field.name: field.value for field in request.identity_query.fields}
        selectors = tuple(
            name
            for name in ("math_spec_id", "component_id", "formula_id", "qku_id")
            if name in fields
        )
        identity_ref = ""
        evidence_refs: tuple[str, ...] = ()
        if len(selectors) == 1 and selectors[0] in {
            "math_spec_id",
            "component_id",
        }:
            candidate = fields[selectors[0]]
            if isinstance(candidate, str) and candidate in CURRENT_IMPLEMENTATION_REGISTRY:
                identity_ref = candidate
                evidence_refs = (
                    CURRENT_IMPLEMENTATION_REGISTRY[
                        candidate
                    ].contract.implementation_id,
                )
        elif len(selectors) == 1 and self.identity_adapter is not None:
            selector = selectors[0]
            candidate = fields[selector]
            if isinstance(candidate, str):
                try:
                    view = (
                        self.identity_adapter.get_formula(candidate)
                        if selector == "formula_id"
                        else self.identity_adapter.get_qku(candidate)
                    )
                except OwnerAdapterError:
                    pass
                else:
                    identity_ref = view.identity_row_id
                    evidence_refs = (view.identity_row_id,)
        if not identity_ref:
            blocker = OperationBlockerCodeV1.IDENTITY_UNVERIFIED
            result = IdentityResolutionV1(
                **_result_common(
                    request,
                    terminal_route="IDENTITY_OWNER_REVIEW",
                )
            )
            return ResolveIdentityResponseV1(
                **_common_response(
                    request,
                    status=OperationStatusV1.REJECTED,
                    blocker_codes=(blocker,),
                ),
                identity_resolution=result,
            )
        result = IdentityResolutionV1(
            **_result_common(
                request,
                terminal_route="RETURN_CANONICAL_IDENTITY_VIEW",
                evidence_refs=evidence_refs,
            ),
            identity_ref=identity_ref,
        )
        return ResolveIdentityResponseV1(
            **_common_response(
                request,
                status=OperationStatusV1.SUCCEEDED,
                receipt_refs=evidence_refs,
            ),
            identity_resolution=result,
        )

    @_finalize_public_operation_v1
    def resolve_contextual_computability(
        self, request: ResolveContextualComputabilityRequestV1
    ) -> ResolveContextualComputabilityResponseV1:
        _admit_agent_request(self, request)
        context = request.context
        assert isinstance(context, ComputationExecutionContextV1)
        context_admission_blocker = None
        stack_admission_blocker = None
        selected_stack_id = context.dependency_graph_id
        ordered_component_ids = (request.component_id,)
        if selected_stack_id in REGISTERED_FORMULA_STACKS:
            ordered_component_ids = REGISTERED_FORMULA_STACKS[
                selected_stack_id
            ].component_ids
        try:
            _admit_computation_plan(
                execution_context=context,
                ordered_component_ids=ordered_component_ids,
                selected_stack_id=selected_stack_id,
            )
        except EXPECTED_PUBLIC_OPERATION_ERRORS as exc:
            (
                context_admission_blocker,
                stack_admission_blocker,
            ) = _contextual_admission_blockers(exc)
        snapshot = FrozenContextualComputabilityResolverV1.resolve(
            request.component_id,
            context=context,
            owner_registry=self.owner_registry,
            required_stack_id=selected_stack_id,
            context_admission_blocker=context_admission_blocker,
            stack_admission_blocker=stack_admission_blocker,
        )
        states = {
            state.state: state
            for state in (
                snapshot.resolution.specification,
                snapshot.resolution.fixture,
                snapshot.resolution.context,
                snapshot.resolution.stack,
            )
        }
        blockers = tuple(
            dict.fromkeys(
                _COMPUTABILITY_TO_OPERATION_BLOCKER.get(
                    blocker, OperationBlockerCodeV1.CONTEXT_BINDING_INVALID
                )
                for required in request.required_computability_classes
                for blocker in states[required].blocker_codes
            )
        )
        status = (
            OperationStatusV1.SUCCEEDED
            if not blockers
            else OperationStatusV1.BLOCKED
        )
        return ResolveContextualComputabilityResponseV1(
            **_common_response(
                request,
                status=status,
                blocker_codes=blockers,
                receipt_refs=snapshot.receipt_refs,
            ),
            computability=snapshot.resolution,
        )

    @_finalize_public_operation_v1
    def resolve_applicable_stack(
        self, request: ResolveApplicableStackRequestV1
    ) -> ResolveApplicableStackResponseV1:
        _admit_agent_request(self, request)
        component_ids = tuple(request.required_launch_roles)
        try:
            context = request.context
            assert isinstance(context, ComputationExecutionContextV1)
            if context.dependency_graph_id is None:
                raise StackResolutionError(
                    ReasonCode.NO_APPLICABLE_STACK,
                    "applicable-stack resolution requires a selected graph",
                )
            _admit_computation_plan(
                execution_context=context,
                ordered_component_ids=component_ids,
                selected_stack_id=context.dependency_graph_id,
            )
            stack = ApplicableStackResolverV1.resolve(
                stack_id=context.dependency_graph_id,
                stack_version=context.dependency_graph_version or "",
                component_ids=component_ids,
            )
        except EXPECTED_PUBLIC_OPERATION_ERRORS as exc:
            disposition = PublicFallbackBoundaryV1.translate(exc)
            result = StackResolutionV1(
                **_result_common(
                    request,
                    terminal_route=disposition.terminal_route,
                    evidence_refs=(disposition.reason_code,),
                )
            )
            return ResolveApplicableStackResponseV1(
                **_common_response(
                    request,
                    status=disposition.status,
                    blocker_codes=(disposition.blocker_code,),
                    receipt_refs=(disposition.reason_code,),
                ),
                stack_resolution=result,
            )
        result = StackResolutionV1(
            **_result_common(
                request,
                terminal_route="EXACT_REGISTERED_STACK",
                evidence_refs=(stack.data_edge_id,),
            ),
            stack_id=stack.stack_id,
            component_ids=stack.component_ids,
            dependency_receipt_refs=(stack.data_edge_id,),
        )
        return ResolveApplicableStackResponseV1(
            **_common_response(request, status=OperationStatusV1.SUCCEEDED),
            stack_resolution=result,
        )

    @_finalize_public_operation_v1
    def resolve_required_inputs(
        self, request: ResolveRequiredInputsRequestV1
    ) -> ResolveRequiredInputsResponseV1:
        _admit_agent_request(self, request)
        names: list[str] = []
        packet_refs: list[str] = []
        receipt_refs: list[str] = []
        try:
            context = request.context
            assert isinstance(context, ComputationExecutionContextV1)
            _admit_computation_plan(
                execution_context=context,
                ordered_component_ids=request.component_ids,
                selected_stack_id=None,
            )
            for component_id in request.component_ids:
                resolved = FormulaInputResolverV1.resolve(
                    component_id,
                    context=context,
                    owner_registry=self.owner_registry,
                )
                names.extend(
                    f"{component_id}.{row.input_name}" for row in resolved.inputs
                )
                packet_refs.extend(resolved.packet_refs)
                receipt_refs.extend(resolved.receipt_refs)
        except EXPECTED_PUBLIC_OPERATION_ERRORS as exc:
            disposition = PublicFallbackBoundaryV1.translate(exc)
            result = InputResolutionV1(
                **_result_common(
                    request,
                    terminal_route=disposition.terminal_route,
                    evidence_refs=(disposition.reason_code,),
                ),
                component_ids=request.component_ids,
            )
            return ResolveRequiredInputsResponseV1(
                **_common_response(
                    request,
                    status=disposition.status,
                    blocker_codes=(disposition.blocker_code,),
                    receipt_refs=(disposition.reason_code,),
                ),
                input_resolution=result,
            )
        result = InputResolutionV1(
            **_result_common(
                request,
                terminal_route="EXACT_OWNER_INPUTS_RESOLVED",
                evidence_refs=tuple(dict.fromkeys(receipt_refs)),
            ),
            component_ids=request.component_ids,
            resolved_input_names=tuple(names),
            owner_packet_refs=tuple(dict.fromkeys(packet_refs)),
        )
        return ResolveRequiredInputsResponseV1(
            **_common_response(
                request,
                status=OperationStatusV1.SUCCEEDED,
                receipt_refs=tuple(dict.fromkeys(receipt_refs)),
            ),
            input_resolution=result,
        )

    @_finalize_public_operation_v1
    def compute_component(
        self, request: ComputeComponentRequestV1
    ) -> ComputeComponentResponseV1:
        admission = _admit_agent_request(self, request)
        research_ref = None
        attempt = None
        store = self.lp08_research_store
        try:
            research_decision = original = None
            if store is not None:
                started_ns = local_duration_now_ns()
                research_decision, original = _prepare_lp08_compute_policy_v1(self, request, admission)
            _require_public_compute_policy_v1()
            context = request.context
            assert isinstance(context, ComputationExecutionContextV1)
            _admit_computation_plan(
                execution_context=context,
                ordered_component_ids=(request.component_id,),
                selected_stack_id=None,
            )
            if request.component_id not in CURRENT_IMPLEMENTATION_REGISTRY:
                raise ContractValidationError(
                    ReasonCode.UNKNOWN_IMPLEMENTATION,
                    f"unknown registered component: {request.component_id}",
                )
            schema = CURRENT_NAMED_OUTPUT_CONTRACTS[request.component_id]
            if request.expected_output_schema_ref != schema.schema_id:
                raise ContractValidationError(
                    ReasonCode.OUTPUT_SCHEMA_MISMATCH,
                    "requested output schema differs from the frozen formula schema",
                )
            resolved = FormulaInputResolverV1.resolve(
                request.component_id,
                context=context,
                owner_registry=self.owner_registry,
                caller_assertions=_assertions(request.input_values),
            )
            cached_value = None
            if research_decision is not None:
                if original is None:
                    raise InputAuthorityError(ReasonCode.INPUT_OWNER_MISSING, "LP08 original matched ancestors are absent")
                dependencies = _PUBLIC_RESPONSE_DEPENDENCIES_V1.get()
                research_ref, cached_value, attempt = store._component_lease_v1(
                    self, request, admission, resolved, tuple(dependencies.values()), research_decision,
                    matched=original, precompute_lock=_PUBLIC_MATCHED_COMPUTE_V1.get()[0].input_lock_id,
                    started_ns=started_ns,
                )
            if cached_value is None:
                if original is not None:
                    store._recheck_lp08_match_v1(research_decision, original, validate_parents=True)
                    store._require_lp08_compute_elapsed_v1(started_ns)
                invoke = invoke_current_formula if request.component_id == "MATH-39" else invoke_formula_v34
                value = invoke(request.component_id, resolved.authoritative_values)
            else:
                from decimal import Decimal
                value = Decimal(cached_value)
            output = _frozen_output(
                request.component_id,
                value,
                execution_context=context,
                receipt_refs=resolved.receipt_refs,
            )
            if attempt is not None:
                store._complete_component_v1(self, attempt, value, output)
        except EXPECTED_PUBLIC_OPERATION_ERRORS as exc:
            return _blocked_component(request, exc)
        finally:
            if attempt is not None:
                store._abandon_component_v1(attempt)
        refs = resolved.receipt_refs if research_ref is None else (*resolved.receipt_refs, research_ref)
        result = ComponentResultV1(
            **_result_common(
                request,
                terminal_route="DETERMINISTIC_COMPONENT_RESULT",
                evidence_refs=refs,
            ),
            component_id=request.component_id,
            formula_output=output,
        )
        return ComputeComponentResponseV1(
            **_common_response(
                request,
                status=OperationStatusV1.SUCCEEDED,
                receipt_refs=refs,
            ),
            component_result=result,
        )

    @_finalize_public_operation_v1
    def compute_stack(
        self, request: ComputeStackRequestV1
    ) -> ComputeStackResponseV1:
        _admit_agent_request(self, request)
        try:
            _require_public_compute_policy_v1()
        except EXPECTED_PUBLIC_OPERATION_ERRORS as exc:
            if type(request) is ComputeTerminalProbabilityStackRequestV2:
                return _terminal_probability_abstention(request, exc, model=None, gate="AP2_PRECOMPUTE")
            return _blocked_stack(request, exc)
        if type(request) is ComputeTerminalProbabilityStackRequestV2:
            return _compute_terminal_probability_stack(self, request)
        try:
            context = request.context
            assert isinstance(context, ComputationExecutionContextV1)
            _admit_computation_plan(
                execution_context=context,
                ordered_component_ids=request.component_ids,
                selected_stack_id=request.stack_id,
            )
            assertions = _assertions(request.input_values)
            assertions_by_math: dict[str, dict[str, object]] = {
                component_id: {} for component_id in request.component_ids
            }
            for name, value in assertions.items():
                if "." not in name:
                    raise ContractValidationError(
                        ReasonCode.INVALID_CONTRACT,
                        "stack assertions must use MATH-ID.input_name keys",
                    )
                component_id, input_name = name.split(".", 1)
                if component_id not in assertions_by_math:
                    raise ContractValidationError(
                        ReasonCode.INVALID_CONTRACT,
                        f"stack assertion names unknown component {component_id}",
                    )
                assertions_by_math[component_id][input_name] = value
            execution = ApplicableStackResolverV1.execute(
                stack_id=request.stack_id,
                component_ids=request.component_ids,
                context=context,
                owner_registry=self.owner_registry,
                caller_assertions_by_math_id=MappingProxyType(
                    {
                        key: MappingProxyType(value)
                        for key, value in assertions_by_math.items()
                    }
                ),
            )
            outputs = tuple(
                _frozen_output(
                    component_id,
                    value,
                    execution_context=context,
                    receipt_refs=resolution.receipt_refs,
                )
                for component_id, value, resolution in zip(
                    request.component_ids,
                    execution.component_outputs,
                    execution.component_inputs,
                    strict=True,
                )
            )
        except EXPECTED_PUBLIC_OPERATION_ERRORS as exc:
            return _blocked_stack(request, exc)
        result = StackResultV1(
            **_result_common(
                request,
                terminal_route="DETERMINISTIC_DEPENDENCY_CLOSED_STACK_RESULT",
                evidence_refs=execution.receipt_refs,
            ),
            stack_id=request.stack_id,
            component_outputs=outputs,
            conversion_receipt_refs=(
                execution.conversion_receipt.receipt_id,
                execution.propagation_receipt.receipt_id,
            ),
        )
        return ComputeStackResponseV1(
            **_common_response(
                request,
                status=OperationStatusV1.SUCCEEDED,
                receipt_refs=execution.receipt_refs,
            ),
            stack_result=result,
        )

    @_finalize_public_operation_v1
    def compare_with_no_trade(
        self, request: CompareWithNoTradeRequestV1
    ) -> CompareWithNoTradeResponseV1:
        admission = _admit_agent_request(self, request)
        if type(request) is CompareWithNoTradeRequestV1 and request.comparison_basis == STAGE1_PORTFOLIO_ECONOMICS_BASIS_V1:
            return _portfolio_economics_no_trade_v1(self, request, admission)
        result = NoTradeComparisonV1(
            **_result_common(
                request,
                terminal_route="PRETRADE1_NO_TRADE_COMPARATOR_REQUIRED",
            ),
            comparison_basis=request.comparison_basis,
            downstream_blocker_ref="PRETRADE1::NO_TRADE_COMPARISON",
        )
        return CompareWithNoTradeResponseV1(
            **_common_response(
                request,
                status=OperationStatusV1.BLOCKED,
                blocker_codes=(OperationBlockerCodeV1.DEPENDENCY_UNRESOLVED,),
            ),
            comparison=result,
        )

    @_finalize_public_operation_v1
    def evaluate_trade_plan(
        self, request: EvaluateTradePlanRequestV1
    ) -> EvaluateTradePlanResponseV1:
        _admit_agent_request(self, request)
        result = TradePlanEvaluationV1(
            **_result_common(
                request,
                terminal_route="PRETRADE1_EVALUATION_REQUIRED",
            ),
            downstream_blocker_ref=(
                f"PRETRADE1::{request.trade_plan_candidate_id}"
            ),
        )
        return EvaluateTradePlanResponseV1(
            **_common_response(
                request,
                status=OperationStatusV1.BLOCKED,
                blocker_codes=(OperationBlockerCodeV1.DEPENDENCY_UNRESOLVED,),
            ),
            evaluation=result,
        )

    @_finalize_public_operation_v1
    def get_snapshot_view(
        self, request: GetSnapshotViewRequestV1
    ) -> GetSnapshotViewResponseV1:
        _admit_agent_request(self, request)
        try:
            packet = self.owner_registry.packet_by_id(request.snapshot_id)
            _admit_public_packet_custody_v1(registry=self.owner_registry, packet=packet, context=request.context)
        except InputAuthorityError as exc:
            disposition = PublicFallbackBoundaryV1.translate(exc)
            result = SnapshotViewV1(
                **_result_common(
                    request, terminal_route=disposition.terminal_route
                ),
                snapshot_id=request.snapshot_id,
                view_class=request.view_class,
            )
            return GetSnapshotViewResponseV1(
                **_common_response(
                    request,
                    status=disposition.status,
                    blocker_codes=(disposition.blocker_code,),
                ),
                snapshot_view=result,
            )
        result = SnapshotViewV1(
            **_result_common(
                request,
                terminal_route="READ_ONLY_OWNER_PACKET_VIEW",
                evidence_refs=(packet.producer_receipt_id,),
            ),
            snapshot_id=packet.packet_id,
            view_class=request.view_class,
        )
        return GetSnapshotViewResponseV1(
            **_common_response(
                request,
                status=OperationStatusV1.SUCCEEDED,
                receipt_refs=(packet.producer_receipt_id,),
            ),
            snapshot_view=result,
        )

    @_finalize_public_operation_v1
    def explain_resolution(
        self, request: ExplainResolutionRequestV1
    ) -> ExplainResolutionResponseV1:
        _admit_agent_request(self, request)
        result = ResolutionExplanationV1(
            **_result_common(
                request,
                terminal_route="READ_ONLY_RESOLUTION_RECEIPT_PROJECTION",
                evidence_refs=(request.resolution_receipt_id,),
            ),
            next_safe_route="FOLLOW_TYPED_RECEIPT_TERMINAL_ROUTE",
        )
        return ExplainResolutionResponseV1(
            **_common_response(request, status=OperationStatusV1.SUCCEEDED),
            explanation=result,
        )

    @_finalize_public_operation_v1
    def submit_candidate_proposal(
        self, request: SubmitCandidateProposalRequestV1
    ) -> SubmitCandidateProposalResponseV1:
        admission_started = local_duration_now_ns()
        capability_decision = _admit_agent_request(self, request)
        admission_ns = local_duration_now_ns() - admission_started
        # The candidate discriminator is deliberately read only after the
        # mandatory central ST12-E admission above.
        if request.candidate_kind == "LP08_RESEARCH_SCAN":
            if self.lp08_research_store is None:
                raise InputAuthorityError(ReasonCode.INPUT_OWNER_MISSING, "LP08 scanner requires enrolled custody")
            scan = self.lp08_research_store._scan_admitted_v1(self, request, capability_decision)
            refs = (scan.terminal_readback_ref, *scan.policy.root_refs)
            status = OperationStatusV1.BLOCKED if scan.reason_codes else OperationStatusV1.SUCCEEDED
            return SubmitCandidateProposalResponseV1(
                **_common_response(
                    request, status=status, receipt_refs=refs,
                    blocker_codes=(OperationBlockerCodeV1.DEPENDENCY_UNRESOLVED,) if scan.reason_codes else (),
                ),
                proposal=CandidateProposalV1(
                    **_result_common(request, terminal_route="LP08_SCANNER_RETAINED_RESEARCH_ONLY", evidence_refs=refs),
                    candidate_id=scan.candidate_ref,
                    proposal_state="RESEARCH_ABSTAINED" if scan.reason_codes else "RESEARCH_ONLY",
                ),
            )

        if request.candidate_kind == "LP08_OWNER_THESIS":
            if self.lp08_research_store is None:
                raise InputAuthorityError(ReasonCode.INPUT_OWNER_MISSING, "LP08 proposal requires an enrolled original handoff")
            candidate, delivery, terminal, roots, policy, economic, current_owner_state = self.lp08_research_store._proposal_v1(
                self, request, capability_decision,
            )
            refs = tuple(ref for ref in (terminal, *roots, delivery) if ref is not None)
            response = SubmitCandidateProposalResponseV1(
                **_common_response(request, status=OperationStatusV1.SUCCEEDED if delivery else OperationStatusV1.BLOCKED,
                                   blocker_codes=() if delivery else (OperationBlockerCodeV1.DEPENDENCY_UNRESOLVED,),
                                   receipt_refs=refs),
                proposal=CandidateProposalV1(
                    **_result_common(request, terminal_route="SVC1_RESEARCH_DELIVERY_AVAILABLE" if delivery
                                     else "RESEARCH_PROPOSAL_ABSTAINED", evidence_refs=refs),
                    candidate_id=candidate, proposal_state="RESEARCH_DELIVERY_AVAILABLE" if delivery else "RESEARCH_ABSTAINED",
                ),
            )
            projection = (response, policy, economic, current_owner_state)
            return _release_public_response_v1(response, (), (), ap2_projection=projection)
        if request.candidate_kind == MODE_SNAPSHOT_CANDIDATE_KIND:
            return _submit_mode_snapshot_candidate(
                self,
                request,
                capability_decision,
                admission_ns=admission_ns,
            )
        result = CandidateProposalV1(
            **_result_common(
                request,
                terminal_route="OWNER_REVIEW_QUEUE_NO_EFFECT_RECORD",
                evidence_refs=request.source_candidate_refs,
            ),
            candidate_id=f"CANDIDATE::{request.request_id}",
        )
        return SubmitCandidateProposalResponseV1(
            **_common_response(request, status=OperationStatusV1.SUCCEEDED),
            proposal=result,
        )

    @_finalize_public_operation_v1
    def request_materialization_work_order(
        self, request: RequestMaterializationWorkOrderRequestV1
    ) -> RequestMaterializationWorkOrderResponseV1:
        _admit_agent_request(self, request)
        result = MaterializationWorkOrderV1(
            **_result_common(
                request,
                terminal_route="OWNER_WORK_QUEUE_NO_EFFECT_RECORD",
                evidence_refs=request.missing_contract_ids,
            ),
            work_order_id=f"WORK_ORDER::{request.request_id}",
            requested_owner=request.requested_owner,
        )
        return RequestMaterializationWorkOrderResponseV1(
            **_common_response(request, status=OperationStatusV1.SUCCEEDED),
            work_order=result,
        )

    @_finalize_public_operation_v1
    def compile_replay_paper_cohort(
        self, request: CompileReplayPaperCohortRequestV1
    ) -> CompileReplayPaperCohortResponseV1:
        """ST10-OP::13: admit before materializing one no-effect cohort."""

        _admit_agent_request(self, request)
        _require_public_compute_policy_v1()
        compiler = self.replay_paper_cohort_compiler
        if not isinstance(compiler, ReplayPaperCohortCompilerProtocolV1):
            raise InputAuthorityError(
                ReasonCode.INPUT_OWNER_MISSING,
                "OP13 requires the injected canonical cohort compiler",
            )
        compilation = compiler.compile(request)
        refs = (
            f"ST12F-RECEIPT::{compilation.compilation_id}::COHORT_COMPILATION",
            f"ST12F-RECEIPT::{compilation.input_lock_id}::INPUT_LOCK",
        )
        result = ReplayPaperCohortCompilationV1(
            **_result_common(
                request,
                terminal_route="COHORT_CONTRACT_COMPILED_NO_EXECUTION",
                evidence_refs=refs,
            )
        )
        return CompileReplayPaperCohortResponseV1(
            **_common_response(
                request,
                status=OperationStatusV1.SUCCEEDED,
                receipt_refs=refs,
            ),
            cohort_compilation=result,
        )

    @_finalize_public_operation_v1
    def register_replay_paper_result(
        self, request: RegisterReplayPaperResultRequestV1
    ) -> RegisterReplayPaperResultResponseV1:
        """ST10-OP::14: admit before retaining one pre-existing lane packet."""

        _admit_agent_request(self, request)
        evidence_service = self.computation_evidence_service
        if not isinstance(evidence_service, ComputationEvidenceServiceProtocolV1):
            raise InputAuthorityError(
                ReasonCode.INPUT_OWNER_MISSING,
                "OP14 requires the injected canonical evidence service",
            )
        if type(_PUBLIC_OPERATION_ADMITTED_V1.get()) is tuple:
            refs = _read_existing_public_lane_result_v1(evidence_service, request)
        else:
            outcome = evidence_service.register_result(request)
            refs = outcome.receipt_refs
        result = ReplayPaperResultRegistrationV1(
            **_result_common(
                request,
                terminal_route=f"{request.lane}_RESULT_REGISTERED_NO_EXECUTION",
                evidence_refs=refs,
            )
        )
        return RegisterReplayPaperResultResponseV1(
            **_common_response(
                request,
                status=OperationStatusV1.SUCCEEDED,
                receipt_refs=refs,
            ),
            registration=result,
        )

    @_finalize_public_operation_v1
    def build_evidence_bundle(
        self, request: BuildEvidenceBundleRequestV1
    ) -> BuildEvidenceBundleResponseV1:
        """ST10-OP::15: admit before building one immutable bundle version."""

        _admit_agent_request(self, request)
        evidence_service = self.computation_evidence_service
        if not isinstance(evidence_service, ComputationEvidenceServiceProtocolV1):
            raise InputAuthorityError(
                ReasonCode.INPUT_OWNER_MISSING,
                "OP15 requires the injected canonical evidence service",
            )
        _require_public_compute_policy_v1()
        outcome = evidence_service.build_bundle(request)
        bundle = outcome.evidence_bundle
        refs = outcome.receipt_refs
        result = EvidenceBundleResultV1(
            **_result_common(
                request,
                terminal_route=bundle.terminal_state.value,
                evidence_refs=refs,
            )
        )
        return BuildEvidenceBundleResponseV1(
            **_common_response(
                request,
                status=OperationStatusV1.SUCCEEDED,
                receipt_refs=refs,
            ),
            evidence_bundle=result,
        )

if len(REGISTERED_FORMULA_STACKS) != 1 or len(IMPLEMENTATION_REGISTRY) != 30:
    raise ContractValidationError(
        ReasonCode.INVALID_CONTRACT,
        "central service requires exactly 30 components and one registered stack",
    )
