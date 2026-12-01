"""Private deterministic execution-science computations without effect authority."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from enum import StrEnum
from fractions import Fraction
from hashlib import sha256

from .accounting import CostEmbeddingV1, TCADecompositionV1
from .context import (
    _native_bounded_decimal,
    _native_ident,
    _native_retail_finite_decimal_text_v1,
    decimal_context_v1,
)
from .economic_math import (
    FillQuantityDistributionArtifactV1, expected_partial_fill_quantity_v1, implementation_shortfall_v1,
)
from .errors import ContractValidationError, ReasonCode
from .models import (
    NO_EFFECTS_V1, ExecutionEpisodeConformancePayloadV1, NoEffectFlagsV1,
    _LP05_EXECUTION_EPISODE_DEPLOYMENT_PREFIX_V1,
)
from .serialization import deterministic_json


_FillState = tuple[int, bool]
_StateCounts = tuple[tuple[_FillState, int], ...]
_Transitions = tuple[tuple[_FillState, _FillState, int], ...]
_MAX_EXACT_INTEGER = 2**63 - 1
_INITIAL_STATE = (0, False)
_ZERO = Fraction(0)
_ONE = Fraction(1)
_SECOND_NS = 10**9
_UTC_DAY_NS = 86_400 * _SECOND_NS
_EXECUTION_FILL_HORIZONS_NS = tuple(value * _SECOND_NS for value in (1, 2, 5, 10, 30, 60, 120, 300))


@dataclass(frozen=True, slots=True)
class ExecutionFillEventV1:
    """A gap-free, exact cumulative quantity update relative to the order anchor."""

    time_ns: int
    cumulative_filled_quanta: int
    terminal: bool


@dataclass(frozen=True, slots=True)
class ExecutionFillEpisodeV1:
    """One order continuously observed from its anchor through observed_until_ns."""

    episode_id: str
    cluster_id: str
    observed_until_ns: int
    events: tuple[ExecutionFillEventV1, ...]


@dataclass(frozen=True, slots=True)
class ExecutionFillRiskRowV1:
    time_ns: int
    at_risk: _StateCounts
    transitions: _Transitions
    censored: _StateCounts


@dataclass(frozen=True, slots=True)
class ExecutionFillHorizonV1:
    horizon_ns: int
    state_masses: tuple[tuple[_FillState, Fraction], ...]
    quantity_pmf: tuple[tuple[int, Fraction], ...]
    any_fill: Fraction
    complete_fill: Fraction
    expected_quantity: Fraction


@dataclass(frozen=True, slots=True)
class ExecutionFillFitV1:
    """Exact computation record whose input references confer no data or model authority."""

    support_quantum: Decimal
    support_quanta: tuple[int, ...]
    episode_refs: tuple[tuple[str, str], ...]
    risk_rows: tuple[ExecutionFillRiskRowV1, ...]
    horizons: tuple[ExecutionFillHorizonV1, ...]
    no_order_authority: bool = field(default=True, init=False)


@dataclass(frozen=True, slots=True)
class ExecutionScienceConformanceContextV1:
    """A shared reference to the original signed LOCAL_TEST input and committed read."""

    payload: ExecutionEpisodeConformancePayloadV1
    deployment_id: str
    transaction_ref: str
    message_nonce: str
    key_id: str
    generation: int
    valid_from_wall_ns: int
    exclusive_expiry_wall_ns: int
    source_rights_ref: str
    parameter_ref: str
    fit_procedure: str = field(default="AALEN_JOHANSEN_QUANTITY_STATE_V1", init=False)
    no_effect_flags: NoEffectFlagsV1 = field(default=NO_EFFECTS_V1, init=False)

    def __post_init__(self) -> None:
        _require(type(self.payload) is ExecutionEpisodeConformancePayloadV1,
                 "LP05 conformance context requires the exact signed payload type")
        self.payload.__post_init__()
        _require(
            _native_ident(self.deployment_id).startswith(_LP05_EXECUTION_EPISODE_DEPLOYMENT_PREFIX_V1)
            and type(self.transaction_ref) is str
            and self.transaction_ref == self.payload.tape_record_id + "::" + _native_ident(self.message_nonce)
            and type(self.generation) is int and self.generation == 1
            and _integer(self.valid_from_wall_ns) and _integer(self.exclusive_expiry_wall_ns)
            and self.payload.capture_cutoff_wall_ns <= self.valid_from_wall_ns < self.exclusive_expiry_wall_ns,
            "LP05 conformance context does not match the local publication or validity window",
        )
        _native_ident(self.key_id)
        _native_ident(self.source_rights_ref)
        _native_ident(self.parameter_ref)


class ExecutionScienceUnavailableInputV1(StrEnum):
    NATIVE_QUEUE_HISTORY = "NATIVE_QUEUE_HISTORY"
    ACCEPTED_MARKET_FILL_MODEL = "ACCEPTED_MARKET_FILL_MODEL"
    ORIGINAL_EXECUTION_PRICES = "ORIGINAL_EXECUTION_PRICES"
    ORIGINAL_EXECUTABLE_BENCHMARKS = "ORIGINAL_EXECUTABLE_BENCHMARKS"
    EFFECTIVE_FEES_AND_REBATES = "EFFECTIVE_FEES_AND_REBATES"
    ACCEPTED_IMPACT_SURFACE = "ACCEPTED_IMPACT_SURFACE"
    ADMITTED_CAPACITY_GRID_AND_LIMITS = "ADMITTED_CAPACITY_GRID_AND_LIMITS"
    ACCEPTED_FILL_COST_AND_FLOW_BOUNDS = "ACCEPTED_FILL_COST_AND_FLOW_BOUNDS"


@dataclass(frozen=True, slots=True)
class ExecutionFillQueueConformanceV1:
    context: ExecutionScienceConformanceContextV1
    local_fit: ExecutionFillFitV1
    unavailable_inputs: tuple[ExecutionScienceUnavailableInputV1, ...] = field(default=(
        ExecutionScienceUnavailableInputV1.NATIVE_QUEUE_HISTORY,
        ExecutionScienceUnavailableInputV1.ACCEPTED_MARKET_FILL_MODEL,
    ), init=False)

    @property
    def cohort_unavailable_reason(self) -> ExecutionFillCohortFailureV1:
        return ExecutionFillCohortFailureV1.SOFTWARE_CONFORMANCE_ONLY

    def __post_init__(self) -> None:
        _require(type(self.context) is ExecutionScienceConformanceContextV1, "LP05 original local context required")
        payload = self.context.payload
        fit = self.local_fit
        _require(
            type(fit) is ExecutionFillFitV1 and fit.no_order_authority is True
            and fit.support_quantum == Decimal(payload.support_quantum_text)
            and fit.support_quanta == payload.support_quanta
            and tuple(row.horizon_ns for row in fit.horizons) == payload.horizons_ns
            and tuple(ref for ref, _ in fit.episode_refs) == tuple(sorted(payload.episode_ids)),
            "LP05 fit does not match the signed support, horizon or episode scope",
        )


@dataclass(frozen=True, slots=True)
class ExecutionTCAConformanceV1:
    context: ExecutionScienceConformanceContextV1
    unavailable_inputs: tuple[ExecutionScienceUnavailableInputV1, ...] = field(default=(
        ExecutionScienceUnavailableInputV1.ORIGINAL_EXECUTION_PRICES,
        ExecutionScienceUnavailableInputV1.ORIGINAL_EXECUTABLE_BENCHMARKS,
        ExecutionScienceUnavailableInputV1.EFFECTIVE_FEES_AND_REBATES,
        ExecutionScienceUnavailableInputV1.ACCEPTED_IMPACT_SURFACE,
    ), init=False)


@dataclass(frozen=True, slots=True)
class ExecutionCapacityConformanceV1:
    context: ExecutionScienceConformanceContextV1
    unavailable_inputs: tuple[ExecutionScienceUnavailableInputV1, ...] = field(default=(
        ExecutionScienceUnavailableInputV1.ADMITTED_CAPACITY_GRID_AND_LIMITS,
        ExecutionScienceUnavailableInputV1.ACCEPTED_FILL_COST_AND_FLOW_BOUNDS,
    ), init=False)
    largest_feasible_quanta: None = field(default=None, init=False)
    executable_quantity_quanta: int = field(default=0, init=False)


class ExecutionScienceAbstentionRouteV1(StrEnum):
    # Declaration order is the frozen ES-ABSTAIN-001 through ES-ABSTAIN-013 precedence.
    INVALID_CONTRACT = "ABSTAIN_INVALID_CONTRACT"
    PROFILE_EXCLUDED = "NO_TRADE_PROFILE_EXCLUDED"
    SOURCE_INVALID = "ABSTAIN_SOURCE_INVALID"
    VENUE_SEMANTICS = "ABSTAIN_VENUE_SEMANTICS"
    PIT_SEQUENCE = "ABSTAIN_PIT_SEQUENCE"
    FEATURE_INVALID = "ABSTAIN_FEATURE_INVALID"
    MODEL_INVALID = "ABSTAIN_MODEL_INVALID"
    INSUFFICIENT_EVIDENCE = "ABSTAIN_INSUFFICIENT_EVIDENCE"
    CALIBRATION_DRIFT = "ABSTAIN_CALIBRATION_DRIFT"
    UNCERTAINTY = "ABSTAIN_UNCERTAINTY"
    INVARIANT = "ABSTAIN_INVARIANT"
    RESOURCE = "ABSTAIN_RESOURCE"
    CAPACITY_ZERO = "NO_TRADE_ZERO_CAPACITY"


class ExecutionScienceGateStateV1(StrEnum):
    PASSED = "PASSED"
    REQUIRED_INPUT_UNAVAILABLE = "REQUIRED_INPUT_UNAVAILABLE"
    FAILED = "FAILED"
    UNEVALUATED = "UNEVALUATED"


@dataclass(frozen=True, slots=True)
class ExecutionModelAbstentionV1:
    context: ExecutionScienceConformanceContextV1
    market_use_checks: tuple[tuple[ExecutionScienceAbstentionRouteV1, ExecutionScienceGateStateV1], ...]
    blockers: tuple[ExecutionScienceAbstentionRouteV1, ...] = field(init=False)

    def __post_init__(self) -> None:
        _require(
            type(self.market_use_checks) is tuple and all(
                type(row) is tuple and len(row) == 2 and type(row[0]) is ExecutionScienceAbstentionRouteV1
                and type(row[1]) is ExecutionScienceGateStateV1 for row in self.market_use_checks
            ) and tuple(route for route, _ in self.market_use_checks) == tuple(ExecutionScienceAbstentionRouteV1),
            "LP05 abstention checks must cover the complete ordered precedence table",
        )
        blockers = tuple(route for route, state in self.market_use_checks if state in (
            ExecutionScienceGateStateV1.REQUIRED_INPUT_UNAVAILABLE, ExecutionScienceGateStateV1.FAILED,
        ))
        _require(bool(blockers), "LP05 local assessment cannot admit market use")
        object.__setattr__(self, "blockers", blockers)

    @property
    def terminal_route(self) -> ExecutionScienceAbstentionRouteV1:
        return self.blockers[0]


@dataclass(frozen=True, slots=True)
class ExecutionScienceConformanceAssessmentV1:
    """Private abstention with local diagnostics. No market pack was assembled or published."""

    context: ExecutionScienceConformanceContextV1
    fill_and_queue: ExecutionFillQueueConformanceV1
    tca_and_markout: ExecutionTCAConformanceV1
    capacity_frontier: ExecutionCapacityConformanceV1
    abstention: ExecutionModelAbstentionV1

    def __post_init__(self) -> None:
        _require(
            type(self.context) is ExecutionScienceConformanceContextV1 and all(
                type(child) is expected and child.context is self.context for child, expected in (
                    (self.fill_and_queue, ExecutionFillQueueConformanceV1),
                    (self.tca_and_markout, ExecutionTCAConformanceV1),
                    (self.capacity_frontier, ExecutionCapacityConformanceV1),
                    (self.abstention, ExecutionModelAbstentionV1),
                )
            ),
            "LP05 conformance assessment requires four scoped children in the same original context",
        )


def _execution_science_market_abstention_v1(
    context: ExecutionScienceConformanceContextV1,
) -> ExecutionModelAbstentionV1:
    _require(type(context) is ExecutionScienceConformanceContextV1, "LP05 original local context required")
    route = ExecutionScienceAbstentionRouteV1
    state = ExecutionScienceGateStateV1
    # Source/scope pass for the local computation only. These rows assess market-use prerequisites.
    checks = (
        (route.INVALID_CONTRACT, state.PASSED),
        (route.PROFILE_EXCLUDED, state.PASSED),
        (route.SOURCE_INVALID, state.REQUIRED_INPUT_UNAVAILABLE),
        (route.VENUE_SEMANTICS, state.REQUIRED_INPUT_UNAVAILABLE),
        (route.PIT_SEQUENCE, state.REQUIRED_INPUT_UNAVAILABLE),
        (route.FEATURE_INVALID, state.REQUIRED_INPUT_UNAVAILABLE),
        (route.MODEL_INVALID, state.REQUIRED_INPUT_UNAVAILABLE),
        (route.INSUFFICIENT_EVIDENCE, state.REQUIRED_INPUT_UNAVAILABLE),
        (route.CALIBRATION_DRIFT, state.UNEVALUATED),
        (route.UNCERTAINTY, state.REQUIRED_INPUT_UNAVAILABLE),
        (route.INVARIANT, state.UNEVALUATED),
        (route.RESOURCE, state.REQUIRED_INPUT_UNAVAILABLE),
        (route.CAPACITY_ZERO, state.UNEVALUATED),
    )
    return ExecutionModelAbstentionV1(context, checks)


def _assess_execution_science_conformance_v1(
    context: ExecutionScienceConformanceContextV1, fit: ExecutionFillFitV1,
) -> ExecutionScienceConformanceAssessmentV1:
    return ExecutionScienceConformanceAssessmentV1(
        context=context, fill_and_queue=ExecutionFillQueueConformanceV1(context, fit),
        tca_and_markout=ExecutionTCAConformanceV1(context), capacity_frontier=ExecutionCapacityConformanceV1(context),
        abstention=_execution_science_market_abstention_v1(context),
    )


@dataclass(slots=True)
class _WorkBudget:
    remaining: int
    charge_exact_operands: bool = False

    def __post_init__(self) -> None:
        _require(_integer(self.remaining) and self.remaining > 0, "positive explicit fill work limit required")

    def charge(self, work: int) -> None:
        if work > self.remaining:
            raise ContractValidationError(ReasonCode.BUDGET_EXCEEDED, "execution fill work limit exceeded")
        self.remaining -= work

    def charge_fraction_operation(self, left: Fraction, right: Fraction) -> None:
        if self.charge_exact_operands:
            left_words = 1 + (left.numerator.bit_length() + left.denominator.bit_length()) // 64
            right_words = 1 + (right.numerator.bit_length() + right.denominator.bit_length()) // 64
            self.charge(left_words * right_words)


def _require(condition: bool, detail: str) -> None:
    if not condition:
        raise ContractValidationError(ReasonCode.INVALID_CONTRACT, detail)


def _integer(value: object) -> bool:
    return type(value) is int and 0 <= value <= _MAX_EXACT_INTEGER


def _ordered_integers(values: object) -> bool:
    return (
        type(values) is tuple and bool(values)
        and all(_integer(value) for value in values)
        and all(left < right for left, right in zip(values, values[1:]))
    )


def _check_grid(support_quantum, support_quanta, horizons_ns, budget) -> Fraction:
    _require(type(support_quanta) is tuple and type(horizons_ns) is tuple, "exact tuple grids required")
    budget.charge(len(support_quanta) + len(horizons_ns))
    _require(
        _ordered_integers(support_quanta) and len(support_quanta) >= 2 and support_quanta[0] == 0,
        "quantity support must be ordered unique quanta beginning at zero and ending at requested quantity",
    )
    _require(_ordered_integers(horizons_ns), "explicit ordered unique nonnegative fill horizons required")
    quantum = _native_bounded_decimal(support_quantum)
    _require(quantum > 0, "quantity quantum must be positive")
    return Fraction(quantum)


def _legal_transition(source: _FillState, target: _FillState, requested: int) -> bool:
    filled, terminal = source
    next_filled, next_terminal = target
    return (
        not terminal
        and next_filled >= filled
        and (next_filled > filled or next_terminal)
        and (next_filled < requested or next_terminal)
    )


def _state(value: object, support: set[int], requested: int) -> bool:
    return (
        type(value) is tuple and len(value) == 2
        and _integer(value[0]) and value[0] in support
        and type(value[1]) is bool and (value[0] < requested or value[1])
    )


def _checked_risk_counts(values, support, requested, budget) -> Counter[_FillState]:
    _require(type(values) is tuple, "risk and censor counts must be exact tuples")
    budget.charge(len(values))
    result = Counter()
    for row in values:
        _require(type(row) is tuple and len(row) == 2, "invalid risk or censor count row")
        state, count = row
        _require(
            _state(state, support, requested) and not state[1] and _integer(count) and count > 0
            and state not in result,
            "invalid, absorbing, or duplicate risk or censor count",
        )
        result[state] = count
    return result


def _advance_risk(
    at_risk: Counter[_FillState],
    transitions: _Transitions,
    censored: Counter[_FillState],
) -> Counter[_FillState]:
    next_risk = at_risk.copy()
    for source, target, count in transitions:
        next_risk[source] -= count
        if not target[1]:
            next_risk[target] += count
    next_risk.subtract(censored)
    _require(all(count >= 0 for count in next_risk.values()), "censor counts exceed remaining observed risk")
    return +next_risk


def _read_transitions(rows, at_risk, support, requested, budget) -> _Transitions:
    _require(type(rows) is tuple, "transition counts must be an exact tuple")
    budget.charge(len(rows))
    departures: Counter[_FillState] = Counter()
    seen: set[tuple[_FillState, _FillState]] = set()
    for row in rows:
        _require(type(row) is tuple and len(row) == 3, "invalid transition count row")
        source, target, count = row
        _require(
            _state(source, support, requested) and _state(target, support, requested)
            and _legal_transition(source, target, requested) and _integer(count) and count > 0
            and (source, target) not in seen,
            "invalid or duplicate fill transition count",
        )
        seen.add((source, target))
        departures[source] += count
        _require(departures[source] <= at_risk[source], "transition counts exceed the pre-event risk set")
    return rows


def _project_horizon(horizon_ns, support_quanta, quantum, probabilities, budget) -> ExecutionFillHorizonV1:
    quantity_masses = dict.fromkeys(support_quanta, _ZERO)
    for (quantity, _terminal), mass in probabilities.items():
        budget.charge_fraction_operation(quantity_masses[quantity], mass)
        quantity_masses[quantity] += mass
    pmf = tuple(quantity_masses.items())
    expected = _ZERO
    for quantity, mass in pmf:
        budget.charge_fraction_operation(Fraction(quantity), mass)
        contribution = quantity * mass
        budget.charge_fraction_operation(expected, contribution)
        expected += contribution
    budget.charge_fraction_operation(quantum, expected)
    return ExecutionFillHorizonV1(
        horizon_ns=horizon_ns,
        state_masses=tuple(
            ((quantity, terminal), probabilities.get((quantity, terminal), _ZERO))
            for quantity in support_quanta for terminal in (False, True)
            if terminal or quantity != support_quanta[-1]
        ),
        quantity_pmf=pmf,
        any_fill=_ONE - pmf[0][1],
        complete_fill=pmf[-1][1],
        expected_quantity=quantum * expected,
    )


def _replay_risk_rows(risk_rows, support_quanta, horizons_ns, quantum, budget):
    _require(type(risk_rows) is tuple and bool(risk_rows), "saved risk rows required")
    budget.charge(len(risk_rows))
    support = set(support_quanta)
    requested = support_quanta[-1]
    horizons = set(horizons_ns)
    probabilities = {_INITIAL_STATE: _ONE}
    current_risk: Counter[_FillState] | None = None
    outputs = []
    previous_t = -1
    for row in risk_rows:
        _require(
            type(row) is ExecutionFillRiskRowV1 and _integer(row.time_ns)
            and previous_t < row.time_ns <= horizons_ns[-1],
            "risk-row times must be exact, strictly ordered, and within the exported horizons",
        )
        at_risk = _checked_risk_counts(row.at_risk, support, requested, budget)
        if current_risk is None:
            _require(set(at_risk) == {_INITIAL_STATE}, "all episodes must enter observation at the order anchor")
            budget.charge(at_risk[_INITIAL_STATE])
            current_risk = at_risk
        _require(at_risk == current_risk, "saved risk sets do not reconcile after transitions and censors")
        budget.charge(len(probabilities))
        # Follow-up supports intervals between rows. The current left-risk set
        # includes censors tied with the right endpoint. Absorbed mass needs
        # no risk set, even at a horizon past every observed order.
        if any(not terminal and (quantity, terminal) not in at_risk
               for quantity, terminal in probabilities):
            raise ContractValidationError(
                ReasonCode.EVIDENCE_INPUT_UNAVAILABLE, "reachable working state lacks observed follow-up",
            )

        transitions = _read_transitions(row.transitions, at_risk, support, requested, budget)
        censored = _checked_risk_counts(row.censored, support, requested, budget)
        next_masses = probabilities.copy()
        for source, target, count in transitions:
            mass = probabilities.get(source, _ZERO)
            budget.charge(1 + (mass.numerator.bit_length() + mass.denominator.bit_length()) // 64)
            hazard = Fraction(count, at_risk[source])
            budget.charge_fraction_operation(mass, hazard)
            moving = mass * hazard
            source_mass, target_mass = next_masses.get(source, _ZERO), next_masses.get(target, _ZERO)
            budget.charge_fraction_operation(source_mass, moving)
            budget.charge_fraction_operation(target_mass, moving)
            next_masses[source] = source_mass - moving
            next_masses[target] = target_mass + moving
        probabilities = {state: mass for state, mass in next_masses.items() if mass}
        total = _ZERO
        for mass in probabilities.values():
            budget.charge_fraction_operation(total, mass)
            total += mass
        _require(
            total == _ONE and all(mass > 0 for mass in probabilities.values()),
            "fill state probability mass must remain nonnegative and sum to one",
        )

        if row.time_ns in horizons:
            budget.charge(3 * len(support_quanta) + len(probabilities))
            outputs.append(_project_horizon(row.time_ns, support_quanta, quantum, probabilities, budget))
        # Events at this instant contribute to the product integral before removals.
        current_risk = _advance_risk(at_risk, transitions, censored)
        previous_t = row.time_ns
    _require(tuple(output.horizon_ns for output in outputs) == horizons_ns, "saved risk rows omit a horizon")
    return tuple(outputs)


def replay_execution_fill_counts_v1(
    *, support_quantum: Decimal, support_quanta: tuple[int, ...], horizons_ns: tuple[int, ...],
    risk_rows: tuple[ExecutionFillRiskRowV1, ...], maximum_work: int,
) -> tuple[ExecutionFillHorizonV1, ...]:
    """Recompute the exact horizon outputs from the saved left-risk sets and transitions."""
    budget = _WorkBudget(maximum_work)
    quantum = _check_grid(support_quantum, support_quanta, horizons_ns, budget)
    return _replay_risk_rows(risk_rows, support_quanta, horizons_ns, quantum, budget)


def fit_execution_fill_quantities_v1(
    *, episodes: tuple[ExecutionFillEpisodeV1, ...], support_quantum: Decimal,
    support_quanta: tuple[int, ...], horizons_ns: tuple[int, ...], maximum_work: int,
) -> ExecutionFillFitV1:
    """Compute an exact fill distribution from already-admitted observation shapes.

    The caller owns scope, episode completeness, chronological folds, calibration and
    use limits. This kernel computes on data passed to it and cannot establish those facts.
    """
    return _fit_execution_fill_quantities_v1(
        episodes=episodes, support_quantum=support_quantum, support_quanta=support_quanta,
        horizons_ns=horizons_ns, budget=_WorkBudget(maximum_work),
    )


def _fit_execution_fill_quantities_v1(*, episodes, support_quantum, support_quanta, horizons_ns, budget):
    quantum = _check_grid(support_quantum, support_quanta, horizons_ns, budget)
    _require(type(episodes) is tuple and bool(episodes), "nonempty exact observed episode tuple required")
    budget.charge(len(episodes))
    support = set(support_quanta)
    requested = support_quanta[-1]
    last_horizon = horizons_ns[-1]
    episode_refs = {}
    events_by_time: dict[int, Counter[tuple[_FillState, _FillState]]] = {}
    censors_by_time: dict[int, Counter[_FillState]] = {}

    for episode in episodes:
        _require(
            type(episode) is ExecutionFillEpisodeV1 and _integer(episode.observed_until_ns)
            and type(episode.events) is tuple,
            "episode requires an exact observed-through clock and immutable events",
        )
        _require(all(type(ref) is str and 0 < len(ref) <= 256 for ref in (episode.episode_id, episode.cluster_id)),
                 "episode and dependence-component references are required")
        episode_id = _native_ident(episode.episode_id)
        _require(episode_id not in episode_refs, "duplicate execution fill episode")
        episode_refs[episode_id] = _native_ident(episode.cluster_id)
        budget.charge(len(episode.events))

        previous_t = -1
        current = _INITIAL_STATE
        for event in episode.events:
            _require(
                type(event) is ExecutionFillEventV1 and _integer(event.time_ns)
                and previous_t < event.time_ns <= episode.observed_until_ns,
                "event times must be exact, ordered and within continuous observation",
            )
            target = (event.cumulative_filled_quanta, event.terminal)
            _require(
                _state(target, support, requested) and _legal_transition(current, target, requested),
                "illegal cumulative fill transition or reopened terminal remainder",
            )
            if event.time_ns <= last_horizon:
                events_by_time.setdefault(event.time_ns, Counter())[(current, target)] += 1
            previous_t = event.time_ns
            current = target
        if not current[1] and episode.observed_until_ns <= last_horizon:
            censors_by_time.setdefault(episode.observed_until_ns, Counter())[current] += 1

    times = set(horizons_ns) | events_by_time.keys() | censors_by_time.keys()
    budget.charge(len(times) * len(times).bit_length())
    at_risk = Counter({_INITIAL_STATE: len(episodes)})
    risk_rows = []
    for time_ns in sorted(times):
        transitions = events_by_time.get(time_ns, {})
        censored = censors_by_time.get(time_ns, Counter())
        budget.charge(len(at_risk) + len(transitions) + len(censored))
        row = ExecutionFillRiskRowV1(
            time_ns=time_ns,
            at_risk=tuple(sorted(at_risk.items())),
            transitions=tuple((source, target, count) for (source, target), count in sorted(transitions.items())),
            censored=tuple(sorted(censored.items())),
        )
        risk_rows.append(row)
        at_risk = _advance_risk(at_risk, row.transitions, censored)
    rows = tuple(risk_rows)
    outputs = _replay_risk_rows(rows, support_quanta, horizons_ns, quantum, budget)
    return ExecutionFillFitV1(support_quantum, support_quanta, tuple(sorted(episode_refs.items())), rows, outputs)


class ExecutionFillCohortFailureV1(StrEnum):
    SOFTWARE_CONFORMANCE_ONLY = "SOFTWARE_CONFORMANCE_ONLY"
    INCOMPLETE_DEPENDENCE_LINEAGE = "INCOMPLETE_DEPENDENCE_LINEAGE"
    DEPENDENCE_CROSSES_SPLIT = "DEPENDENCE_CROSSES_SPLIT"
    INCONSISTENT_DEPENDENCE_COMPONENT = "INCONSISTENT_DEPENDENCE_COMPONENT"
    INSUFFICIENT_OPPORTUNITIES = "INSUFFICIENT_OPPORTUNITIES"
    INSUFFICIENT_MATURE_CALIBRATION = "INSUFFICIENT_MATURE_CALIBRATION"
    INSUFFICIENT_POSITIVES = "INSUFFICIENT_POSITIVES"
    INSUFFICIENT_NEGATIVES = "INSUFFICIENT_NEGATIVES"
    INSUFFICIENT_COMPONENTS = "INSUFFICIENT_COMPONENTS"
    INSUFFICIENT_MARKETS = "INSUFFICIENT_MARKETS"


@dataclass(frozen=True, slots=True)
class ExecutionFillCohortFreezeV1:
    """Original preregistration and complete captured roster supplied by the offline owner."""

    input_lock_ref: str
    freeze_ref: str
    stratum_ref: str
    policy_frozen_at_ns: int
    evaluation_cutoff_ns: int
    roster_locked_at_ns: int
    maximum_label_horizon_ns: int
    spillover_ns: int
    support_quantum: Decimal
    support_quanta: tuple[int, ...]
    locked_episode_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ExecutionFillCohortObservationV1:
    """One original episode and its owner-supplied availability and dependence lineage."""

    episode: ExecutionFillEpisodeV1
    stratum_ref: str
    market_ref: str
    settlement_event_ref: str
    release_revision_refs: tuple[str, ...]
    parent_intent_ref_or_none: str | None
    anchor_ns: int
    lineage_available_at_ns: int
    available_at_ns: int


@dataclass(frozen=True, slots=True)
class ExecutionFillSplitSupportV1:
    episode_refs: tuple[tuple[str, str], ...]
    mature_episode_refs: tuple[tuple[str, str], ...]
    positive_count: int
    negative_count: int
    right_censored_count: int
    dependence_component_count: int
    market_count: int
    failures: tuple[ExecutionFillCohortFailureV1, ...]


@dataclass(frozen=True, slots=True)
class ExecutionFillCohortFoldV1:
    origin_ns: int
    fit_window_ns: tuple[int, int]
    calibration_window_ns: tuple[int, int]
    fit: ExecutionFillSplitSupportV1
    calibration: ExecutionFillSplitSupportV1
    embargoed_episode_refs: tuple[str, ...]
    immature_episode_refs: tuple[str, ...]
    censored_calibration_episode_refs: tuple[str, ...]
    dependence_failures: tuple[ExecutionFillCohortFailureV1, ...]
    blocked_dependence_episode_refs: tuple[str, ...]
    late_lineage_episode_refs: tuple[str, ...]
    late_fit_lineage_episode_refs: tuple[str, ...]
    future_anchor_count: int


@dataclass(frozen=True, slots=True)
class ExecutionFillCohortPreparationV1:
    """Chronological split and support evidence. This does not grant source or model use."""

    freeze: ExecutionFillCohortFreezeV1
    horizons_ns: tuple[int, ...]
    embargo_ns: int
    folds: tuple[ExecutionFillCohortFoldV1, ...]
    cohort_input_sha256: str

    @property
    def support_ready(self) -> bool:
        return len(self.folds) == 5 and all(
            not (fold.fit.failures or fold.calibration.failures or fold.dependence_failures) for fold in self.folds
        )


def _execution_cohort_components_v1(rows, *, cutoff_ns):
    """Join overlapping intervals and each independent category of original lineage."""
    parents = list(range(len(rows)))
    sizes = [1] * len(rows)

    def root(index):
        while index != parents[index]:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def join(left, right):
        left, right = root(left), root(right)
        if left != right:
            if sizes[left] < sizes[right]:
                left, right = right, left
            parents[right] = left
            sizes[left] += sizes[right]

    key_roots = {}
    interval_end, interval_owner = -1, 0
    for index, row in enumerate(rows):
        end = min(row.available_at_ns, cutoff_ns)
        if row.anchor_ns <= interval_end:
            join(index, interval_owner)
        if end > interval_end:
            interval_end, interval_owner = end, index
        references = (
            ("component", row.episode.cluster_id), ("settlement", row.settlement_event_ref),
            *(("release", ref) for ref in row.release_revision_refs),
        )
        if row.parent_intent_ref_or_none is not None:
            references += (("parent", row.parent_intent_ref_or_none),)
        for ref in references:
            join(index, key_roots.setdefault(ref, index))

    components = {}
    for index, row in enumerate(rows):
        components.setdefault(root(index), []).append(row)
    return tuple(components.values())


def _execution_cohort_outcome_v1(row, *, support, requested, horizon_ns, budget):
    """A censor can support estimation without supplying a negative or complete label."""
    episode = row.episode
    _require(type(episode.events) is tuple and _integer(episode.observed_until_ns)
             and row.anchor_ns + episode.observed_until_ns <= row.available_at_ns,
             "execution cohort needs exact coverage and label availability")
    budget.charge(len(episode.events))
    latest_time, latest_state, at_horizon = -1, _INITIAL_STATE, _INITIAL_STATE
    for event in episode.events:
        _require(type(event) is ExecutionFillEventV1 and _integer(event.time_ns)
                 and latest_time < event.time_ns <= episode.observed_until_ns,
                 "execution cohort transitions must be exact and observed in order")
        target = (event.cumulative_filled_quanta, event.terminal)
        _require(_state(target, support, requested) and _legal_transition(latest_state, target, requested),
                 "execution cohort contains an impossible cumulative fill transition")
        latest_time, latest_state = event.time_ns, target
        if event.time_ns <= horizon_ns:
            at_horizon = target
    if latest_state[1]:
        _require(latest_time == episode.observed_until_ns, "terminal episode coverage must end at its terminal event")
    quantity, terminal = at_horizon
    mature = terminal or episode.observed_until_ns >= horizon_ns
    return quantity > 0, quantity == 0 and mature, mature


def _execution_split_support_v1(rows, *, calibration_role):
    scope = ExecutionFillCohortFailureV1
    mature_rows = tuple((row, outcome) for row, outcome in rows if outcome[2])
    support_rows = mature_rows if calibration_role else rows
    refs = tuple(sorted((row.episode.episode_id, row.episode.cluster_id) for row, _ in rows))
    mature_refs = tuple(sorted((row.episode.episode_id, row.episode.cluster_id) for row, _ in mature_rows))
    positives = sum(outcome[0] for _, outcome in support_rows)
    negatives = sum(outcome[1] for _, outcome in support_rows)
    components = len({row.episode.cluster_id for row, _ in support_rows})
    markets = len({row.market_ref for row, _ in support_rows})
    failures = tuple(reason for passed, reason in (
        (len(rows) >= (1000 if calibration_role else 2000), scope.INSUFFICIENT_OPPORTUNITIES),
        (not calibration_role or len(mature_rows) >= 1000, scope.INSUFFICIENT_MATURE_CALIBRATION),
        (positives >= 100, scope.INSUFFICIENT_POSITIVES), (negatives >= 100, scope.INSUFFICIENT_NEGATIVES),
        (components >= 20, scope.INSUFFICIENT_COMPONENTS), (markets >= 10, scope.INSUFFICIENT_MARKETS),
    ) if not passed)
    return ExecutionFillSplitSupportV1(refs, mature_refs, positives, negatives, len(rows) - len(mature_rows),
                                       components, markets, failures)


def _prepare_execution_fill_cohort_fold_v1(rows, *, origin_ns, embargo_ns, support, requested, budget):
    calibration_start = origin_ns - 30 * _UTC_DAY_NS
    fit_start = calibration_start - 180 * _UTC_DAY_NS
    prefix = tuple(row for row in rows if row.anchor_ns < origin_ns)
    budget.charge(len(prefix))
    late_lineage = tuple(row.episode.episode_id for row in prefix if row.lineage_available_at_ns >= origin_ns)
    known_prefix = tuple(row for row in prefix if row.lineage_available_at_ns < origin_ns)
    budget.charge(sum(4 + len(row.release_revision_refs) for row in known_prefix))
    fit, calibration, embargoed, immature, censored_calibration, blocked_dependence = [], [], [], [], [], []
    late_fit_lineage = []
    dependence_failures = set()
    failure = ExecutionFillCohortFailureV1
    if late_lineage:
        dependence_failures.add(failure.INCOMPLETE_DEPENDENCE_LINEAGE)
    # Future anchors are excluded. Older records can still connect in-window records.
    for component in _execution_cohort_components_v1(known_prefix, cutoff_ns=origin_ns):
        selected = tuple(row for row in component if row.anchor_ns >= fit_start)
        if not selected:
            continue
        calibration_role = selected[0].anchor_ns >= calibration_start
        reasons = set()
        if len({row.episode.cluster_id for row in component}) != 1:
            reasons.add(failure.INCONSISTENT_DEPENDENCE_COMPONENT)
        if any((row.anchor_ns >= calibration_start) != calibration_role for row in selected):
            reasons.add(failure.DEPENDENCE_CROSSES_SPLIT)
        delayed_fit_members = tuple(row.episode.episode_id for row in component
                                    if row.anchor_ns < calibration_start <= row.lineage_available_at_ns)
        late_fit_lineage.extend(delayed_fit_members)
        if reasons or late_lineage:
            dependence_failures.update(reasons)
            blocked_dependence.extend(row.episode.episode_id for row in component)
            continue
        boundary = origin_ns if calibration_role else calibration_start
        if not calibration_role and delayed_fit_members:
            embargoed.extend(row.episode.episode_id for row in selected)
            continue
        if any(row.available_at_ns + embargo_ns > boundary for row in component):
            embargoed.extend(row.episode.episode_id for row in selected)
            immature.extend(row.episode.episode_id for row in component if row.available_at_ns >= boundary)
            continue
        for row in selected:
            outcome = _execution_cohort_outcome_v1(row, support=support, requested=requested,
                                                    horizon_ns=_EXECUTION_FILL_HORIZONS_NS[-1], budget=budget)
            if not calibration_role:
                fit.append((row, outcome))
            else:
                calibration.append((row, outcome))
                if not outcome[2]:
                    censored_calibration.append(row.episode.episode_id)
    return ExecutionFillCohortFoldV1(
        origin_ns, (fit_start, calibration_start), (calibration_start, origin_ns),
        _execution_split_support_v1(fit, calibration_role=False),
        _execution_split_support_v1(calibration, calibration_role=True),
        tuple(sorted(embargoed)), tuple(sorted(immature)), tuple(sorted(censored_calibration)),
        tuple(reason for reason in failure if reason in dependence_failures),
        tuple(sorted(blocked_dependence)), tuple(sorted(late_lineage)), tuple(sorted(late_fit_lineage)),
        len(rows) - len(prefix),
    )


def prepare_execution_fill_cohort_v1(
    *, freeze: ExecutionFillCohortFreezeV1, observations: tuple[ExecutionFillCohortObservationV1, ...], maximum_work: int,
) -> ExecutionFillCohortPreparationV1:
    """Prepare fixed Day-1 inputs from one complete, already-admitted offline cohort.

    The owner authenticates the freeze, episode roster, lineage and clocks before
    calling. Passing support checks does not validate held-out predictions.
    """
    preparation, _ = _prepare_execution_fill_cohort_v1(freeze, observations, _WorkBudget(maximum_work))
    return preparation


def _execution_fill_cohort_digest_v1(freeze, observations, budget):
    """Hash the exact local projection in canonical order without serializing a full cohort."""
    digest = sha256(b"QTT-LP05-EXECUTION-FILL-COHORT-INPUTS-V1\n")

    def append(value):
        digest.update(deterministic_json(value).encode("utf-8"))
        digest.update(b"\n")

    append((freeze.input_lock_ref, freeze.freeze_ref, freeze.stratum_ref, freeze.policy_frozen_at_ns,
            freeze.evaluation_cutoff_ns, freeze.roster_locked_at_ns, freeze.maximum_label_horizon_ns,
            freeze.spillover_ns, freeze.support_quantum, len(freeze.support_quanta), len(observations)))
    for quantity in freeze.support_quanta:
        append(quantity)
    for row in observations:
        episode = row.episode
        _require(type(episode.events) is tuple and _integer(episode.observed_until_ns),
                 "execution cohort must pair exact original episode shapes")
        budget.charge(1 + len(row.release_revision_refs) + len(episode.events))
        append((episode.episode_id, episode.cluster_id, episode.observed_until_ns, row.stratum_ref, row.market_ref,
                row.settlement_event_ref, row.parent_intent_ref_or_none, row.anchor_ns, row.lineage_available_at_ns,
                row.available_at_ns, len(row.release_revision_refs), len(episode.events)))
        for ref in row.release_revision_refs:
            append(ref)
        for event in episode.events:
            _require(type(event) is ExecutionFillEventV1 and _integer(event.time_ns)
                     and _integer(event.cumulative_filled_quanta) and type(event.terminal) is bool,
                     "execution cohort must pair exact original event shapes")
            append((event.time_ns, event.cumulative_filled_quanta, event.terminal))
    return digest.hexdigest()


def _prepare_execution_fill_cohort_v1(freeze, observations, budget):
    _require(type(freeze) is ExecutionFillCohortFreezeV1 and type(observations) is tuple,
             "typed frozen execution cohort and immutable episodes required")
    _require(type(freeze.locked_episode_ids) is tuple and len(freeze.locked_episode_ids) == len(observations)
             and all(type(ref) is str for ref in freeze.locked_episode_ids),
             "execution cohort must contain the complete locked episode roster")
    budget.charge(len(observations) * (6 + len(observations).bit_length()))
    for ref in (freeze.input_lock_ref, freeze.freeze_ref, freeze.stratum_ref):
        _native_ident(ref)
    _check_grid(freeze.support_quantum, freeze.support_quanta, _EXECUTION_FILL_HORIZONS_NS, budget)
    _require(all(_integer(value) for value in (freeze.policy_frozen_at_ns, freeze.evaluation_cutoff_ns,
                                              freeze.roster_locked_at_ns, freeze.maximum_label_horizon_ns,
                                              freeze.spillover_ns)),
             "execution cohort requires exact nonnegative clock and embargo operands")
    origins = tuple(freeze.evaluation_cutoff_ns - offset * 30 * _UTC_DAY_NS for offset in range(4, -1, -1))
    embargo_ns = freeze.maximum_label_horizon_ns + freeze.spillover_ns
    _require(origins[0] >= 210 * _UTC_DAY_NS
             and freeze.policy_frozen_at_ns < origins[0] - 30 * _UTC_DAY_NS,
             "execution cohort eligibility must be frozen before the first calibration window start")
    _require(freeze.evaluation_cutoff_ns <= freeze.roster_locked_at_ns,
             "execution cohort retrospective roster cannot be locked before its evaluation cutoff")
    _require(
        freeze.maximum_label_horizon_ns >= _EXECUTION_FILL_HORIZONS_NS[-1] and _integer(embargo_ns),
        "execution cohort embargo must cover the declared label horizon",
    )

    episode_ids = set()
    for row in observations:
        _require(type(row) is ExecutionFillCohortObservationV1 and type(row.episode) is ExecutionFillEpisodeV1
                 and type(row.stratum_ref) is str and row.stratum_ref == freeze.stratum_ref
                 and _integer(row.anchor_ns) and _integer(row.available_at_ns) and row.anchor_ns <= row.available_at_ns
                 and _integer(row.lineage_available_at_ns)
                 and max(row.lineage_available_at_ns, row.available_at_ns) <= freeze.roster_locked_at_ns
                 and row.anchor_ns < freeze.evaluation_cutoff_ns and type(row.release_revision_refs) is tuple,
                 "execution cohort contains an invalid, future or cross-stratum observation")
        budget.charge(len(row.release_revision_refs))
        for ref in (row.episode.episode_id, row.episode.cluster_id, row.market_ref, row.settlement_event_ref,
                    *row.release_revision_refs):
            _native_ident(ref)
        if row.parent_intent_ref_or_none is not None:
            _native_ident(row.parent_intent_ref_or_none)
        _require(row.episode.episode_id not in episode_ids, "duplicate execution cohort episode")
        episode_ids.add(row.episode.episode_id)
    _require(tuple(sorted(episode_ids)) == freeze.locked_episode_ids,
             "execution cohort must contain the complete locked episode roster")
    ordered = tuple(sorted(observations, key=lambda row: (row.anchor_ns, row.episode.episode_id)))
    cohort_sha256 = _execution_fill_cohort_digest_v1(freeze, ordered, budget)
    support = set(freeze.support_quanta)
    requested = freeze.support_quanta[-1]
    folds = tuple(_prepare_execution_fill_cohort_fold_v1(ordered, origin_ns=origin, embargo_ns=embargo_ns,
                                                         support=support, requested=requested, budget=budget)
                  for origin in origins)
    return ExecutionFillCohortPreparationV1(freeze, _EXECUTION_FILL_HORIZONS_NS, embargo_ns, folds, cohort_sha256), ordered



class ExecutionFillLogLossStateV1(StrEnum):
    FINITE = "FINITE"
    INFINITE = "INFINITE"
    NO_OBSERVED_OUTCOME = "NO_OBSERVED_OUTCOME"


class ExecutionFillLogLossDiagnosticFailureV1(StrEnum):
    DECIMAL34_UNDERFLOW = "DECIMAL34_UNDERFLOW"


@dataclass(frozen=True, slots=True)
class ExecutionFillCalibrationCellV1:
    outcome: _FillState | int
    predicted_mass: Fraction
    observed_count: int
    observed_frequency: Fraction | None


@dataclass(frozen=True, slots=True)
class ExecutionFillProperScoreV1:
    brier: Fraction | None
    log_loss_state: ExecutionFillLogLossStateV1
    log_loss_terms: tuple[tuple[Fraction, int], ...]
    mean_log_loss_nats: Decimal | None
    calibration_cells: tuple[ExecutionFillCalibrationCellV1, ...]
    log_loss_diagnostic_unavailable: ExecutionFillLogLossDiagnosticFailureV1 | None = None


@dataclass(frozen=True, slots=True)
class ExecutionFillHorizonScoreV1:
    horizon_ns: int
    eligible_count: int
    observed_count: int
    observed_state_episode_refs: tuple[tuple[_FillState, tuple[str, ...]], ...]
    censored_episode_refs: tuple[str, ...]
    joint_state: ExecutionFillProperScoreV1
    quantity: ExecutionFillProperScoreV1
    scoring_population: str = field(default="OBSERVED_AT_HORIZON_ONLY", init=False)


@dataclass(frozen=True, slots=True)
class ExecutionFillFoldEvaluationV1:
    origin_ns: int
    fit: ExecutionFillFitV1
    horizon_scores: tuple[ExecutionFillHorizonScoreV1, ...]
    calibration: str = field(default="IDENTITY", init=False)


class ExecutionFillCohortEvaluationFailureV1(StrEnum):
    COHORT_SUPPORT_UNAVAILABLE = "COHORT_SUPPORT_UNAVAILABLE"
    PREDICTION_FOLLOWUP_UNAVAILABLE = "PREDICTION_FOLLOWUP_UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class ExecutionFillCohortEvaluationV1:
    """Fit and held-out diagnostics in the original cell. No validation or use decision."""

    preparation: ExecutionFillCohortPreparationV1
    folds: tuple[ExecutionFillFoldEvaluationV1, ...]
    unavailable_reason: ExecutionFillCohortEvaluationFailureV1 | None = None
    unavailable_origin_ns: int | None = None
    no_effect_flags: NoEffectFlagsV1 = field(default=NO_EFFECTS_V1, init=False)


def _finite_execution_log_loss_v1(terms, *, denominator, budget):
    """Render the exact symbolic log terms as a Decimal34 diagnostic."""
    with localcontext(decimal_context_v1()) as work:
        work.prec = 64
        total = Decimal(0)
        for mass, count in terms:
            budget.charge_fraction_operation(mass, mass)
            n, d = Decimal(mass.numerator), Decimal(mass.denominator)
            if 2 * mass.numerator <= mass.denominator:
                # This difference is at least ln(2). No tiny ratio is rounded
                # to zero before taking its log.
                loss = work.subtract(work.ln(d), work.ln(n))
            else:
                missing = work.divide(mass.denominator - mass.numerator, d)
                if missing < Decimal("1e-25"):
                    # The remainder is below Decimal34 diagnostic precision.
                    # Direct division can round the original ratio to one here.
                    loss = work.add(missing, work.divide(work.multiply(missing, missing), 2))
                else:
                    loss = -work.ln(work.divide(n, d))
            total = work.add(total, work.multiply(count, loss))
        mean = work.divide(total, denominator)
    diagnostic = decimal_context_v1().create_decimal(mean)
    if diagnostic == 0 and any(mass < 1 for mass, _ in terms):
        return None
    return diagnostic


def _execution_proper_score_v1(predicted, counts, *, observed_count, budget):
    budget.charge(len(predicted))
    cells = tuple(
        ExecutionFillCalibrationCellV1(outcome, mass, counts[outcome],
                                       Fraction(counts[outcome], observed_count) if observed_count else None)
        for outcome, mass in predicted
    )
    _require(sum(cell.observed_count for cell in cells) == observed_count,
             "observed execution outcomes must reconcile to the full declared support")
    if not observed_count:
        return ExecutionFillProperScoreV1(None, ExecutionFillLogLossStateV1.NO_OBSERVED_OUTCOME, (), None, cells)

    brier = _ONE
    terms = []
    for cell in cells:
        mass = cell.predicted_mass
        budget.charge_fraction_operation(mass, mass)
        square = mass * mass
        budget.charge_fraction_operation(brier, square)
        brier += square
        if cell.observed_count:
            comparison = Fraction(2 * cell.observed_count, observed_count)
            budget.charge_fraction_operation(mass, comparison)
            contribution = mass * comparison
            budget.charge_fraction_operation(brier, contribution)
            brier -= contribution
            terms.append((mass, cell.observed_count))
    exact_terms = tuple(terms)
    if any(mass == 0 for mass, _ in exact_terms):
        return ExecutionFillProperScoreV1(brier, ExecutionFillLogLossStateV1.INFINITE, exact_terms, None, cells)
    diagnostic = _finite_execution_log_loss_v1(exact_terms, denominator=observed_count, budget=budget)
    return ExecutionFillProperScoreV1(
        brier, ExecutionFillLogLossStateV1.FINITE, exact_terms, diagnostic, cells,
        ExecutionFillLogLossDiagnosticFailureV1.DECIMAL34_UNDERFLOW if diagnostic is None else None,
    )


def _score_execution_fill_fold_v1(fit, *, calibration_refs, episodes_by_id, budget):
    """Score the observed part of each horizon, with no imputation or censor reweighting."""
    budget.charge(len(fit.horizons) * (1 + len(calibration_refs)))
    state_refs_by_horizon = [{} for _ in fit.horizons]
    censored_refs_by_horizon = [[] for _ in fit.horizons]
    for episode_id, _ in calibration_refs:
        episode = episodes_by_id[episode_id]
        budget.charge(len(episode.events))
        current, next_event = _INITIAL_STATE, 0
        for prediction, state_refs, censored_refs in zip(fit.horizons, state_refs_by_horizon, censored_refs_by_horizon,
                                                         strict=True):
            while next_event < len(episode.events) and episode.events[next_event].time_ns <= prediction.horizon_ns:
                event = episode.events[next_event]
                current = (event.cumulative_filled_quanta, event.terminal)
                next_event += 1
            if current[1] or episode.observed_until_ns >= prediction.horizon_ns:
                state_refs.setdefault(current, []).append(episode_id)
            else:
                censored_refs.append(episode_id)

    scores = []
    for prediction, state_refs, censored_refs in zip(fit.horizons, state_refs_by_horizon, censored_refs_by_horizon,
                                                     strict=True):
        budget.charge(len(state_refs) * (1 + len(state_refs).bit_length()) + len(calibration_refs))
        state_counts = Counter({state: len(refs) for state, refs in state_refs.items()})
        quantity_counts = Counter()
        for (quantity, _terminal), count in state_counts.items():
            quantity_counts[quantity] += count
        observed_count = len(calibration_refs) - len(censored_refs)
        scores.append(ExecutionFillHorizonScoreV1(
            horizon_ns=prediction.horizon_ns, eligible_count=len(calibration_refs), observed_count=observed_count,
            observed_state_episode_refs=tuple((state, tuple(state_refs[state])) for state in sorted(state_refs)),
            censored_episode_refs=tuple(censored_refs),
            joint_state=_execution_proper_score_v1(prediction.state_masses, state_counts,
                                                    observed_count=observed_count, budget=budget),
            quantity=_execution_proper_score_v1(prediction.quantity_pmf, quantity_counts,
                                                  observed_count=observed_count, budget=budget),
        ))
    return tuple(scores)


def evaluate_execution_fill_cohort_v1(
    *, preparation: ExecutionFillCohortPreparationV1, observations: tuple[ExecutionFillCohortObservationV1, ...],
    maximum_work: int,
) -> ExecutionFillCohortEvaluationV1:
    """Train and score the selected incumbent on a paired original offline cohort only."""
    _require(type(preparation) is ExecutionFillCohortPreparationV1, "exact execution cohort preparation required")
    budget = _WorkBudget(maximum_work, charge_exact_operands=True)
    rebuilt, ordered = _prepare_execution_fill_cohort_v1(preparation.freeze, observations, budget)
    _require(type(preparation.cohort_input_sha256) is str
             and preparation.cohort_input_sha256 == rebuilt.cohort_input_sha256 and preparation == rebuilt,
             "execution fill evaluation must pair the original cohort bytes and prepared fold roles")
    if not rebuilt.support_ready:
        return ExecutionFillCohortEvaluationV1(rebuilt, (), ExecutionFillCohortEvaluationFailureV1.COHORT_SUPPORT_UNAVAILABLE)

    budget.charge(len(ordered))
    episodes_by_id = {row.episode.episode_id: row.episode for row in ordered}
    outputs = []
    for fold in rebuilt.folds:
        budget.charge(len(fold.fit.episode_refs))
        try:
            fit = _fit_execution_fill_quantities_v1(
                episodes=tuple(episodes_by_id[ref] for ref, _ in fold.fit.episode_refs),
                support_quantum=rebuilt.freeze.support_quantum, support_quanta=rebuilt.freeze.support_quanta,
                horizons_ns=rebuilt.horizons_ns, budget=budget,
            )
        except ContractValidationError as error:
            if error.reason_code is not ReasonCode.EVIDENCE_INPUT_UNAVAILABLE:
                raise
            return ExecutionFillCohortEvaluationV1(rebuilt, (),
                ExecutionFillCohortEvaluationFailureV1.PREDICTION_FOLLOWUP_UNAVAILABLE, fold.origin_ns)
        _require(fit.episode_refs == fold.fit.episode_refs, "fit attempted to change the locked episode roster")
        scores = _score_execution_fill_fold_v1(fit, calibration_refs=fold.calibration.episode_refs,
                                                episodes_by_id=episodes_by_id, budget=budget)
        outputs.append(ExecutionFillFoldEvaluationV1(fold.origin_ns, fit, scores))
    return ExecutionFillCohortEvaluationV1(rebuilt, tuple(outputs))


def advance_execution_queue_interval_v1(
    lower_quanta: int, upper_quanta: int, *,
    proved_ahead_removed_quanta: int, unattributed_canceled_quanta: int,
) -> tuple[int, int]:
    """Project admitted queue bounds without assigning public cancels to queue rank."""
    _require(
        all(_integer(value) for value in (
            lower_quanta, upper_quanta, proved_ahead_removed_quanta, unattributed_canceled_quanta,
        )) and lower_quanta <= upper_quanta,
        "queue requires ordered bounds and exact nonnegative removal quantities",
    )
    return (
        max(0, lower_quanta - proved_ahead_removed_quanta - unattributed_canceled_quanta),
        max(0, upper_quanta - proved_ahead_removed_quanta),
    )


@dataclass(frozen=True, slots=True)
class ExecutionDepthSnapshotV1:
    """Already-admitted, aggregated, YES-oriented executable levels for one book side."""

    liquidity_side: str
    levels: tuple[tuple[Decimal, int], ...]
    observed_at_ns: int
    available_at_ns: int
    valid_until_ns: int


@dataclass(frozen=True, slots=True)
class ExecutionDepthWalkV1:
    fills: tuple[tuple[Decimal, int], ...]
    filled_quanta: int
    residual_quanta: int
    signed_cash: Fraction


def _side_sign(side: str) -> int:
    _require(type(side) is str and side in ("BUY", "SELL"), "execution side must be BUY or SELL")
    return 1 if side == "BUY" else -1


def _require_current_observation(observed_at_ns, available_at_ns, valid_until_ns, as_of_ns) -> None:
    _require(
        all(_integer(value) for value in (observed_at_ns, available_at_ns, valid_until_ns, as_of_ns))
        and observed_at_ns <= available_at_ns < valid_until_ns,
        "execution observation has invalid exact clocks or validity interval",
    )
    if as_of_ns < available_at_ns:
        raise ContractValidationError(ReasonCode.FUTURE_CONTEXT, "execution observation was not available by the cutoff")
    if as_of_ns >= valid_until_ns:
        raise ContractValidationError(ReasonCode.STALE_CONTEXT, "execution observation expired before use")


def walk_execution_depth_v1(
    *, side: str, requested_quanta: int, quantity_quantum: Decimal, limit_price: Decimal,
    arrival_ns: int, snapshot: ExecutionDepthSnapshotV1,
) -> ExecutionDepthWalkV1:
    """Walk already-normalized native depth and project gross conditional cash.

    The input owner establishes source, price grid, currency, and sequence integrity.
    """
    sign = _side_sign(side)
    _require(_integer(requested_quanta) and requested_quanta > 0, "requested quantity must be positive exact quanta")
    quantum = Fraction(_native_bounded_decimal(quantity_quantum))
    limit = Fraction(_native_bounded_decimal(limit_price))
    _require(quantum > 0 and limit >= 0, "execution quantum or price limit is invalid")
    _require(
        type(snapshot) is ExecutionDepthSnapshotV1 and type(snapshot.levels) is tuple
        and type(snapshot.liquidity_side) is str and snapshot.liquidity_side == ("ASK" if sign > 0 else "BID"),
        "an exact executable snapshot on the matching opposite side is required",
    )
    _require_current_observation(snapshot.observed_at_ns, snapshot.available_at_ns, snapshot.valid_until_ns, arrival_ns)
    previous_priority = None
    residual = requested_quanta
    signed_cash = _ZERO
    fills = []
    for level in snapshot.levels:
        _require(type(level) is tuple and len(level) == 2, "invalid price/depth level")
        price, quantity_quanta = level
        exact_price = Fraction(_native_bounded_decimal(price))
        priority = sign * exact_price
        _require(
            exact_price >= 0 and _integer(quantity_quanta) and quantity_quanta > 0
            and (previous_priority is None or previous_priority < priority),
            "depth must have positive size and unique prices in executable order",
        )
        previous_priority = priority
        if residual and priority <= sign * limit:
            take = min(residual, quantity_quanta)
            fills.append((price, take))
            residual -= take
            signed_cash -= sign * take * quantum * exact_price
    return ExecutionDepthWalkV1(tuple(fills), requested_quanta - residual, residual, signed_cash)


@dataclass(frozen=True, slots=True)
class ExecutionImpactObservationV1:
    """An exact matured cost and positive weight with original observation and cluster references."""

    observation_ref: str
    cluster_ref: str
    cost: Decimal
    weight: Decimal


@dataclass(frozen=True, slots=True)
class ExecutionImpactMeanBlockV1:
    """A contiguous half-open span of the original quantity axis."""

    start_index: int
    stop_index: int
    total_weight: Fraction
    weighted_cost: Fraction


@dataclass(frozen=True, slots=True)
class ExecutionImpactMeanFitV1:
    quantity_quanta: tuple[int, ...]
    observations: tuple[ExecutionImpactObservationV1, ...]
    blocks: tuple[ExecutionImpactMeanBlockV1, ...]
    projected_costs: tuple[Fraction, ...]
    nonnegative_magnitude: bool


@dataclass(frozen=True, slots=True)
class ExecutionImpactScopeV1:
    """Fixed venue/instrument/order stratum, PIT scope and units for offline calculations."""

    stratum_ref: str
    source_ref: str
    point_in_time_ref: str
    liquidity_role: str
    horizon_ns: int
    model_version_ref: str
    quantity_quantum: Decimal
    cost_unit_ref: str


@dataclass(frozen=True, slots=True)
class ExecutionImpactCellV1:
    scope: ExecutionImpactScopeV1
    quantity_quanta: int
    participation: Decimal
    observations: tuple[ExecutionImpactObservationV1, ...]


@dataclass(frozen=True, slots=True)
class ExecutionImpactSurfaceV1:
    """Offline ES-PROC-012 diagnostics in quantity, participation, tau order.

    Retains the original observations, declared units, order statistics and shape.
    """

    scope: ExecutionImpactScopeV1
    quantity_quanta: tuple[int, ...]
    participations: tuple[Decimal, ...]
    taus: tuple[Decimal, ...]
    cells: tuple[ExecutionImpactCellV1, ...]
    raw_quantiles: tuple[Decimal, ...]
    shape_envelope: tuple[Decimal, ...]
    _fit_binding: tuple[object, ...] | None = field(default=None, init=False, compare=False, repr=False)

    def _fitted_fields(self) -> tuple[object, ...]:
        return (
            self.scope, self.quantity_quanta, self.participations, self.taus, self.cells,
            self.raw_quantiles, self.shape_envelope,
        )


def _require_impact_work(max_work_units: int, work_units: int) -> None:
    _require(_integer(max_work_units) and max_work_units > 0, "positive explicit impact work limit required")
    if work_units > max_work_units:
        raise ContractValidationError(ReasonCode.BUDGET_EXCEEDED, "execution impact work limit exceeded")


def _impact_weighted_costs(
    observations: tuple[ExecutionImpactObservationV1, ...],
) -> tuple[tuple[Decimal, Fraction], ...]:
    operand_rows = []
    seen = set()
    for row in observations:
        _require(type(row) is ExecutionImpactObservationV1, "exact impact observation required")
        observation_ref = _native_ident(row.observation_ref)
        _native_ident(row.cluster_ref)
        _require(observation_ref not in seen, "duplicate impact observation")
        seen.add(observation_ref)
        cost = _native_bounded_decimal(row.cost)
        weight = _native_bounded_decimal(row.weight)
        _require(weight > 0, "impact observation weight must be positive")
        operand_rows.append((cost, Fraction(weight)))
    return tuple(operand_rows)


def fit_execution_impact_mean_v1(
    *, quantity_quanta: tuple[int, ...], observations: tuple[ExecutionImpactObservationV1, ...],
    max_work_units: int, nonnegative_magnitude: bool = False,
) -> ExecutionImpactMeanFitV1:
    """Project weighted costs on a frozen quantity axis using exact signed PAVA."""
    _require(
        type(quantity_quanta) is tuple and type(observations) is tuple
        and len(quantity_quanta) == len(observations) and type(nonnegative_magnitude) is bool,
        "exact aligned quantity and observation tuples required",
    )
    _require_impact_work(max_work_units, 5 * len(quantity_quanta))
    _require(_ordered_integers(quantity_quanta), "strictly increasing impact quantity axis required")
    blocks: list[ExecutionImpactMeanBlockV1] = []
    for index, (cost, weight) in enumerate(_impact_weighted_costs(observations)):
        blocks.append(ExecutionImpactMeanBlockV1(index, index + 1, weight, weight * Fraction(cost)))
        while len(blocks) > 1:
            left, right = blocks[-2], blocks[-1]
            if left.weighted_cost * right.total_weight <= right.weighted_cost * left.total_weight:
                break
            blocks.pop()
            blocks[-1] = ExecutionImpactMeanBlockV1(
                left.start_index, right.stop_index,
                left.total_weight + right.total_weight, left.weighted_cost + right.weighted_cost,
            )
    projected = []
    for block in blocks:
        mean = block.weighted_cost / block.total_weight
        if nonnegative_magnitude:
            mean = max(_ZERO, mean)
        projected.extend([mean] * (block.stop_index - block.start_index))
    return ExecutionImpactMeanFitV1(quantity_quanta, observations, tuple(blocks), tuple(projected), nonnegative_magnitude)


def _check_execution_impact_scope(scope: ExecutionImpactScopeV1) -> None:
    _require(type(scope) is ExecutionImpactScopeV1, "exact impact scope required")
    for reference in (scope.stratum_ref, scope.source_ref, scope.point_in_time_ref, scope.model_version_ref, scope.cost_unit_ref):
        _native_ident(reference)
    _require(type(scope.liquidity_role) is str and scope.liquidity_role in ("MAKER", "TAKER"), "invalid impact liquidity role")
    _require(_integer(scope.horizon_ns) and scope.horizon_ns > 0, "positive exact impact horizon required")
    _require(_native_bounded_decimal(scope.quantity_quantum) > 0, "positive impact quantity quantum required")


def _impact_decimal_axis(values: tuple[Decimal, ...], *, include_zero: bool) -> tuple[Decimal, ...]:
    checked = tuple(map(_native_bounded_decimal, values))
    _require(
        bool(checked) and (0 <= checked[0] if include_zero else 0 < checked[0]) and checked[-1] <= 1
        and all(left < right for left, right in zip(checked, checked[1:])),
        "impact fractions must be strictly increasing within their admitted unit interval",
    )
    return checked


def _left_impact_quantiles(
    observations: tuple[ExecutionImpactObservationV1, ...], taus: tuple[Fraction, ...],
) -> tuple[Decimal, ...]:
    ordered = sorted(_impact_weighted_costs(observations), key=lambda pair: pair[0])
    total = sum((weight for _, weight in ordered), _ZERO)
    points = iter(ordered)
    cost, cumulative = next(points)
    quantiles = []
    for tau in taus:
        threshold = tau * total
        while cumulative < threshold:
            cost, weight = next(points)
            cumulative += weight
        quantiles.append(cost)
    return tuple(quantiles)


def fit_monotone_impact_surface_v1(
    *, scope: ExecutionImpactScopeV1, quantity_quanta: tuple[int, ...], participations: tuple[Decimal, ...],
    taus: tuple[Decimal, ...], cells: tuple[ExecutionImpactCellV1, ...], max_work_units: int,
) -> ExecutionImpactSurfaceV1:
    """Compute weighted empirical quantiles and their least nondecreasing majorant."""
    _check_execution_impact_scope(scope)
    _require(
        type(quantity_quanta) is tuple and type(participations) is tuple and type(taus) is tuple
        and type(cells) is tuple,
        "exact preregistered impact axes and cell tuple required",
    )
    cell_count = len(quantity_quanta) * len(participations)
    work = len(quantity_quanta) + len(participations) + len(taus) + cell_count * (1 + 5 * len(taus))
    _require_impact_work(max_work_units, work)
    _require(cell_count > 0 and len(cells) == cell_count, "complete impact cell grid required")
    for cell in cells:
        _require(
            type(cell) is ExecutionImpactCellV1 and type(cell.observations) is tuple and bool(cell.observations),
            "exact impact cell with original nonempty observations required",
        )
        count = len(cell.observations)
        # Bound allocation, traversal and sorting work before constructing any grids.
        work += count * (2 + count.bit_length())
        _require_impact_work(max_work_units, work)
    _require(_ordered_integers(quantity_quanta), "strictly increasing impact quantity axis required")
    participations = _impact_decimal_axis(participations, include_zero=True)
    taus = _impact_decimal_axis(taus, include_zero=False)
    exact_taus = tuple(map(Fraction, taus))

    raw: list[Decimal] = []
    envelope: list[Decimal] = []
    participation_stride = len(taus)
    quantity_stride = len(participations) * participation_stride
    for quantity_index, quantity in enumerate(quantity_quanta):
        for participation_index, participation in enumerate(participations):
            cell = cells[quantity_index * len(participations) + participation_index]
            _check_execution_impact_scope(cell.scope)
            _require(
                cell.scope == scope and _integer(cell.quantity_quanta) and cell.quantity_quanta == quantity
                and _native_bounded_decimal(cell.participation) == participation,
                "impact cell must match its exact declared coordinates and scope",
            )
            for tau_index, quantile in enumerate(_left_impact_quantiles(cell.observations, exact_taus)):
                index = len(envelope)
                raw.append(quantile)
                # Every strictly dominated coordinate lies below at least one immediate predecessor.
                upper = quantile
                if quantity_index:
                    upper = max(upper, envelope[index - quantity_stride])
                if participation_index:
                    upper = max(upper, envelope[index - participation_stride])
                if tau_index:
                    upper = max(upper, envelope[index - 1])
                envelope.append(upper)
    surface = ExecutionImpactSurfaceV1(scope, quantity_quanta, participations, taus, cells, tuple(raw), tuple(envelope))
    # Keep the exact immutable inputs and outputs validated by this offline fit.
    object.__setattr__(surface, "_fit_binding", surface._fitted_fields())
    return surface


def read_execution_impact_quantiles_v1(
    *, surface: ExecutionImpactSurfaceV1, scope: ExecutionImpactScopeV1,
    quantity_quanta: int, participation: Decimal, max_work_units: int,
) -> tuple[tuple[Decimal, Decimal], ...]:
    """Read an exact cell of a locally fitted ES-PROC-012 diagnostic in its cost unit."""
    _check_execution_impact_scope(scope)
    _require(type(surface) is ExecutionImpactSurfaceV1, "exact impact surface required")
    binding = surface._fit_binding
    fields = surface._fitted_fields()
    _require(
        type(binding) is tuple and len(binding) == len(fields)
        and all(original is current for original, current in zip(binding, fields)),
        "impact surface must retain its complete offline fit",
    )
    _require(surface.scope == scope, "impact scope mismatch")
    width = len(surface.taus)
    work = len(surface.quantity_quanta) + len(surface.participations) + 2 * width
    _require_impact_work(max_work_units, work)
    participation = _native_bounded_decimal(participation)
    _require(_integer(quantity_quanta), "exact impact quantity required")
    try:
        quantity_index = surface.quantity_quanta.index(quantity_quanta)
        participation_index = surface.participations.index(participation)
    except ValueError as exc:
        raise ContractValidationError(ReasonCode.OUT_OF_DOMAIN, "impact grid cell unsupported") from exc
    start = (quantity_index * len(surface.participations) + participation_index) * width
    return tuple(zip(surface.taus, surface.shape_envelope[start:start + width]))


@dataclass(frozen=True, slots=True)
class ExecutionMarkoutBenchmarkV1:
    price: Decimal
    liquidity_side: str
    executable_quantity: Decimal
    observed_at_ns: int
    available_at_ns: int
    valid_until_ns: int


def project_execution_markout_v1(
    *, side: str, filled_quantity: Decimal, fill_price: Decimal, fill_at_ns: int,
    horizon_ns: int, evaluation_cutoff_ns: int, benchmark: ExecutionMarkoutBenchmarkV1,
) -> Fraction:
    """Return signed adverse markout cash using an executable liquidation touch."""
    sign = _side_sign(side)
    quantity = Fraction(_native_bounded_decimal(filled_quantity))
    price = Fraction(_native_bounded_decimal(fill_price))
    _require(
        quantity > 0 and price >= 0 and _integer(fill_at_ns) and _integer(horizon_ns) and horizon_ns > 0,
        "markout requires an exact positive fill and horizon",
    )
    _require(
        type(benchmark) is ExecutionMarkoutBenchmarkV1 and type(benchmark.liquidity_side) is str
        and benchmark.liquidity_side == ("BID" if sign > 0 else "ASK")
        and benchmark.observed_at_ns == fill_at_ns + horizon_ns,
        "markout requires the selected executable liquidation touch at the requested horizon",
    )
    _require_current_observation(
        benchmark.observed_at_ns, benchmark.available_at_ns, benchmark.valid_until_ns, evaluation_cutoff_ns,
    )
    post_price = Fraction(_native_bounded_decimal(benchmark.price))
    _require(
        post_price >= 0 and Fraction(_native_bounded_decimal(benchmark.executable_quantity)) >= quantity,
        "markout benchmark lacks executable depth for the fill quantity",
    )
    return -sign * quantity * (post_price - price)


def project_execution_shortfall_v1(
    *, side: str, filled_quantity: Decimal, execution_price: Decimal, decision_price: Decimal,
    decomposition: TCADecompositionV1,
) -> Decimal:
    """Bind the existing MATH-32 calculation to one accounting attribution."""
    sign = _side_sign(side)
    quantity, executed, decision = map(
        _native_bounded_decimal, (filled_quantity, execution_price, decision_price),
    )
    _require(quantity >= 0 and executed >= 0 and decision >= 0, "shortfall quantity or price is negative")
    _require(type(decomposition) is TCADecompositionV1, "accounting-owned TCA decomposition required")
    embedded = _ZERO
    explicit = {}
    for name, attribution in decomposition.embedding_attribution:
        amount = Fraction(_native_bounded_decimal(getattr(decomposition, name)))
        if attribution is CostEmbeddingV1.ALREADY_EMBEDDED:
            embedded += amount
        else:
            explicit[name] = amount
    signed_price_cost = sign * Fraction(quantity) * (Fraction(executed) - Fraction(decision))
    explicit_total = sum(explicit.values(), _ZERO)
    if embedded != signed_price_cost or explicit_total != Fraction(decomposition.total_cost):
        raise ContractValidationError(ReasonCode.ACCOUNTING_IMBALANCE, "TCA components fail exact cost reconciliation")
    fees = explicit.pop("fees", _ZERO) + explicit.pop("rebates", _ZERO)
    opportunity_cost = explicit.pop("opportunity_cost", _ZERO)
    with localcontext(decimal_context_v1()):
        result = implementation_shortfall_v1(
            side=side,
            quantity=quantity,
            execution_price=executed,
            decision_price=decision,
            explicit_fees=Decimal(_native_retail_finite_decimal_text_v1(fees)),
            opportunity_cost_unfilled=Decimal(_native_retail_finite_decimal_text_v1(opportunity_cost)),
            other_declared_costs=Decimal(_native_retail_finite_decimal_text_v1(sum(explicit.values(), _ZERO))),
        )
    if Fraction(result) != signed_price_cost + explicit_total:
        raise ContractValidationError(ReasonCode.EVIDENCE_NUMERIC_UNCERTIFIED, "shortfall conversion loses exact cash")
    return result


@dataclass(frozen=True, slots=True)
class ExecutionCapacityPointV1:
    quantity_quanta: int
    fill_lcb_quanta: Decimal | None
    cost_ucb: Decimal | None
    accessible_flow_lcb_quanta: Decimal | None
    available_at_ns: int
    valid_until_ns: int


class ExecutionCapacityReasonV1(StrEnum):
    MISSING_POLICY = "MISSING_POLICY"
    MISSING_BOUNDS = "MISSING_BOUNDS"
    FUTURE_BOUNDS = "FUTURE_BOUNDS"
    STALE_BOUNDS = "STALE_BOUNDS"
    MAXIMUM_QUANTITY = "MAXIMUM_QUANTITY"
    MINIMUM_FILL_LCB = "MINIMUM_FILL_LCB"
    MAXIMUM_COST_UCB = "MAXIMUM_COST_UCB"
    ACCESSIBLE_FLOW_LCB = "ACCESSIBLE_FLOW_LCB"


@dataclass(frozen=True, slots=True)
class ExecutionCapacityV1:
    """Conditional grid result. None denotes unavailable evidence, zero evaluated infeasibility."""

    largest_feasible_quanta: int | None
    gate_reasons: tuple[tuple[int, tuple[ExecutionCapacityReasonV1, ...]], ...]


def evaluate_execution_capacity_v1(
    *, native_grid_quanta: tuple[int, ...], points: tuple[ExecutionCapacityPointV1, ...],
    as_of_ns: int, minimum_fill_lcb_quanta: Decimal | None, maximum_cost_ucb: Decimal | None,
    maximum_quantity_quanta: int | None,
) -> ExecutionCapacityV1:
    """Evaluate the entire admitted grid using supplied bounds and a finite owner policy."""
    _require(
        type(native_grid_quanta) is tuple and 1 <= len(native_grid_quanta) <= 128
        and _ordered_integers(native_grid_quanta) and _integer(as_of_ns),
        "positive-size ordered native capacity grid must have at most 128 unique points",
    )
    _require(
        type(points) is tuple and len(points) <= len(native_grid_quanta),
        "candidate bounds must be an exact tuple within the capacity grid",
    )
    floor = None if minimum_fill_lcb_quanta is None else _native_bounded_decimal(minimum_fill_lcb_quanta)
    ceiling = None if maximum_cost_ucb is None else _native_bounded_decimal(maximum_cost_ucb)
    _require(
        (floor is None or floor >= 0) and (ceiling is None or ceiling >= 0)
        and (maximum_quantity_quanta is None or _integer(maximum_quantity_quanta)),
        "capacity hard limits must be explicit nonnegative values",
    )
    grid = set(native_grid_quanta)
    bounds_by_quantity = {}
    for point in points:
        _require(
            type(point) is ExecutionCapacityPointV1 and _integer(point.quantity_quanta)
            and point.quantity_quanta in grid and point.quantity_quanta not in bounds_by_quantity
            and _integer(point.available_at_ns) and _integer(point.valid_until_ns)
            and point.available_at_ns < point.valid_until_ns,
            "capacity point is off-grid, duplicate, or has invalid evidence clocks",
        )
        bounds_by_quantity[point.quantity_quanta] = point

    missing_policy = floor is None or ceiling is None or maximum_quantity_quanta is None
    unavailable = missing_policy
    largest = 0
    rows = []
    for quantity in native_grid_quanta:
        point = bounds_by_quantity.get(quantity)
        reasons = []
        if missing_policy:
            reasons.append(ExecutionCapacityReasonV1.MISSING_POLICY)
        fill, cost, flow = (None, None, None)
        if point is not None:
            fill, cost, flow = (
                None if value is None else _native_bounded_decimal(value)
                for value in (point.fill_lcb_quanta, point.cost_ucb, point.accessible_flow_lcb_quanta)
            )
            _require(
                (fill is None or 0 <= fill <= quantity) and (flow is None or flow >= 0),
                "capacity lower bounds contradict native quantities",
            )
        if fill is None or cost is None or flow is None:
            unavailable = True
            reasons.append(ExecutionCapacityReasonV1.MISSING_BOUNDS)
        else:
            if as_of_ns < point.available_at_ns:
                unavailable = True
                reasons.append(ExecutionCapacityReasonV1.FUTURE_BOUNDS)
            elif as_of_ns >= point.valid_until_ns:
                unavailable = True
                reasons.append(ExecutionCapacityReasonV1.STALE_BOUNDS)
            else:
                if floor is not None and fill < floor:
                    reasons.append(ExecutionCapacityReasonV1.MINIMUM_FILL_LCB)
                if ceiling is not None and cost > ceiling:
                    reasons.append(ExecutionCapacityReasonV1.MAXIMUM_COST_UCB)
                if quantity > flow:
                    reasons.append(ExecutionCapacityReasonV1.ACCESSIBLE_FLOW_LCB)
        if maximum_quantity_quanta is not None and quantity > maximum_quantity_quanta:
            reasons.append(ExecutionCapacityReasonV1.MAXIMUM_QUANTITY)
        if not reasons:
            largest = quantity
        rows.append((quantity, tuple(reasons)))
    return ExecutionCapacityV1(None if unavailable else largest, tuple(rows))


class ExecutionScienceLocalDispositionV1(StrEnum):
    CONTINUE_NO_EFFECT = "CONTINUE_NO_EFFECT"
    NO_TRADE_ZERO_CAPACITY = "NO_TRADE_ZERO_CAPACITY"
    UNAVAILABLE = "UNAVAILABLE"


class ExecutionScienceActionV1(StrEnum):
    POST_ONLY_MAKE = "POST_ONLY_MAKE"
    MAKE_WITH_SKEW = "MAKE_WITH_SKEW"
    TAKE = "TAKE"
    SPLIT = "SPLIT"
    WAIT = "WAIT"
    CANCEL_REPLACE = "CANCEL_REPLACE"
    WITHDRAW = "WITHDRAW"
    NO_TRADE = "NO_TRADE"
    MAKE = "MAKE"


class ExecutionScienceActionLimitV1(StrEnum):
    NO_POSITIVE_CAPACITY = "NO_POSITIVE_CAPACITY"
    QUOTE_TTL_UNAVAILABLE = "QUOTE_TTL_UNAVAILABLE"
    QUOTE_EXPIRED = "QUOTE_EXPIRED"
    POST_ONLY_WOULD_CROSS = "POST_ONLY_WOULD_CROSS"
    CAPACITY_CELL_UNAVAILABLE = "CAPACITY_CELL_UNAVAILABLE"
    ACTION_POLICY_UNAVAILABLE = "ACTION_POLICY_UNAVAILABLE"
    TAKER_USE_UNAVAILABLE = "TAKER_USE_UNAVAILABLE"
    LIVE_ORDER_UNAVAILABLE = "LIVE_ORDER_UNAVAILABLE"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"
    FRICTION_COMPONENTS_UNAVAILABLE = "FRICTION_COMPONENTS_UNAVAILABLE"
    RATE_BUDGET_UNAVAILABLE = "RATE_BUDGET_UNAVAILABLE"
    SHOCK_POLICY_UNAVAILABLE = "SHOCK_POLICY_UNAVAILABLE"
    SHOCK_WITHDRAWAL_ACTIVE = "SHOCK_WITHDRAWAL_ACTIVE"
    SHOCK_EXPOSURE_LIMIT = "SHOCK_EXPOSURE_LIMIT"
    LEG_SYNCHRONIZATION_UNAVAILABLE = "LEG_SYNCHRONIZATION_UNAVAILABLE"
    INVENTORY_LIMIT = "INVENTORY_LIMIT"
    VENUE_TRADING_PAUSED = "VENUE_TRADING_PAUSED"
    VENUE_EXCHANGE_PAUSED = "VENUE_EXCHANGE_PAUSED"
    MAKER_QUEUE_UNAVAILABLE = "MAKER_QUEUE_UNAVAILABLE"
    RATE_BUDGET_EXHAUSTED = "RATE_BUDGET_EXHAUSTED"


@dataclass(frozen=True, slots=True)
class ExecutionScienceContextV1:
    """Immutable input identity of the signed, committed execution example."""

    source: ExecutionScienceConformanceContextV1
    order_ref: str
    venue_version_ref: str
    feature_version_ref: str
    model_version_ref: str
    currency: str
    price_tick: Decimal
    decision_ns: int
    arrival_ns: int
    audit_cutoff_ns: int

    def __post_init__(self) -> None:
        _require(type(self.source) is ExecutionScienceConformanceContextV1,
                 "execution science requires the original local source context")
        for ref in (self.order_ref, self.venue_version_ref, self.feature_version_ref, self.model_version_ref):
            _native_ident(ref)
        _require(
            type(self.currency) is str and self.currency == "USD"
            and type(self.price_tick) is Decimal and _native_bounded_decimal(self.price_tick) > 0
            and all(_integer(clock) for clock in (self.decision_ns, self.arrival_ns, self.audit_cutoff_ns))
            and self.decision_ns < self.arrival_ns <= self.source.payload.capture_cutoff_wall_ns
            and self.source.valid_from_wall_ns <= self.audit_cutoff_ns < self.source.exclusive_expiry_wall_ns,
            "execution science requires original UTC clocks, exact units and current source validity",
        )

    @property
    def quantity_quantum(self) -> Decimal:
        return Decimal(self.source.payload.support_quantum_text)

    @property
    def side(self) -> str:
        return "BUY" if self.source.payload.side == "YES_BID" else "SELL"


@dataclass(frozen=True, slots=True)
class ExecutionScienceBookInputV1:
    context: ExecutionScienceContextV1
    decision_ref: str
    decision_price: Decimal
    arrival_ref: str
    arrival_depth: ExecutionDepthSnapshotV1
    limit_price: Decimal
    queue_interval: tuple[int, int] | None
    proved_ahead_quanta: int
    unattributed_cancel_quanta: int
    passive_external_depth_quanta: int | None = None
    passive_levels: tuple[tuple[Decimal, int], ...] = ()


@dataclass(frozen=True, slots=True)
class ExecutionScienceFillInputV1:
    fill_ref: str
    quantity_quanta: int
    price: Decimal
    effective_ns: int
    available_ns: int
    fee_cash: Decimal
    fee_receipt_ref: str


@dataclass(frozen=True, slots=True)
class ExecutionScienceTCAInputV1:
    context: ExecutionScienceContextV1
    fills: tuple[ExecutionScienceFillInputV1, ...]
    benchmark_fill_ref: str
    markouts: tuple[tuple[int, str, ExecutionMarkoutBenchmarkV1], ...]


@dataclass(frozen=True, slots=True)
class ExecutionScienceCapacityInputV1:
    context: ExecutionScienceContextV1
    bounds_ref: str
    native_grid_quanta: tuple[int, ...]
    points: tuple[ExecutionCapacityPointV1, ...]
    minimum_fill_quanta: Decimal
    maximum_cost_cash: Decimal
    maximum_quantity_quanta: int
    maximum_flow_quanta: int
    origin: str = field(default="SOFTWARE_CONFORMANCE_BOUNDS", init=False)


@dataclass(frozen=True, slots=True)
class ExecutionScienceActionCandidateV1:
    action: ExecutionScienceActionV1
    maker_quanta: int
    taker_quanta: int
    maker_limit: Decimal | None
    taker_limit: Decimal | None
    cancel_quanta: int


@dataclass(frozen=True, slots=True)
class ExecutionScienceCompetitiveObservationV1:
    event_ref: str
    origin: str
    effective_ns: int
    available_ns: int
    adverse_ticks: int
    condition_ref: str


@dataclass(frozen=True, slots=True)
class ExecutionScienceActionPolicyV1:
    context: ExecutionScienceContextV1
    policy_ref: str
    available_ns: int
    expires_ns: int
    candidates: tuple[ExecutionScienceActionCandidateV1, ...]
    maker_fee_per_quantum: Decimal
    maker_rebate_per_quantum: Decimal
    taker_fee_per_quantum: Decimal
    taker_rebate_per_quantum: Decimal
    fee_ref: str
    inventory_max_quanta: int
    maintenance_cash: Decimal
    maintenance_ref: str
    rate_ref: str
    rate_remaining_operations: int
    rate_available_ns: int
    rate_expiry_ns: int
    venue_state: str
    own_resting_quanta: int
    market_resting_quanta: int
    competitive_observations: tuple[ExecutionScienceCompetitiveObservationV1, ...]
    competitive_condition_ref: str


@dataclass(frozen=True, slots=True)
class ExecutionScienceCompetitiveDecayV1:
    condition_ref: str
    market_refs: tuple[str, ...]
    own_order_refs: tuple[str, ...]
    adverse_ticks_per_second: Fraction


@dataclass(frozen=True, slots=True)
class ExecutionScienceActionEconomicsV1:
    policy_ref: str
    fee_ref: str
    maintenance_ref: str
    rate_ref: str
    maker_limit: Decimal | None
    maker_time_in_force: str | None
    maker_queue_interval: tuple[int, int] | None
    maker_fee_per_matched_quantum: Fraction | None
    maker_rebate_per_matched_quantum: Fraction | None
    taker_limit: Decimal | None
    taker_time_in_force: str | None
    taker_unfilled_quanta: int
    taker_gross_cash: Fraction
    taker_fee_cash: Fraction
    taker_rebate_cash: Fraction
    maintenance_cash: Fraction
    conditional_net_cash: Fraction
    cancel_quanta: int
    rate_operations: int
    inventory_headroom_quanta: int
    quote_remaining_ns: int | None
    competitive_decay: ExecutionScienceCompetitiveDecayV1 | None
    conditional_cash_excludes_unfilled_maker: bool = field(default=True, init=False)
    executable_quanta: int = field(default=0, init=False)


@dataclass(frozen=True, slots=True)
class ExecutionScienceImpactInputV1:
    context: ExecutionScienceContextV1
    scope: ExecutionImpactScopeV1
    quantity_grid: tuple[int, ...]
    participations: tuple[Decimal, ...]
    taus: tuple[Decimal, ...]
    cells: tuple[ExecutionImpactCellV1, ...]
    observation_clocks: tuple[tuple[str, int, int], ...]
    quantity_quanta: int
    requested_participation: Decimal


@dataclass(frozen=True, slots=True)
class ExecutionScienceImpactDiagnosticV1:
    context: ExecutionScienceContextV1
    surface: ExecutionImpactSurfaceV1
    quantity_quanta: int
    participation: Decimal
    observation_clocks: tuple[tuple[str, int, int], ...]
    raw_quantiles_cash: tuple[tuple[Decimal, Decimal], ...]
    shape_envelope_cash: tuple[tuple[Decimal, Decimal], ...]
    statistical_confidence_qualified: bool = field(default=False, init=False)




@dataclass(frozen=True, slots=True)
class ExecutionScienceLocalInputsV1:
    context: ExecutionScienceContextV1
    fit: ExecutionFillFitV1 | None
    book: ExecutionScienceBookInputV1 | None
    tca: ExecutionScienceTCAInputV1 | None
    capacity: ExecutionScienceCapacityInputV1 | None
    requested_quanta: int
    current_live_quanta: int
    remaining_quote_ns: int | None = None
    shock: ExecutionScienceShockInputV1 | None = None
    leg_sync: ExecutionScienceLegSyncInputV1 | None = None
    action_policy: ExecutionScienceActionPolicyV1 | None = None
    impact: ExecutionScienceImpactInputV1 | None = None


@dataclass(frozen=True, slots=True)
class ExecutionScienceFillConversionV1:
    horizon_ns: int
    full_fill_probability: Fraction
    exact_expected_quantity: Fraction
    ordered_pmf_decimal: tuple[tuple[Decimal, Decimal], ...]
    decimal_pmf_sum: Decimal
    legacy_expected_quantity: Decimal
    exact_expected_quantity_rounded_once: Decimal
    legacy_minus_rounded_once: Fraction
    conversion_rule: str = field(default="QTT_DECIMAL_V1_PER_MASS_AND_LEGACY_NORMALIZATION", init=False)
    math37_calibrated_artifact_available: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True)
class FillAndQueueModelPackV1:
    context: ExecutionScienceContextV1
    arrival_ref: str
    decision_ref: str
    queue_interval_quanta: tuple[int, int]
    conditional_depth: ExecutionDepthWalkV1
    local_quantity_state_fit: ExecutionFillFitV1
    local_legacy_fill_conversion: tuple[ExecutionScienceFillConversionV1, ...]
    queue_observability: str = field(default="AGGREGATE_CONSERVATIVE_INTERVAL", init=False)
    market_fit_qualified: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True)
class ExecutionScienceFillCostV1:
    fill_ref: str
    fee_receipt_ref: str
    quantity_quanta: int
    gross_cash: Fraction
    decomposition: TCADecompositionV1
    signed_net_cash: Fraction
    adverse_shortfall_cash: Fraction


@dataclass(frozen=True, slots=True)
class TCAAndMarkoutPackV1:
    context: ExecutionScienceContextV1
    decision_ref: str
    arrival_ref: str
    by_fill: tuple[ExecutionScienceFillCostV1, ...]
    markout_fill_ref: str
    adverse_markouts_cash: tuple[tuple[int, str, Fraction], ...]
    signed_net_cash: Fraction
    adverse_shortfall_cash: Fraction
    impact: ExecutionScienceImpactDiagnosticV1 | None = None
    market_impact_surface_qualified: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True)
class ExecutionScienceActionFrictionV1:
    action: ExecutionScienceActionV1
    maker_requested_quanta: int
    taker_requested_quanta: int
    depth_fill_quanta: int
    live_quanta_held_in_custody: int
    conditional_depth_cash: Fraction | None
    fixture_adverse_cost_upper_cash: Decimal | None
    limits: tuple[ExecutionScienceActionLimitV1, ...]
    economics: ExecutionScienceActionEconomicsV1 | None = None


@dataclass(frozen=True, slots=True)
class CapacityFrontierPackV1:
    context: ExecutionScienceContextV1
    bounds_ref: str
    native_grid_quanta: tuple[int, ...]
    capped_fixture_points: tuple[ExecutionCapacityPointV1, ...]
    enumeration: ExecutionCapacityV1
    action_vectors: tuple[ExecutionScienceActionFrictionV1, ...]
    shock: ExecutionScienceShockV1
    leg_sync: ExecutionScienceLegSyncV1
    bound_origin: str = field(default="SOFTWARE_CONFORMANCE_BOUNDS", init=False)
    statistical_confidence_qualified: bool = field(default=False, init=False)
    executable_quantity_quanta: int = field(default=0, init=False)


@dataclass(frozen=True, slots=True)
class ExecutionModelAbstentionPolicyV1:
    context: ExecutionScienceContextV1
    market: ExecutionModelAbstentionV1
    disposition: ExecutionScienceLocalDispositionV1
    required_local_inputs_unavailable: tuple[ExecutionScienceAbstentionRouteV1, ...] = ()
    venue_capability: ExecutionScienceVenueCapabilityV1 | None = None

    def __post_init__(self) -> None:
        _require(
            type(self.context) is ExecutionScienceContextV1 and type(self.market) is ExecutionModelAbstentionV1
            and self.market.context is self.context.source
            and type(self.disposition) is ExecutionScienceLocalDispositionV1
            and type(self.required_local_inputs_unavailable) is tuple
            and all(type(reason) is ExecutionScienceAbstentionRouteV1 for reason in self.required_local_inputs_unavailable)
            and tuple(route for route in ExecutionScienceAbstentionRouteV1 if route in self.required_local_inputs_unavailable)
            == self.required_local_inputs_unavailable
            and bool(self.required_local_inputs_unavailable)
            == (self.disposition is ExecutionScienceLocalDispositionV1.UNAVAILABLE)
            and (self.venue_capability is None or (
                type(self.venue_capability) is ExecutionScienceVenueCapabilityV1
                and self.venue_capability.profile == self.context.source.payload.profile_id
            )),
            "execution science policy needs one original scope and ordered local abstention causes",
        )


@dataclass(frozen=True, slots=True)
class ExecutionSciencePackV1:
    context: ExecutionScienceContextV1
    fill_and_queue: FillAndQueueModelPackV1
    tca_and_markout: TCAAndMarkoutPackV1
    capacity_frontier: CapacityFrontierPackV1
    abstention: ExecutionModelAbstentionPolicyV1
    no_effect_flags: NoEffectFlagsV1 = field(default=NO_EFFECTS_V1, init=False)

    def __post_init__(self) -> None:
        _require(
            type(self.context) is ExecutionScienceContextV1 and all(
                type(child) is expected and child.context is self.context for child, expected in (
                    (self.fill_and_queue, FillAndQueueModelPackV1),
                    (self.tca_and_markout, TCAAndMarkoutPackV1),
                    (self.capacity_frontier, CapacityFrontierPackV1),
                    (self.abstention, ExecutionModelAbstentionPolicyV1),
                )
            )
            and self.abstention.market.context is self.context.source
            and (self.tca_and_markout.impact is None or (
                type(self.tca_and_markout.impact) is ExecutionScienceImpactDiagnosticV1
                and self.tca_and_markout.impact.context is self.context
            ))
            and type(self.capacity_frontier.shock) is ExecutionScienceShockV1
            and self.capacity_frontier.shock.context is self.context
            and type(self.capacity_frontier.leg_sync) is ExecutionScienceLegSyncV1
            and self.capacity_frontier.leg_sync.context is self.context
            and not self.abstention.required_local_inputs_unavailable
            and self.capacity_frontier.enumeration.largest_feasible_quanta is not None
            and self.abstention.disposition is (
                ExecutionScienceLocalDispositionV1.CONTINUE_NO_EFFECT
                if self.capacity_frontier.enumeration.largest_feasible_quanta
                else ExecutionScienceLocalDispositionV1.NO_TRADE_ZERO_CAPACITY
            ),
            "execution science requires exactly four complete specialized roots in one accepted context",
        )


@dataclass(frozen=True, slots=True)
class ExecutionScienceLocalOutcomeV1:
    context: ExecutionScienceContextV1
    abstention: ExecutionModelAbstentionPolicyV1
    pack: ExecutionSciencePackV1 | None
    no_effect_flags: NoEffectFlagsV1 = field(default=NO_EFFECTS_V1, init=False)

    def __post_init__(self) -> None:
        _require(
            type(self.abstention) is ExecutionModelAbstentionPolicyV1
            and self.abstention.context is self.context
            and (self.pack is None if self.abstention.disposition is ExecutionScienceLocalDispositionV1.UNAVAILABLE
                 else type(self.pack) is ExecutionSciencePackV1 and self.pack.context is self.context
                 and self.pack.abstention is self.abstention),
            "execution science outcome has partial, mismatched or mistimed roots",
        )


_EXECUTION_MARKOUT_HORIZONS_NS = tuple(seconds * _SECOND_NS for seconds in (1, 5, 30, 60, 300))
_LOCAL_TCA_EMBEDDING = tuple(
    (component, CostEmbeddingV1.ALREADY_EMBEDDED if component in ("spread_cost", "slippage_cost", "latency_cost")
     else CostEmbeddingV1.EXPLICIT)
    for component in (
        "spread_cost", "slippage_cost", "impact_cost", "fees", "rebates", "latency_cost",
        "adverse_selection_cost", "opportunity_cost", "other_declared_costs",
    )
)


def _execution_science_price_v1(price: Decimal, *, tick: Decimal) -> Fraction:
    _require(type(price) is Decimal, "execution science needs an exact native decimal price")
    exact = Fraction(_native_bounded_decimal(price))
    _require(0 <= exact <= 1 and (exact / Fraction(tick)).denominator == 1,
             "execution science price is outside the normalized binary native grid")
    return exact


def _execution_science_decimal_v1(value: Fraction) -> Decimal:
    return Decimal(_native_retail_finite_decimal_text_v1(value))


def _execution_science_local_book_v1(book, *, context, requested_quanta):
    _native_ident(book.decision_ref)
    _native_ident(book.arrival_ref)
    _require(book.decision_ref != book.arrival_ref, "decision and arrival must retain distinct snapshot identities")
    _execution_science_price_v1(book.decision_price, tick=context.price_tick)
    _execution_science_price_v1(book.limit_price, tick=context.price_tick)
    snapshot = book.arrival_depth
    _require(type(snapshot) is ExecutionDepthSnapshotV1 and _integer(snapshot.observed_at_ns) and snapshot.observed_at_ns <= context.arrival_ns
             and type(snapshot.levels) is tuple and len(snapshot.levels) <= 128,
             "execution requires the bounded source snapshot at exact effective arrival")
    for level in snapshot.levels:
        _require(type(level) is tuple and len(level) == 2, "execution depth needs exact level pairs")
        _execution_science_price_v1(level[0], tick=context.price_tick)
    walk = walk_execution_depth_v1(
        side=context.side, requested_quanta=requested_quanta, quantity_quantum=context.quantity_quantum,
        limit_price=book.limit_price, arrival_ns=context.arrival_ns, snapshot=snapshot,
    )
    _require(type(book.queue_interval) is tuple and len(book.queue_interval) == 2,
             "queue requires an original conservative priority interval")
    queue_interval = advance_execution_queue_interval_v1(
        *book.queue_interval, proved_ahead_removed_quanta=book.proved_ahead_quanta,
        unattributed_canceled_quanta=book.unattributed_cancel_quanta,
    )
    return walk, queue_interval


def _execution_science_local_impact_v1(impact, *, context, book, requested_quanta):
    if impact is None:
        return None
    _require(type(impact) is ExecutionScienceImpactInputV1 and impact.context is context
             and type(impact.scope) is ExecutionImpactScopeV1,
             "impact diagnostic must share the exact accepted local case and fit scope")
    scope = impact.scope
    _require(
        scope.stratum_ref == context.source.payload.instrument_id
        and scope.source_ref == context.source.transaction_ref and scope.point_in_time_ref == book.decision_ref
        and scope.liquidity_role == "MAKER" and scope.model_version_ref == context.model_version_ref
        and scope.quantity_quantum == context.quantity_quantum and scope.cost_unit_ref == context.currency
        and scope.horizon_ns in context.source.payload.horizons_ns
        and type(impact.quantity_grid) is tuple and type(impact.participations) is tuple
        and type(impact.taus) is tuple and type(impact.cells) is tuple
        and type(impact.observation_clocks) is tuple
        and 0 < len(impact.observation_clocks) <= 4096 and len(impact.cells) <= 128
        and _integer(impact.quantity_quanta) and 0 < impact.quantity_quanta <= requested_quanta,
        "impact diagnostic differs from the original instrument, maker role, timing, model or exact cash basis",
    )
    clocks = {}
    for row in impact.observation_clocks:
        _require(type(row) is tuple and len(row) == 3, "impact fit requires exact original maturity clocks")
        ref, effective_ns, available_ns = row
        _require(
            _native_ident(ref) not in clocks and _integer(effective_ns) and _integer(available_ns)
            and effective_ns + scope.horizon_ns <= available_ns <= context.decision_ns,
            "future, immature or repeated impact observation in the local fit",
        )
        clocks[ref] = (effective_ns, available_ns)
    fit_work = context.source.payload.maximum_work - (
        len(impact.observation_clocks) + len(impact.quantity_grid) + len(impact.participations) + 2 * len(impact.taus)
    )
    if fit_work <= 0:
        raise ContractValidationError(ReasonCode.BUDGET_EXCEEDED, "combined impact roster and fit work bound exceeded")
    surface = fit_monotone_impact_surface_v1(
        scope=scope, quantity_quanta=impact.quantity_grid, participations=impact.participations,
        taus=impact.taus, cells=impact.cells, max_work_units=fit_work,
    )
    original_refs = tuple(row.observation_ref for cell in surface.cells for row in cell.observations)
    _require(len(original_refs) == len(clocks) and set(original_refs) == clocks.keys(),
             "impact observations must exactly match the original matured roster")
    envelope = read_execution_impact_quantiles_v1(
        surface=surface, scope=scope, quantity_quanta=impact.quantity_quanta,
        participation=impact.requested_participation, max_work_units=context.source.payload.maximum_work - fit_work,
    )
    start = (
        surface.quantity_quanta.index(impact.quantity_quanta) * len(surface.participations)
        + surface.participations.index(impact.requested_participation)
    ) * len(surface.taus)
    raw = tuple(zip(surface.taus, surface.raw_quantiles[start:start + len(surface.taus)]))
    return ExecutionScienceImpactDiagnosticV1(
        context, surface, impact.quantity_quanta, impact.requested_participation,
        impact.observation_clocks, raw, envelope,
    )




def _execution_science_local_tca_v1(tca, *, book, context, requested_quanta, impact):
    _require(type(tca.fills) is tuple and 0 < len(tca.fills) <= 128
             and type(tca.markouts) is tuple and len(tca.markouts) == len(_EXECUTION_MARKOUT_HORIZONS_NS)
             and book.arrival_depth.levels,
             "execution TCA needs original fills, executable arrival and fixed markout benchmarks")
    quantum = Fraction(context.quantity_quantum)
    sign = _side_sign(context.side)
    decision = Fraction(book.decision_price)
    arrival = Fraction(book.arrival_depth.levels[0][0])
    fills_by_ref = {}
    costs = []
    previous_effective_ns = context.arrival_ns
    total_quanta = 0
    fee_refs = set()
    for fill in tca.fills:
        _require(type(fill) is ExecutionScienceFillInputV1, "TCA needs an exact original fill row")
        _native_ident(fill.fill_ref)
        _native_ident(fill.fee_receipt_ref)
        _require(
            fill.fill_ref not in fills_by_ref and fill.fee_receipt_ref not in fee_refs
            and _integer(fill.quantity_quanta) and fill.quantity_quanta > 0
            and _integer(fill.effective_ns) and _integer(fill.available_ns)
            and previous_effective_ns <= fill.effective_ns <= fill.available_ns
            <= context.source.payload.capture_cutoff_wall_ns,
            "fill quantity, original event identity, fee identity or original observation clock is invalid",
        )
        fill_price = _execution_science_price_v1(fill.price, tick=context.price_tick)
        _require(sign * (fill_price - Fraction(book.limit_price)) <= 0, "original fill violates its limit price")
        fee = Fraction(_native_bounded_decimal(fill.fee_cash))
        _require(type(fill.fee_cash) is Decimal and fee >= 0, "fee needs exact USD cash with explicit nonnegative sign")
        quantity = quantum * fill.quantity_quanta
        resting_limit = Fraction(book.limit_price)
        latency = sign * quantity * (arrival - decision)
        spread = sign * quantity * (resting_limit - arrival)
        slippage = sign * quantity * (fill_price - resting_limit)
        gross = -sign * quantity * fill_price
        decomposition = TCADecompositionV1(
            fill.fill_ref, book.decision_ref, (fill.fill_ref,), _execution_science_decimal_v1(spread),
            _execution_science_decimal_v1(slippage), 0, fill.fee_cash, 0,
            _execution_science_decimal_v1(latency), 0, 0, 0, fill.fee_cash, _LOCAL_TCA_EMBEDDING,
        )
        shortfall = project_execution_shortfall_v1(
            side=context.side, filled_quantity=_execution_science_decimal_v1(quantity),
            execution_price=fill.price, decision_price=book.decision_price, decomposition=decomposition,
        )
        costs.append(ExecutionScienceFillCostV1(
            fill.fill_ref, fill.fee_receipt_ref, fill.quantity_quanta, gross, decomposition, gross - fee,
            Fraction(shortfall),
        ))
        fills_by_ref[fill.fill_ref] = fill
        fee_refs.add(fill.fee_receipt_ref)
        previous_effective_ns = fill.effective_ns
        total_quanta += fill.quantity_quanta
    _require(total_quanta <= requested_quanta, "original fills exceed the admitted order quantity")
    benchmark_fill = fills_by_ref.get(_native_ident(tca.benchmark_fill_ref))
    _require(benchmark_fill is not None, "markout needs an original fill within the selected order")
    markouts = []
    refs = set()
    for horizon, row in zip(_EXECUTION_MARKOUT_HORIZONS_NS, tca.markouts):
        _require(type(row) is tuple and len(row) == 3 and row[0] == horizon,
                 "markout horizons must exactly match the frozen schedule")
        _, benchmark_ref, benchmark = row
        _native_ident(benchmark_ref)
        _require(type(benchmark) is ExecutionMarkoutBenchmarkV1 and benchmark_ref not in refs
                 and _integer(benchmark.available_at_ns)
                 and benchmark_fill.available_ns <= benchmark.available_at_ns
                 <= context.source.payload.capture_cutoff_wall_ns,
                 "markout source identity or original capture cutoff mismatch")
        refs.add(benchmark_ref)
        _execution_science_price_v1(benchmark.price, tick=context.price_tick)
        markouts.append((horizon, benchmark_ref, project_execution_markout_v1(
            side=context.side, filled_quantity=_execution_science_decimal_v1(quantum * benchmark_fill.quantity_quanta),
            fill_price=benchmark_fill.price, fill_at_ns=benchmark_fill.effective_ns,
            horizon_ns=horizon, evaluation_cutoff_ns=context.audit_cutoff_ns, benchmark=benchmark,
        )))
    return TCAAndMarkoutPackV1(
        context, book.decision_ref, book.arrival_ref, tuple(costs), benchmark_fill.fill_ref, tuple(markouts),
        sum((row.signed_net_cash for row in costs), _ZERO), sum((row.adverse_shortfall_cash for row in costs), _ZERO),
        _execution_science_local_impact_v1(impact, context=context, book=book, requested_quanta=requested_quanta),
    )


def _execution_science_competitive_decay_v1(policy, *, decision_ns):
    condition = _native_ident(policy.competitive_condition_ref)
    _require(type(policy.competitive_observations) is tuple and len(policy.competitive_observations) <= 128,
             "competitive decay needs a bounded original condition roster")
    market = []
    own = []
    refs = set()
    previous_ns = None
    for row in policy.competitive_observations:
        _require(
            type(row) is ExecutionScienceCompetitiveObservationV1 and type(row.origin) is str
            and row.origin in ("MARKET", "OWN_ORDER") and type(row.condition_ref) is str
            and row.condition_ref == condition and _native_ident(row.event_ref) not in refs
            and _integer(row.effective_ns) and _integer(row.available_ns) and _integer(row.adverse_ticks)
            and row.effective_ns <= row.available_ns <= decision_ns
            and (previous_ns is None or previous_ns < row.effective_ns),
            "competitive decay needs matched, ordered, decision-time market and own-order observations",
        )
        refs.add(row.event_ref)
        previous_ns = row.effective_ns
        if row.origin == "MARKET":
            market.append(row)
        else:
            own.append(row.event_ref)
    if len(market) < 2:
        return None
    first, last = market[0], market[-1]
    return ExecutionScienceCompetitiveDecayV1(
        condition, tuple(row.event_ref for row in market), tuple(own),
        Fraction((last.adverse_ticks - first.adverse_ticks) * _SECOND_NS, last.effective_ns - first.effective_ns),
    )


def _execution_science_action_passives_v1(inputs, policy):
    book = inputs.book
    _require(
        type(book.passive_levels) is tuple and 0 < len(book.passive_levels) <= 128
        and _integer(policy.own_resting_quanta) and _integer(policy.market_resting_quanta)
        and policy.own_resting_quanta <= inputs.current_live_quanta
        and policy.market_resting_quanta == book.passive_external_depth_quanta,
        "signed role policy requires separately attributed own and external passive depth",
    )
    result = {}
    previous_price = None
    sign = _side_sign(inputs.context.side)
    for row in book.passive_levels:
        _require(type(row) is tuple and len(row) == 2 and _integer(row[1]) and row[1] > 0,
                 "signed passive depth needs one exact bounded quantity per valid price")
        price, size = row
        priority = -sign * _execution_science_price_v1(price, tick=inputs.context.price_tick)
        _require(previous_price is None or previous_price < priority,
                 "signed passive depth needs unique prices in priority order")
        previous_price = priority
        result[price] = size
    _require(result.get(book.limit_price, 0) == policy.market_resting_quanta,
             "passive depth differs from the original selected level")
    return result


def _execution_science_action_quantities_v1(row, *, held, requested):
    action = ExecutionScienceActionV1
    _require(
        type(row) is ExecutionScienceActionCandidateV1 and type(row.action) is action
        and all(_integer(q) for q in (row.maker_quanta, row.taker_quanta, row.cancel_quanta))
        and row.maker_quanta + row.taker_quanta <= requested and row.cancel_quanta <= held
        and bool(row.maker_quanta) == (row.maker_limit is not None)
        and bool(row.taker_quanta) == (row.taker_limit is not None),
        "local action sizes, limits or retained custody are outside the original candidate contract",
    )
    if row.action in (action.MAKE, action.POST_ONLY_MAKE, action.MAKE_WITH_SKEW):
        valid = row.maker_quanta > 0 and row.taker_quanta == row.cancel_quanta == 0
    elif row.action is action.TAKE:
        valid = row.taker_quanta > 0 and row.maker_quanta == row.cancel_quanta == 0
    elif row.action is action.SPLIT:
        valid = (row.maker_quanta > 0 and row.taker_quanta > 0
                 and row.maker_quanta + row.taker_quanta == requested and row.cancel_quanta == 0)
    elif row.action is action.CANCEL_REPLACE:
        valid = row.taker_quanta == 0 and (row.cancel_quanta == held if row.maker_quanta else row.cancel_quanta == 0)
    else:
        valid = row.maker_quanta == row.taker_quanta == 0 and (row.action is action.WITHDRAW or row.cancel_quanta == 0)
    _require(valid, "local action violates its role or split conservation law")


def _execution_science_locked_actions_v1(inputs, *, bounds_by_quantity, shock, leg_sync):
    context = inputs.context
    book = inputs.book
    policy = inputs.action_policy
    held = inputs.current_live_quanta
    action = ExecutionScienceActionV1
    limit = ExecutionScienceActionLimitV1
    _require(
        type(policy) is ExecutionScienceActionPolicyV1 and policy.context is context
        and type(policy.candidates) is tuple and len(policy.candidates) == len(action)
        and type(policy.venue_state) is str and policy.venue_state in ("OPEN", "TRADING_PAUSED", "EXCHANGE_PAUSED")
        and _integer(policy.inventory_max_quanta) and _integer(policy.rate_remaining_operations),
        "local action policy must be an original immutable case-bound complete roster",
    )
    for ref in (policy.policy_ref, policy.fee_ref, policy.maintenance_ref, policy.rate_ref):
        _native_ident(ref)
    _require(len({policy.policy_ref, policy.fee_ref, policy.maintenance_ref, policy.rate_ref}) == 4,
             "local fee, maintenance, rate and policy references need distinct attribution")
    fee_terms = tuple(Fraction(_native_bounded_decimal(value)) for value in (
        policy.maker_fee_per_quantum, policy.maker_rebate_per_quantum, policy.taker_fee_per_quantum,
        policy.taker_rebate_per_quantum, policy.maintenance_cash,
    ))
    _require(all(value >= 0 for value in fee_terms), "local fee and nonembedded cost magnitudes must be nonnegative")
    _require(all(_integer(value) for value in (
        policy.available_ns, policy.expires_ns, policy.rate_available_ns, policy.rate_expiry_ns,
    )) and policy.available_ns < policy.expires_ns and policy.rate_available_ns < policy.rate_expiry_ns,
        "local action and rate policy need exact original clocks")
    policy_current = policy.available_ns <= context.decision_ns and context.arrival_ns < policy.expires_ns
    rate_current = policy.rate_available_ns <= context.decision_ns and context.arrival_ns < policy.rate_expiry_ns
    passives = _execution_science_action_passives_v1(inputs, policy)
    decay = _execution_science_competitive_decay_v1(policy, decision_ns=context.decision_ns) if policy_current else None
    maker_fee, maker_rebate, taker_fee, taker_rebate, maintenance = fee_terms
    sign = _side_sign(context.side)
    results = []
    for expected, row in zip(action, policy.candidates):
        _execution_science_action_quantities_v1(row, held=held, requested=inputs.requested_quanta)
        _require(row.action is expected, "local action policy roster is missing, repeated or reordered")
        maker, taker, cancel = row.maker_quanta, row.taker_quanta, row.cancel_quanta
        opens = maker + taker
        if row.action is action.MAKE_WITH_SKEW:
            _require(row.maker_limit != book.limit_price, "skew requires a distinct signed native maker price")
        changes = opens > 0 or cancel > 0
        operations = int(bool(maker)) + int(bool(taker)) + int(bool(cancel))
        remaining = policy.inventory_max_quanta - held - opens
        reasons = []
        if changes:
            if not policy_current:
                reasons.append(limit.ACTION_POLICY_UNAVAILABLE)
            if not rate_current:
                reasons.append(limit.RATE_BUDGET_UNAVAILABLE)
            elif operations > policy.rate_remaining_operations:
                reasons.append(limit.RATE_BUDGET_EXHAUSTED)
            if policy.venue_state == "EXCHANGE_PAUSED":
                reasons.append(limit.VENUE_EXCHANGE_PAUSED)
            elif policy.venue_state == "TRADING_PAUSED" and opens:
                reasons.append(limit.VENUE_TRADING_PAUSED)
        if opens:
            if remaining < 0:
                reasons.append(limit.INVENTORY_LIMIT)
            if inputs.remaining_quote_ns is None:
                reasons.append(limit.QUOTE_TTL_UNAVAILABLE)
            elif inputs.remaining_quote_ns == 0:
                reasons.append(limit.QUOTE_EXPIRED)
            if shock.ceiling_quanta is None or shock.new_exposure_ceiling_quanta is None:
                reasons.append(limit.SHOCK_POLICY_UNAVAILABLE)
            elif maker > shock.ceiling_quanta or opens > shock.new_exposure_ceiling_quanta:
                reasons.append(
                    limit.SHOCK_WITHDRAWAL_ACTIVE if shock.state in (
                        ExecutionScienceShockStateV1.RECONCILIATION_REQUIRED,
                        ExecutionScienceShockStateV1.WITHDRAW_NO_EFFECT,
                    ) else limit.SHOCK_EXPOSURE_LIMIT
                )
        if row.action is action.SPLIT and inputs.leg_sync is not None and (
            leg_sync.state is not ExecutionScienceLegSyncStateV1.TIMING_BOUND_COMPATIBLE_ONLY
        ):
            reasons.append(limit.LEG_SYNCHRONIZATION_UNAVAILABLE)
        maker_bound = bounds_by_quantity.get(maker) if maker else None
        maker_queue = None
        if maker:
            price = _execution_science_price_v1(row.maker_limit, tick=context.price_tick)
            if not book.arrival_depth.levels:
                reasons.append(limit.MAKER_QUEUE_UNAVAILABLE)
            elif sign * (price - Fraction(book.arrival_depth.levels[0][0])) >= 0:
                reasons.append(limit.POST_ONLY_WOULD_CROSS)
            if maker_bound is None:
                reasons.append(limit.CAPACITY_CELL_UNAVAILABLE)
            external = passives.get(row.maker_limit)
            if external is None or external < maker:
                reasons.append(limit.MAKER_QUEUE_UNAVAILABLE)
            elif row.maker_limit == book.limit_price:
                maker_queue = advance_execution_queue_interval_v1(
                    *book.queue_interval, proved_ahead_removed_quanta=book.proved_ahead_quanta,
                    unattributed_canceled_quanta=book.unattributed_cancel_quanta,
                )
            else:
                # Observed displayed quantity at a new skew level cannot inherit old priority.
                maker_queue = (0, external)
        if taker:
            _execution_science_price_v1(row.taker_limit, tick=context.price_tick)
            if policy.own_resting_quanta:
                reasons.append(limit.RECONCILIATION_REQUIRED)
        if row.action in (action.CANCEL_REPLACE, action.WITHDRAW):
            if cancel == 0:
                reasons.append(limit.LIVE_ORDER_UNAVAILABLE)
            elif row.action is action.CANCEL_REPLACE:
                reasons.append(limit.RECONCILIATION_REQUIRED)
        economics = None
        fill = 0
        cash = None
        if not reasons:
            walk = None
            if taker:
                walk = walk_execution_depth_v1(
                    side=context.side, requested_quanta=taker, quantity_quantum=context.quantity_quantum,
                    limit_price=row.taker_limit, arrival_ns=context.arrival_ns, snapshot=book.arrival_depth,
                )
            fill = walk.filled_quanta if walk is not None else 0
            gross = walk.signed_cash if walk is not None else _ZERO
            charge = maintenance if changes else _ZERO
            amount_fee = fill * taker_fee
            amount_rebate = fill * taker_rebate
            cash = gross - amount_fee + amount_rebate - charge
            economics = ExecutionScienceActionEconomicsV1(
                policy.policy_ref, policy.fee_ref, policy.maintenance_ref, policy.rate_ref, row.maker_limit,
                "GTC" if maker else None, maker_queue, maker_fee if maker else None,
                maker_rebate if maker else None, row.taker_limit, "IOC" if taker else None,
                taker - fill, gross, amount_fee, amount_rebate, charge, cash, cancel, operations, remaining,
                inputs.remaining_quote_ns, decay,
            )
        results.append(ExecutionScienceActionFrictionV1(
            row.action, maker, taker, fill, held, cash, None if maker_bound is None else maker_bound.cost_ucb,
            tuple(dict.fromkeys(reasons)), economics,
        ))
    return tuple(results)




def _execution_science_local_actions_v1(inputs, *, walk, bounds_by_quantity, shock, leg_sync):
    if inputs.action_policy is not None:
        return _execution_science_locked_actions_v1(
            inputs, bounds_by_quantity=bounds_by_quantity, shock=shock, leg_sync=leg_sync,
        )
    action = ExecutionScienceActionV1
    limit = ExecutionScienceActionLimitV1
    scope_reasons = []
    ceiling = inputs.requested_quanta
    if shock.ceiling_quanta is None:
        scope_reasons.append(limit.SHOCK_POLICY_UNAVAILABLE)
    else:
        ceiling = min(ceiling, shock.ceiling_quanta)
        if ceiling == 0:
            scope_reasons.append(limit.SHOCK_WITHDRAWAL_ACTIVE)
    desired = max((quantity for quantity in bounds_by_quantity if quantity <= ceiling), default=0)
    if desired == 0:
        scope_reasons.append(limit.NO_POSITIVE_CAPACITY)
    if inputs.remaining_quote_ns is None:
        scope_reasons.append(limit.QUOTE_TTL_UNAVAILABLE)
    elif inputs.remaining_quote_ns == 0:
        scope_reasons.append(limit.QUOTE_EXPIRED)
    if walk.filled_quanta:
        scope_reasons.append(limit.POST_ONLY_WOULD_CROSS)
    maker_bound = bounds_by_quantity.get(desired)
    if maker_bound is None:
        scope_reasons.append(limit.CAPACITY_CELL_UNAVAILABLE)
    held = inputs.current_live_quanta
    maker_cost = None if maker_bound is None else maker_bound.cost_ucb
    live_reason = limit.RECONCILIATION_REQUIRED if held else limit.LIVE_ORDER_UNAVAILABLE
    maker_reasons = tuple(scope_reasons) + (limit.RATE_BUDGET_UNAVAILABLE, limit.FRICTION_COMPONENTS_UNAVAILABLE)
    unavailable = (limit.ACTION_POLICY_UNAVAILABLE, limit.FRICTION_COMPONENTS_UNAVAILABLE)
    leg_limit = () if leg_sync.state is ExecutionScienceLegSyncStateV1.TIMING_BOUND_COMPATIBLE_ONLY else (
        limit.LEG_SYNCHRONIZATION_UNAVAILABLE,
    )
    return (
        ExecutionScienceActionFrictionV1(action.POST_ONLY_MAKE, desired, 0, 0, held, None, maker_cost, maker_reasons),
        ExecutionScienceActionFrictionV1(action.MAKE_WITH_SKEW, 0, 0, 0, held, None, None, unavailable),
        ExecutionScienceActionFrictionV1(action.TAKE, 0, inputs.requested_quanta, walk.filled_quanta, held,
                                         walk.signed_cash, None,
                                         (limit.TAKER_USE_UNAVAILABLE, limit.FRICTION_COMPONENTS_UNAVAILABLE)),
        ExecutionScienceActionFrictionV1(action.SPLIT, 0, 0, 0, held, None, None, unavailable + leg_limit),
        ExecutionScienceActionFrictionV1(action.WAIT, 0, 0, 0, held, _ZERO, None, ()),
        ExecutionScienceActionFrictionV1(action.CANCEL_REPLACE, 0, 0, 0, held, None, None,
                                         (live_reason, limit.FRICTION_COMPONENTS_UNAVAILABLE)),
        ExecutionScienceActionFrictionV1(action.WITHDRAW, 0, 0, 0, held, None, None, (live_reason,)),
        ExecutionScienceActionFrictionV1(action.NO_TRADE, 0, 0, 0, held, _ZERO, None, ()),
        ExecutionScienceActionFrictionV1(action.MAKE, desired, 0, 0, held, None, maker_cost, maker_reasons),
    )


def _execution_science_local_capacity_v1(inputs, *, walk):
    source = inputs.capacity
    _native_ident(source.bounds_ref)
    _require(
        _integer(source.maximum_flow_quanta) and type(source.points) is tuple and len(source.points) <= 128
        and type(source.native_grid_quanta) is tuple and source.native_grid_quanta
        and source.native_grid_quanta[0] == 0 and type(source.maximum_cost_cash) is Decimal
        and type(source.minimum_fill_quanta) is Decimal and _integer(source.maximum_quantity_quanta),
        "capacity requires an exact native grid and complete fixture hard limits",
    )
    # This is the post-only sleeve. Displayed external size at its own resting
    # price caps the frozen fixture flow bound. The opposing depth stays separate.
    depth = inputs.book.passive_external_depth_quanta
    _require(_integer(depth), "capacity needs original pre-submit external resting-side depth")
    flow_cap = Decimal(min(depth, source.maximum_flow_quanta))
    points = []
    for point in source.points:
        _require(type(point) is ExecutionCapacityPointV1
                 and all(value is None or type(value) is Decimal for value in (
                     point.fill_lcb_quanta, point.cost_ucb, point.accessible_flow_lcb_quanta,
                 )), "capacity requires exact common native units from the original fixture bounds")
        flow = point.accessible_flow_lcb_quanta
        if flow is not None:
            flow = min(_native_bounded_decimal(flow), flow_cap)
        points.append(ExecutionCapacityPointV1(
            point.quantity_quanta, point.fill_lcb_quanta, point.cost_ucb, flow,
            point.available_at_ns, point.valid_until_ns,
        ))
    result = evaluate_execution_capacity_v1(
        native_grid_quanta=source.native_grid_quanta, points=tuple(points), as_of_ns=inputs.context.arrival_ns,
        minimum_fill_lcb_quanta=source.minimum_fill_quanta, maximum_cost_ucb=source.maximum_cost_cash,
        maximum_quantity_quanta=source.maximum_quantity_quanta,
    )
    if result.largest_feasible_quanta is None:
        return None
    passing = {quantity for quantity, failed in result.gate_reasons if not failed}
    passing_bounds = {point.quantity_quanta: point for point in points if point.quantity_quanta in passing}
    action_maximum = min(inputs.requested_quanta, source.maximum_quantity_quanta)
    if inputs.action_policy is not None:
        _require(type(inputs.action_policy) is ExecutionScienceActionPolicyV1
                 and inputs.action_policy.context is inputs.context
                 and _integer(inputs.action_policy.inventory_max_quanta), "execution action risk scope invalid")
        action_maximum = min(
            action_maximum, max(0, inputs.action_policy.inventory_max_quanta - inputs.current_live_quanta),
        )
    shock = _evaluate_local_execution_shock_v1(
        inputs.context, inputs.shock, diagnostic_capacity_quanta=result.largest_feasible_quanta,
        new_exposure_maximum=action_maximum, live_quanta=inputs.current_live_quanta, book=inputs.book,
        remaining_quote_ns=inputs.remaining_quote_ns,
    )
    leg_sync = _evaluate_local_execution_leg_sync_v1(inputs.context, inputs.leg_sync)
    actions = _execution_science_local_actions_v1(
        inputs, walk=walk, bounds_by_quantity=passing_bounds, shock=shock, leg_sync=leg_sync,
    )
    return CapacityFrontierPackV1(
        inputs.context, source.bounds_ref, source.native_grid_quanta, tuple(points), result, actions, shock, leg_sync,
    )


def _execution_science_local_fill_conversion_v1(context, *, fit):
    # The native scientific receipt retains UTC nanoseconds. The legacy maths
    # artifact can express microseconds only. Truncating both clocks conservatively
    # retains the original comparison whenever the UTC microseconds stay distinct.
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    cutoff = epoch + timedelta(microseconds=context.audit_cutoff_ns // 1000)
    expiry = epoch + timedelta(microseconds=context.source.exclusive_expiry_wall_ns // 1000)
    if cutoff >= expiry:
        return ()
    quantum = Fraction(fit.support_quantum)
    maximum = _execution_science_decimal_v1(quantum * fit.support_quanta[-1])
    receipts = []
    with localcontext(decimal_context_v1()) as arithmetic:
        for horizon in fit.horizons:
            seconds, residual_ns = divmod(horizon.horizon_ns, _SECOND_NS)
            if residual_ns or not seconds:
                continue
            pmf = tuple(
                (_execution_science_decimal_v1(quantum * quantity),
                 arithmetic.divide(Decimal(probability.numerator), Decimal(probability.denominator)))
                for quantity, probability in horizon.quantity_pmf
            )
            mass = Decimal(0)
            for _, probability in pmf:
                mass = arithmetic.add(mass, probability)
            tolerance = _execution_science_decimal_v1(abs(Fraction(mass) - _ONE))
            artifact = FillQuantityDistributionArtifactV1(
                context.model_version_ref, "QTT_DECIMAL_V1", context.source.transaction_ref,
                context.order_ref, seconds, cutoff, expiry, maximum, tolerance, pmf,
            )
            legacy = expected_partial_fill_quantity_v1(artifact=artifact)
            exact = horizon.expected_quantity
            rounded = arithmetic.divide(Decimal(exact.numerator), Decimal(exact.denominator))
            receipts.append(ExecutionScienceFillConversionV1(
                horizon.horizon_ns, horizon.complete_fill, exact, pmf, mass, legacy, rounded,
                Fraction(legacy) - Fraction(rounded),
            ))
    return tuple(receipts)



def _compile_local_execution_science_v1(inputs: ExecutionScienceLocalInputsV1) -> ExecutionScienceLocalOutcomeV1:
    """Compile arithmetic from the resolver's original signed, test-purpose case.

    Only the resolver can authenticate the committed immutable source and validate
    the return-time key/custody reread. Every result here is explicitly no-effect.
    """
    _require(type(inputs) is ExecutionScienceLocalInputsV1 and type(inputs.context) is ExecutionScienceContextV1,
             "execution science requires one local input context")
    context = inputs.context
    _require(
        _integer(inputs.requested_quanta) and inputs.requested_quanta > 0
        and inputs.requested_quanta == context.source.payload.support_quanta[-1]
        and _integer(inputs.current_live_quanta) and inputs.current_live_quanta <= inputs.requested_quanta
        and (inputs.remaining_quote_ns is None or _integer(inputs.remaining_quote_ns)),
        "execution candidate quantities or remaining quote time are outside their exact local scope",
    )
    for value, expected in (
        (inputs.book, ExecutionScienceBookInputV1), (inputs.tca, ExecutionScienceTCAInputV1),
        (inputs.capacity, ExecutionScienceCapacityInputV1),
    ):
        _require(value is None or (type(value) is expected and value.context is context),
                 "execution science input has a foreign or reconstructed context")
    route = ExecutionScienceAbstentionRouteV1
    missing = set()
    if inputs.book is None or inputs.book.queue_interval is None:
        missing.add(route.PIT_SEQUENCE)
    if inputs.fit is None:
        missing.add(route.MODEL_INVALID)
    if inputs.tca is None or inputs.capacity is None or (
        inputs.book is not None and inputs.book.passive_external_depth_quanta is None
    ):
        missing.add(route.UNCERTAINTY)
    market = _execution_science_market_abstention_v1(context.source)
    unavailable = ExecutionScienceLocalDispositionV1.UNAVAILABLE
    if missing:
        policy = ExecutionModelAbstentionPolicyV1(
            context, market, unavailable, tuple(item for item in route if item in missing),
        )
        return ExecutionScienceLocalOutcomeV1(context, policy, None)

    checked_fit = ExecutionFillQueueConformanceV1(context.source, inputs.fit).local_fit
    replayed = replay_execution_fill_counts_v1(
        risk_rows=checked_fit.risk_rows, support_quantum=checked_fit.support_quantum,
        support_quanta=checked_fit.support_quanta, horizons_ns=context.source.payload.horizons_ns,
        maximum_work=context.source.payload.maximum_work,
    )
    _require(replayed == checked_fit.horizons, "execution quantity-state fit has no exact signed-scope replay")
    _require(type(inputs.book.arrival_depth) is ExecutionDepthSnapshotV1 and (
        inputs.remaining_quote_ns is None or inputs.remaining_quote_ns == (
            inputs.book.arrival_depth.valid_until_ns - context.arrival_ns
        )
    ), "execution quote time-to-live does not match the original snapshot")
    walk, queue = _execution_science_local_book_v1(
        inputs.book, context=context, requested_quanta=inputs.requested_quanta,
    )
    tca = _execution_science_local_tca_v1(
        inputs.tca, book=inputs.book, context=context, requested_quanta=inputs.requested_quanta, impact=inputs.impact,
    )
    capacity = _execution_science_local_capacity_v1(inputs, walk=walk)
    if capacity is None:
        policy = ExecutionModelAbstentionPolicyV1(context, market, unavailable, (route.UNCERTAINTY,))
        return ExecutionScienceLocalOutcomeV1(context, policy, None)
    disposition = (
        ExecutionScienceLocalDispositionV1.CONTINUE_NO_EFFECT if capacity.enumeration.largest_feasible_quanta
        else ExecutionScienceLocalDispositionV1.NO_TRADE_ZERO_CAPACITY
    )
    payload = context.source.payload
    venue_capability = evaluate_execution_venue_capability_v1(
        profile=payload.profile_id, instrument_ref=payload.instrument_id, as_of_ns=context.arrival_ns,
        time_in_force=payload.time_in_force, order_type=payload.order_type, maker_only=payload.post_only,
        would_take=bool(walk.filled_quanta), expires_at_ns=None, price=inputs.book.limit_price,
        quantity=_execution_science_decimal_v1(Fraction(context.quantity_quantum) * inputs.requested_quanta),
    )
    policy = ExecutionModelAbstentionPolicyV1(context, market, disposition, venue_capability=venue_capability)
    queue_pack = FillAndQueueModelPackV1(
        context, inputs.book.arrival_ref, inputs.book.decision_ref, queue, walk, checked_fit,
        _execution_science_local_fill_conversion_v1(context, fit=checked_fit),
    )
    pack = ExecutionSciencePackV1(context, queue_pack, tca, capacity, policy)
    return ExecutionScienceLocalOutcomeV1(context, policy, pack)


class ExecutionScienceVenueCapabilityStateV1(StrEnum):
    PROFILE_EXCLUDED = "PROFILE_EXCLUDED"
    NATIVE_BINDING_UNAVAILABLE = "NATIVE_BINDING_UNAVAILABLE"
    NATIVE_SCOPE_MISMATCH = "NATIVE_SCOPE_MISMATCH"
    DOCUMENTARY_RULE_CONFLICT = "DOCUMENTARY_RULE_CONFLICT"


@dataclass(frozen=True, slots=True)
class ExecutionScienceVenueCapabilityV1:
    profile: str
    state: ExecutionScienceVenueCapabilityStateV1
    execution_rules: tuple[tuple[str, str], ...]
    unknown_live_facts: tuple[str, ...]
    no_effect_flags: NoEffectFlagsV1 = field(default=NO_EFFECTS_V1, init=False)


def evaluate_execution_venue_capability_v1(
    *, profile: str, instrument_ref: str, as_of_ns: int, time_in_force: str, order_type: str,
    maker_only: bool, would_take: bool, expires_at_ns: int | None, price: Decimal, quantity: Decimal,
    reality_binding=None, metadata=None,
) -> ExecutionScienceVenueCapabilityV1:
    """Evaluate documentary rules and report native-grid provenance availability."""
    from ..market_data_ingest.binding import PublicMetadataSnapshotV1
    from .source_policy import SelectedVenueRealityBindingV1, _public_semantic_rules_v1
    from .stage1_launch_graph import STAGE1_SELECTED_PROFILE_IDS_V2, Stage1VenueProfileIdV1

    state = ExecutionScienceVenueCapabilityStateV1
    _require(
        type(profile) is str and type(time_in_force) is str and type(order_type) is str
        and type(maker_only) is bool and type(would_take) is bool
        and _integer(as_of_ns) and (expires_at_ns is None or _integer(expires_at_ns)),
        "venue capability needs exact request policy and runtime clock types",
    )
    _native_ident(instrument_ref)
    _require(type(price) is Decimal and type(quantity) is Decimal, "native venue price and quantity must be exact decimals")
    _native_bounded_decimal(price)
    _native_bounded_decimal(quantity)
    if profile not in STAGE1_SELECTED_PROFILE_IDS_V2:
        return ExecutionScienceVenueCapabilityV1(profile, state.PROFILE_EXCLUDED, (), ())
    code = Stage1VenueProfileIdV1(profile)
    rules = _public_semantic_rules_v1(code)
    execution_rules = tuple(sorted(
        (name, rule) for name, rule in rules.items() if name.startswith((
            "order_semantics.", "quantity_price_semantics.", "queue_semantics.", "maintenance_semantics.",
        ))
    ))
    unknown_live = ("CURRENT_SIGNED_NATIVE_BINDING", "PRIVATE_QUEUE_AND_CUSTODY", "AUTHENTICATED_RATE_BUDGET")
    if code is Stage1VenueProfileIdV1.KALSHI_US_DCM_DIRECT:
        order_valid = (
            order_type == "LIMIT" and time_in_force in ("FOK", "GTC", "IOC")
            and (expires_at_ns is None or (
                time_in_force == "GTC" and as_of_ns < expires_at_ns and expires_at_ns % _SECOND_NS == 0
            ))
        )
    elif code is Stage1VenueProfileIdV1.POLYMARKET_US_RETAIL_DIRECT:
        order_valid = (
            order_type == "LIMIT" and time_in_force in ("DAY", "GTC", "GTD", "IOC", "FOK")
            and ((time_in_force == "GTD" and expires_at_ns is not None and as_of_ns < expires_at_ns)
                 or (time_in_force != "GTD" and expires_at_ns is None))
        )
    else:
        order_valid = (
            order_type in ("LIMIT", "MARKET") and time_in_force in ("GTC", "IOC", "FOK", "MOC")
            and expires_at_ns is None
            and (time_in_force != "MOC" or (order_type == "LIMIT" and not would_take))
        )
        if maker_only:
            unknown_live += ("MAKER_ONLY_NATIVE_EVIDENCE",)
    if not order_valid or (maker_only and would_take):
        return ExecutionScienceVenueCapabilityV1(profile, state.DOCUMENTARY_RULE_CONFLICT, execution_rules, unknown_live)
    if reality_binding is None or metadata is None:
        return ExecutionScienceVenueCapabilityV1(profile, state.NATIVE_BINDING_UNAVAILABLE, execution_rules, unknown_live)
    _require(type(reality_binding) is SelectedVenueRealityBindingV1 and type(metadata) is PublicMetadataSnapshotV1,
             "venue capability requires existing owner-produced typed reality and metadata")
    if not (
        code is reality_binding.profile_id is metadata.profile_id
        and instrument_ref == metadata.instrument_id and instrument_ref in reality_binding.instrument_scope
        and metadata.generation <= reality_binding.generation
        and max(reality_binding.known_at_ns, reality_binding.effective_from_ns, metadata.known_at_ns,
                metadata.effective_from_ns) <= as_of_ns < min(reality_binding.expires_at_ns, metadata.expires_at_ns)
        and (metadata.effective_until_ns_or_none is None or as_of_ns < metadata.effective_until_ns_or_none)
        and metadata.field_lineage and {row[0] for row in metadata.field_lineage} <= set(reality_binding.source_refs)
    ):
        return ExecutionScienceVenueCapabilityV1(profile, state.NATIVE_SCOPE_MISMATCH, execution_rules, unknown_live)
    # These owner-defined shapes do not attest that the supplied metadata values
    # are the original resolved bytes for this current reality binding.
    missing = set(unknown_live[1:]) | set(reality_binding.unavailable_capabilities) | set(metadata.unavailable_fields)
    missing.add("NATIVE_GRID_ORIGINAL_BYTES_UNBOUND")
    return ExecutionScienceVenueCapabilityV1(
        profile, state.NATIVE_BINDING_UNAVAILABLE, execution_rules, tuple(sorted(missing)),
    )


class ExecutionScienceHazardV1(StrEnum):
    VOLATILITY = "VOLATILITY"
    SPREAD = "SPREAD"
    DEPTH_CONTRACTION = "DEPTH_CONTRACTION"
    FILL_CONTRACTION = "FILL_CONTRACTION"
    LATENCY = "LATENCY"
    ADVERSE_SELECTION = "ADVERSE_SELECTION"
    DRAWDOWN = "DRAWDOWN"
    OPERATIONAL = "OPERATIONAL"


class ExecutionScienceShockStateV1(StrEnum):
    POLICY_UNAVAILABLE = "POLICY_UNAVAILABLE"
    EVIDENCE_UNAVAILABLE = "EVIDENCE_UNAVAILABLE"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"
    WITHDRAW_NO_EFFECT = "WITHDRAW_NO_EFFECT"
    THROTTLE_NO_EFFECT = "THROTTLE_NO_EFFECT"
    CONTINUE_NO_EFFECT = "CONTINUE_NO_EFFECT"
    REARM_NO_EFFECT = "REARM_NO_EFFECT"


@dataclass(frozen=True, slots=True)
class ExecutionScienceShockAxisV1:
    hazard: ExecutionScienceHazardV1
    unit: str
    policy_ref: str
    adverse_thresholds: tuple[tuple[Decimal, Decimal], ...]


@dataclass(frozen=True, slots=True)
class ExecutionScienceHazardObservationV1:
    hazard: ExecutionScienceHazardV1
    unit: str
    evidence_ref: str
    adverse_value: Decimal
    observed_at_ns: int
    available_at_ns: int
    valid_until_ns: int


@dataclass(frozen=True, slots=True)
class ExecutionScienceShockReentryInputV1:
    context: ExecutionScienceContextV1
    withdrawal_ref: str
    withdrawn_order_ref: str
    withdrawal_ns: int
    withdrawal_available_ns: int
    reconciliation_ref: str
    reconciliation_withdrawal_ref: str
    reconciled_order_ref: str
    reconciliation_ns: int
    reconciliation_available_ns: int
    requested_quanta: int
    cumulative_filled_quanta: int
    terminal_unfilled_quanta: int
    live_quanta: int
    cooldown_ns: int
    risk_ref: str
    risk_remaining_quanta: int
    risk_available_ns: int
    risk_expiry_ns: int
    decision_quote_ref: str
    priority_snapshot_ref: str




@dataclass(frozen=True, slots=True)
class ExecutionScienceShockInputV1:
    context: ExecutionScienceContextV1
    axes: tuple[ExecutionScienceShockAxisV1, ...]
    observations: tuple[ExecutionScienceHazardObservationV1, ...]
    previous_withdrawal_ref: str | None = None
    reentry: ExecutionScienceShockReentryInputV1 | None = None


@dataclass(frozen=True, slots=True)
class ExecutionScienceShockV1:
    context: ExecutionScienceContextV1
    state: ExecutionScienceShockStateV1
    ceiling_quanta: int | None
    live_quanta_retained: int
    hazard_multipliers: tuple[tuple[ExecutionScienceHazardV1, str, str, Fraction], ...] = ()
    risk_remaining_quanta: int = 0
    reconciliation_ref: str | None = None
    new_exposure_ceiling_quanta: int | None = None
    no_effect_flags: NoEffectFlagsV1 = field(default=NO_EFFECTS_V1, init=False)
    market_calibration_available: bool = field(default=False, init=False)


def _execution_shock_reentry_ready_v1(context, inputs, *, book, remaining_quote_ns, live_quanta):
    reentry = inputs.reentry
    if reentry is None:
        return False
    _require(
        type(reentry) is ExecutionScienceShockReentryInputV1 and reentry.context is context
        and all(_integer(value) for value in (
            reentry.withdrawal_ns, reentry.withdrawal_available_ns, reentry.reconciliation_ns,
            reentry.reconciliation_available_ns, reentry.requested_quanta, reentry.cumulative_filled_quanta,
            reentry.terminal_unfilled_quanta, reentry.live_quanta, reentry.cooldown_ns,
            reentry.risk_remaining_quanta, reentry.risk_available_ns, reentry.risk_expiry_ns,
        )),
        "execution re-entry requires one original context and exact evidence clocks and quantities",
    )
    for ref in (
        reentry.withdrawal_ref, reentry.withdrawn_order_ref, reentry.reconciliation_ref,
        reentry.reconciliation_withdrawal_ref, reentry.reconciled_order_ref, reentry.risk_ref,
        reentry.decision_quote_ref, reentry.priority_snapshot_ref,
    ):
        _native_ident(ref)
    return (
        reentry.withdrawal_ref == reentry.reconciliation_withdrawal_ref == inputs.previous_withdrawal_ref
        and reentry.withdrawn_order_ref == reentry.reconciled_order_ref
        and reentry.reconciliation_ref != reentry.withdrawal_ref
        and reentry.withdrawal_ns <= reentry.withdrawal_available_ns < reentry.reconciliation_ns
        <= reentry.reconciliation_available_ns
        and reentry.cooldown_ns > 0
        and reentry.reconciliation_available_ns + reentry.cooldown_ns < context.decision_ns
        and reentry.requested_quanta > 0
        and reentry.cumulative_filled_quanta + reentry.terminal_unfilled_quanta == reentry.requested_quanta
        and reentry.live_quanta == live_quanta == 0
        and reentry.risk_remaining_quanta > 0
        and reentry.reconciliation_available_ns < reentry.risk_available_ns <= context.decision_ns
        and context.arrival_ns < reentry.risk_expiry_ns
        and reentry.decision_quote_ref == book.decision_ref and reentry.priority_snapshot_ref == book.arrival_ref
        and book.queue_interval is not None and remaining_quote_ns is not None and remaining_quote_ns > 0
    )




def _evaluate_local_execution_shock_v1(
    context, inputs, *, diagnostic_capacity_quanta, new_exposure_maximum, live_quanta, book, remaining_quote_ns,
):
    """Evaluate a complete scope-matched closed table without selecting its parameters."""
    state = ExecutionScienceShockStateV1
    if inputs is None:
        return ExecutionScienceShockV1(context, state.POLICY_UNAVAILABLE, None, live_quanta)
    _require(
        type(inputs) is ExecutionScienceShockInputV1 and inputs.context is context
        and type(inputs.axes) is tuple and len(inputs.axes) <= len(ExecutionScienceHazardV1)
        and type(inputs.observations) is tuple and len(inputs.observations) <= len(ExecutionScienceHazardV1),
        "execution hazard calibration needs its single accepted context and bounded axes",
    )
    latched = inputs.previous_withdrawal_ref is not None
    if latched:
        _native_ident(inputs.previous_withdrawal_ref)
        if not _execution_shock_reentry_ready_v1(
            context, inputs, book=book, remaining_quote_ns=remaining_quote_ns, live_quanta=live_quanta,
        ):
            return ExecutionScienceShockV1(
                context, state.RECONCILIATION_REQUIRED, 0, live_quanta, new_exposure_ceiling_quanta=0,
            )
    else:
        _require(inputs.reentry is None, "execution re-entry cannot bypass prior withdrawal custody")
    if len(inputs.axes) != len(ExecutionScienceHazardV1):
        return ExecutionScienceShockV1(context, state.POLICY_UNAVAILABLE, None, live_quanta)
    if len(inputs.observations) != len(ExecutionScienceHazardV1):
        return ExecutionScienceShockV1(context, state.EVIDENCE_UNAVAILABLE, None, live_quanta)
    multipliers = []
    for hazard, axis, observed in zip(ExecutionScienceHazardV1, inputs.axes, inputs.observations):
        _require(
            type(axis) is ExecutionScienceShockAxisV1 and axis.hazard is hazard
            and type(observed) is ExecutionScienceHazardObservationV1 and observed.hazard is hazard
            and _native_ident(axis.unit) == observed.unit and type(observed.adverse_value) is Decimal
            and type(axis.adverse_thresholds) is tuple and 1 <= len(axis.adverse_thresholds) <= 32,
            "execution hazard axes, units and observations must match the complete ordered policy",
        )
        _native_ident(axis.policy_ref)
        _native_ident(observed.evidence_ref)
        if latched and not (
            inputs.reentry.reconciliation_available_ns < observed.observed_at_ns
            <= observed.available_at_ns <= context.decision_ns
        ):
            return ExecutionScienceShockV1(
                context, state.RECONCILIATION_REQUIRED, 0, live_quanta, new_exposure_ceiling_quanta=0,
            )
        try:
            _require_current_observation(
                observed.observed_at_ns, observed.available_at_ns, observed.valid_until_ns, context.arrival_ns,
            )
        except ContractValidationError as exc:
            if exc.reason_code not in (ReasonCode.FUTURE_CONTEXT, ReasonCode.STALE_CONTEXT):
                raise
            return ExecutionScienceShockV1(context, state.EVIDENCE_UNAVAILABLE, None, live_quanta)
        value = Fraction(_native_bounded_decimal(observed.adverse_value))
        selected = None
        previous = None
        prior_multiplier = _ONE
        for row in axis.adverse_thresholds:
            _require(type(row) is tuple and len(row) == 2 and all(type(item) is Decimal for item in row),
                     "execution hazard calibration requires exact threshold/multiplier pairs")
            threshold, multiplier = (Fraction(_native_bounded_decimal(item)) for item in row)
            _require((previous is None or previous < threshold) and 0 <= multiplier <= prior_multiplier,
                     "execution hazard multipliers must be bounded and nonincreasing with worsening hazard")
            if value >= threshold:
                selected = multiplier
            previous, prior_multiplier = threshold, multiplier
        if selected is None:
            return ExecutionScienceShockV1(context, state.EVIDENCE_UNAVAILABLE, None, live_quanta)
        multipliers.append((hazard, axis.policy_ref, observed.evidence_ref, selected))
    minimum = min(row[3] for row in multipliers)
    if latched:
        if minimum != _ONE:
            return ExecutionScienceShockV1(
                context, state.RECONCILIATION_REQUIRED, 0, live_quanta, tuple(multipliers),
                new_exposure_ceiling_quanta=0,
            )
        return ExecutionScienceShockV1(
            context, state.REARM_NO_EFFECT, min(diagnostic_capacity_quanta, inputs.reentry.risk_remaining_quanta),
            live_quanta, tuple(multipliers), inputs.reentry.risk_remaining_quanta, inputs.reentry.reconciliation_ref,
            min(new_exposure_maximum, inputs.reentry.risk_remaining_quanta),
        )
    ceiling = int(diagnostic_capacity_quanta * minimum)
    disposition = state.WITHDRAW_NO_EFFECT if not minimum else (
        state.THROTTLE_NO_EFFECT if minimum < 1 else state.CONTINUE_NO_EFFECT
    )
    return ExecutionScienceShockV1(
        context, disposition, ceiling, live_quanta, tuple(multipliers),
        new_exposure_ceiling_quanta=int(new_exposure_maximum * minimum),
    )


class ExecutionScienceLegSyncStateV1(StrEnum):
    EVIDENCE_UNAVAILABLE = "EVIDENCE_UNAVAILABLE"
    TIMING_OUTSIDE_BOUND = "TIMING_OUTSIDE_BOUND"
    UNWIND_REQUIRED = "UNWIND_REQUIRED"
    TIMING_BOUND_COMPATIBLE_ONLY = "TIMING_BOUND_COMPATIBLE_ONLY"


@dataclass(frozen=True, slots=True)
class ExecutionScienceLegTimingV1:
    leg_ref: str
    earliest_arrival_ns: int
    latest_arrival_ns: int
    quote_exclusive_expiry_ns: int
    quote_available_at_ns: int
    open_obligation_quanta: int


@dataclass(frozen=True, slots=True)
class ExecutionScienceLegSyncInputV1:
    context: ExecutionScienceContextV1
    semantic_equivalence_ref: str
    conduct_ref: str
    legs: tuple[ExecutionScienceLegTimingV1, ...]
    maximum_cross_leg_separation_ns: int


@dataclass(frozen=True, slots=True)
class ExecutionScienceLegSyncV1:
    context: ExecutionScienceContextV1
    state: ExecutionScienceLegSyncStateV1
    worst_cross_leg_separation_ns: int | None
    outstanding_obligations: tuple[tuple[str, int], ...]
    no_effect_flags: NoEffectFlagsV1 = field(default=NO_EFFECTS_V1, init=False)


def _evaluate_local_execution_leg_sync_v1(context, inputs):
    """Bound timing only, with all unresolved leg obligations carried forward."""
    state = ExecutionScienceLegSyncStateV1
    if inputs is None:
        return ExecutionScienceLegSyncV1(context, state.EVIDENCE_UNAVAILABLE, None, ())
    _require(
        type(inputs) is ExecutionScienceLegSyncInputV1 and inputs.context is context
        and type(inputs.legs) is tuple and 2 <= len(inputs.legs) <= 8
        and _integer(inputs.maximum_cross_leg_separation_ns),
        "execution leg timing needs one context, complete bounded lanes and exact policy",
    )
    _native_ident(inputs.semantic_equivalence_ref)
    _native_ident(inputs.conduct_ref)
    obligations = {}
    for leg in inputs.legs:
        _require(type(leg) is ExecutionScienceLegTimingV1 and _native_ident(leg.leg_ref) not in obligations
                 and all(_integer(value) for value in (
                     leg.earliest_arrival_ns, leg.latest_arrival_ns, leg.quote_available_at_ns,
                     leg.quote_exclusive_expiry_ns, leg.open_obligation_quanta,
                 ))
                 and leg.earliest_arrival_ns <= leg.latest_arrival_ns,
                 "execution leg clock, identity or custody quantity invalid")
        obligations[leg.leg_ref] = leg.open_obligation_quanta
    outstanding = tuple(obligations.items())
    if any(not (
        leg.quote_available_at_ns <= context.decision_ns <= leg.earliest_arrival_ns
        and leg.latest_arrival_ns < leg.quote_exclusive_expiry_ns
    ) for leg in inputs.legs):
        return ExecutionScienceLegSyncV1(context, state.EVIDENCE_UNAVAILABLE, None, outstanding)
    separation = max(
        left.latest_arrival_ns - right.earliest_arrival_ns
        for left in inputs.legs for right in inputs.legs if left is not right
    )
    if any(obligations.values()):
        return ExecutionScienceLegSyncV1(context, state.UNWIND_REQUIRED, separation, outstanding)
    disposition = (
        state.TIMING_OUTSIDE_BOUND if separation > inputs.maximum_cross_leg_separation_ns
        else state.TIMING_BOUND_COMPATIBLE_ONLY
    )
    return ExecutionScienceLegSyncV1(context, disposition, separation, outstanding)
