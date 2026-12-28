"""Compact frozen-owner, mandatory-admission, route, and receipt matrix."""

from __future__ import annotations

from dataclasses import replace
import inspect
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import pytest

from src.qtt.dashboard.owner_action_registry import ACTION_DEFINITIONS
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.agent_policy import (
    HELD_OPERATION_IDS,
    IMPLEMENTED_OPERATION_IDS,
    NO_EFFECT_PROFILE_REF,
    NO_TRADE_REOPTIMIZATION_VARIABLE_IDS,
    ST12E_BINDING_OUTSIDE_SCOPE,
    AgentCapabilityDecisionStateV1,
    AgentCapabilityDecisionV1,
    AgentCapabilityResolverV1,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import (
    AuthorityDeniedError,
    ContractValidationError,
    NoTradeReoptimizationRouteError,
    ReasonCode,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.input_resolver import (
    CanonicalOwnerPacketRegistryV1,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.service import (
    QKUComputationControlPlaneV1,
)

from . import (
    TEST_CONTEXT_REF,
    TEST_PRINCIPAL_ID,
    make_resolver,
    policy_store,
    repo_root,
    resolve_decision,
)


class _CountingAdmission:
    def __init__(self, decision: AgentCapabilityDecisionV1) -> None:
        self.calls = 0
        self.decision = decision

    def admit_operation(self, request: object) -> AgentCapabilityDecisionV1:
        self.calls += 1
        return self.decision


class _OperationBodyTouched(AssertionError):
    pass


class _AdmissionProbeRequest:
    request_id = "REQUEST::ST12E::TEST"
    operation_name = "resolve_identity"
    principal_id = TEST_PRINCIPAL_ID
    capability_bundle_id = "ST12E_TEST_BUNDLE"
    idempotency_key = "ST12E_IDEMPOTENCY::TEST"
    context = SimpleNamespace(context_id=TEST_CONTEXT_REF)

    def __init__(self) -> None:
        self.operation_body_reads = 0

    @property
    def identity_query(self) -> object:
        self.operation_body_reads += 1
        raise _OperationBodyTouched


def _service(admission: object) -> QKUComputationControlPlaneV1:
    return QKUComputationControlPlaneV1(
        CanonicalOwnerPacketRegistryV1(),
        agent_capability_resolver=admission,
    )


def test_frozen_snapshot_and_task_envelope_are_immutable_indexes() -> None:
    snapshot = policy_store().snapshot
    resolver = make_resolver()
    bundle = next(iter(resolver._bundles.values()))

    assert isinstance(snapshot.policy_rows, MappingProxyType)
    assert isinstance(snapshot.parameter_scope_rows, MappingProxyType)
    assert isinstance(bundle.task_envelope, MappingProxyType)
    with pytest.raises(TypeError):
        snapshot.policy_rows["NEW"] = {}  # type: ignore[index]
    with pytest.raises(TypeError):
        bundle.task_envelope["operation_id"] = "compute_stack"  # type: ignore[index]


def test_request_time_resolution_performs_no_file_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolver = make_resolver()

    def _forbidden_read(*_args, **_kwargs):
        raise AssertionError("request-time policy lookup attempted a file read")

    monkeypatch.setattr(Path, "read_text", _forbidden_read)
    decision = resolve_decision(
        resolver,
        requested_scope_refs={
            "qku_scope_refs": ("QKU::ST12E::TEST",),
            "formula_scope_refs": ("MATH-01",),
            "data_scope_refs": ("PUBLIC_TEST_PACKET",),
            "tool_scope_refs": ("QKUComputationControlPlaneV1",),
            "action_scope_refs": ("REQUEST_AGENT_TASK",),
        },
    )

    assert decision.eligible
    assert decision.runtime_effect_authorized is False


def test_service_requires_one_typed_admission_owner_and_no_none_bypass() -> None:
    registry = CanonicalOwnerPacketRegistryV1()

    with pytest.raises(TypeError):
        QKUComputationControlPlaneV1(registry)  # type: ignore[call-arg]

    with pytest.raises(ContractValidationError) as missing:
        QKUComputationControlPlaneV1(
            registry,
            agent_capability_resolver=None,  # type: ignore[arg-type]
        )
    assert missing.value.reason_code is ReasonCode.INVALID_CONTRACT

    class _MalformedAdmission:
        def admit_operation(self, _request: object) -> object:
            return object()

    malformed = _service(_MalformedAdmission())
    request = _AdmissionProbeRequest()
    with pytest.raises(AuthorityDeniedError) as incompatible:
        malformed.resolve_identity(request)  # type: ignore[arg-type]
    assert incompatible.value.reason_code is ReasonCode.TASK_ENVELOPE_MISSING
    assert request.operation_body_reads == 0

    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.persistence import LP08ResearchStoreV1

    # Use the exact store type, without allocating custody. The legacy
    # structural admission cannot enter the research store binding path.
    unbound_store = object.__new__(LP08ResearchStoreV1)
    with pytest.raises(ContractValidationError, match="exact admission owner"):
        QKUComputationControlPlaneV1(
            registry, agent_capability_resolver=_MalformedAdmission(), lp08_research_store=unbound_store,
        )

    package = repo_root() / (
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane"
    )
    production_source = "\n".join(
        (package / name).read_text(encoding="utf-8")
        for name in ("agent_policy.py", "service.py")
    )
    assert "InternalNoEffectAdmissionProfileV1" not in production_source
    assert "INTERNAL_NO_EFFECT_ADMISSION_PROFILE" not in production_source
    assert "OWNER::TEST" not in production_source
    assert "CAPABILITY::READ_ONLY_TEST" not in production_source
    assert (
        "AGENT_ORCH1_RECEIPT_EXPLICITLY_NOT_APPLICABLE_INTERNAL_NO_EFFECT"
        not in production_source
    )


def test_all_fifteen_public_operations_execute_exactly_one_central_admission(monkeypatch) -> None:
    exact_operation_names = (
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
        "compile_replay_paper_cohort",
        "register_replay_paper_result",
        "build_evidence_bundle",
    )
    structural_counts = {
        operation_name: inspect.getsource(
            getattr(QKUComputationControlPlaneV1, operation_name)
        ).count("_admit_agent_request(self, request)")
        for operation_name in exact_operation_names
    }

    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import agent_policy as ap2

    assert tuple(ap2._AP2_OPERATION_PROFILES_V2) == exact_operation_names
    for operation_name, profile in ap2._AP2_OPERATION_PROFILES_V2.items():
        assert profile[1] in ("DIAGNOSTIC", "COMPUTE", "RECORD")
        assert set(("AP2-G01", "AP2-G02", "AP2-G03", "AP2-G04")) <= set(profile[2])
        assert set(profile[2]) | set(dict(profile[3]).values()) <= set(ap2.AP2_GATE_OWNERS_V2)
        assert callable(getattr(QKUComputationControlPlaneV1, operation_name))

    assert IMPLEMENTED_OPERATION_IDS == exact_operation_names
    assert HELD_OPERATION_IDS == ()
    assert structural_counts == {
        operation_name: 1 for operation_name in exact_operation_names
    }

    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import models, service as implementation
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.service import _read_public_agent_policy_evaluation_v1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.validation import TRANCHE_A_OPERATION_CONTRACTS
    from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_b.test_service_operations import (
        _common, _component_record, _stack_record, _text_record,
    )

    fields_by_operation = (
        dict(identity_query=_text_record("math_spec_id", "MATH-01")),
        dict(component_id="MATH-01", required_computability_classes=(models.ComputabilityClassV1.SPECIFICATION_COMPUTABLE,)),
        dict(trade_plan_candidate_id="TRADE::AP2", required_launch_roles=("MATH-01",)),
        dict(component_ids=("MATH-01",), include_optional=False),
        dict(component_id="MATH-01", input_values=_component_record(), expected_output_schema_ref="AP2::NO_OWNER_OUTPUT"),
        dict(stack_id="STACK::AP2", component_ids=("MATH-01",), input_values=_stack_record()),
        dict(trade_plan_candidate_id="TRADE::AP2", no_trade_candidate_id="NO_TRADE::AP2", comparison_basis="NO_LP06_ORIGINAL"),
        dict(trade_plan_candidate_id="TRADE::AP2", stack_id="STACK::AP2", accounting_tca_view_ref="UNAVAILABLE",
             risk_cash_state_ref="UNAVAILABLE", no_trade_candidate_id="NO_TRADE::AP2"),
        dict(snapshot_id="NO_CURRENT_SNAPSHOT", view_class="OWNER_PACKET_LINEAGE", include_value_lineage=True),
        dict(resolution_receipt_id="RECEIPT::AP2", explanation_scope="EXACT_TYPED_RECEIPT", max_evidence_items=2),
        dict(candidate_kind="FORMULA_SUCCESSOR", proposed_specification=_text_record("candidate_state", "PROVISIONAL"),
             source_candidate_refs=("ORIGINAL::AP2",), requested_owner_review=True),
        dict(missing_contract_ids=("MISSING::AP2",), reason_codes=(models.OperationBlockerCodeV1.INPUT_OWNER_MISSING,),
             priority="OWNER_REVIEW", requested_owner="CanonicalOwnerV1"),
        dict(template_ids=("TEMPLATE::AP2",), requested_lanes=("REPLAY",), input_lock_id="LOCK::AP2",
             campaign_execution_requested=False),
        dict(cohort_instance_id="COHORT::AP2", lane="REPLAY", input_lock_id="LOCK::AP2",
             result_packet=_text_record("result", "UNAVAILABLE")),
        dict(component_id="MATH-01", input_lock_id="LOCK::AP2", evidence_record_refs=("EVIDENCE::AP2",),
             required_lanes=("REPLAY",)),
    )
    def unexpected_material_access(*_args, **_kwargs):
        pytest.fail("a failed AP2 gate allowed material owner access or compute")

    class UnavailableComputeOwners:
        @property
        def packets(self):
            unexpected_material_access()

    guarded_compute = {"compute_component", "compute_stack", "compile_replay_paper_cohort"}
    for ordinal, (op, fields) in enumerate(zip(exact_operation_names, fields_by_operation, strict=True), 1):
        common = _common(op)
        context = common["context"]
        key = common["idempotency_key"]
        native = make_resolver(
            operation_id=op, envelope_overrides={"context_ref":context.context_id, "idempotency_key":key},
        )
        original_bundle, = native._bundles.values()
        common.update(principal_id=original_bundle.principal_id, capability_bundle_id=original_bundle.bundle_id)
        row = next(row for row in TRANCHE_A_OPERATION_CONTRACTS if row.operation_name == op)
        request = row.request_model(**common, **fields)
        service = _service(native)
        if op == "compile_replay_paper_cohort":
            service = replace(service, replay_paper_cohort_compiler=SimpleNamespace(compile=unexpected_material_access))
        if op in {"register_replay_paper_result", "build_evidence_bundle"}:
            service = replace(service, computation_evidence_service=SimpleNamespace(
                register_result=unexpected_material_access, build_bundle=unexpected_material_access,
                read_evidence_reference=unexpected_material_access,
            ))
        with monkeypatch.context() as patch:
            if op in guarded_compute:
                patch.setattr(implementation.FormulaInputResolverV1, "resolve", unexpected_material_access)
                patch.setattr(implementation.ApplicableStackResolverV1, "execute", unexpected_material_access)
                patch.setattr(implementation, "invoke_formula_v34", unexpected_material_access)
                patch.setattr(type(service.owner_registry), "packets", UnavailableComputeOwners.packets)
            try:
                response = getattr(service, op)(request)
            except ap2.AuthorityDeniedError:
                raise
            except ComputationControlPlaneError as exc:
                response = exc
        readback = _read_public_agent_policy_evaluation_v1(response)
        assert readback is not None, op
        evaluation, economics = readback
        assert evaluation.context.operation_profile_ref == f"AP2-OPPROFILE-{ordinal:02}"
        assert evaluation.capability_receipt.base_decision is native.last_decision
        assert len(evaluation.root_refs) == 5
        gates = evaluation.fusion.gate_results
        assert len(gates) == 12
        assert all(gate.state is ap2.AgentPolicyGateStateV2.PASS for gate in gates[:4]), op
        if op in {"resolve_identity", "get_snapshot_view", "explain_resolution"}:
            assert all(gate.state is ap2.AgentPolicyGateStateV2.NOT_APPLICABLE_WITH_PROOF for gate in gates[4:]), op
            assert all(evaluation.context.operation_profile_ref in gate.evidence_refs for gate in gates[4:]), op
            assert "SUBMIT_DISABLED" not in evaluation.capability_receipt.required_restrictive_controls, op
        if op in {"register_replay_paper_result", "build_evidence_bundle"}:
            assert response.reason_code is ReasonCode.INPUT_OWNER_MISSING
        if op in guarded_compute:
            assert all(gate.state is ap2.AgentPolicyGateStateV2.FAIL for gate in gates[4:]), op
            if op == "compile_replay_paper_cohort":
                assert response.reason_code is ReasonCode.INPUT_OWNER_MISSING
                assert "AP2 requires current producer evidence" in str(response)
            else:
                assert response.status is models.OperationStatusV1.BLOCKED
                assert response.blocker_codes == (models.OperationBlockerCodeV1.INPUT_OWNER_MISSING,)
        assert all(item.runtime_effect_authorized is False for item in (
            evaluation.task_dag, evaluation.fusion, evaluation.disagreements, evaluation.budgets, evaluation.capability_receipt,
        ))
        assert evaluation.record_eligible is False
        assert economics is None


def test_eligible_denied_and_no_trade_decisions_control_body_execution(monkeypatch) -> None:
    eligible = resolve_decision(make_resolver())
    denied = resolve_decision(
        make_resolver(
            envelope_overrides={"direct_provider_requested": True}
        )
    )
    no_trade = resolve_decision(
        make_resolver(
            envelope_overrides={
                "terminal_no_trade": True,
                "reoptimization_variable_ids": (
                    "market",
                    "venue",
                    "size",
                    "next_target",
                ),
            }
        ),
        requested_scope_refs={
            "qku_scope_refs": ("QKU::ST12E::TEST",),
            "formula_scope_refs": ("MATH-01",),
        },
    )

    eligible_request = _AdmissionProbeRequest()
    with pytest.raises(_OperationBodyTouched):
        _service(_CountingAdmission(eligible)).resolve_identity(
            eligible_request  # type: ignore[arg-type]
        )
    assert eligible_request.operation_body_reads == 1

    denied_request = _AdmissionProbeRequest()
    with pytest.raises(AuthorityDeniedError) as denied_error:
        _service(_CountingAdmission(denied)).resolve_identity(
            denied_request  # type: ignore[arg-type]
        )
    assert not isinstance(
        denied_error.value, NoTradeReoptimizationRouteError
    )
    assert denied_request.operation_body_reads == 0

    # A typed rejected result produced by an operation's existing error path
    # must leave the finalizer without inspecting any protected request/body data.
    from types import SimpleNamespace
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import service as public_service
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.models import OperationStatusV1

    def protected_read(*args, **kwargs):
        raise AssertionError("denied finalizer tried to re-read material receipt references")

    @public_service._finalize_public_operation_v1
    def rejected_after_admission_probe(plane, request):
        with pytest.raises(AuthorityDeniedError):
            public_service._admit_agent_request(plane, request)
        return SimpleNamespace(status=OperationStatusV1.REJECTED)

    with monkeypatch.context() as guard:
        guard.setattr(public_service, "_public_receipt_references_v1", protected_read)
        rejection = rejected_after_admission_probe(_service(_CountingAdmission(denied)), denied_request)
    assert rejection.status is OperationStatusV1.REJECTED
    assert denied_request.operation_body_reads == 0

    no_trade_request = _AdmissionProbeRequest()
    with pytest.raises(NoTradeReoptimizationRouteError) as routed:
        _service(_CountingAdmission(no_trade)).resolve_identity(
            no_trade_request  # type: ignore[arg-type]
        )
    assert routed.value.decision is no_trade
    assert no_trade_request.operation_body_reads == 0
    assert no_trade.decision_state is (
        AgentCapabilityDecisionStateV1.NO_TRADE_REOPTIMIZATION_ROUTED
    )
    assert no_trade.terminal_route == (
        "PRETRADE1_BOUNDED_TRADEPLAN_VARIABLE_REOPTIMIZATION"
    )
    assert {
        "qku_scope_refs=QKU::ST12E::TEST",
        "formula_scope_refs=MATH-01",
        "reoptimization_variable_id=market",
        "reoptimization_variable_id=venue",
        "reoptimization_variable_id=size",
        "reoptimization_variable_id=next_target",
    } <= set(no_trade.scope_refs)
    assert no_trade.agent_orch_receipt_ref
    assert no_trade.st12c_causation_correlation_refs
    assert "OWNER_REVIEW_REQUIRED" in no_trade.alternative_route_refs
    assert no_trade.no_effect_profile_ref == NO_EFFECT_PROFILE_REF
    assert "QKU_AND_FORMULA_IMMUTABLE" in no_trade.limitation_codes
    assert no_trade.runtime_effect_authorized is False
    assert set(("market", "venue", "size", "next_target")) <= set(
        NO_TRADE_REOPTIMIZATION_VARIABLE_IDS
    )


def test_idempotency_and_receipt_links_remain_existing_no_effect_truth(tmp_path) -> None:
    first_resolver = make_resolver()
    first_bundle = next(iter(first_resolver._bundles.values()))
    second_envelope = dict(first_bundle.task_envelope)
    second_envelope["idempotency_key"] = "ST12E_IDEMPOTENCY::SECOND"
    second_bundle = replace(
        first_bundle,
        bundle_id="ST12E_TEST_BUNDLE_SECOND",
        task_envelope=second_envelope,
    )
    resolver = AgentCapabilityResolverV1(
        policy_store(),
        {
            first_bundle.bundle_id: first_bundle,
            second_bundle.bundle_id: second_bundle,
        },
    )

    first = resolve_decision(resolver)
    repeated = resolve_decision(resolver)
    duplicate = resolve_decision(
        resolver,
        capability_bundle_id=second_bundle.bundle_id,
        request_idempotency_key="ST12E_IDEMPOTENCY::SECOND",
    )

    assert first is repeated
    assert first.agent_orch_receipt_ref.startswith(
        "AGENT_ORCH1::AGENTDECISIONRECEIPTV1_"
    )
    assert first.agent_orch_receipt_ref in first.evidence_refs
    assert first.task_id in first.evidence_refs
    assert first.st12c_causation_correlation_refs
    assert first.no_effect_profile_ref == NO_EFFECT_PROFILE_REF
    assert first.runtime_effect_authorized is False
    assert ReasonCode.IDEMPOTENCY_CONFLICT in duplicate.reason_codes
    assert not duplicate.eligible
    _exercise_lp08_svc1_cold_acceptance(tmp_path)


def _exercise_lp08_svc1_cold_acceptance(tmp_path, *, missing_gate_only=False):
    import json
    import subprocess
    import sys
    import tempfile
    import time
    from dataclasses import asdict
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal

    from src.qtt.service.pr169_svc1_resolvers import DashboardReadModelService
    from src.qtt.stage1_prediction_markets.orderbook_event_state_snapshot.handoff import _require_public_publication_handle_v1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import input_resolver, service
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError, PersistenceContractError
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.models import (
        ComputationScopeV1, ComputeComponentRequestV1, OperationBlockerCodeV1, OperationStatusV1,
        SubmitCandidateProposalRequestV1, TypedValueKindV1, TypedValueRecordV1, TypedValueV1,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.parameter_policy import LP08_RESEARCH_CONFORMANCE_PROFILE_REF_V1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.persistence import LP08ResearchStoreV1, _lp08_ref_v1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.service import _read_public_agent_policy_evaluation_v1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.sqlite_reference import _SQLiteReferenceTransactionV1
    from tests.source_evidence.test_s1_pit_data_phase_a_01 import (
        _LP08_COLD_ACCEPTANCE_CAPTURE_SECONDS, _assert_lp02_kalshi_native_translation,
        _exercise_lp08_contemporary_kalshi_source,
    )
    from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_b.test_service_operations import (
        FORMULA_INPUT_AUTHORITY_BY_MATH_ID, OwnerValuePacketV1, PointInTimeClocksV1, _common, _context, _text_record,
    )

    reservation_lifetime_seconds = 20 if missing_gate_only else 40
    observed = []

    def run(publication, *, venue_owner=None):
        from src.qtt.stage1_prediction_markets.qku_computation_control_plane.latency_policy import local_duration_now_ns

        active_started = local_duration_now_ns()
        entry = _require_public_publication_handle_v1(publication=publication)
        state, = entry[3].values()
        at = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=(entry[8] + 999) // 1000)
        context = replace(_context(component_ids=("MATH-04",)), context_id="SYN::LP08::KALSHI_SPREAD",
            as_of=at, observed_at=at, source_epoch_id=entry[10], input_version=entry[11],
            scope=ComputationScopeV1(state.market_id, state.profile_id.value, entry[4][0].event_id_or_none,
                state.instrument_id, "MODE_CONTEXT::CONTRACT_ONLY", state.state_id))
        bindings = FORMULA_INPUT_AUTHORITY_BY_MATH_ID["MATH-04"]
        public = tuple(row.binding_id for row in bindings if row.accepted_upstream_owner_id == "SelectedVenuePublicMarketDataOwnerV1")
        registry = input_resolver.issue_public_owner_registry_v1(publication=publication, context=context,
                                                                 binding_ids=public, source_bindings=entry[5])
        if missing_gate_only:
            payout, = (row for row in bindings if row.binding_id not in public)
            before = at - timedelta(seconds=1)
            payout_packet = OwnerValuePacketV1(packet_id="SYN::LP08::PAYOUT", owner_id=payout.accepted_upstream_owner_id,
                packet_type=payout.accepted_packet_or_snapshot_type, schema_id=payout.schema_id, schema_version=payout.schema_version,
                context_id=context.context_id, scope=context.scope, source_epoch_id=context.source_epoch_id, input_version=context.input_version,
                clocks=PointInTimeClocksV1(before, before, before, before, before, at), ttl=timedelta(seconds=30),
                values={payout.exact_field_path: "1"}, authorized_binding_ids=(payout.binding_id,),
                producer_receipt_id="SYN::LP08::PAYOUT_RECEIPT", producer_receipt_type=payout.producer_receipt_type,
                source_state_and_claim_lineage=payout.source_state_and_claim_lineage, provider_sequence=None, revision=1)
            payout_registry = CanonicalOwnerPacketRegistryV1((payout_packet,))
        else:
            from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_f.test_replay_paper_evidence_matrix import (
                _preregister_lp08_market_method_v1,
            )

            subject = input_resolver._resolve_lp08_offline_market_subject_v1(publication, context=context)
            payout_registry = input_resolver._issue_lp08_payout_registry_v1(publication, context=context)
        registry = input_resolver._join_public_owner_dependencies_v1(registry=registry, dependencies=payout_registry)
        if missing_gate_only:
            return study(publication, venue_owner, context, registry, active_started)
        def foreign_original(foreign_publication, *, venue_owner):
            foreign = _require_public_publication_handle_v1(publication=foreign_publication)
            assert foreign[10] == entry[10] and foreign[4][0].metadata_id != entry[4][0].metadata_id
            return venue_owner

        foreign_venue = _exercise_lp08_contemporary_kalshi_source(foreign_original, alternative_grid=True)
        lp03 = tmp_path / "lp03-matched"
        return _preregister_lp08_market_method_v1(
            lp03, publication=publication, context=context, subject=subject,
            callback=lambda method_binding: study(publication, venue_owner, context, registry, active_started,
                                                  method_binding, subject, foreign_venue),
        )

    def study(publication, venue_owner, context, registry, active_started, method_binding=None, subject=None, foreign_venue=None):
        from src.qtt.stage1_prediction_markets.qku_computation_control_plane.latency_policy import local_duration_now_ns

        at = context.as_of
        clock_offset = [0]
        base_clock = time.time_ns
        store, contexts = LP08ResearchStoreV1.for_software_conformance_v1(
            tmp_path, profile_ref=LP08_RESEARCH_CONFORMANCE_PROFILE_REF_V1,
            clock_ns=lambda: base_clock() + clock_offset[0],
        )
        proposal = _text_record("hypothesis", "measure full spread")
        origin = "SYN::LP08::OWNER_DIRECTION"
        decision_ref = store.admit_research_intent_v1(publication=publication, operation_context=context,
            proposed_specification=proposal, origin_ref=origin, hypothesis_id="LP08::MEASURE_FULL_SPREAD",
            expires_utc_ns=base_clock() + reservation_lifetime_seconds * 1_000_000_000, owner_context=contexts.owner)
        with store._database_v1(read_only=True) as reader:
            _, intent = store._read_v1(reader, "WORKFLOW_RESERVATION", _lp08_ref_v1("WORKFLOW_RESERVATION", decision_ref))
        peer_ref = next(iter(policy_store().snapshot.agent_orch_receipt_refs_by_candidate_id.values()))

        def capability(operation, principal, source, duty, *, bundle_ref=None, **extra):
            bundle_id = bundle_ref or "CAPABILITY::LP08::" + operation
            resolver = make_resolver(operation_id=operation, bundle_overrides={
                "bundle_id": bundle_id, "principal_id": principal, "current_agent_id": principal,
                "certified_source_agent_ids": (source,), "role_ref": duty, "duty_ref": duty,
            }, envelope_overrides={
                "context_ref": context.context_id, "formula_scope_refs": ("MATH-04",),
                "implementation_version_requirements": ("MATH-04::1.1R1",),
                "candidate_scope_ref": "TradePlanCandidateV1::" + intent["candidate_ref"],
                "idempotency_key": "IDEMPOTENCY::" + operation, **extra,
            })
            return resolver._bundles[bundle_id]

        producers = (
            capability("compute_component", "research_agent", "AGENT_NL_02", "SCOUT_AGENT"),
            capability("submit_candidate_proposal", "commander_agent", "AGENT_NL_05", "COMMANDER_AGENT"),
        )
        resolver = AgentCapabilityResolverV1(policy_store(), {bundle.bundle_id: bundle for bundle in producers})
        plane = QKUComputationControlPlaneV1(
            registry, resolver, lp08_research_store=store, selected_venue_policy_owner=venue_owner,
        )
        if not missing_gate_only:
            from tests.stage1_prediction_markets.qku_computation_control_plane.test_integration_snapshot_matrix import (
                _register_lp08_no_trade_kernel,
            )

            economics_owner, economic_ref, economic_trust, original_economic_authority = _register_lp08_no_trade_kernel(
                store, publication=publication, context=context, decision_ref=decision_ref, subject=subject,
                owner_context=contexts.owner,
            )
            store.bind_lp08_matched_case_v1(
                decision_ref, method_binding=method_binding, economics_owner=economics_owner,
                economics_receipt_ref=economic_ref, venue_owner=venue_owner, owner_context=contexts.owner,
            )
        supplied_payout = TypedValueRecordV1((TypedValueV1("payout", TypedValueKindV1.DECIMAL,
            Decimal("1"), "currency per winning contract", "separately owned contract semantics"),))
        compute_request = ComputeComponentRequestV1(**dict(_common("compute_component", context=context),
            requested_at=at, principal_id="research_agent", capability_bundle_id=producers[0].bundle_id),
            component_id="MATH-04", expected_output_schema_ref="MATH-04::OUTPUT", input_values=supplied_payout)
        store.bind_component_request_v1(decision_ref, compute_request, owner_context=contexts.owner)

        def request_proposal(result_ref, review_ref):
            return SubmitCandidateProposalRequestV1(**dict(_common("submit_candidate_proposal", context=context),
                requested_at=at, principal_id="commander_agent", capability_bundle_id=producers[1].bundle_id),
                candidate_kind="LP08_OWNER_THESIS", proposed_specification=proposal,
                source_candidate_refs=(decision_ref, result_ref, review_ref, origin), requested_owner_review=True)

        def row_counts():
            with store._database_v1(read_only=True) as adapter:
                return (
                    adapter._connection.execute("SELECT count(*) FROM receipt_records").fetchone()[0],
                    adapter._connection.execute("SELECT count(*) FROM idempotency_claims").fetchone()[0],
                    adapter._connection.execute("SELECT count(*) FROM outbox_intents").fetchone()[0],
                )

        def refuse_changed_parent_at_commit(kind, operation, *, typed_response=False):
            native_write = LP08ResearchStoreV1._write_v1
            read_parent = type(economics_owner)._original_row_v1
            before = row_counts()
            reached = []

            def writer(owner, current_kind, *args, **kwargs):
                if current_kind == kind:
                    check = kwargs["before_commit"]

                    def mutate_final_parent():
                        reached.append(current_kind)

                        def read_altered_kernel(economic_owner, ref, form, **lookup):
                            row = read_parent(economic_owner, ref, form, **lookup)
                            if form == "KERNEL":
                                signed, body = row
                                original, = body["originals"]
                                changed = ("0" if original["signature_hex"][0] != "0" else "1") + original["signature_hex"][1:]
                                return signed, dict(body, originals=[dict(original, signature_hex=changed)])
                            return row

                        with pytest.MonkeyPatch.context() as parent_changed:
                            parent_changed.setattr(type(economics_owner), "_original_row_v1", read_altered_kernel)
                            check()

                    kwargs["before_commit"] = mutate_final_parent
                return native_write(owner, current_kind, *args, **kwargs)

            with pytest.MonkeyPatch.context() as parent_changed:
                parent_changed.setattr(LP08ResearchStoreV1, "_write_v1", writer)
                if typed_response:
                    blocked = operation()
                    assert blocked.status is not OperationStatusV1.SUCCEEDED
                    assert blocked.component_result.formula_output is None
                    assert blocked.receipt_refs == (ReasonCode.EVIDENCE_AUTHORITY_UNAVAILABLE.value,)
                else:
                    with pytest.raises(ComputationControlPlaneError, match="original kernel or owner inputs changed"):
                        operation()
            assert reached == [kind] and row_counts() == before

        def assert_restricted(response, *reason_codes):
            assert response.status is OperationStatusV1.BLOCKED
            assert response.blocker_codes == (OperationBlockerCodeV1.DEPENDENCY_UNRESOLVED,)
            assert response.proposal.proposal_state == "RESEARCH_ABSTAINED"
            projection, economic = _read_public_agent_policy_evaluation_v1(response)
            assert economic is None and projection.record_eligible is False
            assert len(set(projection.root_refs)) == 5 and response.receipt_refs == projection.root_refs
            assert all(not ref.startswith("LP08_RESEARCH::") for ref in response.receipt_refs)
            assert {reason.value for reason in reason_codes} <= set(projection.capability_receipt.ordered_reason_codes)
            assert {"KEEP_RESERVATIONS", "KEEP_OBLIGATIONS", "NO_NEW_EXPOSURE"} <= set(
                projection.capability_receipt.required_restrictive_controls,
            )
            assert projection.capability_receipt.budget_receipt.effective_remaining_time_ns == 0
            assert _read_public_agent_policy_evaluation_v1(replace(response)) is None

        if missing_gate_only:
            before = row_counts()
            with pytest.MonkeyPatch.context() as blocked_producer:
                def protected_work(*args, **kwargs):
                    pytest.fail("Missing MATH-04 owner gates reached protected operand or claim work")

                blocked_producer.setattr(LP08ResearchStoreV1, "_component_lease_v1", protected_work)
                blocked_producer.setattr(service.FormulaInputResolverV1, "resolve", protected_work)
                blocked_producer.setattr(service, "invoke_formula_v34", protected_work)
                computed = plane.compute_component(compute_request)
            assert computed.status is OperationStatusV1.BLOCKED, computed
            assert computed.blocker_codes == (OperationBlockerCodeV1.INPUT_OWNER_MISSING,)
            assert computed.component_result.formula_output is None
            assert computed.receipt_refs == (ReasonCode.INPUT_OWNER_MISSING.value,)
            preflight, _ = _read_public_agent_policy_evaluation_v1(computed)
            assert len(set(preflight.root_refs)) == 5 and preflight.record_eligible is False
            gate_states = {gate.gate_id: gate.state.value for gate in preflight.fusion.gate_results}
            assert {gate_states[f"AP2-G{i:02}"] for i in (1, 2, 3, 4)} == {"PASS"}
            assert gate_states["AP2-G07"] == gate_states["AP2-G12"] == "FAIL"
            op11 = request_proposal(_lp08_ref_v1("OP05_RESULT", decision_ref, "UNAVAILABLE"),
                                   _lp08_ref_v1("INDEPENDENT_CHALLENGE", decision_ref, "UNAVAILABLE"))
            assert_restricted(plane.submit_candidate_proposal(op11), ReasonCode.INPUT_OWNER_MISSING,
                              ReasonCode.PEER_CHALLENGE_REQUIRED)
            repeated = plane.submit_candidate_proposal(op11)
            assert_restricted(repeated, ReasonCode.PEER_CHALLENGE_REQUIRED)
            with pytest.MonkeyPatch.context() as revoked_operator:
                revoked_operator.setattr(resolver, "_bundles", MappingProxyType({producers[0].bundle_id: producers[0]}))
                with pytest.raises(ComputationControlPlaneError, match="AP2 original invocation not current"):
                    _read_public_agent_policy_evaluation_v1(repeated)
            source = store._sources.pop(decision_ref)
            try:
                read_original = LP08ResearchStoreV1._read_v1

                def only_scope_and_origin(owner, adapter, kind, ref, **kwargs):
                    assert kind in {"STORE_ENROLLMENT", "WORKFLOW_RESERVATION", "ORIGIN_OBSERVED"}
                    return read_original(owner, adapter, kind, ref, **kwargs)

                with pytest.MonkeyPatch.context() as blocked_source:
                    blocked_source.setattr(LP08ResearchStoreV1, "_read_v1", only_scope_and_origin)
                    assert_restricted(plane.submit_candidate_proposal(op11), ReasonCode.SOURCE_RIGHTS_BLOCKED)
            finally:
                store._sources[decision_ref] = source
            with pytest.raises(ComputationControlPlaneError, match="LP08_ORIGINAL_HANDOFF_REFERENCE_KIND"):
                plane.submit_candidate_proposal(replace(op11, source_candidate_refs=(decision_ref,
                    "LP08_RESEARCH::OP05_RESULT::untrusted", op11.source_candidate_refs[2], origin)))
            with pytest.raises(PersistenceContractError) as conflict:
                plane.submit_candidate_proposal(replace(op11, proposed_specification=_text_record("hypothesis", "changed")))
            assert conflict.value.reason_code is ReasonCode.IDEMPOTENCY_CONFLICT
            delivery = _lp08_ref_v1("DELIVERY", store._enrollment, "SVC1", "RESEARCH_PROPOSAL_INBOX", decision_ref)
            item_ref = _lp08_ref_v1("RECEIVER_ACCEPTANCE", delivery)
            svc = DashboardReadModelService(lp08_research_store=store, lp08_research_context=contexts.receiver)
            for _ in range(2):
                with pytest.raises(ComputationControlPlaneError, match="COMMITTED_WORKFLOW_DELIVERY_REQUIRED"):
                    svc.receive_research_proposal_v1(delivery, receiver_context=contexts.receiver)
            assert row_counts() == before
            trust = store.verification_anchor_v1(owner_context=contexts.owner)
            store.close_issuer_v1(owner_context=contexts.owner)
            del svc, plane, resolver, store, contexts
            cold_owner = AgentCapabilityResolverV1(policy_store(), {bundle.bundle_id: bundle for bundle in producers})
            cold_store, cold_context = LP08ResearchStoreV1.open_research_reader_v1(
                trust=trust, capability_owner=cold_owner, source_bindings=((decision_ref, publication, context),),
            )
            reopened = DashboardReadModelService(lp08_research_store=cold_store, lp08_research_context=cold_context)
            with pytest.raises(ComputationControlPlaneError, match="ORIGINAL_RECEIPT_ABSENT"):
                reopened.read_research_proposal_v1(item_ref, reader_context=cold_context)
            observed.append("LP08_OP05_AND_OP11_RESTRICTIVE_NO_RECEIVER_ROW")
            return

        from src.qtt.stage1_prediction_markets.qku_computation_control_plane import source_policy
        from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import SourcePolicyError
        from src.qtt.stage1_prediction_markets.qku_computation_control_plane.serialization import deterministic_json

        def verify_precompute_refusal(owner, symbol, missing_gate, substitute=None):
            before = row_counts()
            with pytest.MonkeyPatch.context() as refused_owner:
                def missing(*_args, **_kwargs):
                    raise SourcePolicyError(ReasonCode.EVIDENCE_GRANT_INVALID, "original matched proof deliberately withheld")

                def protected_work(*_args, **_kwargs):
                    pytest.fail("invalid matched owner evidence reached operand, claim or compute")

                refused_owner.setattr(owner, symbol, missing if substitute is None else substitute)
                refused_owner.setattr(LP08ResearchStoreV1, "_component_lease_v1", protected_work)
                refused_owner.setattr(service.FormulaInputResolverV1, "resolve", protected_work)
                refused_owner.setattr(service, "invoke_formula_v34", protected_work)
                blocked = plane.compute_component(compute_request)
            assert blocked.status is OperationStatusV1.BLOCKED and blocked.component_result.formula_output is None
            preflight, _ = _read_public_agent_policy_evaluation_v1(blocked)
            assert len(set(preflight.root_refs)) == 5 and not preflight.record_eligible
            gates = {row.gate_id: row.state.value for row in preflight.fusion.gate_results}
            assert gates[missing_gate] == "FAIL"
            assert {gates[f"AP2-G{i:02}"] for i in range(1, 5)} == {"PASS"}
            assert row_counts() == before

        verify_precompute_refusal(LP08ResearchStoreV1, "_read_lp08_prior_method_review_v1", "AP2-G07")
        read_prior = LP08ResearchStoreV1._read_lp08_prior_method_review_v1

        def altered_prior(store, decision_id):
            ref, body, signature, observed_ns = read_prior(store, decision_id)
            invalid_signature = ("0" if signature[0] != "0" else "1") + signature[1:]
            return ref, body, invalid_signature, observed_ns

        verify_precompute_refusal(LP08ResearchStoreV1, "_read_lp08_prior_method_review_v1", "AP2-G07", altered_prior)
        venue_original = source_policy._read_lp08_selected_venue_use_v1

        def same_epoch_foreign_grid(_owner, **scope):
            return venue_original(foreign_venue, **scope)

        verify_precompute_refusal(source_policy, "_read_lp08_selected_venue_use_v1", "AP2-G06")
        verify_precompute_refusal(source_policy, "_read_lp08_selected_venue_use_v1", "AP2-G06", same_epoch_foreign_grid)
        verify_precompute_refusal(type(economics_owner), "_require_current_lp08_kernel_v1", "AP2-G12")
        prepare_evidence = LP08ResearchStoreV1._lp08_match_policy_evidence_v1

        def without_gate(gate_id):
            def omit(store, *args, **kwargs):
                evidence = prepare_evidence(store, *args, **kwargs)
                return replace(
                    evidence,
                    gate_evidence=tuple(row for row in evidence.gate_evidence if row.gate_id != gate_id),
                    inapplicability_proofs=tuple(row for row in evidence.inapplicability_proofs if row.gate_id != gate_id),
                )
            return omit

        for gate_id in ("AP2-G08", "AP2-G09", "AP2-G10", "AP2-G11"):
            verify_precompute_refusal(LP08ResearchStoreV1, "_lp08_match_policy_evidence_v1", gate_id, without_gate(gate_id))
        refuse_changed_parent_at_commit("OP05_RESULT", lambda: plane.compute_component(compute_request), typed_response=True)
        calculated = []
        compute_errors = []
        with pytest.MonkeyPatch.context() as compute_counter:
            original_formula = service.invoke_formula_v34
            original_blocked = service._blocked_component

            def count_original_formula(math_id, values):
                calculated.append(math_id)
                return original_formula(math_id, values)

            def capture_blocked(request, error):
                compute_errors.append(str(error))
                return original_blocked(request, error)

            compute_counter.setattr(service, "invoke_formula_v34", count_original_formula)
            compute_counter.setattr(service, "_blocked_component", capture_blocked)
            computed = plane.compute_component(compute_request)
            assert computed.status is OperationStatusV1.SUCCEEDED, (compute_errors, computed)
            duplicate = plane.compute_component(compute_request)
            assert duplicate.receipt_refs == computed.receipt_refs, (compute_errors, duplicate)
        assert calculated == ["MATH-04"], (calculated, compute_errors)
        computed = duplicate
        policy, _ = _read_public_agent_policy_evaluation_v1(computed)
        gate_states = {gate.gate_id: gate.state.value for gate in policy.fusion.gate_results}
        assert gate_states["AP2-G08"] == "NOT_APPLICABLE_WITH_PROOF"
        assert all(state == "PASS" for gate, state in gate_states.items() if gate != "AP2-G08")
        assert computed.component_result.formula_output.value == Decimal("0.015")
        result_ref, = (ref for ref in computed.receipt_refs if ref.startswith("LP08_RESEARCH::OP05_RESULT::"))
        with store._database_v1(read_only=True) as reader:
            native_result, result = store._read_v1(reader, "OP05_RESULT", result_ref)
        assert result["matched_ancestry"]["LP06_kernel_ref"] == economic_ref
        assert result["matched_ancestry"]["subject_ref"] == subject.subject_ref
        assert result["precompute_lock_ref"] != result["input_lock_ref"]
        assert sum(row[4] == subject.payout_receipt_ref for row in result["ordered_values"]) == 1
        cache_rows = row_counts()
        recheck = LP08ResearchStoreV1._recheck_lp08_match_v1
        with pytest.MonkeyPatch.context() as last_fence:
            def withdraw_on_release(store, decision, matched, *, validate_parents=False):
                if validate_parents:
                    raise SourcePolicyError(ReasonCode.EVIDENCE_GENERATION_STALE, "matched lease withdrawn at cached release")
                return recheck(store, decision, matched, validate_parents=validate_parents)

            last_fence.setattr(LP08ResearchStoreV1, "_recheck_lp08_match_v1", withdraw_on_release)
            refused_cache = plane.compute_component(compute_request)
        assert refused_cache.status is not OperationStatusV1.SUCCEEDED and refused_cache.component_result.formula_output is None
        assert refused_cache.receipt_refs == (ReasonCode.EVIDENCE_GENERATION_STALE.value,)
        assert len(set(_read_public_agent_policy_evaluation_v1(refused_cache)[0].root_refs)) == 5
        assert row_counts() == cache_rows
        review_ref = _lp08_ref_v1("INDEPENDENT_CHALLENGE", decision_ref, result["input_lock_ref"],
                                 result_ref, "risk_manager_agent", "RISK_AGENT", "RATIONAL_FULL_SPREAD_V1")
        op11 = request_proposal(result_ref, review_ref)
        before_review = row_counts()
        assert_restricted(plane.submit_candidate_proposal(op11), ReasonCode.PEER_CHALLENGE_REQUIRED)
        assert row_counts() == before_review
        reviewer = capability("build_evidence_bundle", "risk_manager_agent", "AGENT_RT_07", "RISK_AGENT",
            idempotency_key=review_ref + "::ADMISSION", peer_challenge_requirement=True, peer_challenge_satisfied=True,
            peer_challenge_principal_id="governance_agent", peer_challenge_duty_ref="GOVERNANCE_AGENT",
            peer_challenge_receipt_ref=peer_ref, peer_reasoning_chain_ref="SYN::LP08::REVIEW_SCOPE")
        resolver._bundles = MappingProxyType({**resolver._bundles, reviewer.bundle_id: reviewer})
        with pytest.raises(ComputationControlPlaneError, match="INDEPENDENT_REVIEW_CONTEXT"):
            store.record_independent_challenge_v1(decision_ref=decision_ref, producer_result_ref=result_ref,
                capability_bundle_id=reviewer.bundle_id, reviewer_context=object())
        def submit_review():
            return store.record_independent_challenge_v1(decision_ref=decision_ref, producer_result_ref=result_ref,
                capability_bundle_id=reviewer.bundle_id, reviewer_context=contexts.reviewer)

        refuse_changed_parent_at_commit("INDEPENDENT_CHALLENGE", submit_review)
        assert submit_review() == review_ref
        with store._database_v1(read_only=True) as reader:
            retained_review = store._read_v1(reader, "INDEPENDENT_CHALLENGE", review_ref)
        review_counts = row_counts()
        assert base_clock() > retained_review[0].observed_utc_ns
        with pytest.MonkeyPatch.context() as repeated_review:
            def no_second_reconstruction(*_args, **_kwargs):
                pytest.fail("same stable challenge replay repeated arithmetic")

            repeated_review.setattr(LP08ResearchStoreV1, "_reconstruct_lp08_challenge_value_v1", no_second_reconstruction)
            assert store.record_independent_challenge_v1(decision_ref=decision_ref, producer_result_ref=result_ref,
                capability_bundle_id=reviewer.bundle_id, reviewer_context=contexts.reviewer) == review_ref
            with pytest.raises(ComputationControlPlaneError, match="ORIGINAL_RECEIPT_ABSENT"):
                store.record_independent_challenge_v1(
                    decision_ref=decision_ref, producer_result_ref=_lp08_ref_v1("OP05_RESULT", result_ref, "FOREIGN"),
                    capability_bundle_id=reviewer.bundle_id, reviewer_context=contexts.reviewer,
                )
            repeated_review.setattr(LP08ResearchStoreV1, "_read_lp08_prior_method_review_v1", altered_prior)
            with pytest.raises(ComputationControlPlaneError, match="original matched ancestry is unavailable"):
                store.record_independent_challenge_v1(decision_ref=decision_ref, producer_result_ref=result_ref,
                    capability_bundle_id=reviewer.bundle_id, reviewer_context=contexts.reviewer)
        with store._database_v1(read_only=True) as reader:
            assert store._read_v1(reader, "INDEPENDENT_CHALLENGE", review_ref) == retained_review
        assert row_counts() == review_counts
        response = plane.submit_candidate_proposal(op11)
        assert response.status is OperationStatusV1.SUCCEEDED, response
        op11_policy, economic = _read_public_agent_policy_evaluation_v1(response)
        assert economic.state == "EXACT_LP06_OWNER_NO_TRADE_BASELINE" and economic.economic_decision_ref == economic_ref
        assert economic.blocker_ref == "LP06::PAIRWISE_COMPARISON_UNAVAILABLE"
        assert op11_policy.fusion.action_disposition == "NO_TRADE"
        assert all(row.evidence_state != "VALIDATED_NO_EFFECT" for row in op11_policy.predecessor_evidence_bindings
                   if row.binding_id == "AP2-PRED-025")
        delivery, = (ref for ref in response.receipt_refs if ref.startswith("LP08_RESEARCH::DELIVERY::"))
        review_terminal, = (ref for ref in response.receipt_refs if ref.startswith("LP08_RESEARCH::WORKFLOW_TERMINAL::"))
        with store._database_v1(read_only=True) as reader:
            original_proposal = store._read_v1(reader, "WORKFLOW_TERMINAL", review_terminal)
        assert base_clock() > original_proposal[0].observed_utc_ns
        proposal_counts = row_counts()
        with pytest.MonkeyPatch.context() as same_proposal:
            def no_new_policy(*_args, **_kwargs):
                pytest.fail("exact OP11 replay regenerated policy or lifecycle")

            same_proposal.setattr(LP08ResearchStoreV1, "_evaluate_proposal_v1", no_new_policy)
            duplicate_proposal = plane.submit_candidate_proposal(op11)
        duplicate_policy, duplicate_economic = _read_public_agent_policy_evaluation_v1(duplicate_proposal)
        assert duplicate_proposal.receipt_refs == response.receipt_refs
        assert deterministic_json(duplicate_policy) == deterministic_json(op11_policy)
        assert deterministic_json(duplicate_economic) == deterministic_json(economic)
        with store._database_v1(read_only=True) as reader:
            assert store._read_v1(reader, "WORKFLOW_TERMINAL", review_terminal) == original_proposal
        assert row_counts() == proposal_counts
        with pytest.raises(PersistenceContractError) as conflict:
            plane.submit_candidate_proposal(replace(op11, proposed_specification=_text_record("hypothesis", "changed")))
        assert conflict.value.reason_code is ReasonCode.IDEMPOTENCY_CONFLICT

        from uuid import uuid4
        from src.qtt.plugins.source_intake import ResearchSubmissionKindV1, ResearchSubmissionV1
        from src.qtt.stage1_prediction_markets.qku_computation_control_plane.market_alpha_intelligence import ResearchCandidateKeyV1

        def with_origin_transport(origin_ref):
            rpc = str(uuid4())
            key = f"LP08::OP11::TRANSPORT::{rpc}"
            original = producers[1]
            alias_bundle = replace(original, bundle_id=f"LP08::CAPABILITY::{rpc}",
                                   task_envelope={**original.task_envelope, "idempotency_key": key})
            resolver._bundles = MappingProxyType({**resolver._bundles, alias_bundle.bundle_id: alias_bundle})
            return replace(op11, request_id=rpc, idempotency_key=key, capability_bundle_id=alias_bundle.bundle_id,
                           source_candidate_refs=(decision_ref, result_ref, review_ref, origin_ref))

        def assert_original_publication(reply):
            actual_policy, actual_economics = _read_public_agent_policy_evaluation_v1(reply)
            assert reply.status is OperationStatusV1.SUCCEEDED and reply.receipt_refs == response.receipt_refs
            assert deterministic_json(actual_policy) == deterministic_json(op11_policy)
            assert deterministic_json(actual_economics) == deterministic_json(economic)

        primary_transport = with_origin_transport(origin)
        assert primary_transport.request_id != op11.request_id
        with pytest.MonkeyPatch.context() as alias_rollback:
            def refuse_alias_commit(_transaction):
                raise PersistenceContractError(ReasonCode.PERSISTENCE_UNAVAILABLE, "injected OP11 transport rollback")

            alias_rollback.setattr(_SQLiteReferenceTransactionV1, "commit", refuse_alias_commit)
            with pytest.raises(PersistenceContractError, match="OP11 transport rollback"):
                plane.submit_candidate_proposal(primary_transport)
        assert row_counts() == proposal_counts
        with pytest.MonkeyPatch.context() as no_research:
            no_research.setattr(LP08ResearchStoreV1, "_evaluate_proposal_v1", no_new_policy)
            no_research.setattr(LP08ResearchStoreV1, "_reconstruct_lp08_challenge_value_v1", no_new_policy)
            no_research.setattr(service, "invoke_formula_v34", no_new_policy)
            assert_original_publication(plane.submit_candidate_proposal(primary_transport))
            primary_alias_counts = row_counts()
            assert primary_alias_counts == (proposal_counts[0] + 1, proposal_counts[1] + 4, proposal_counts[2])
            assert_original_publication(plane.submit_candidate_proposal(primary_transport))
            with pytest.raises(PersistenceContractError, match="ORIGIN_TRANSPORT_ALREADY_BOUND"):
                plane.submit_candidate_proposal(with_origin_transport(origin))
            assert row_counts() == primary_alias_counts

            scope = context.scope
            research_candidate = ResearchCandidateKeyV1(
                "STAGE_1_PREDICTION_MARKETS", scope.venue_scope_id, scope.event_scope_id,
                scope.instrument_or_contract_scope_id, "YES_FULL_SPREAD", "LP08::MEASURE_FULL_SPREAD", "1",
                "MATH-04", "MATH-04::1.1R1",
            )
            intake_author = capability("submit_candidate_proposal", "research_agent", "AGENT_NL_02", "SCOUT_AGENT",
                                        bundle_ref="LP08::CAPABILITY::SECONDARY_ORIGIN")
            resolver._bundles = MappingProxyType({**resolver._bundles, intake_author.bundle_id: intake_author})
            intake_ref = store.admit_lp08_owner_intake_v1(
                submission=ResearchSubmissionV1("LP08::SECONDARY_INTAKE", ResearchSubmissionKindV1.FORMULA,
                    review_ref, "MATH-04", "1.1R1", "Independent intake cites the original spread reconstruction"),
                candidate=research_candidate, reader_principal="commander_agent", reader_bundle_ref=producers[1].bundle_id,
                context_ref=context.context_id, expires_at=at + timedelta(seconds=_LP08_COLD_ACCEPTANCE_CAPTURE_SECONDS),
                owner_context=contexts.owner,
                author_bundle_ref=intake_author.bundle_id,
            )
            reservation_ref = _lp08_ref_v1("WORKFLOW_RESERVATION", decision_ref)
            with store._database_v1(read_only=True) as adapter:
                original_reservation = store._read_v1(adapter, "WORKFLOW_RESERVATION", reservation_ref)
            def admit_supplement(ref):
                expires = base_clock() + reservation_lifetime_seconds * 1_000_000_000
                assert expires > original_reservation[0].expires_utc_ns
                return store.admit_research_intent_v1(
                    publication=publication, operation_context=context, proposed_specification=proposal,
                    origin_ref=ref, hypothesis_id="LP08::MEASURE_FULL_SPREAD",
                    expires_utc_ns=expires, owner_context=contexts.owner,
                )

            before_supplement = row_counts()
            with pytest.raises(ComputationControlPlaneError, match="SUPPLEMENTAL_ORIGIN_REQUIRES_ORIGINAL_INTAKE"):
                admit_supplement("LP08::UNVERIFIED_ORIGIN")
            assert row_counts() == before_supplement
            assert admit_supplement(intake_ref) == decision_ref
            supplement_counts = row_counts()
            assert supplement_counts == (before_supplement[0] + 1, before_supplement[1] + 4, before_supplement[2])
            assert admit_supplement(intake_ref) == decision_ref and row_counts() == supplement_counts
            with store._database_v1(read_only=True) as adapter:
                retained_origin, origin_provenance = store._read_v1(
                    adapter, "ORIGIN_OBSERVED", _lp08_ref_v1("ORIGIN_OBSERVED", decision_ref, intake_ref),
                )
                assert origin_provenance["original_evidence_ref"] == intake_ref
                assert origin_provenance["introduced_by_principal"] == intake_author.principal_id
                assert retained_origin.expires_utc_ns <= original_reservation[0].expires_utc_ns
                assert store._read_v1(adapter, "WORKFLOW_RESERVATION", reservation_ref) == original_reservation

            foreign = with_origin_transport("LP08::UNVERIFIED_ORIGIN")
            with pytest.raises(ComputationControlPlaneError, match="ORIGINAL_RECEIPT_ABSENT"):
                plane.submit_candidate_proposal(foreign)
            different_decision = with_origin_transport(intake_ref)
            with pytest.raises(ComputationControlPlaneError, match="ORIGINAL_RECEIPT_ABSENT"):
                plane.submit_candidate_proposal(replace(different_decision, source_candidate_refs=(
                    _lp08_ref_v1("DECISION", "FOREIGN"), *different_decision.source_candidate_refs[1:],
                )))
            assert row_counts() == supplement_counts

            distinct_transport = with_origin_transport(intake_ref)
            assert len({op11.request_id, primary_transport.request_id, distinct_transport.request_id}) == 3
            with pytest.MonkeyPatch.context() as alias_ack:
                commit = _SQLiteReferenceTransactionV1.commit

                def lost_alias_acknowledgement(transaction):
                    commit(transaction)
                    raise PersistenceContractError(ReasonCode.EVIDENCE_COMMIT_AMBIGUOUS, "injected OP11 alias lost acknowledgement")

                alias_ack.setattr(_SQLiteReferenceTransactionV1, "commit", lost_alias_acknowledgement)
                with pytest.raises(PersistenceContractError, match="OP11 alias lost acknowledgement"):
                    plane.submit_candidate_proposal(distinct_transport)
            distinct_counts = row_counts()
            assert distinct_counts == (supplement_counts[0] + 1, supplement_counts[1] + 4, supplement_counts[2])
            distinct_reply = plane.submit_candidate_proposal(distinct_transport)
            assert_original_publication(distinct_reply)
            assert_original_publication(plane.submit_candidate_proposal(distinct_transport))
            assert row_counts() == distinct_counts
            primary_alias_ref = _lp08_ref_v1("ORIGIN_OBSERVED", decision_ref, "OP11_TRANSPORT", origin)
            secondary_alias_ref = _lp08_ref_v1("ORIGIN_OBSERVED", decision_ref, "OP11_TRANSPORT", intake_ref)
            with store._database_v1(read_only=True) as adapter:
                assert store._read_v1(adapter, "WORKFLOW_TERMINAL", review_terminal) == original_proposal
                for alias_ref, rpc, source_ref in (
                    (primary_alias_ref, primary_transport, origin), (secondary_alias_ref, distinct_transport, intake_ref),
                ):
                    alias_receipt, alias_body = store._read_v1(adapter, "ORIGIN_OBSERVED", alias_ref)
                    assert alias_body["terminal_ref"] == review_terminal and alias_body["alias_origin_ref"] == source_ref
                    assert alias_body["request_id"] == rpc.request_id
                    assert alias_receipt.expires_utc_ns <= original_proposal[0].expires_utc_ns

        svc = DashboardReadModelService(lp08_research_store=store, lp08_research_context=contexts.receiver)
        with pytest.raises(ComputationControlPlaneError, match="SVC1_RECEIVER_CONTEXT"):
            svc.receive_research_proposal_v1(delivery, receiver_context=object())
        refuse_changed_parent_at_commit(
            "RECEIVER_ACCEPTANCE", lambda: svc.receive_research_proposal_v1(delivery, receiver_context=contexts.receiver),
        )
        with pytest.MonkeyPatch.context() as failure:
            def fail_commit(_transaction):
                raise PersistenceContractError(ReasonCode.PERSISTENCE_UNAVAILABLE, "LP08 receiver injected commit failure")
            failure.setattr(_SQLiteReferenceTransactionV1, "commit", fail_commit)
            with pytest.raises(PersistenceContractError, match="injected commit failure"):
                svc.receive_research_proposal_v1(delivery, receiver_context=contexts.receiver)
        item_ref = _lp08_ref_v1("RECEIVER_ACCEPTANCE", delivery)
        reader = DashboardReadModelService(lp08_research_store=store, lp08_research_context=contexts.reader)
        with pytest.raises(ComputationControlPlaneError, match="ORIGINAL_RECEIPT_ABSENT"):
            reader.read_research_proposal_v1(item_ref, reader_context=contexts.reader)
        original_commit = _SQLiteReferenceTransactionV1.commit
        with pytest.MonkeyPatch.context() as ambiguous:
            def lost_commit_acknowledgement(transaction):
                original_commit(transaction)
                raise PersistenceContractError(ReasonCode.EVIDENCE_COMMIT_AMBIGUOUS, "injected receiver lost commit acknowledgement")

            ambiguous.setattr(_SQLiteReferenceTransactionV1, "commit", lost_commit_acknowledgement)
            with pytest.raises(PersistenceContractError, match="lost commit acknowledgement"):
                svc.receive_research_proposal_v1(delivery, receiver_context=contexts.receiver)
        accepted = svc.receive_research_proposal_v1(delivery, receiver_context=contexts.receiver)
        assert accepted.item_ref == item_ref and accepted.disposition == "ACCEPTED_RESEARCH_PROPOSAL_ONLY"
        assert svc.receive_research_proposal_v1(delivery, receiver_context=contexts.receiver) == accepted
        other_delivery, = (ref for ref in distinct_reply.receipt_refs if ref.startswith("LP08_RESEARCH::DELIVERY::"))
        assert svc.receive_research_proposal_v1(other_delivery, receiver_context=contexts.receiver) == accepted
        assert result_ref in plane.compute_component(compute_request).receipt_refs
        from tests.stage1_prediction_markets.qku_computation_control_plane.test_policy_state_matrix import (
            _assert_lp08_venue_scan_from_bound_publication,
        )

        _assert_lp08_venue_scan_from_bound_publication(
            publication, context, plane, store, contexts, proposal, producers[1],
            independent_challenge_ref=review_ref, owner_review_ref=review_terminal,
        )
        trust = store.verification_anchor_v1(owner_context=contexts.owner)
        revocation_context = contexts.owner
        with store._database_v1(read_only=True) as adapter:
            assert adapter._connection.execute("SELECT count(*) FROM receipt_records WHERE record_id LIKE ?",
                ("LP08_RESEARCH::RECEIVER_ACCEPTANCE::%",)).fetchone() == (1,)
            assert adapter._connection.execute("SELECT count(*) FROM outbox_intents").fetchone() == (0,)
        store.close_issuer_v1(owner_context=contexts.owner)
        del computed, response, svc, reader, plane, resolver, store, contexts, economics_owner
        current_bundles = {bundle.bundle_id: bundle for bundle in (*producers, reviewer)}
        from src.qtt.stage1_prediction_markets.qku_computation_control_plane.portfolio_economics import _LP06ResearchNoTradeOwnerV1
        from src.qtt.agents.pr169_agent_orch1_resolvers import _open_lp08_market_method_reader_v1

        def open_cold_reader(reader_clock):
            current_owner = AgentCapabilityResolverV1(policy_store(), current_bundles)
            cold_store, cold_context = LP08ResearchStoreV1.open_research_reader_v1(
                trust=trust, capability_owner=current_owner, source_bindings=((decision_ref, publication, context),),
                clock_ns=reader_clock,
            )
            cold_economics = _LP06ResearchNoTradeOwnerV1._open_lp08_kernel_reader_v1(
                cold_store, trust=economic_trust, decision_ref=decision_ref, publication=publication, context=context,
            )
            cold_store.bind_lp08_matched_reader_v1(
                decision_ref, method_binding=_open_lp08_market_method_reader_v1(method_binding),
                economics_owner=cold_economics, economics_receipt_ref=economic_ref,
                venue_owner=type(venue_owner)(venue_owner.read_original_owner(), venue_owner.read_original_owner),
                reader_context=cold_context,
            )
            return cold_store, cold_context, DashboardReadModelService(
                lp08_research_store=cold_store, lp08_research_context=cold_context,
            )

        cold_store, cold_context, reopened = open_cold_reader(base_clock)
        assert reopened.read_research_proposal_v1(item_ref, reader_context=cold_context) == accepted
        with pytest.MonkeyPatch.context() as cold_prior_loss:
            cold_prior_loss.setattr(LP08ResearchStoreV1, "_read_lp08_prior_method_review_v1", altered_prior)
            with pytest.raises(ComputationControlPlaneError, match="original matched ancestry is unavailable"):
                reopened.read_research_proposal_v1(item_ref, reader_context=cold_context)
        assert reopened.read_research_proposal_v1(item_ref, reader_context=cold_context) == accepted
        active_elapsed = local_duration_now_ns() - active_started
        with cold_store._database_v1(read_only=True) as reader:
            review_record, _ = cold_store._read_v1(reader, "INDEPENDENT_CHALLENGE", review_ref)
            submission_record, _ = cold_store._read_v1(reader, "WORKFLOW_TERMINAL", review_terminal)
        assert result["valuation_cutoff"] <= result["precompute_timing"]["gate_evaluated_ns"] < native_result.observed_utc_ns
        assert native_result.observed_utc_ns < review_record.observed_utc_ns < submission_record.observed_utc_ns
        assert submission_record.observed_utc_ns < accepted.accepted_observed_utc_ns < accepted.expires_utc_ns
        witness = {
            "source_ref": subject.publication_record_ref, "ancestry": result["matched_ancestry"],
            "ordered_operand_receipts": [(row[0], row[2], row[3], row[4]) for row in result["ordered_values"]],
            "valuation_cutoff_ns": result["valuation_cutoff"], "precompute": result["precompute_timing"],
            "op05_observed_ns": native_result.observed_utc_ns, "op05_ref": native_result.record_id,
            "review_observed_ns": review_record.observed_utc_ns, "review_ref": review_ref,
            "op11_observed_ns": submission_record.observed_utc_ns, "op11_ref": review_terminal,
            "svc_observed_ns": accepted.accepted_observed_utc_ns, "svc_item_ref": item_ref,
            "exclusive_expires_ns": accepted.expires_utc_ns, "in_source_elapsed_ns": active_elapsed,
            "transport_reconciliation": {
                "original_request_ref": op11.request_id, "same_origin_request_uuid": primary_transport.request_id,
                "distinct_origin_request_uuid": distinct_transport.request_id, "distinct_verified_origin_ref": intake_ref,
                "alias_refs": [primary_alias_ref, secondary_alias_ref],
                "unchanged_policy_sha256": original_proposal[1]["policy_original"]["sha256"],
            },
        }
        child = subprocess.run([sys.executable, "-B", "-c", """
import json, sys
from src.qtt.service.pr169_svc1_resolvers import DashboardReadModelService
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import ComputationControlPlaneError
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.persistence import LP08ResearchReadTrustV1, LP08ResearchStoreV1
from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_e import make_resolver
given = json.load(sys.stdin)
trust = given["trust"]
for name in ("native_identity", "verification_roster"):
    trust[name] = tuple(tuple(parts) for parts in trust[name])
store, context = LP08ResearchStoreV1.open_research_reader_v1(
    trust=LP08ResearchReadTrustV1(**trust), capability_owner=make_resolver(),
    source_bindings=(), clock_ns=lambda: given["current_ns"],
)
service = DashboardReadModelService(lp08_research_store=store, lp08_research_context=context)
try:
    service.read_research_proposal_v1(given["item_ref"], reader_context=context)
except ComputationControlPlaneError as denied:
    assert "ORIGINAL_SOURCE_LEASE_UNAVAILABLE" in str(denied), str(denied)
    print("LP08_DISCONNECTED_SOURCE_OWNER_DENIED")
else:
    raise AssertionError("foreign process inherited source custody")
"""], input=json.dumps(dict(trust=asdict(trust), item_ref=item_ref,
            current_ns=accepted.accepted_observed_utc_ns + 1)), capture_output=True, text=True,
            check=False, cwd=repo_root(), timeout=30)
        assert child.returncode == 0 and child.stdout.strip() == "LP08_DISCONNECTED_SOURCE_OWNER_DENIED", child.stderr
        expiry_clock = [None]
        _, expiry_context, expiry_reader = open_cold_reader(lambda: base_clock() if expiry_clock[0] is None else expiry_clock[0])
        assert accepted.expires_utc_ns <= original_reservation[0].expires_utc_ns < trust.expires_utc_ns
        expiry_clock[0] = accepted.expires_utc_ns
        with pytest.raises(ComputationControlPlaneError, match="AUTHORITY_CLOCK_EXPIRED"):
            expiry_reader.read_research_proposal_v1(item_ref, reader_context=expiry_context)
        assert reopened.read_research_proposal_v1(item_ref, reader_context=cold_context) == accepted
        original_economic_authority._revoke_v1("LP06::LOCAL_TEST::RISK_OWNER", owner_context=revocation_context)
        with pytest.raises(ComputationControlPlaneError, match="original matched ancestry is unavailable"):
            reopened.read_research_proposal_v1(item_ref, reader_context=cold_context)
        print("LP08_MATCHED_OWNER_WITNESS " + json.dumps(witness, sort_keys=True))
        observed.append(item_ref)

    with pytest.MonkeyPatch.context() as temporary_root:
        temporary_root.setattr(tempfile, "tempdir", str(tmp_path))
        if missing_gate_only:
            _assert_lp02_kalshi_native_translation(research_case=run)
        else:
            # LP03 prepares the method before LP08 starts its 60-second enrollment.
            _exercise_lp08_contemporary_kalshi_source(run, cold_acceptance=True)
    assert len(observed) == 1


def test_all_parameter_rows_retain_no_orphan_and_orthogonal_route_fields() -> None:
    rows = policy_store().snapshot.parameter_scope_rows

    assert tuple(rows) == tuple(
        sorted(rows, key=lambda value: int(value.rsplit("::", 1)[1]))
    )
    for parameter_id, row in rows.items():
        assert row.parameter_id == parameter_id
        assert row.upstream_source_universe_ref
        assert row.mapped_compatibility_refs
        assert row.unmapped_compatibility_refs
        assert row.current_principal_refs_or_exact_gap
        assert "ComputationParameterPolicyV1::" in row.value_policy_ref
        assert row.st12e_binding_state
        assert row.st12e_capability_binding_ref_or_explicit_absence
        assert row.st12e_certified_source_universe_ref_or_explicit_absence
        assert row.st12e_current_principal_refs_or_explicit_absence
        assert row.downstream_consumer_refs
        assert row.lifecycle_state
        assert row.timing_state
        assert row.validator_ref
        assert row.terminal_route
        assert row.semantic_owner
        assert row.implementation_owner
        assert row.producer_ref
        assert row.upstream_artifact_refs
        assert row.upstream_row_or_value_refs
        assert row.current_principal_duty_policy_refs
        assert row.activation_state == "NO_EFFECT_CONTRACT_ONLY"


def test_owner_actions_and_outside_e_parameters_remain_request_only() -> None:
    action_ids = policy_store().snapshot.owner_action_ids

    for action_id in action_ids:
        definition = ACTION_DEFINITIONS[action_id]
        semantics = str(definition["semantics"]).casefold()
        assert definition["confirmation_class"] in {
            "OWNER_REVIEW_REQUIRED",
            "CRITICAL_CONFIRMATION",
        }
        assert "request" in semantics or "route" in semantics
        assert not any(
            phrase in semantics
            for phrase in (
                "submits an order",
                "activates live",
                "accepts source truth",
            )
        )

    outside_parameter_id = next(
        parameter_id
        for parameter_id, row in policy_store().snapshot.parameter_scope_rows.items()
        if row.st12e_binding_state == ST12E_BINDING_OUTSIDE_SCOPE
    )
    decision = resolve_decision(
        make_resolver(), requested_parameter_ids=(outside_parameter_id,)
    )
    assert ReasonCode.PARAMETER_SCOPE_MISMATCH in decision.reason_codes
    assert not decision.eligible
