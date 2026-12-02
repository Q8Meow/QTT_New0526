from ._helpers import read_jsonl


def test_context_formula_pools_have_required_role_and_readiness_surfaces() -> None:
    rows = read_jsonl("ctx_pools.jsonl")
    assert rows
    for row in rows:
        assert float(row["role_coverage_score"]) >= 0.8
        assert row["missing_required_roles"] == []
        assert row["rp5d_readiness_refs"]
        assert row["vs1_evidence_refs"]

    _assert_native_bounded_recipe()


def _assert_native_bounded_recipe() -> None:
    from dataclasses import replace
    from datetime import timedelta

    from src.qtt.stage1_prediction_markets.pr168_rp5e_stack_generator.stack_generator import (
        ResearchRecipeCandidateV1,
        _select_research_recipe_v1,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.bindings import (
        FORMULA_INPUT_AUTHORITY_BY_MATH_ID,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.input_resolver import (
        CanonicalOwnerPacketRegistryV1,
        OwnerValuePacketV1,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.parameter_policy import (
        MarketAlphaStageProfileV1,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.point_in_time import PointInTimeClocksV1
    from tests.stage1_prediction_markets.qku_computation_control_plane.tranche_b.test_service_operations import _context

    context = _context(component_ids=("MATH-03", "MATH-04"))
    clocks = PointInTimeClocksV1(
        observed_time=context.observed_at, effective_time=context.observed_at, available_time=context.observed_at,
        received_time=context.observed_at, processed_time=context.observed_at, as_of_time=context.as_of,
    )
    values = dict(
        best_bid="0.495", best_ask="0.510", same_instrument_snapshot=True,
        snapshot_state="CURRENT_CONTIGUOUS_BOOK", payout="1",
    )
    packets = tuple(
        OwnerValuePacketV1(
            packet_id=f"CASE::{binding.binding_id}", owner_id=binding.accepted_upstream_owner_id,
            packet_type=binding.accepted_packet_or_snapshot_type, schema_id=binding.schema_id,
            schema_version=binding.schema_version, context_id=context.context_id, scope=context.scope,
            source_epoch_id=context.source_epoch_id, input_version=context.input_version,
            clocks=clocks, ttl=timedelta(seconds=45), values={binding.exact_field_path: values[binding.input_name]},
            authorized_binding_ids=(binding.binding_id,), producer_receipt_id=f"CASE::RCP::{binding.binding_id}",
            producer_receipt_type=binding.producer_receipt_type,
            source_state_and_claim_lineage=binding.source_state_and_claim_lineage,
            provider_sequence=1, revision=1,
        )
        for identity in ("MATH-03", "MATH-04")
        for binding in FORMULA_INPUT_AUTHORITY_BY_MATH_ID[identity]
    )
    registry = CanonicalOwnerPacketRegistryV1(packets)
    stage = MarketAlphaStageProfileV1(
        "Stage1::Recipe::Conformance", 1, "STAGE_1_PREDICTION_MARKETS", ("KALSHI_US_DCM_DIRECT",),
        ("owner_directed",), 1, 6, context.observed_at, context.as_of + timedelta(seconds=45),
        1_000_000_000, "prediction_market",
    )
    lock = "LOCK::MARKET::1"
    midpoint = ResearchRecipeCandidateV1("MATH-03", "1.1R1", "Market", lock, "Original::A")
    spread = ResearchRecipeCandidateV1("MATH-04", "1.1R1", "Market", lock, "Original::B")
    considered = (
        spread, midpoint, replace(spread, origin_ref="Original::C"),
        replace(spread, implementation_version="1.1r1"),
        replace(spread, input_lock_ref="Other::Lock"),
        replace(spread, math_id="MATH-unregistered"),
    )

    def select(candidates, first, second, profile=stage):
        return _select_research_recipe_v1(
            candidates, profile=profile, context=context, input_lock_ref=lock, owner_registry=registry,
            policy_priorities=((midpoint.component_key, first), (spread.component_key, second)),
        )

    result = select(considered, 1, 2)
    assert result == select(tuple(reversed(considered)), 1, 2)
    assert result.selected == (spread.component_key,)
    assert result.considered == 6 and result.pruned == (midpoint.component_key,)
    assert result.retained_origins == ((spread.component_key, ("Original::B", "Original::C")),)
    assert len(result.rejected) == 3
    assert select(tuple(reversed(considered)), 2, 2).selected == (midpoint.component_key,)
    assert not select(considered, 1, 2, replace(stage, max_recipe_slots=0)).selected
