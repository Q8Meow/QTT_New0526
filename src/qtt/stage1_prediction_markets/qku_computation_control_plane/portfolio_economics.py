"""Private finite portfolio economics under the ST12 computation owner."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from fractions import Fraction
from itertools import combinations, product
from math import lcm, prod
from time import monotonic_ns
from weakref import WeakValueDictionary

from .accounting import (
    AccountingAmountV1, AccountingAndTCAServiceV1, CostEmbeddingV1, JournalAccountV1,
    JournalPostingV1, JournalTransactionV1, NormalBalanceV1, PositionEventClassV1,
    PositionEventV1, ReconciliationStateV1,
)
from .context import exact_decimal
from .errors import ContractValidationError, ReasonCode
from .models import NO_EFFECTS_V1, NoEffectFlagsV1
from .serialization import safe_json_loads


_ZERO = Fraction(0)
_NS_PER_SECOND = 1_000_000_000
_SELECTED = {"KALSHI_US_DCM_DIRECT", "POLYMARKET_US_RETAIL_DIRECT", "GEMINI_TITAN_DIRECT"}


def _require(condition: bool, message: str, reason: ReasonCode = ReasonCode.INVALID_CONTRACT) -> None:
    if not condition:
        raise ContractValidationError(reason, message)


def _text(value: object) -> bool:
    return (type(value) is str and 0 < len(value) <= 512 and value.isascii()
            and all(32 < ord(character) < 127 for character in value))


def _refs(values: object, *, required: bool = False) -> bool:
    return (type(values) is tuple and (bool(values) or not required)
            and all(_text(value) for value in values) and len(values) == len(set(values)))


def _fraction(value: object) -> bool:
    return (type(value) is Fraction
            and max(value.numerator.bit_length(), value.denominator.bit_length()) <= 256)


class PortfolioActionKindV1(StrEnum):
    NO_TRADE = "NO_TRADE"
    ENTER = "ENTER"
    MAKE_WITH_SKEW = "MAKE_WITH_SKEW"
    WAIT = "WAIT"
    CANCEL_REPLACE = "CANCEL_REPLACE"
    WITHDRAW = "WITHDRAW"
    REDUCE = "REDUCE"
    EXIT = "EXIT"
    HOLD = "HOLD"
    SETTLE = "SETTLE"
    HEDGE = "HEDGE"
    REVERSE = "REVERSE"
    REENTER = "REENTER"


_NO_COMMAND = {PortfolioActionKindV1.NO_TRADE, PortfolioActionKindV1.WAIT,
               PortfolioActionKindV1.HOLD, PortfolioActionKindV1.SETTLE}
_INCREASE = {PortfolioActionKindV1.ENTER, PortfolioActionKindV1.MAKE_WITH_SKEW,
             PortfolioActionKindV1.REVERSE, PortfolioActionKindV1.REENTER}


class EconomicComponentClassV1(StrEnum):
    ENTRY = "ENTRY"
    EXIT = "EXIT"
    SETTLEMENT = "SETTLEMENT"
    DIRECT = "DIRECT"
    PRICE = "PRICE"
    NONCOMPLETION = "NONCOMPLETION"
    LATENCY = "LATENCY"
    CAPITAL = "CAPITAL"
    RESOURCE = "RESOURCE"
    OPERATIONAL = "OPERATIONAL"
    EARNED_BENEFIT = "EARNED_BENEFIT"


_GROSS = {EconomicComponentClassV1.ENTRY, EconomicComponentClassV1.EXIT, EconomicComponentClassV1.SETTLEMENT}
_BENEFIT = EconomicComponentClassV1.EARNED_BENEFIT


class PortfolioConstraintKindV1(StrEnum):
    CASH_TOTAL = "CASH_TOTAL"
    CASH_PARTITION_TIME_SCENARIO = "CASH_PARTITION_TIME_SCENARIO"
    TRADE_WORST_LOSS = "TRADE_WORST_LOSS"
    CAMPAIGN_WORST_LOSS = "CAMPAIGN_WORST_LOSS"
    EXPOSURE = "EXPOSURE"
    CAPACITY = "CAPACITY"
    RATE = "RATE"
    MARKET_COUNT = "MARKET_COUNT"


_CASH_CONSTRAINTS = {
    PortfolioConstraintKindV1.CASH_TOTAL, PortfolioConstraintKindV1.CASH_PARTITION_TIME_SCENARIO,
    PortfolioConstraintKindV1.TRADE_WORST_LOSS, PortfolioConstraintKindV1.CAMPAIGN_WORST_LOSS,
}


class PortfolioDecisionStateV1(StrEnum):
    CANDIDATE_NO_EFFECT = "CANDIDATE_NO_EFFECT"
    NO_TRADE = "NO_TRADE"
    NO_TRADE_ONLY_INCUMBENT_FEASIBLE = "NO_TRADE_ONLY_INCUMBENT_FEASIBLE"
    NO_TRADE_UNBOUNDED_LOWER = "NO_TRADE_UNBOUNDED_LOWER"
    NO_TRADE_COMPARISON_UNAVAILABLE = "NO_TRADE_COMPARISON_UNAVAILABLE"
    NO_TRADE_HARD_INPUT_UNAVAILABLE = "NO_TRADE_HARD_INPUT_UNAVAILABLE"
    NO_TRADE_SEARCH_INCOMPLETE = "NO_TRADE_SEARCH_INCOMPLETE"
    SAFE_HOLD_BASELINE_CONSTRAINT_BREACH = "SAFE_HOLD_BASELINE_CONSTRAINT_BREACH"
    POSTED_EXIT_RECONCILED = "POSTED_EXIT_RECONCILED"
    POSTED_SETTLEMENT_RECONCILED = "POSTED_SETTLEMENT_RECONCILED"


class ComparisonBasisV1(StrEnum):
    FINITE_SCENARIO_EXPECTATION = "FINITE_SCENARIO_EXPECTATION"
    PAIRED_REPLICATE_BANK = "PAIRED_REPLICATE_BANK"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class PortfolioEconomicsContextV2:
    context_id: str
    input_lock_id: str
    profile_id: str
    currency: str
    ledger_basis: str
    horizon_ns: int
    source_refs: tuple[str, ...]
    evaluated_at_ns: int | None = None
    no_effect_flags: NoEffectFlagsV1 = field(default=NO_EFFECTS_V1, init=False)

    def __post_init__(self) -> None:
        _require(all(_text(value) for value in (self.context_id, self.input_lock_id, self.ledger_basis))
                 and _refs(self.source_refs, required=True), "portfolio context lacks identity or evidence")
        _require(type(self.profile_id) is str and self.profile_id in _SELECTED,
                 "unselected portfolio profile", ReasonCode.INPUT_SCOPE_MISMATCH)
        _require(self.currency == "USD", "portfolio requires one USD accounting basis",
                 ReasonCode.UNIT_BASIS_MISMATCH)
        _require(type(self.horizon_ns) is int and 0 < self.horizon_ns < 2**63
                 and (self.evaluated_at_ns is None or
                      (type(self.evaluated_at_ns) is int and 0 <= self.evaluated_at_ns < 2**63)),
                 "invalid comparison horizon or evaluation time")


@dataclass(frozen=True, slots=True)
class JointScenarioV1:
    scenario_id: str
    weight: Fraction


@dataclass(frozen=True, slots=True)
class FreshReentryEvidenceV1:
    input_lock_id: str
    parent_campaign_ref: str
    previous_closed_at_ns: int
    fresh_observed_at_ns: int
    exclusive_expiry_ns: int
    price_ref: str
    fill_ref: str
    model_ref: str
    policy_ref: str
    minimum_cooldown_ns: int
    minimum_incremental_cash: Fraction
    prior_lot_ref: str | None = None


@dataclass(frozen=True, slots=True)
class PortfolioActionV1:
    action_id: str
    action_kind: PortfolioActionKindV1
    quantity_quanta: int
    increases_exposure: bool
    command_ref: str | None = None
    native_capability_refs: tuple[str, ...] = ()
    hard_failures: tuple[str, ...] = ()
    reentry: FreshReentryEvidenceV1 | None = None
    size_family_ref: str | None = None


@dataclass(frozen=True, slots=True)
class EconomicComponentLineV2:
    economic_event_id: str
    component_class: EconomicComponentClassV1
    amount_cash: Fraction
    evidence_refs: tuple[str, ...]
    embedded: bool = False
    currency: str | None = None
    ledger_basis: str | None = None

    @property
    def embedding_state(self) -> CostEmbeddingV1:
        return CostEmbeddingV1.ALREADY_EMBEDDED if self.embedded else CostEmbeddingV1.EXPLICIT


@dataclass(frozen=True, slots=True)
class CapitalLockKnotV1:
    offset_ns: int
    locked_cash: Fraction


@dataclass(frozen=True, slots=True)
class FundingReservationV1:
    obligation_ref: str
    amount: AccountingAmountV1
    deducted_from_free_cash: bool


def derive_portfolio_deployable_cash_v1(
    *, settled_spendable: AccountingAmountV1, reserve_floor: AccountingAmountV1,
    owner_protected: AccountingAmountV1, quarantined: AccountingAmountV1,
    reconciliation: ReconciliationStateV1, reservations: tuple[FundingReservationV1, ...],
) -> Fraction:
    """Apply the accepted Day 1 envelope to one reconciled funding partition."""
    amounts = (settled_spendable, reserve_floor, owner_protected, quarantined)
    _require(all(type(amount) is AccountingAmountV1 and amount.currency_or_asset == "USD" for amount in amounts)
             and type(reconciliation) is ReconciliationStateV1 and reserve_floor.decimal >= 50,
             "portfolio funding requires the accepted USD reserve and reconciliation policy",
             ReasonCode.RECONCILIATION_REQUIRED)
    available = AccountingAndTCAServiceV1.deployable_capital(
        settled_spendable_cash=settled_spendable, reserve_cash_floor=reserve_floor,
        owner_protected_cash=owner_protected, quarantined_capital=quarantined,
        reconciliation_state=reconciliation,
    )
    _require(type(reservations) is tuple, "funding obligations require the accepted reservation roster")
    obligations = {}
    for reservation in reservations:
        _require(type(reservation) is FundingReservationV1 and _text(reservation.obligation_ref)
                 and type(reservation.amount) is AccountingAmountV1
                 and reservation.amount.partition == settled_spendable.partition
                 and reservation.amount.decimal >= 0 and type(reservation.deducted_from_free_cash) is bool,
                 "funding reservation requires a nonnegative amount in its originating partition",
                 ReasonCode.UNIT_BASIS_MISMATCH)
        identity = reservation.obligation_ref
        amount = Fraction(reservation.amount.decimal), reservation.deducted_from_free_cash
        _require(identity not in obligations or obligations[identity] == amount,
                 "funding reservation conflicts with the same economic obligation", ReasonCode.DUPLICATE_EVENT_CONFLICT)
        obligations[identity] = amount
    deductions = sum((amount for amount, deducted in obligations.values() if not deducted), _ZERO)
    outside_planning_envelope = max(_ZERO, Fraction(settled_spendable.decimal) - 1000)
    return max(_ZERO, Fraction(available) - outside_planning_envelope - deductions)


@dataclass(frozen=True, slots=True)
class ActionScenarioInputV1:
    scenario_id: str
    components: tuple[EconomicComponentLineV2, ...]
    capital_lock: tuple[CapitalLockKnotV1, ...]
    obligation_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class HeldPortfolioLotV1:
    lot_ref: str
    held_quanta: int
    contract_quantum: Fraction
    reserve_per_contract: Fraction
    obligation_refs: tuple[str, ...]
    source_ref: str


@dataclass(frozen=True, slots=True)
class ForwardHoldingScenarioV1:
    scenario_id: str
    payout_per_contract: Fraction
    settlement_offset_ns: int
    payout_ref: str
    custody_ref: str


@dataclass(frozen=True, slots=True)
class ForwardExitFillV1:
    fill_id: str
    quantity_quanta: int
    executable_bid: Fraction
    fee_cash: Fraction
    offset_ns: int
    fill_ref: str
    fee_receipt_ref: str


@dataclass(frozen=True, slots=True)
class ForwardExitScenarioV1:
    scenario_id: str
    fills: tuple[ForwardExitFillV1, ...]


@dataclass(frozen=True, slots=True)
class ForwardExitPlanV1:
    action_id: str
    requested_quanta: int
    evidence_ref: str
    known_at_ns: int
    exclusive_expiry_ns: int
    scenarios: tuple[ForwardExitScenarioV1, ...]


@dataclass(frozen=True, slots=True)
class ForwardLotScenarioResultV1:
    branch: ActionScenarioInputV1
    filled_quanta: int
    unsettled_quanta: int
    projected_exit_cash: Fraction
    projected_settlement_cash: Fraction
    remainder_after_fill_quanta: int
    terminal_reserved_cash: Fraction


@dataclass(frozen=True, slots=True)
class ForwardLotAlternativeV1:
    action: PortfolioActionV1
    scenarios: tuple[ForwardLotScenarioResultV1, ...]


def _compile_forward_lot_scenario(context, lot, scenario, fills, requested, quote_validity_ns=None):
    horizon = context.horizon_ns
    lineage = set(context.source_refs)
    components = []
    releases = {}
    filled_quanta = 0
    previous_offset = 0
    identities = set()
    projected_exit = _ZERO
    for fill in fills:
        _require(type(fill) is ForwardExitFillV1 and _text(fill.fill_id) and fill.fill_id not in identities
                 and type(fill.quantity_quanta) is int and 0 < fill.quantity_quanta <= requested
                 and _fraction(fill.executable_bid) and 0 < fill.executable_bid <= 1
                 and _fraction(fill.fee_cash) and fill.fee_cash >= 0 and type(fill.offset_ns) is int
                 and previous_offset <= fill.offset_ns <= horizon and fill.offset_ns < scenario.settlement_offset_ns
                 and _text(fill.fill_ref) and _text(fill.fee_receipt_ref)
                 and {fill.fill_ref, fill.fee_receipt_ref} <= lineage,
                 "forward exit requires unique admitted native fills, timed bids and rounded per-fill fees",
                 ReasonCode.INPUT_PACKET_MISMATCH)
        _require(quote_validity_ns is not None and fill.offset_ns < quote_validity_ns,
                 "forward exit fill occurs at or after quote expiry", ReasonCode.FRESHNESS_VIOLATION)
        identities.add(fill.fill_id)
        previous_offset = fill.offset_ns
        filled_quanta += fill.quantity_quanta
        _require(filled_quanta <= requested, "forward fill branch exceeds admitted quantity", ReasonCode.OUT_OF_DOMAIN)
        gross = fill.quantity_quanta * lot.contract_quantum * fill.executable_bid
        projected_exit += gross - fill.fee_cash
        event_id = f"{lot.lot_ref}:{fill.fill_id}"
        components.extend((
            EconomicComponentLineV2(event_id, EconomicComponentClassV1.EXIT, gross, (fill.fill_ref,)),
            EconomicComponentLineV2(event_id, EconomicComponentClassV1.DIRECT, fill.fee_cash, (fill.fee_receipt_ref,)),
        ))
        releases[fill.offset_ns] = releases.get(fill.offset_ns, 0) + fill.quantity_quanta
    remainder_after_fill = lot.held_quanta - filled_quanta
    unsettled = remainder_after_fill
    payout = _ZERO
    if remainder_after_fill and scenario.settlement_offset_ns <= horizon:
        payout = remainder_after_fill * lot.contract_quantum * scenario.payout_per_contract
        refs = tuple(dict.fromkeys((scenario.payout_ref, scenario.custody_ref)))
        components.append(EconomicComponentLineV2(
            lot.lot_ref, EconomicComponentClassV1.SETTLEMENT, payout, refs,
        ))
        releases[scenario.settlement_offset_ns] = remainder_after_fill
        unsettled = 0
    remaining = lot.held_quanta
    knots = []
    reserve_per_quantum = lot.contract_quantum * lot.reserve_per_contract
    for offset in sorted(set(releases) | {0, horizon}):
        remaining -= releases.get(offset, 0)
        knots.append(CapitalLockKnotV1(offset, remaining * reserve_per_quantum))
    branch = ActionScenarioInputV1(scenario.scenario_id, tuple(components), tuple(knots), lot.obligation_refs)
    return ForwardLotScenarioResultV1(
        branch, filled_quanta, unsettled, projected_exit, payout, remainder_after_fill,
        unsettled * reserve_per_quantum,
    )


def compile_forward_lot_cashflows_v1(
    *, context: PortfolioEconomicsContextV2, lot: HeldPortfolioLotV1,
    scenarios: tuple[ForwardHoldingScenarioV1, ...], exits: tuple[ForwardExitPlanV1, ...],
) -> tuple[ForwardLotAlternativeV1, ...]:
    """Project command-free continuations and admitted executable exit branches.

    Position cost basis is a historical accounting input. Each forward branch
    values remaining obligations from the decision cut, and its cash is projected.
    """
    _require(type(context) is PortfolioEconomicsContextV2 and context.evaluated_at_ns is not None,
             "forward lot requires an admitted decision clock", ReasonCode.POINT_IN_TIME_VIOLATION)
    context.__post_init__()
    lineage = set(context.source_refs)
    _require(type(lot) is HeldPortfolioLotV1 and _text(lot.lot_ref) and _text(lot.source_ref)
             and lot.source_ref in lineage and type(lot.held_quanta) is int and 0 < lot.held_quanta < 2**63
             and _fraction(lot.contract_quantum) and lot.contract_quantum > 0
             and _fraction(lot.reserve_per_contract) and lot.reserve_per_contract >= 0
             and _refs(lot.obligation_refs, required=True), "forward lot requires admitted position and custody")
    _require(type(scenarios) is tuple and 0 < len(scenarios) <= 4096
             and all(type(scenario) is ForwardHoldingScenarioV1 and _text(scenario.scenario_id)
                     and _fraction(scenario.payout_per_contract) and 0 <= scenario.payout_per_contract <= 1
                     and type(scenario.settlement_offset_ns) is int and 0 <= scenario.settlement_offset_ns < 2**63
                     and _text(scenario.payout_ref) and _text(scenario.custody_ref)
                     and {scenario.payout_ref, scenario.custody_ref} <= lineage for scenario in scenarios),
             "forward settlement requires complete common scenario payout and custody")
    scenario_ids = tuple(scenario.scenario_id for scenario in scenarios)
    _require(_refs(scenario_ids, required=True) and type(exits) is tuple and len(exits) <= 4096,
             "forward lot scenario or action roster is malformed")
    continuation = tuple(_compile_forward_lot_scenario(context, lot, scenario, (), 0) for scenario in scenarios)
    settlement_refs = tuple(sorted({ref for scenario in scenarios for ref in (scenario.payout_ref, scenario.custody_ref)}))
    alternatives = [
        ForwardLotAlternativeV1(PortfolioActionV1(
            action.value, action, 0, False,
            native_capability_refs=settlement_refs if action is PortfolioActionKindV1.SETTLE else (),
        ), continuation)
        for action in (PortfolioActionKindV1.NO_TRADE, PortfolioActionKindV1.HOLD, PortfolioActionKindV1.SETTLE)
    ]
    for plan in exits:
        _require(type(plan) is ForwardExitPlanV1 and _text(plan.action_id) and _text(plan.evidence_ref)
                 and plan.evidence_ref in lineage and type(plan.requested_quanta) is int
                 and 0 < plan.requested_quanta <= lot.held_quanta
                 and type(plan.scenarios) is tuple and len(plan.scenarios) == len(scenarios)
                 and all(type(row) is ForwardExitScenarioV1 and type(row.fills) is tuple and len(row.fills) <= 4096
                         for row in plan.scenarios)
                 and tuple(row.scenario_id for row in plan.scenarios) == scenario_ids,
                 "forward exit plan does not cover the exact admitted lot, quantity, and scenario family",
                 ReasonCode.INPUT_PACKET_MISMATCH)
        _require(type(plan.known_at_ns) is int and type(plan.exclusive_expiry_ns) is int
                 and 0 <= plan.known_at_ns <= context.evaluated_at_ns < plan.exclusive_expiry_ns < 2**63,
                 "executable exit quote is stale or future at the comparison cut", ReasonCode.FRESHNESS_VIOLATION)
        kind = (PortfolioActionKindV1.EXIT if plan.requested_quanta == lot.held_quanta else PortfolioActionKindV1.REDUCE)
        action = PortfolioActionV1(
            plan.action_id, kind, plan.requested_quanta, False, plan.evidence_ref, (plan.evidence_ref,),
        )
        outcomes = tuple(
            _compile_forward_lot_scenario(
                context, lot, scenario, evidence.fills, plan.requested_quanta,
                plan.exclusive_expiry_ns - context.evaluated_at_ns,
            )
            for scenario, evidence in zip(scenarios, plan.scenarios, strict=True)
        )
        alternatives.append(ForwardLotAlternativeV1(action, outcomes))
    _require(_refs(tuple(row.action.action_id for row in alternatives)), "forward action IDs are duplicated")
    return tuple(sorted(alternatives, key=lambda row: row.action.action_id))


@dataclass(frozen=True, slots=True)
class PortfolioChoiceInputV1:
    choice: tuple[str, ...]
    branches: tuple[ActionScenarioInputV1, ...]
    resource_values: tuple[tuple[str, Fraction], ...]


@dataclass(frozen=True, slots=True)
class PortfolioConstraintV1:
    constraint_id: str
    kind: PortfolioConstraintKindV1
    scope_ref: str
    unit: str
    lower: Fraction
    upper: Fraction
    evidence_ref: str


@dataclass(frozen=True, slots=True)
class PairedActionSamplesV1:
    input_lock_id: str
    dependence_ref: str
    preregistration_ref: str
    common_sample_ids: tuple[str, ...]
    choice_order: tuple[tuple[str, ...], ...]
    cash_rows: tuple[tuple[Fraction, ...], ...]
    exclusive_expiry_ns: int


@dataclass(frozen=True, slots=True)
class PostedCampaignRealizationV1:
    lot_ref: str
    journal: JournalTransactionV1
    postings: tuple[JournalPostingV1, ...]
    accounts: tuple[JournalAccountV1, ...]
    cash_account_id: str
    fee_account_ids: tuple[str, ...]
    position_event: PositionEventV1
    before_contracts: Fraction
    after_contracts: Fraction
    before_cost_basis_cash: Fraction
    after_cost_basis_cash: Fraction
    reconciliation_ref: str


@dataclass(frozen=True, slots=True)
class CampaignChildOutcomeV1:
    child_ref: str
    decision: PortfolioDecisionStateV1
    closed_at_ns: int
    realized_cash_lines: tuple[EconomicComponentLineV2, ...]
    allocated_capacity_quanta: int
    peak_exposure_cash: Fraction
    capital_time_cash_seconds: Fraction
    dependence_ref: str
    reconciled_close_ref: str | None = None
    posted_realizations: tuple[PostedCampaignRealizationV1, ...] = ()


@dataclass(frozen=True, slots=True)
class CampaignLotExposureHistoryV1:
    lot_ref: str
    position_events: tuple[PositionEventV1, ...]


@dataclass(frozen=True, slots=True)
class CampaignHistoryV1:
    campaign_ref: str
    expected_child_refs: tuple[str, ...]
    children: tuple[CampaignChildOutcomeV1, ...]
    opening_realized_cash: Fraction = _ZERO
    realized_ledger_basis: str = "SETTLED"
    lot_exposure_histories: tuple[CampaignLotExposureHistoryV1, ...] = ()


@dataclass(frozen=True, slots=True)
class JointDecisionPolynomialProjectionV36:
    """One exact indicator coefficient per full joint choice, including all branch leaves.

    The full basis represents higher-order interactions without assuming additivity.
    Source identity, scenario alignment and native operand derivation remain resolver duties.
    """

    context: PortfolioEconomicsContextV2
    scenarios: tuple[JointScenarioV1, ...]
    axes: tuple[tuple[PortfolioActionV1, ...], ...]
    choices: tuple[PortfolioChoiceInputV1, ...]
    constraints: tuple[PortfolioConstraintV1, ...]
    baseline_choice: tuple[str, ...]
    current_obligation_refs: tuple[str, ...]
    cash_state_known: bool
    risk_state_known: bool
    custody_known: bool
    cash_hurdle: Fraction
    maximum_choices: int
    work_budget: int
    exact_distribution_ref: str | None = None
    paired_samples: PairedActionSamplesV1 | None = None
    deadline_monotonic_ns: int | None = None
    campaign: CampaignHistoryV1 | None = None
    daily_realized_loss: Fraction = _ZERO
    weekly_realized_loss: Fraction = _ZERO
    daily_loss_cap: Fraction = Fraction(19)
    weekly_loss_cap: Fraction = Fraction(95, 2)


@dataclass(frozen=True, slots=True)
class ActionScenarioOutcomeV2:
    scenario_id: str
    components: tuple[EconomicComponentLineV2, ...]
    gross_cash: Fraction
    explicit_costs: Fraction
    earned_benefits: Fraction
    projected_net_cash: Fraction
    capital_lock: tuple[CapitalLockKnotV1, ...]
    capital_time_cash_seconds: Fraction
    obligation_refs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BranchCashflowScenarioPackV1:
    context: PortfolioEconomicsContextV2
    scenarios: tuple[JointScenarioV1, ...]
    branches_by_choice: tuple[tuple[tuple[str, ...], tuple[ActionScenarioOutcomeV2, ...]], ...]


@dataclass(frozen=True, slots=True)
class ExposureConstraintResultV1:
    constraint: PortfolioConstraintV1
    usage: Fraction
    passed: bool


@dataclass(frozen=True, slots=True)
class ChoiceFeasibilityV1:
    choice: tuple[str, ...]
    constraints: tuple[ExposureConstraintResultV1, ...]
    failures: tuple[str, ...]
    increases_exposure: bool


@dataclass(frozen=True, slots=True)
class PortfolioExposureAndSizingPackV1:
    context: PortfolioEconomicsContextV2
    current_obligation_refs: tuple[str, ...]
    choices: tuple[ChoiceFeasibilityV1, ...]


@dataclass(frozen=True, slots=True)
class PairwiseCashBoundV1:
    left: tuple[str, ...]
    right: tuple[str, ...]
    lower: Fraction
    upper: Fraction


@dataclass(frozen=True, slots=True)
class PortfolioEconomicSensitivityV1:
    arm_id: str
    conditional_assumption_ref: str
    state: PortfolioDecisionStateV1
    selected_choice: tuple[str, ...]
    candidate_incremental_cash: Fraction
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        _require(_text(self.arm_id) and _text(self.conditional_assumption_ref)
                 and type(self.state) is PortfolioDecisionStateV1
                 and _refs(self.selected_choice, required=True) and _fraction(self.candidate_incremental_cash)
                 and _refs(self.reasons), "invalid conditional economic sensitivity")


@dataclass(frozen=True, slots=True)
class NetCashLCBAndNoTradePackV1:
    context: PortfolioEconomicsContextV2
    baseline_choice: tuple[str, ...]
    selected_choice: tuple[str, ...]
    state: PortfolioDecisionStateV1
    comparison_basis: ComparisonBasisV1
    hurdle_cash: Fraction
    comparisons: tuple[PairwiseCashBoundV1, ...]
    equivalent_choices: tuple[tuple[tuple[str, ...], ...], ...]
    finite_order_rank: int | None
    reasons: tuple[str, ...] = ()
    conditional_sensitivities: tuple[PortfolioEconomicSensitivityV1, ...] = ()

    def __post_init__(self) -> None:
        _require(type(self.conditional_sensitivities) is tuple and all(
            type(row) is PortfolioEconomicSensitivityV1 for row in self.conditional_sensitivities
        ) and _refs(tuple(row.arm_id for row in self.conditional_sensitivities)),
                 "conditional sensitivity roster is invalid or duplicated")


@dataclass(frozen=True, slots=True)
class ActionValueEvidenceV2:
    choice: tuple[str, ...]
    expected_net_cash: Fraction
    worst_pairwise_lcb: Fraction | None
    worst_alternative_margin: Fraction | None
    expected_shortfall_cash: Fraction
    expected_capital_time_cash_seconds: Fraction
    robust_opportunity_power: Fraction | None
    capital_normalized_value: Fraction | None
    expected_friction_cash: tuple[tuple[EconomicComponentClassV1, Fraction], ...]
    probability_positive_incremental_cash: Fraction
    expected_earned_benefits_cash: Fraction
    net_to_gross_capture_ratio: Fraction | None
    expected_incremental_cash_over_no_trade: Fraction
    worst_incremental_loss_cash: Fraction
    alpha_survival_ratio: Fraction | None


@dataclass(frozen=True, slots=True)
class MarginalSizeValueV1:
    size_family_ref: str
    smaller_choice: tuple[str, ...]
    larger_choice: tuple[str, ...]
    expected_incremental_cash: Fraction
    comparison_lower_cash: Fraction | None
    expected_incremental_power: Fraction
    expected_incremental_capital_time: Fraction
    incremental_capital_efficiency: Fraction | None


@dataclass(frozen=True, slots=True)
class CampaignAccountingV1:
    campaign_ref: str
    child_refs: tuple[str, ...]
    realized_net_cash: Fraction
    gross_costs: Fraction
    peak_drawdown_cash: Fraction
    allocated_capacity_quanta: int
    peak_exposure_upper_cash: Fraction
    capital_time_cash_seconds: Fraction
    dependence_refs: tuple[str, ...]
    posted_net_cash: Fraction = _ZERO
    remaining_lot_balances: tuple[tuple[str, Fraction, Fraction], ...] = ()


class PortfolioQuantumIRStateV1(StrEnum):
    EXACT_BACKEND_NEUTRAL = "EXACT_BACKEND_NEUTRAL"
    UNAVAILABLE_BASIS = "UNAVAILABLE_BASIS"
    UNAVAILABLE_HARD_INPUTS = "UNAVAILABLE_HARD_INPUTS"
    UNAVAILABLE_HIGHER_ORDER = "UNAVAILABLE_HIGHER_ORDER"
    UNAVAILABLE_WORK_BOUND = "UNAVAILABLE_WORK_BOUND"
    UNAVAILABLE_EXACT_SCALE = "UNAVAILABLE_EXACT_SCALE"


@dataclass(frozen=True, slots=True)
class IntegerPortfolioPolynomialV1:
    name: str
    unit: str
    scale: int
    terms: tuple[tuple[tuple[str, ...], int], ...]
    lower_encoded: int
    upper_encoded: int


@dataclass(frozen=True, slots=True)
class PortfolioQuantumIRProjectionV1:
    state: PortfolioQuantumIRStateV1
    exclusive_action_axes: tuple[tuple[str, ...], ...]
    baseline_choice: tuple[str, ...]
    polynomials: tuple[IntegerPortfolioPolynomialV1, ...] = ()
    original_feasibility_recheck_required: bool = field(default=True, init=False)
    no_effect_flags: NoEffectFlagsV1 = field(default=NO_EFFECTS_V1, init=False)


@dataclass(frozen=True, slots=True)
class ForwardActionValuePackV1:
    context: PortfolioEconomicsContextV2
    axes: tuple[tuple[PortfolioActionV1, ...], ...]
    values: tuple[ActionValueEvidenceV2, ...]
    campaign: CampaignAccountingV1 | None
    marginal_sizes: tuple[MarginalSizeValueV1, ...] = ()
    comparator_ir: PortfolioQuantumIRProjectionV1 | None = None


@dataclass(frozen=True, slots=True)
class EconomicDecisionKernelV1:
    context: PortfolioEconomicsContextV2
    cashflows: BranchCashflowScenarioPackV1
    comparison: NetCashLCBAndNoTradePackV1
    exposure: PortfolioExposureAndSizingPackV1
    forward_values: ForwardActionValuePackV1
    no_effect_flags: NoEffectFlagsV1 = field(default=NO_EFFECTS_V1, init=False)

    def __post_init__(self) -> None:
        _require(type(self.context) is PortfolioEconomicsContextV2 and all(
            type(value) is expected and value.context is self.context for value, expected in (
                (self.cashflows, BranchCashflowScenarioPackV1),
                (self.comparison, NetCashLCBAndNoTradePackV1),
                (self.exposure, PortfolioExposureAndSizingPackV1),
                (self.forward_values, ForwardActionValuePackV1),
            )
        ), "economic roots do not share the original context", ReasonCode.INPUT_PACKET_MISMATCH)


def _normalized_components(
    lines: tuple[EconomicComponentLineV2, ...], *, currency: str, ledger_basis: str,
) -> tuple[EconomicComponentLineV2, ...]:
    _require(type(lines) is tuple and len(lines) <= 4096, "branch cashflow lines must be a bounded tuple")
    normalized = {}
    for line in lines:
        _require(type(line) is EconomicComponentLineV2 and _text(line.economic_event_id)
                 and type(line.component_class) is EconomicComponentClassV1 and _fraction(line.amount_cash)
                 and _refs(line.evidence_refs, required=True) and type(line.embedded) is bool,
                 "cashflow requires identity, exact amount, embedding and evidence")
        kind = line.component_class
        _require(line.currency in (None, currency) and line.ledger_basis in (None, ledger_basis),
                 "cashflow currency or basis differs from the admitted scalar", ReasonCode.UNIT_BASIS_MISMATCH)
        _require(not line.embedded or (kind not in _GROSS and kind is not _BENEFIT),
                 "only cost classes may be embedded", ReasonCode.ACCOUNTING_IMBALANCE)
        _require(line.amount_cash <= 0 if kind is EconomicComponentClassV1.ENTRY else line.amount_cash >= 0,
                 "cashflow sign differs from its accounting class", ReasonCode.ACCOUNTING_IMBALANCE)
        key = (line.economic_event_id, kind)
        prior = normalized.get(key)
        if prior is not None:
            _require((prior.amount_cash, prior.embedding_state) == (line.amount_cash, line.embedding_state),
                     "conflicting representations of one economic obligation", ReasonCode.DUPLICATE_EVENT_CONFLICT)
            line = EconomicComponentLineV2(
                line.economic_event_id, kind, line.amount_cash,
                tuple(sorted(set(prior.evidence_refs + line.evidence_refs))), line.embedded,
                currency, ledger_basis,
            )
        else:
            line = EconomicComponentLineV2(
                line.economic_event_id, kind, line.amount_cash, line.evidence_refs,
                line.embedded, currency, ledger_basis,
            )
        normalized[key] = line
    return tuple(normalized[key] for key in sorted(normalized))


def _cash_totals(lines: tuple[EconomicComponentLineV2, ...]) -> tuple[Fraction, Fraction, Fraction]:
    gross = costs = benefits = _ZERO
    for line in lines:
        if line.component_class in _GROSS:
            gross += line.amount_cash
        elif line.component_class is _BENEFIT:
            benefits += line.amount_cash
        elif not line.embedded:
            costs += line.amount_cash
    return gross, costs, benefits


def _derive_branch(
    branch: ActionScenarioInputV1, scenario_id: str, context: PortfolioEconomicsContextV2,
) -> ActionScenarioOutcomeV2:
    _require(type(branch) is ActionScenarioInputV1 and branch.scenario_id == scenario_id
             and _refs(branch.obligation_refs), "branch lacks the exact common scenario or typed obligations",
             ReasonCode.INPUT_PACKET_MISMATCH)
    knots = branch.capital_lock
    _require(type(knots) is tuple and 2 <= len(knots) <= 4096 and all(
        type(knot) is CapitalLockKnotV1 and type(knot.offset_ns) is int
        and _fraction(knot.locked_cash) and knot.locked_cash >= 0 for knot in knots
    ), "invalid capital lock curve")
    pairs = tuple(zip(knots, knots[1:]))
    _require(knots[0].offset_ns == 0 and knots[-1].offset_ns == context.horizon_ns
             and all(left.offset_ns < right.offset_ns for left, right in pairs)
             and (knots[-1].locked_cash == 0 or bool(branch.obligation_refs)),
             "capital lock must cover the common horizon and retain continuing obligations")
    capital_time = sum((
        left.locked_cash * Fraction(right.offset_ns - left.offset_ns, _NS_PER_SECOND)
        for left, right in pairs
    ), _ZERO)
    lines = _normalized_components(branch.components, currency=context.currency, ledger_basis=context.ledger_basis)
    gross, costs, benefits = _cash_totals(lines)
    return ActionScenarioOutcomeV2(
        scenario_id, lines, gross, costs, benefits, gross - costs + benefits,
        knots, capital_time, tuple(sorted(branch.obligation_refs)),
    )


def _weighted_shortfall(
    losses: tuple[Fraction, ...], weights: tuple[Fraction, ...], confidence: Fraction = Fraction(19, 20),
) -> Fraction:
    tail_mass = 1 - confidence
    remaining = tail_mass
    tail_loss = _ZERO
    for loss, weight in sorted(zip(losses, weights, strict=True), reverse=True):
        allocated = min(weight, remaining)
        tail_loss += allocated * loss
        remaining -= allocated
        if remaining == 0:
            break
    return tail_loss / tail_mass


def _simultaneous_order_rank(choice_count: int, repetitions: int) -> int | None:
    # For p = delta = 1/(80*M), use a shared exact denominator for the binomial CDF.
    denominator = 80 * (choice_count * (choice_count - 1) // 2)
    failure_budget = denominator ** (repetitions - 1)
    mass = (denominator - 1) ** repetitions
    cumulative = mass
    rank = 0
    while rank < repetitions and cumulative <= failure_budget:
        rank += 1
        mass = mass * (repetitions - rank + 1) // (rank * (denominator - 1))
        cumulative += mass
    return rank or None


def _posted_timestamp_ns(value: datetime) -> int:
    difference = value - datetime(1970, 1, 1, tzinfo=UTC)
    return (difference.days * 86_400 + difference.seconds) * _NS_PER_SECOND + difference.microseconds * 1000


def _posted_campaign_cash(realization, *, context, ledger_basis, observed_cut):
    _require(type(realization) is PostedCampaignRealizationV1 and _text(realization.lot_ref)
             and type(realization.journal) is JournalTransactionV1
             and type(realization.position_event) is PositionEventV1
             and type(realization.postings) is tuple and all(type(row) is JournalPostingV1 for row in realization.postings)
             and type(realization.accounts) is tuple and all(type(row) is JournalAccountV1 for row in realization.accounts)
             and _text(realization.cash_account_id) and _refs(realization.fee_account_ids)
             and realization.cash_account_id not in realization.fee_account_ids
             and _text(realization.reconciliation_ref) and realization.reconciliation_ref in context.source_refs,
             "campaign realization requires original position and posted journal reconciliation",
             ReasonCode.RECONCILIATION_REQUIRED)
    event, journal, postings = realization.position_event, realization.journal, realization.postings
    before = (realization.before_contracts, realization.before_cost_basis_cash)
    after = (realization.after_contracts, realization.after_cost_basis_cash)
    _require(all(_fraction(value) and value >= 0 for value in (*before, *after))
             and before[0] > after[0] and before[1] >= after[1]
             and (after[0] > 0 or after[1] == 0),
             "posted realization must consume a comparable quantity and release its cost basis",
             ReasonCode.ACCOUNTING_IMBALANCE)
    quantity_released, basis_released = before[0] - after[0], before[1] - after[1]
    fixed_fixture_exit = (journal.transaction_class == "FIXTURE_REALIZED_EXIT"
                          and journal.description_code == "POSTED_ORIGINAL_FIXTURE_FILL"
                          and journal.authority_class == "DETERMINISTIC_FIXTURE_ONLY")
    settlement_payout = None
    if event.event_class is PositionEventClassV1.SETTLEMENT:
        payload = safe_json_loads(event.canonical_payload_json)
        settled_quantity = payload.get("settled_quantity_text") if type(payload) is dict else None
        payout = payload.get("settled_payout_text") if type(payload) is dict else None
        _require(type(payload) is dict and payload.get("lot_ref") == realization.lot_ref
                 and type(settled_quantity) is str and Fraction(exact_decimal(settled_quantity)) == quantity_released
                 and type(payout) is str
                 and Fraction(event.signed_quantity_text) == 0
                 and journal.transaction_class == "SETTLEMENT",
                 "posted settlement lacks exact lot and quantity finality", ReasonCode.RECONCILIATION_REQUIRED)
        settlement_payout = Fraction(exact_decimal(payout))
    else:
        _require(event.event_class is PositionEventClassV1.ACCEPTED_FILL
                 and Fraction(event.signed_quantity_text) == -quantity_released
                 and (journal.transaction_class == "FILL" or fixed_fixture_exit),
                 "posted exit does not match the original accepted fill", ReasonCode.ACCOUNTING_IMBALANCE)
    _require(Fraction(event.signed_cost_basis_text) == -basis_released
             and event.event_identity in journal.economic_event_refs and journal.reversal_of_transaction_id is None
             and all(row.source_event_ref in journal.economic_event_refs for row in postings),
             "posted cash and position basis do not join one original economic event",
             ReasonCode.ACCOUNTING_IMBALANCE)
    _require(max(_posted_timestamp_ns(row.recorded_at) for row in (event, journal, *postings)) <= observed_cut,
             "posted realization was unavailable at the campaign cut", ReasonCode.POINT_IN_TIME_VIOLATION)
    accounts = {account.account_id: account for account in realization.accounts}
    cash_account = accounts.get(realization.cash_account_id)
    _require(len(accounts) == len(realization.accounts) and cash_account is not None
             and cash_account.account_class in {"ASSET", "AVAILABLE", "AVAILABLE_CASH", "SETTLED_SPENDABLE_CASH"}
             and cash_account.normal_balance is NormalBalanceV1.DEBIT
             and cash_account.ledger_unit in {"USD", "CURRENCY"}
             and (cash_account.currency_or_asset, cash_account.basis) == (context.currency, ledger_basis)
             and all(key in accounts and accounts[key].account_class in {"EXPENSE", "FEE_EXPENSE"}
                     and accounts[key].normal_balance is NormalBalanceV1.DEBIT
                     and (accounts[key].ledger_unit, accounts[key].currency_or_asset, accounts[key].basis)
                     == (cash_account.ledger_unit, context.currency, ledger_basis) for key in realization.fee_account_ids),
             "posted cash and fee accounts do not share the settled accounting partition",
             ReasonCode.UNIT_BASIS_MISMATCH)
    AccountingAndTCAServiceV1.validate_journal(journal, postings, accounts)
    cash_postings = tuple(row for row in postings if row.account_id == realization.cash_account_id)
    fee_postings = tuple(row for row in postings if row.account_id in realization.fee_account_ids)
    _require((bool(cash_postings) or settlement_payout == 0)
             and set(realization.fee_account_ids) == {row.account_id for row in fee_postings},
             "campaign child is missing posted available cash or a named fee", ReasonCode.RECONCILIATION_REQUIRED)
    cash = sum((Fraction(row.signed_conservation_value) for row in cash_postings), _ZERO)
    fees = sum((Fraction(row.signed_conservation_value) for row in fee_postings), _ZERO)
    if fixed_fixture_exit:
        posted_basis = sum((Fraction(row.signed_conservation_value) for row in postings
                            if accounts[row.account_id].account_class == "POSITION_BASIS"), _ZERO)
        _require(posted_basis == -basis_released, "original posted position basis differs from the accepted lot",
                 ReasonCode.ACCOUNTING_IMBALANCE)
    _require(fees >= 0 and cash + fees >= 0 and (settlement_payout is None or settlement_payout == cash + fees),
             "posted realization does not reconcile gross cash, fees and settlement",
             ReasonCode.ACCOUNTING_IMBALANCE)
    return cash, cash - basis_released, fees, before, after


def _campaign_lot_exposure(
    histories: tuple[CampaignLotExposureHistoryV1, ...],
    context: PortfolioEconomicsContextV2,
    posted_cuts: dict[str, tuple[PostedCampaignRealizationV1, tuple[Fraction, Fraction], tuple[Fraction, Fraction]]],
    current_obligation_refs: tuple[str, ...],
) -> tuple[Fraction, Fraction, dict[str, tuple[Fraction, Fraction]]]:
    decision_cut = context.evaluated_at_ns
    _require(decision_cut is not None, "campaign exposure requires an admitted decision cut",
             ReasonCode.POINT_IN_TIME_VIOLATION)
    lineage = set(context.source_refs)
    current_obligations = set(current_obligation_refs)
    seen_events = set()
    joined_postings = set()
    lot_states = {}
    basis_changes: dict[int, Fraction] = {}
    for history in histories:
        lot_ref = history.lot_ref
        _require(_text(lot_ref) and lot_ref in lineage and lot_ref not in lot_states
                 and type(history.position_events) is tuple and 0 < len(history.position_events) <= 4096,
                 "campaign requires unique original lot timelines", ReasonCode.INPUT_PACKET_MISMATCH)
        holdings = (_ZERO, _ZERO)
        prior_effective = prior_recorded = -1
        for sequence, event in enumerate(history.position_events, 1):
            _require(type(event) is PositionEventV1 and event.sequence == sequence
                     and event.event_identity not in seen_events
                     and {event.event_identity, event.causation_id} <= lineage,
                     "campaign lot events are duplicated or outside the complete admitted lineage",
                     ReasonCode.INPUT_PACKET_MISMATCH)
            effective = _posted_timestamp_ns(event.effective_at)
            recorded = _posted_timestamp_ns(event.recorded_at)
            _require(0 <= effective <= recorded <= decision_cut
                     and effective >= prior_effective and recorded >= prior_recorded,
                     "campaign lot event is regressive or unavailable at the decision cut",
                     ReasonCode.POINT_IN_TIME_VIOLATION)
            quantity_delta = Fraction(event.signed_quantity_text)
            basis_delta = Fraction(event.signed_cost_basis_text)
            posted = posted_cuts.get(event.event_identity)
            if event.event_class is PositionEventClassV1.ACCEPTED_FILL and quantity_delta > 0:
                _require(basis_delta >= 0 and posted is None and (sequence == 1 or holdings[0] > 0),
                         "campaign lot opening or accumulation conflicts with its posted disposition",
                         ReasonCode.ACCOUNTING_IMBALANCE)
                after = (holdings[0] + quantity_delta, holdings[1] + basis_delta)
            else:
                _require(
                    (event.event_class is PositionEventClassV1.ACCEPTED_FILL and quantity_delta < 0
                     or event.event_class is PositionEventClassV1.SETTLEMENT)
                    and posted is not None, "campaign lot reduction needs its original posted disposition",
                    ReasonCode.RECONCILIATION_REQUIRED,
                )
                realization, before, after = posted
                _require(realization.lot_ref == lot_ref and realization.position_event == event and before == holdings,
                         "campaign lot quantity and basis differ from the original posted cut",
                         ReasonCode.ACCOUNTING_IMBALANCE)
                joined_postings.add(event.event_identity)
            basis_changes[effective] = basis_changes.get(effective, _ZERO) + after[1] - holdings[1]
            holdings = after
            seen_events.add(event.event_identity)
            prior_effective, prior_recorded = effective, recorded
        _require(holdings[0] == 0 or lot_ref in current_obligations,
                 "open campaign lot is absent from current obligations", ReasonCode.RECONCILIATION_REQUIRED)
        lot_states[lot_ref] = holdings
    _require(joined_postings == posted_cuts.keys(), "campaign timeline omits an original posted disposition",
             ReasonCode.RECONCILIATION_REQUIRED)
    current_basis = peak = capital_time = _ZERO
    previous_cut = min(basis_changes)
    for effective, net_change in sorted(basis_changes.items()):
        capital_time += current_basis * Fraction(effective - previous_cut, _NS_PER_SECOND)
        current_basis += net_change
        peak = max(peak, current_basis)
        previous_cut = effective
    capital_time += current_basis * Fraction(decision_cut - previous_cut, _NS_PER_SECOND)
    return peak, capital_time, lot_states


def _campaign_accounting(
    history: CampaignHistoryV1 | None, context: PortfolioEconomicsContextV2,
    current_obligation_refs: tuple[str, ...],
) -> CampaignAccountingV1 | None:
    if history is None:
        return None
    _require(type(history) is CampaignHistoryV1 and _text(history.campaign_ref)
             and _refs(history.expected_child_refs) and type(history.children) is tuple
             and _fraction(history.opening_realized_cash) and _text(history.realized_ledger_basis)
             and all(type(child) is CampaignChildOutcomeV1 for child in history.children)
             and tuple(child.child_ref for child in history.children) == history.expected_child_refs
             and type(history.lot_exposure_histories) is tuple and len(history.lot_exposure_histories) <= 4096
             and all(type(lot) is CampaignLotExposureHistoryV1 for lot in history.lot_exposure_histories),
             "campaign requires the full admitted child roster")
    current = peak = history.opening_realized_cash
    costs = drawdown = exposure = capital_time = posted_net_cash = _ZERO
    capacity = 0
    previous_closed_at = -1
    realized_transactions = set()
    realized_postings = set()
    posted_cuts = {}
    lots = {}
    dependence = []
    for child in history.children:
        posted_event_class = {
            PortfolioDecisionStateV1.POSTED_EXIT_RECONCILED: PositionEventClassV1.ACCEPTED_FILL,
            PortfolioDecisionStateV1.POSTED_SETTLEMENT_RECONCILED: PositionEventClassV1.SETTLEMENT,
        }.get(child.decision) if type(child.decision) is PortfolioDecisionStateV1 else None
        _require(type(child.closed_at_ns) is int and 0 <= child.closed_at_ns < 2**63
                 and child.closed_at_ns >= previous_closed_at
                 and (context.evaluated_at_ns is None or child.closed_at_ns <= context.evaluated_at_ns)
                 and type(child.allocated_capacity_quanta) is int and 0 <= child.allocated_capacity_quanta < 2**63
                 and _fraction(child.peak_exposure_cash) and child.peak_exposure_cash >= 0
                 and _fraction(child.capital_time_cash_seconds) and child.capital_time_cash_seconds >= 0
                 and type(child.decision) is PortfolioDecisionStateV1 and _text(child.dependence_ref)
                 and child.realized_cash_lines == () and type(child.posted_realizations) is tuple
                 and bool(child.posted_realizations) == (posted_event_class is not None),
                 "invalid or out-of-order realized campaign child")
        child_closures = set()
        for realization in child.posted_realizations:
            cash, net_pnl, fees, before, after = _posted_campaign_cash(
                realization, context=context, ledger_basis=history.realized_ledger_basis, observed_cut=child.closed_at_ns,
            )
            _require(realization.position_event.event_class is posted_event_class,
                     "campaign child class differs from the original posted event", ReasonCode.INPUT_SCOPE_MISMATCH)
            transaction = realization.journal.journal_transaction_id
            postings = set(realization.journal.posting_refs)
            position_event = realization.position_event.event_identity
            _require(transaction not in realized_transactions and not postings & realized_postings
                     and position_event not in posted_cuts,
                     "campaign children reuse an original posted event", ReasonCode.DUPLICATE_EVENT_CONFLICT)
            if history.lot_exposure_histories:
                _require(realization.position_event.causation_id == child.child_ref,
                         "campaign original posted position does not bind to its child", ReasonCode.INPUT_PACKET_MISMATCH)
            else:
                _require(lots.get(realization.lot_ref, before) == before,
                         "campaign lot quantity and basis do not reconcile across children", ReasonCode.ACCOUNTING_IMBALANCE)
                lots[realization.lot_ref] = after
            realized_transactions.add(transaction)
            realized_postings.update(postings)
            posted_cuts[position_event] = (realization, before, after)
            if after[0] == 0:
                child_closures.add(realization.reconciliation_ref)
            posted_net_cash += cash
            current += net_pnl
            peak = max(peak, current)
            drawdown = max(drawdown, peak - current)
            costs += fees
        _require(child.reconciled_close_ref is None or child.reconciled_close_ref in child_closures,
                 "campaign close must reconcile to an original posted whole-position closure",
                 ReasonCode.RECONCILIATION_REQUIRED)
        capacity += child.allocated_capacity_quanta
        if not history.lot_exposure_histories:
            # Legacy child-only histories retain conservative supplied exposure aggregates.
            exposure += child.peak_exposure_cash
            capital_time += child.capital_time_cash_seconds
        dependence.append(child.dependence_ref)
        previous_closed_at = child.closed_at_ns
    if history.lot_exposure_histories:
        exposure, capital_time, lots = _campaign_lot_exposure(
            history.lot_exposure_histories, context, posted_cuts, current_obligation_refs,
        )
    return CampaignAccountingV1(
        history.campaign_ref, history.expected_child_refs, current - history.opening_realized_cash,
        costs, drawdown, capacity, exposure, capital_time, tuple(dependence), posted_net_cash,
        tuple((lot, *state) for lot, state in sorted(lots.items()) if state[0] > 0),
    )


def _validate_projection(projection: JointDecisionPolynomialProjectionV36):
    _require(type(projection) is JointDecisionPolynomialProjectionV36
             and type(projection.context) is PortfolioEconomicsContextV2,
             "an exact owner-compiled economic projection is required", ReasonCode.INPUT_OWNER_MISMATCH)
    projection.context.__post_init__()
    _require(projection.context.no_effect_flags is NO_EFFECTS_V1,
             "portfolio evidence must retain no-effect flags", ReasonCode.RUNTIME_EFFECT_FORBIDDEN)
    _require(_refs(projection.current_obligation_refs) and _refs(projection.baseline_choice, required=True)
             and all(type(value) is bool for value in (
                 projection.cash_state_known, projection.risk_state_known, projection.custody_known,
             )) and _fraction(projection.cash_hurdle) and projection.cash_hurdle >= 0
             and all(type(value) is int and 0 < value < 2**63
                     for value in (projection.maximum_choices, projection.work_budget))
             and (projection.deadline_monotonic_ns is None or
                  (type(projection.deadline_monotonic_ns) is int and projection.deadline_monotonic_ns > 0)),
             "portfolio authority, baseline, or work budget is malformed")
    _require(type(projection.scenarios) is tuple and 0 < len(projection.scenarios) <= 4096 and all(
        type(scenario) is JointScenarioV1 and _text(scenario.scenario_id)
        and _fraction(scenario.weight) and scenario.weight >= 0 for scenario in projection.scenarios
    ), "joint scenarios need identities and exact nonnegative weights")
    scenario_ids = tuple(scenario.scenario_id for scenario in projection.scenarios)
    weights = tuple(scenario.weight for scenario in projection.scenarios)
    _require(_refs(scenario_ids) and sum(weights, _ZERO) == 1,
             "scenario identities must be unique and weighted mass exactly one", ReasonCode.OUT_OF_DOMAIN)
    _require(type(projection.axes) is tuple and 0 < len(projection.axes) <= 16,
             "a bounded portfolio action family is required")
    actions = {}
    axes = []
    for axis in projection.axes:
        _require(type(axis) is tuple and 0 < len(axis) <= 4096, "each opportunity needs admitted alternatives")
        names = []
        for action in axis:
            _require(type(action) is PortfolioActionV1 and _text(action.action_id)
                     and action.action_id not in actions and type(action.action_kind) is PortfolioActionKindV1
                     and type(action.quantity_quanta) is int and 0 <= action.quantity_quanta < 2**63
                     and type(action.increases_exposure) is bool and _refs(action.native_capability_refs)
                     and _refs(action.hard_failures)
                     and (action.size_family_ref is None or (
                         type(action.size_family_ref) is str and action.size_family_ref in projection.context.source_refs
                     )), "malformed or duplicate action alternative")
            no_command = action.action_kind in _NO_COMMAND
            _require((action.command_ref is None if no_command else _text(action.command_ref))
                     and (not action.increases_exposure if no_command else bool(action.quantity_quanta))
                     and (action.action_kind not in _INCREASE or action.increases_exposure)
                     and (action.action_kind is PortfolioActionKindV1.REENTER or action.reentry is None),
                     "action command, size, or increased-exposure class is inconsistent")
            actions[action.action_id] = action
            names.append(action.action_id)
        _require(names == sorted(names) and sum(
            actions[name].action_kind is PortfolioActionKindV1.NO_TRADE for name in names
        ) == 1, "each canonical action axis requires exactly one NO_TRADE")
        axes.append(tuple(names))
    _require(len(projection.baseline_choice) == len(axes) and all(
        name in axis and actions[name].action_kind is PortfolioActionKindV1.NO_TRADE
        for name, axis in zip(projection.baseline_choice, axes, strict=True)
    ), "baseline must select NO_TRADE on every axis")
    return tuple(axes), actions, scenario_ids, weights


def _validate_constraints(projection: JointDecisionPolynomialProjectionV36) -> tuple[PortfolioConstraintV1, ...]:
    day, week = projection.daily_loss_cap, projection.weekly_loss_cap
    daily, weekly = projection.daily_realized_loss, projection.weekly_realized_loss
    _require(all(_fraction(value) and value >= 0 for value in (day, week, daily, weekly))
             and day <= 19 and week <= Fraction(95, 2), "Day 1 realized loss policy may only tighten")
    constraints = projection.constraints
    _require(type(constraints) is tuple and 0 < len(constraints) <= 4096 and all(
        type(row) is PortfolioConstraintV1 and _text(row.constraint_id)
        and type(row.kind) is PortfolioConstraintKindV1 and _text(row.scope_ref)
        and _text(row.unit) and _text(row.evidence_ref) and _fraction(row.lower)
        and _fraction(row.upper) and row.lower <= row.upper and (
            row.kind not in _CASH_CONSTRAINTS or (row.unit == "USD" and row.lower >= 0)
        ) for row in constraints
    ), "hard constraints require exact scoped and evidenced bounds")
    _require(_refs(tuple(row.constraint_id for row in constraints))
             and {row.kind for row in constraints} == set(PortfolioConstraintKindV1),
             "hard constraint roster is incomplete or duplicates an identity", ReasonCode.INCOMPLETE_CONTRACT)
    ceilings = {
        PortfolioConstraintKindV1.CASH_TOTAL: Fraction(950),
        PortfolioConstraintKindV1.TRADE_WORST_LOSS: Fraction(19, 2),
        PortfolioConstraintKindV1.CAMPAIGN_WORST_LOSS: max(_ZERO, min(day - daily, week - weekly)),
    }
    _require(all(row.upper <= ceilings.get(row.kind, row.upper) for row in constraints),
             "constraint exceeds the accepted Day 1 envelope", ReasonCode.PARAMETER_OUT_OF_POLICY)
    return constraints


def _has_fresh_reentry(action: PortfolioActionV1, projection: JointDecisionPolynomialProjectionV36) -> bool:
    context = projection.context
    evidence = action.reentry
    campaign = projection.campaign
    last_close = next((child for child in reversed(campaign.children)
                       if child.reconciled_close_ref is not None and any(
                           realization.reconciliation_ref == child.reconciled_close_ref
                           and (evidence.prior_lot_ref is None or realization.lot_ref == evidence.prior_lot_ref)
                           for realization in child.posted_realizations
                       )), None) if campaign is not None and type(evidence) is FreshReentryEvidenceV1 else None
    return (type(evidence) is FreshReentryEvidenceV1 and campaign is not None
            and evidence.parent_campaign_ref == campaign.campaign_ref
            and evidence.input_lock_id == context.input_lock_id
            and context.evaluated_at_ns is not None and last_close is not None
            and all(type(value) is int and 0 <= value < 2**63 for value in (
                evidence.previous_closed_at_ns, evidence.fresh_observed_at_ns, evidence.exclusive_expiry_ns,
            )) and evidence.previous_closed_at_ns == last_close.closed_at_ns
            and evidence.previous_closed_at_ns < evidence.fresh_observed_at_ns
            <= context.evaluated_at_ns < evidence.exclusive_expiry_ns
            and type(evidence.minimum_cooldown_ns) is int and evidence.minimum_cooldown_ns > 0
            and context.evaluated_at_ns - evidence.previous_closed_at_ns >= evidence.minimum_cooldown_ns
            and _fraction(evidence.minimum_incremental_cash) and evidence.minimum_incremental_cash > 0
            and _refs((evidence.price_ref, evidence.fill_ref, evidence.model_ref, evidence.policy_ref), required=True)
            and {evidence.price_ref, evidence.fill_ref, evidence.model_ref, evidence.policy_ref} <= set(context.source_refs))


def _evaluate_choice(row, projection, actions, constraints, scenario_ids):
    _require(type(row.branches) is tuple and len(row.branches) == len(scenario_ids),
             "choice does not cover the frozen scenario rectangle", ReasonCode.INPUT_PACKET_MISMATCH)
    branches = tuple(
        _derive_branch(branch, scenario, projection.context)
        for branch, scenario in zip(row.branches, scenario_ids, strict=True)
    )
    retained = set(projection.current_obligation_refs)
    if row.choice == projection.baseline_choice:
        _require(all(retained <= set(branch.obligation_refs) for branch in branches),
                 "NO_TRADE must carry every incumbent obligation", ReasonCode.RECONCILIATION_REQUIRED)
    _require(type(row.resource_values) is tuple and len(row.resource_values) == len(constraints)
             and all(type(value) is tuple and len(value) == 2 and value[0] == constraint.constraint_id
                     and _fraction(value[1])
                     for value, constraint in zip(row.resource_values, constraints, strict=True)),
             "choice does not cover the exact hard constraint roster", ReasonCode.INCOMPLETE_CONTRACT)
    results = tuple(
        ExposureConstraintResultV1(constraint, value, constraint.lower <= value <= constraint.upper)
        for (_, value), constraint in zip(row.resource_values, constraints, strict=True)
    )
    selected_actions = tuple(actions[name] for name in row.choice)
    command = any(action.command_ref is not None for action in selected_actions)
    increased = any(action.increases_exposure for action in selected_actions)
    failures = {result.constraint.constraint_id for result in results if not result.passed}
    failures.update(reason for action in selected_actions for reason in action.hard_failures)
    if command and not projection.risk_state_known:
        failures.add("RISK_STATE_UNAVAILABLE")
    if not projection.custody_known and (command or any(
        not retained <= set(branch.obligation_refs) for branch in branches
    )):
        failures.add("CUSTODY_UNKNOWN_RETAIN_MAXIMUM_OBLIGATIONS")
    if increased and not projection.cash_state_known:
        failures.add("RECONCILED_CASH_UNAVAILABLE")
    if increased and (projection.daily_realized_loss >= projection.daily_loss_cap
                      or projection.weekly_realized_loss >= projection.weekly_loss_cap):
        failures.add("REALIZED_LOSS_BREAKER")
    for action in selected_actions:
        if (action.action_kind in {PortfolioActionKindV1.HEDGE, PortfolioActionKindV1.REVERSE,
                                  PortfolioActionKindV1.SETTLE, PortfolioActionKindV1.CANCEL_REPLACE}
                and not action.native_capability_refs):
            failures.add("NATIVE_ACTION_CAPABILITY_UNAVAILABLE")
        if action.action_kind is PortfolioActionKindV1.REENTER and not _has_fresh_reentry(action, projection):
            failures.add("FRESH_REENTRY_EVIDENCE_UNAVAILABLE")
    max_locked = max(knot.locked_cash for branch in branches for knot in branch.capital_lock)
    _require(all(result.usage >= max_locked for result in results
                 if result.constraint.kind is PortfolioConstraintKindV1.CASH_TOTAL),
             "cash requirement understates a branch capital lock", ReasonCode.ACCOUNTING_IMBALANCE)
    return branches, ChoiceFeasibilityV1(row.choice, results, tuple(sorted(failures)), increased)


def _equivalence_groups(cashflows, feasibility, actions, baseline):
    by_behavior = {}
    for choice, branches in cashflows.items():
        facts = feasibility[choice]
        key = (
            tuple((actions[name].command_ref, actions[name].quantity_quanta) for name in choice
                  if actions[name].command_ref is not None),
            facts.increases_exposure, facts.failures,
            tuple(result.usage for result in facts.constraints),
            tuple((tuple((line.economic_event_id, line.component_class, line.amount_cash, line.embedded)
                         for line in branch.components), branch.capital_lock, branch.obligation_refs)
                  for branch in branches),
        )
        by_behavior.setdefault(key, []).append(choice)
    return tuple(
        (baseline, *(choice for choice in group if choice != baseline)) if baseline in group else tuple(group)
        for group in by_behavior.values()
    )


def _deadline_reached(projection) -> bool:
    return projection.deadline_monotonic_ns is not None and monotonic_ns() >= projection.deadline_monotonic_ns


def _over_budget(projection, count, scenarios, line_work, constraint_work, *, replicates=0, representatives=0) -> bool:
    scenario_sort = max(1, (scenarios - 1).bit_length())
    replicate_sort = max(1, (replicates - 1).bit_length())
    work = (count * (scenarios * (1 + scenario_sort) + constraint_work) + line_work
            + representatives * replicates
            + representatives * (representatives - 1) * replicates * (1 + replicate_sort))
    return count > projection.maximum_choices or work > projection.work_budget or _deadline_reached(projection)


def _paired_comparison(projection, representatives, pairs, line_work, choice_count, scenario_count, constraint_count):
    bank = projection.paired_samples
    context = projection.context
    _require(type(bank) is PairedActionSamplesV1 and bank.input_lock_id == context.input_lock_id
             and _refs((bank.dependence_ref, bank.preregistration_ref), required=True)
             and {bank.dependence_ref, bank.preregistration_ref} <= set(context.source_refs)
             and bank.choice_order == representatives and type(bank.common_sample_ids) is tuple
             and len(bank.common_sample_ids) in (1000, 5000) and _refs(bank.common_sample_ids, required=True)
             and type(bank.exclusive_expiry_ns) is int and context.evaluated_at_ns is not None
             and context.evaluated_at_ns < bank.exclusive_expiry_ns
             and type(bank.cash_rows) is tuple and len(bank.cash_rows) == len(bank.common_sample_ids),
             "paired bank unavailable for the exact frozen family and current decision",
             ReasonCode.MODEL_ARTIFACT_REQUIRED)
    repetitions = len(bank.common_sample_ids)
    rank = _simultaneous_order_rank(len(representatives), repetitions)
    if rank is None:
        return rank, (), PortfolioDecisionStateV1.NO_TRADE_UNBOUNDED_LOWER
    if _over_budget(projection, choice_count, scenario_count, line_work, constraint_count,
                    replicates=repetitions, representatives=len(representatives)):
        return None, (), PortfolioDecisionStateV1.NO_TRADE_SEARCH_INCOMPLETE
    _require(all(type(row) is tuple and len(row) == len(representatives)
                 and all(_fraction(value) for value in row) for row in bank.cash_rows),
             "paired cash bank does not cover all frozen choices on common samples",
             ReasonCode.INPUT_PACKET_MISMATCH)
    indices = {choice: index for index, choice in enumerate(representatives)}
    result = []
    for left, right in pairs:
        if _deadline_reached(projection):
            return None, (), PortfolioDecisionStateV1.NO_TRADE_SEARCH_INCOMPLETE
        left_index, right_index = indices[left], indices[right]
        ordered = sorted(row[left_index] - row[right_index] for row in bank.cash_rows)
        lower, upper = ordered[rank - 1], ordered[-rank]
        result.extend((PairwiseCashBoundV1(left, right, lower, upper),
                       PairwiseCashBoundV1(right, left, -upper, -lower)))
    return rank, tuple(result), PortfolioDecisionStateV1.NO_TRADE


def _compare(projection, cashflows, feasibility, groups, weights, line_work, constraints):
    representatives = tuple(group[0] for group in groups)
    feasible = tuple(choice for choice in representatives if not feasibility[choice].failures)
    unavailable = ComparisonBasisV1.UNAVAILABLE
    if len(feasible) == 1:
        unknown = {"RISK_STATE_UNAVAILABLE", "CUSTODY_UNKNOWN_RETAIN_MAXIMUM_OBLIGATIONS", "RECONCILED_CASH_UNAVAILABLE"}
        missing_hard_state = any(unknown.intersection(facts.failures) for facts in feasibility.values())
        state = (PortfolioDecisionStateV1.NO_TRADE_HARD_INPUT_UNAVAILABLE if missing_hard_state
                 else PortfolioDecisionStateV1.NO_TRADE_ONLY_INCUMBENT_FEASIBLE)
        return state, unavailable, None, ()
    pairs = combinations(feasible, 2)
    exact_ref = projection.exact_distribution_ref
    if exact_ref is not None:
        _require(_text(exact_ref) and projection.paired_samples is None,
                 "portfolio cash comparison basis is malformed or ambiguous")
        _require(exact_ref in projection.context.source_refs,
                 "exact scenario distribution is outside accepted lineage", ReasonCode.INPUT_OWNER_MISMATCH)
        pair_count = len(feasible) * (len(feasible) - 1) // 2
        if _over_budget(projection, len(cashflows), len(weights), line_work + pair_count * len(weights), len(constraints)):
            return PortfolioDecisionStateV1.NO_TRADE_SEARCH_INCOMPLETE, unavailable, None, ()
        intervals = []
        for left, right in pairs:
            delta = sum((weight * (lhs.projected_net_cash - rhs.projected_net_cash)
                         for weight, lhs, rhs in zip(weights, cashflows[left], cashflows[right], strict=True)), _ZERO)
            intervals.extend((PairwiseCashBoundV1(left, right, delta, delta),
                              PairwiseCashBoundV1(right, left, -delta, -delta)))
        return (PortfolioDecisionStateV1.NO_TRADE, ComparisonBasisV1.FINITE_SCENARIO_EXPECTATION,
                None, tuple(intervals))
    if projection.paired_samples is None:
        return PortfolioDecisionStateV1.NO_TRADE_COMPARISON_UNAVAILABLE, unavailable, None, ()
    rank, intervals, state = _paired_comparison(
        projection, representatives, pairs, line_work, len(cashflows), len(weights), len(constraints),
    )
    return state, ComparisonBasisV1.PAIRED_REPLICATE_BANK, rank, intervals


def _decision_values(cashflows, incumbent, weights, margins, basis, horizon_ns):
    values = []
    for choice, branches in cashflows.items():
        weighted = tuple(zip(weights, branches, strict=True))
        expected = sum((weight * branch.projected_net_cash for weight, branch in weighted), _ZERO)
        time_locked = sum((weight * branch.capital_time_cash_seconds for weight, branch in weighted), _ZERO)
        margin = margins.get(choice)
        friction = tuple(
            (kind, sum((weight * line.amount_cash for weight, branch in weighted
                        for line in branch.components if line.component_class is kind), _ZERO))
            for kind in EconomicComponentClassV1 if kind not in _GROSS and kind is not _BENEFIT
        )
        benefits = sum((weight * branch.earned_benefits for weight, branch in weighted), _ZERO)
        gross_inflows = sum((weight * line.amount_cash for weight, branch in weighted
                             for line in branch.components if line.component_class in _GROSS
                             and line.amount_cash > 0), _ZERO)
        incremental = tuple(branch.projected_net_cash - baseline.projected_net_cash
                            for branch, baseline in zip(branches, incumbent, strict=True))
        expected_incremental = sum((weight * value for weight, value in zip(weights, incremental, strict=True)), _ZERO)
        gross_incremental = sum((weight * (branch.gross_cash - baseline.gross_cash)
                                 for weight, branch, baseline in zip(weights, branches, incumbent, strict=True)), _ZERO)
        values.append(ActionValueEvidenceV2(
            choice, expected, margin if basis is ComparisonBasisV1.PAIRED_REPLICATE_BANK else None, margin,
            _weighted_shortfall(tuple(-branch.projected_net_cash for branch in branches), weights), time_locked,
            margin / Fraction(horizon_ns, _NS_PER_SECOND) if margin is not None else None,
            margin / time_locked if margin is not None and time_locked > 0 else None, friction,
            sum((weight for weight, value in zip(weights, incremental, strict=True) if value > 0), _ZERO),
            benefits, expected / gross_inflows if gross_inflows > 0 else None,
            expected_incremental, max(_ZERO, -min(incremental)),
            expected_incremental / gross_incremental if gross_incremental > 0 else None,
        ))
    return tuple(values)


def _marginal_size_values(values, actions, groups, comparisons, horizon_ns):
    representatives = {choice: group[0] for group in groups for choice in group}
    bounds = {(interval.left, interval.right): interval.lower for interval in comparisons}
    by_family = {}
    for value in values:
        for axis, name in enumerate(value.choice):
            action = actions[name]
            if action.size_family_ref is not None:
                key = (axis, action.size_family_ref, action.action_kind, value.choice[:axis] + value.choice[axis + 1:])
                by_family.setdefault(key, []).append((action.quantity_quanta, value))
    result = []
    for key, rows in by_family.items():
        rows.sort(key=lambda row: row[0])
        for (old_size, smaller), (new_size, larger) in zip(rows, rows[1:]):
            _require(old_size < new_size, "adjacent sizes within one admitted action family must be distinct")
            cash_delta = larger.expected_net_cash - smaller.expected_net_cash
            time_delta = larger.expected_capital_time_cash_seconds - smaller.expected_capital_time_cash_seconds
            lower = bounds.get((representatives[larger.choice], representatives[smaller.choice]))
            result.append(MarginalSizeValueV1(
                key[1], smaller.choice, larger.choice, cash_delta, lower,
                cash_delta / Fraction(horizon_ns, _NS_PER_SECOND), time_delta,
                cash_delta / time_delta if time_delta > 0 else None,
            ))
    return tuple(result)


def _backend_neutral_projection(projection, axes, values, feasibility, constraints, basis, line_work):
    baseline = projection.baseline_choice
    if basis is not ComparisonBasisV1.FINITE_SCENARIO_EXPECTATION:
        return PortfolioQuantumIRProjectionV1(PortfolioQuantumIRStateV1.UNAVAILABLE_BASIS, axes, baseline)
    constraint_ids = {constraint.constraint_id for constraint in constraints}
    if any(set(facts.failures) - constraint_ids for facts in feasibility.values()):
        return PortfolioQuantumIRProjectionV1(PortfolioQuantumIRStateV1.UNAVAILABLE_HARD_INPUTS, axes, baseline)
    candidate_count = len(values)
    comparison_cost = candidate_count * (candidate_count - 1) // 2 * len(projection.scenarios)
    transform_cost = (len(axes) + 2) * candidate_count * (1 + len(constraints))
    if _over_budget(projection, candidate_count, len(projection.scenarios),
                    line_work + comparison_cost + transform_cost, len(constraints)):
        return PortfolioQuantumIRProjectionV1(PortfolioQuantumIRStateV1.UNAVAILABLE_WORK_BOUND, axes, baseline)
    coefficients = {
        value.choice: (
            value.expected_net_cash, *(fact.usage for fact in feasibility[value.choice].constraints),
        ) for value in values
    }
    # In the complete categorical indicator basis each coordinate difference
    # removes lower-order effects along that axis, including the baseline.
    for axis, incumbent in enumerate(baseline):
        for choice, row in coefficients.items():
            if choice[axis] != incumbent:
                prior = (*choice[:axis], incumbent, *choice[axis + 1:])
                coefficients[choice] = tuple(
                    term - lower for term, lower in zip(row, coefficients[prior], strict=True)
                )
    supported = []
    for choice, row in coefficients.items():
        support = tuple(name for name, incumbent in zip(choice, baseline, strict=True) if name != incumbent)
        if any(row):
            if len(support) > 2:
                return PortfolioQuantumIRProjectionV1(
                    PortfolioQuantumIRStateV1.UNAVAILABLE_HIGHER_ORDER, axes, baseline,
                )
            supported.append((support, row))
    objective_values = tuple(value.expected_net_cash for value in values)
    scalars = (
        ("CONDITIONAL_EXPECTED_CASH", "USD", min(objective_values), max(objective_values)),
        *((row.constraint_id, row.unit, row.lower, row.upper) for row in constraints),
    )
    polynomials = []
    for index, (name, unit, lower, upper) in enumerate(scalars):
        terms = tuple((support, row[index]) for support, row in supported if row[index])
        scale = lcm(lower.denominator, upper.denominator, *(value.denominator for _, value in terms))
        if scale.bit_length() > 256 or any(
            (value * scale).numerator.bit_length() > 256 for value in (lower, upper, *(value for _, value in terms))
        ):
            return PortfolioQuantumIRProjectionV1(PortfolioQuantumIRStateV1.UNAVAILABLE_EXACT_SCALE, axes, baseline)
        polynomials.append(IntegerPortfolioPolynomialV1(
            name, unit, scale, tuple((support, int(coefficient * scale)) for support, coefficient in terms),
            int(lower * scale), int(upper * scale),
        ))
    return PortfolioQuantumIRProjectionV1(
        PortfolioQuantumIRStateV1.EXACT_BACKEND_NEUTRAL, axes, baseline, tuple(polynomials),
    )


def evaluate_portfolio_economics_v1(projection: JointDecisionPolynomialProjectionV36) -> EconomicDecisionKernelV1:
    """Evaluate one complete admitted family, with a state-aware no-command fallback."""
    axes, actions, scenario_ids, weights = _validate_projection(projection)
    constraints = _validate_constraints(projection)
    context = projection.context
    campaign = _campaign_accounting(projection.campaign, context, projection.current_obligation_refs)
    baseline = projection.baseline_choice
    count = prod(map(len, axes))
    _require(type(projection.choices) is tuple and 0 < len(projection.choices) <= count,
             "portfolio requires a bounded sequence of typed choice rows")
    by_choice = {}
    for row in projection.choices:
        _require(type(row) is PortfolioChoiceInputV1 and _refs(row.choice, required=True)
                 and row.choice not in by_choice, "portfolio choice identity is malformed or duplicated")
        by_choice[row.choice] = row
    _require(baseline in by_choice, "portfolio must carry the incumbent choice")
    incumbent, incumbent_facts = _evaluate_choice(by_choice[baseline], projection, actions, constraints, scenario_ids)
    cashflows = {baseline: incumbent}
    feasibility = {baseline: incumbent_facts}
    basis = ComparisonBasisV1.UNAVAILABLE
    selected = baseline
    comparisons = ()
    rank = None
    groups = ((baseline,),)
    reasons = incumbent_facts.failures
    line_work = 0
    if incumbent_facts.failures:
        state = PortfolioDecisionStateV1.SAFE_HOLD_BASELINE_CONSTRAINT_BREACH
    elif _over_budget(projection, count, len(weights), 0, len(constraints)):
        state = PortfolioDecisionStateV1.NO_TRADE_SEARCH_INCOMPLETE
    else:
        line_work = sum(len(branch.components) + len(branch.capital_lock)
                        for row in projection.choices if type(row.branches) is tuple
                        for branch in row.branches if type(branch) is ActionScenarioInputV1
                        and type(branch.components) is tuple and type(branch.capital_lock) is tuple)
        if any(action.size_family_ref is not None for action in actions.values()):
            line_work += len(axes) * count * (1 + (count - 1).bit_length())
        if _over_budget(projection, count, len(weights), line_work, len(constraints)):
            state = PortfolioDecisionStateV1.NO_TRADE_SEARCH_INCOMPLETE
        else:
            ordered_choices = tuple(product(*axes))
            _require(tuple(by_choice) == ordered_choices,
                     "portfolio rows must cover the exact canonical Cartesian family", ReasonCode.INCOMPLETE_CONTRACT)
            for choice in ordered_choices:
                if _deadline_reached(projection):
                    break
                if choice != baseline:
                    cashflows[choice], feasibility[choice] = _evaluate_choice(
                        by_choice[choice], projection, actions, constraints, scenario_ids,
                    )
            if len(cashflows) != count:
                cashflows = {baseline: incumbent}
                feasibility = {baseline: incumbent_facts}
                state = PortfolioDecisionStateV1.NO_TRADE_SEARCH_INCOMPLETE
            else:
                cashflows = {choice: cashflows[choice] for choice in ordered_choices}
                groups = _equivalence_groups(cashflows, feasibility, actions, baseline)
                state, basis, rank, comparisons = _compare(
                    projection, cashflows, feasibility, groups, weights, line_work, constraints,
                )
    margins = {}
    for comparison in comparisons:
        margins[comparison.left] = min(margins.get(comparison.left, comparison.lower), comparison.lower)
    eligible = []
    for choice, value in margins.items():
        hurdles = [projection.cash_hurdle]
        hurdles.extend(actions[name].reentry.minimum_incremental_cash for name in choice
                       if actions[name].action_kind is PortfolioActionKindV1.REENTER)
        if choice != baseline and value > max(hurdles):
            eligible.append(choice)
    _require(len(eligible) <= 1, "portfolio contains contradictory strict simultaneous dominance")
    if eligible:
        selected = eligible[0]
        state = PortfolioDecisionStateV1.CANDIDATE_NO_EFFECT
    values = _decision_values(cashflows, incumbent, weights, margins, basis, context.horizon_ns)
    marginal_sizes = _marginal_size_values(values, actions, groups, comparisons, context.horizon_ns)
    comparator_ir = _backend_neutral_projection(
        projection, axes, values, feasibility, constraints, basis, line_work,
    )
    if _deadline_reached(projection) and state is not PortfolioDecisionStateV1.SAFE_HOLD_BASELINE_CONSTRAINT_BREACH:
        selected = baseline
        state = PortfolioDecisionStateV1.NO_TRADE_SEARCH_INCOMPLETE
    if state is PortfolioDecisionStateV1.NO_TRADE_SEARCH_INCOMPLETE:
        reasons = ("PORTFOLIO_WORK_OR_DEADLINE_EXHAUSTED",)
    elif state in (PortfolioDecisionStateV1.NO_TRADE_HARD_INPUT_UNAVAILABLE,
                   PortfolioDecisionStateV1.NO_TRADE_ONLY_INCUMBENT_FEASIBLE):
        reasons = tuple(sorted({failure for row in feasibility.values() for failure in row.failures}))
    return EconomicDecisionKernelV1(
        context,
        BranchCashflowScenarioPackV1(context, projection.scenarios, tuple(cashflows.items())),
        NetCashLCBAndNoTradePackV1(
            context, baseline, selected, state, basis, projection.cash_hurdle, comparisons, groups, rank, reasons,
        ),
        PortfolioExposureAndSizingPackV1(
            context, projection.current_obligation_refs, tuple(feasibility[choice] for choice in cashflows),
        ),
        ForwardActionValuePackV1(context, projection.axes, values, campaign, marginal_sizes, comparator_ir),
    )


LP06_LP08_COMPUTE_AUDIENCE_V1 = "QKU::LP08::MATH-04::PRECOMPUTE"
_LP06_KERNEL_RECORD_V1 = "LP06_NO_TRADE_KERNEL_ORIGINAL"
_LP06_KERNEL_PRINCIPAL_V1 = "LP06::LOCAL_TEST::MATCHED_BASELINE_ECONOMICS_OWNER"
_LP06_BASELINE_INPUT_ROLES_V1 = (
    ("AP2-G09", "LP06::LOCAL_TEST::ACCOUNTING_OWNER"),
    ("AP2-G10", "LP06::LOCAL_TEST::RISK_OWNER"),
    ("AP2-G11", "LP06::LOCAL_TEST::CUSTODY_OWNER"),
)
_LP06_BASELINE_OUTCOMES_V1 = ("RESOLVES_YES", "RESOLVES_NO", "VOID", "UNRESOLVED_OR_DELAYED")
_LP06_ORIGINAL_BASELINE_AUTHORITIES_V1 = WeakValueDictionary()


@dataclass(frozen=True, slots=True)
class _LP06SignedBaselineOriginalV1:
    body_json: str
    signature_hex: str

    def __post_init__(self):
        _require(type(self.body_json) is str and 0 < len(self.body_json) <= 8192
                 and type(self.signature_hex) is str and len(self.signature_hex) == 128
                 and all(digit in "0123456789abcdef" for digit in self.signature_hex),
                 "LP06 malformed signed original")


def _lp06_baseline_signature_bytes_v1(purpose, body_json):
    return b"QTT-LP06-SYNTHETIC-BASELINE-V1\x00" + purpose.encode("ascii") + b"\x00" + body_json.encode("utf-8")


@dataclass(frozen=True, slots=True)
class _LP06ResearchTrustV1:
    """Verification data that can be carried into the fresh reader."""

    enrollment_ref: str
    decision_ref: str
    subject_ref: str
    verification_keys: tuple[tuple[str, str], ...]
    expires_utc_ns: int
    generation: int


@dataclass(frozen=True, slots=True, weakref_slot=True)
class _LP06OriginalRevocationAuthorityV1:
    """Live issuer custody, held separately from the writer and read trust."""

    trust: _LP06ResearchTrustV1
    publication: object = field(repr=False)
    _revocation_context: object = field(repr=False, compare=False)
    _lock: object = field(repr=False, compare=False)
    _revocations: set[str] = field(default_factory=set, init=False, repr=False, compare=False)

    def _require_current_v1(self, trust, publication):
        with self._lock:
            _require(self.trust is trust and self.publication is publication and not self._revocations,
                     "LP06 original owner scope revoked or outside custody", ReasonCode.CAPABILITY_DENIED)

    def _revoke_v1(self, principal, *, owner_context):
        _require(owner_context is self._revocation_context and principal in dict(self.trust.verification_keys),
                 "LP06 original revocation authority required", ReasonCode.CAPABILITY_DENIED)
        with self._lock:
            self._revocations.add(principal)


@dataclass(frozen=True, slots=True)
class _LP06ResearchNoTradeReadV1:
    kernel: EconomicDecisionKernelV1
    receipt_ref: str
    input_lock_id: str
    owner_binding_ref: str
    evidence_refs: tuple[str, ...]
    evaluation_utc_ns: int
    available_utc_ns: int
    expires_utc_ns: int
    generation: int
    owner_input_refs: Mapping[str, tuple[str, ...]]
    original_current_check: Callable[..., None] = field(repr=False, compare=False)


def _lp06_baseline_root_digests_v1(kernel):
    from dataclasses import fields
    from hashlib import sha256
    from .serialization import deterministic_json

    allowed = (
        PortfolioEconomicsContextV2, NoEffectFlagsV1, BranchCashflowScenarioPackV1, JointScenarioV1,
        ActionScenarioOutcomeV2, CapitalLockKnotV1, NetCashLCBAndNoTradePackV1,
        PortfolioExposureAndSizingPackV1, ChoiceFeasibilityV1, ExposureConstraintResultV1, PortfolioConstraintV1,
        ForwardActionValuePackV1, PortfolioActionV1, ActionValueEvidenceV2, PortfolioQuantumIRProjectionV1,
    )
    enums = (PortfolioActionKindV1, PortfolioConstraintKindV1, PortfolioDecisionStateV1, EconomicComponentClassV1,
             ComparisonBasisV1, PortfolioQuantumIRStateV1)

    def exact(value):
        if value is None or type(value) in (bool, int, str):
            return value
        if type(value) is Fraction:
            _require(_fraction(value), "LP06 kernel rational scale")
            return {"numerator": str(value.numerator), "denominator": str(value.denominator)}
        if type(value) is tuple:
            return tuple(exact(member) for member in value)
        if type(value) in enums:
            return value.value
        _require(type(value) in allowed,
                 f"LP06 kernel root leaf outside the fixed no-command roster: {type(value).__name__}")
        return {"type": type(value).__name__,
                "fields": {member.name: exact(getattr(value, member.name)) for member in fields(value)}}

    _require(type(kernel) is EconomicDecisionKernelV1 and kernel.no_effect_flags is NO_EFFECTS_V1,
             "LP06 requires the original typed economic kernel")
    kernel.__post_init__()
    return {name: sha256(deterministic_json(exact(getattr(kernel, name))).encode("utf-8")).hexdigest()
            for name in ("cashflows", "comparison", "exposure", "forward_values")}


def _lp06_matching_baseline_projection_v1(context, subject, input_lock_id, source_refs, inputs, evaluated_utc_ns):
    from .accounting import CashStateClassV1, CashStateProjectionV1, EntrySideV1, ReconciliationRunV1

    cash, risk, custody = inputs
    cash_fields = {"ledger_basis", "funding_ref", "settled_cash", "reserve_floor", "reserved_cash",
                   "pending_cash", "protected_cash", "quarantined_cash", "account_balance_cut_ns"}
    custody_fields = {"ledger_basis", "snapshot_ref", "inventory_closed", "open_orders", "positions", "obligations",
                      "settled_cash", "account_balance_cut_ns", "scenario_rows", "horizon_ns"}
    risk_fields = {"ledger_basis", "risk_ref", "constraints", "daily_realized_loss", "weekly_realized_loss"}
    _require(set(cash) == cash_fields and set(risk) == risk_fields and set(custody) == custody_fields,
             "LP06 original account, risk or custody roster incomplete", ReasonCode.INPUT_OWNER_MISSING)
    ledger = cash["ledger_basis"]
    evidence_time = cash["account_balance_cut_ns"]
    horizon = custody["horizon_ns"]
    _require(_text(ledger) and _refs((cash["funding_ref"], risk["risk_ref"], custody["snapshot_ref"]), required=True)
             and risk["ledger_basis"] == custody["ledger_basis"] == ledger
             and type(evidence_time) is int and evidence_time == subject.valuation_cutoff_ns <= evaluated_utc_ns
             and custody["account_balance_cut_ns"] == evidence_time and custody["horizon_ns"] == _NS_PER_SECOND
             and custody["inventory_closed"] is True
             and custody["open_orders"] == custody["positions"] == custody["obligations"] == []
             and custody["settled_cash"] == cash["settled_cash"],
             "LP06 flat account, matched cash cut or closed custody unavailable", ReasonCode.RECONCILIATION_REQUIRED)
    _require([cash[name] for name in ("settled_cash", "reserve_floor", "reserved_cash", "pending_cash",
                                      "protected_cash", "quarantined_cash")]
             == ["60.00", "50.00", "0.00", "0.00", "0.00", "0.00"],
             "LP06 cash outside authorized synthetic account", ReasonCode.INPUT_SCOPE_MISMATCH)
    _require(type(custody["scenario_rows"]) is list
             and custody["scenario_rows"] == [
                {"outcome": outcome, "opening_cash": cash["settled_cash"], "closing_cash": cash["settled_cash"],
                 "capital_locked": "0.00", "obligations": []} for outcome in _LP06_BASELINE_OUTCOMES_V1
             ], "LP06 disclosed owner scenarios do not conserve the complete incumbent state")

    def usd(value):
        return AccountingAmountV1(value, "USD", "CURRENCY", ledger, 2, "EXACT_MINOR_UNIT")

    from .persistence import _lp08_utc_v1

    observed = _lp08_utc_v1(evidence_time)
    funding = cash["funding_ref"]
    account_roles = ((NormalBalanceV1.DEBIT, EntrySideV1.DEBIT, "CASH"),
                     (NormalBalanceV1.CREDIT, EntrySideV1.CREDIT, "FUNDING_EQUITY"))
    accounts = {name: JournalAccountV1(name, name, balance, "CURRENCY", "USD", ledger, "ACTIVE")
                for balance, _, name in account_roles}
    postings = tuple(JournalPostingV1(funding + "::" + name, funding, name, side, cash["settled_cash"],
                                       "CURRENCY", "USD", ledger, 2, observed, observed, funding)
                     for _, side, name in account_roles)
    journal = JournalTransactionV1(funding, "SOFTWARE_CONFORMANCE_FUNDING", (funding,),
                                   tuple(posting.posting_id for posting in postings),
                                   observed, observed, "SYNTHETIC_OPENING_CASH", "LOCAL_TEST_ONLY")
    AccountingAndTCAServiceV1.validate_journal(journal, postings, accounts)
    cash_state = CashStateProjectionV1(funding + "::CASH_STATE", CashStateClassV1.SETTLED_SPENDABLE_CASH,
        cash["settled_cash"], "USD", ledger, (funding,), (journal.journal_transaction_id,),
        observed, observed, ReconciliationStateV1.RECONCILED)
    reconciliation = ReconciliationRunV1(funding + "::RECONCILIATION", (cash_state.projection_id,),
        custody["snapshot_ref"], observed, (), ReconciliationStateV1.RECONCILED, False)
    settled, floor, reserved, pending, protected, quarantined = (
        usd(cash[key]) for key in ("settled_cash", "reserve_floor", "reserved_cash", "pending_cash",
                                 "protected_cash", "quarantined_cash")
    )
    AccountingAndTCAServiceV1.validate_reserve_conservation(
        available_cash=settled, reserved_cash=reserved, pending_cash=pending, owner_protected_cash=protected,
        quarantined_cash=quarantined, accepted_cash_basis=usd(custody["settled_cash"]),
    )
    deployable = derive_portfolio_deployable_cash_v1(
        settled_spendable=settled, reserve_floor=floor, owner_protected=protected, quarantined=quarantined,
        reconciliation=reconciliation.terminal_state, reservations=(),
    )
    expected_controls = [
        [kind.value, "USD" if kind in _CASH_CONSTRAINTS else "CONTRACT" if kind is PortfolioConstraintKindV1.EXPOSURE else "COUNT",
         "0", "10" if kind in (PortfolioConstraintKindV1.CASH_TOTAL, PortfolioConstraintKindV1.CASH_PARTITION_TIME_SCENARIO) else "0"]
        for kind in PortfolioConstraintKindV1
    ]
    _require(risk["constraints"] == expected_controls and risk["daily_realized_loss"] == risk["weekly_realized_loss"] == "0"
             and deployable == 10, "LP06 original risk limits or deployable cash incomplete")
    constraints = tuple(PortfolioConstraintV1(risk["risk_ref"] + "::" + name, PortfolioConstraintKindV1(name),
        ledger, unit, Fraction(lower), Fraction(upper), risk["risk_ref"]) for name, unit, lower, upper in risk["constraints"])
    scenario_ref = custody["snapshot_ref"] + "::INVARIANT_NO_TRADE"
    portfolio = PortfolioEconomicsContextV2(context.context_id, input_lock_id, subject.venue_profile_id, "USD", ledger,
        horizon, tuple(dict.fromkeys((*source_refs, reconciliation.run_id, scenario_ref))), evaluated_at_ns=evaluated_utc_ns)
    action = PortfolioActionV1("LP06::LOCAL_TEST::LP08::NO_TRADE", PortfolioActionKindV1.NO_TRADE, 0, False)
    branch = ActionScenarioInputV1(scenario_ref, (), (CapitalLockKnotV1(0, _ZERO), CapitalLockKnotV1(horizon, _ZERO)))
    choice = PortfolioChoiceInputV1((action.action_id,), (branch,), tuple((row.constraint_id, _ZERO) for row in constraints))
    return JointDecisionPolynomialProjectionV36(
        portfolio, (JointScenarioV1(scenario_ref, Fraction(1)),), ((action,),), (choice,), constraints, choice.choice,
        (), cash_state_known=True, risk_state_known=True, custody_known=True, cash_hurdle=_ZERO,
        maximum_choices=1, work_budget=100, exact_distribution_ref=scenario_ref,
    )


def _lp06_matching_baseline_kernel_v1(projection):
    kernel = evaluate_portfolio_economics_v1(projection)
    feasible, = kernel.exposure.choices
    _require(kernel.comparison.state is PortfolioDecisionStateV1.NO_TRADE_ONLY_INCUMBENT_FEASIBLE
             and kernel.comparison.comparison_basis is ComparisonBasisV1.UNAVAILABLE and not kernel.comparison.comparisons
             and not feasible.failures and not feasible.increases_exposure
             and tuple(row.constraint.kind for row in feasible.constraints) == tuple(PortfolioConstraintKindV1)
             and all(row.passed for row in feasible.constraints)
             and kernel.forward_values.values[0].expected_incremental_cash_over_no_trade == _ZERO,
             "LP06 original no-command kernel is incomplete or not feasible")
    return kernel


class _LP06ResearchNoTradeOwnerV1:
    """Original isolated economic owner for one licensed, zero-command LP08 subject."""

    def __init__(self, store, publication, context, trust, *, signer=None, owner_context=None):
        from .persistence import LP08ResearchStoreV1

        roles = (_LP06_KERNEL_PRINCIPAL_V1, *(principal for _, principal in _LP06_BASELINE_INPUT_ROLES_V1))
        authority = (_LP06_ORIGINAL_BASELINE_AUTHORITIES_V1.get((trust.enrollment_ref, trust.decision_ref))
                     if type(trust) is _LP06ResearchTrustV1 else None)
        _require(type(self) is _LP06ResearchNoTradeOwnerV1 and type(store) is LP08ResearchStoreV1
                 and type(trust) is _LP06ResearchTrustV1
                 and trust.enrollment_ref == store._enrollment and trust.generation == store._generation
                 and authority is not None and authority.trust is trust and authority.publication is publication
                 and trust.expires_utc_ns <= store._expires
                 and tuple(principal for principal, _ in trust.verification_keys) == roles
                 and len({value for _, value in trust.verification_keys}) == len(roles)
                 and not ({value for _, value in trust.verification_keys} & {value for _, value in store._roster}),
                 "LP06 exact isolated role enrollment required", ReasonCode.CAPABILITY_DENIED)
        self._store = store
        self._publication = publication
        self._context = context
        self._trust = trust
        self._signer = signer
        self._owner_context = owner_context
        authority._require_current_v1(trust, publication)

    @classmethod
    def _bind_lp08_kernel_issuer_v1(cls, store, *, publication, context, decision_ref, subject,
                                   verification_keys, signer, expires_utc_ns, owner_context):
        from .source_policy import _public_response_expiry_ns_v1

        _require(owner_context is store._contexts.owner and bool(store._keys)
                 and type(verification_keys) is tuple and len(verification_keys) == 3,
                 "LP06 original issuer enrollment required", ReasonCode.CAPABILITY_DENIED)
        with store._lock, store._source_fence_v1(decision_ref) as (entry, original_context):
            _require(entry[0] is publication and original_context == context,
                     "LP06 original portfolio source enrollment differs")
            expiry = min(expires_utc_ns, store._expires, _public_response_expiry_ns_v1(entry[14]))
            store._now_v1(expiry)
            roster = ((_LP06_KERNEL_PRINCIPAL_V1, signer.public_key().public_bytes_raw().hex()), *verification_keys)
            trust = _LP06ResearchTrustV1(store._enrollment, decision_ref, subject.subject_ref, roster, expiry,
                                        store._generation)
            authority = _LP06OriginalRevocationAuthorityV1(trust, publication, owner_context, store._lock)
            scope = (store._enrollment, decision_ref)
            _require(scope not in _LP06_ORIGINAL_BASELINE_AUTHORITIES_V1,
                     "LP06 already enrolled a live authority for this decision", ReasonCode.CAPABILITY_DENIED)
            _LP06_ORIGINAL_BASELINE_AUTHORITIES_V1[scope] = authority
            try:
                owner = cls(store, publication, context, trust, signer=signer, owner_context=owner_context)
                owner._check_subject_v1(subject, context)
            except BaseException:
                del _LP06_ORIGINAL_BASELINE_AUTHORITIES_V1[scope]
                raise
            return owner, trust, authority

    @classmethod
    def _open_lp08_kernel_reader_v1(cls, store, *, trust, decision_ref, publication, context):
        _require(not store._keys and type(trust) is _LP06ResearchTrustV1 and trust.decision_ref == decision_ref,
                 "LP06 requires an independent verification-only store")
        return cls(store, publication, context, trust)

    def _check_subject_v1(self, subject, context):
        from .input_resolver import _LP08OfflineMarketSubjectV1, _resolve_lp08_offline_market_subject_v1

        _require(type(subject) is _LP08OfflineMarketSubjectV1 and subject.subject_ref == self._trust.subject_ref
                 and context == self._context and subject.context_ref == context.context_id
                 and subject == _resolve_lp08_offline_market_subject_v1(self._publication, context=context)
                 and subject.venue_profile_id == "KALSHI_US_DCM_DIRECT" and subject.outcome_side == "YES"
                 and any(Fraction(low) <= Fraction(subject.yes_bid_text) < Fraction(high)
                         and Fraction(tick) == Fraction(1, 200) for low, high, tick in subject.price_bands)
                 and subject.implementation_ref == "MATH-04::1.1R1" and subject.output_schema_ref == "MATH-04::OUTPUT"
                 and tuple(Fraction(value) for value in (
                     subject.yes_bid_text, subject.yes_bid_quantity_text, subject.native_no_bid_text,
                     subject.native_no_bid_quantity_text, subject.derived_yes_ask_text, subject.payout_text,
                 )) == (Fraction(99, 200), Fraction(1, 10), Fraction(49, 100), Fraction(1, 5), Fraction(51, 100), Fraction(1)),
                 "LP06 original LP08 subject, units, grid or scope changed", ReasonCode.INPUT_SCOPE_MISMATCH)

    def _now_v1(self, expiry=None):
        scope = (self._trust.enrollment_ref, self._trust.decision_ref)
        authority = _LP06_ORIGINAL_BASELINE_AUTHORITIES_V1.get(scope)
        _require(authority is not None, "LP06 original owner authority unavailable", ReasonCode.CAPABILITY_DENIED)
        authority._require_current_v1(self._trust, self._publication)
        due = self._trust.expires_utc_ns if expiry is None else min(self._trust.expires_utc_ns, expiry)
        return self._store._now_v1(due)

    @contextmanager
    def _current_source_v1(self, expiry=None):
        with self._store._lock:
            self._now_v1(expiry)
            with self._store._source_fence_v1(self._trust.decision_ref):
                yield
            self._now_v1(expiry)

    def _identity_v1(self, subject, context):
        return dict(enrollment_ref=self._trust.enrollment_ref, decision_ref=self._trust.decision_ref,
                    subject_ref=subject.subject_ref, context_ref=context.context_id,
                    source_publication_ref=subject.publication_record_ref, source_use_action_ref=subject.source_use_action_ref,
                    source_use_generation=subject.source_use_generation, valuation_cutoff_ns=subject.valuation_cutoff_ns,
                    profile_ref=self._store._profile_ref, generation=self._trust.generation)

    def _verify_signed_v1(self, signed, purpose, principal):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from .serialization import deterministic_json

        _require(type(signed) is _LP06SignedBaselineOriginalV1, "LP06 expects an original signed owner envelope")
        key = dict(self._trust.verification_keys)[principal]
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
                bytes.fromhex(signed.signature_hex), _lp06_baseline_signature_bytes_v1(purpose, signed.body_json),
            )
        except (InvalidSignature, ValueError) as error:
            raise ContractValidationError(ReasonCode.EVIDENCE_AUTHORITY_UNAVAILABLE, "LP06 original owner signature rejected") from error
        body = safe_json_loads(signed.body_json)
        _require(type(body) is dict and deterministic_json(body) == signed.body_json
                 and body.get("principal") == principal and body.get("key_ref") == key
                 and body.get("purpose") == purpose and body.get("audience") == LP06_LP08_COMPUTE_AUDIENCE_V1,
                 "LP06 wrong original owner purpose, key or audience", ReasonCode.CAPABILITY_DENIED)
        return body

    def _signed_kernel_record_v1(self, purpose, body):
        from .serialization import deterministic_json

        key = dict(self._trust.verification_keys)[_LP06_KERNEL_PRINCIPAL_V1]
        payload = deterministic_json(dict(body, principal=_LP06_KERNEL_PRINCIPAL_V1, key_ref=key,
                                          purpose=purpose, audience=LP06_LP08_COMPUTE_AUDIENCE_V1))
        signature = self._signer.sign(_lp06_baseline_signature_bytes_v1(purpose, payload))
        return _LP06SignedBaselineOriginalV1(payload, signature.hex())

    def _control_inputs_v1(self, signed_inputs, identity):
        from .persistence import _lp08_ref_v1

        _require(type(signed_inputs) is tuple and len(signed_inputs) == len(_LP06_BASELINE_INPUT_ROLES_V1),
                 "LP06 original G09 G10 G11 inputs required", ReasonCode.INPUT_OWNER_MISSING)
        now = self._now_v1()
        results = []
        for (gate, principal), signed in zip(_LP06_BASELINE_INPUT_ROLES_V1, signed_inputs, strict=True):
            body = self._verify_signed_v1(signed, gate, principal)
            available, expires = body.get("available_utc_ns"), body.get("expires_utc_ns")
            _require(set(body) == {*identity, "principal", "key_ref", "purpose", "audience", "available_utc_ns",
                                  "expires_utc_ns", "original"}
                     and all(body[field] == value for field, value in identity.items())
                     and type(body["original"]) is dict and type(available) is type(expires) is int
                     and identity["valuation_cutoff_ns"] <= available <= now < expires <= self._trust.expires_utc_ns,
                     "LP06 original input context, cutoff or exclusive expiry changed", ReasonCode.INPUT_SCOPE_MISMATCH)
            results.append((_lp08_ref_v1("LP06_" + gate, signed.body_json, signed.signature_hex),
                            available, expires, body["original"]))
        return tuple(results)

    def _register_lp08_inputs_v1(self, *, subject, context, signed_inputs, owner_context):
        from dataclasses import asdict
        from .persistence import _lp08_ref_v1

        _require(self._signer is not None and owner_context is self._owner_context,
                 "LP06 original inputs registration required", ReasonCode.CAPABILITY_DENIED)
        store, decision = self._store, self._trust.decision_ref
        with self._current_source_v1():
            self._check_subject_v1(subject, context)
            identity = self._identity_v1(subject, context)
            inputs = self._control_inputs_v1(signed_inputs, identity)
            ref = _lp08_ref_v1(_LP06_KERNEL_RECORD_V1, "INPUTS", self._trust.enrollment_ref, decision)
            expiry = min(row[2] for row in inputs)
            self._projection_v1(subject, context, ref, self._now_v1(expiry), inputs)
            store._write_v1(_LP06_KERNEL_RECORD_V1, ref, decision,
                dict(form="INPUTS", originals=tuple(asdict(row) for row in signed_inputs)), expires=expiry,
                current=lambda: self._now_v1(expiry))
            return ref

    def _original_row_v1(self, ref, form, *, allow_missing=False):
        with self._store._database_v1(read_only=True) as reader:
            retained = self._store._read_v1(reader, _LP06_KERNEL_RECORD_V1, ref, allow_missing=allow_missing)
        if retained is not None:
            _, body = retained
            _require(set(body) == {"form", "originals"} and body["form"] == form and type(body["originals"]) is list
                     and len(body["originals"]) == (3 if form == "INPUTS" else 1)
                     and all(type(row) is dict and set(row) == {"body_json", "signature_hex"} for row in body["originals"]),
                     "LP06 encoded original row form changed", ReasonCode.EVIDENCE_AUTHORITY_UNAVAILABLE)
        return retained

    def _kernel_record_ref_v1(self, form):
        from .persistence import _lp08_ref_v1

        return _lp08_ref_v1(_LP06_KERNEL_RECORD_V1, form, self._trust.enrollment_ref, self._trust.decision_ref)

    def _projection_v1(self, subject, context, input_envelope_ref, evaluated, originals):
        from .persistence import _lp08_ref_v1

        refs = tuple(row[0] for row in originals)
        lock = _lp08_ref_v1("LP06_BASELINE_LOCK", self._identity_v1(subject, context), input_envelope_ref, refs, evaluated)
        source_refs = tuple(dict.fromkeys((subject.publication_record_ref, subject.source_use_action_ref,
                                          input_envelope_ref, *refs)))
        return _lp06_matching_baseline_projection_v1(context, subject, lock, source_refs,
                                                     tuple(row[3] for row in originals), evaluated), refs

    def _build_kernel_v1(self, subject, context, input_envelope_ref, evaluated):
        _require(input_envelope_ref == self._kernel_record_ref_v1("INPUTS"),
                 "LP06 foreign input receipt", ReasonCode.INPUT_SCOPE_MISMATCH)
        input_record, input_body = self._original_row_v1(input_envelope_ref, "INPUTS")
        identity = self._identity_v1(subject, context)
        signed = tuple(_LP06SignedBaselineOriginalV1(**row) for row in input_body["originals"])
        originals = self._control_inputs_v1(signed, identity)
        expiry = min(row[2] for row in originals)
        _require(max(row[1] for row in originals) <= input_record.observed_utc_ns <= evaluated < expiry
                 and expiry == input_record.expires_utc_ns,
                 "LP06 original owner inputs were unavailable at evaluation", ReasonCode.TASK_ENVELOPE_STALE)
        projection, refs = self._projection_v1(subject, context, input_envelope_ref, evaluated, originals)
        return _lp06_matching_baseline_kernel_v1(projection), refs, expiry, (input_record, input_body)

    def _issue_lp08_kernel_v1(self, *, subject, context, input_envelope_ref, owner_context):
        from dataclasses import asdict
        from .persistence import _lp08_ref_v1

        _require(self._signer is not None and owner_context is self._owner_context,
                 "LP06 original evaluation issuer required", ReasonCode.CAPABILITY_DENIED)
        _require(input_envelope_ref == self._kernel_record_ref_v1("INPUTS"),
                 "LP06 foreign input receipt", ReasonCode.INPUT_SCOPE_MISMATCH)
        store, decision = self._store, self._trust.decision_ref
        kernel_ref, release_ref = (self._kernel_record_ref_v1(form) for form in ("KERNEL", "AVAILABLE"))
        with self._current_source_v1():
            self._check_subject_v1(subject, context)
            identity = self._identity_v1(subject, context)
            if self._original_row_v1(release_ref, "AVAILABLE", allow_missing=True) is not None:
                self._require_current_lp08_kernel_v1(receipt_ref=release_ref, subject=subject, context=context,
                                                    consumer_ref=LP06_LP08_COMPUTE_AUDIENCE_V1)
                return release_ref
            original = self._original_row_v1(kernel_ref, "KERNEL", allow_missing=True)
            if original is None:
                evaluated = self._now_v1()
                kernel, owner_refs, expiry, _ = self._build_kernel_v1(subject, context, input_envelope_ref, evaluated)
                evidence = self._signed_kernel_record_v1("KERNEL", dict(identity,
                    input_envelope_ref=input_envelope_ref, owner_input_refs=owner_refs,
                    input_lock_id=kernel.context.input_lock_id, evaluated_utc_ns=evaluated,
                    expires_utc_ns=expiry, root_digests=_lp06_baseline_root_digests_v1(kernel),
                    decision_state=kernel.comparison.state.value, baseline=kernel.comparison.baseline_choice,
                    comparison_basis=kernel.comparison.comparison_basis.value, paired_predecessor="ABSENT",
                    authorized_effect="DETERMINISTIC_MATH04_RESEARCH_ONLY"))
                store._write_v1(_LP06_KERNEL_RECORD_V1, kernel_ref, decision,
                    dict(form="KERNEL", originals=(asdict(evidence),)), expires=expiry,
                    current=lambda: self._now_v1(expiry))
            _, kernel_row = self._original_row_v1(kernel_ref, "KERNEL")
            signed_kernel, = (_LP06SignedBaselineOriginalV1(**row) for row in kernel_row["originals"])
            verified = self._verify_signed_v1(signed_kernel, "KERNEL", _LP06_KERNEL_PRINCIPAL_V1)
            expiry = verified["expires_utc_ns"]
            _require(verified["input_envelope_ref"] == input_envelope_ref,
                     "LP06 cannot attach another input receipt to the same kernel")
            available = self._now_v1(expiry)
            release = self._signed_kernel_record_v1("AVAILABLE", dict(identity, kernel_ref=kernel_ref,
                kernel_signature_ref=_lp08_ref_v1("LP06_ORIGINAL_KERNEL_SIGNATURE", signed_kernel.signature_hex),
                available_utc_ns=available, expires_utc_ns=expiry))
            store._write_v1(_LP06_KERNEL_RECORD_V1, release_ref, decision,
                dict(form="AVAILABLE", originals=(asdict(release),)), expires=expiry,
                current=lambda: self._now_v1(expiry))
            return release_ref

    def _require_current_lp08_kernel_v1(self, *, receipt_ref, subject, context, consumer_ref):
        from types import MappingProxyType
        from .persistence import _lp08_ref_v1

        _require(consumer_ref == LP06_LP08_COMPUTE_AUDIENCE_V1 and receipt_ref == self._kernel_record_ref_v1("AVAILABLE"),
                 "LP06 original kernel audience or receipt denied", ReasonCode.CAPABILITY_DENIED)
        with self._current_source_v1():
            self._check_subject_v1(subject, context)
            identity = self._identity_v1(subject, context)
            available_record, available_row = self._original_row_v1(receipt_ref, "AVAILABLE")
            available_signed, = (_LP06SignedBaselineOriginalV1(**row) for row in available_row["originals"])
            release = self._verify_signed_v1(available_signed, "AVAILABLE", _LP06_KERNEL_PRINCIPAL_V1)
            kernel_ref = self._kernel_record_ref_v1("KERNEL")
            kernel_record, kernel_row = self._original_row_v1(kernel_ref, "KERNEL")
            signed_kernel, = (_LP06SignedBaselineOriginalV1(**row) for row in kernel_row["originals"])
            verified = self._verify_signed_v1(signed_kernel, "KERNEL", _LP06_KERNEL_PRINCIPAL_V1)
            expiry = verified["expires_utc_ns"]
            evaluated, available = verified["evaluated_utc_ns"], release["available_utc_ns"]
            now = self._now_v1(expiry)
            signed_fields = {*identity, "audience", "purpose", "principal", "key_ref", "expires_utc_ns"}
            _require(set(release) == signed_fields | {"kernel_ref", "kernel_signature_ref", "available_utc_ns"}
                     and set(verified) == signed_fields | {"input_envelope_ref", "owner_input_refs", "input_lock_id",
                        "evaluated_utc_ns", "root_digests", "decision_state", "baseline", "comparison_basis",
                        "paired_predecessor", "authorized_effect"}
                     and all(release.get(field) == verified.get(field) == value for field, value in identity.items())
                     and release["kernel_ref"] == kernel_ref
                     and release["kernel_signature_ref"] == _lp08_ref_v1(
                         "LP06_ORIGINAL_KERNEL_SIGNATURE", signed_kernel.signature_hex,
                     )
                     and expiry == release["expires_utc_ns"] == kernel_record.expires_utc_ns == available_record.expires_utc_ns
                     and type(evaluated) is type(available) is int
                     and subject.valuation_cutoff_ns <= evaluated <= kernel_record.observed_utc_ns <= available
                     <= available_record.observed_utc_ns <= now < expiry,
                     "LP06 original kernel publication clock, digest or scope changed", ReasonCode.EVIDENCE_AUTHORITY_UNAVAILABLE)
            input_ref = verified["input_envelope_ref"]
            kernel, owner_refs, input_expiry, original_inputs = self._build_kernel_v1(subject, context, input_ref, evaluated)
            _require(expiry == input_expiry and verified["owner_input_refs"] == list(owner_refs)
                     and verified["input_lock_id"] == kernel.context.input_lock_id
                     and verified["root_digests"] == _lp06_baseline_root_digests_v1(kernel)
                     and verified["decision_state"] == kernel.comparison.state.value
                     and verified["baseline"] == list(kernel.comparison.baseline_choice)
                     and verified["comparison_basis"] == kernel.comparison.comparison_basis.value
                     and verified["paired_predecessor"] == "ABSENT"
                     and verified["authorized_effect"] == "DETERMINISTIC_MATH04_RESEARCH_ONLY",
                     "LP06 positive proof requires all four exact original roots", ReasonCode.EVIDENCE_AUTHORITY_UNAVAILABLE)

        def current_check(*, validate_parents=False):
            _require(type(validate_parents) is bool, "LP06 original read scope required")
            with self._current_source_v1(expiry):
                self._check_subject_v1(subject, context)
                _require(self._original_row_v1(receipt_ref, "AVAILABLE") == (available_record, available_row),
                         "LP06 original current availability row changed", ReasonCode.EVIDENCE_AUTHORITY_UNAVAILABLE)
                if validate_parents:
                    _require(self._original_row_v1(kernel_ref, "KERNEL") == (kernel_record, kernel_row)
                             and self._original_row_v1(input_ref, "INPUTS") == original_inputs,
                             "LP06 original kernel or owner inputs changed", ReasonCode.EVIDENCE_AUTHORITY_UNAVAILABLE)

        refs_by_gate = MappingProxyType({gate: (ref,) for (gate, _), ref in zip(_LP06_BASELINE_INPUT_ROLES_V1, owner_refs, strict=True)})
        return _LP06ResearchNoTradeReadV1(kernel, receipt_ref, kernel.context.input_lock_id, kernel_ref,
            (receipt_ref, kernel_ref, *kernel.context.source_refs), evaluated, available, expiry,
            self._trust.generation, refs_by_gate, current_check)
