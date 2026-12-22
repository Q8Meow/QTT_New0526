from __future__ import annotations

from copy import deepcopy
from dataclasses import FrozenInstanceError, asdict, fields, replace
from datetime import timedelta
from decimal import Decimal
import json
from pathlib import Path
from types import MappingProxyType
from unittest.mock import patch

import pytest

import src.qtt.plugins as generic_plugins
import src.qtt.stage1_prediction_markets.qku_computation_control_plane as qku_control_plane
from src.qtt.plugins.contracts import (
    PluginPackageContractError,
    _canonical_package_json,
    _normalize_package_serialization_value,
)
from src.qtt.source_evidence.cross_venue_execution_normalization.taxonomy import (
    ACTIVE_STAGE1_VENUES as SOURCE_EVIDENCE_ACTIVE_STAGE1_VENUES,
)
from src.qtt.stage1_prediction_markets.capital_risk.field_map_constants import (
    ACTIVE_STAGE1_VENUES as CAPITAL_RISK_ACTIVE_STAGE1_VENUES,
)
from src.qtt.stage1_prediction_markets.credential_readiness.policy import (
    STAGE1_VENUE_IDS as CREDENTIAL_READINESS_STAGE1_VENUE_IDS,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import (
    ComputationControlPlaneError,
    ContractValidationError,
    InputAuthorityError,
    NumericDomainError,
    OwnerAdapterError,
    ReasonCode,
    SerializationSafetyError,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.implementation_registry import (
    IMPLEMENTATION_REGISTRY,
    ST12D_MATH_IMPLEMENTATION_REGISTRY,
    TRANCHE_D_NEW_IMPLEMENTATION_REGISTRY,
    compute_math_39_queue_position_estimate,
    validate_math_39_event_context,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.mode_snapshot_policy import (
    MODE_SNAPSHOT_CANDIDATE_KIND,
    PriorSnapshotCandidateV1,
    build_snapshot_transition_proposal,
    build_snapshot_candidate,
    construct_snapshot_candidate,
    evaluate_mode_snapshot_candidate,
    finalize_mode_snapshot_latency_block,
    owner_projection,
    propose_rollback,
    propose_snapshot_retirement,
    propose_snapshot_stale_or_rollback_required,
    select_prior_snapshot_candidate,
    validate_candidate_pin_identity,
    validate_snapshot_candidate,
    validate_snapshot_new_use,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.models import (
    ActivationPreconditionStateV1,
    AllowCandidateStateV1,
    ComputeComponentRequestV1,
    ExecutedModeSnapshotTransitionTraceV1,
    ImplementationVersionPinV1,
    LatencyBudgetProfileV1,
    ModeEligibilityState,
    ModeSnapshotCandidateProposalResultV1,
    NO_EFFECTS_V1,
    OperationStatusV1,
    ResourceBoundsProfileV1,
    SnapshotCandidateStateV1,
    SnapshotParameterResolutionStateV1,
    SnapshotRetirementStateV1,
    SnapshotRollbackStateV1,
    ST12FEvidenceStateV1,
    SubmitCandidateProposalRequestV1,
    TypedValueKindV1,
    TypedValueRecordV1,
    TypedValueV1,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.oracle_contracts import (
    ORACLE_BY_MATH_ID,
    ST12D_GOLDEN_VECTOR_BY_MATH_ID,
    ST12D_ORACLE_BY_MATH_ID,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.parameter_policy import (
    PARAMETER_POLICY_BY_ID,
    ST12D_PARAMETER_APPLICATION_BINDINGS,
    ST12D_PARAMETER_POLICIES,
    ST12D_SNAPSHOT_PARAMETER_BINDING_IDS,
    resolve_st12d_snapshot_parameter_values,
    resolve_st12d_value_policy_refs,
    st12d_snapshot_parameter_binding_id,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.protocols import (
    ExistingOwnerProjectionAdapterV1,
    OwnerProjectionViewV1,
    PreloadedOwnerProjectionBundleV1,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.receipts import (
    EconomicRecordTypeV1,
    ModeSnapshotControlClassV1,
    ModeSnapshotControlReceiptRecordV1,
    materialize_mode_snapshot_control_receipts,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.input_resolver import (
    CanonicalOwnerPacketRegistryV1,
    CurrentModeSnapshotInputResolverV1,
    FormulaInputResolverV1,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.bindings import (
    FORMULA_INPUT_AUTHORITY_BINDINGS,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.latency_policy import (
    STAGE_NAMES,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.service import (
    QKUComputationControlPlaneV1,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.specification import (
    FROZEN_FORMULA_REQUIREMENTS,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.stack_resolver import (
    REGISTERED_FORMULA_STACKS,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.serialization import (
    deterministic_json,
    safe_json_loads,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.plugin_adapter import (
    _qku_projection_serialization_value,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.validation import (
    ST12D_ACTUAL_CONTROL_MUTATION_CASES,
    ST12D_CLOSURE_ROWS,
    ST12D_GENERATED_PROJECTION_PATHS,
    ST12D_HISTORICAL_PATH_DISPOSITIONS,
    ST12D_SEMANTIC_TEST_ROWS,
    adjudicate_st12d_semantic_test,
    run_st12d_actual_control_mutation_case,
    st12d_acceptance_counts,
)
from tests.stage1_prediction_markets.qku_computation_control_plane.test_policy_state_matrix import (
    _audit_bundle_fixture,
    _current_owner_registry,
    _inputs,
    _transition_receipt_proposal,
)
from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_e import (
    make_resolver,
    resolve_decision,
)
from tools.build_qku_computation_control_plane import build_payload
from tools.independent_validate_qku_computation_control_plane_architecture import (
    _independent_selected_component_package_core_v1,
    _selected_component_package_failures,
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _jsonl(path: Path) -> tuple[dict[str, object], ...]:
    return tuple(
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    )


def test_snapshot_value_is_deeply_immutable_deterministic_and_exactly_pinned() -> None:
    inputs = _inputs()
    built = construct_snapshot_candidate(inputs)
    assert built.candidate_state is SnapshotCandidateStateV1.BUILT_IMMUTABLE
    assert built.reason_codes == (ReasonCode.SNAPSHOT_CANDIDATE_BUILT,)
    candidate = validate_snapshot_candidate(built, inputs)
    assert candidate.candidate_state is SnapshotCandidateStateV1.VALIDATED_NO_EFFECT
    assert candidate == build_snapshot_candidate(inputs)
    assert validate_candidate_pin_identity(candidate, inputs) == ()
    assert deterministic_json(candidate) == deterministic_json(candidate)
    assert tuple(pin.math_spec_id for pin in candidate.implementation_version_pins) == (
        "MATH-13",
        "MATH-14",
        "MATH-15",
        "MATH-39",
    )
    assert candidate.parameter_value_refs is inputs.parameter_value_refs
    assert candidate.source_epoch_refs is inputs.source_epoch_refs
    assert len(inputs.resolved_parameter_values) == 21
    assert inputs.parameter_value_refs == tuple(
        row.resolved_value_ref for row in inputs.resolved_parameter_values
    )
    assert not set(inputs.parameter_value_refs).intersection(
        row.policy_ref for row in inputs.resolved_parameter_values
    )
    with pytest.raises(FrozenInstanceError):
        candidate.activated = True  # type: ignore[misc]
    with pytest.raises(TypeError):
        candidate.parameter_value_refs[0] = "SILENT-REPIN"  # type: ignore[index]

    repinned = replace(
        built,
        parameter_policy_snapshot_ref="UNEXPECTED-LATEST",
    )
    assert validate_candidate_pin_identity(repinned, inputs) == (
        ReasonCode.SNAPSHOT_PIN_CONFLICT,
    )
    rejected = validate_snapshot_candidate(repinned, inputs)
    assert rejected.candidate_state is SnapshotCandidateStateV1.REJECTED
    assert rejected.reason_codes == (
        ReasonCode.SNAPSHOT_CANDIDATE_INVALID,
        ReasonCode.SNAPSHOT_PIN_CONFLICT,
    )
    mutated_value_receipt = replace(
        inputs.resolved_parameter_values[0],
        resolved_value_ref=(
            f"{inputs.resolved_parameter_values[0].resolved_value_ref}::MUTATED"
        ),
    )
    mutated_value_pin = replace(
        built,
        parameter_value_refs=(
            mutated_value_receipt.resolved_value_ref,
            *built.parameter_value_refs[1:],
        ),
    )
    assert validate_candidate_pin_identity(mutated_value_pin, inputs) == (
        ReasonCode.SNAPSHOT_PIN_CONFLICT,
    )
    policy_in_value_slot = replace(
        built,
        parameter_value_refs=(
            inputs.resolved_parameter_values[0].policy_ref,
            *built.parameter_value_refs[1:],
        ),
    )
    assert validate_candidate_pin_identity(policy_in_value_slot, inputs) == (
        ReasonCode.SNAPSHOT_PIN_CONFLICT,
    )

    bundle, registry = _audit_bundle_fixture()
    required_owner_parameter = "ST10-PARAM::0764"
    missing_owner_registry = CanonicalOwnerPacketRegistryV1(
        tuple(
            packet
            for packet in registry.packets
            if st12d_snapshot_parameter_binding_id(required_owner_parameter)
            not in packet.authorized_binding_ids
        )
    )
    unresolved = resolve_st12d_snapshot_parameter_values(
        context=bundle.execution_context,
        owner_registry=missing_owner_registry,
    )
    assert len(unresolved) == 21
    unavailable = next(
        row for row in unresolved if row.parameter_id == required_owner_parameter
    )
    assert unavailable.resolution_state is (
        SnapshotParameterResolutionStateV1.REQUIRED_OWNER_VALUE_UNAVAILABLE
    )
    assert unavailable.diagnostic_reason_codes == (
        ReasonCode.INPUT_OWNER_MISSING,
    )


def test_candidate_rejection_and_rollback_are_atomic_proposals_only() -> None:
    inputs = _inputs()
    current = build_snapshot_candidate(inputs)
    older = replace(
        current,
        snapshot_candidate_id="SNAPSHOT-CANDIDATE::A",
        evaluated_at=current.evaluated_at - timedelta(seconds=2),
    )
    tied_b = replace(
        current,
        snapshot_candidate_id="SNAPSHOT-CANDIDATE::B",
        evaluated_at=current.evaluated_at - timedelta(seconds=1),
    )
    tied_a = replace(tied_b, snapshot_candidate_id="SNAPSHOT-CANDIDATE::A2")
    rows = tuple(
        PriorSnapshotCandidateV1(
            candidate=candidate,
            candidate_version=candidate_version,
            retirement_state=retirement,
            independently_valid=valid,
            all_required_pins_current=pins_current,
        )
        for candidate, candidate_version, retirement, valid, pins_current in (
            (older, "SNAPSHOT-VERSION::OLDER", SnapshotRetirementStateV1.CURRENT, True, True),
            (tied_b, "SNAPSHOT-VERSION::TIED-B", SnapshotRetirementStateV1.CURRENT, True, True),
            (tied_a, "SNAPSHOT-VERSION::TIED-A2", SnapshotRetirementStateV1.CURRENT, True, True),
            (current, "SNAPSHOT-VERSION::CURRENT-RETIRED", SnapshotRetirementStateV1.RETIRED, True, True),
        )
    )
    before = deterministic_json(current)
    selected = select_prior_snapshot_candidate(rows)
    assert selected is rows[2]
    assert selected.candidate is tied_a
    rollback_required_receipt = _transition_receipt_proposal(
        transition_id="T12",
        request_id=inputs.request_id,
        principal_id=inputs.principal_id,
        task_id=inputs.task_id,
        capability_decision_ref=inputs.capability_decision_ref,
        context_ref=inputs.context_ref,
        snapshot_candidate_ref=current.snapshot_candidate_id,
        candidate_version=inputs.candidate_version,
        expected_owner_state_ref="OWNER-STATE::EXPECTED",
        effective_at=current.evaluated_at,
    )
    proposal = propose_rollback(
        request_id=inputs.request_id,
        principal_id=inputs.principal_id,
        task_id=inputs.task_id,
        capability_decision_ref=inputs.capability_decision_ref,
        context_ref=inputs.context_ref,
        current_candidate_ref=current.snapshot_candidate_id,
        current_candidate_version=inputs.candidate_version,
        expected_owner_state_ref="OWNER-STATE::EXPECTED",
        observed_owner_state_ref="OWNER-STATE::EXPECTED",
        observed_current_candidate_ref=current.snapshot_candidate_id,
        observed_current_candidate_version=inputs.candidate_version,
        candidates=rows,
        rollback_required_receipt_proposal=rollback_required_receipt,
        precondition_receipt_refs=inputs.receipt_lineage_refs,
        causation_id="CAUSE::ROLLBACK",
        correlation_id="CORRELATION::ROLLBACK",
    )
    assert proposal.proposed_state is (
        SnapshotRollbackStateV1.PROPOSED_PRIOR_IMMUTABLE_CANDIDATE
    )
    assert proposal.target_candidate_ref == tied_a.snapshot_candidate_id
    assert proposal.target_candidate_version == "SNAPSHOT-VERSION::TIED-A2"
    assert proposal.target_candidate_version != tied_a.evaluated_at.isoformat()
    assert proposal.expected_owner_state_ref == "OWNER-STATE::EXPECTED"
    assert proposal.mutation_allowed is False
    assert proposal.active_pointer_commit_allowed is False
    assert deterministic_json(current) == before

    raced_rollback_required_receipt = _transition_receipt_proposal(
        transition_id="T12",
        request_id=inputs.request_id,
        principal_id=inputs.principal_id,
        task_id=inputs.task_id,
        capability_decision_ref=inputs.capability_decision_ref,
        context_ref=inputs.context_ref,
        snapshot_candidate_ref=current.snapshot_candidate_id,
        candidate_version=inputs.candidate_version,
        expected_owner_state_ref="OWNER-STATE::MISMATCH",
        effective_at=current.evaluated_at,
    )
    blocked = propose_rollback(
        request_id=inputs.request_id,
        principal_id=inputs.principal_id,
        task_id=inputs.task_id,
        capability_decision_ref=inputs.capability_decision_ref,
        context_ref=inputs.context_ref,
        current_candidate_ref=current.snapshot_candidate_id,
        current_candidate_version=inputs.candidate_version,
        expected_owner_state_ref="OWNER-STATE::MISMATCH",
        observed_owner_state_ref="OWNER-STATE::CHANGED",
        observed_current_candidate_ref="SNAPSHOT-CANDIDATE::RACED",
        observed_current_candidate_version="SNAPSHOT-CANDIDATE-VERSION::RACED",
        candidates=rows,
        rollback_required_receipt_proposal=raced_rollback_required_receipt,
        precondition_receipt_refs=inputs.receipt_lineage_refs,
        causation_id="CAUSE::ROLLBACK::BLOCK",
        correlation_id="CORRELATION::ROLLBACK::BLOCK",
    )
    assert blocked.proposed_state is (
        SnapshotRollbackStateV1.BLOCKED_NO_VALID_PRIOR_CANDIDATE
    )
    assert blocked.typed_reason_codes == (
        ReasonCode.NO_VALID_ROLLBACK_TARGET,
        ReasonCode.SNAPSHOT_PIN_CONFLICT,
    )
    assert deterministic_json(current) == before

    stale = propose_snapshot_stale_or_rollback_required(
        request_id=inputs.request_id,
        candidate=current,
        candidate_version=inputs.candidate_version,
        expected_owner_state_ref=inputs.expected_owner_state_ref,
        observed_owner_state_ref=inputs.expected_owner_state_ref,
        observed_current_candidate_ref=current.snapshot_candidate_id,
        observed_current_candidate_version=inputs.candidate_version,
        evaluated_at=current.expires_at + timedelta(microseconds=1),
        critical_pins_current=True,
        post_validation_defect_detected=False,
        precondition_receipt_refs=inputs.receipt_lineage_refs,
        causation_id="CAUSE::STALE",
        correlation_id="CORRELATION::STALE",
    )
    assert stale is not None
    assert stale.transition_id == "T11"
    assert stale.proposed_state is SnapshotCandidateStateV1.STALE
    rollback_required = propose_snapshot_stale_or_rollback_required(
        request_id=inputs.request_id,
        candidate=current,
        candidate_version=inputs.candidate_version,
        expected_owner_state_ref=inputs.expected_owner_state_ref,
        observed_owner_state_ref="OWNER-STATE::RACED",
        observed_current_candidate_ref=current.snapshot_candidate_id,
        observed_current_candidate_version=inputs.candidate_version,
        evaluated_at=current.evaluated_at,
        critical_pins_current=True,
        post_validation_defect_detected=False,
        precondition_receipt_refs=inputs.receipt_lineage_refs,
        causation_id="CAUSE::DEFECT",
        correlation_id="CORRELATION::DEFECT",
    )
    assert rollback_required is not None
    assert rollback_required.transition_id == "T12"
    assert rollback_required.proposed_state is SnapshotCandidateStateV1.ROLLBACK_REQUIRED

    draining = propose_snapshot_retirement(
        request_id=inputs.request_id,
        principal_id=inputs.principal_id,
        task_id=inputs.task_id,
        capability_decision_ref=inputs.capability_decision_ref,
        context_ref=inputs.context_ref,
        candidate_ref=current.snapshot_candidate_id,
        candidate_version=inputs.candidate_version,
        expected_owner_state_ref=inputs.expected_owner_state_ref,
        current_retirement_state=SnapshotRetirementStateV1.CURRENT,
        retirement_declared=True,
        in_flight_reference_count=2,
        precondition_receipt_refs=inputs.receipt_lineage_refs,
        causation_id="CAUSE::RETIREMENT",
        correlation_id="CORRELATION::RETIREMENT",
    )
    assert draining is not None
    assert draining.transition_id == "T15"
    assert validate_snapshot_new_use(draining.proposed_state) == (
        ReasonCode.RETIREMENT_DRAIN,
    )
    retired = propose_snapshot_retirement(
        request_id=inputs.request_id,
        principal_id=inputs.principal_id,
        task_id=inputs.task_id,
        capability_decision_ref=inputs.capability_decision_ref,
        context_ref=inputs.context_ref,
        candidate_ref=current.snapshot_candidate_id,
        candidate_version=inputs.candidate_version,
        expected_owner_state_ref=inputs.expected_owner_state_ref,
        current_retirement_state=SnapshotRetirementStateV1.DRAINING_PINNED_IN_FLIGHT_ONLY,
        retirement_declared=True,
        in_flight_reference_count=0,
        precondition_receipt_refs=inputs.receipt_lineage_refs,
        causation_id="CAUSE::RETIRED",
        correlation_id="CORRELATION::RETIRED",
    )
    assert retired is not None
    assert retired.transition_id == "T16"
    assert validate_snapshot_new_use(retired.proposed_state) == (ReasonCode.RETIRED,)
    assert deterministic_json(current) == before


def test_parameter_math_oracle_and_source_semantics_close_under_existing_owners() -> None:
    assert isinstance(ST12D_PARAMETER_POLICIES, MappingProxyType)
    assert len(ST12D_PARAMETER_POLICIES) == 28
    assert len(ST12D_PARAMETER_APPLICATION_BINDINGS) == 28
    assert len(ST12D_SNAPSHOT_PARAMETER_BINDING_IDS) == 21
    assert {
        policy.canonical_owner for policy in ST12D_PARAMETER_POLICIES.values()
    } == {"QKUComputationControlPlaneV1.ComputationParameterPolicyV1"}
    assert all(
        PARAMETER_POLICY_BY_ID[parameter_id] is policy
        and policy.effective_source_state_refs
        and policy.runtime_resolution_procedure
        for parameter_id, policy in ST12D_PARAMETER_POLICIES.items()
    )
    refs = resolve_st12d_value_policy_refs(tuple(ST12D_PARAMETER_POLICIES))
    assert set(refs) == set(ST12D_PARAMETER_POLICIES)
    assert all(value.startswith("ComputationParameterPolicyV1::") for value in refs.values())

    assert tuple(ST12D_MATH_IMPLEMENTATION_REGISTRY) == (
        "MATH-13",
        "MATH-14",
        "MATH-15",
        "MATH-39",
    )
    assert len(TRANCHE_D_NEW_IMPLEMENTATION_REGISTRY) == 1
    for math_id in ("MATH-13", "MATH-14", "MATH-15"):
        assert ST12D_MATH_IMPLEMENTATION_REGISTRY[math_id] is IMPLEMENTATION_REGISTRY[math_id]
        assert ST12D_ORACLE_BY_MATH_ID[math_id] is ORACLE_BY_MATH_ID[math_id]
    assert compute_math_39_queue_position_estimate("100", "20", "10", "30") == Decimal("80")
    assert compute_math_39_queue_position_estimate("1", "0", "2", "3") == Decimal("0")
    vector = ST12D_GOLDEN_VECTOR_BY_MATH_ID["MATH-39"]
    oracle = ST12D_ORACLE_BY_MATH_ID["MATH-39"]
    assert json.loads(vector.expected_json) == {"queue_ahead": "80"}
    assert json.loads(oracle.expected_value_json) == {"queue_ahead": "80"}
    validate_math_39_event_context(
        sequence_continuous=True,
        matching_priority_known=True,
        unit="units",
        basis="ACKNOWLEDGED_INSERTION_POINT",
        venue_evidence_ref="VENUE-EVIDENCE::1",
    )
    with pytest.raises(NumericDomainError) as gap:
        validate_math_39_event_context(
            sequence_continuous=False,
            matching_priority_known=True,
            unit="units",
            basis="ACKNOWLEDGED_INSERTION_POINT",
            venue_evidence_ref="VENUE-EVIDENCE::1",
        )
    assert gap.value.reason_code is ReasonCode.SEQUENCE_GAP

    bundle, owner_registry = _audit_bundle_fixture()
    deterministic_rows = tuple(
        row
        for row in bundle.resolved_parameter_values
        if row.resolution_state
        is SnapshotParameterResolutionStateV1.DETERMINISTIC_POLICY_VALUE_MATERIALIZED
    )
    owner_rows = tuple(
        row
        for row in bundle.resolved_parameter_values
        if row.resolution_state is SnapshotParameterResolutionStateV1.OWNER_VALUE_RESOLVED
    )
    assert all(
        not (
            row.producer_receipt_refs
            or row.point_in_time_receipt_refs
            or row.freshness_receipt_refs
            or row.source_epoch_refs
        )
        for row in deterministic_rows
    )
    assert all(
        row.producer_receipt_refs
        and row.point_in_time_receipt_refs
        and row.freshness_receipt_refs
        and row.source_epoch_refs
        for row in owner_rows
    )
    assert len(FROZEN_FORMULA_REQUIREMENTS) == 30
    assert len(FORMULA_INPUT_AUTHORITY_BINDINGS) == 142
    assert tuple(REGISTERED_FORMULA_STACKS) == (
        "STACK::MATH-01::MATH-02::V3_4",
    )
    assert bundle.data_edge_refs == ()
    assert bundle.all_four_dimensions_closed is True
    assert tuple(row.math_spec_id for row in bundle.component_closures) == (
        "MATH-13",
        "MATH-14",
        "MATH-15",
        "MATH-39",
    )
    assert all(
        len(component.dimension_receipts) == 4
        and all(row.computable for row in component.dimension_receipts)
        for component in bundle.component_closures
    )

    events_packet = next(
        packet
        for packet in owner_registry.packets
        if "FIVAB::sequenced_book_events::MATH-39"
        in packet.authorized_binding_ids
    )
    ack_packet = next(
        packet
        for packet in owner_registry.packets
        if "FIVAB::order_ack::MATH-39" in packet.authorized_binding_ids
    )
    events = events_packet.values["book.sequenced_book_events"]
    acknowledgement = ack_packet.values["execution.order_ack"]

    def registry_with(replacement_packet):
        return CanonicalOwnerPacketRegistryV1(
            tuple(
                replacement_packet
                if packet.packet_id == replacement_packet.packet_id
                else packet
                for packet in owner_registry.packets
            )
        )

    sequence_gap_events = (
        events[0],
        replace(events[1], sequence=events[1].sequence + 1),
        *events[2:],
    )
    venue_mismatch_events = (
        events[0],
        replace(events[1], venue_evidence_ref="VENUE-EVIDENCE::MISMATCH"),
        *events[2:],
    )
    raw_resolution_mutations = (
        (
            replace(
                events_packet,
                values={"book.sequenced_book_events": sequence_gap_events},
            ),
            ReasonCode.SEQUENCE_GAP,
        ),
        (
            replace(
                events_packet,
                values={"book.sequenced_book_events": venue_mismatch_events},
            ),
            ReasonCode.INPUT_SCOPE_MISMATCH,
        ),
        (
            replace(events_packet, ttl=timedelta(microseconds=1)),
            ReasonCode.FRESHNESS_VIOLATION,
        ),
        (
            replace(
                ack_packet,
                values={
                    "execution.order_ack": replace(
                        acknowledgement,
                        available_at=bundle.execution_context.as_of
                        + timedelta(seconds=1),
                    )
                },
            ),
            ReasonCode.POINT_IN_TIME_VIOLATION,
        ),
    )
    for replacement_packet, expected_reason in raw_resolution_mutations:
        with pytest.raises(ComputationControlPlaneError) as rejected:
            FormulaInputResolverV1.resolve(
                "MATH-39",
                context=bundle.execution_context,
                owner_registry=registry_with(replacement_packet),
            )
        assert rejected.value.reason_code is expected_reason

    typed_record_mutations = (
        (acknowledgement, {"matching_priority": "UNKNOWN"}, ReasonCode.MATCHING_PRIORITY_UNKNOWN),
        (acknowledgement, {"basis": "UNKNOWN"}, ReasonCode.UNIT_BASIS_OR_PRECISION_INVALID),
        (events[0], {"unit": "contracts"}, ReasonCode.UNIT_BASIS_OR_PRECISION_INVALID),
        (events[0], {"quantity": Decimal("-1")}, ReasonCode.INPUT_VALUE_CONFLICT),
        (events[0], {"quantity": Decimal("NaN")}, ReasonCode.INPUT_VALUE_CONFLICT),
    )
    for record, mutation, expected_reason in typed_record_mutations:
        with pytest.raises(InputAuthorityError) as rejected:
            replace(record, **mutation)
        assert rejected.value.reason_code is expected_reason

    snapshot_operation_id = "submit_candidate_proposal"
    snapshot_admission = resolve_decision(
        make_resolver(
            operation_id=snapshot_operation_id,
            envelope_overrides={
                "context_ref": bundle.execution_context.context_id,
                "idempotency_key": "IDEMPOTENCY::D::CONSUMED-EPOCHS",
            },
        ),
        request_id="REQUEST::D::CONSUMED-EPOCHS",
        operation_id=snapshot_operation_id,
        context_ref=bundle.execution_context.context_id,
        requested_scope_refs={
            "qku_scope_refs": ("QKU::ST12E::TEST",),
            "formula_scope_refs": ("MATH-01",),
        },
        request_idempotency_key="IDEMPOTENCY::D::CONSUMED-EPOCHS",
    )

    class _SnapshotRequestProbe:
        request_id = snapshot_admission.request_id
        principal_id = snapshot_admission.principal_id
        context = bundle.execution_context

    _bundle, snapshot_registry = _current_owner_registry(snapshot_admission)
    snapshot_resolver = CurrentModeSnapshotInputResolverV1(
        repo_root=_repo_root(),
        owner_registry=snapshot_registry,
    )
    early_gate = snapshot_resolver.resolve_mode_snapshot_preconstruction_gate(
        _SnapshotRequestProbe(),
        snapshot_admission,
    )
    current_gate = replace(
        early_gate,
        evidence_reference=_inputs().evidence_reference,
    )
    preloaded_projections = ExistingOwnerProjectionAdapterV1(
        _repo_root()
    ).load_bundle()
    assert preloaded_projections.receipt_refs == ()
    assert preloaded_projections.source_epoch_refs == ()
    assert preloaded_projections.source_snapshot_refs == tuple(
        row.source_path
        for row in (
            preloaded_projections.readiness,
            preloaded_projections.pretrade,
            preloaded_projections.svc,
            preloaded_projections.agent_orch,
        )
    )
    baseline_enriched = snapshot_resolver.enrich_mode_snapshot_candidate(
        _SnapshotRequestProbe(),
        snapshot_admission,
        current_gate,
        preloaded_projections,
    )
    unrelated_packet = replace(
        snapshot_registry.packets[0],
        packet_id="PACKET::D::UNRELATED",
        source_epoch_id="SOURCE-EPOCH::D::UNRELATED",
        authorized_binding_ids=("ST12D::UNRELATED::NOT-CONSUMED",),
        producer_receipt_id="RECEIPT::D::UNRELATED",
        values={"unrelated.value": "NOT-CONSUMED"},
    )
    unrelated_registry = CanonicalOwnerPacketRegistryV1(
        (*snapshot_registry.packets, unrelated_packet)
    )
    unrelated_enriched = CurrentModeSnapshotInputResolverV1(
        repo_root=_repo_root(),
        owner_registry=unrelated_registry,
    ).enrich_mode_snapshot_candidate(
        _SnapshotRequestProbe(),
        snapshot_admission,
        current_gate,
        preloaded_projections,
    )
    assert unrelated_enriched.source_epoch_refs == baseline_enriched.source_epoch_refs
    assert "SOURCE-EPOCH::D::UNRELATED" not in unrelated_enriched.source_epoch_refs
    assert not set(preloaded_projections.source_snapshot_refs).intersection(
        baseline_enriched.source_epoch_refs
    )
    assert not {
        row.policy_ref for row in baseline_enriched.resolved_parameter_values
    }.intersection(baseline_enriched.receipt_lineage_refs)
    assert (
        baseline_enriched.computation_bundle_closure.preflight_receipt_ref
        not in baseline_enriched.receipt_lineage_refs
    )
    assert deterministic_json(
        evaluate_mode_snapshot_candidate(unrelated_enriched)
    ) == deterministic_json(evaluate_mode_snapshot_candidate(baseline_enriched))

    consumed_binding = st12d_snapshot_parameter_binding_id(
        "ST10-PARAM::0764"
    )
    consumed_packet = next(
        packet
        for packet in snapshot_registry.packets
        if consumed_binding in packet.authorized_binding_ids
    )
    stale_consumed_registry = CanonicalOwnerPacketRegistryV1(
        tuple(
            replace(packet, source_epoch_id="SOURCE-EPOCH::D::MUTATED")
            if packet.packet_id == consumed_packet.packet_id
            else packet
            for packet in snapshot_registry.packets
        )
    )
    with pytest.raises(ComputationControlPlaneError) as stale_epoch:
        CurrentModeSnapshotInputResolverV1(
            repo_root=_repo_root(),
            owner_registry=stale_consumed_registry,
        ).enrich_mode_snapshot_candidate(
            _SnapshotRequestProbe(),
            snapshot_admission,
            current_gate,
            preloaded_projections,
        )
    assert stale_epoch.value.reason_code is ReasonCode.SOURCE_EPOCH_STALE

    math39_context = replace(
        bundle.execution_context,
        implementation_versions=tuple(
            pin
            for pin in bundle.execution_context.implementation_versions
            if pin.math_spec_id == "MATH-39"
        ),
    )
    operation_id = "compute_component"
    admitted = resolve_decision(
        make_resolver(
            operation_id=operation_id,
            envelope_overrides={
                "context_ref": math39_context.context_id,
                "idempotency_key": "IDEMPOTENCY::D::MATH39-SERVICE",
                "formula_scope_refs": ("MATH-39",),
                "implementation_version_requirements": (
                    "MATH-39::1.1R1",
                ),
            },
        ),
        request_id="REQUEST::D::MATH39-SERVICE",
        operation_id=operation_id,
        context_ref=math39_context.context_id,
        requested_scope_refs={
            "qku_scope_refs": ("QKU::ST12E::TEST",),
            "formula_scope_refs": ("MATH-39",),
        },
        request_idempotency_key="IDEMPOTENCY::D::MATH39-SERVICE",
    )

    class _Admission:
        def admit_operation(self, _request: object):
            return admitted

    assertions = TypedValueRecordV1(
        tuple(
            TypedValueV1(
                name=name,
                kind=TypedValueKindV1.DECIMAL,
                value=value,
                unit="units",
                basis="ACKNOWLEDGED_INSERTION_POINT",
            )
            for name, value in (
                ("displayed_quantity_before_order", Decimal("100")),
                ("net_prior_additions", Decimal("20")),
                ("observed_prior_cancellations", Decimal("10")),
                ("observed_trades_ahead", Decimal("30")),
            )
        )
    )
    component_service = QKUComputationControlPlaneV1(
        owner_registry,
        agent_capability_resolver=_Admission(),
    )
    component_request = ComputeComponentRequestV1(
        request_id=admitted.request_id,
        operation_name=operation_id,
        requested_at=math39_context.as_of,
        principal_id=admitted.principal_id,
        capability_bundle_id="CAPABILITY::D::MATH39-SERVICE",
        context=math39_context,
        idempotency_key=admitted.idempotency_key,
        traceparent="00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
        tracestate="vendor=value",
        component_id="MATH-39",
        input_values=assertions,
        expected_output_schema_ref="MATH-39::OUTPUT",
    )
    response = component_service.compute_component(component_request)
    assert response.status is OperationStatusV1.SUCCEEDED
    assert response.component_result.formula_output is not None
    assert response.component_result.formula_output.value == Decimal("80")
    assert response.component_result.formula_output.output_schema_version == (
        "ST12D_OUTPUT_V1"
    )
    assert {
        "RECEIPT::ST12D-AUDIT::MATH39-ACK",
        "RECEIPT::ST12D-AUDIT::MATH39-BOOK",
    }.issubset(response.receipt_refs)
    pin_mismatch = component_service.compute_component(
        replace(
            component_request,
            context=replace(
                math39_context,
                implementation_versions=(
                    ImplementationVersionPinV1(
                        math_spec_id="MATH-39",
                        implementation_id="MATH-39::IMPLEMENTATION::MISMATCH",
                    ),
                ),
            ),
        )
    )
    assert pin_mismatch.status is OperationStatusV1.BLOCKED
    assert pin_mismatch.component_result.formula_output is None
    assert ReasonCode.DEPENDENCY_CLOSURE_FAILED.value in pin_mismatch.receipt_refs




def _check_lp05_paired_execution_owner_v1(host, store, signed, *, execute, metrics) -> None:
    """Independently compute two synthetic lanes before fixture-only OP14 admission."""
    from datetime import UTC, datetime
    from hashlib import sha256
    from time import monotonic_ns

    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.input_resolver import (
        _verify_lp05_execution_episode_message_v1,
    )
    from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_f import (
        test_replay_paper_evidence_matrix as fixture,
    )

    def source_snapshot():
        with host._lp05_execution_episode_fence_v1():
            message, payload = _verify_lp05_execution_episode_message_v1(host, signed)
            transaction, tape = store._read_lp05_execution_episode_tape_v1(host, signed)
        assert sha256(tape).hexdigest() == payload.tape_sha256
        return message, payload, transaction, tape

    original = source_snapshot()
    message, payload, transaction, _ = original
    cutoff = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=payload.capture_cutoff_wall_ns // 1000)
    decision = datetime.now(UTC)
    original_policy = {"basis": "SIGNED_LOCAL_TEST_TAPE", "tape_sha256": payload.tape_sha256}
    snapshot = replace(
        fixture._runtime_snapshot(),
        decision_time=decision, point_in_time_cutoff=cutoff, created_at=decision,
        market_scope=(payload.instrument_id,), venue_scope=(payload.profile_id,), instrument_scope=(payload.instrument_id,),
        source_epochs={payload.tape_record_id: payload.tape_sha256},
        fee_assumptions=original_policy, spread_assumptions=original_policy, slippage_assumptions=original_policy,
        latency_and_staleness_assumptions=original_policy, capacity_and_crowding_assumptions=original_policy,
        fill_and_queue_assumptions={
            **original_policy,
            "source_store_id": payload.store_id,
            "source_transaction": transaction,
            "source_message_nonce": message.nonce,
            "use": payload.use,
        },
    )
    policy_context = fixture.ComputationContextKeyV1(
        context_id="LP05::PAIRED_LOCAL_TEST", as_of=decision, observed_at=decision,
        source_epoch_id=payload.tape_sha256, input_version="LP05::PAIRED_LOCAL_TEST::V1",
        maximum_age=timedelta(seconds=30),
    )
    persistence = fixture.InMemoryPersistenceAdapterV1()
    compiler = fixture.ReplayPaperCohortCompilerV1(snapshot, persistence)
    compilation = compiler.compile(replace(
        fixture._compile_request(identity="LP05-PAIRED-FIXTURE", context=policy_context),
        requested_at=decision,
    ))
    service = fixture.ComputationEvidenceServiceV1(compiler, persistence)
    harness = fixture._RuntimeHarnessV1(snapshot, persistence, compiler, service, compilation, policy_context)
    facade = fixture._facade(harness, service)
    lock = compilation.input_lock

    def original_op13_records():
        now = datetime.now(UTC)
        return persistence.reconstruct_as_of(effective_cutoff=now, recorded_cutoff=now, aggregate_scope=())

    compilation_rows = original_op13_records()
    assert compilation_rows
    runs = []
    for lane in ("REPLAY", "PAPER"):
        started = datetime.now(UTC)
        assert compiler.resolve_input_lock(lock.input_lock_id, decision_cutoff=started) == lock
        # Use the existing expected-partial-fill slot for fixture transport.
        # The execution assessment itself never becomes a MATH-38 artifact.
        expected_contract = f"ST12F-{lane}-CONTRACT::MATH-38"
        slot = compiler.resolve_expected_slot(
            compilation.compilation_id, lane, expected_contract, decision_cutoff=started,
        )
        assert slot.lane == lane and slot.input_lock_id == lock.input_lock_id
        assert source_snapshot() == original
        start_ns = monotonic_ns()
        output = execute()
        elapsed_ns = monotonic_ns() - start_ns
        assert elapsed_ns > 0
        completed = datetime.now(UTC)
        context, fill, tca, capacity = metrics(output)
        assert (context.payload, context.transaction_ref, context.message_nonce, context.no_effect_flags) == (
            payload, transaction, message.nonce, NO_EFFECTS_V1,
        )
        packet = replace(
            fixture._runtime_packet(harness, lane, fixture=True, component="MATH-38"),
            result_id=f"RESULT::LP05-FIXTURE::{lane}", run_reference=f"RUN::LP05-FIXTURE::{lane}",
            producer_identity=f"LP05::LOCAL_TEST::{lane}",
            economic_metrics={"use": "LOCAL_TEST"}, fill_metrics=fill, tca_metrics=tca,
            capacity_metrics=capacity, latency_metrics={"local_compute_ns": elapsed_ns},
            limitations=("SOFTWARE_CONFORMANCE_ONLY", "NO_REPLAY_PAPER_CAMPAIGN_EVIDENCE"),
            started_at=started, completed_at=completed, available_at=completed, closed_at=completed,
        )
        assert packet.expected_result_contract_id == expected_contract
        request = replace(
            fixture._register_request(harness, lane, f"LP05-FIXTURE::{lane}"),
            requested_at=completed, result_packet=fixture._typed_lane_packet_record(packet),
        )
        response = facade.register_replay_paper_result(request)
        assert response.status is OperationStatusV1.SUCCEEDED and response.receipt_refs == ()
        assert response.registration.terminal_route == f"{lane}_RESULT_REGISTERED_NO_EXECUTION"
        assert response.registration.no_authority_flag and response.registration.evidence_refs == ()
        runs.append((output, context, slot, packet, request))

    (replay_output, replay_context, replay_slot, replay, _), (
        paper_output, paper_context, paper_slot, paper, paper_request,
    ) = runs
    assert replay_output is not paper_output and replay_context is not paper_context
    assert replay_slot != paper_slot and replay.input_lock_id == paper.input_lock_id == lock.input_lock_id
    assert replay.run_reference != paper.run_reference and replay.producer_identity != paper.producer_identity
    assert (replay.fill_metrics, replay.tca_metrics, replay.capacity_metrics) == (
        paper.fill_metrics, paper.tca_metrics, paper.capacity_metrics,
    )
    wrong_cutoff = replace(paper, point_in_time_cutoff=cutoff - timedelta(microseconds=1))
    wrong_source = replace(paper, source_epochs={payload.tape_record_id: "MUTATED::TAPE"})
    wrong_lock = replace(paper, input_lock_id="ST12F-LOCK::OTHER-LP05-FIXTURE")
    for packet, reason in (
        (replay, ReasonCode.ST12F_LANE_SUBSTITUTION_FORBIDDEN),
        (wrong_cutoff, ReasonCode.ST12F_INPUT_LOCK_MISMATCH),
        (wrong_source, ReasonCode.ST12F_INPUT_LOCK_MISMATCH),
        (wrong_lock, ReasonCode.ST12F_INPUT_LOCK_MISMATCH),
    ):
        with pytest.raises(ContractValidationError) as error:
            facade.register_replay_paper_result(replace(paper_request, result_packet=fixture._typed_lane_packet_record(packet)))
        assert error.value.reason_code is reason
    assert source_snapshot() == original
    assert facade.register_replay_paper_result(paper_request).receipt_refs == ()
    assert original_op13_records() == compilation_rows


def _check_lp05_integrated_paired_execution_v1(host, store, signed) -> None:
    from fractions import Fraction

    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.execution_science import ExecutionSciencePackV1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.input_resolver import (
        _resolve_lp05_execution_science_pack_v1,
    )

    def metrics(outcome):
        pack = outcome.pack
        assert type(pack) is ExecutionSciencePackV1 and pack.no_effect_flags is NO_EFFECTS_V1
        assert pack.context is outcome.context
        fit = pack.fill_and_queue.local_quantity_state_fit
        expected_quantity = fit.horizons[-1].expected_quantity
        assert fit.no_order_authority and expected_quantity == Fraction(25, 3)

        tca = pack.tca_and_markout
        quantities = tuple(fill.quantity_quanta for fill in tca.by_fill)
        fees = tuple(Fraction(fill.decomposition.fees) for fill in tca.by_fill)
        assert quantities == (4, 1) and fees == (Fraction(2, 100), Fraction(1, 100))
        assert tca.signed_net_cash == Fraction(-208, 100)
        assert tca.adverse_shortfall_cash == Fraction(-7, 100)

        capacity = pack.capacity_frontier
        assert tuple(quantity for quantity, _ in capacity.enumeration.gate_reasons) == (0, 5, 10)
        assert capacity.enumeration.largest_feasible_quanta == 5
        assert capacity.executable_quantity_quanta == 0 and not capacity.statistical_confidence_qualified
        return (
            pack.context.source,
            {"original_fill_quantities": quantities, "expected_quantity": str(expected_quantity)},
            {"original_fees": tuple(map(str, fees)), "signed_net_cash": str(tca.signed_net_cash),
             "adverse_shortfall_cash": str(tca.adverse_shortfall_cash)},
            {"largest_conditional_fixture_quanta": capacity.enumeration.largest_feasible_quanta,
             "executable_quanta": capacity.executable_quantity_quanta},
        )

    def execute():
        return _resolve_lp05_execution_science_pack_v1(host_binding=host, store=store, signed_message=signed)

    _check_lp05_paired_execution_owner_v1(host, store, signed, execute=execute, metrics=metrics)


def _assert_lp05_original_quantity_lifecycle_v1(tape_bytes, output) -> None:
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.input_resolver import (
        _project_lp05_original_execution_episode_v1,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.models import EvidenceOriginV1

    payload = output.assessment.context.payload
    observations = output.acknowledged_order_observations
    tape = json.loads(tape_bytes)
    assert output.origin is EvidenceOriginV1.SOFTWARE_CONFORMANCE and output.origin.value == tape["origin"]
    assert tuple(asdict(observation) for observation in observations) == tuple(
        dict(source, events=tuple(source["events"])) for source in tape["episodes"]
    )
    with pytest.raises(FrozenInstanceError):
        observations[0].events[0].event_id = "UNPROVEN::EVENT"
    with pytest.raises(ContractValidationError, match="LP05_LOCAL_OBSERVATION_ROSTER_MISMATCH"):
        replace(output, acknowledged_order_observations=observations[:-1])
    with pytest.raises(TypeError):
        replace(output, origin=EvidenceOriginV1.OBSERVED_PAPER)
    first_episode = observations[0]
    first_event = first_episode.events[0]
    for changes in (
        {"event_id": first_event.event_id[:-1] + "9"},
        {"available_wall_ns": first_event.available_wall_ns + 1},
        {"live_quanta": first_event.live_quanta + 1},
        {"sequence": first_event.sequence + 1},
    ):
        altered = replace(first_episode, events=(replace(first_event, **changes), *first_episode.events[1:]))
        with pytest.raises(ContractValidationError, match="LP05_LOCAL_OBSERVATION_SOURCE_MISMATCH"):
            replace(output, acknowledged_order_observations=(altered, *observations[1:]))
    with pytest.raises(ContractValidationError, match="LP05_LOCAL_OBSERVATION_EPISODE_TYPE"):
        replace(first_episode, events=list(first_episode.events))
    with pytest.raises(ContractValidationError, match="LP05_LOCAL_OBSERVATION_EVENT_TYPE"):
        replace(first_event, event_id="X" * 257)

    samples = tuple(observation._fit_episode_v1() for observation in observations)
    assert tuple((sample.observed_until_ns, tuple(
        (event.time_ns, event.cumulative_filled_quanta, event.terminal) for event in sample.events
    )) for sample in samples) == (
        (2_000_000_000, ((1_000_000_000, 5, False), (2_000_000_000, 5, True))),
        (1_000_000_000, ()),
        (2_000_000_000, ((2_000_000_000, 10, True),)),
    )

    # Exercise the quantity checks directly without treating altered bytes as an original.
    for episode_index, row_index, changes, failure in (
        (0, 0, {"live_quanta": 5}, "ACK"),
        (0, 1, {"live_quanta": 6}, "QUANTITY_CONSERVATION"),
        (0, 2, {"live_quanta": 5, "terminal_unfilled_quanta": 0}, "TERMINAL_CANCEL"),
        (1, 1, {"live_quanta": 0, "terminal_unfilled_quanta": 10}, "CENSOR"),
        (0, 2, {"kind": "CANCEL_ACK"}, "UNSUPPORTED_EVENT"),
        (2, 1, {"available_wall_ns": payload.capture_cutoff_wall_ns + 1}, "SEQUENCE_OR_CLOCK"),
    ):
        altered = json.loads(tape_bytes)["episodes"][episode_index]
        altered["events"][row_index].update(changes)
        with pytest.raises(ContractValidationError, match=f"LP05_ORIGINAL_EPISODE_{failure}$"):
            _project_lp05_original_execution_episode_v1(
                altered, capture_cutoff_wall_ns=payload.capture_cutoff_wall_ns,
                requested_quanta=payload.support_quanta[-1],
            )



def _check_lp05_fixed_lifecycle_owner(tmp_path, monkeypatch) -> None:
    from dataclasses import replace
    from decimal import Decimal
    from fractions import Fraction
    from hashlib import sha256
    from importlib.util import find_spec
    import os

    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import input_resolver
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.serialization import (
        _evidence_canonical_object_v1, deterministic_json,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.sqlite_reference import SQLiteReferenceAdapterV1

    if os.name != "nt" or find_spec("cryptography") is None:
        return  # The existing owner group exercises unavailable native containment.
    host, store, signed = SQLiteReferenceAdapterV1._open_lp05_execution_episode_owner_v1(
        tmp_path, validity_ns=30_000_000_000, lifecycle=True,
    )
    owner = dict(host_binding=host, store=store, signed_message=signed)
    resolve = input_resolver._resolve_lp05_execution_lifecycle_v1
    resolve_pack = input_resolver._resolve_lp05_execution_science_pack_v1
    try:
        with pytest.raises(ComputationControlPlaneError) as unpublished:
            resolve(**owner)
        assert unpublished.value.reason_code is ReasonCode.EVIDENCE_PUBLICATION_UNPROVEN
        input_resolver._publish_lp05_execution_episode_conformance_v1(**owner)
        with pytest.raises(ComputationControlPlaneError, match="LP05_REFERENCE_TAPE_ORIGINAL_BYTES"):
            input_resolver._resolve_lp05_execution_episode_conformance_v1(**owner)

        result = resolve(**owner)
        _check_lp05_integrated_paired_execution_v1(host, store, signed)
        assert result.context.no_effect_flags is NO_EFFECTS_V1 and result.fit.no_order_authority
        assert result.context.payload.use == "LOCAL_TEST"
        primary_ref = result.operands.source_case_order_ref
        primary = tuple(frame for frame in result.frames if frame.order_ref == primary_ref)
        prior = {frame.kind: frame for frame in result.frames if frame.order_ref == result.operands.shock["withdrawn_order_ref"]}
        decision, arrival, reserve, ack, first_fill, replace_request, cancel_request, cancel, late, reconciled, due, delay, settled = primary
        withdrawn, confirmed, restored = (prior[kind] for kind in ("WITHDRAW_REQUEST", "CANCEL_ACK", "RECONCILE"))
        assert withdrawn.cash.reserved_minor == confirmed.cash.reserved_minor == 45
        assert confirmed.custody_or_none.provider_request_ref == withdrawn.event_id
        assert confirmed.order_or_none.live_quanta == 0 and confirmed.order_or_none.terminal_unfilled_quanta == 1
        assert confirmed.available_wall_ns < restored.effective_wall_ns and restored.cash.available_minor == 1000
        assert restored.cash.reserved_minor == 0 and restored.available_wall_ns + 500_000_000 < decision.effective_wall_ns
        assert decision.effective_wall_ns < arrival.effective_wall_ns < ack.effective_wall_ns
        assert decision.book_or_none.ask_levels[0] == (43, 10)
        assert arrival.book_or_none.ask_levels[0] == (44, 10)
        assert arrival.book_or_none.available_wall_ns <= arrival.effective_wall_ns < arrival.book_or_none.valid_until_wall_ns
        assert reserve.cash.available_minor == 570 and reserve.cash.reserved_minor == 430
        assert ack.order_or_none.live_quanta == 10 and len(reserve.posting_refs) == 2
        assert first_fill.order_or_none.cumulative_filled_quanta == 4 and first_fill.order_or_none.live_quanta == 6
        assert replace_request.order_or_none.pending_replace_ref == replace_request.event_id
        assert cancel_request.order_or_none.pending_cancel_ref == cancel_request.event_id
        assert cancel.cash == cancel_request.cash and not cancel.postings
        assert cancel.order_or_none.terminal_unfilled_quanta == 6 and cancel.order_or_none.live_quanta == 0
        assert late.effective_wall_ns < cancel.effective_wall_ns < cancel.available_wall_ns < late.available_wall_ns
        assert late.order_or_none.terminal_unfilled_quanta == 5 and late.order_or_none.live_quanta == 0
        assert late.order_or_none.fill_refs == (first_fill.fill_or_none.fill_ref, late.fill_or_none.fill_ref)
        assert late.cash.available_minor == 570 and late.cash.reserved_minor == 222
        assert reconciled.cash.available_minor == 792 and reconciled.cash.reserved_minor == 0
        assert reconciled.order_or_none.pending_replace_ref is None and reconciled.order_or_none.revision == 1
        assert due.cash.available_minor == 792 and due.cash.pending_minor == 500
        assert due.cash == delay.cash and not delay.postings
        assert settled.cash.pending_minor == 0 and settled.cash.available_minor == 1292
        assert settled.custody_or_none.authority_class == "DETERMINISTIC_FIXTURE_ONLY"

        secondary = {frame.kind: frame for frame in result.frames if frame.order_ref == result.frames[-1].order_ref}
        amended = secondary["REPLACE_ACK"]
        assert amended.kind == "REPLACE_ACK" and amended.order_or_none.revision == 2
        assert amended.order_or_none.requested_quanta == 3 and amended.order_or_none.live_quanta == 1
        assert amended.order_or_none.fill_refs == secondary["FILL"].order_or_none.fill_refs
        voided = result.frames[-1]
        assert voided.order_or_none.custody_state == "VOIDED" and voided.order_or_none.terminal_unfilled_quanta == 1
        assert (voided.cash.available_minor, voided.cash.reserved_minor, voided.cash.pending_minor,
                voided.cash.position_cost_minor, voided.cash.fee_paid_minor) == (1291, 0, 0, 0, 4)
        for frame in (first_fill, late, secondary["FILL"]):
            fee = frame.fill_or_none
            charges = tuple(post for post in frame.postings if post.source_event_ref == fee.fee_charge_ref)
            assert len(charges) == 2 and all(post.amount_text == f"0.{fee.fee_minor:02d}" for post in charges)

        pack = resolve_pack(**owner).pack
        frontier = pack.capacity_frontier
        assert frontier.executable_quantity_quanta == 0 and frontier.enumeration.largest_feasible_quanta == 5
        assert frontier.shock.state.value == "REARM_NO_EFFECT" and frontier.shock.reconciliation_ref == restored.event_id
        actions = {row.action.value: row for row in frontier.action_vectors}
        maker, skew, taker, split = (actions[key] for key in ("MAKE", "MAKE_WITH_SKEW", "TAKE", "SPLIT"))
        assert maker.depth_fill_quanta == skew.depth_fill_quanta == 0
        assert maker.economics.maker_fee_per_matched_quantum == Fraction(2, 100)
        assert maker.economics.maker_rebate_per_matched_quantum == Fraction(1, 100)
        assert skew.economics.maker_limit == Decimal("0.40") and skew.economics.maker_queue_interval == (0, 8)
        assert (taker.depth_fill_quanta, split.maker_requested_quanta, split.depth_fill_quanta) == (10, 5, 5)
        assert taker.economics.conditional_net_cash == Fraction(-471, 100)
        assert split.economics.conditional_net_cash == Fraction(-236, 100)
        assert split.economics.maintenance_cash == Fraction(1, 100) and split.economics.rate_operations == 2
        assert split.economics.competitive_decay.adverse_ticks_per_second == -5
        assert len(split.economics.competitive_decay.market_refs) == 2 and len(split.economics.competitive_decay.own_order_refs) == 1
        assert actions["WITHDRAW"].economics is None and actions["CANCEL_REPLACE"].economics is None
        impact = pack.tca_and_markout.impact
        assert len(impact.surface.quantity_quanta) == 2 and len(impact.observation_clocks) == 8
        assert impact.raw_quantiles_cash[1] == (Decimal("0.90"), Decimal("0.04"))
        assert impact.shape_envelope_cash[1] == (Decimal("0.90"), Decimal("0.06"))
        assert not impact.statistical_confidence_qualified

        with pytest.raises(ComputationControlPlaneError, match="LP05_LIFECYCLE_EXACT_ORIGINAL_PROJECTION"):
            replace(result, frames=(*result.frames[:-1], replace(voided, cash=replace(voided.cash, available_minor=1292))))
        with host._lp05_execution_episode_fence_v1():
            _, tape_bytes = store._read_lp05_execution_episode_tape_v1(host, signed)
        payload = result.context.payload
        for target, field, value in (
            (cancel, "sequence", cancel.sequence - 1), (cancel, "sequence", cancel.sequence + 1),
            (reconciled, "reconciliation", ["AMBIGUOUS", []]),
            (None, "rate_expiry_ns", arrival.effective_wall_ns),
        ):
            data = _evidence_canonical_object_v1(tape_bytes)
            if target is None:
                data["operands"]["action_policy"][field] = value
            else:
                data["events"][target.sequence - 1][field] = value
            changed = deterministic_json(data).encode()
            substituted_digest = replace(payload, tape_byte_count=len(changed), tape_sha256=sha256(changed).hexdigest())
            with pytest.raises(ComputationControlPlaneError, match="LP05_LIFECYCLE_ORIGINAL_TAPE_REQUIRED"):
                input_resolver._read_lp05_original_lifecycle_tape_v1(changed, substituted_digest)

        read = SQLiteReferenceAdapterV1._read_lp05_execution_episode_committed_v1
        reads = []

        def changed_second_read(*args):
            original = read(*args)
            reads.append(original)
            return original if len(reads) == 1 else original.replace(b"SUPERSEDED_BY_CANCEL", b"SUPERSEDED_BY_ABSENT", 1)

        with monkeypatch.context() as patch:
            patch.setattr(SQLiteReferenceAdapterV1, "_read_lp05_execution_episode_committed_v1", changed_second_read)
            with pytest.raises(ComputationControlPlaneError, match="LP05_ORIGINAL_TAPE_CHANGED_BEFORE_RETURN"):
                resolve_pack(**owner)
        assert len(reads) == 2 and reads[0] == reads[1] == tape_bytes

        host._revoke_lp05_execution_episode_conformance_v1()
        with pytest.raises(ComputationControlPlaneError, match="LP05_CONFORMANCE_EXPIRED_OR_REVOKED"):
            resolve_pack(**owner)
    finally:
        store.close()


def _check_lp06_original_portfolio_sources_and_no_trade(tmp_path, monkeypatch) -> None:
    from functools import partial
    from fractions import Fraction
    from importlib.util import find_spec
    import os
    from tempfile import TemporaryDirectory

    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import input_resolver, portfolio_economics, service
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.evidence import (
        ComputationEvidenceServiceV1, sign_probability_lifecycle_review_v2,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.model_risk import CalibratedProbabilityModelOwnerV1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.models import (
        CompareWithNoTradeRequestV1, OperationBlockerCodeV1, OperationStatusV1,
        STAGE1_PORTFOLIO_ECONOMICS_BASIS_V1,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.serialization import deterministic_json
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.sqlite_reference import SQLiteReferenceAdapterV1
    from tests.source_evidence import test_s1_pit_data_phase_a_01 as pit_source
    from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_b.test_service_operations import (
        _common, _lp04_request, _lp04_scope_for_source, provision_lp04_review_hosts_v2,
    )
    from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_e import (
        TEST_BUNDLE_ID, TEST_PRINCIPAL_ID, make_resolver,
    )
    from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_f.test_model_risk_llm_matrix import (
        _lp04_fixture_scope,
    )

    if os.name != "nt" or find_spec("cryptography") is None:
        return

    verifier, reviewer, valid_from_ns, valid_until_ns = provision_lp04_review_hosts_v2(
        candidate_ref="SYN::LP06_ORIGINAL_PREDECESSOR_COMPARISON",
    )

    class CountingAdmission:
        def __init__(self, request):
            self.calls = 0
            self.owner = make_resolver(
                operation_id=request.operation_name,
                envelope_overrides={"context_ref": request.context.context_id, "idempotency_key": request.idempotency_key},
            )

        def admit_operation(self, request):
            self.calls += 1
            return self.owner.admit_operation(request)

    host, store, signed = SQLiteReferenceAdapterV1._open_lp05_execution_episode_owner_v1(
        tmp_path, validity_ns=60_000_000_000, lifecycle=True,
    )
    matched_host, matched_store, matched_signed = SQLiteReferenceAdapterV1._open_lp06_portfolio_fixture_owner_v1(
        tmp_path, validity_ns=60_000_000_000,
    )
    execution_args = dict(host_binding=host, store=store, signed_message=signed)
    input_resolver._publish_lp05_execution_episode_conformance_v1(**execution_args)
    matched_args = dict(host_binding=matched_host, store=matched_store, signed_message=matched_signed)
    input_resolver._publish_lp06_original_portfolio_fixture_v1(**matched_args)
    signed_case = input_resolver._resolve_lp06_original_portfolio_fixture_v1(**matched_args)
    assert (
        signed_case.position.opening_available_minor, signed_case.cash.available_minor,
        signed_case.cash.reserve_floor_minor, signed_case.cash.pending_minor, signed_case.cash.accepted_basis_minor,
    ) == (6114, 6000, 5000, 500, 6500)
    assert input_resolver._derive_lp06_fixture_available_cash_v1(signed_case.cash) == Fraction(10)
    assert tuple((row.side, row.cash_delta_minor, row.realized_net_minor, row.after_basis_minor)
                 for row in signed_case.position.history) == (
        ("BUY", -204, None, 204), ("SELL", 39, -12, 153), ("SELL", 51, 0, 102),
    )
    lifecycle = input_resolver._resolve_lp05_execution_lifecycle_v1(**execution_args)
    pending, = (frame for frame in lifecycle.frames if frame.kind == "SETTLEMENT_DELAY")
    assert pending.cash.pending_minor == 500
    def exercise(publication, context):
        registry = input_resolver.CanonicalOwnerPacketRegistryV1()
        lp04 = _lp04_request(publication, context, request_case="LP06_PAIRED_G0")
        request = CompareWithNoTradeRequestV1(
            **dict(_common("compare_with_no_trade", context=context), requested_at=context.as_of,
                   principal_id=TEST_PRINCIPAL_ID, capability_bundle_id=TEST_BUNDLE_ID),
            trade_plan_candidate_id="SYN::LP06::PLAN", no_trade_candidate_id="SYN::LP06::NO_TRADE",
            comparison_basis=STAGE1_PORTFOLIO_ECONOMICS_BASIS_V1,
        )
        authorization = CountingAdmission(request)
        plane = service.QKUComputationControlPlaneV1(owner_registry=registry, agent_capability_resolver=authorization)
        missing = plane.compare_with_no_trade(request)
        assert missing.blocker_codes == (OperationBlockerCodeV1.INPUT_OWNER_MISSING,)
        assert missing.receipt_refs == () and authorization.calls == 1
        assert authorization.owner.last_decision.eligible
        assert authorization.owner.last_decision.runtime_effect_authorized is False

        source = input_resolver.resolve_public_terminal_feature_input_v1(publication=publication, context=context)
        scope = _lp04_scope_for_source(_lp04_fixture_scope(), source)
        owner_key, reviewer_key = object(), object()
        evidence = ComputationEvidenceServiceV1.bind_probability_research_v2(
            reviewer_id=reviewer.public_configuration.service_principal,
            review_context=reviewer_key, verifier_host=verifier,
        )
        model = CalibratedProbabilityModelOwnerV1(
            scope=scope, evidence_owner=evidence, owner_context=owner_key, artifact_directory=tmp_path,
        )
        proof_ref = "SYN::LP06::JEFFREYS_DATA_ONLY_SUPPORT"
        comparator_review = sign_probability_lifecycle_review_v2(
            reviewer_host=reviewer, issuer_principal=verifier.public_configuration.service_principal,
            action="EXACT_COMPARATOR", root_evidence_ref=proof_ref,
            record=(scope, scope.scope_id, scope.profile_id, 60, 99, proof_ref, None,
                    context.as_of, scope.valid_until_utc),
            valid_from_wall_ns=valid_from_ns, valid_until_wall_ns=valid_until_ns,
        )
        signed_comparator = evidence.issue_probability_comparator_v2(
            review_context=reviewer_key, target_scope=scope, fit_profile_id=scope.profile_id,
            fit_scope_id=scope.scope_id, positive_clusters=60, fit_clusters=99, proof_ref=proof_ref,
            valid_from=context.as_of, valid_until=scope.valid_until_utc, signed_review=comparator_review,
        )
        model.install_comparator_v2(owner_context=owner_key, receipt=signed_comparator)
        registry.bind_terminal_probability_owner_v2(model, owner_context=owner_key)
        expected_score = model.resolve_terminal_probability_v2(request=lp04, source=source)
        assert expected_score.probability_yes_given_valid == Decimal("0.605")
        matched_registry = input_resolver.CanonicalOwnerPacketRegistryV1()
        matched_registry.bind_terminal_probability_owner_v2(model, owner_context=owner_key)
        matched_registry._bind_portfolio_economics_local_sources_v1(
            probability_request=lp04, execution_host=matched_host, execution_store=matched_store,
            execution_authorization=matched_signed, matched_case=True,
        )
        matched_request = replace(
            request, trade_plan_candidate_id="LP06::LOCAL_TEST::ENTER", no_trade_candidate_id="LP06::LOCAL_TEST::NO_TRADE",
        )
        matched_admission = CountingAdmission(matched_request)
        matched_plane = service.QKUComputationControlPlaneV1(
            owner_registry=matched_registry, agent_capability_resolver=matched_admission,
        )
        kernels = []
        evaluate = portfolio_economics.evaluate_portfolio_economics_v1

        def observe_kernel(projection):
            kernel = evaluate(projection)
            kernels.append(kernel)
            return kernel

        with monkeypatch.context() as observed:
            observed.setattr(portfolio_economics, "evaluate_portfolio_economics_v1", observe_kernel)
            decision = matched_plane.compare_with_no_trade(matched_request)
        assert decision.status is OperationStatusV1.SUCCEEDED, decision
        assert matched_admission.calls == 1 and matched_admission.owner.last_decision.eligible
        assert len(kernels) == 6
        kernel = kernels[0]
        comparison = decision.comparison.economic_comparison
        assert comparison.context is kernel.context and kernel.no_effect_flags is NO_EFFECTS_V1
        assert comparison.context.input_lock_id.startswith("LP06::MATCHED_INPUT_LOCK::")
        assert {source.no_void_proof_ref, expected_score.request_input_lock_id} <= set(comparison.context.source_refs)
        states = portfolio_economics.PortfolioDecisionStateV1
        assert comparison.state is states.CANDIDATE_NO_EFFECT
        assert comparison.comparison_basis is portfolio_economics.ComparisonBasisV1.FINITE_SCENARIO_EXPECTATION
        native_matched = service.QKUComputationControlPlaneV1(
            owner_registry=matched_registry, agent_capability_resolver=matched_admission.owner,
        )
        gate_check = service._require_public_compute_policy_v1
        checked_locks = []

        def record_current_gate_check(*, original_economics=None):
            gate_check(original_economics=original_economics)
            checked_locks.append(original_economics.input_lock_id)

        def evaluate_after_current_gate_check(projection):
            assert checked_locks == [projection.context.input_lock_id]
            return evaluate(projection)

        with monkeypatch.context() as dependency_order:
            dependency_order.setattr(service, "_require_public_compute_policy_v1", record_current_gate_check)
            dependency_order.setattr(portfolio_economics, "evaluate_portfolio_economics_v1", evaluate_after_current_gate_check)
            native_decision = native_matched.compare_with_no_trade(matched_request)
        ap2_result, economic_use = service._read_public_agent_policy_evaluation_v1(native_decision)
        assert economic_use.state == "EXACT_LP06_OWNER_COMPARISON"
        assert economic_use.economic_decision_ref == native_decision.comparison.result_id
        assert economic_use.input_lock_ref == native_decision.comparison.economic_comparison.context.input_lock_id
        assert economic_use.source_receipt_refs == native_decision.receipt_refs
        assert ap2_result.fusion.economic_decision_receipt_ref_or_explicit_absence == economic_use.economic_decision_ref
        assert ap2_result.record_eligible is False
        gates = {gate.gate_id: gate for gate in ap2_result.fusion.gate_results}
        assert all(gate.state.value == "PASS" for gate in gates.values())
        assert source.book_publication_ref in gates["AP2-G05"].evidence_refs
        assert source.terms_ref in gates["AP2-G06"].evidence_refs
        assert signed_comparator.receipt_id in gates["AP2-G07"].evidence_refs
        assert set(economic_use.restrictive_controls) <= set(ap2_result.capability_receipt.required_restrictive_controls)
        candidate_choice, baseline_choice = (matched_request.trade_plan_candidate_id,), (matched_request.no_trade_candidate_id,)
        assert comparison.selected_choice == candidate_choice and comparison.baseline_choice == baseline_choice
        pair, = (item for item in comparison.comparisons if item.left == candidate_choice and item.right == baseline_choice)
        assert pair.lower == pair.upper == Fraction(1, 2)
        branches = dict(kernel.cashflows.branches_by_choice)
        assert tuple(branch.projected_net_cash for branch in branches[candidate_choice]) == (
            Fraction(48, 5), Fraction(7), Fraction(13, 5), Fraction(5),
        )
        assert tuple(branch.projected_net_cash for branch in branches[baseline_choice]) == (
            Fraction(7), Fraction(7), Fraction(5), Fraction(5),
        )
        assert kernel.exposure.current_obligation_refs
        assert all(set(branch.obligation_refs) == set(kernel.exposure.current_obligation_refs)
                   for branch in branches[baseline_choice])
        assert branches[baseline_choice][-1].capital_lock[-1].locked_cash == Fraction(51, 50)
        assert branches[baseline_choice][0].capital_lock[-1].locked_cash == 0
        actions = {action.action_kind.value: action for action in kernel.forward_values.axes[0]}
        reduce_choice, exit_choice = (actions["REDUCE"].action_id,), (actions["EXIT"].action_id,)
        assert actions["REDUCE"].quantity_quanta == 1 and actions["EXIT"].quantity_quanta == 2
        assert tuple(branch.projected_net_cash for branch in branches[reduce_choice]) == (
            Fraction(161, 25), Fraction(7), Fraction(136, 25), Fraction(5),
        )
        assert tuple(branch.projected_net_cash for branch in branches[exit_choice]) == (
            Fraction(147, 25), Fraction(7), Fraction(147, 25), Fraction(5),
        )
        assert branches[reduce_choice][0].capital_lock[1].locked_cash == Fraction(51, 100)
        assert branches[exit_choice][0].capital_lock[1].locked_cash == 0
        assert branches[exit_choice][-1].capital_lock[-1].locked_cash == Fraction(51, 50)
        expected_by_choice = {row.choice: row.expected_net_cash for row in kernel.forward_values.values}
        assert {choice: expected_by_choice[choice] for choice in (baseline_choice, reduce_choice, exit_choice)} == {
            baseline_choice: Fraction(621, 100), reduce_choice: Fraction(3039, 500), exit_choice: Fraction(2973, 500),
        }
        assert {tuple((actions[name].action_id,)) for name in ("NO_TRADE", "HOLD", "SETTLE")} in (
            set(group) for group in comparison.equivalent_choices
        )
        reentry_choice = (actions["REENTER"].action_id,)
        reentry, = (row for row in kernel.exposure.choices if row.choice == reentry_choice)
        assert "FRESH_REENTRY_EVIDENCE_UNAVAILABLE" in reentry.failures
        campaign = kernel.forward_values.campaign
        assert campaign.realized_net_cash == Fraction(-3, 25)
        assert campaign.posted_net_cash == Fraction(9, 10)
        assert campaign.gross_costs == Fraction(1, 50)
        assert campaign.peak_exposure_upper_cash == Fraction(51, 25)
        assert campaign.capital_time_cash_seconds == Fraction(561, 10)
        assert len(campaign.child_refs) == 2
        assert len(campaign.remaining_lot_balances) == 1
        assert campaign.remaining_lot_balances[0][1:] == (Fraction(2), Fraction(51, 50))
        concentration = {
            resource.constraint.constraint_id.split("::")[1]: resource.usage
            for choice in kernel.exposure.choices if choice.choice == candidate_choice
            for resource in choice.constraints
            if resource.constraint.constraint_id.split("::")[1] in {"EVENT", "MODEL", "SOURCE", "SETTLEMENT"}
        }
        assert concentration == dict.fromkeys(("EVENT", "MODEL", "SOURCE", "SETTLEMENT"), Fraction(7))
        candidate_constraints = next(row.constraints for row in kernel.exposure.choices if row.choice == candidate_choice)
        funding, = (row for row in candidate_constraints if row.constraint.kind.value == "CASH_TOTAL")
        assert funding.constraint.upper == Fraction(551, 50)
        assert signed_case.cash.reserve_policy_ref in comparison.context.source_refs
        arms = {row.arm_id: row for row in comparison.conditional_sensitivities}
        for arm_id, expected_state, expected_cash in (
            ("PRICE_CONDITIONAL", states.CANDIDATE_NO_EFFECT, Fraction(27, 50)),
            ("FEE_CONDITIONAL", states.NO_TRADE, Fraction(-13, 50)),
            ("NONFILL_CONDITIONAL", states.NO_TRADE, Fraction(0)),
            ("RISK_CONDITIONAL", states.NO_TRADE, Fraction(1, 2)),
            ("CONCENTRATION_CONDITIONAL", states.NO_TRADE, Fraction(1, 2)),
        ):
            arm = arms[arm_id]
            assert (arm.state, arm.candidate_incremental_cash) == (expected_state, expected_cash)
            assert arm.conditional_assumption_ref in comparison.context.source_refs
        assert any(reason.startswith("TRADE_WORST_LOSS::") for reason in arms["RISK_CONDITIONAL"].reasons)
        assert any(reason.startswith("EXPOSURE::EVENT::") for reason in arms["CONCENTRATION_CONDITIONAL"].reasons)
        wire = json.loads(deterministic_json(decision))["comparison"]["economic_comparison"]
        assert wire["hurdle_cash"] == {"numerator": "1", "denominator": "10"}
        assert len(wire["conditional_sensitivities"]) == len(arms) == 5
        assert all(result.context.input_lock_id == comparison.context.input_lock_id for result in kernels)

        foreign = matched_plane.compare_with_no_trade(replace(matched_request, trade_plan_candidate_id="SYN::FOREIGN_PLAN"))
        assert foreign.status is OperationStatusV1.BLOCKED
        assert foreign.blocker_codes == (OperationBlockerCodeV1.INPUT_SCOPE_MISMATCH,)
        assert foreign.receipt_refs == () and foreign.comparison.economic_comparison is None
        broader_model = CalibratedProbabilityModelOwnerV1(
            scope=scope, evidence_owner=evidence, owner_context=owner_key, artifact_directory=tmp_path,
        )
        broader_scope = "SYN::LP06::BROADER_ROLE07_SCOPE"
        broader_authority = "SYN::LP06::BROADER_RESEARCH_AUTH"
        broader_review = sign_probability_lifecycle_review_v2(
            reviewer_host=reviewer, issuer_principal=verifier.public_configuration.service_principal,
            action="BROADER_COMPARATOR", root_evidence_ref=proof_ref,
            record=(scope, broader_scope, scope.profile_id, 60, 99, proof_ref, broader_authority,
                    context.as_of, scope.valid_until_utc),
            valid_from_wall_ns=valid_from_ns, valid_until_wall_ns=valid_until_ns,
        )
        broader = evidence.issue_probability_comparator_v2(
            review_context=reviewer_key, target_scope=scope, fit_profile_id=scope.profile_id,
            fit_scope_id=broader_scope, positive_clusters=60, fit_clusters=99, proof_ref=proof_ref,
            broader_authority_ref=broader_authority, valid_from=context.as_of, valid_until=scope.valid_until_utc,
            signed_review=broader_review,
        )
        broader_model.install_comparator_v2(owner_context=owner_key, receipt=broader)
        assert broader_model.resolve_terminal_probability_v2(request=lp04, source=source).fallback_scope == "BROADER_RESEARCH_SCOPE"
        broader_registry = input_resolver.CanonicalOwnerPacketRegistryV1()
        broader_registry.bind_terminal_probability_owner_v2(broader_model, owner_context=owner_key)
        broader_registry._bind_portfolio_economics_local_sources_v1(
            probability_request=lp04, execution_host=matched_host, execution_store=matched_store,
            execution_authorization=matched_signed, matched_case=True,
        )
        broader_plane = service.QKUComputationControlPlaneV1(
            owner_registry=broader_registry, agent_capability_resolver=CountingAdmission(matched_request),
        )
        wrong_model_group = broader_plane.compare_with_no_trade(matched_request)
        assert wrong_model_group.status is OperationStatusV1.BLOCKED
        assert wrong_model_group.blocker_codes == (OperationBlockerCodeV1.INPUT_SCOPE_MISMATCH,)
        assert wrong_model_group.receipt_refs == () and wrong_model_group.comparison.economic_comparison is None
        registry._bind_portfolio_economics_local_sources_v1(
            probability_request=lp04, execution_host=host, execution_store=store, execution_authorization=signed,
        )
        primary = plane.compare_with_no_trade(request)
        assert authorization.calls == 2
        assert primary.status is OperationStatusV1.BLOCKED
        assert primary.blocker_codes == (OperationBlockerCodeV1.INPUT_SCOPE_MISMATCH,)
        assert primary.comparison.terminal_route == "NO_TRADE_KEEP_OBLIGATIONS"
        assert primary.comparison.downstream_blocker_ref == "LP06::COMMON_SOURCE_SCOPE_UNAVAILABLE"
        assert primary.comparison.economic_comparison is None
        assert primary.context == request.context and primary.comparison.no_authority_flag is True
        original_lock = primary.comparison.evidence_refs[0]
        assert original_lock.startswith("LP06::PREDECESSOR_INPUT_LOCK::")
        assert len(original_lock.rsplit("::", 1)[-1]) == 64

        assert (source.instrument_id, lifecycle.context.payload.instrument_id) == (
            "SYNTHETIC-TICKER", "LP05::SYNTHETIC_KALSHI_INSTRUMENT",
        )
        assert {source.book_publication_ref, source.no_void_proof_ref, lifecycle.context.transaction_ref,
                pending.event_id} <= set(primary.comparison.evidence_refs)
        assert primary.receipt_refs == tuple(dict.fromkeys((
            source.book_publication_ref, source.schedule_publication_ref, lifecycle.context.transaction_ref,
            signed_comparator.receipt_id,
        )))
        assert expected_score.request_input_lock_id in primary.comparison.evidence_refs
        native_unmatched = service.QKUComputationControlPlaneV1(owner_registry=registry, agent_capability_resolver=authorization.owner)
        native_abstention = native_unmatched.compare_with_no_trade(request)
        no_trade_policy, unavailable = service._read_public_agent_policy_evaluation_v1(native_abstention)
        assert unavailable.state == "UNAVAILABLE_EXACT_LP06_CONTEXT" and unavailable.economic_decision_ref is None
        assert unavailable.blocker_ref == "LP06::COMMON_SOURCE_SCOPE_UNAVAILABLE"
        assert unavailable.input_lock_ref == original_lock and pending.event_id in unavailable.evidence_refs
        assert set(unavailable.restrictive_controls) <= set(no_trade_policy.capability_receipt.required_restrictive_controls)
        assert len(no_trade_policy.root_refs) == 5
        assert plane.compare_with_no_trade(request) == primary and authorization.calls == 3
        changed = plane.compare_with_no_trade(replace(request, trade_plan_candidate_id="SYN::LP06::OTHER_PLAN"))
        assert changed.blocker_codes == primary.blocker_codes and authorization.calls == 4
        assert changed.comparison.evidence_refs[0] != original_lock
        assert changed.comparison.evidence_refs[1:] == primary.comparison.evidence_refs[1:]

        finalize = service._finalize_public_response_v1

        def revoke_at_release(**kwargs):
            response = finalize(**kwargs)
            host._revoke_lp05_execution_episode_conformance_v1()
            return response

        with monkeypatch.context() as fault:
            fault.setattr(service, "_finalize_public_response_v1", revoke_at_release)
            changed = plane.compare_with_no_trade(request)
        assert authorization.calls == 5
        assert changed.status is OperationStatusV1.BLOCKED and changed.receipt_refs == ()
        assert changed.comparison.downstream_blocker_ref == "LP06::ORIGINAL_OWNER_READ_UNAVAILABLE"
        assert changed.comparison.economic_comparison is None

        def revoke_matched_at_release(**kwargs):
            response = finalize(**kwargs)
            matched_host._revoke_lp05_execution_episode_conformance_v1()
            return response

        with monkeypatch.context() as fault:
            fault.setattr(service, "_finalize_public_response_v1", revoke_matched_at_release)
            rejected = native_matched.compare_with_no_trade(matched_request)
        assert rejected.status is OperationStatusV1.BLOCKED and rejected.receipt_refs == ()
        assert rejected.comparison.economic_comparison is None
        restricted, unavailable = service._read_public_agent_policy_evaluation_v1(rejected)
        assert unavailable.state == "UNAVAILABLE_EXACT_LP06_CONTEXT" and unavailable.economic_decision_ref is None
        assert len(restricted.root_refs) == 5

    try:
        with monkeypatch.context() as temporary:
            temporary.setattr(pit_source, "TemporaryDirectory", partial(TemporaryDirectory, dir=tmp_path))
            pit_source._exercise_lp04_kalshi_terminal_schedule(exercise, no_void=True)
    finally:
        store.close()
        matched_store.close()


def _check_lp05_offline_execution_episode_owner(tmp_path, monkeypatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from fractions import Fraction
    from importlib.util import find_spec
    import os
    import sqlite3
    from time import sleep, time_ns

    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import execution_science
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import PersistenceContractError
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.input_resolver import (
        _publish_lp05_execution_episode_conformance_v1, _resolve_lp05_execution_episode_conformance_v1,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.sqlite_reference import (
        SQLiteReferenceAdapterV1,
    )

    open_owner = SQLiteReferenceAdapterV1._open_lp05_execution_episode_owner_v1
    if os.name != "nt":
        with pytest.raises(ComputationControlPlaneError, match="LP05_NATIVE_STORE_CONTAINMENT_UNAVAILABLE"):
            open_owner(tmp_path, validity_ns=30_000_000_000)
        return

    if find_spec("cryptography") is None:
        with pytest.raises(ComputationControlPlaneError) as unavailable:
            open_owner(tmp_path, validity_ns=30_000_000_000)
        assert unavailable.value.reason_code is ReasonCode.EVIDENCE_AUTHORITY_UNAVAILABLE
        return

    def resolve(host, store, signed):
        return _resolve_lp05_execution_episode_conformance_v1(host_binding=host, store=store, signed_message=signed)

    def publish(host, store, signed):
        _publish_lp05_execution_episode_conformance_v1(host_binding=host, store=store, signed_message=signed)

    host, store, signed = open_owner(tmp_path, validity_ns=30_000_000_000)
    try:
        with pytest.raises(ComputationControlPlaneError, match="LP05_NEW_ORIGINAL_DISPOSABLE_STORE_REQUIRED"):
            SQLiteReferenceAdapterV1.open_evidence_store_v1(
                host_binding=host, store_binding=host.public_configuration.store_bindings[0],
                owned_role_root=Path(store.database_path).parent, busy_timeout_ms=0, max_transaction_attempts=1,
            )
        with pytest.raises(ComputationControlPlaneError) as unpublished:
            resolve(host, store, signed)
        assert unpublished.value.reason_code is ReasonCode.EVIDENCE_PUBLICATION_UNPROVEN

        def interrupted_readback(*args):
            raise PersistenceContractError(ReasonCode.PERSISTENCE_UNAVAILABLE, "synthetic readback interruption")

        with monkeypatch.context() as patch_read:
            patch_read.setattr(SQLiteReferenceAdapterV1, "_read_lp05_execution_episode_committed_v1", interrupted_readback)
            with pytest.raises(ComputationControlPlaneError, match="synthetic readback interruption"):
                publish(host, store, signed)
        with pytest.raises(ComputationControlPlaneError) as pending_readback:
            resolve(host, store, signed)
        assert pending_readback.value.reason_code is ReasonCode.EVIDENCE_PUBLICATION_UNPROVEN
        publish(host, store, signed)
        publish(host, store, signed)
        assert store._connection.execute("SELECT count(*) FROM receipt_records").fetchone() == (1,)
        output = resolve(host, store, signed)
        assert output.use == "LOCAL_TEST" and output.fit.no_order_authority
        assert output.store_id == host.public_configuration.store_bindings[0].store_id
        assert output.transaction_ref.startswith(output.tape_record_id + "::")
        assert output.fit.horizons[0].quantity_pmf == (
            (0, Fraction(2, 3)), (5, Fraction(1, 3)), (10, Fraction(0)),
        )
        assert output.fit.horizons[-1].quantity_pmf == (
            (0, Fraction(0)), (5, Fraction(1, 3)), (10, Fraction(2, 3)),
        )
        assessment = output.assessment
        context = assessment.context
        assert (context.payload.use, context.payload.profile_id, context.payload.instrument_id) == (
            "LOCAL_TEST", "KALSHI_US_DCM_DIRECT", "LP05::SYNTHETIC_KALSHI_INSTRUMENT",
        )
        assert context.payload.tape_sha256 == output.tape_sha256
        assert context.source_rights_ref == "LP05::LOCAL_TEST::FIXED_SYNTHETIC_TEMPLATE"
        assert context.parameter_ref == "LP05::LOCAL_TEST::FROZEN_EXECUTION_CELL"
        assert context.no_effect_flags is NO_EFFECTS_V1
        with host._lp05_execution_episode_fence_v1():
            _, tape_bytes = store._read_lp05_execution_episode_tape_v1(host, signed)
        _assert_lp05_original_quantity_lifecycle_v1(tape_bytes, output)
        assert all(child.context is context for child in (
            assessment.fill_and_queue, assessment.tca_and_markout, assessment.capacity_frontier,
            assessment.abstention,
        ))
        assert assessment.fill_and_queue.local_fit is output.fit
        assert assessment.fill_and_queue.unavailable_inputs == ("NATIVE_QUEUE_HISTORY", "ACCEPTED_MARKET_FILL_MODEL")
        assert assessment.tca_and_markout.unavailable_inputs == (
            "ORIGINAL_EXECUTION_PRICES", "ORIGINAL_EXECUTABLE_BENCHMARKS", "EFFECTIVE_FEES_AND_REBATES",
            "ACCEPTED_IMPACT_SURFACE",
        )
        assert assessment.capacity_frontier.largest_feasible_quanta is None
        assert assessment.capacity_frontier.executable_quantity_quanta == 0
        assert assessment.capacity_frontier.unavailable_inputs == (
            "ADMITTED_CAPACITY_GRID_AND_LIMITS", "ACCEPTED_FILL_COST_AND_FLOW_BOUNDS",
        )
        assert assessment.abstention.terminal_route == "ABSTAIN_SOURCE_INVALID"
        assert assessment.abstention.blockers == (
            "ABSTAIN_SOURCE_INVALID", "ABSTAIN_VENUE_SEMANTICS", "ABSTAIN_PIT_SEQUENCE", "ABSTAIN_FEATURE_INVALID",
            "ABSTAIN_MODEL_INVALID", "ABSTAIN_INSUFFICIENT_EVIDENCE", "ABSTAIN_UNCERTAINTY", "ABSTAIN_RESOURCE",
        )
        checks = dict(assessment.abstention.market_use_checks)
        assert checks["ABSTAIN_CALIBRATION_DRIFT"] == checks["NO_TRADE_ZERO_CAPACITY"] == "UNEVALUATED"
        with pytest.raises(TypeError):
            replace(output, use="MODEL_FIT")
        with pytest.raises(ComputationControlPlaneError, match="LP05_CONFORMANCE_FIXED_CELL"):
            replace(context.payload, profile_id="GEMINI_TITAN_DIRECT")
        with pytest.raises(ComputationControlPlaneError, match="LP05 conformance context"):
            replace(context, transaction_ref="LP05::DIFFERENT_TRANSACTION")
        with pytest.raises(ComputationControlPlaneError, match="LP05 fit does not match"):
            replace(assessment.fill_and_queue, local_fit=replace(output.fit, support_quanta=(0, 10)))
        with pytest.raises(ComputationControlPlaneError, match="complete ordered precedence table"):
            replace(assessment.abstention, market_use_checks=assessment.abstention.market_use_checks[::-1])

        other_host, other_store, other_message = open_owner(tmp_path, validity_ns=30_000_000_000)
        try:
            with pytest.raises(ComputationControlPlaneError):
                resolve(host, store, other_message)
            with pytest.raises(ComputationControlPlaneError):
                resolve(host, other_store, signed)
            publish(other_host, other_store, other_message)
            other_output = resolve(other_host, other_store, other_message)
            with pytest.raises(ComputationControlPlaneError, match="same original context"):
                replace(assessment, capacity_frontier=other_output.assessment.capacity_frontier)
            with pytest.raises(ComputationControlPlaneError, match="LP05_LOCAL_ASSESSMENT_SOURCE_MISMATCH"):
                replace(output, assessment=other_output.assessment)
        finally:
            other_store.close()

        real_fit = execution_science.fit_execution_fill_quantities_v1

        def revoked_during_fit(**kwargs):
            result = real_fit(**kwargs)
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(host._revoke_lp05_execution_episode_conformance_v1).result(timeout=3)
            return result

        with monkeypatch.context() as patch_fit:
            patch_fit.setattr(execution_science, "fit_execution_fill_quantities_v1", revoked_during_fit)
            with pytest.raises(ComputationControlPlaneError, match="LP05_CONFORMANCE_EXPIRED_OR_REVOKED"):
                resolve(host, store, signed)
        with pytest.raises(ComputationControlPlaneError, match="LP05_CONFORMANCE_EXPIRED_OR_REVOKED"):
            resolve(host, store, signed)
    finally:
        store.close()

    for changed in (False, True):
        copied_host, copied_store, copied_message = open_owner(tmp_path, validity_ns=30_000_000_000)
        try:
            with copied_host._lp05_execution_episode_fence_v1():
                _, row, _ = copied_store._lp05_execution_episode_store_row_v1(copied_host, copied_message)
                if changed:
                    body = row[-1].replace("SYNTHETIC::FULL", "SYNTHETIC::FAKE", 1)
                    assert body != row[-1] and len(body) == len(row[-1])
                    row = (*row[:-1], body)
                # Simulate externally preloaded bytes in this disposable store.
                copied_store._connection.execute("BEGIN IMMEDIATE")
                copied_store._connection.execute("INSERT INTO receipt_records VALUES(?,?,?,?,?)", row)
                with pytest.raises(ComputationControlPlaneError, match="LP05_COMMITTED_READ_REQUIRES_IDLE_STORE"):
                    resolve(copied_host, copied_store, copied_message)
                copied_store._connection.execute("COMMIT")
            with pytest.raises(ComputationControlPlaneError, match="LP05_ORIGINAL_SYNTHETIC_PUBLICATION_REQUIRED"):
                resolve(copied_host, copied_store, copied_message)
            with pytest.raises(ComputationControlPlaneError, match="LP05_UNIQUE_SYNTHETIC_TAPE"):
                publish(copied_host, copied_store, copied_message)
        finally:
            copied_store.close()

    mutated_host, mutated_store, mutated_message = open_owner(tmp_path, validity_ns=30_000_000_000)
    try:
        publish(mutated_host, mutated_store, mutated_message)
        original = resolve(mutated_host, mutated_store, mutated_message)

        connection = mutated_store._connection
        stored, = connection.execute(
            "SELECT payload_json FROM receipt_records WHERE record_id=?", (original.tape_record_id,),
        ).fetchone()
        altered = stored.replace("SYNTHETIC::FULL", "SYNTHETIC::FAKE", 1)
        assert altered != stored and len(altered.encode()) == len(stored.encode())
        with pytest.raises(sqlite3.IntegrityError, match="append-only table"):
            connection.execute("UPDATE receipt_records SET payload_json=? WHERE record_id=?",
                               (altered, original.tape_record_id))

        # Keep native guards in force. Inject equal-length changed bytes at the
        # authenticated reader boundary after its genuine native read completes.
        real_read = SQLiteReferenceAdapterV1._read_lp05_execution_episode_committed_v1
        reads = []

        def altered_readback(*args):
            tape = real_read(*args)
            reads.append(tape)
            return tape if len(reads) == 1 else tape.replace(b"SYNTHETIC::FULL", b"SYNTHETIC::FAKE", 1)

        with monkeypatch.context() as patch_read:
            patch_read.setattr(SQLiteReferenceAdapterV1, "_read_lp05_execution_episode_committed_v1", altered_readback)
            with pytest.raises(ComputationControlPlaneError, match="LP05_ORIGINAL_TAPE_CHANGED_BEFORE_RETURN"):
                resolve(mutated_host, mutated_store, mutated_message)
        assert len(reads) == 2 and reads[0] == reads[1]
        assert time_ns() < original.exclusive_expiry_wall_ns
    finally:
        mutated_store.close()


    # Allow for native store setup and the first read on this runner, then
    # cross the signed expiry while the fit is still in progress.
    expiring_host, expiring_store, expiring_signed = open_owner(tmp_path, validity_ns=30_000_000_000)
    try:
        publish(expiring_host, expiring_store, expiring_signed)
        expiry = expiring_host.public_configuration.verification_keys[0].exclusive_expiry_wall_ns
        fit_windows = []

        def expired_during_fit(**kwargs):
            began = time_ns()
            result = real_fit(**kwargs)
            sleep(max(0, expiry - time_ns()) / 10**9 + 0.002)
            fit_windows.append((began, time_ns()))
            return result

        with monkeypatch.context() as patch_fit:
            patch_fit.setattr(execution_science, "fit_execution_fill_quantities_v1", expired_during_fit)
            with pytest.raises(ComputationControlPlaneError, match="LP05_CONFORMANCE_EXPIRED_OR_REVOKED"):
                resolve(expiring_host, expiring_store, expiring_signed)
            with pytest.raises(ComputationControlPlaneError, match="LP05_CONFORMANCE_EXPIRED_OR_REVOKED"):
                resolve(expiring_host, expiring_store, expiring_signed)
        (began, ended), = fit_windows
        assert began < expiry <= ended, (began, expiry, ended)
    finally:
        expiring_store.close()


def _register_lp08_no_trade_kernel(store, *, publication, context, decision_ref, subject, owner_context,
                                  exercise_negatives=False):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import portfolio_economics as lp06
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.persistence import _lp08_ref_v1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.serialization import deterministic_json

    # The three enrolled source owners sign their own original closed-state views.
    accounting_key, risk_key, custody_key = (Ed25519PrivateKey.generate() for _ in range(3))
    pairs = tuple(zip(lp06._LP06_BASELINE_INPUT_ROLES_V1, (accounting_key, risk_key, custody_key), strict=True))
    scope = dict(publication=publication, context=context, decision_ref=decision_ref,
        verification_keys=tuple((principal, key.public_key().public_bytes_raw().hex())
                                for (_, principal), key in pairs),
        signer=Ed25519PrivateKey.generate(), expires_utc_ns=store._expires, owner_context=owner_context,
    )
    if exercise_negatives:
        with pytest.raises(ComputationControlPlaneError, match="subject"):
            lp06._LP06ResearchNoTradeOwnerV1._bind_lp08_kernel_issuer_v1(
                store, subject=replace(subject, yes_bid_text="0.49"), **scope,
            )
    owner, trust, original_authority = lp06._LP06ResearchNoTradeOwnerV1._bind_lp08_kernel_issuer_v1(
        store, subject=subject, **scope,
    )
    observed = store._now_v1(trust.expires_utc_ns)
    ledger = _lp08_ref_v1("LP06_FUNDING_PARTITION", subject.subject_ref, trust.enrollment_ref)
    funding = _lp08_ref_v1("LP06_FUNDING_EVENT", ledger)
    custody = _lp08_ref_v1("LP06_ORIGINAL_CLOSED_CUSTODY", ledger)
    risk = _lp08_ref_v1("LP06_ORIGINAL_BASELINE_LIMITS", ledger)
    cash_original = dict(ledger_basis=ledger, funding_ref=funding, settled_cash="60.00", reserve_floor="50.00",
        reserved_cash="0.00", pending_cash="0.00", protected_cash="0.00", quarantined_cash="0.00",
        account_balance_cut_ns=subject.valuation_cutoff_ns)
    risk_original = dict(ledger_basis=ledger, risk_ref=risk, daily_realized_loss="0", weekly_realized_loss="0",
        constraints=tuple((kind.value,
            "USD" if kind in lp06._CASH_CONSTRAINTS else "CONTRACT" if kind is lp06.PortfolioConstraintKindV1.EXPOSURE else "COUNT",
            "0", "10" if kind in (lp06.PortfolioConstraintKindV1.CASH_TOTAL,
                                 lp06.PortfolioConstraintKindV1.CASH_PARTITION_TIME_SCENARIO) else "0")
            for kind in lp06.PortfolioConstraintKindV1))
    custody_original = dict(ledger_basis=ledger, snapshot_ref=custody, inventory_closed=True,
        open_orders=(), positions=(), obligations=(), settled_cash="60.00", account_balance_cut_ns=subject.valuation_cutoff_ns,
        horizon_ns=1_000_000_000, scenario_rows=tuple(
            dict(outcome=outcome, opening_cash="60.00", closing_cash="60.00", capital_locked="0.00", obligations=())
            for outcome in ("RESOLVES_YES", "RESOLVES_NO", "VOID", "UNRESOLVED_OR_DELAYED")
        ))
    identity = owner._identity_v1(subject, context)
    def signed(index, original):
        (gate, principal), key = pairs[index]
        body = deterministic_json(dict(identity, principal=principal, key_ref=key.public_key().public_bytes_raw().hex(),
            purpose=gate, audience=lp06.LP06_LP08_COMPUTE_AUDIENCE_V1, available_utc_ns=observed,
            expires_utc_ns=trust.expires_utc_ns, original=original))
        return lp06._LP06SignedBaselineOriginalV1(
            body, key.sign(lp06._lp06_baseline_signature_bytes_v1(gate, body)).hex(),
        )

    original_inputs = (cash_original, risk_original, custody_original)
    signed_inputs = tuple(signed(index, original) for index, original in enumerate(original_inputs))
    if exercise_negatives:
        for index, bad_original, reason in (
            (0, dict(cash_original, account_balance_cut_ns=subject.valuation_cutoff_ns + 1), "closed custody unavailable"),
            (1, dict(risk_original, constraints=risk_original["constraints"][:-1]), "risk limits"),
            (2, dict(custody_original, obligations=("UNACCOUNTED_SETTLEMENT",)), "closed custody unavailable"),
            (2, dict(custody_original, scenario_rows=custody_original["scenario_rows"][:-1]), "disclosed owner scenarios"),
        ):
            proposed = list(signed_inputs)
            proposed[index] = signed(index, bad_original)
            with pytest.raises(ComputationControlPlaneError, match=reason):
                owner._register_lp08_inputs_v1(subject=subject, context=context, signed_inputs=tuple(proposed),
                                               owner_context=owner_context)
        with pytest.raises(ComputationControlPlaneError, match="original owner signature rejected"):
            owner._register_lp08_inputs_v1(subject=subject, context=context, signed_inputs=signed_inputs[::-1],
                                           owner_context=owner_context)
        missing = _lp08_ref_v1(lp06._LP06_KERNEL_RECORD_V1, "INPUTS", trust.enrollment_ref, decision_ref)
        with store._database_v1(read_only=True) as reader:
            assert store._read_v1(reader, lp06._LP06_KERNEL_RECORD_V1, missing, allow_missing=True) is None
    input_ref = owner._register_lp08_inputs_v1(subject=subject, context=context, signed_inputs=signed_inputs,
                                             owner_context=owner_context)
    receipt_ref = owner._issue_lp08_kernel_v1(subject=subject, context=context, input_envelope_ref=input_ref,
                                              owner_context=owner_context)
    return owner, receipt_ref, trust, original_authority


def _check_lp08_original_no_trade_kernel(tmp_path, monkeypatch):
    import os
    import tempfile
    from datetime import UTC, datetime, timedelta
    from fractions import Fraction
    from src.qtt.stage1_prediction_markets.orderbook_event_state_snapshot.handoff import _require_public_publication_handle_v1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import input_resolver, portfolio_economics as lp06
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.models import ComputationScopeV1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.parameter_policy import LP08_RESEARCH_CONFORMANCE_PROFILE_REF_V1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.persistence import LP08ResearchStoreV1
    from tests.source_evidence.test_s1_pit_data_phase_a_01 import _assert_lp02_kalshi_native_translation
    from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_b.test_service_operations import _context, _text_record
    from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_e import make_resolver

    if os.name != "nt":
        return
    observed = []

    def check(publication, *, venue_owner):
        entry = _require_public_publication_handle_v1(publication=publication)
        state, = entry[3].values()
        at = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=(entry[8] + 999) // 1000)
        context = replace(_context(component_ids=("MATH-04",)), context_id="SYN::LP08::LP06_KERNEL",
            as_of=at, observed_at=at, source_epoch_id=entry[10], input_version=entry[11],
            scope=ComputationScopeV1(state.market_id, state.profile_id.value, entry[4][0].event_id_or_none,
                                     state.instrument_id, "MODE_CONTEXT::CONTRACT_ONLY", state.state_id))
        child = tmp_path / "lp06-lp08-kernel"
        child.mkdir()
        store, contexts = LP08ResearchStoreV1.for_software_conformance_v1(
            child, profile_ref=LP08_RESEARCH_CONFORMANCE_PROFILE_REF_V1,
        )
        subject = input_resolver._resolve_lp08_offline_market_subject_v1(publication, context=context)
        decision = store.admit_research_intent_v1(publication=publication, operation_context=context,
            proposed_specification=_text_record("hypothesis", "measure full spread"),
            origin_ref="SYN::LP08::LP06_KERNEL_OWNER", hypothesis_id="LP08::MEASURE_FULL_SPREAD",
            expires_utc_ns=store._expires - 1, owner_context=contexts.owner)
        owner, receipt, trust, original_authority = _register_lp08_no_trade_kernel(store, publication=publication, context=context,
            decision_ref=decision, subject=subject, owner_context=contexts.owner, exercise_negatives=True)
        kwargs = dict(receipt_ref=receipt, subject=subject, context=context, consumer_ref=lp06.LP06_LP08_COMPUTE_AUDIENCE_V1)
        proof = owner._require_current_lp08_kernel_v1(**kwargs)
        kernel = proof.kernel
        assert kernel.comparison.state is lp06.PortfolioDecisionStateV1.NO_TRADE_ONLY_INCUMBENT_FEASIBLE
        assert kernel.comparison.comparison_basis is lp06.ComparisonBasisV1.UNAVAILABLE
        assert kernel.comparison.comparisons == () and not kernel.exposure.current_obligation_refs
        assert kernel.forward_values.values[0].expected_incremental_cash_over_no_trade == 0
        assert all(row.passed for row in kernel.exposure.choices[0].constraints)
        assert set(proof.owner_input_refs) == {"AP2-G09", "AP2-G10", "AP2-G11"}
        assert len({item for (item,) in proof.owner_input_refs.values()}) == 3
        assert subject.valuation_cutoff_ns <= proof.evaluation_utc_ns <= proof.available_utc_ns < proof.expires_utc_ns
        assert Fraction(subject.derived_yes_ask_text) - Fraction(subject.yes_bid_text) == Fraction(15, 1000)
        with pytest.raises(ComputationControlPlaneError, match="audience"):
            owner._require_current_lp08_kernel_v1(**dict(kwargs, consumer_ref="QKU::TRADING"))
        with pytest.raises(ComputationControlPlaneError, match="subject"):
            owner._require_current_lp08_kernel_v1(**dict(kwargs, subject=replace(subject, native_no_bid_quantity_text="5")))
        with pytest.raises(ComputationControlPlaneError, match="issuer"):
            owner._issue_lp08_kernel_v1(subject=subject, context=context, input_envelope_ref="FOREIGN", owner_context=object())
        with pytest.raises(ComputationControlPlaneError, match="foreign input receipt"):
            owner._issue_lp08_kernel_v1(subject=subject, context=context, input_envelope_ref="FOREIGN",
                                        owner_context=contexts.owner)
        assert owner._issue_lp08_kernel_v1(subject=subject, context=context,
            input_envelope_ref=owner._kernel_record_ref_v1("INPUTS"), owner_context=contexts.owner) == receipt
        original_row = lp06._LP06ResearchNoTradeOwnerV1._original_row_v1

        def substituted_root(member, ref, form, **options):
            from src.qtt.stage1_prediction_markets.qku_computation_control_plane.serialization import deterministic_json, safe_json_loads

            original = original_row(member, ref, form, **options)
            if member._trust is not trust or form != "KERNEL":
                return original
            record, body = original
            signed, = body["originals"]
            payload = safe_json_loads(signed["body_json"])
            payload["root_digests"]["exposure"] = "1" * 64
            return record, dict(body, originals=[dict(signed, body_json=deterministic_json(payload))])

        with monkeypatch.context() as tampering:
            tampering.setattr(lp06._LP06ResearchNoTradeOwnerV1, "_original_row_v1", substituted_root)
            with pytest.raises(ComputationControlPlaneError, match="original owner signature rejected"):
                owner._require_current_lp08_kernel_v1(**kwargs)
            proof.original_current_check()
            with pytest.raises(ComputationControlPlaneError, match="original kernel or owner inputs changed"):
                proof.original_current_check(validate_parents=True)
        with monkeypatch.context() as cutoff:
            cutoff.setattr(store, "_clock_ns", lambda: proof.expires_utc_ns)
            with pytest.raises(ComputationControlPlaneError, match="AUTHORITY_CLOCK_EXPIRED"):
                proof.original_current_check()
        anchor = store.verification_anchor_v1(owner_context=contexts.owner)
        revocation_context = contexts.owner
        store.close_issuer_v1(owner_context=contexts.owner)
        expected = lp06._lp06_baseline_root_digests_v1(kernel)
        del proof, kernel, owner, store, contexts
        cold_store, _ = LP08ResearchStoreV1.open_research_reader_v1(
            trust=anchor, capability_owner=make_resolver(), source_bindings=((decision, publication, context),),
        )
        reopened = lp06._LP06ResearchNoTradeOwnerV1._open_lp08_kernel_reader_v1(
            cold_store, trust=trust, decision_ref=decision, publication=publication, context=context,
        )
        cold = reopened._require_current_lp08_kernel_v1(**kwargs)
        assert lp06._lp06_baseline_root_digests_v1(cold.kernel) == expected and len(expected) == 4
        assert reopened._signer is reopened._owner_context is None
        assert trust.__slots__ == ("enrollment_ref", "decision_ref", "subject_ref", "verification_keys", "expires_utc_ns", "generation")
        with pytest.raises(ComputationControlPlaneError, match="enrollment"):
            lp06._LP06ResearchNoTradeOwnerV1._open_lp08_kernel_reader_v1(
                cold_store, trust=replace(trust), decision_ref=decision, publication=publication, context=context,
            )
        risk_owner = lp06._LP06_BASELINE_INPUT_ROLES_V1[1][1]
        with pytest.raises(ComputationControlPlaneError, match="original revocation authority"):
            original_authority._revoke_v1(risk_owner, owner_context=cold_store._contexts.owner)
        with monkeypatch.context() as cold_tampering:
            cold_tampering.setattr(lp06._LP06ResearchNoTradeOwnerV1, "_original_row_v1", substituted_root)
            with pytest.raises(ComputationControlPlaneError, match="original owner signature rejected"):
                reopened._require_current_lp08_kernel_v1(**kwargs)
        original_authority._revoke_v1(risk_owner, owner_context=revocation_context)
        with pytest.raises(ComputationControlPlaneError, match="revoked"):
            cold.original_current_check()
        with pytest.raises(ComputationControlPlaneError, match="revoked"):
            reopened._require_current_lp08_kernel_v1(**kwargs)
        del original_authority
        with pytest.raises(ComputationControlPlaneError, match="original owner authority unavailable"):
            cold.original_current_check()
        observed.append(receipt)

    with monkeypatch.context() as scratch:
        scratch.setattr(tempfile, "tempdir", str(tmp_path))
        _assert_lp02_kalshi_native_translation(research_case=check, fresh_matching=True)
    assert len(observed) == 1



def test_receipt_spine_and_svc_projection_are_one_way_no_effect_views(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    _check_lp05_offline_execution_episode_owner(tmp_path, monkeypatch)
    _check_lp05_fixed_lifecycle_owner(tmp_path, monkeypatch)
    _check_lp06_original_portfolio_sources_and_no_trade(tmp_path, monkeypatch)
    _check_lp08_original_no_trade_kernel(tmp_path, monkeypatch)
    inputs = _inputs()
    result = evaluate_mode_snapshot_candidate(inputs)
    receipts = materialize_mode_snapshot_control_receipts(
        result,
        parameter_value_refs=inputs.parameter_value_refs,
        effective_at=inputs.evaluated_at,
        recorded_at=inputs.evaluated_at,
        traceparent="00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
        tracestate="vendor=value",
    )
    assert tuple(row.typed_payload.control_class for row in receipts) == (
        ModeSnapshotControlClassV1.MODE_SNAPSHOT_EVALUATION,
        ModeSnapshotControlClassV1.SNAPSHOT_CANDIDATE_BUILD,
        ModeSnapshotControlClassV1.SNAPSHOT_CANDIDATE_VALIDATION,
    )
    assert all(row.record_type is EconomicRecordTypeV1.MODE_SNAPSHOT_CONTROL for row in receipts)
    assert all(type(row.typed_payload) is ModeSnapshotControlReceiptRecordV1 for row in receipts)
    assert all(row.typed_payload.no_order_authority_flag is True for row in receipts)
    expected_stage_transitions = (
        (ModeSnapshotControlClassV1.MODE_SNAPSHOT_EVALUATION, "T07"),
        (ModeSnapshotControlClassV1.SNAPSHOT_CANDIDATE_BUILD, "T08"),
        (ModeSnapshotControlClassV1.SNAPSHOT_CANDIDATE_VALIDATION, "T09"),
    )
    assert tuple(
        (row.typed_payload.control_class, row.typed_payload.transition_id)
        for row in receipts
    ) == expected_stage_transitions
    trace_by_id = {
        proposal.transition_id: proposal
        for proposal in result.executed_transition_trace.proposals
    }
    for receipt, (_control_class, transition_id) in zip(
        receipts, expected_stage_transitions, strict=True
    ):
        proposal = trace_by_id[transition_id]
        assert (
            receipt.typed_payload.transition_proposal_ref,
            receipt.typed_payload.source_state,
            receipt.typed_payload.destination_state,
            receipt.typed_payload.typed_reason_codes,
            receipt.typed_payload.predecessor_transition_receipt_refs,
        ) == (
            proposal.proposal_id,
            proposal.source_state,
            proposal.destination_state,
            proposal.typed_reason_codes,
            proposal.predecessor_transition_receipt_refs,
        )
    with pytest.raises(ContractValidationError):
        replace(
            result,
            control_receipt_refs=tuple(row.record_id for row in receipts),
            control_receipt_proposals=(
                receipts[0],
                replace(
                    receipts[1],
                    typed_payload=replace(
                        receipts[1].typed_payload,
                        transition_proposal_ref=result.snapshot_transition_proposal.proposal_id,
                        transition_id=result.snapshot_transition_proposal.transition_id,
                        source_state=result.snapshot_transition_proposal.source_state,
                        destination_state=result.snapshot_transition_proposal.destination_state,
                        typed_reason_codes=result.snapshot_transition_proposal.typed_reason_codes,
                    ),
                ),
                receipts[2],
            ),
        )
    assert all(
        row.no_effect_flags.mode_or_allow_activation_allowed is False
        and row.no_effect_flags.order_release_allowed is False
        and row.no_effect_flags.capital_mutation_allowed is False
        and row.no_effect_flags.provider_connection_allowed is False
        and row.no_effect_flags.private_state_read_allowed is False
        and row.no_effect_flags.replay_or_paper_execution_allowed is False
        and row.no_effect_flags.llm_inference_allowed is False
        and row.no_effect_flags.qpu_execution_allowed is False
        for row in receipts
    )

    direct = owner_projection(
        result.mode_snapshot_decision,
        inputs.evidence_reference,
        inputs.kill_submit_state,
        snapshot_version=inputs.candidate_version,
    )
    adapter = ExistingOwnerProjectionAdapterV1(_repo_root())
    preloaded_owner_projections = adapter.load_bundle()
    assert type(preloaded_owner_projections) is PreloadedOwnerProjectionBundleV1
    svc = OwnerProjectionViewV1(
        owner_id="SVC1",
        authority_domain="OWNER_READ_MODEL_AND_ACTION_PROJECTION",
        source_path="src/qtt/service/pr169_svc1_resolvers.py",
        source_version="SVC1::CURRENT",
        source_snapshot_ref="src/qtt/service/pr169_svc1_resolvers.py",
        consume_interfaces=("DashboardReadModelService",),
        row_count=1,
        identity_refs=("read_model_snapshots.generated.jsonl",),
    )
    projected = adapter.project_mode_snapshot(
        result.mode_snapshot_decision,
        inputs.evidence_reference,
        inputs.kill_submit_state,
        snapshot_version=inputs.candidate_version,
        svc_view=svc,
    )
    assert projected == direct
    assert projected.runtime_effect_authorized is False
    assert projected.order_release_authorized is False
    assert svc.projection_mutation_allowed is False

    operation_id = "submit_candidate_proposal"
    bundle, _audit_registry = _audit_bundle_fixture()
    context = bundle.execution_context
    admitted = resolve_decision(
        make_resolver(
            operation_id=operation_id,
            envelope_overrides={
                "context_ref": context.context_id,
                "idempotency_key": "IDEMPOTENCY::D::SERVICE",
            },
        ),
        request_id="REQUEST::D::SERVICE",
        operation_id=operation_id,
        context_ref=context.context_id,
        requested_scope_refs={
            "qku_scope_refs": ("QKU::ST12E::TEST",),
            "formula_scope_refs": ("MATH-01",),
        },
        request_idempotency_key="IDEMPOTENCY::D::SERVICE",
    )
    class _Admission:
        def admit_operation(self, _request: object):
            return admitted

    proposal_record = TypedValueRecordV1(
        (
            TypedValueV1(
                name="candidate_contract_id",
                kind=TypedValueKindV1.TEXT,
                value=MODE_SNAPSHOT_CANDIDATE_KIND,
                unit="identity",
                basis="canonical",
            ),
        )
    )
    request = SubmitCandidateProposalRequestV1(
        request_id=admitted.request_id,
        operation_name=operation_id,
        requested_at=context.as_of,
        principal_id=admitted.principal_id,
        capability_bundle_id="CAPABILITY::D::SERVICE",
        context=context,
        idempotency_key=admitted.idempotency_key,
        traceparent="00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
        tracestate="vendor=value",
        candidate_kind=MODE_SNAPSHOT_CANDIDATE_KIND,
        proposed_specification=proposal_record,
        source_candidate_refs=("SOURCE-CANDIDATE::D::SERVICE",),
        requested_owner_review=True,
    )
    _bundle, owner_registry = _current_owner_registry(admitted)
    current_resolver = CurrentModeSnapshotInputResolverV1(
        repo_root=_repo_root(),
        owner_registry=owner_registry,
    )

    late_calls = 0

    def _forbid_pre_f_enrichment(*_args: object) -> object:
        nonlocal late_calls
        late_calls += 1
        raise AssertionError("late D enrichment entered the T03 HOTPATH")

    monkeypatch.setattr(
        current_resolver,
        "enrich_mode_snapshot_candidate",
        _forbid_pre_f_enrichment,
    )
    service = QKUComputationControlPlaneV1(
        owner_registry,
        agent_capability_resolver=_Admission(),
        mode_snapshot_input_resolver=current_resolver,
        latency_budget_profile=LatencyBudgetProfileV1(
            profile_id="LATENCY-PROFILE::D::SERVICE",
            component_budget_ns=tuple((name, 10**12) for name in STAGE_NAMES),
            histogram_boundaries_ns=(1, 10**6, 10**12),
            maximum_observer_overhead_ns=10**9,
            alert_threshold_ns=10**12,
            policy_version="LATENCY-POLICY::D::SERVICE",
        ),
        resource_bounds_profile=ResourceBoundsProfileV1(
            profile_id="RESOURCE-BOUNDS::D::SERVICE",
            maximum_input_cardinality=32,
            maximum_input_bytes=100_000,
            maximum_dependency_depth=16,
            maximum_bootstrap_repetitions=1,
            maximum_concurrency=1,
        ),
    )
    def _forbid_hotpath_file_read(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("repository file read entered the D request HOTPATH")

    monkeypatch.setattr(Path, "read_text", _forbid_hotpath_file_read)
    response = service.submit_candidate_proposal(request)
    assert response.status is OperationStatusV1.BLOCKED
    assert response.proposal.mode_snapshot_result is not None
    service_result = response.proposal.mode_snapshot_result
    assert service_result.no_authority_flag is True
    assert service_result.snapshot_transition_proposal.transition_id == "T03"
    assert tuple(
        row.transition_id
        for row in service_result.executed_transition_trace.proposals
    ) == ("T03",)
    assert service_result.snapshot_candidate_or_explicit_absence is None
    assert service_result.mode_snapshot_decision.reason_codes == (
        ReasonCode.EVIDENCE_UNAVAILABLE_F_NOT_IMPLEMENTED,
    )
    assert len(service_result.control_receipt_refs) == 1
    assert service_result.owner_projection_or_explicit_absence is None
    assert service_result.latency_measurement_or_explicit_absence is not None
    assert tuple(
        row.record_id for row in service_result.control_receipt_proposals
    ) == service_result.control_receipt_refs
    assert response.receipt_refs == (
        *service_result.control_receipt_refs,
        service_result.latency_measurement_or_explicit_absence.measurement_ref,
    )
    assert late_calls == 0

    class _CustomEvidenceAvailableResolver:
        gate_calls = 0
        enrich_calls = 0
        evidence_reference = _inputs().evidence_reference

        def resolve_mode_snapshot_preconstruction_gate(self, *_args: object):
            self.gate_calls += 1
            raise AssertionError("custom resolver reached the production D gate")

        def enrich_mode_snapshot_candidate(self, *_args: object):
            self.enrich_calls += 1
            raise AssertionError("custom resolver reached production D enrichment")

    custom_resolver = _CustomEvidenceAvailableResolver()
    custom_service = QKUComputationControlPlaneV1(
        owner_registry,
        agent_capability_resolver=_Admission(),
        mode_snapshot_input_resolver=custom_resolver,
    )
    with pytest.raises(OwnerAdapterError):
        custom_service.submit_candidate_proposal(request)
    assert (custom_resolver.gate_calls, custom_resolver.enrich_calls) == (0, 0)

    wrong_registry_resolver = CurrentModeSnapshotInputResolverV1(
        repo_root=_repo_root(),
        owner_registry=CanonicalOwnerPacketRegistryV1(owner_registry.packets),
    )
    wrong_registry_service = QKUComputationControlPlaneV1(
        owner_registry,
        agent_capability_resolver=_Admission(),
        mode_snapshot_input_resolver=wrong_registry_resolver,
    )
    with pytest.raises(OwnerAdapterError):
        wrong_registry_service.submit_candidate_proposal(request)

    held_result = evaluate_mode_snapshot_candidate(_inputs(owner_confirmation=False))
    latency_result = finalize_mode_snapshot_latency_block(result)
    validated_candidate = result.snapshot_candidate_or_explicit_absence
    assert validated_candidate is not None
    build_proposal = result.executed_transition_trace.proposals[0]
    rejected_proposal = build_snapshot_transition_proposal(
        proposal_id=f"{build_proposal.proposal_id}::T10",
        request_id=build_proposal.request_id,
        principal_id=build_proposal.principal_id,
        task_id=build_proposal.task_id,
        capability_decision_ref=build_proposal.capability_decision_ref,
        context_ref=build_proposal.context_ref,
        source_candidate_ref_or_explicit_absence=(
            build_proposal.target_candidate_ref
        ),
        target_candidate_ref=build_proposal.target_candidate_ref,
        source_candidate_version_or_explicit_absence=(
            build_proposal.target_candidate_version
        ),
        target_candidate_version=build_proposal.target_candidate_version,
        transition_id="T10",
        expected_owner_state_ref=build_proposal.expected_owner_state_ref,
        precondition_receipt_refs=build_proposal.precondition_receipt_refs,
        proposed_state=SnapshotCandidateStateV1.REJECTED,
        causation_id=build_proposal.causation_id,
        correlation_id=build_proposal.correlation_id,
    )
    rejected_trace = ExecutedModeSnapshotTransitionTraceV1(
        (build_proposal, rejected_proposal)
    )
    rejected_result = ModeSnapshotCandidateProposalResultV1(
        snapshot_candidate_or_explicit_absence=None,
        mode_snapshot_decision=replace(
            result.mode_snapshot_decision,
            mode_eligibility_state=ModeEligibilityState.INELIGIBLE,
            allow_candidate_state=AllowCandidateStateV1.BLOCKED,
            snapshot_candidate_state=SnapshotCandidateStateV1.REJECTED,
            activation_precondition_state=(
                ActivationPreconditionStateV1.PRECONDITIONS_INCOMPLETE
            ),
            reason_codes=(ReasonCode.SNAPSHOT_CANDIDATE_INVALID,),
            fallback_route="BLOCK",
            owner_review_route="CURRENT_INPUT_OWNER_REVALIDATION",
        ),
        snapshot_transition_proposal=rejected_proposal,
        executed_transition_trace=rejected_trace,
        control_receipt_refs=(),
    )
    evidence_unavailable_result = evaluate_mode_snapshot_candidate(
        _inputs(
            evidence_state=(
                ST12FEvidenceStateV1.EVIDENCE_UNAVAILABLE_F_NOT_IMPLEMENTED
            )
        )
    )
    stale_result = evaluate_mode_snapshot_candidate(
        _inputs(evidence_state=ST12FEvidenceStateV1.EVIDENCE_REFERENCE_STALE)
    )
    safety_result = evaluate_mode_snapshot_candidate(_inputs(kill_active=True))
    valid_terminal_rows = (
        (
            evidence_unavailable_result,
            ("T03",),
            False,
            AllowCandidateStateV1.EVIDENCE_UNAVAILABLE,
            SnapshotCandidateStateV1.ABSENT,
        ),
        (
            stale_result,
            ("T04",),
            False,
            AllowCandidateStateV1.BLOCKED,
            SnapshotCandidateStateV1.ABSENT,
        ),
        (
            safety_result,
            ("T05",),
            False,
            AllowCandidateStateV1.BLOCKED,
            SnapshotCandidateStateV1.ABSENT,
        ),
        (
            held_result,
            ("T08", "T09", "T06"),
            True,
            AllowCandidateStateV1.OWNER_CONFIRMATION_REQUIRED,
            SnapshotCandidateStateV1.VALIDATED_NO_EFFECT,
        ),
        (
            result,
            ("T08", "T09", "T07"),
            True,
            AllowCandidateStateV1.ELIGIBLE_NOT_ACTIVATED,
            SnapshotCandidateStateV1.VALIDATED_NO_EFFECT,
        ),
        (
            rejected_result,
            ("T08", "T10"),
            False,
            AllowCandidateStateV1.BLOCKED,
            SnapshotCandidateStateV1.REJECTED,
        ),
        (
            latency_result,
            ("T08", "T09", "T04"),
            True,
            AllowCandidateStateV1.BLOCKED,
            SnapshotCandidateStateV1.VALIDATED_NO_EFFECT,
        ),
    )
    for (
        traced_result,
        expected_trace,
        candidate_required,
        expected_allow_state,
        expected_snapshot_state,
    ) in valid_terminal_rows:
        assert tuple(
            row.transition_id
            for row in traced_result.executed_transition_trace.proposals
        ) == expected_trace
        assert (
            traced_result.snapshot_candidate_or_explicit_absence is not None
        ) is candidate_required
        assert (
            traced_result.mode_snapshot_decision.allow_candidate_state
            is expected_allow_state
        )
        assert (
            traced_result.mode_snapshot_decision.snapshot_candidate_state
            is expected_snapshot_state
        )
        assert (
            traced_result.snapshot_transition_proposal
            is traced_result.executed_transition_trace.final_proposal
        )
        assert (
            traced_result.snapshot_transition_proposal.typed_reason_codes
            == traced_result.mode_snapshot_decision.reason_codes
        )

    t08_only_trace = ExecutedModeSnapshotTransitionTraceV1((build_proposal,))
    decision_field_mutations = (
        (result, "request_id", "REQUEST::D::MISMATCH"),
        (result, "principal_id", "principal_mismatch"),
        (result, "task_id", "TASK::D::MISMATCH"),
        (result, "capability_decision_ref", "CAPABILITY::D::MISMATCH"),
        (result, "context_ref", "CONTEXT::D::MISMATCH"),
        (result, "receipt_lineage_refs", ("RECEIPT::D::MISMATCH",)),
        (
            latency_result,
            "reason_codes",
            tuple(reversed(latency_result.mode_snapshot_decision.reason_codes)),
        ),
        (result, "fallback_route", "BLOCK"),
        (result, "allow_candidate_state", AllowCandidateStateV1.BLOCKED),
        (
            result,
            "snapshot_candidate_state",
            SnapshotCandidateStateV1.BUILT_IMMUTABLE,
        ),
        (
            rejected_result,
            "snapshot_candidate_state",
            SnapshotCandidateStateV1.ABSENT,
        ),
    )
    candidate_field_mutations = (
        ("snapshot_candidate_id", "SNAPSHOT-CANDIDATE::D::MISMATCH"),
        ("request_id", "REQUEST::D::MISMATCH"),
        ("principal_id", "principal_mismatch"),
        ("task_id", "TASK::D::MISMATCH"),
        ("capability_decision_ref", "CAPABILITY::D::MISMATCH"),
        ("computation_bundle_ref", "SNAPSHOT-BUNDLE::D::MISMATCH"),
        ("context_ref", "CONTEXT::D::MISMATCH"),
        (
            "implementation_version_pins",
            (
                replace(
                    validated_candidate.implementation_version_pins[0],
                    implementation_id="IMPLEMENTATION::D::MISMATCH",
                ),
                *validated_candidate.implementation_version_pins[1:],
            ),
        ),
        ("parameter_policy_snapshot_ref", "PARAMETER-POLICY::D::MISMATCH"),
        ("source_epoch_refs", ("SOURCE-EPOCH::D::MISMATCH",)),
        ("receipt_lineage_refs", ("RECEIPT::D::MISMATCH",)),
        ("readiness_state_ref", "READINESS::D::MISMATCH"),
        ("pretrade_state_ref", "PRETRADE1::D::MISMATCH"),
        ("evidence_state_ref", "EVIDENCE::D::MISMATCH"),
        ("kill_state_ref", "KILL::D::MISMATCH"),
        ("submit_disabled_state_ref", "SUBMIT-DISABLED::D::MISMATCH"),
        ("expires_at", validated_candidate.expires_at + timedelta(seconds=1)),
        ("candidate_state", SnapshotCandidateStateV1.BUILT_IMMUTABLE),
    )
    outcome_contradiction_matrix = (
        lambda: replace(
            held_result, snapshot_candidate_or_explicit_absence=None
        ),
        lambda: replace(
            evidence_unavailable_result,
            snapshot_candidate_or_explicit_absence=validated_candidate,
        ),
        lambda: replace(
            stale_result,
            snapshot_candidate_or_explicit_absence=validated_candidate,
        ),
        lambda: replace(
            safety_result,
            snapshot_candidate_or_explicit_absence=validated_candidate,
        ),
        lambda: replace(
            rejected_result,
            snapshot_candidate_or_explicit_absence=validated_candidate,
        ),
        lambda: replace(
            result,
            snapshot_transition_proposal=t08_only_trace.final_proposal,
            executed_transition_trace=t08_only_trace,
        ),
        *(
            lambda base=base, field_name=field_name, value=value: replace(
                base,
                mode_snapshot_decision=replace(
                    base.mode_snapshot_decision,
                    **{field_name: value},
                ),
            )
            for base, field_name, value in decision_field_mutations
        ),
        *(
            lambda field_name=field_name, value=value: replace(
                result,
                snapshot_candidate_or_explicit_absence=replace(
                    validated_candidate,
                    **{field_name: value},
                ),
            )
            for field_name, value in candidate_field_mutations
        ),
    )
    for contradiction in outcome_contradiction_matrix:
        with pytest.raises(ContractValidationError):
            contradiction()

    latency_receipts = materialize_mode_snapshot_control_receipts(
        latency_result,
        parameter_value_refs=inputs.parameter_value_refs,
        effective_at=inputs.evaluated_at,
        recorded_at=inputs.evaluated_at,
        traceparent=request.traceparent,
        tracestate=request.tracestate,
    )
    assert tuple(
        row.typed_payload.transition_id for row in latency_receipts
    ) == ("T04", "T08", "T09")

    non_d = service.submit_candidate_proposal(
        replace(
            request,
            candidate_kind="FORMULA_SUCCESSOR",
            proposed_specification=TypedValueRecordV1(
                (
                    TypedValueV1(
                        name="candidate_state",
                        kind=TypedValueKindV1.TEXT,
                        value="PROVISIONAL",
                        unit="identity",
                        basis="canonical",
                    ),
                )
            ),
        )
    )
    assert non_d.proposal.mode_snapshot_result is None


def test_generated_d_universe_and_connectivity_are_terminal_reference_only() -> None:
    root = _repo_root()
    generated = root / "docs/master_plan/generated/qku_control_plane/mode_snapshot"
    assert tuple(
        str(path.relative_to(root)).replace("\\", "/")
        for path in sorted(generated.glob("*"))
    ) == tuple(sorted(ST12D_GENERATED_PROJECTION_PATHS))
    manifest = json.loads((generated / "manifest.json").read_text(encoding="utf-8"))
    universe = _jsonl(generated / "d_input_universe.jsonl")
    connectivity = _jsonl(generated / "artifact_connectivity.jsonl")
    assert manifest["acceptance_counts"] == dict(st12d_acceptance_counts())
    assert len(ST12D_CLOSURE_ROWS) == 23
    assert len(ST12D_HISTORICAL_PATH_DISPOSITIONS) == 7
    assert len(ST12D_SEMANTIC_TEST_ROWS) == 26
    assert len(ST12D_ACTUAL_CONTROL_MUTATION_CASES) == 23
    control_results = tuple(
        run_st12d_actual_control_mutation_case(control_id)
        for control_id in ST12D_ACTUAL_CONTROL_MUTATION_CASES
    )
    assert all(
        result.positive_passed
        and result.actual_mutation_rejected
        and result.positive_terminal_state
        != result.negative_reason_or_terminal_state
        for result in control_results
    )
    assert all(
        adjudicate_st12d_semantic_test(str(row["test_id"]))
        for row in ST12D_SEMANTIC_TEST_ROWS
    )
    assert universe and connectivity
    assert all(row["terminal_disposition"] != "UNRESOLVED" for row in universe)
    assert all(row["consumption_status"] == "TERMINAL" for row in connectivity)
    assert {row["artifact_ref"] for row in connectivity} >= {
        row["member_ref"] for row in universe
    }
    assert not {
        "decision_quality_artifact_classes.jsonl",
        "agent_consumption_routes.jsonl",
        "external_candidate_ledger.jsonl",
        "owner_workflow_ledger.jsonl",
        "llm_routes.jsonl",
        "quantum_backend_snapshots.jsonl",
    }.intersection(path.name for path in generated.iterdir())
    summary = json.loads(
        (generated / "validation_summary.json").read_text(encoding="utf-8")
    )
    assert summary["actual_control_mutation_case_count"] == 23
    assert summary["semantic_test_identity_count"] == 26
    assert summary["synthetic_override_mutation_count"] == 0
    runtime_rows = tuple(
        row
        for row in connectivity
        if row["artifact_or_row_class"] == "runtime_no_effect_output"
    )
    assert len(runtime_rows) == 8
    assert all(
        row["consumer_acknowledgment_ref_or_explicit_absence"]
        != "EXPLICIT_ABSENCE"
        and all(
            "independent_validate" not in consumer
            for consumer in row["downstream_consumer_refs"]
        )
        for row in runtime_rows
    )
    assert summary["external_candidate_discovery_count"] == 0
    assert all(
        count == 0
        for count in summary[
            "provider_private_replay_paper_llm_qpu_counts"
        ].values()
    )

    launch_exports = (
        "STAGE1_LAUNCH_DEPENDENCY_EDGES_V1",
        "STAGE1_LAUNCH_ROLES_V2",
        "STAGE1_OPERATION_DEPENDENCY_PROFILES_V1",
        "STAGE1_SELECTED_PROFILE_IDS_V2",
        "STAGE1_SELECTED_SCOPE_V2",
        "build_stage1_launch_graph_v2",
        "stage1_launch_graph_projection_v2",
        "validate_stage1_launch_graph_v2",
    )
    assert len(launch_exports) == 8
    assert tuple(qku_control_plane.__all__[-12:-4]) == launch_exports
    assert all(qku_control_plane.__all__.count(name) == 1 for name in launch_exports)
    assert all(hasattr(qku_control_plane, name) for name in launch_exports)
    assert not {
        "Stage1VenueProfileV1",
        "Stage1SelectedScopeV2",
        "SelectedLaunchGraphV2",
        "_STAGE1_VENUE_PROFILE_ROWS_JSON",
    }.intersection(qku_control_plane.__all__)
    first_payload = build_payload()
    second_payload = build_payload()
    assert tuple(first_payload).count("stage1_launch_graph_v2") == 1
    assert tuple(first_payload).count("selected_component_package_v1") == 1
    payload_keys = tuple(first_payload)
    launch_key_index = payload_keys.index("stage1_launch_graph_v2")
    assert payload_keys[launch_key_index + 1] == "selected_component_package_v1"
    assert set(first_payload["stage1_launch_graph_v2"]) == {
        "package_ref",
        "graph",
        "validation",
    }
    assert (
        first_payload["stage1_launch_graph_v2"]
        == second_payload["stage1_launch_graph_v2"]
        == qku_control_plane.stage1_launch_graph_projection_v2()
    )
    package_projection = first_payload["selected_component_package_v1"]
    assert tuple(package_projection) == (
        "manifest",
        "compatibility_and_dependency",
        "rollback_and_supersession",
        "reproducibility",
    )
    assert package_projection == second_payload["selected_component_package_v1"]
    assert package_projection == (
        qku_control_plane.SelectedComponentPackageAdapterV1.build_projection(
            first_payload["stage1_launch_graph_v2"]
        )
    )
    view = qku_control_plane.SelectedComponentPackageAdapterV1.build_view(
        first_payload["stage1_launch_graph_v2"]
    )
    repeated_view = qku_control_plane.SelectedComponentPackageAdapterV1.build_view(
        first_payload["stage1_launch_graph_v2"]
    )
    assert view == repeated_view
    assert view.package_id == "S1-PLUGIN-PACKAGE-CURRENTIZATION-01"
    assert view.package_version == "1.0.0"
    assert (
        view.entry_count,
        view.admitted_count,
        view.evidence_held_count,
        view.implementation_held_count,
        view.edge_count,
        view.operation_count,
    ) == (28, 11, 5, 12, 102, 5)
    assert view.selected_profile_ids == (
        "GEMINI_TITAN_DIRECT",
        "POLYMARKET_US_RETAIL_DIRECT",
        "KALSHI_US_DCM_DIRECT",
    )
    assert view.excluded_profile_ids == (
        "FORECASTEX_IBKR",
        "FORECASTEX_DIRECT_MEMBER",
    )
    assert view.active_live_profile_ids == ()
    assert tuple(len(row.blocking_component_ids) for row in view.operations) == (
        16,
        2,
        7,
        12,
        5,
    )
    assert view.no_effects is NO_EFFECTS_V1

    normalized_projection = _qku_projection_serialization_value(
        package_projection
    )
    assert safe_json_loads(view.canonical_projection_json) == (
        normalized_projection
    )
    serializable_payload = dict(first_payload)
    serializable_payload["selected_component_package_v1"] = (
        normalized_projection
    )
    complete_payload_json = deterministic_json(serializable_payload)
    assert safe_json_loads(complete_payload_json) == json.loads(
        complete_payload_json
    )

    accepted_path_payloads = (
        {"path": "docs/master_plan/generated/example.json"},
        {"optional_path": None},
        {
            "manifest": {
                "entries": [
                    {
                        "existing_owner_paths": [],
                        "future_owner_paths": [],
                    }
                ]
            }
        },
        {"manifest": {"authority_envelope": {"no_llm_hot_path": True}}},
        {"manifest": {"authority_envelope": {"no_llm_hot_path": False}}},
    )
    for accepted_path_payload in accepted_path_payloads:
        encoded_path_payload = deterministic_json(accepted_path_payload)
        assert safe_json_loads(encoded_path_payload) == accepted_path_payload

    class PathTextSubclass(str):
        pass

    class PathListSubclass(list):
        pass

    class PathKeySubclass(str):
        pass

    rejected_path_payloads = (
        {"numeric_path": 1},
        {"boolean_path": True},
        {"unknown_paths": []},
        {"manifest": {"no_llm_hot_path": True}},
        {"manifest": {"authority_envelope": {"No_Llm_Hot_Path": True}}},
        {"manifest": {"entries": [{"existing_owner_paths": None}]}},
        {"existing_owner_paths": []},
        {"absolute_path": "C:/owner/private.json"},
        {"reserved_path": "CON"},
        {"subclass_path": PathTextSubclass("docs/example.json")},
        {"subclass_paths": PathListSubclass(["docs/example.json"])},
        {PathKeySubclass("path"): "docs/example.json"},
        {"api_key": "secret-material"},
    )
    for rejected_path_payload in rejected_path_payloads:
        with pytest.raises(SerializationSafetyError):
            deterministic_json(rejected_path_payload)
    with pytest.raises(SerializationSafetyError) as normalized_numeric_path:
        deterministic_json(
            _qku_projection_serialization_value({"numeric_path": 1})
        )
    assert normalized_numeric_path.value.reason_code is ReasonCode.PATH_UNSAFE
    with pytest.raises(SerializationSafetyError) as duplicate_key:
        safe_json_loads('{"path":"docs/a.json","path":"docs/b.json"}')
    assert duplicate_key.value.reason_code is ReasonCode.SERIALIZATION_UNSAFE
    with pytest.raises(SerializationSafetyError) as reader_secret:
        safe_json_loads('{"api_key":"secret-material"}')
    assert reader_secret.value.reason_code is ReasonCode.SECRET_MATERIAL_REJECTED

    altered_launch_projection = deepcopy(
        first_payload["stage1_launch_graph_v2"]
    )
    altered_launch_projection["graph"]["roles"][26]["latency_class"] = (
        "WRONG_NONEMPTY_LATENCY_CLASS"
    )
    with pytest.raises(OwnerAdapterError) as altered_launch_error:
        qku_control_plane.SelectedComponentPackageAdapterV1.build_projection(
            altered_launch_projection
        )
    assert altered_launch_error.value.reason_code is (
        ReasonCode.OWNER_DATA_CONTRADICTORY
    )
    assert isinstance(
        altered_launch_error.value.__cause__,
        PluginPackageContractError,
    )

    independent_core = _independent_selected_component_package_core_v1()
    actual_core = MappingProxyType(
        {
            "manifest": package_projection["manifest"],
            "compatibility_and_dependency": package_projection[
                "compatibility_and_dependency"
            ],
            "rollback_and_supersession": package_projection[
                "rollback_and_supersession"
            ],
        }
    )
    oracle_json = json.dumps(
        independent_core,
        ensure_ascii=True,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    production_json = _canonical_package_json(actual_core)
    assert production_json.encode("utf-8") == oracle_json.encode("utf-8")
    normalized_actual_core = _normalize_package_serialization_value(actual_core)
    assert normalized_actual_core == independent_core
    assert len(independent_core["manifest"]) == 17
    assert len(independent_core["manifest"]["entries"]) == 28
    assert all(
        len(entry) == 21 for entry in independent_core["manifest"]["entries"]
    )
    assert len(independent_core["compatibility_and_dependency"]) == 10
    assert len(independent_core["rollback_and_supersession"]) == 11
    assert all(
        len(operation) == 6
        for operation in independent_core["manifest"][
            "operation_eligibility_rows"
        ]
    )
    assert len(independent_core["manifest"]["authority_envelope"]) == 16

    reproducibility = package_projection["reproducibility"]
    normalized_reproducibility = _normalize_package_serialization_value(
        reproducibility
    )
    assert set(normalized_reproducibility) == {
        field.name for field in fields(generic_plugins.PackageReproducibilityReceiptV1)
    }
    assert len(normalized_reproducibility) == 12
    assert normalized_reproducibility == {
        "package_id": independent_core["manifest"]["package_id"],
        "package_version": independent_core["manifest"]["package_version"],
        "canonical_input_refs": [
            "S1-LAUNCH-GRAPH-MATERIALIZATION-01",
            "SELECTED_LAUNCH_GRAPH_V2",
            "STAGE1_SELECTED_SCOPE_V2",
        ],
        "builder_runtime_implementation": "CPython",
        "builder_runtime_version": "3.14.6",
        "canonical_serialization_policy": independent_core["manifest"][
            "canonical_serialization_policy"
        ],
        "canonical_core_projection_json": oracle_json,
        "second_build_byte_equal": True,
        "pure_build_effect_count": 0,
        "terminal_state": "VALIDATED_NO_EFFECT_WITH_HELD_DEPENDENCIES",
        "reason_codes": [],
        "authority_envelope": independent_core["manifest"][
            "authority_envelope"
        ],
    }

    omitted_entry_field_mutations = {
        "compatibility_state": "WRONG_COMPATIBILITY_STATE",
        "compatibility_reason_codes": ["IMPLEMENTATION_MISSING"],
        "existing_owner_paths": list(
            reversed(
                independent_core["manifest"]["entries"][0][
                    "existing_owner_paths"
                ]
            )
        ),
        "future_owner_paths": ["src/wrong/future_owner.py"],
        "canonical_output_contract": "WRONG_NONEMPTY_OUTPUT_CONTRACT",
        "default_failure_route": "WRONG_NONEMPTY_FAILURE_ROUTE",
        "latency_class": "WRONG_NONEMPTY_LATENCY_CLASS",
        "authority_envelope_id": "WRONG_AUTHORITY_ENVELOPE",
    }
    assert len(omitted_entry_field_mutations) == 8
    for field_name, mutation_value in omitted_entry_field_mutations.items():
        mutated_core = deepcopy(normalized_actual_core)
        mutated_core["manifest"]["entries"][0][field_name] = mutation_value
        assert json.dumps(
            mutated_core,
            ensure_ascii=True,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ) != oracle_json

    assert _selected_component_package_failures() == []
    registry_path = root / "src/qtt/plugins/registry.py"
    registry_text = registry_path.read_text(encoding="utf-8")
    output_anchor = 'canonical_output_contract=role["frozen_output"],'
    assert registry_text.count(output_anchor) == 1
    mutated_registry_text = registry_text.replace(
        output_anchor,
        'canonical_output_contract="WRONG_NONEMPTY_OUTPUT_CONTRACT",',
        1,
    )
    original_read_text = Path.read_text

    def in_memory_registry_read(
        path: Path,
        *args: object,
        **kwargs: object,
    ) -> str:
        if path.resolve() == registry_path.resolve():
            return mutated_registry_text
        return original_read_text(path, *args, **kwargs)

    with patch.object(Path, "read_text", in_memory_registry_read):
        mutation_failures = _selected_component_package_failures()
    assert mutation_failures
    assert any("entry constructor binding" in failure for failure in mutation_failures)

    # Append inside the existing grouped integration function. These deliberately
    # unique local aliases do not rebind any existing module-level serializer name.
    import json as _pr292_json
    import pathlib as _pr292_pathlib
    from unittest import mock as _pr292_mock
    import tools.build_qku_computation_control_plane as _pr292_builder
    import src.qtt.stage1_prediction_markets.qku_computation_control_plane.agent_policy as _pr292_policy
    import src.qtt.stage1_prediction_markets.qku_computation_control_plane.serialization as _pr292_serialization
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import (
        AuthorityDeniedError as _pr292_denied,
        ReasonCode as _pr292_reason,
    )

    _pr292_manifest_path = (
        _pr292_builder.REPO_ROOT
        / 'docs/master_plan/generated/qku_control_plane/agent_capability/manifest.json'
    )
    _pr292_persisted_bytes = _pr292_manifest_path.read_bytes()
    _pr292_generated = _pr292_builder.build_st12e_projections()[0]
    assert _pr292_persisted_bytes == (
        _pr292_serialization.deterministic_json(_pr292_generated) + '\n'
    ).encode('utf-8')
    assert type(_pr292_generated['implemented_operation_ids']) is list
    assert type(_pr292_generated['held_operation_ids']) is list
    assert tuple(_pr292_generated['implemented_operation_ids']) == _pr292_policy.IMPLEMENTED_OPERATION_IDS
    assert tuple(_pr292_generated['held_operation_ids']) == _pr292_policy.HELD_OPERATION_IDS == ()
    assert len(_pr292_policy.IMPLEMENTED_OPERATION_IDS) == len(set(_pr292_policy.IMPLEMENTED_OPERATION_IDS)) == 15
    assert _pr292_generated['activation_state'] == 'NO_EFFECT_CONTRACT_ONLY'
    assert _pr292_generated['runtime_effect_authorized'] is False
    assert _pr292_generated['manual_edit_allowed'] is False
    assert _pr292_generated['llm_inference_allowed'] is False
    assert _pr292_generated['quantum_mapping_or_execution_allowed'] is False
    assert _pr292_generated['qku_formula_mutation_authorized'] is False
    assert _pr292_generated['no_effect_authority_closed'] is True
    assert _pr292_generated['final_release_owner'] == 'ExecutionRouterV1'
    assert _pr292_generated['no_effect_authority_flags']
    assert all(type(flag) is bool and flag is False for flag in _pr292_generated['no_effect_authority_flags'].values())

    # Use the actual persisted reader. Do not mock the loader or its authority gates.
    _pr292_store = _pr292_policy.AgentCapabilityPolicyStoreV1.from_generated(_pr292_builder.REPO_ROOT)
    assert type(_pr292_store) is _pr292_policy.AgentCapabilityPolicyStoreV1
    assert type(_pr292_store.snapshot) is _pr292_policy.AgentCapabilityPolicySnapshotV1
    assert _pr292_store.snapshot.policy_version == _pr292_policy.POLICY_VERSION

    # Only the exact manifest text is substituted in memory. All source, policy,
    # parameter and orchestration reads still delegate to the original file reader.
    _pr292_original_read = _pr292_pathlib.Path.read_text
    _pr292_missing = object()
    _pr292_bad_rosters = (
        {'implemented_operation_ids': list(_pr292_policy._PRE_ST12F_IMPLEMENTED_OPERATION_IDS),
         'held_operation_ids': list(_pr292_policy._PRE_ST12F_HELD_OPERATION_IDS)},
        {'implemented_operation_ids': _pr292_missing},
        {'held_operation_ids': _pr292_missing},
        {'implemented_operation_ids': None},
        {'held_operation_ids': None},
        {'implemented_operation_ids': list(reversed(_pr292_policy.IMPLEMENTED_OPERATION_IDS))},
        {'implemented_operation_ids': list(_pr292_policy.IMPLEMENTED_OPERATION_IDS) + [_pr292_policy.IMPLEMENTED_OPERATION_IDS[0]]},
        {'implemented_operation_ids': [True, *_pr292_policy.IMPLEMENTED_OPERATION_IDS[1:]]},
        {'implemented_operation_ids': {'unexpected': 'mapping'}},
        {'held_operation_ids': ''},
        {'held_operation_ids': ['submit_order']},
        {'runtime_effect_authorized': True},
        {'llm_inference_allowed': True},
    )
    for _pr292_change in _pr292_bad_rosters:
        _pr292_mutated = _pr292_json.loads(_pr292_persisted_bytes.decode('utf-8'))
        for _pr292_key, _pr292_value in _pr292_change.items():
            if _pr292_value is _pr292_missing:
                del _pr292_mutated[_pr292_key]
            else:
                _pr292_mutated[_pr292_key] = _pr292_value
        _pr292_mutated_text = _pr292_json.dumps(_pr292_mutated, allow_nan=False)
        with _pr292_mock.patch.object(
            _pr292_pathlib.Path,
            'read_text',
            autospec=True,
            side_effect=lambda path, *args, **kwargs: (
                _pr292_mutated_text
                if path.resolve() == _pr292_manifest_path.resolve()
                else _pr292_original_read(path, *args, **kwargs)
            ),
        ):
            with pytest.raises(_pr292_denied) as _pr292_error:
                _pr292_policy.AgentCapabilityPolicyStoreV1.from_generated(_pr292_builder.REPO_ROOT)
            assert _pr292_error.value.reason_code is _pr292_reason.TASK_ENVELOPE_STALE
    assert _pr292_pathlib.Path.read_text is _pr292_original_read
    assert _pr292_manifest_path.read_bytes() == _pr292_persisted_bytes
    # A negative test must not poison the real reader or rewrite the fixture.
    assert _pr292_policy.AgentCapabilityPolicyStoreV1.from_generated(
        _pr292_builder.REPO_ROOT
    ).snapshot.policy_version == _pr292_policy.POLICY_VERSION

    regression_intentions = (
        "canonical_manifest_positive_control",
        "canonical_view_reader_round_trip",
        "ordinary_safe_path_positive_control",
        "ordinary_numeric_path_negative_control",
        "numeric_path_through_adapter_workaround",
        "manifest_output_contract_replacement",
        "manifest_quantum_latency_class_replacement",
        "manifest_writer_failure_route_replacement",
        "manifest_future_owner_promoted_to_existing",
        "manifest_numeric_authority_flag",
        "launch_quantum_latency_replacement_at_qku_boundary",
        "launch_boolean_profile_ordinal",
        "launch_float_validation_count",
        "mutable_dataclass_normalization",
        "float_enum_normalization",
        "list_enum_normalization",
        "plain_float_normalization_negative_control",
    )
    assert len(regression_intentions) == len(set(regression_intentions)) == 17
    qku_exports = (
        "SelectedComponentPackageEntryViewV1",
        "SelectedComponentOperationViewV1",
        "SelectedComponentPackageViewV1",
        "SelectedComponentPackageAdapterV1",
    )
    assert tuple(qku_control_plane.__all__[-4:]) == qku_exports
    assert all(qku_control_plane.__all__.count(name) == 1 for name in qku_exports)
    generic_exports = (
        "PluginPackageReasonCodeV1",
        "PluginPackageContractError",
        "PackageVersionV1",
        "PackageAdmissionStateV1",
        "PackageCompatibilityStateV1",
        "PackageRollbackTargetKindV1",
        "PackageOperationEligibilityStateV1",
        "PackageValidationTerminalStateV1",
        "PackageSupersessionStateV1",
        "PackageOperationEligibilityV1",
        "SelectedComponentPackageEntryV1",
        "SelectedComponentPackageManifestV1",
        "CompatibilityAndDependencyReceiptV1",
        "RollbackAndSupersessionReceiptV1",
        "PackageReproducibilityReceiptV1",
        "compile_selected_package_dependency_order_v1",
        "build_selected_component_package_manifest_v1",
        "validate_selected_component_package_v1",
        "derive_rollback_and_supersession_receipt_v1",
        "validate_package_supersession_v1",
        "rebuild_selected_component_package_v1",
        "selected_component_package_projection_v1",
    )
    assert tuple(generic_plugins.__all__[-22:]) == generic_exports
    historical_families = qku_control_plane.PR162EPluginAdapterV1(
        root
    ).load_families()
    assert len(historical_families) == 95
    assert all(
        isinstance(row, qku_control_plane.PluginFamilyViewV1)
        for row in historical_families
    )
    historical_fixture_scope = ("KALSHI", "POLYMARKET", "FORECASTEX_IBKR")
    assert CAPITAL_RISK_ACTIVE_STAGE1_VENUES == historical_fixture_scope
    assert CREDENTIAL_READINESS_STAGE1_VENUE_IDS == historical_fixture_scope
    assert SOURCE_EVIDENCE_ACTIVE_STAGE1_VENUES == historical_fixture_scope
    assert not (
        root / "docs/master_plan/generated/qku_control_plane/stage1_launch_graph"
    ).exists()
