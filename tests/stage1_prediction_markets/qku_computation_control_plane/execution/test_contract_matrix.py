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
    ExecutionFillCohortEvaluationFailureV1,
    ExecutionFillCohortFailureV1,
    ExecutionFillCohortFreezeV1,
    ExecutionFillCohortObservationV1,
    ExecutionFillEpisodeV1,
    ExecutionFillEventV1,
    ExecutionFillLogLossStateV1,
    ExecutionImpactCellV1,
    ExecutionImpactObservationV1,
    ExecutionImpactScopeV1,
    ExecutionMarkoutBenchmarkV1,
    _WorkBudget,
    _execution_proper_score_v1,
    advance_execution_queue_interval_v1,
    evaluate_execution_capacity_v1,
    evaluate_execution_fill_cohort_v1,
    fit_execution_fill_quantities_v1,
    fit_execution_impact_mean_v1,
    fit_monotone_impact_surface_v1,
    prepare_execution_fill_cohort_v1,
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


def _check_classical_schedule_comparator() -> None:
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.implementation_registry import (
        CURRENT_IMPLEMENTATION_REGISTRY,
        invoke_current_formula,
    )

    # Two fixture schedules for the same two-quantum parent. Costs are in cents
    # and each binary variable selects one whole schedule. No backend is used.
    schedules = {"single_slice": (2, 0), "split_slice": (1, 1)}
    costs = {"single_slice": 3, "split_slice": 1}
    assert all(sum(clips) == 2 for clips in schedules.values())
    assignments = tuple(product((0, 1), repeat=len(schedules)))
    objectives = {bits: sum(cost * bit for cost, bit in zip(costs.values(), bits, strict=True))
                  for bits in assignments}
    violations = {bits: (sum(bits) - 1) ** 2 for bits in assignments}
    best = min((bits for bits in assignments if violations[bits] == 0), key=objectives.__getitem__)
    span = max(objectives.values()) - min(objectives.values())
    smallest_violation = min(value for value in violations.values() if value > 0)
    penalty_cents = span // smallest_violation + 1
    assert (len(assignments), best, span, smallest_violation, penalty_cents) == (4, (0, 1), 4, 1, 5)

    model = dict(
        schema_version="QTT_CQM_GRAMMAR_V1", objective_sense="MINIMIZE", objective_constant=0,
        objective_linear=costs, objective_quadratic=(), feasibility_tolerance=0,
        variables=tuple(dict(id=label, type="BINARY", lower=0, upper=1, unit="SELECTOR", enumeration_values=(0, 1))
                        for label in schedules),
        constraints=(dict(id="choose_one_schedule", sense="EQ", constant=0, rhs=1, quadratic=(),
                          linear=dict.fromkeys(schedules, 1), hard=True, soft_penalty_weight=0),),
    )
    assert tuple(CURRENT_IMPLEMENTATION_REGISTRY[name].contract.implementation_id
                 for name in ("MATH-46", "MATH-47", "MATH-48")) == (
        "MATH-46::2.0.0", "MATH-47::2.0.0", "MATH-48::2.0.0",
    )
    cqm = invoke_current_formula("MATH-48", dict(model=model | {"conversion_penalty_candidate": penalty_cents},
                                                 assignment=dict.fromkeys(schedules, 0)))
    assert cqm["original_model_feasible"] is False
    assert cqm["small_exact_solution"] == dict(
        state="EXACT_FEASIBLE_OPTIMUM", assignment=dict(zip(schedules, best, strict=True)),
        raw_objective=1, penalized_objective=1, feasible_assignment_count=2, enumerated_assignment_count=4,
    )
    assert cqm["conversion_penalty_adequacy"]["matches_native_feasible_optimum"] is True
    weak = invoke_current_formula("MATH-48", dict(model=model | {"conversion_penalty_candidate": 1},
                                                  assignment=dict(zip(schedules, best, strict=True))))
    assert weak["conversion_penalty_adequacy"]["state"] == "INADEQUATE_FOR_EXACT_ENUMERATED_FIXTURE"

    qubo_inputs = dict(representation="CANONICAL_UPPER_TRIANGULAR", constant=penalty_cents,
                       diagonal=tuple(cost - penalty_cents for cost in costs.values()),
                       upper_terms=({"i": 0, "j": 1, "value": 2 * penalty_cents},),
                       full_symmetric_matrix=(), binary_assignment=best)
    qubo = invoke_current_formula("MATH-46", qubo_inputs)
    ising = invoke_current_formula("MATH-47", qubo_inputs)
    expected = {bits: objectives[bits] + penalty_cents * violations[bits] for bits in assignments}
    assert {row["binary_assignment"]: row["energy"] for row in qubo["exhaustive_assignments"]} == expected
    assert ising["binary_to_spin_convention"].startswith("x_i=(1-s_i)/2;")
    for row in ising["exhaustive_parity_rows"]:
        bits = row["binary_assignment"]
        spin = tuple(2 * bit - 1 for bit in bits)
        assert row["spin_assignment"] == tuple(-value for value in spin)
        # The active contract uses x=(1+s)/2. Relabeling both spins negates
        # the linear fields and preserves the quadratic couplers and offset.
        energy = ising["offset"] - sum(field * value for field, value in zip(ising["linear_fields_h"], spin, strict=True))
        energy += sum(term["value"] * spin[term["i"]] * spin[term["j"]] for term in ising["couplers_J"])
        assert energy == row["qubo_energy"] == row["ising_energy"] == expected[bits]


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


