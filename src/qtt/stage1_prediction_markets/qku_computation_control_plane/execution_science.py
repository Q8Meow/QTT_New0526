"""Private deterministic execution-science computations without effect authority."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from enum import StrEnum
from fractions import Fraction

from .accounting import CostEmbeddingV1, TCADecompositionV1
from .context import (
    _native_bounded_decimal,
    _native_ident,
    _native_retail_finite_decimal_text_v1,
    decimal_context_v1,
)
from .economic_math import implementation_shortfall_v1
from .errors import ContractValidationError, ReasonCode
from .models import (
    NO_EFFECTS_V1, ExecutionEpisodeConformancePayloadV1, NoEffectFlagsV1,
    _LP05_EXECUTION_EPISODE_DEPLOYMENT_PREFIX_V1,
)


_FillState = tuple[int, bool]
_StateCounts = tuple[tuple[_FillState, int], ...]
_Transitions = tuple[tuple[_FillState, _FillState, int], ...]
_MAX_EXACT_INTEGER = 2**63 - 1
_INITIAL_STATE = (0, False)
_ZERO = Fraction(0)
_ONE = Fraction(1)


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


def _assess_execution_science_conformance_v1(
    context: ExecutionScienceConformanceContextV1, fit: ExecutionFillFitV1,
) -> ExecutionScienceConformanceAssessmentV1:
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
    return ExecutionScienceConformanceAssessmentV1(
        context=context, fill_and_queue=ExecutionFillQueueConformanceV1(context, fit),
        tca_and_markout=ExecutionTCAConformanceV1(context), capacity_frontier=ExecutionCapacityConformanceV1(context),
        abstention=ExecutionModelAbstentionV1(context, checks),
    )


@dataclass(slots=True)
class _WorkBudget:
    remaining: int

    def __post_init__(self) -> None:
        _require(_integer(self.remaining) and self.remaining > 0, "positive explicit fill work limit required")

    def charge(self, work: int) -> None:
        if work > self.remaining:
            raise ContractValidationError(ReasonCode.BUDGET_EXCEEDED, "execution fill work limit exceeded")
        self.remaining -= work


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


def _project_horizon(horizon_ns, support_quanta, quantum, probabilities) -> ExecutionFillHorizonV1:
    quantity_masses = dict.fromkeys(support_quanta, _ZERO)
    for (quantity, _terminal), mass in probabilities.items():
        quantity_masses[quantity] += mass
    pmf = tuple(quantity_masses.items())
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
        expected_quantity=quantum * sum((quantity * mass for quantity, mass in pmf), _ZERO),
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
            moving = mass * Fraction(count, at_risk[source])
            next_masses[source] = next_masses.get(source, _ZERO) - moving
            next_masses[target] = next_masses.get(target, _ZERO) + moving
        probabilities = {state: mass for state, mass in next_masses.items() if mass}
        _require(
            sum(probabilities.values(), _ZERO) == _ONE and all(mass > 0 for mass in probabilities.values()),
            "fill state probability mass must remain nonnegative and sum to one",
        )

        if row.time_ns in horizons:
            budget.charge(3 * len(support_quanta) + len(probabilities))
            outputs.append(_project_horizon(row.time_ns, support_quanta, quantum, probabilities))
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
    budget = _WorkBudget(maximum_work)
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
