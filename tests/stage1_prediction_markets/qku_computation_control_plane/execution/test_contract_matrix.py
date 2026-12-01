"""Centralized 9-row Tranche-C no-write execution contract matrix."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext, ROUND_DOWN
from fractions import Fraction
from itertools import product

import pytest

from src.qtt.stage1_prediction_markets.qku_computation_control_plane.accounting import CostEmbeddingV1, TCADecompositionV1
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import (
    ComputationControlPlaneError,
    ReasonCode,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.execution_science import (
    ExecutionCapacityPointV1,
    ExecutionCapacityReasonV1,
    ExecutionDepthSnapshotV1,
    ExecutionFillEpisodeV1,
    ExecutionFillEventV1,
    ExecutionImpactCellV1,
    ExecutionImpactObservationV1,
    ExecutionImpactScopeV1,
    ExecutionMarkoutBenchmarkV1,
    advance_execution_queue_interval_v1,
    evaluate_execution_capacity_v1,
    fit_execution_fill_quantities_v1,
    fit_execution_impact_mean_v1,
    fit_monotone_impact_surface_v1,
    project_execution_markout_v1,
    project_execution_shortfall_v1,
    read_execution_impact_quantiles_v1,
    replay_execution_fill_counts_v1,
    walk_execution_depth_v1,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.idempotency import (
    DuplicateEventDispositionV1,
    IdempotencyClaimReceiptV1,
    IdempotencyClaimStateV1,
    IdempotencyOutcomeV1,
    canonical_request_json_v1,
    decide_duplicate_event_v1,
    decide_existing_claim_v1,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.lifecycle import (
    ClockEvidenceV1,
    ClockFreshnessPolicyV1,
    EconomicIdentitySetV1,
    ExecutionCustodyReceiptV1,
    FillAccumulatorV1,
    GateDispositionV1,
    ORDER_INTENT_STATE_MACHINE_V1,
    OrderIntentRecordV1,
    PREFLIGHT_GATE_CLASSES,
    PreflightTerminalOutcomeV1,
    PretradeGateBundleV1,
    PretradeGateResultV1,
    RateLimitDispositionV1,
    RateLimitBudgetV1,
    StateTransitionReceiptV1,
    TransitionDispositionV1,
    validate_clock_freshness_v1,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.outbox import (
    OutboxDispatchStateV1,
    OutboxIntentRecordV1,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.service import (
    QKUComputationControlPlaneV1,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.validation import (
    ST12C_CONTROL_COVERAGE_MATRIX,
    ST12C_NO_EFFECT_FLAGS,
    ST12C_REFERENCE_ADAPTER_MATRIX,
    ST12C_REQUIRED_ASSERTION_CLASSES,
    validate_domain,
)


NOW = datetime(2026, 1, 1, tzinfo=UTC)
EXECUTION_CASES = tuple(row for row in ST12C_CONTROL_COVERAGE_MATRIX if row.domain == "execution")


def _gates(*, failed: str | None = None) -> tuple[PretradeGateResultV1, ...]:
    return tuple(
        PretradeGateResultV1(
            gate_class=gate,
            disposition=GateDispositionV1.FAIL if gate == failed else GateDispositionV1.PASS,
            evidence_ref=f"evidence::{gate}",
            reason_code="FAILED" if gate == failed else "PASS",
        )
        for gate in PREFLIGHT_GATE_CLASSES
    )


def _order_intent(*, state: str = "CONTRACT_ONLY", no_order: bool = True) -> OrderIntentRecordV1:
    return OrderIntentRecordV1(
        "intent", "candidate", "snapshot", ("component-v1",), "venue", "market", "contract",
        "BUY_YES", "10", "0.50", "LIMIT", "GTC", NOW + timedelta(minutes=1),
        "owner-envelope", "NO_TRADE", ("risk", "cash", "source"), state, no_order,
    )




def _check_execution_fill_model() -> None:
    # Synthetic Kalshi BUY YES, resting limit, GTC/post-only, 10 contracts.
    # The selected horizon ladder is ES-PARAM-008. These are order episodes,
    # not independent order messages or empirical model-admission evidence.
    second = 10**9
    horizons_ns = tuple(value * second for value in (1, 2, 5, 10, 30, 60, 120, 300))
    partial = ExecutionFillEpisodeV1(
        "synthetic-partial", "component-a", 2 * second,
        (ExecutionFillEventV1(second, 5, False), ExecutionFillEventV1(2 * second, 5, True)),
    )
    censor = ExecutionFillEpisodeV1("synthetic-censor", "component-b", second, ())
    full = ExecutionFillEpisodeV1(
        "synthetic-full", "component-c", 2 * second, (ExecutionFillEventV1(2 * second, 10, True),),
    )
    context = dict(support_quantum=Decimal("1"), support_quanta=(0, 5, 10),
                   horizons_ns=horizons_ns, maximum_work=10_000)
    episodes = (partial, censor, full)
    fit = fit_execution_fill_quantities_v1(episodes=episodes, **context)
    assert fit.no_order_authority
    first, *later = fit.horizons
    # Three orders are still at risk for the event tied with one censor.
    assert fit.risk_rows[0].at_risk == (((0, False), 3),)
    assert fit.risk_rows[0].transitions == (((0, False), (5, False), 1),)
    assert fit.risk_rows[0].censored == (((0, False), 1),)
    assert fit.risk_rows[1].at_risk == (((0, False), 1), ((5, False), 1))
    assert first.quantity_pmf == ((0, Fraction(2, 3)), (5, Fraction(1, 3)), (10, Fraction(0)))
    assert (first.any_fill, first.complete_fill, first.expected_quantity) == (
        Fraction(1, 3), Fraction(0), Fraction(5, 3),
    )
    # At time 2 only one subject remains observed in each working state.
    # Both transition to terminal and the censored subject never becomes a nonfill.
    for output in later:
        assert output.quantity_pmf == ((0, Fraction(0)), (5, Fraction(1, 3)), (10, Fraction(2, 3)))
        assert (output.any_fill, output.complete_fill, output.expected_quantity) == (
            Fraction(1), Fraction(2, 3), Fraction(25, 3),
        )
        assert dict(output.state_masses)[(5, True)] == Fraction(1, 3)
    assert fit == fit_execution_fill_quantities_v1(episodes=tuple(reversed(episodes)), **context)
    assert replay_execution_fill_counts_v1(risk_rows=fit.risk_rows, **context) == fit.horizons

    bad_row = replace(fit.risk_rows[0], transitions=(((0, False), (5, False), 4),))
    with pytest.raises(ComputationControlPlaneError, match="pre-event risk set"):
        replay_execution_fill_counts_v1(risk_rows=(bad_row, *fit.risk_rows[1:]), **context)
    missed_censor = replace(fit.risk_rows[0], censored=())
    with pytest.raises(ComputationControlPlaneError, match="saved risk sets do not reconcile"):
        replay_execution_fill_counts_v1(risk_rows=(missed_censor, *fit.risk_rows[1:]), **context)
    all_terminal = fit_execution_fill_quantities_v1(episodes=(partial, full), **context)
    assert not all_terminal.risk_rows[-1].at_risk
    assert all_terminal.horizons[-1].quantity_pmf == (
        (0, Fraction(0)), (5, Fraction(1, 2)), (10, Fraction(1, 2)),
    )
    through_censor = fit_execution_fill_quantities_v1(
        episodes=(censor,), **(context | {"horizons_ns": (second,)}),
    )
    assert through_censor.horizons[0].any_fill == 0
    with pytest.raises(ComputationControlPlaneError) as unsupported:
        fit_execution_fill_quantities_v1(episodes=(censor,), **context)
    assert unsupported.value.reason_code is ReasonCode.EVIDENCE_INPUT_UNAVAILABLE
    with pytest.raises(ComputationControlPlaneError) as budget_exceeded:
        fit_execution_fill_quantities_v1(episodes=episodes, **(context | {"maximum_work": 12}))
    assert budget_exceeded.value.reason_code is ReasonCode.BUDGET_EXCEEDED

    for bad_event in (
        ExecutionFillEventV1(True, 5, False),
        ExecutionFillEventV1(second, True, False),
        ExecutionFillEventV1(second, 5, 1),
        ExecutionFillEventV1(second, 10, False),
        ExecutionFillEventV1(second, 0, False),
        ExecutionFillEventV1(3 * second, 5, True),
    ):
        with pytest.raises(ComputationControlPlaneError):
            fit_execution_fill_quantities_v1(episodes=(replace(partial, events=(bad_event,)),), **context)
    for bad_events in (
        (partial.events[0], replace(partial.events[1], time_ns=second)),
        (replace(partial.events[0], terminal=True), partial.events[1]),
    ):
        with pytest.raises(ComputationControlPlaneError):
            fit_execution_fill_quantities_v1(episodes=(replace(partial, events=bad_events),), **context)
    for bad_context in (
        {"horizons_ns": ()}, {"horizons_ns": (-1,)}, {"horizons_ns": (True,)},
        {"horizons_ns": (second, second)}, {"horizons_ns": tuple(reversed(horizons_ns))},
        {"support_quantum": 1.0}, {"support_quanta": (0, 5, 5, 10)},
    ):
        with pytest.raises(ComputationControlPlaneError) as malformed:
            fit_execution_fill_quantities_v1(episodes=episodes, **(context | bad_context))
        assert malformed.value.reason_code is ReasonCode.INVALID_CONTRACT




def _check_execution_queue_depth_and_costs() -> None:
    assert advance_execution_queue_interval_v1(
        100, 100, proved_ahead_removed_quanta=30, unattributed_canceled_quanta=0,
    ) == (70, 70)
    assert advance_execution_queue_interval_v1(
        100, 120, proved_ahead_removed_quanta=0, unattributed_canceled_quanta=20,
    ) == (80, 120)
    assert advance_execution_queue_interval_v1(
        100, 120, proved_ahead_removed_quanta=30, unattributed_canceled_quanta=90,
    ) == (0, 90)
    with pytest.raises(ComputationControlPlaneError):
        advance_execution_queue_interval_v1(
            100, 120, proved_ahead_removed_quanta=True, unattributed_canceled_quanta=0,
        )

    asks = ExecutionDepthSnapshotV1(
        "ASK", ((Decimal("0.40"), 50), (Decimal("0.41"), 30), (Decimal("0.43"), 50)), 10, 11, 15,
    )
    buy = dict(side="BUY", requested_quanta=150, quantity_quantum=Decimal("1"),
               limit_price=Decimal("0.43"), arrival_ns=12)
    result = walk_execution_depth_v1(snapshot=asks, **buy)
    assert result.fills == asks.levels
    assert result.filled_quanta == 130 and result.residual_quanta == 20
    assert result.signed_cash == Fraction(-5380, 100)
    limit = walk_execution_depth_v1(snapshot=asks, **(buy | {"limit_price": Decimal("0.41")}))
    assert limit.fills == asks.levels[:2] and limit.residual_quanta == 70
    assert limit.signed_cash == Fraction(-3230, 100)
    empty = walk_execution_depth_v1(snapshot=replace(asks, levels=()), **buy)
    assert empty.fills == () and empty.residual_quanta == 150 and empty.signed_cash == 0
    bids = ExecutionDepthSnapshotV1(
        "BID", ((Decimal("0.60"), 40), (Decimal("0.59"), 30)), 10, 11, 15,
    )
    sold = walk_execution_depth_v1(
        snapshot=bids,
        **(buy | {"side": "SELL", "requested_quanta": 50, "limit_price": Decimal("0.59")}),
    )
    assert sold.fills == ((Decimal("0.60"), 40), (Decimal("0.59"), 10))
    assert sold.filled_quanta == 50 and sold.residual_quanta == 0 and sold.signed_cash == Fraction(299, 10)
    with pytest.raises(ComputationControlPlaneError) as stale:
        walk_execution_depth_v1(snapshot=asks, **(buy | {"arrival_ns": 15}))
    assert stale.value.reason_code is ReasonCode.STALE_CONTEXT
    with pytest.raises(ComputationControlPlaneError) as future:
        walk_execution_depth_v1(snapshot=asks, **(buy | {"arrival_ns": 10}))
    assert future.value.reason_code is ReasonCode.FUTURE_CONTEXT
    with pytest.raises(ComputationControlPlaneError):
        walk_execution_depth_v1(snapshot=replace(asks, levels=tuple(reversed(asks.levels))), **buy)
    with pytest.raises(ComputationControlPlaneError):
        walk_execution_depth_v1(snapshot=bids, **buy)

    markout = dict(filled_quantity=Decimal("10"), fill_price=Decimal("0.50"),
                   fill_at_ns=100, horizon_ns=20, evaluation_cutoff_ns=122)
    buy_liquidation = ExecutionMarkoutBenchmarkV1(Decimal("0.47"), "BID", Decimal("10"), 120, 121, 123)
    sell_liquidation = replace(buy_liquidation, liquidity_side="ASK", price=Decimal("0.53"))
    assert project_execution_markout_v1(side="BUY", benchmark=buy_liquidation, **markout) == Fraction(3, 10)
    assert project_execution_markout_v1(side="SELL", benchmark=sell_liquidation, **markout) == Fraction(3, 10)
    assert project_execution_markout_v1(
        side="SELL", benchmark=replace(sell_liquidation, price=Decimal("0.47")), **markout,
    ) == Fraction(-3, 10)
    with pytest.raises(ComputationControlPlaneError):
        project_execution_markout_v1(side="BUY", benchmark=sell_liquidation, **markout)
    with pytest.raises(ComputationControlPlaneError):
        project_execution_markout_v1(
            side="BUY", benchmark=replace(buy_liquidation, executable_quantity=Decimal("9")), **markout,
        )
    with pytest.raises(ComputationControlPlaneError) as future_mark:
        project_execution_markout_v1(
            side="BUY", benchmark=buy_liquidation, **(markout | {"evaluation_cutoff_ns": 120}),
        )
    assert future_mark.value.reason_code is ReasonCode.FUTURE_CONTEXT

    amounts = {
        "spread_cost": Decimal("0.10"), "slippage_cost": Decimal(0), "impact_cost": Decimal(0),
        "fees": Decimal("0.015"), "rebates": Decimal("-0.005"), "latency_cost": Decimal("0.03"),
        "adverse_selection_cost": Decimal(0), "opportunity_cost": Decimal(0), "other_declared_costs": Decimal("0.02"),
    }
    tca = TCADecompositionV1(
        tca_id="synthetic-tca", decision_benchmark_ref="synthetic-decision", fill_refs=("synthetic-fill",),
        total_cost=Decimal("0.06"), **amounts,
        embedding_attribution=tuple((name, CostEmbeddingV1.ALREADY_EMBEDDED if name == "spread_cost"
                                     else CostEmbeddingV1.EXPLICIT) for name in amounts),
    )
    shortfall = dict(filled_quantity=Decimal("10"), decision_price=Decimal("0.50"))
    assert project_execution_shortfall_v1(
        side="BUY", execution_price=Decimal("0.51"), decomposition=tca, **shortfall,
    ) == Decimal("0.16")
    assert project_execution_shortfall_v1(
        side="SELL", execution_price=Decimal("0.49"), decomposition=tca, **shortfall,
    ) == Decimal("0.16")
    favourable = replace(tca, spread_cost=Decimal("-0.10"))
    for side, price in (("BUY", Decimal("0.49")), ("SELL", Decimal("0.51"))):
        assert project_execution_shortfall_v1(
            side=side, execution_price=price, decomposition=favourable, **shortfall,
        ) == Decimal("-0.04")
    larger_fill = replace(tca, spread_cost=Decimal("0.11"))
    with localcontext() as ambient:
        ambient.prec = 1
        ambient.rounding = ROUND_DOWN
        assert project_execution_shortfall_v1(
            side="SELL", execution_price=Decimal("0.49"), decomposition=larger_fill,
            **(shortfall | {"filled_quantity": Decimal("11")}),
        ) == Decimal("0.17")
    with pytest.raises(ComputationControlPlaneError) as imbalance:
        project_execution_shortfall_v1(
            side="BUY", execution_price=Decimal("0.51"),
            decomposition=replace(tca, spread_cost=Decimal("0.11")), **shortfall,
        )
    assert imbalance.value.reason_code is ReasonCode.ACCOUNTING_IMBALANCE


def _check_execution_impact_surface() -> None:
    def observations(tag, rows):
        return tuple(ExecutionImpactObservationV1(f"{tag}-{i}", f"cluster-{i // 2}", Decimal(cost), Decimal(weight))
                     for i, (cost, weight) in enumerate(rows))

    mean_rows = observations("mean", ((-3, 1), (1, 2), (-2, 1), (-4, 3), (3, 1)))
    mean_inputs = dict(quantity_quanta=(1, 2, 3, 4, 5), observations=mean_rows, max_work_units=100)
    fit = fit_execution_impact_mean_v1(**mean_inputs)

    def partition_projection(cuts):
        ends = (0, *(i for i, cut in enumerate(cuts, 1) if cut), len(mean_rows))
        values = []
        for start, stop in zip(ends, ends[1:]):
            rows = mean_rows[start:stop]
            mean = sum(Fraction(row.cost) * Fraction(row.weight) for row in rows) / sum(Fraction(row.weight) for row in rows)
            values.extend([mean] * len(rows))
        return tuple(values)

    def squared_loss(values):
        return sum(Fraction(row.weight) * (value - Fraction(row.cost)) ** 2 for row, value in zip(mean_rows, values))

    partitions = (partition_projection(cuts) for cuts in product((False, True), repeat=len(mean_rows) - 1))
    best = min((values for values in partitions if tuple(sorted(values)) == values), key=squared_loss)
    assert fit.projected_costs == best == (-3, -2, -2, -2, 3)
    assert fit.observations == mean_rows
    assert tuple((block.start_index, block.stop_index, block.total_weight, block.weighted_cost)
                 for block in fit.blocks) == ((0, 1, 1, -3), (1, 4, 6, -12), (4, 5, 1, 3))
    assert fit_execution_impact_mean_v1(**mean_inputs, nonnegative_magnitude=True).projected_costs == (0, 0, 0, 0, 3)
    with pytest.raises(ComputationControlPlaneError) as mean_budget:
        fit_execution_impact_mean_v1(**(mean_inputs | {"max_work_units": 24}))
    assert mean_budget.value.reason_code is ReasonCode.BUDGET_EXCEEDED

    scope = ExecutionImpactScopeV1("fixture-cell", "source-a", "pit-a", "MAKER", 5, "impact-v1", Decimal(1), "USD_CASH")
    quantities, participations, taus = (1, 2), (Decimal(0), Decimal("0.25")), (Decimal("0.5"), Decimal(1))
    samples = (((2, 3), (-2, 1), (-2, 2)), ((0, 3), (-2, 3)), ((-2, 3), (0, 3)), ((0, 6),))
    cells = tuple(ExecutionImpactCellV1(scope, quantity, participation, observations(f"cell-{index}", samples[index]))
                  for index, (quantity, participation) in enumerate(product(quantities, participations)))
    inputs = dict(scope=scope, quantity_quanta=quantities, participations=participations, taus=taus,
                  cells=cells, max_work_units=200)
    surface = fit_monotone_impact_surface_v1(**inputs)
    assert surface.cells == cells

    def pinball_loss(cost, rows, tau):
        quantile = Fraction(tau)
        residuals = ((Fraction(row.cost) - Fraction(cost), Fraction(row.weight)) for row in rows)
        return sum(weight * max(quantile * error, (quantile - 1) * error) for error, weight in residuals)

    expected_raw = tuple(
        min({row.cost for row in cell.observations}, key=lambda cost: (pinball_loss(cost, cell.observations, tau), cost))
        for cell in cells for tau in taus
    )
    assert surface.raw_quantiles == expected_raw == (-2, 2, -2, 0, -2, 0, 0, 0)
    coordinates = tuple(product(quantities, participations, taus))
    order_pairs = tuple((i, j) for i, lower in enumerate(coordinates) for j, upper in enumerate(coordinates)
                        if i != j and all(a <= b for a, b in zip(lower, upper)))
    levels = sorted(set(expected_raw))
    feasible = tuple(values for values in product(levels, repeat=len(coordinates))
                     if all(value >= raw for value, raw in zip(values, expected_raw))
                     and all(values[i] <= values[j] for i, j in order_pairs))
    assert surface.shape_envelope == tuple(map(min, zip(*feasible))) == (-2, 2, -2, 2, -2, 2, 0, 2)

    query = dict(surface=surface, scope=scope, quantity_quanta=2, participation=Decimal("0.25"), max_work_units=8)
    assert read_execution_impact_quantiles_v1(**query) == ((taus[0], 0), (taus[1], 2))
    with pytest.raises(ComputationControlPlaneError) as lookup_budget:
        read_execution_impact_quantiles_v1(**(query | {"max_work_units": 7}))
    assert lookup_budget.value.reason_code is ReasonCode.BUDGET_EXCEEDED
    changed = replace(cells[-1], observations=observations("changed", ((3, 6),)))
    refit = fit_monotone_impact_surface_v1(**(inputs | {"cells": (*cells[:-1], changed)}))
    assert read_execution_impact_quantiles_v1(**(query | {"surface": refit})) == ((taus[0], 3), (taus[1], 3))

    for malformed in (
        {"cells": cells[:-1]}, {"cells": tuple(reversed(cells))}, {"taus": (Decimal(0), Decimal("0.5"))},
        {"cells": (replace(cells[0], scope=replace(scope, horizon_ns=6)), *cells[1:])},
        {"cells": (replace(cells[0], observations=()), *cells[1:])},
        {"cells": (replace(cells[0], observations=(cells[0].observations[0],) * 2), *cells[1:])},
        {"cells": (replace(cells[0], observations=observations("invalid", ((0, 0),))), *cells[1:])},
    ):
        with pytest.raises(ComputationControlPlaneError) as refusal:
            fit_monotone_impact_surface_v1(**(inputs | malformed))
        assert refusal.value.reason_code is ReasonCode.INVALID_CONTRACT
    with pytest.raises(ComputationControlPlaneError) as surface_budget:
        fit_monotone_impact_surface_v1(**(inputs | {"max_work_units": 1}))
    assert surface_budget.value.reason_code is ReasonCode.BUDGET_EXCEEDED

    for off_grid in ({"quantity_quanta": 0}, {"participation": Decimal("0.20")}):
        with pytest.raises(ComputationControlPlaneError) as unsupported:
            read_execution_impact_quantiles_v1(**(query | off_grid))
        assert unsupported.value.reason_code is ReasonCode.OUT_OF_DOMAIN
    first = cells[0]
    renamed = replace(first.observations[0], observation_ref="same-cost-new-observation")
    changed_custody = replace(first, observations=(renamed, *first.observations[1:]))
    for malformed in (
        {"scope": replace(scope, cost_unit_ref="PRICE_TICKS")},
        {"surface": replace(surface, cells=())},
        {"surface": replace(surface, cells=(changed_custody, *cells[1:]))},
        {"surface": replace(surface, cells=(replace(first, participation=Decimal("0.10")), *cells[1:]))},
        {"surface": replace(surface, quantity_quanta=(0, 2))},
        {"surface": replace(surface, shape_envelope=(*surface.shape_envelope[:-2], Decimal(2), Decimal(0)))},
        {"surface": replace(surface, shape_envelope=(*surface.shape_envelope[:-2], Decimal(0), Decimal(0)))},
        {"surface": replace(surface, shape_envelope=(Decimal(-3), *surface.shape_envelope[1:]))},
        {"surface": replace(surface, raw_quantiles=(*surface.raw_quantiles[:-2], Decimal(2), Decimal(1)))},
    ):
        with pytest.raises(ComputationControlPlaneError) as refusal:
            read_execution_impact_quantiles_v1(**(query | malformed))
        assert refusal.value.reason_code is ReasonCode.INVALID_CONTRACT


def _check_execution_capacity() -> None:
    points = tuple(ExecutionCapacityPointV1(q, Decimal(fill), Decimal(cost), Decimal(q), 10, 15)
                   for q, fill, cost in ((0, "0", "0"), (10, "8", "0.10"),
                                         (20, "14", "0.25"), (30, "18", "0.60")))
    bounds = dict(native_grid_quanta=(0, 10, 20, 30), as_of_ns=12,
                  minimum_fill_lcb_quanta=Decimal("10"), maximum_cost_ucb=Decimal("0.30"),
                  maximum_quantity_quanta=25)
    model = evaluate_execution_capacity_v1(points=points, **bounds)
    assert model.largest_feasible_quanta == 20
    assert dict(model.gate_reasons) == {
        0: (ExecutionCapacityReasonV1.MINIMUM_FILL_LCB,),
        10: (ExecutionCapacityReasonV1.MINIMUM_FILL_LCB,),
        20: (),
        30: (ExecutionCapacityReasonV1.MAXIMUM_COST_UCB, ExecutionCapacityReasonV1.MAXIMUM_QUANTITY),
    }
    zero = evaluate_execution_capacity_v1(points=points, **(bounds | {"maximum_quantity_quanta": 0}))
    assert zero.largest_feasible_quanta == 0
    assert evaluate_execution_capacity_v1(points=points[:-1], **bounds).largest_feasible_quanta is None
    stale = evaluate_execution_capacity_v1(points=points, **(bounds | {"as_of_ns": 15}))
    assert stale.largest_feasible_quanta is None
    assert ExecutionCapacityReasonV1.STALE_BOUNDS in dict(stale.gate_reasons)[20]
    missing = evaluate_execution_capacity_v1(points=points, **(bounds | {"maximum_cost_ucb": None}))
    assert missing.largest_feasible_quanta is None
    assert ExecutionCapacityReasonV1.MISSING_POLICY in dict(missing.gate_reasons)[20]
    flow = evaluate_execution_capacity_v1(
        points=(*points[:2], replace(points[2], accessible_flow_lcb_quanta=Decimal("19")), points[-1]),
        **bounds,
    )
    assert flow.largest_feasible_quanta == 0
    assert dict(flow.gate_reasons)[20] == (ExecutionCapacityReasonV1.ACCESSIBLE_FLOW_LCB,)
    with pytest.raises(ComputationControlPlaneError):
        evaluate_execution_capacity_v1(points=(*points[:2], replace(points[2], quantity_quanta=21)), **bounds)
    mixed = replace(points[2], fill_lcb_quanta=None, cost_ucb=0.10)
    with pytest.raises(ComputationControlPlaneError) as malformed:
        evaluate_execution_capacity_v1(points=(*points[:2], mixed, points[-1]), **bounds)
    assert malformed.value.reason_code is ReasonCode.INVALID_CONTRACT
    with pytest.raises(ComputationControlPlaneError):
        evaluate_execution_capacity_v1(points=(), **(bounds | {"native_grid_quanta": tuple(range(129))}))


@pytest.mark.parametrize("case", EXECUTION_CASES, ids=lambda row: row.control_slug)
def test_execution_contract_matrix(case) -> None:
    assert case.required_assertion_classes == ST12C_REQUIRED_ASSERTION_CLASSES
    assert case.adapter_applicability == ST12C_REFERENCE_ADAPTER_MATRIX
    assert case.expected_no_effect_flags == ST12C_NO_EFFECT_FLAGS
    assert all(flag.startswith("NO_") for flag in case.expected_no_effect_flags)
    assert validate_domain("execution").passed

    slug = case.control_slug
    if slug == "ack-reject-fill-custody":
        custody = ExecutionCustodyReceiptV1(
            "custody", "event", "provider-request", "intent", "attempt", "provider-order", "ACK",
            "fixture-payload", NOW, NOW, "sequence-1", "PROVIDER_PENDING", "ACKNOWLEDGED",
            "DETERMINISTIC_FIXTURE_ONLY",
        )
        assert custody.candidate_state == "ACKNOWLEDGED"
        with pytest.raises(ComputationControlPlaneError):
            ExecutionCustodyReceiptV1(
                "custody-2", "event-2", "provider-request-2", "intent", "attempt-2", "provider-order-2", "ACK",
                "provider-payload", NOW, NOW, "sequence-2", "PROVIDER_PENDING", "ACKNOWLEDGED", "PROVIDER_TRUTH",
            )
    elif slug == "clock-and-stale-checks":
        policy = ClockFreshnessPolicyV1("clock-policy", timedelta(seconds=5), timedelta(seconds=1), timedelta(seconds=10))
        evidence = ClockEvidenceV1(
            NOW, NOW, NOW + timedelta(milliseconds=100), NOW,
            NOW + timedelta(milliseconds=100), NOW + timedelta(milliseconds=200),
            NOW + timedelta(milliseconds=300), NOW + timedelta(milliseconds=400),
            NOW + timedelta(milliseconds=500), 1_000_000,
        )
        receipt = validate_clock_freshness_v1(evidence, policy)
        assert receipt.policy_ref == policy.policy_id and receipt.monotonic_duration_ns == 1_000_000
        with pytest.raises(ComputationControlPlaneError):
            validate_clock_freshness_v1(
                ClockEvidenceV1(
                    NOW - timedelta(seconds=30), NOW - timedelta(seconds=30), NOW,
                    NOW - timedelta(seconds=30), NOW, NOW, NOW, NOW, NOW, 1_000_000,
                ),
                policy,
            )
    elif slug == "idempotency-key":
        request = canonical_request_json_v1({"amount": "1.00", "command": "book"})
        claim = IdempotencyClaimReceiptV1("claim", "key", "COMMAND", request, IdempotencyClaimStateV1.COMPLETED, "receipt", NOW, NOW, None)
        assert decide_existing_claim_v1(claim, request).outcome is IdempotencyOutcomeV1.REPLAYED_SAME_PAYLOAD
        assert decide_existing_claim_v1(claim, canonical_request_json_v1({"amount": "2.00", "command": "book"})).outcome is IdempotencyOutcomeV1.CONFLICT_DIFFERENT_PAYLOAD
        assert decide_duplicate_event_v1(request, request) is DuplicateEventDispositionV1.EXACT_DUPLICATE
        assert decide_duplicate_event_v1(request, canonical_request_json_v1({"amount": "3.00", "command": "book"})) is DuplicateEventDispositionV1.CONFLICT_QUARANTINED
        identities = EconomicIdentitySetV1("intent", "command", "attempt", "provider-request", "request", "trace", "transaction", "event")
        assert len({getattr(identities, name) for name in identities.__slots__}) == 8
        with pytest.raises(ComputationControlPlaneError):
            EconomicIdentitySetV1("same", "same", "attempt", "provider-request", "request", "trace", "transaction", "event")
    elif slug == "order-intent-contract":
        intent = _order_intent()
        assert intent.no_order_authority_flag and intent.intent_state == "CONTRACT_ONLY"
        assert _order_intent(state="SUBMIT_DISABLED").intent_state == "SUBMIT_DISABLED"
        with pytest.raises(ComputationControlPlaneError):
            _order_intent(no_order=False)
        with pytest.raises(ComputationControlPlaneError):
            OrderIntentRecordV1("intent", "candidate", "snapshot", ("component",), "venue", "market", "contract", "BUY", "10.0", ".5", "LIMIT", "GTC", NOW, "owner", "mode", ("gate",), "SUBMITTED", True)
    elif slug == "order-state-machine":
        accepted = StateTransitionReceiptV1(
            "transition", "intent", "ORDER_INTENT_STATE_MACHINE_V1", "DRAFT", "VALIDATE", "VALIDATED",
            TransitionDispositionV1.ACCEPTED, "event", 0, 1, NOW, NOW, "ACCEPTED", False,
        )
        duplicate = StateTransitionReceiptV1(
            "transition-dup", "intent", "ORDER_INTENT_STATE_MACHINE_V1", "VALIDATED", "VALIDATE", "VALIDATED",
            TransitionDispositionV1.EXACT_DUPLICATE, "event", 1, 1, NOW, NOW, "DUPLICATE", False,
        )
        assert accepted.aggregate_version_after == 1 and duplicate.aggregate_version_after == 1
        with pytest.raises(ComputationControlPlaneError):
            StateTransitionReceiptV1(
                "bad", "intent", "ORDER_INTENT_STATE_MACHINE_V1", "DRAFT", "SUBMIT", "SUBMIT_DISABLED",
                TransitionDispositionV1.ACCEPTED, "event-bad", 0, 1, NOW, NOW, "BAD", False,
            )
        with pytest.raises(ComputationControlPlaneError):
            StateTransitionReceiptV1(
                "bad-duplicate", "intent", "ORDER_INTENT_STATE_MACHINE_V1", "VALIDATED", "VALIDATE", "SUBMIT_DISABLED",
                TransitionDispositionV1.EXACT_DUPLICATE, "event-duplicate", 1, 1, NOW, NOW, "DUPLICATE", False,
            )
        reconciled = StateTransitionReceiptV1(
            "ambiguous", "future-order", "FUTURE_ORDER_CUSTODY_STATE_MACHINE_V1",
            "PROVIDER_PENDING", "TIMEOUT", "UNKNOWN_RECONCILIATION_REQUIRED",
            TransitionDispositionV1.RECONCILIATION_REQUIRED, "event-timeout", 2, 3,
            NOW, NOW, "AMBIGUOUS", True,
        )
        assert reconciled.reconciliation_required and reconciled.aggregate_version_after == 3
    elif slug == "partial-fill-races":
        _check_execution_fill_model()
        _check_execution_queue_depth_and_costs()
        _check_execution_impact_surface()
        fills = FillAccumulatorV1("100", (("fill-1", 1, NOW, "40", canonical_request_json_v1({"q": "40"})), ("fill-1", 1, NOW, "40", canonical_request_json_v1({"q": "40"})), ("fill-2", 2, NOW, "60", canonical_request_json_v1({"q": "60"}))))
        assert fills.filled_quantity == Decimal("100") and fills.remaining_quantity == 0
        with pytest.raises(ComputationControlPlaneError):
            FillAccumulatorV1("100", (("fill", 1, NOW, "60", "{}"), ("fill", 1, NOW, "61", "{}")))
        with pytest.raises(ComputationControlPlaneError):
            FillAccumulatorV1("100", (("f1", 1, NOW, "60", "{}"), ("f2", 2, NOW, "41", "{}")))
        with pytest.raises(ComputationControlPlaneError):
            FillAccumulatorV1("100", (("f1", 1, NOW, "20", "{}"), ("f2", 1, NOW, "20", "{}")))
    elif slug == "pretrade-gates":
        _check_execution_capacity()
        passed = PretradeGateBundleV1(_gates(), PreflightTerminalOutcomeV1.SUBMIT_DISABLED, True)
        blocked = PretradeGateBundleV1(_gates(failed="CASH"), PreflightTerminalOutcomeV1.PREFLIGHT_BLOCKED, False)
        assert passed.outbox_intent_allowed and not blocked.outbox_intent_allowed
        with pytest.raises(ComputationControlPlaneError):
            PretradeGateBundleV1(_gates(failed="SOURCE"), PreflightTerminalOutcomeV1.SUBMIT_DISABLED, True)
    elif slug == "rate-limit-control":
        admitted = RateLimitBudgetV1(
            "budget", "provider", "account", "orders", "one-minute", "source-binding",
            "10", "10", (("CREATE", "2", "1"), ("CANCEL", "1", "0")),
            "CREATE", 2, NOW, NOW + timedelta(minutes=1), None, None,
        )
        assert admitted.admission_decision.disposition is RateLimitDispositionV1.ADMIT
        assert admitted.admission_decision.remaining_units_after == Decimal("6")
        deferred = RateLimitBudgetV1(
            "budget-2", "provider", "account", "orders", "one-minute", "source-binding",
            "10", "1", (("CREATE", "2", "1"),), "CREATE", 2,
            NOW, NOW + timedelta(minutes=1), None, "1",
        )
        assert deferred.admission_decision.disposition is RateLimitDispositionV1.DEFER
        assert deferred.admission_decision.next_eligible_at is not None
        with pytest.raises(ComputationControlPlaneError):
            RateLimitBudgetV1(
                "budget", "provider", "account", "orders", "one-minute", "source-binding",
                "10", "10", (), "CREATE", 1, NOW, NOW + timedelta(minutes=1), None, None,
            )
    elif slug == "single-release-authority":
        intent = OutboxIntentRecordV1("outbox", "FUTURE_RELEASE_CONTRACT", "aggregate", "receipt", NOW)
        assert intent.dispatch_state is OutboxDispatchStateV1.RECORDED_NOT_DISPATCHABLE
        assert intent.dispatch_attempt_count == 0 and intent.next_eligible_at is None
        with pytest.raises(ComputationControlPlaneError):
            OutboxIntentRecordV1("outbox-2", "TOPIC", "aggregate", "receipt", NOW, dispatch_attempt_count=1)
        public = {name for name, value in QKUComputationControlPlaneV1.__dict__.items() if callable(value) and not name.startswith("_")}
        assert not {"submit", "cancel", "amend", "sign", "dispatch", "send"} & public
        assert "SUBMIT_DISABLED" in ORDER_INTENT_STATE_MACHINE_V1.terminal_states
    else:  # pragma: no cover - coverage meta-test makes this unreachable
        raise AssertionError(f"unhandled control case {slug}")
