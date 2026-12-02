"""Compact manifest, lineage, identity, and capability-reference matrix."""

from __future__ import annotations

from collections import Counter
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import re

import pytest

from src.qtt.stage1_prediction_markets.qku_computation_control_plane import agent_policy as ap2

from src.qtt.stage1_prediction_markets.qku_computation_control_plane.agent_policy import (
    ACTIVATION_STATE,
    IDENTITY_MAPPING_UNMAPPED,
    NO_TRADE_REOPTIMIZATION_VARIABLE_IDS,
    ST12E_BINDING_EXACT,
    ST12E_BINDING_OUTSIDE_SCOPE,
    UPSTREAM_IDENTITY_CROSSWALK_REQUIRED,
    UPSTREAM_IDENTITY_FULLY_MAPPED,
    AgentIdentityMappingTypeV1,
    build_st12e_certified_source_universe_registry,
    build_upstream_source_universe_registry,
    canonical_master_parameter_rows,
    stable_source_universe_ref,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import (
    AuthorityDeniedError,
    ReasonCode,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.implementation_registry import (
    IMPLEMENTATION_REGISTRY,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.parameter_policy import (
    ST12E_PARAMETER_CAPABILITY_BINDINGS,
    ST12E_PARAMETER_POLICIES,
    ST12E_PARAMETER_POLICY_SPECS,
    get_parameter_policy,
    resolve_st12e_value_policy_refs,
    resolve_st12e_value_policies,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.validation import (
    ST12E_CERTIFIED_COMMANDS,
    ST12E_CLOSURE_ROWS,
    ST12E_REPOSITORY_DISPOSITIONS,
    ST12E_REUSED_MATH_PACK,
    ST12E_SEMANTIC_TEST_ROWS,
)

from . import make_resolver, policy_store, repo_root, resolve_decision


ARTIFACT_DIR = (
    repo_root()
    / "docs/master_plan/generated/qku_control_plane/agent_capability"
)


def _jsonl(name: str) -> tuple[dict[str, object], ...]:
    return tuple(
        json.loads(line)
        for line in (ARTIFACT_DIR / name)
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    )


def _manifest() -> dict[str, object]:
    return json.loads(
        (ARTIFACT_DIR / "manifest.json").read_text(encoding="utf-8")
    )


def test_manifest_owns_exact_semantic_and_identity_denominators() -> None:
    manifest = _manifest()
    policy_rows = _jsonl("policy.jsonl")
    scope_rows = _jsonl("parameter_scope.jsonl")
    row_counts = Counter(str(row["row_type"]) for row in policy_rows)
    counts = manifest["counts"]

    assert counts == {
        "closure_controls": 23,
        "repository_dispositions": 9,
        "parameter_bindings": 87,
        "math_specifications": 3,
        "independent_oracle_specifications": 3,
        "golden_vectors_and_invariants": 3,
        "semantic_test_rows": 26,
        "validation_commands": 6,
        "parameter_source_universe": 3810,
    }
    assert row_counts == {
        "CONTROL": 23,
        "IDENTITY_COMPATIBILITY": 25,
        "PARAMETER_CAPABILITY_BINDING": 87,
    }
    assert len(scope_rows) == manifest["parameter_scope_row_count"] == 3810
    assert manifest["source_identity_row_count"] == 25
    assert manifest["exact_mapping_count"] == 12
    assert manifest["unmapped_mapping_count"] == 13
    assert manifest["exact_upstream_source_universe_count"] == 67
    assert manifest["fully_mapped_upstream_row_count"] == 1721
    assert manifest["crosswalk_required_upstream_row_count"] == 2089
    assert manifest["exact_st12e_binding_count"] == 87
    assert manifest["outside_st12e_binding_scope_count"] == 3723
    assert manifest["st12e_rows_with_upstream_crosswalk_gap"] == 34
    assert manifest["st12e_rows_with_fully_mapped_upstream_lineage"] == 53
    assert manifest["quota_reassignment_count"] == 0
    assert manifest["nearest_universe_assignment_count"] == 0
    assert manifest["source_set_rewrite_count"] == 0
    assert manifest["appendix_e_policy_spec_count"] == 87
    assert manifest["parameter_identity_resolution_count"] == 87
    assert manifest["canonical_typed_policy_resolution_count"] == 87
    assert manifest["unresolved_typed_policy_count"] == 0
    assert manifest["conflicting_typed_policy_count"] == 0
    assert manifest["canonical_parameter_value_owner_count"] == 1
    assert manifest["value_policy_ref_resolution_count"] == 87
    assert manifest["duplicated_value_body_count"] == 0
    assert manifest["capability_binding_value_body_count"] == 0
    assert manifest["generated_policy_value_body_count"] == 0
    assert manifest["implicit_admission_bypass_count"] == 0
    assert manifest["production_default_admission_profile_count"] == 0
    assert manifest["opaque_semantic_payload_count"] == 0
    assert "parameter_scope_distribution_is_aggregate_only" not in manifest
    assert manifest["runtime_effect_authorized"] is False
    assert manifest["activation_state"] == ACTIVATION_STATE
    assert not any(manifest["no_effect_authority_flags"].values())
    assert tuple(manifest["no_trade_reoptimization_variable_ids"]) == (
        NO_TRADE_REOPTIMIZATION_VARIABLE_IDS
    )


    # Use the incumbent admission owner, and reconstruct the conformance vector
    # from the fixed input values here instead of reading the agent's outputs.
    base = resolve_decision(make_resolver(operation_id="submit_candidate_proposal"), operation_id="submit_candidate_proposal")
    assert base.eligible
    evaluated_at = datetime(2026, 12, 2, 19, tzinfo=timezone.utc)
    expires = evaluated_at + timedelta(seconds=10)
    ctx = ap2.AgentPolicyContextV2(
        "CTX::ST12E::TEST", "AP2::LOCK::CaseSensitive",
        ("GEMINI_TITAN_DIRECT", "POLYMARKET_US_RETAIL_DIRECT", "KALSHI_US_DCM_DIRECT"),
        "prediction_market", "KALSHI_US_DCM_DIRECT", "CANDIDATE::test", "ABSENT_NOT_AUTHORIZED",
        "AP2-OPPROFILE-11", ap2.POLICY_VERSION, "AP2::REGISTRY", ("MATH-04::1.1R1",),
        ("SOURCE-EPOCH::1",), ("PIT::1",), "LP08::SOFTWARE_CONFORMANCE::STAGE1_OWNER_THESIS::1",
        evaluated_at, expires, 7, ap2.NO_EFFECT_PROFILE_REF,
    )
    budget = ap2.build_lp08_agent_budget_consumption_v1(
        context=ctx, receipt_ref="BUDGET::settled", reserved_units=0, consumed_units=2,
        duration_consumed_ns=1, remaining_ns=999_999_999, observed_at_utc=evaluated_at,
    )
    peer = ap2.AgentPolicyPeerEvidenceV2(
        "NUMERICAL_RECONSTRUCTION", ctx.input_lock_id, base.principal_id, "SOURCE-DUTY",
        "PRODUCER-RUN", "MATH-VERSION", "PUBLICATION::same", "IndependentAgent",
        "REVIEW-DUTY", "REVIEWER-RUN", "ORDINAL-ORACLE", "PUBLICATION::same", "SIGNED::review",
        evaluated_at, expires,
    )
    view = ap2.AgentPolicyEvidenceViewV2(
        independent_peer=peer, require_independent_review=True,
        budget=budget, quantum_requested=True, owner_view_available=False,
        record_integrity_ref="SIGNED::review", accepted_owner_receipt_refs=("SIGNED::review",),
    )
    compose = ap2._compose_agent_policy_evaluation_v1
    outcome = compose(base, context=ctx, evidence=view, current_owner_state=lambda: (evaluated_at, 7))
    assert outcome.record_eligible
    roots = (outcome.task_dag, outcome.fusion, outcome.disagreements, outcome.budgets, outcome.capability_receipt)
    assert tuple(type(root).__name__ for root in roots) == (
        "LaunchAgentTaskDAGV1", "DecisionFusionPolicyBindingV1", "TypedDisagreementRegistryV1",
        "AgentBudgetAndTerminationPolicyV1", "AgentCapabilityReceiptV1",
    ) == outcome.public_root_names
    assert len(set(outcome.root_refs)) == 5
    assert all(root.context is ctx and root.policy_revocation_epoch == 7 for root in roots)
    assert all(root.runtime_effect_authorized is False for root in roots)
    assert outcome.capability_receipt.base_decision is base
    assert outcome.task_dag.topological_order == tuple(f"AP2-T{index:02}" for index in range(1, 12))
    assert len(outcome.task_dag.edges) == 21
    assert len(outcome.fusion.gate_results) == 12
    assert outcome.fusion.optional_lane_disposition == "CLASSICAL_ONLY"
    assert outcome.capability_receipt.owner_view_disposition == "UNAVAILABLE"
    assert outcome.fusion.economic_decision_receipt_ref_or_explicit_absence == "ABSENT_NOT_AUTHORIZED"
    assert set(outcome.fusion.required_restrictive_controls) == {
        "KEEP_RESERVATIONS", "KEEP_OBLIGATIONS", "NO_NEW_EXPOSURE", "SUBMIT_DISABLED",
    }
    assert dict(outcome.capability_receipt.budget_receipt.consumed_units)["local_compute_units"] == 2
    with pytest.raises(FrozenInstanceError):
        outcome.task_dag.dag_id = "mutable"
    bad_edges = (*outcome.task_dag.edges, ap2.LaunchAgentTaskEdgeV2(
        "AP2-E99", "AP2-T11", "AP2-T01", ap2.AgentPolicyEdgeKindV2.REQUIRED_PASS_BARRIER, "TEST::cycle",
    ))
    with pytest.raises(AuthorityDeniedError) as cycle:
        ap2._compile_launch_agent_task_dag_v1(ctx, outcome.task_dag.diagnostics, edges=bad_edges)
    assert cycle.value.reason_code is ReasonCode.DEPENDENCY_CLOSURE_FAILED

    scenarios = ((Decimal(".5"), (Decimal(2), Decimal(0))), (Decimal(".5"), (Decimal(-2), Decimal(0))))
    input_evi = ap2.AgentResearchEVIInputV2(
        ("act", "wait"), (Decimal(0), Decimal(0)), scenarios,
        (("data", Decimal(".25")), ("compute", Decimal(0)), ("model", Decimal(0)), ("qpu", Decimal(0)),
         ("delay", Decimal(0)), ("owner_attention", Decimal(0))),
        Decimal(".125"), Decimal(0), 200, "SYNTHETIC::EVI::TEST",
    )
    assert ap2._evaluate_launch_agent_evi_v2(input_evi) == Decimal(".625")
    assert ap2._evaluate_launch_agent_evi_v2(replace(input_evi, uncertainty_reserve=Decimal(".75"))) == 0
    assert ap2._evaluate_launch_agent_evi_v2(replace(input_evi, current_action_values=(Decimal(".125"), Decimal(0)))) is None
    epoch = iter(((evaluated_at, 7), (evaluated_at, 8)))
    with pytest.raises(AuthorityDeniedError) as revoked:
        compose(base, context=ctx, evidence=view, current_owner_state=lambda: next(epoch))
    assert revoked.value.reason_code is ReasonCode.TASK_ENVELOPE_STALE
    with pytest.raises(AuthorityDeniedError) as expired:
        compose(base, context=ctx, evidence=view, current_owner_state=lambda: (expires, 7))
    assert expired.value.reason_code is ReasonCode.TASK_ENVELOPE_STALE

    from src.qtt.memory.pr168_mem1.query_api import ResearchConditionVersionV1
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import market_alpha_intelligence as scout
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.parameter_policy import MarketAlphaStageProfileV1

    request = scout.ResearchScanRequestV1(
        scout.ResearchScanRouteV1.OFFICIAL_EVENT,
        scout.ResearchCandidateKeyV1("STAGE_1_PREDICTION_MARKETS", None, "EVENT", None, "ESTIMAND", "HYPOTHESIS", "V1"),
        ("ORIGINAL::event",), evaluated_at, expires,
        ResearchConditionVersionV1("CONDITION", "SOURCE", "REGIME", "COST", "MODEL"),
    )
    attention = scout.ResearchOwnerAttentionStateV1(
        "OWNER::schedule", base.decision_id, expires, quiet_until=evaluated_at+timedelta(seconds=2),
        next_digest_at=evaluated_at+timedelta(seconds=4), primary_channel="PRIMARY", fallback_channel="FALLBACK",
        fallback_available=True,
    )
    state = scout.ResearchLifecycleOwnerStateV1(
        ctx.parameter_policy_ref, 7, request.candidate.candidate_ref, (base.decision_id, peer.receipt_ref),
        scout.ResearchDepthV1.FAST_SCREEN, evaluated_at, expires, attention=attention,
    )
    assert scout.ResearchLifecycleOwnerStateV1.from_portable_v1(state.to_portable_v1()) == state
    stage = MarketAlphaStageProfileV1(
        ctx.parameter_policy_ref, 7, request.candidate.stage_id, ("KALSHI_US_DCM_DIRECT",),
        ("official_event",), 1, 2, evaluated_at, expires, 1_000_000_000, ctx.market_scope_ref,
        owner_attention_policy_ref=attention.policy_ref,
    )
    partially_used = ap2.build_lp08_agent_budget_consumption_v1(
        context=ctx, receipt_ref="BUDGET::pending", reserved_units=0, consumed_units=1,
        duration_consumed_ns=1, remaining_ns=999_999_999, observed_at_utc=evaluated_at,
    )
    ready = replace(view, evi_input=input_evi, budget=partially_used)
    continuing, _ = ap2._evaluate_launch_agent_budget_v1(ctx, ready, evaluated_at)
    assert continuing.research_disposition is ap2.AgentPolicyResearchDispositionV2.CONTINUE_OWNER_RESEARCH_REQUEST
    for unavailable_budget in (budget, ap2.build_lp08_agent_budget_consumption_v1(
        context=ctx, receipt_ref="BUDGET::held", reserved_units=2, consumed_units=0,
        duration_consumed_ns=1, remaining_ns=999_999_999, observed_at_utc=evaluated_at,
    )):
        stopped, _ = ap2._evaluate_launch_agent_budget_v1(ctx, replace(ready, budget=unavailable_budget), evaluated_at)
        assert stopped.research_disposition is ap2.AgentPolicyResearchDispositionV2.STOP_RESEARCH
        assert ReasonCode.BUDGET_EXCEEDED.value in stopped.diagnostics.ordered_reason_codes
    check = scout._precheck_scan_depth_v1
    assert check(request, now=evaluated_at, profile=stage, evidence=ready, owner_state=state) == (
        scout.ResearchDepthV1.STANDARD_RESEARCH, (),
    )
    threshold = replace(ready, evi_input=replace(input_evi, uncertainty_reserve=Decimal(".75")))
    assert check(request, now=evaluated_at, profile=stage, evidence=threshold, owner_state=state) == (
        scout.ResearchDepthV1.FAST_SCREEN, ("RESEARCH_NONPOSITIVE_EVI",),
    )
    assert check(request, now=evaluated_at, profile=stage, evidence=replace(ready, budget=budget), owner_state=state)[0] is (
        scout.ResearchDepthV1.FAST_SCREEN
    )
    assert check(request, now=expires, profile=stage, evidence=ready, owner_state=state)[1] == (
        ReasonCode.DEADLINE_EXCEEDED.value,
    )
    challenged = replace(state, depth=scout.ResearchDepthV1.STANDARD_RESEARCH, independent_challenge_ref=peer.receipt_ref)
    assert check(request, now=evaluated_at, profile=stage, evidence=ready, owner_state=challenged)[0] is (
        scout.ResearchDepthV1.DEEP_CHALLENGE
    )
    proposed = replace(challenged, depth=scout.ResearchDepthV1.DEEP_CHALLENGE, owner_review_ref=peer.receipt_ref)
    assert check(request, now=evaluated_at, profile=stage, evidence=ready, owner_state=proposed)[0] is (
        scout.ResearchDepthV1.OWNER_PROPOSAL
    )

    attention_route = scout._project_owner_research_attention_v1
    assert attention_route(evaluated_at, expires, stage, proposed, outcome, review_eligible=True)[:2] == (
        scout.ResearchAttentionDispositionV1.QUIET_DEFERRED, "FALLBACK",
    )
    after_quiet = evaluated_at + timedelta(seconds=2)
    assert attention_route(after_quiet, expires, stage, proposed, outcome, review_eligible=True)[:2] == (
        scout.ResearchAttentionDispositionV1.QUEUED_DIGEST, "FALLBACK",
    )
    critical = replace(proposed, attention=replace(attention, critical_control_ref=base.decision_id))
    assert attention_route(evaluated_at, expires, stage, critical, outcome, review_eligible=False)[:2] == (
        scout.ResearchAttentionDispositionV1.CRITICAL_BYPASS, "FALLBACK",
    )
    ack = replace(proposed, attention=replace(attention, acknowledgement_ref=base.decision_id))
    assert attention_route(evaluated_at, expires, stage, ack, outcome, review_eligible=True)[0] is (
        scout.ResearchAttentionDispositionV1.ACKNOWLEDGED
    )
    assert attention_route(expires, expires, stage, proposed, outcome, review_eligible=True)[0] is (
        scout.ResearchAttentionDispositionV1.EXPIRED
    )
    empty = scout._project_scan_lifecycle_v1(
        None, now=evaluated_at, profile=stage, policy=None, reason_codes=(), origins=(), recipe=None,
        prior_disposition=None, previous_memory=None,
    )
    assert empty.state == "NO_OPPORTUNITY" and empty.retention == "CURRENT_CYCLE_ONLY"
    assert scout.ResearchLifecycleProjectionV1.from_portable_v1(empty.to_portable_v1()) == empty


def test_compact_semantic_registry_preserves_23_closures_and_26_cases() -> None:
    closure_ids = tuple(str(row["closure_id"]) for row in ST12E_CLOSURE_ROWS)
    test_ids = tuple(str(row["test_id"]) for row in ST12E_SEMANTIC_TEST_ROWS)
    predicate_groups = {
        str(row["predicate_group"]) for row in ST12E_CLOSURE_ROWS
    }
    physical_paths = {
        str(row["currentized_physical_path"])
        for row in ST12E_SEMANTIC_TEST_ROWS
        if "tranche_e/" in str(row["currentized_physical_path"])
    }

    assert len(closure_ids) == len(set(closure_ids)) == 23
    assert len(test_ids) == len(set(test_ids)) == 26
    assert all(
        row["closure_id"] == f"ST12-CLOSURE::{row['control_id']}"
        and set(row)
        == {
            "closure_id",
            "control_id",
            "domain",
            "control_slug",
            "predicate_group",
            "semantic_owner",
            "validator_owner",
        }
        for row in ST12E_CLOSURE_ROWS
    )
    assert len(predicate_groups) > 1
    assert physical_paths == {
        "tests/stage1_prediction_markets/qku_computation_control_plane/"
        "tranche_e/test_policy_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/"
        "tranche_e/test_integration_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/"
        "tranche_e/test_adversarial_matrix.py",
    }
    assert all(row["st12e_closure_refs"] for row in ST12E_SEMANTIC_TEST_ROWS)


def test_exact_identity_map_covers_25_sources_with_typed_12_13_split() -> None:
    manifest = _manifest()
    identity_map = policy_store().snapshot.identity_map
    exact = {
        source_id
        for source_id, binding in identity_map.bindings.items()
        if binding.mapping_type is not AgentIdentityMappingTypeV1.UNMAPPED
    }
    unmapped = set(identity_map.bindings) - exact

    assert len(identity_map.bindings) == 25
    assert len(exact) == 12
    assert len(unmapped) == 13
    assert sorted(unmapped) == manifest["unmapped_source_agent_ids"]
    assert all(
        binding.terminal_mapping_state == IDENTITY_MAPPING_UNMAPPED
        and not binding.current_principal_refs
        and not binding.current_role_refs
        and not binding.current_duty_refs
        and not binding.current_scope
        and not binding.intersection_scope
        and binding.activation_state == ACTIVATION_STATE
        for source_id, binding in identity_map.bindings.items()
        if source_id in unmapped
    )
    for source_id in unmapped:
        assert identity_map.describe_for_lineage(source_id).source_agent_id == source_id
        with pytest.raises(AuthorityDeniedError) as captured:
            identity_map.require_current_authority_mapping(source_id)
        assert captured.value.reason_code is ReasonCode.SOURCE_AGENT_ID_UNMAPPED


def test_all_3810_upstream_source_sets_and_partial_mappings_are_preserved() -> None:
    manifest = _manifest()
    generated_rows = _jsonl("parameter_scope.jsonl")
    generated_by_id = {
        str(row["parameter_id"]): row for row in generated_rows
    }
    master_text = (
        repo_root() / "docs/master_plan/QTT_MasterPlan_Current.md"
    ).read_text(encoding="utf-8")
    master_rows = canonical_master_parameter_rows(master_text)
    universe_registry, universe_refs = build_upstream_source_universe_registry(
        master_rows
    )
    exact_map = policy_store().snapshot.identity_map

    assert len(master_rows) == len(generated_rows) == 3810
    assert len(universe_registry) == 67
    assert all(
        not re.fullmatch(r"UPSTREAM_SOURCE_UNIVERSE::\d+", ref)
        for ref in universe_registry
    )
    assert manifest["exact_upstream_source_universes"] == {
        ref: {
            "source_agent_ids": list(spec["source_agent_ids"]),
            "parameter_count": spec["parameter_count"],
        }
        for ref, spec in universe_registry.items()
    }
    for parameter_id, symbol, source_ids in master_rows:
        row = generated_by_id[parameter_id]
        assert row["parameter_symbol"] == symbol
        assert row["upstream_source_universe_ref"] == universe_refs[source_ids]
        assert (
            tuple(
                universe_registry[row["upstream_source_universe_ref"]][
                    "source_agent_ids"
                ]
            )
            == source_ids
        )
        expected_unmapped = tuple(
            source_id
            for source_id in source_ids
            if exact_map.describe_for_lineage(source_id).mapping_type
            is AgentIdentityMappingTypeV1.UNMAPPED
        )
        assert row["upstream_identity_mapping_state"] == (
            UPSTREAM_IDENTITY_CROSSWALK_REQUIRED
            if expected_unmapped
            else UPSTREAM_IDENTITY_FULLY_MAPPED
        )

    sample_source_ids = master_rows[0][2]
    sample_ref = universe_refs[sample_source_ids]
    augmented_registry, augmented_refs = build_upstream_source_universe_registry(
        (*master_rows, ("ST10-PARAM::UNRELATED", "unrelated", ("AGENT_RT_02",)))
    )
    assert augmented_refs[sample_source_ids] == sample_ref
    assert sample_ref in augmented_registry

    st12e_registry, st12e_refs = (
        build_st12e_certified_source_universe_registry()
    )
    assert len(st12e_registry) == len(st12e_refs) == 6
    assert all(
        ref
        == stable_source_universe_ref(
            "ST12E_CERTIFIED_SOURCE_UNIVERSE", source_ids
        )
        and not re.fullmatch(
            r"ST12E_CERTIFIED_SOURCE_UNIVERSE::\d+", ref
        )
        for source_ids, ref in st12e_refs.items()
    )


def test_e_binding_state_is_orthogonal_and_value_refs_are_canonical() -> None:
    master_text = (
        repo_root() / "docs/master_plan/QTT_MasterPlan_Current.md"
    ).read_text(encoding="utf-8")
    master_identities = {
        parameter_id: symbol
        for parameter_id, symbol, _ in canonical_master_parameter_rows(
            master_text
        )
    }
    policy_resolution = resolve_st12e_value_policies(master_identities)
    resolved = resolve_st12e_value_policy_refs(master_identities)
    scope = policy_store().snapshot.parameter_scope_rows
    exact_rows = {
        parameter_id: row
        for parameter_id, row in scope.items()
        if row.st12e_binding_state == ST12E_BINDING_EXACT
    }
    outside_rows = tuple(
        row
        for row in scope.values()
        if row.st12e_binding_state == ST12E_BINDING_OUTSIDE_SCOPE
    )
    exact_with_upstream_gap = tuple(
        row
        for row in exact_rows.values()
        if row.upstream_identity_mapping_state
        == UPSTREAM_IDENTITY_CROSSWALK_REQUIRED
    )

    assert set(exact_rows) == set(ST12E_PARAMETER_CAPABILITY_BINDINGS)
    assert len(exact_rows) == len(resolved) == 87
    assert len(ST12E_PARAMETER_POLICY_SPECS) == 87
    assert len(ST12E_PARAMETER_POLICIES) == 87
    assert policy_resolution.parameter_identity_resolution_count == 87
    assert policy_resolution.canonical_typed_policy_resolution_count == 87
    assert policy_resolution.unresolved_typed_policy_count == 0
    assert policy_resolution.conflicting_typed_policy_count == 0
    assert policy_resolution.canonical_parameter_value_owner_count == 1
    assert len(outside_rows) == 3723
    assert len(exact_with_upstream_gap) == 34
    assert all(
        exact_rows[parameter_id].value_policy_ref == binding.value_policy_ref
        and exact_rows[
            parameter_id
        ].st12e_capability_binding_ref_or_explicit_absence
        == binding.capability_policy_ref
        and all(
            policy_store()
            .snapshot.identity_map.require_current_authority_mapping(source_id)
            .intersection_scope
            for source_id in binding.certified_source_agent_ids
        )
        for parameter_id, binding in ST12E_PARAMETER_CAPABILITY_BINDINGS.items()
    )
    resolution_classes = {
        spec.resolution_class for spec in ST12E_PARAMETER_POLICY_SPECS
    }
    resolved_classes = set()
    for spec in ST12E_PARAMETER_POLICY_SPECS:
        policy = get_parameter_policy(spec.parameter_id)
        assert policy is ST12E_PARAMETER_POLICIES[spec.parameter_id]
        assert policy.parameter_id == spec.parameter_id
        assert policy.parameter_symbol == spec.parameter_symbol
        assert policy.appendix_e_value_semantics is spec
        assert policy.effective_day1_seed_value_or_resolution_rule
        assert policy.effective_unit_or_basis
        assert policy.effective_reference_range_or_structural_constraint
        assert policy.precision_and_rounding_policy
        assert policy.effective_fallback_behavior_when_value_unavailable
        assert policy.effective_source_state_refs
        resolved_classes.add(policy.effective_resolution_class)
    assert resolved_classes == resolution_classes


def test_e_policy_rows_are_reference_only_and_payloads_are_readable() -> None:
    policy_rows = tuple(
        row
        for row in _jsonl("policy.jsonl")
        if row["row_type"] == "PARAMETER_CAPABILITY_BINDING"
    )
    forbidden_value_fields = {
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
    validation_source = (
        repo_root()
        / "src/qtt/stage1_prediction_markets/qku_computation_control_plane/"
        "validation.py"
    ).read_text(encoding="utf-8")
    parameter_source = (
        repo_root()
        / "src/qtt/stage1_prediction_markets/qku_computation_control_plane/"
        "parameter_policy.py"
    ).read_text(encoding="utf-8")

    assert len(policy_rows) == 87
    assert all(not forbidden_value_fields.intersection(row) for row in policy_rows)
    assert all(
        set(binding.__dataclass_fields__)
        == {
            "parameter_id",
            "parameter_symbol",
            "certified_source_agent_ids",
            "value_policy_ref",
            "capability_policy_ref",
            "st12e_binding_state",
        }
        for binding in ST12E_PARAMETER_CAPABILITY_BINDINGS.values()
    )
    assert "_ST12E_SEMANTIC_ROWS_B64" not in validation_source
    assert "_ST12E_PARAMETER_CAPABILITY_ROWS_B64" not in parameter_source


def test_reused_math_and_certified_commands_remain_exact_no_effect_refs() -> None:
    manifest = _manifest()

    assert tuple(row[0] for row in ST12E_REUSED_MATH_PACK) == (
        "MATH-01",
        "MATH-13",
        "MATH-15",
    )
    assert tuple(manifest["repository_disposition_ids"]) == (
        ST12E_REPOSITORY_DISPOSITIONS
    )
    assert tuple(manifest["validation_commands"]) == ST12E_CERTIFIED_COMMANDS
    for math_id, oracle_id, vector_id, comparison_policy in ST12E_REUSED_MATH_PACK:
        assert IMPLEMENTATION_REGISTRY[math_id].contract.math_spec_id == math_id
        assert oracle_id == f"ORACLE::{math_id}"
        assert vector_id == f"GOLDEN::{math_id}"
        assert comparison_policy