def _check_frozen_execution_fill_cohort() -> None:
    second = 10**9
    day = 86_400 * second
    cutoff = 600 * day
    first_origin = 480 * day
    cal_start = first_origin - 30 * day
    embargo = 307 * second
    terminal = (ExecutionFillEventV1(second, 0, True),)
    failure = ExecutionFillCohortFailureV1

    def observation(ref, anchor, *, component=None, market=0, positive=False, censored=False,
                    available=None, lineage_available=None, revisions=None, parent=None):
        component = ref if component is None else component
        events = () if censored else (ExecutionFillEventV1(second, 10, True),) if positive else terminal
        return ExecutionFillCohortObservationV1(
            episode=ExecutionFillEpisodeV1(ref, component, second, events),
            stratum_ref="FIXTURE::CELL", market_ref=f"MARKET::{market}", settlement_event_ref=component,
            release_revision_refs=(ref,) if revisions is None else revisions, parent_intent_ref_or_none=parent,
            anchor_ns=anchor, lineage_available_at_ns=anchor if lineage_available is None else lineage_available,
            available_at_ns=anchor + 2 * second if available is None else available,
        )

    def prepare(rows, *, roster=None, **updates):
        identities = tuple(sorted(row.episode.episode_id for row in rows)) if roster is None else roster
        freeze = ExecutionFillCohortFreezeV1(
            "FIXTURE::LOCK", "FIXTURE::FREEZE", "FIXTURE::CELL", 400 * day, cutoff, cutoff + day, 300 * second, 7 * second,
            Decimal("1"), (0, 5, 10), identities,
        )
        return prepare_execution_fill_cohort_v1(freeze=replace(freeze, **updates), observations=rows,
                                                maximum_work=1_000_000)

    rows = tuple(
        observation(f"EPISODE::{block}::{index}", (270 + 30 * block) * day + (2 + index * 301) * second,
                    component=f"COMPONENT::{block}::{index // 25}", market=index % 10, positive=bool(index % 2))
        for block, size in enumerate((500, 300, 300, 300, 300, 300, 1000, 1000, 1000, 1000, 1000))
        for index in range(size)
    )
    prepared = prepare(tuple(reversed(rows)))
    assert prepared.support_ready and prepared.embargo_ns == embargo
    assert prepared.horizons_ns == tuple(value * second for value in (1, 2, 5, 10, 30, 60, 120, 300))
    assert tuple(fold.origin_ns // day for fold in prepared.folds) == (480, 510, 540, 570, 600)
    for fold in prepared.folds:
        assert fold.fit_window_ns == (fold.origin_ns - 210 * day, fold.origin_ns - 30 * day)
        assert fold.calibration_window_ns == (fold.origin_ns - 30 * day, fold.origin_ns)
        assert len(fold.calibration.episode_refs) == 1000
        assert fold.calibration.mature_episode_refs == fold.calibration.episode_refs
        assert set(fold.fit.episode_refs).isdisjoint(fold.calibration.episode_refs)
    first = prepared.folds[0]
    assert (len(first.fit.episode_refs), first.fit.positive_count, first.fit.negative_count) == (2000, 1000, 1000)
    assert (first.fit.dependence_component_count, first.fit.market_count) == (80, 10)
    assert (first.calibration.dependence_component_count, first.calibration.market_count) == (40, 10)
    assert not any(ref.startswith("EPISODE::7::") for ref, _ in (*first.fit.episode_refs, *first.calibration.episode_refs))
    original_episodes = {row.episode.episode_id: row.episode for row in rows}
    fit = fit_execution_fill_quantities_v1(
        episodes=tuple(original_episodes[ref] for ref, _ in first.fit.episode_refs),
        support_quantum=prepared.freeze.support_quantum, support_quanta=prepared.freeze.support_quanta,
        horizons_ns=prepared.horizons_ns, maximum_work=20_000,
    )
    assert fit.episode_refs == first.fit.episode_refs
    assert all(row.quantity_pmf == ((0, Fraction(1, 2)), (5, Fraction(0)), (10, Fraction(1, 2)))
               for row in fit.horizons)

    def evaluate(plan, original_rows, *, work=2_000_000):
        return evaluate_execution_fill_cohort_v1(preparation=plan, observations=original_rows, maximum_work=work)

    evaluated = evaluate(prepared, rows)
    assert evaluated.preparation == prepared and evaluated.unavailable_reason is None
    assert evaluated.no_effect_flags.order_release_allowed is False
    assert len(evaluated.folds) == 5
    for selected, fitted in zip(prepared.folds, evaluated.folds, strict=True):
        assert fitted.origin_ns == selected.origin_ns and fitted.calibration == "IDENTITY"
        assert fitted.fit.episode_refs == selected.fit.episode_refs
        assert set(fitted.fit.episode_refs).isdisjoint(selected.calibration.episode_refs)
        for score in fitted.horizon_scores:
            assert score.scoring_population == "OBSERVED_AT_HORIZON_ONLY"
            assert score.eligible_count == score.observed_count == 1000 and score.censored_episode_refs == ()
            assert score.joint_state.brier == score.quantity.brier == Fraction(1, 2)
            assert score.joint_state.mean_log_loss_nats == Decimal("0.6931471805599453094172321214581766")
            assert score.joint_state.log_loss_terms == ((Fraction(1, 2), 500), (Fraction(1, 2), 500))
    assert evaluated.folds[0].fit == fit

    cal_first = rows[2000]
    delayed = replace(cal_first, episode=replace(cal_first.episode, observed_until_ns=second + 1,
                                                events=(ExecutionFillEventV1(second + 1, 0, True),)))
    changed = (*rows[:2000], delayed, *rows[2001:])
    changed_preparation = prepare(changed)
    assert changed_preparation.folds == prepared.folds
    assert changed_preparation.cohort_input_sha256 != prepared.cohort_input_sha256
    with pytest.raises(ComputationControlPlaneError, match="pair the original cohort bytes and prepared fold roles"):
        evaluate(prepared, changed)
    with pytest.raises(ComputationControlPlaneError, match="pair the original cohort bytes and prepared fold roles"):
        evaluate(replace(prepared, folds=(replace(first, fit=first.calibration), *prepared.folds[1:])), rows)
    changed_fold = evaluate(changed_preparation, changed).folds[0]
    first_score, second_score = changed_fold.horizon_scores[:2]
    assert changed_fold.fit == evaluated.folds[0].fit
    assert first_score.joint_state.log_loss_state is ExecutionFillLogLossStateV1.INFINITE
    assert (Fraction(0), 1) in first_score.joint_state.log_loss_terms
    assert first_score.joint_state.mean_log_loss_nats is None and first_score.joint_state.brier == Fraction(501, 1000)
    assert first_score.quantity.log_loss_state is ExecutionFillLogLossStateV1.FINITE
    assert first_score.quantity.brier == Fraction(1, 2)
    assert dict(first_score.observed_state_episode_refs)[(0, False)] == (delayed.episode.episode_id,)
    assert second_score.joint_state.brier == Fraction(1, 2)

    # The censor is observed through 1 s and is unavailable from 2 s onward.
    horizon_censor = observation("CALIBRATION::HORIZON-CENSOR", cutoff - 10 * day, censored=True)
    with_censor = (*rows, horizon_censor)
    censor_scores = evaluate(prepare(with_censor), with_censor).folds[-1].horizon_scores
    assert censor_scores[0].eligible_count == censor_scores[0].observed_count == 1001
    assert censor_scores[0].censored_episode_refs == ()
    assert censor_scores[1].eligible_count == 1001 and censor_scores[1].observed_count == 1000
    assert censor_scores[1].censored_episode_refs == ("CALIBRATION::HORIZON-CENSOR",)
    assert censor_scores[1].joint_state.brier == Fraction(1, 2)

    early = rows[0]
    partial = replace(early, episode=replace(early.episode, events=(ExecutionFillEventV1(second, 5, False),)))
    unsupported_fit = (partial, *rows[1:])
    unsupported_result = evaluate(prepare(unsupported_fit), unsupported_fit)
    assert unsupported_result.folds == () and unsupported_result.unavailable_origin_ns == first_origin
    assert unsupported_result.unavailable_reason is ExecutionFillCohortEvaluationFailureV1.PREDICTION_FOLLOWUP_UNAVAILABLE
    assert prepare_execution_fill_cohort_v1(freeze=prepared.freeze, observations=rows, maximum_work=450_000) == prepared
    with pytest.raises(ComputationControlPlaneError) as exhausted:
        evaluate(prepared, rows, work=450_000)
    assert exhausted.value.reason_code is ReasonCode.BUDGET_EXCEEDED

    almost_one = Fraction(10**80 - 1, 10**80)
    near_zero_loss = _execution_proper_score_v1(
        ((0, almost_one), (1, 1 - almost_one)), {0: 1, 1: 0}, observed_count=1,
        budget=_WorkBudget(1000, charge_exact_operands=True),
    )
    assert near_zero_loss.log_loss_terms == ((almost_one, 1),)
    assert near_zero_loss.mean_log_loss_nats == Decimal("1e-80")
    rare = Fraction(1, 10**100)
    rare_loss = _execution_proper_score_v1(
        ((0, rare), (1, 1 - rare)), {0: 1, 1: 0}, observed_count=1,
        budget=_WorkBudget(1000, charge_exact_operands=True),
    )
    assert rare_loss.log_loss_state is ExecutionFillLogLossStateV1.FINITE
    assert rare_loss.mean_log_loss_nats == Decimal("230.2585092994045684017991454684364")

    censored = replace(cal_first, episode=replace(cal_first.episode, events=()))
    mature_short = prepare((*rows[:2000], censored, *rows[2001:])).folds[0].calibration
    assert len(mature_short.episode_refs) == 1000 and len(mature_short.mature_episode_refs) == 999
    assert mature_short.right_censored_count == 1
    assert mature_short.failures == (failure.INSUFFICIENT_MATURE_CALIBRATION,)

    fit_boundary = observation("FIT::BOUNDARY", cal_start - embargo - 2 * second)
    cal_boundary = observation("CAL::BOUNDARY", first_origin - embargo - 2 * second)
    fit_censor = observation("FIT::CENSOR", cal_start - day, censored=True)
    cal_censor = observation("CAL::CENSOR", cal_start + day, censored=True)
    boundary_rows = (fit_boundary, cal_boundary, fit_censor, cal_censor)
    boundary = prepare(boundary_rows).folds[0]
    assert not boundary.embargoed_episode_refs
    assert (boundary.fit.negative_count, boundary.fit.right_censored_count) == (1, 1)
    assert (boundary.calibration.negative_count, boundary.censored_calibration_episode_refs) == (1, ("CAL::CENSOR",))
    assert boundary.calibration.episode_refs == (("CAL::BOUNDARY", "CAL::BOUNDARY"), ("CAL::CENSOR", "CAL::CENSOR"))
    assert boundary.calibration.mature_episode_refs == (("CAL::BOUNDARY", "CAL::BOUNDARY"),)
    assert failure.INSUFFICIENT_OPPORTUNITIES in boundary.fit.failures
    assert failure.INSUFFICIENT_MARKETS in boundary.calibration.failures
    late_fit = replace(fit_boundary, available_at_ns=fit_boundary.available_at_ns + 1)
    late_cal = replace(cal_boundary, available_at_ns=cal_boundary.available_at_ns + 1)
    late = prepare((late_fit, late_cal, fit_censor, cal_censor)).folds[0]
    assert late.embargoed_episode_refs == ("CAL::BOUNDARY", "FIT::BOUNDARY")
    assert (late.fit.negative_count, late.calibration.negative_count) == (0, 0)
    immature = prepare((replace(fit_boundary, available_at_ns=first_origin + 1),)).folds[0]
    assert immature.fit.episode_refs == () and immature.immature_episode_refs == ("FIT::BOUNDARY",)

    left = observation("LEFT", cal_start - day, component="SAME")
    right = observation("RIGHT", cal_start + day, component="SAME")
    crossing = prepare((left, right)).folds[0]
    assert crossing.dependence_failures == (failure.DEPENDENCE_CROSSES_SPLIT,)
    assert crossing.blocked_dependence_episode_refs == ("LEFT", "RIGHT")
    assert crossing.fit.episode_refs == crossing.calibration.episode_refs == ()
    anchor = cal_start - day
    a = observation("A", anchor, revisions=("RELEASE",))
    b = observation("B", anchor + 5 * second, revisions=("RELEASE",), parent="INTENT")
    c = observation("C", anchor + 10 * second, parent="INTENT")
    d = observation("D", anchor + 11 * second)
    transitive = prepare((d, b, c, a)).folds[0]
    assert transitive.dependence_failures == (failure.INCONSISTENT_DEPENDENCE_COMPONENT,)
    assert transitive.blocked_dependence_episode_refs == ("A", "B", "C", "D")

    old = observation("OLD", first_origin - 211 * day, revisions=("X", "Y"))
    training = observation("TRAINING", cal_start - day, revisions=("X",))
    calibrating = observation("CALIBRATING", cal_start + day, revisions=("Y",))
    through_old = prepare((old, training, calibrating)).folds[0]
    assert through_old.dependence_failures == (
        failure.DEPENDENCE_CROSSES_SPLIT, failure.INCONSISTENT_DEPENDENCE_COMPONENT,
    )
    assert through_old.blocked_dependence_episode_refs == ("CALIBRATING", "OLD", "TRAINING")
    late_old = replace(old, lineage_available_at_ns=first_origin)
    gated = prepare((late_old, training, calibrating)).folds[0]
    assert gated.dependence_failures == (failure.INCOMPLETE_DEPENDENCE_LINEAGE,)
    assert gated.late_lineage_episode_refs == ("OLD",)
    assert gated.fit.episode_refs == gated.calibration.episode_refs == ()
    assert prepare((replace(late_old, release_revision_refs=("DIFFERENT",)), training, calibrating)).folds[0] == gated
    delayed_fit = prepare((replace(training, lineage_available_at_ns=cal_start),)).folds[0]
    assert delayed_fit.fit.episode_refs == () and delayed_fit.embargoed_episode_refs == ("TRAINING",)
    assert delayed_fit.late_fit_lineage_episode_refs == ("TRAINING",)
    timely_fit = prepare((replace(training, lineage_available_at_ns=cal_start - 1),)).folds[0]
    assert timely_fit.fit.episode_refs == (("TRAINING", "TRAINING"),)

    future = observation("AFTER", first_origin + day, revisions=("X", "Y"))
    with_future = prepare((future, training, calibrating)).folds[0]
    without_future = prepare((training, calibrating)).folds[0]
    assert replace(with_future, future_anchor_count=0) == without_future
    assert with_future.future_anchor_count == 1

    with pytest.raises(ComputationControlPlaneError, match="complete locked episode roster"):
        prepare((fit_boundary,), roster=("WRONG::EPISODE",))
    with pytest.raises(ComputationControlPlaneError, match="cross-stratum observation"):
        prepare((replace(fit_boundary, stratum_ref="OTHER::CELL"),))
    with pytest.raises(ComputationControlPlaneError, match="future or cross-stratum observation"):
        prepare((replace(fit_boundary, anchor_ns=cutoff, available_at_ns=cutoff + second),))
    with pytest.raises(ComputationControlPlaneError, match="eligibility must be frozen"):
        prepare((), policy_frozen_at_ns=cal_start)
    with pytest.raises(ComputationControlPlaneError, match="retroactive|retrospective roster"):
        prepare((), roster_locked_at_ns=cutoff - 1)
    with pytest.raises(ComputationControlPlaneError, match="embargo must cover"):
        prepare((), maximum_label_horizon_ns=300 * second - 1)
    unsupported = prepare(())
    assert not unsupported.support_ready and len(unsupported.folds) == 5
    gated_evaluation = evaluate(unsupported, ())
    assert gated_evaluation.unavailable_reason is ExecutionFillCohortEvaluationFailureV1.COHORT_SUPPORT_UNAVAILABLE
    assert gated_evaluation.folds == ()


def _check_local_execution_science_pack() -> None:
    # Plain invented arithmetic inputs. The integration matrix separately reads
    # the committed signed case, verifies source custody and binds the adapter.
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import execution_science as science
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.models import (
        ExecutionEpisodeConformancePayloadV1, NO_EFFECTS_V1,
        _LP05_EXECUTION_EPISODE_SUBJECT_V1,
    )

    second = 10**9
    payload = ExecutionEpisodeConformancePayloadV1(
        store_id="fixture-store", tape_record_id=_LP05_EXECUTION_EPISODE_SUBJECT_V1,
        tape_sha256="0" * 64, tape_byte_count=10, episode_ids=("a", "b", "c"), event_count=5,
        capture_cutoff_wall_ns=500 * second, support_quantum_text="1", support_quanta=(0, 5, 10),
        horizons_ns=(second, 5 * second), maximum_work=5000,
    )
    source = science.ExecutionScienceConformanceContextV1(
        payload, "LP05::LOCAL_TEST::MATRIX", payload.tape_record_id + "::nonce", "nonce", "key", 1,
        501 * second, 510 * second, "fixture-use", "fixture-parameters",
    )
    context = science.ExecutionScienceContextV1(
        source, "order-a", "native-rule-v1", "features-v1", "fill-v1", "USD", Decimal("0.01"),
        2 * second, 3 * second, 505 * second,
    )
    episodes = (
        ExecutionFillEpisodeV1("a", "cluster-a", 5 * second, (ExecutionFillEventV1(second, 5, False),)),
        ExecutionFillEpisodeV1("b", "cluster-b", 5 * second, (ExecutionFillEventV1(2 * second, 10, True),)),
        ExecutionFillEpisodeV1("c", "cluster-c", 5 * second, (ExecutionFillEventV1(3 * second, 10, True),)),
    )
    fit = fit_execution_fill_quantities_v1(
        episodes=episodes, support_quantum=Decimal(1), support_quanta=payload.support_quanta,
        horizons_ns=payload.horizons_ns, maximum_work=payload.maximum_work,
    )
    depth = ExecutionDepthSnapshotV1(
        "ASK", ((Decimal("0.44"), 2), (Decimal("0.45"), 8)), 3 * second - 2, 3 * second - 1, 3 * second + 5,
    )
    book = science.ExecutionScienceBookInputV1(
        context, "decision", Decimal("0.45"), "arrival", depth, Decimal("0.41"), (4, 10), 2, 3, 6,
    )
    fills = (
        science.ExecutionScienceFillInputV1("first-fill", 4, Decimal("0.41"), 4 * second, 4 * second, Decimal("0.02"), "fee-1"),
        science.ExecutionScienceFillInputV1("late-fill", 1, Decimal("0.40"), 6 * second, 6 * second, Decimal("0.01"), "fee-2"),
    )
    marks = tuple(
        (horizon * second, f"benchmark-{horizon}", ExecutionMarkoutBenchmarkV1(
            Decimal("0.39"), "BID", Decimal(4), (4 + horizon) * second, (4 + horizon) * second, 510 * second,
        ))
        for horizon in (1, 5, 30, 60, 300)
    )
    tca = science.ExecutionScienceTCAInputV1(context, fills, "first-fill", marks)
    bounds = tuple(
        ExecutionCapacityPointV1(
            requested, Decimal(filled), Decimal(cost), Decimal(flow), 2 * second, 10 * second,
        )
        for requested, filled, cost, flow in ((0, "0", "0", "0"), (5, "4", "0.3", "5"), (10, "6", "0.7", "10"))
    )
    capacity = science.ExecutionScienceCapacityInputV1(
        context, "signed-bounds", (0, 5, 10), bounds, Decimal(3), Decimal(1), 10, 10,
    )
    inputs = science.ExecutionScienceLocalInputsV1(context, fit, book, tca, capacity, 10, 0, 5)
    compile_local = science._compile_local_execution_science_v1
    outcome = compile_local(inputs)
    pack = outcome.pack
    assert pack is not None and outcome.abstention is pack.abstention and pack.no_effect_flags is NO_EFFECTS_V1
    assert pack.abstention.disposition == "CONTINUE_NO_EFFECT"
    assert pack.abstention.market.terminal_route == "ABSTAIN_SOURCE_INVALID"
    assert all(child.context is context for child in (
        pack.fill_and_queue, pack.tca_and_markout, pack.capacity_frontier, pack.abstention,
    ))
    assert pack.fill_and_queue.queue_interval_quanta == (0, 8)
    assert pack.fill_and_queue.conditional_depth.filled_quanta == 0
    assert pack.fill_and_queue.local_legacy_fill_conversion[0].exact_expected_quantity == Fraction(5, 3)
    conversion = pack.fill_and_queue.local_legacy_fill_conversion[0]
    assert Fraction(conversion.legacy_expected_quantity) - Fraction(conversion.exact_expected_quantity_rounded_once) == (
        conversion.legacy_minus_rounded_once
    )
    assert conversion.full_fill_probability == 0 and not conversion.math37_calibrated_artifact_available
    assert pack.tca_and_markout.adverse_shortfall_cash == Fraction("-0.18")
    assert pack.tca_and_markout.signed_net_cash == Fraction("-2.07")
    assert {cost for _, _, cost in pack.tca_and_markout.adverse_markouts_cash} == {Fraction("0.08")}
    assert pack.tca_and_markout.by_fill[0].decomposition.fees == Decimal("0.02")
    assert pack.capacity_frontier.enumeration.largest_feasible_quanta == 5
    assert pack.capacity_frontier.enumeration.gate_reasons[-1] == (10, (ExecutionCapacityReasonV1.ACCESSIBLE_FLOW_LCB,))
    assert pack.capacity_frontier.bounds_ref == capacity.bounds_ref
    assert tuple(point.accessible_flow_lcb_quanta for point in pack.capacity_frontier.capped_fixture_points) == (0, 5, 6)
    assert pack.capacity_frontier.executable_quantity_quanta == 0
    assert not pack.capacity_frontier.statistical_confidence_qualified
    assert tuple(row.action for row in pack.capacity_frontier.action_vectors) == tuple(science.ExecutionScienceActionV1)
    assert pack.capacity_frontier.action_vectors[0].maker_requested_quanta == 5
    assert pack.capacity_frontier.action_vectors[2].depth_fill_quanta == 0

    assert conversion.legacy_minus_rounded_once == Fraction("-1e-33")
    assert pack.tca_and_markout.by_fill[0].decomposition.spread_cost == Decimal("-0.12")
    assert pack.capacity_frontier.shock.state == "POLICY_UNAVAILABLE"
    assert pack.capacity_frontier.leg_sync.state == "EVIDENCE_UNAVAILABLE"
    capability = science.evaluate_execution_venue_capability_v1
    venue_request = dict(
        instrument_ref=payload.instrument_id, as_of_ns=3 * second, order_type="LIMIT", price=Decimal("0.41"),
        quantity=Decimal(10), maker_only=True, would_take=False, expires_at_ns=None,
    )
    assert pack.abstention.venue_capability.state == "NATIVE_BINDING_UNAVAILABLE"
    excluded = capability(profile="FORECASTEX_IBKR", time_in_force="GTC", **venue_request)
    assert excluded.state == "PROFILE_EXCLUDED"
    kalshi = capability(
        profile=payload.profile_id, time_in_force="GTC",
        **(venue_request | {"expires_at_ns": 4 * second + 1}),
    )
    assert kalshi.state == "DOCUMENTARY_RULE_CONFLICT"
    assert dict(kalshi.execution_rules)["queue_semantics.increase_or_price"] == "LOSES_PRIORITY"
    retail = capability(
        profile="POLYMARKET_US_RETAIL_DIRECT", time_in_force="GTD",
        **(venue_request | {"expires_at_ns": 4 * second, "would_take": True}),
    )
    assert retail.state == "DOCUMENTARY_RULE_CONFLICT"
    assert dict(retail.execution_rules)["queue_semantics.modification"] == "UNKNOWN_REQUIRES_ACCEPTED_BINDING"
    retail_gtd_missing = capability(profile="POLYMARKET_US_RETAIL_DIRECT", time_in_force="GTD", **venue_request)
    assert retail_gtd_missing.state == "DOCUMENTARY_RULE_CONFLICT"
    titan = capability(profile="GEMINI_TITAN_DIRECT", time_in_force="MOC", **venue_request)
    assert titan.state == "NATIVE_BINDING_UNAVAILABLE"
    assert dict(titan.execution_rules)["quantity_price_semantics.executed"] == (
        "PER_FILL_EXECUTED_DISTINCT_FROM_TERMINAL_CUMULATIVE_EXECUTED"
    )
    assert "MAKER_ONLY_NATIVE_EVIDENCE" in titan.unknown_live_facts
    intrinsic_titan_moc = venue_request | {"maker_only": False}
    assert capability(profile="GEMINI_TITAN_DIRECT", time_in_force="MOC", **intrinsic_titan_moc).state == (
        "NATIVE_BINDING_UNAVAILABLE"
    )
    for conflict in ({"would_take": True}, {"order_type": "MARKET"}):
        assert capability(
            profile="GEMINI_TITAN_DIRECT", time_in_force="MOC", **(intrinsic_titan_moc | conflict),
        ).state == "DOCUMENTARY_RULE_CONFLICT"

    axes = tuple(
        science.ExecutionScienceShockAxisV1(
            hazard, "adverse-scope-unit", f"policy-{index}",
            ((Decimal(0), Decimal(1)), (Decimal(1), Decimal("0.8")), (Decimal(2), Decimal(0))),
        )
        for index, hazard in enumerate(science.ExecutionScienceHazardV1)
    )
    evidence = tuple(
        science.ExecutionScienceHazardObservationV1(
            hazard, "adverse-scope-unit", f"signal-{index}", Decimal(index == 3),
            2 * second, 3 * second, 4 * second,
        )
        for index, hazard in enumerate(science.ExecutionScienceHazardV1)
    )
    shock = science.ExecutionScienceShockInputV1(context, axes, evidence)
    leg_timing = (
        science.ExecutionScienceLegTimingV1(
            "lane-a", 3 * second, 3 * second + 2, 4 * second, 2 * second, 0,
        ),
        science.ExecutionScienceLegTimingV1(
            "lane-b", 3 * second + 2, 3 * second + 5, 4 * second, 2 * second, 0,
        ),
    )
    leg_sync = science.ExecutionScienceLegSyncInputV1(context, "semantic-equivalence", "conduct", leg_timing, 5)
    supplied = compile_local(replace(inputs, shock=shock, leg_sync=leg_sync)).pack.capacity_frontier
    assert supplied.shock.state == "THROTTLE_NO_EFFECT" and supplied.shock.ceiling_quanta == 4
    assert supplied.action_vectors[0].maker_requested_quanta == 0  # 4 is outside the frozen grid.
    assert supplied.leg_sync.state == "TIMING_BOUND_COMPATIBLE_ONLY"
    assert supplied.leg_sync.worst_cross_leg_separation_ns == 5
    wider = compile_local(replace(inputs, leg_sync=replace(leg_sync, maximum_cross_leg_separation_ns=4)))
    assert wider.pack.capacity_frontier.leg_sync.state == "TIMING_OUTSIDE_BOUND"
    deactivated = compile_local(replace(
        inputs, current_live_quanta=6, shock=replace(shock, previous_withdrawal_ref="withdrawal"),
        leg_sync=replace(leg_sync, legs=(replace(leg_timing[0], open_obligation_quanta=4), leg_timing[1])),
    )).pack.capacity_frontier
    assert deactivated.shock.state == "RECONCILIATION_REQUIRED" and deactivated.shock.live_quanta_retained == 6
    assert deactivated.action_vectors[0].maker_requested_quanta == 0
    assert deactivated.leg_sync.state == "UNWIND_REQUIRED"
    assert deactivated.leg_sync.outstanding_obligations == (("lane-a", 4), ("lane-b", 0))
    withdrawn = compile_local(replace(inputs, current_live_quanta=6, shock=replace(
        shock, observations=(replace(evidence[0], adverse_value=Decimal(2)), *evidence[1:]),
    ))).pack.capacity_frontier
    assert withdrawn.shock.state == "WITHDRAW_NO_EFFECT" and withdrawn.shock.live_quanta_retained == 6
    stale = compile_local(replace(inputs, shock=replace(
        shock, observations=(replace(evidence[0], available_at_ns=2 * second, valid_until_ns=3 * second), *evidence[1:]),
    ))).pack.capacity_frontier
    assert stale.shock.state == "EVIDENCE_UNAVAILABLE" and stale.shock.ceiling_quanta is None
    broken = replace(axes[0], adverse_thresholds=((Decimal(0), Decimal("0.8")), (Decimal(1), Decimal(1))))
    with pytest.raises(ComputationControlPlaneError, match="nonincreasing"):
        compile_local(replace(inputs, shock=replace(shock, axes=(broken, *axes[1:]))))


    def candidate(action, maker=0, taker=0, maker_price=None, taker_price=None, cancel=0):
        return science.ExecutionScienceActionCandidateV1(
            science.ExecutionScienceActionV1(action), maker, taker,
            Decimal(maker_price) if maker_price is not None else None,
            Decimal(taker_price) if taker_price is not None else None, cancel,
        )

    candidates = (
        candidate("POST_ONLY_MAKE", 5, maker_price="0.41"),
        candidate("MAKE_WITH_SKEW", 5, maker_price="0.40"),
        candidate("TAKE", taker=10, taker_price="0.44"),
        candidate("SPLIT", 5, 5, "0.41", "0.45"),
        candidate("WAIT"), candidate("CANCEL_REPLACE"), candidate("WITHDRAW"), candidate("NO_TRADE"),
        candidate("MAKE", 5, maker_price="0.41"),
    )
    decay_rows = (
        science.ExecutionScienceCompetitiveObservationV1("market-1", "MARKET", second, second, 1, "matched"),
        science.ExecutionScienceCompetitiveObservationV1("own-1", "OWN_ORDER", second + 10, second + 10, 100, "matched"),
        science.ExecutionScienceCompetitiveObservationV1("market-2", "MARKET", 2 * second, 2 * second, 3, "matched"),
    )
    richer_book = replace(book, passive_levels=((Decimal("0.41"), 6), (Decimal("0.40"), 8)))
    policy = science.ExecutionScienceActionPolicyV1(
        context, "role-policy", second, 4 * second, candidates,
        Decimal("0.02"), Decimal("0.01"), Decimal("0.03"), Decimal(0), "role-fees",
        20, Decimal("0.01"), "fixed-maintenance", "rate-budget", 8, second, 4 * second, "OPEN", 0, 6,
        decay_rows, "matched",
    )
    healthy = tuple(
        replace(row, observed_at_ns=second, available_at_ns=2 * second, adverse_value=Decimal(0))
        for row in evidence
    )
    reentry = science.ExecutionScienceShockReentryInputV1(
        context, "withdrawal", "prior-order", 1, 2, "reconciled", "withdrawal", "prior-order", 3, 4,
        5, 2, 3, 0, second, "risk", 10, second, 4 * second, book.decision_ref, book.arrival_ref,
    )
    rearm = replace(shock, observations=healthy, previous_withdrawal_ref="withdrawal", reentry=reentry)
    impact_scope = ExecutionImpactScopeV1(
        payload.instrument_id, source.transaction_ref, book.decision_ref, "MAKER", second,
        context.model_version_ref, Decimal(1), context.currency,
    )
    impact_cells = (
        ExecutionImpactCellV1(impact_scope, 5, Decimal("0.1"), (
            ExecutionImpactObservationV1("cost-a", "cluster-a", Decimal("0.04"), Decimal(1)),
        )),
        ExecutionImpactCellV1(impact_scope, 10, Decimal("0.1"), (
            ExecutionImpactObservationV1("cost-b", "cluster-b", Decimal("0.03"), Decimal(1)),
        )),
    )
    impact = science.ExecutionScienceImpactInputV1(
        context, impact_scope, (5, 10), (Decimal("0.1"),), (Decimal("0.5"), Decimal("0.9")), impact_cells,
        (("cost-a", 1, second + 1), ("cost-b", 2, second + 2)), 10, Decimal("0.1"),
    )
    richer = replace(inputs, book=richer_book, action_policy=policy, shock=rearm, impact=impact)
    ready = compile_local(richer).pack
    assert ready.capacity_frontier.shock.state == "REARM_NO_EFFECT"
    assert ready.capacity_frontier.shock.new_exposure_ceiling_quanta == 10
    assert ready.capacity_frontier.shock.ceiling_quanta == 5
    assert ready.capacity_frontier.shock.reconciliation_ref == "reconciled"
    rich_actions = {row.action: row for row in ready.capacity_frontier.action_vectors}
    assert rich_actions["MAKE"].economics.maker_time_in_force == "GTC"
    assert rich_actions["MAKE_WITH_SKEW"].economics.maker_queue_interval == (0, 8)
    assert rich_actions["MAKE"].economics.maker_rebate_per_matched_quantum == Fraction("0.01")
    assert rich_actions["MAKE"].conditional_depth_cash == Fraction("-0.01")  # Maintenance only.
    take = rich_actions["TAKE"]
    assert take.depth_fill_quanta == 2 and take.economics.taker_unfilled_quanta == 8
    assert take.economics.taker_time_in_force == "IOC" and take.conditional_depth_cash == Fraction("-0.95")
    split = rich_actions["SPLIT"]
    assert split.maker_requested_quanta + split.taker_requested_quanta == inputs.requested_quanta
    assert split.depth_fill_quanta == 5 and split.economics.taker_fee_cash == Fraction("0.15")
    assert split.economics.maintenance_cash == Fraction("0.01")
    assert split.economics.conditional_cash_excludes_unfilled_maker
    assert split.conditional_depth_cash == Fraction("-2.39") and split.economics.executable_quanta == 0
    assert split.economics.competitive_decay.market_refs == ("market-1", "market-2")
    assert split.economics.competitive_decay.own_order_refs == ("own-1",)
    assert split.economics.competitive_decay.adverse_ticks_per_second == 2
    assert rich_actions["WAIT"].conditional_depth_cash == rich_actions["NO_TRADE"].conditional_depth_cash == 0
    assert ready.tca_and_markout.impact.raw_quantiles_cash[-1] == (Decimal("0.9"), Decimal("0.03"))
    assert ready.tca_and_markout.impact.shape_envelope_cash[-1] == (Decimal("0.9"), Decimal("0.04"))
    assert not ready.tca_and_markout.impact.statistical_confidence_qualified

    def actions_after(change):
        return {row.action: row for row in compile_local(change).pack.capacity_frontier.action_vectors}

    for invalid_reentry in (
        replace(reentry, reconciliation_withdrawal_ref="unmatched"),
        replace(reentry, cooldown_ns=context.decision_ns - reentry.reconciliation_available_ns),
        replace(reentry, risk_expiry_ns=context.arrival_ns),
        replace(reentry, priority_snapshot_ref="other"),
        replace(reentry, terminal_unfilled_quanta=2),
    ):
        held_after = compile_local(replace(richer, shock=replace(rearm, reentry=invalid_reentry))).pack
        assert held_after.capacity_frontier.shock.state == "RECONCILIATION_REQUIRED"
        assert held_after.capacity_frontier.shock.new_exposure_ceiling_quanta == 0
        assert all(row.economics is None for row in held_after.capacity_frontier.action_vectors if (
            row.maker_requested_quanta or row.taker_requested_quanta
        ))

    stale_reentry = compile_local(replace(richer, shock=replace(
        rearm, observations=(replace(healthy[0], valid_until_ns=context.arrival_ns), *healthy[1:]),
    )))
    assert stale_reentry.pack.capacity_frontier.shock.state == "EVIDENCE_UNAVAILABLE"
    assert actions_after(replace(richer, action_policy=replace(
        policy, rate_expiry_ns=context.arrival_ns,
    )))["TAKE"].limits == ("RATE_BUDGET_UNAVAILABLE",)
    rate_limited = actions_after(replace(richer, action_policy=replace(policy, rate_remaining_operations=1)))
    assert rate_limited["SPLIT"].limits == ("RATE_BUDGET_EXHAUSTED",)
    assert rate_limited["TAKE"].economics is not None
    throttled = actions_after(replace(richer, shock=replace(
        rearm, observations=(replace(healthy[0], adverse_value=Decimal(1)), *healthy[1:]),
        previous_withdrawal_ref=None, reentry=None,
    )))
    assert throttled["TAKE"].limits == throttled["SPLIT"].limits == ("SHOCK_EXPOSURE_LIMIT",)
    timing_blocked = actions_after(replace(richer, leg_sync=replace(leg_sync, maximum_cross_leg_separation_ns=4)))
    assert timing_blocked["SPLIT"].limits == ("LEG_SYNCHRONIZATION_UNAVAILABLE",)
    assert timing_blocked["TAKE"].economics is not None
    with pytest.raises(ComputationControlPlaneError, match="split conservation"):
        actions_after(replace(richer, action_policy=replace(
            policy, candidates=(*candidates[:3], replace(candidates[3], taker_quanta=4), *candidates[4:]),
        )))

    cancel_roster = (*candidates[:6], candidate("WITHDRAW", cancel=3), *candidates[7:])
    paused = replace(
        richer, current_live_quanta=3, shock=replace(rearm, previous_withdrawal_ref=None, reentry=None),
        action_policy=replace(policy, venue_state="TRADING_PAUSED", candidates=cancel_roster),
    )
    trading_pause = actions_after(paused)
    assert trading_pause["MAKE"].limits == ("VENUE_TRADING_PAUSED",)
    assert trading_pause["WITHDRAW"].economics.cancel_quanta == 3
    assert trading_pause["WITHDRAW"].live_quanta_held_in_custody == 3
    exchange_pause = actions_after(replace(paused, action_policy=replace(paused.action_policy, venue_state="EXCHANGE_PAUSED")))
    assert exchange_pause["WITHDRAW"].limits == ("VENUE_EXCHANGE_PAUSED",)
    assert exchange_pause["WITHDRAW"].live_quanta_held_in_custody == 3
    with pytest.raises(ComputationControlPlaneError, match="future, immature"):
        compile_local(replace(richer, impact=replace(
            impact, observation_clocks=(("cost-a", 1, context.decision_ns + 1), impact.observation_clocks[1]),
        )))
    with pytest.raises(ComputationControlPlaneError, match="mismatched"):
        replace(compile_local(richer), pack=None)


    for incomplete, cause in (
        (replace(inputs, fit=None), "ABSTAIN_MODEL_INVALID"),
        (replace(inputs, book=replace(book, queue_interval=None)), "ABSTAIN_PIT_SEQUENCE"),
        (replace(inputs, tca=None), "ABSTAIN_UNCERTAINTY"),
        (replace(inputs, capacity=replace(capacity, points=bounds[:-1])), "ABSTAIN_UNCERTAINTY"),
        (replace(inputs, book=replace(book, passive_external_depth_quanta=None)), "ABSTAIN_UNCERTAINTY"),
        (replace(inputs, capacity=replace(capacity, points=(bounds[0], replace(
            bounds[1], available_at_ns=3 * second + 1,
        ), bounds[2]))), "ABSTAIN_UNCERTAINTY"),
    ):
        denied = compile_local(incomplete)
        assert denied.pack is None and denied.abstention.disposition == "UNAVAILABLE"
        assert denied.abstention.required_local_inputs_unavailable == (cause,)
    for point in (
        replace(bounds[1], accessible_flow_lcb_quanta=None),
        replace(bounds[1], valid_until_ns=context.arrival_ns),
    ):
        denied = compile_local(replace(inputs, capacity=replace(capacity, points=(bounds[0], point, bounds[2]))))
        assert denied.pack is None
        assert denied.abstention.required_local_inputs_unavailable == (science.ExecutionScienceAbstentionRouteV1.UNCERTAINTY,)
    flow_limited = compile_local(replace(inputs, capacity=replace(capacity, maximum_flow_quanta=4)))
    assert flow_limited.pack.capacity_frontier.enumeration.largest_feasible_quanta == 0
    assert tuple(point.accessible_flow_lcb_quanta for point in flow_limited.pack.capacity_frontier.capped_fixture_points) == (0, 4, 4)
    no_quantity = compile_local(replace(inputs, book=replace(book, passive_external_depth_quanta=0)))
    assert no_quantity.abstention.disposition == "NO_TRADE_ZERO_CAPACITY"
    assert no_quantity.pack.capacity_frontier.enumeration.largest_feasible_quanta == 0

    for contradictory in (
        replace(inputs, book=replace(book, context=replace(context))),
        replace(inputs, remaining_quote_ns=6),
        replace(inputs, book=replace(book, decision_price=Decimal("0.455"))),
        replace(inputs, book=replace(book, arrival_depth=replace(depth, available_at_ns=3 * second + 1))),
        replace(inputs, tca=replace(tca, fills=(fills[0], replace(fills[1], fee_receipt_ref="fee-1")))),
        replace(inputs, fit=replace(fit, horizons=(replace(fit.horizons[0], expected_quantity=Fraction(1)), fit.horizons[1]))),
    ):
        with pytest.raises(ComputationControlPlaneError):
            compile_local(contradictory)
    with pytest.raises(ComputationControlPlaneError, match="four complete specialized roots"):
        replace(pack, capacity_frontier=replace(pack.capacity_frontier, context=replace(context)))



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
        _check_local_execution_science_pack()
        _check_frozen_execution_fill_cohort()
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
        _check_classical_schedule_comparator()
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
