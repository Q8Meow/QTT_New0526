"""ROLE-07 offline research model procedures and bounded data-only artifacts."""

from __future__ import annotations

import json
import math
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass, field, fields
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from typing import Literal

from .context import parse_utc
from .errors import ContractValidationError, ReasonCode
from .implementation_registry import (
    _build_paired_cluster_plan_v36,
    _PAIRED_CLUSTER_PLAN_SCHEMA_V36,
    _PairedClusterPlanSpecV36,
    _PairedClusterPlanV36,
    compute_math_08_brier_score,
    compute_math_09_log_loss,
    compute_math_10_expected_calibration_error_v2,
)


TVP_01_FEATURES = (
    "market_yes_mid_probability",
    "log1p_hours_to_scheduled_resolution",
    "spread_ticks",
    "touch_imbalance",
    "microprice_displacement_ticks",
    "log1p_touch_depth_contracts",
)
TVP_01_UNITS = ("PROBABILITY", "LOG1P_HOURS", "TICKS", "DIMENSIONLESS", "TICKS", "LOG1P_CONTRACTS")
_PROFILES = frozenset(("KALSHI_US_DCM_DIRECT", "POLYMARKET_US_RETAIL_DIRECT", "GEMINI_TITAN_DIRECT"))
_TERMINAL_LEADS = frozenset(("LEAD_30D", "LEAD_7D", "LEAD_24H", "LEAD_6H", "LEAD_1H"))
_CLASSIFICATION_TASKS = frozenset((
    "PM-SETTLEMENT-YES-V2", "PM-QAML-FILL-V2", "PM-TLD-POSITIVE-CASH-V2",
    "PM-PORR-POSITIVE-CASH-V2",
))
_REGRESSION_TASKS = frozenset(("PM-QAML-MARKOUT-V2", "PM-TLD-CASH-V2", "PM-PORR-CASH-V2"))
_PROVENANCE = "SYNTHETIC_CONFORMANCE_ONLY"
_SCHEMA = "QTT_PROBABILITY_MODEL_DATA_ONLY_V2"
_MAX_FEATURES = 32
_MAX_ROWS = 4096
_MAX_ARTIFACT_BYTES = 2 * 1024 * 1024
_MAX_BANK_BYTES = 64 * 1024 * 1024
_BOOTSTRAP_REPLICATES = 1000
_BOOTSTRAP_RANKS = (25, 975)
_MODEL_ENVIRONMENT = "MODEL_WINDOWS::CPYTHON_3.14.7::LP04_WHEEL_LOCK_V1"
_NATIVE_THREAD_SETTINGS = (
    "OMP_NUM_THREADS", "OMP_THREAD_LIMIT", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
    "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS",
)
_MODEL_PINS = (
    ("numpy", "2.5.2"), ("scipy", "1.18.1"), ("scikit-learn", "1.9.0"), ("arch", "8.0.0"),
    ("pytest", "9.1.1"), ("narwhals", "2.0.1"), ("joblib", "1.5.2"), ("threadpoolctl", "3.6.0"),
    ("pandas", "2.3.3"), ("statsmodels", "0.14.6"), ("patsy", "1.0.2"), ("packaging", "26.0"),
    ("python-dateutil", "2.9.0.post0"), ("six", "1.17.0"), ("pytz", "2026.2"), ("tzdata", "2026.2"),
    ("iniconfig", "2.3.0"), ("pluggy", "1.6.0"), ("pygments", "2.19.2"), ("colorama", "0.4.6"),
)

_SCALER_OPTIONS = (("copy", True), ("with_mean", True), ("with_std", True))
_LOGISTIC_OPTIONS = (
    ("C", 1.0), ("l1_ratio", 0.0), ("dual", False), ("tol", 0.0001), ("fit_intercept", True),
    ("intercept_scaling", 1), ("class_weight", None), ("random_state", None), ("solver", "lbfgs"),
    ("max_iter", 100), ("verbose", 0), ("warm_start", False), ("n_jobs", None),
)
_CALIBRATION_OPTIONS = (("method", "sigmoid"), ("cv", None), ("n_jobs", 1), ("ensemble", False))
_HUBER_OPTIONS = (
    ("epsilon", 1.35), ("max_iter", 100), ("alpha", 0.0001), ("warm_start", False),
    ("fit_intercept", True), ("tol", 0.00001),
)


class ProbabilityModelError(ContractValidationError):
    """The numerical stage survives translation to the existing public reason."""

    def __init__(
        self,
        probability_reason: str,
        message: str,
        reason: ReasonCode = ReasonCode.MODEL_ARTIFACT_REQUIRED,
    ) -> None:
        super().__init__(reason, message)
        self.probability_reason = probability_reason


def _require(condition: bool, message: str, *, stage: str = "MODEL_DATA_INVALID") -> None:
    if not condition:
        raise ProbabilityModelError(stage, message)


def _identity(value: object) -> None:
    _require(type(value) is str and 0 < len(value) <= 256 and value.isascii()
             and all(32 < ord(char) < 127 for char in value), "invalid model identity")


def _identities(values: object, *, maximum: int, unique: bool = True) -> None:
    _require(type(values) is tuple and 0 < len(values) <= maximum, "identity vector outside bound")
    for value in values:
        _identity(value)
    if unique:
        _require(len(values) == len(set(values)), "duplicate model identity")


def _binary64(value: object) -> None:
    _require(type(value) is float and math.isfinite(value), "nonfinite or untyped binary64 value")


def _vector(values: object, width: int) -> None:
    _require(type(values) is tuple and len(values) == width, "feature or coefficient width mismatch")
    for value in values:
        _binary64(value)


@dataclass(frozen=True, slots=True)
class ProbabilityArtifactScopeV2:
    task_id: str
    profile_id: str
    sleeve_id: str
    scope_id: str
    cell_manifest_id: str
    contract_family_id: str
    contract_terms_ref: str
    market_scope_ref: str
    feature_pack_id: str
    ordered_feature_names: tuple[str, ...]
    feature_units: tuple[str, ...]
    label_contract_id: str
    label_unit: str
    horizon_or_lead_bucket: str
    source_version_ref: str
    source_epoch_ref: str
    source_rights_ref: str
    environment_ref: str
    dependence_policy_ref: str
    split_policy_ref: str
    estimator_policy_ref: str
    calibration_policy_ref: str
    uncertainty_policy_ref: str
    ood_policy_ref: str
    drift_policy_ref: str
    model_risk_ref: str
    snapshot_ref: str
    use_limit_ref: str
    independent_review_ref: str
    rollback_ref: str
    valid_until_utc: datetime
    provenance: str

    def __post_init__(self) -> None:
        for field in fields(self):
            if field.name not in ("ordered_feature_names", "feature_units", "valid_until_utc"):
                _identity(getattr(self, field.name))
        _identities(self.ordered_feature_names, maximum=_MAX_FEATURES)
        _identities(self.feature_units, maximum=_MAX_FEATURES, unique=False)
        _require(len(self.feature_units) == len(self.ordered_feature_names), "feature units misaligned")
        _require(self.profile_id in _PROFILES, "unselected model profile")
        _require(self.task_id in _CLASSIFICATION_TASKS | _REGRESSION_TASKS, "unselected learned task")
        if self.task_id == "PM-SETTLEMENT-YES-V2":
            _require(
                self.feature_pack_id == "TVP-01"
                and self.ordered_feature_names == TVP_01_FEATURES
                and self.feature_units == TVP_01_UNITS
                and self.horizon_or_lead_bucket in _TERMINAL_LEADS,
                "terminal feature pack, order, units or lead mismatch",
            )
        _require(self.provenance == _PROVENANCE, "unapproved model research scope",
                 stage="MODEL_SCOPE_UNAVAILABLE")
        object.__setattr__(
            self, "valid_until_utc", parse_utc(self.valid_until_utc, field_name="artifact validity")
        )


@dataclass(frozen=True, slots=True)
class ProbabilityQueryV2:
    scope: ProbabilityArtifactScopeV2
    input_lock_id: str
    feature_values: tuple[float, ...]

    def __post_init__(self) -> None:
        _require(type(self.scope) is ProbabilityArtifactScopeV2, "typed query scope required")
        _identity(self.input_lock_id)
        _vector(self.feature_values, len(self.scope.ordered_feature_names))


@dataclass(frozen=True, slots=True)
class ProbabilityObservationV2:
    """An exact-scope observation projected by the admitted feature and label owners."""

    row_id: str
    cluster_id: str
    feature_values: tuple[float, ...]
    target: int | Decimal | None
    lifecycle_state: Literal["FINAL", "PENDING", "VOID", "REOPENED", "INCONSISTENT", "CENSORED"]
    available_at_utc: datetime
    label_matured_at_utc: datetime | None
    label_knowable_at_utc: datetime | None
    feature_ref: str
    label_ref: str
    book_probability_bracket: tuple[Decimal, Decimal] | None = None

    def __post_init__(self) -> None:
        for value in (self.row_id, self.cluster_id, self.feature_ref, self.label_ref):
            _identity(value)
        _require(
            self.lifecycle_state in ("FINAL", "PENDING", "VOID", "REOPENED", "INCONSISTENT", "CENSORED"),
            "unknown research observation lifecycle",
        )
        for name in ("available_at_utc", "label_matured_at_utc", "label_knowable_at_utc"):
            value = getattr(self, name)
            if value is not None or name == "available_at_utc":
                object.__setattr__(self, name, parse_utc(value, field_name=name))
        if self.lifecycle_state == "FINAL":
            _require(
                self.label_matured_at_utc is not None and self.label_knowable_at_utc is not None
                and self.available_at_utc <= self.label_matured_at_utc <= self.label_knowable_at_utc,
                "final label clocks do not follow the feature commit",
            )
        else:
            _require(self.target is None, "censored lifecycle records cannot carry eligible targets")
        if self.book_probability_bracket is not None:
            _require(type(self.book_probability_bracket) is tuple and len(self.book_probability_bracket) == 2
                     and all(type(value) is Decimal and value.is_finite()
                             for value in self.book_probability_bracket)
                     and 0 <= self.book_probability_bracket[0] <= self.book_probability_bracket[1] <= 1,
                     "invalid original YES book probability bracket")


@dataclass(frozen=True, slots=True)
class _ObservationCluster:
    cluster_id: str
    rows: tuple[ProbabilityObservationV2, ...]
    begins_at: datetime
    ends_at: datetime


@dataclass(frozen=True, slots=True)
class ProbabilityFitSamplesV2:
    """Only the fit and calibration samples cross the numerical fit boundary."""

    scope: ProbabilityArtifactScopeV2
    fit_input_lock_id: str
    fit_cutoff: datetime
    maximum_label_horizon: timedelta
    spillover: timedelta
    fit: tuple[_ObservationCluster, ...]
    calibration: tuple[_ObservationCluster, ...]
    final_lineage: tuple[tuple[str, tuple[str, ...]], ...]
    purged_cluster_ids: tuple[str, ...]
    lifecycle_counts: tuple[tuple[str, int], ...]
    split_digest: str


def _lineage(clusters: tuple[_ObservationCluster, ...]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    return tuple((cluster.cluster_id, tuple(row.row_id for row in cluster.rows)) for cluster in clusters)


def _partition_count(total: int) -> tuple[int, int]:
    final = max(30, (total + 4) // 5)
    development = total - final
    calibration = max(100, (development + 4) // 5)
    return development - calibration, development


def _check_classes(clusters: tuple[_ObservationCluster, ...], *, stage: str) -> None:
    _require(
        {row.target for cluster in clusters for row in cluster.rows} == {0, 1},
        f"{stage} requires both exact classes", stage="CLASS_SUPPORT_UNAVAILABLE",
    )


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def _digest(value: object) -> str:
    return sha256(_json_bytes(value)).hexdigest()


def _utc_text(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _is_classification(scope: ProbabilityArtifactScopeV2) -> bool:
    return scope.task_id in _CLASSIFICATION_TASKS


def _scope_record(scope: ProbabilityArtifactScopeV2) -> dict:
    return {
        part.name: _utc_text(scope.valid_until_utc) if part.name == "valid_until_utc"
        else getattr(scope, part.name)
        for part in fields(scope)
    }


def split_probability_observations(
    scope: ProbabilityArtifactScopeV2,
    observations: tuple[ProbabilityObservationV2, ...],
    *,
    fit_input_lock_id: str,
    fit_cutoff: datetime,
    evaluation_cutoff: datetime,
    maximum_label_horizon: timedelta,
    spillover: timedelta,
) -> tuple[ProbabilityFitSamplesV2, tuple[_ObservationCluster, ...]]:
    """Prepare disjoint surfaces from original admitted component and row identities."""
    _require(type(scope) is ProbabilityArtifactScopeV2, "typed fit scope required")
    _identity(fit_input_lock_id)
    fit_cutoff = parse_utc(fit_cutoff, field_name="fit cutoff")
    evaluation_cutoff = parse_utc(evaluation_cutoff, field_name="evaluation cutoff")
    _require(fit_cutoff < evaluation_cutoff < scope.valid_until_utc,
             "fit, evaluation and artifact validity cutoffs are unordered")
    _require(type(maximum_label_horizon) is timedelta and maximum_label_horizon > timedelta()
             and type(spillover) is timedelta and spillover >= timedelta(), "invalid split embargo")
    _require(type(observations) is tuple and len(observations) <= _MAX_ROWS,
             "observation set exceeds bound")
    groups: dict[str, list[ProbabilityObservationV2]] = {}
    lifecycle: Counter[str] = Counter()
    ids: set[str] = set()
    for row in observations:
        _require(type(row) is ProbabilityObservationV2 and row.row_id not in ids,
                 "duplicate or untyped original row")
        ids.add(row.row_id)
        _require(row.available_at_utc <= evaluation_cutoff, "feature commit after evaluation cutoff")
        lifecycle[row.lifecycle_state] += 1
        if row.lifecycle_state != "FINAL":
            continue
        assert row.label_knowable_at_utc is not None
        _require(row.label_knowable_at_utc <= evaluation_cutoff, "label knowledge after evaluation cutoff")
        _vector(row.feature_values, len(scope.ordered_feature_names))
        if _is_classification(scope):
            _require(type(row.target) is int and row.target in (0, 1), "binary label is not exact")
        else:
            _require(type(row.target) is Decimal and row.target.is_finite(), "continuous label is not exact")
        groups.setdefault(row.cluster_id, []).append(row)

    clusters = tuple(sorted((
        _ObservationCluster(
            cluster_id, tuple(sorted(rows, key=lambda row: (row.available_at_utc, row.row_id))),
            min(row.available_at_utc for row in rows),
            max(row.label_knowable_at_utc for row in rows),
        )
        for cluster_id, rows in groups.items()
    ), key=lambda cluster: (cluster.begins_at, cluster.cluster_id)))
    for previous, following in zip(clusters, clusters[1:]):
        _require(previous.ends_at < following.begins_at,
                 "overlapping information intervals lack a common dependence component",
                 stage="DEPENDENCE_METHOD_UNAVAILABLE")
    n_fit, n_development = _partition_count(len(clusters))
    _require(n_fit >= 97, "insufficient pre-purge cluster support", stage="SPLIT_SUPPORT_UNAVAILABLE")
    raw_fit = clusters[:n_fit]
    raw_calibration = clusters[n_fit:n_development]
    final = clusters[n_development:]
    embargo = maximum_label_horizon + spillover
    fit = tuple(cluster for cluster in raw_fit
                if raw_calibration[0].begins_at - cluster.ends_at >= embargo)
    calibration = tuple(cluster for cluster in raw_calibration
                        if final[0].begins_at - cluster.ends_at >= embargo)
    _require(len(fit) >= 97 and len(calibration) >= 100 and len(final) >= 30,
             "insufficient post-embargo cluster support", stage="SPLIT_SUPPORT_UNAVAILABLE")
    _require(calibration[-1].ends_at <= fit_cutoff < final[0].begins_at,
             "fit cutoff admits final surface or excludes required training data")
    if _is_classification(scope):
        for name, surface in (("FIT", fit), ("CALIBRATION", calibration), ("FINAL", final)):
            _check_classes(surface, stage=name)
    retained = {cluster.cluster_id for surface in (fit, calibration) for cluster in surface}
    purged = tuple(cluster.cluster_id for cluster in clusters[:n_development]
                   if cluster.cluster_id not in retained)
    final_lineage = _lineage(final)
    lifecycle_counts = tuple(sorted(lifecycle.items()))
    split_digest = _digest({
        "scope": _scope_record(scope), "fit_input_lock_id": fit_input_lock_id,
        "fit_cutoff": _utc_text(fit_cutoff), "evaluation_cutoff": _utc_text(evaluation_cutoff),
        "maximum_label_horizon": str(maximum_label_horizon), "spillover": str(spillover),
        "fit": _lineage(fit), "calibration": _lineage(calibration), "final": final_lineage,
        "purged": purged, "lifecycle": lifecycle_counts,
        "development_values": [
            [row.row_id, [value.hex() for value in row.feature_values],
             row.target if type(row.target) is int else str(row.target),
             [str(value) for value in row.book_probability_bracket]
             if row.book_probability_bracket is not None else None]
            for surface in (fit, calibration) for cluster in surface for row in cluster.rows
        ],
        "observations": [
            [
                row.row_id, row.cluster_id, row.feature_ref, row.label_ref, row.lifecycle_state,
                _utc_text(row.available_at_utc),
                _utc_text(row.label_matured_at_utc) if row.label_matured_at_utc is not None else None,
                _utc_text(row.label_knowable_at_utc) if row.label_knowable_at_utc is not None else None,
            ]
            for row in sorted(observations, key=lambda item: item.row_id)
        ],
    })
    samples = ProbabilityFitSamplesV2(
        scope, fit_input_lock_id, fit_cutoff, maximum_label_horizon, spillover,
        fit, calibration, final_lineage, purged, lifecycle_counts, split_digest,
    )
    return samples, final


@dataclass(frozen=True, slots=True)
class DependenceMethodV2:
    method: Literal["PAIRED_IID_CLUSTERS", "PAIRED_STATIONARY_CLUSTERS"]
    acceptance_ref: str
    resource_policy_ref: str
    master_seed: int
    block_length: int | None = None
    stationary_reference_ref: str | None = None

    def __post_init__(self) -> None:
        _identity(self.acceptance_ref)
        _identity(self.resource_policy_ref)
        _require(
            type(self.master_seed) is int and 0 <= self.master_seed < 2**64,
            "missing exact resampling seed", stage="DEPENDENCE_METHOD_UNAVAILABLE",
        )
        if self.method == "PAIRED_STATIONARY_CLUSTERS":
            _identity(self.stationary_reference_ref)
            _require(type(self.block_length) is int and 1 <= self.block_length <= _MAX_ROWS,
                     "missing accepted stationary block length", stage="DEPENDENCE_METHOD_UNAVAILABLE")
        else:
            _require(self.method == "PAIRED_IID_CLUSTERS" and self.block_length is None
                     and self.stationary_reference_ref is None,
                     "missing accepted exchangeability or dependence method",
                     stage="DEPENDENCE_METHOD_UNAVAILABLE")


@dataclass(frozen=True, slots=True)
class _ScalerParametersV2:
    mean: tuple[float, ...]
    variance: tuple[float, ...]
    scale: tuple[float, ...]
    n_samples_seen: int

    def __post_init__(self) -> None:
        _require(type(self.mean) is tuple and 0 < len(self.mean) <= _MAX_FEATURES, "invalid scaler width")
        for vector in (self.mean, self.variance, self.scale):
            _vector(vector, len(self.mean))
        _require(all(value > 0.0 for value in self.variance + self.scale),
                 "nonpositive selected-feature variance or scale", stage="SELECTED_VARIANCE_UNAVAILABLE")
        _require(type(self.n_samples_seen) is int and 1 <= self.n_samples_seen <= _MAX_ROWS,
                 "invalid scaler sample count")


@dataclass(frozen=True, slots=True)
class _ClassifierParametersV2:
    scaler: _ScalerParametersV2
    coefficients: tuple[float, ...]
    intercept: float
    iterations: int
    classes: tuple[int, int]
    sigmoid_a: float
    sigmoid_b: float

    def __post_init__(self) -> None:
        _check_fitted_base(self.scaler, self.coefficients, self.intercept, self.iterations)
        _require(type(self.classes) is tuple and self.classes == (0, 1)
                 and all(type(label) is int for label in self.classes), "invalid binary class order")
        _binary64(self.sigmoid_a)
        _binary64(self.sigmoid_b)


@dataclass(frozen=True, slots=True)
class _RegressionParametersV2:
    scaler: _ScalerParametersV2
    coefficients: tuple[float, ...]
    intercept: float
    iterations: int
    fitted_scale: float

    def __post_init__(self) -> None:
        _check_fitted_base(self.scaler, self.coefficients, self.intercept, self.iterations)
        _binary64(self.fitted_scale)
        _require(self.fitted_scale > 0.0, "invalid fitted Huber scale")


def _check_fitted_base(
    scaler: _ScalerParametersV2, coefficients: tuple[float, ...], intercept: float, iterations: int,
) -> None:
    _require(type(scaler) is _ScalerParametersV2, "typed scaler parameters required")
    _vector(coefficients, len(scaler.mean))
    _binary64(intercept)
    _require(type(iterations) is int and 1 <= iterations <= 100, "invalid estimator iteration status")


def _validate_lineage(lineage: object, minimum: int) -> tuple[set[str], set[str]]:
    _require(type(lineage) is tuple and minimum <= len(lineage) <= _MAX_ROWS, "invalid split cluster support")
    cluster_ids = set()
    row_ids = set()
    for cluster in lineage:
        _require(type(cluster) is tuple and len(cluster) == 2, "invalid split lineage entry")
        cluster_id, members = cluster
        _identity(cluster_id)
        _identities(members, maximum=_MAX_ROWS)
        _require(cluster_id not in cluster_ids and row_ids.isdisjoint(members), "overlapping split lineage")
        cluster_ids.add(cluster_id)
        row_ids.update(members)
        _require(len(row_ids) <= _MAX_ROWS, "split row bound exceeded")
    return cluster_ids, row_ids


@dataclass(frozen=True, slots=True)
class _ModelArtifactV2:
    scope: ProbabilityArtifactScopeV2
    fit_input_lock_id: str
    split_digest: str
    fit_cutoff: datetime
    fit_lineage: tuple[tuple[str, tuple[str, ...]], ...]
    calibration_lineage: tuple[tuple[str, tuple[str, ...]], ...]
    final_lineage: tuple[tuple[str, tuple[str, ...]], ...]
    purged_cluster_ids: tuple[str, ...]
    lifecycle_counts: tuple[tuple[str, int], ...]
    dependence: DependenceMethodV2
    calibration_ood_scores: tuple[float, ...]
    artifact_id: str = field(init=False)

    def __post_init__(self) -> None:
        _require(type(self.scope) is ProbabilityArtifactScopeV2, "typed artifact scope required")
        _identity(self.fit_input_lock_id)
        _require(type(self.split_digest) is str and len(self.split_digest) == 64
                 and all(ch in "0123456789abcdef" for ch in self.split_digest), "invalid split digest")
        object.__setattr__(self, "fit_cutoff", parse_utc(self.fit_cutoff, field_name="artifact fit cutoff"))
        _require(self.fit_cutoff < self.scope.valid_until_utc, "artifact expired before fitting")
        _require(type(self.dependence) is DependenceMethodV2
                 and self.dependence.acceptance_ref == self.scope.dependence_policy_ref,
                 "artifact dependence scope mismatch", stage="DEPENDENCE_METHOD_UNAVAILABLE")
        fit_clusters, fit_rows = _validate_lineage(self.fit_lineage, 97)
        calibration_clusters, calibration_rows = _validate_lineage(self.calibration_lineage, 100)
        final_clusters, final_rows = _validate_lineage(self.final_lineage, 30)
        cluster_sets = (fit_clusters, calibration_clusters, final_clusters)
        row_sets = (fit_rows, calibration_rows, final_rows)
        for identity_sets in (cluster_sets, row_sets):
            _require(len(set.union(*identity_sets)) == sum(map(len, identity_sets)) <= _MAX_ROWS,
                     "fit, calibration and final lineage must be disjoint and bounded")
        _require(type(self.purged_cluster_ids) is tuple, "invalid purged cluster membership")
        if self.purged_cluster_ids:
            _identities(self.purged_cluster_ids, maximum=_MAX_ROWS)
            _require(set.union(*cluster_sets).isdisjoint(self.purged_cluster_ids),
                     "purged cluster remains in an active partition")
        _require(type(self.lifecycle_counts) is tuple and 1 <= len(self.lifecycle_counts) <= 6,
                 "missing lifecycle denominators")
        observed_states = []
        total_observed = 0
        for item in self.lifecycle_counts:
            _require(type(item) is tuple and len(item) == 2, "invalid lifecycle denominator entry")
            state, count = item
            _require(state in ("FINAL", "PENDING", "VOID", "REOPENED", "INCONSISTENT", "CENSORED")
                     and type(count) is int and 0 < count <= _MAX_ROWS, "invalid lifecycle denominator")
            observed_states.append(state)
            total_observed += count
        final_count = dict(self.lifecycle_counts).get("FINAL", 0)
        _require(observed_states == sorted(set(observed_states))
                 and sum(map(len, row_sets)) + len(self.purged_cluster_ids) <= final_count
                 and final_count <= total_observed <= _MAX_ROWS, "inconsistent lifecycle denominators")
        _vector(self.calibration_ood_scores, len(self.calibration_lineage))
        _require(self.calibration_ood_scores == tuple(sorted(self.calibration_ood_scores))
                 and self.calibration_ood_scores[0] >= 0.0, "invalid OOD rank support")

    def _bind_parameters(self, scaler: _ScalerParametersV2) -> None:
        _require(len(scaler.mean) == len(self.scope.ordered_feature_names)
                 and scaler.n_samples_seen == sum(len(rows) for _, rows in self.fit_lineage),
                 "fitted scaler disagrees with feature or original sample lineage")
        object.__setattr__(self, "artifact_id", sha256(encode_probability_artifact(self)).hexdigest())


@dataclass(frozen=True, slots=True)
class ClassificationArtifactV2(_ModelArtifactV2):
    parameters: _ClassifierParametersV2
    jeffreys_alpha: float
    jeffreys_beta: float

    def __post_init__(self) -> None:
        _ModelArtifactV2.__post_init__(self)
        _require(_is_classification(self.scope) and type(self.parameters) is _ClassifierParametersV2,
                 "classifier parameters outside binary task scope")
        for value in (self.jeffreys_alpha, self.jeffreys_beta):
            _binary64(value)
            _require(value >= 1.5 and (value - 0.5).is_integer(), "invalid binary fit comparator count")
        _require(self.jeffreys_alpha + self.jeffreys_beta == self.parameters.scaler.n_samples_seen + 1,
                 "Jeffreys comparator denominator differs from fit")
        self._bind_parameters(self.parameters.scaler)


@dataclass(frozen=True, slots=True)
class RegressionArtifactV2(_ModelArtifactV2):
    parameters: _RegressionParametersV2
    conformal_radius: float
    conformal_rank: int

    def __post_init__(self) -> None:
        _ModelArtifactV2.__post_init__(self)
        _require(not _is_classification(self.scope) and type(self.parameters) is _RegressionParametersV2,
                 "Huber parameters outside continuous task scope")
        _binary64(self.conformal_radius)
        n_cal = len(self.calibration_lineage)
        _require(
            self.dependence.method == "PAIRED_IID_CLUSTERS"
            and all(len(rows) == 1 for _, rows in self.calibration_lineage)
            and self.conformal_radius >= 0.0 and type(self.conformal_rank) is int
            and self.conformal_rank == (95 * (n_cal + 1) + 99) // 100 <= n_cal,
            "continuous split conformal requires disjoint exchangeable calibration units",
            stage="CONFORMAL_INTERVAL_UNAVAILABLE",
        )
        self._bind_parameters(self.parameters.scaler)


ProbabilityArtifactV2 = ClassificationArtifactV2 | RegressionArtifactV2


def _model_parameters_record(parameters: _ClassifierParametersV2 | _RegressionParametersV2) -> dict:
    scaler = parameters.scaler
    record = {
        "scaler": {
            "mean": [value.hex() for value in scaler.mean],
            "variance": [value.hex() for value in scaler.variance],
            "scale": [value.hex() for value in scaler.scale],
            "n_samples_seen": scaler.n_samples_seen,
        },
        "coefficients": [value.hex() for value in parameters.coefficients],
        "intercept": parameters.intercept.hex(),
        "iterations": parameters.iterations,
        "iteration_status": "ITERATION_LIMIT_REACHED_DIAGNOSTIC" if parameters.iterations == 100 else "CONVERGED",
    }
    if type(parameters) is _ClassifierParametersV2:
        record["classes"] = parameters.classes
        record["calibration"] = {
            "response": "decision_function", "a": parameters.sigmoid_a.hex(), "b": parameters.sigmoid_b.hex(),
        }
    else:
        record["fitted_scale"] = parameters.fitted_scale.hex()
    return record


def _constructor_record(classification: bool) -> dict:
    def options(items: tuple) -> dict:
        return {name: val.hex() if type(val) is float else val for name, val in items}

    record = {"StandardScaler": {**options(_SCALER_OPTIONS), "ddof": 0}}
    if classification:
        record["LogisticRegression"] = options(_LOGISTIC_OPTIONS)
        record["CalibratedClassifierCV"] = {**options(_CALIBRATION_OPTIONS), "base": "FrozenEstimator"}
    else:
        record["HuberRegressor"] = options(_HUBER_OPTIONS)
    return record


def _artifact_record(artifact: ProbabilityArtifactV2) -> dict:
    classifier = type(artifact) is ClassificationArtifactV2
    record = {
        "schema": _SCHEMA,
        "kind": "CALIBRATED_LOGISTIC" if classifier else "HUBER",
        "scope": _scope_record(artifact.scope),
        "fit_input_lock_id": artifact.fit_input_lock_id,
        "split_digest": artifact.split_digest,
        "fit_cutoff": _utc_text(artifact.fit_cutoff),
        "fit_lineage": artifact.fit_lineage,
        "calibration_lineage": artifact.calibration_lineage,
        "final_lineage": artifact.final_lineage,
        "purged_cluster_ids": artifact.purged_cluster_ids,
        "lifecycle_counts": artifact.lifecycle_counts,
        "dependence": {part.name: getattr(artifact.dependence, part.name) for part in fields(DependenceMethodV2)},
        "calibration_ood_scores": [value.hex() for value in artifact.calibration_ood_scores],
        "constructors": _constructor_record(classifier),
        "parameters": _model_parameters_record(artifact.parameters),
    }
    if classifier:
        record["jeffreys"] = {"alpha": artifact.jeffreys_alpha.hex(), "beta": artifact.jeffreys_beta.hex()}
    else:
        record["conformal"] = {"radius": artifact.conformal_radius.hex(), "rank": artifact.conformal_rank}
    return record


def encode_probability_artifact(artifact: ProbabilityArtifactV2) -> bytes:
    _require(type(artifact) in (ClassificationArtifactV2, RegressionArtifactV2), "unrecognized model artifact")
    encoded = _json_bytes(_artifact_record(artifact))
    _require(len(encoded) <= _MAX_ARTIFACT_BYTES, "artifact exceeds canonical data bound")
    return encoded


def _record_keys(value: object, keys: tuple[str, ...]) -> dict:
    _require(type(value) is dict and set(value) == set(keys), "unexpected model data-only record fields")
    return value


def _array(value: object, maximum: int = _MAX_ROWS) -> list:
    _require(type(value) is list and len(value) <= maximum, "invalid data-only array")
    return value


def _decode_hex(value: object) -> float:
    _require(type(value) is str and 1 <= len(value) <= 26, "invalid float hexadecimal text")
    number = float.fromhex(value)
    _binary64(number)
    _require(number.hex() == value, "noncanonical binary64 text")
    return number


def _decode_hex_vector(value: object, maximum: int) -> tuple[float, ...]:
    return tuple(_decode_hex(number) for number in _array(value, maximum))


def decode_probability_scope(value: object) -> ProbabilityArtifactScopeV2:
    record = _record_keys(value, tuple(part.name for part in fields(ProbabilityArtifactScopeV2)))
    return ProbabilityArtifactScopeV2(**{
        **record,
        "ordered_feature_names": tuple(_array(record["ordered_feature_names"], _MAX_FEATURES)),
        "feature_units": tuple(_array(record["feature_units"], _MAX_FEATURES)),
    })


def decode_probability_query(
    scope: ProbabilityArtifactScopeV2, input_lock_id: str, feature_values_hex: object,
) -> ProbabilityQueryV2:
    return ProbabilityQueryV2(scope, input_lock_id, _decode_hex_vector(feature_values_hex, _MAX_FEATURES))


def _decode_lineage(value: object) -> tuple[tuple[str, tuple[str, ...]], ...]:
    entries = []
    for entry in _array(value):
        cluster, members = _array(entry, 2)
        entries.append((cluster, tuple(_array(members))))
    return tuple(entries)


def _decode_parameters(value: object, classifier: bool) -> _ClassifierParametersV2 | _RegressionParametersV2:
    keys = ("scaler", "coefficients", "intercept", "iterations", "iteration_status")
    data = _record_keys(value, keys + (("classes", "calibration") if classifier else ("fitted_scale",)))
    scaler = _record_keys(data["scaler"], ("mean", "variance", "scale", "n_samples_seen"))
    state = (
        _ScalerParametersV2(
            _decode_hex_vector(scaler["mean"], _MAX_FEATURES),
            _decode_hex_vector(scaler["variance"], _MAX_FEATURES),
            _decode_hex_vector(scaler["scale"], _MAX_FEATURES),
            scaler["n_samples_seen"],
        ),
        _decode_hex_vector(data["coefficients"], _MAX_FEATURES),
        _decode_hex(data["intercept"]),
        data["iterations"],
    )
    if classifier:
        calibration = _record_keys(data["calibration"], ("response", "a", "b"))
        _require(calibration["response"] == "decision_function", "invalid sigmoid response source")
        return _ClassifierParametersV2(
            *state, tuple(_array(data["classes"], 2)), _decode_hex(calibration["a"]), _decode_hex(calibration["b"]),
        )
    return _RegressionParametersV2(*state, _decode_hex(data["fitted_scale"]))


def _reject_json_number(value: str) -> None:
    raise ProbabilityModelError("MODEL_DATA_INVALID", "model numbers require finite canonical binary64 text")


def _parse_json_int(value: str) -> int:
    _require(len(value) <= 20, "model integer exceeds canonical bound")
    return int(value)


def _unique_json_pairs(pairs: list[tuple[str, object]]) -> dict:
    record = {}
    for key, value in pairs:
        _require(key not in record, "duplicate model JSON key")
        record[key] = value
    return record


def decode_probability_artifact(encoded: bytes) -> ProbabilityArtifactV2:
    _require(type(encoded) is bytes and 0 < len(encoded) <= _MAX_ARTIFACT_BYTES,
             "missing or oversized model artifact bytes")
    try:
        data = json.loads(
            encoded.decode("utf-8", errors="strict"),
            object_pairs_hook=_unique_json_pairs,
            parse_constant=_reject_json_number, parse_float=_reject_json_number, parse_int=_parse_json_int,
        )
        keys = (
            "schema", "kind", "scope", "fit_input_lock_id", "split_digest", "fit_cutoff", "fit_lineage",
            "calibration_lineage", "final_lineage", "purged_cluster_ids", "lifecycle_counts", "dependence",
            "calibration_ood_scores", "constructors", "parameters",
        )
        _require(type(data) is dict and data.get("kind") in ("CALIBRATED_LOGISTIC", "HUBER"),
                 "unrecognized data-only model kind")
        classifier = data["kind"] == "CALIBRATED_LOGISTIC"
        _record_keys(data, keys + (("jeffreys",) if classifier else ("conformal",)))
        _require(data["schema"] == _SCHEMA and data["constructors"] == _constructor_record(classifier),
                 "unrecognized artifact schema or fixed constructors")
        scope = decode_probability_scope(data["scope"])
        dependence = DependenceMethodV2(**_record_keys(
            data["dependence"], tuple(part.name for part in fields(DependenceMethodV2)),
        ))
        common = (
            scope, data["fit_input_lock_id"], data["split_digest"], data["fit_cutoff"],
            _decode_lineage(data["fit_lineage"]), _decode_lineage(data["calibration_lineage"]),
            _decode_lineage(data["final_lineage"]), tuple(_array(data["purged_cluster_ids"])),
            tuple(tuple(_array(item, 2)) for item in _array(data["lifecycle_counts"], 6)),
            dependence, _decode_hex_vector(data["calibration_ood_scores"], _MAX_ROWS),
            _decode_parameters(data["parameters"], classifier),
        )
        if classifier:
            jeffreys = _record_keys(data["jeffreys"], ("alpha", "beta"))
            artifact = ClassificationArtifactV2(*common, _decode_hex(jeffreys["alpha"]), _decode_hex(jeffreys["beta"]))
        else:
            conformal = _record_keys(data["conformal"], ("radius", "rank"))
            artifact = RegressionArtifactV2(*common, _decode_hex(conformal["radius"]), conformal["rank"])
        _require(encode_probability_artifact(artifact) == encoded, "model artifact bytes are not canonical")
        return artifact
    except ProbabilityModelError:
        raise
    except (ValueError, OverflowError, TypeError, RecursionError) as exc:
        raise ProbabilityModelError("MODEL_DATA_INVALID", "invalid bounded data-only model payload") from exc


def verify_probability_model_environment(environment_ref: str) -> tuple[tuple[str, str], ...]:
    """Reject unqualified runtimes using metadata alone, before importing estimators."""
    import os
    import platform
    import struct
    import sys
    import sysconfig
    from importlib.metadata import PackageNotFoundError, version

    _require(
        environment_ref == _MODEL_ENVIRONMENT and sys.platform == "win32"
        and sys.implementation.name == "cpython" and sys.version_info[:3] == (3, 14, 7)
        and sys.flags.isolated == 1 and struct.calcsize("P") == 8
        and platform.machine().upper() in ("AMD64", "X86_64") and not sysconfig.get_config_var("Py_GIL_DISABLED"),
        "pinned isolated Windows model environment required", stage="ENVIRONMENT_NOT_READY",
    )
    _require(
        all(os.environ.get(name) == "1" for name in _NATIVE_THREAD_SETTINGS),
        "pinned native numerical worker settings must precede library import", stage="ENVIRONMENT_NOT_READY",
    )
    installed = []
    for name, expected in _MODEL_PINS:
        try:
            observed = version(name)
        except PackageNotFoundError as exc:
            raise ProbabilityModelError("ENVIRONMENT_NOT_READY", f"missing model distribution {name}") from exc
        _require(observed == expected, f"model distribution pin mismatch for {name}", stage="ENVIRONMENT_NOT_READY")
        installed.append((name, observed))
    return tuple(installed)


def _standardized(scaler: _ScalerParametersV2, features: tuple[float, ...]) -> tuple[float, ...]:
    result = tuple(
        (value - mean) / scale
        for value, mean, scale in zip(features, scaler.mean, scaler.scale, strict=True)
    )
    for value in result:
        _binary64(value)
    return result


def _linear_margin(
    parameters: _ClassifierParametersV2 | _RegressionParametersV2, features: tuple[float, ...],
) -> float:
    z = _standardized(parameters.scaler, features)
    try:
        margin = parameters.intercept + math.fsum(
            coefficient * value for coefficient, value in zip(parameters.coefficients, z, strict=True)
        )
    except (OverflowError, ValueError) as exc:
        raise ProbabilityModelError("MODEL_INFERENCE_UNAVAILABLE", "nonfinite data-only margin") from exc
    _binary64(margin)
    return margin


def _stable_sigmoid(value: float) -> float:
    if value >= 0.0:
        return 1.0 / (1.0 + math.exp(-value))
    exponent = math.exp(value)
    return exponent / (1.0 + exponent)


def _classifier_predict(
    parameters: _ClassifierParametersV2, features: tuple[float, ...],
) -> tuple[float, float]:
    margin = _linear_margin(parameters, features)
    linear = -(parameters.sigmoid_a * margin + parameters.sigmoid_b)
    _binary64(linear)
    return margin, _stable_sigmoid(linear)


def _exact_parity(actual: float, reference: float, *, classification: bool) -> bool:
    _binary64(actual)
    _binary64(reference)
    ref = Fraction.from_float(reference)
    atol = Fraction(1, 10**15 if classification else 10**12)
    return abs(Fraction.from_float(actual) - ref) <= atol + abs(ref) / 10**12


def _as_rows(clusters: tuple[_ObservationCluster, ...]) -> tuple[ProbabilityObservationV2, ...]:
    return tuple(row for cluster in clusters for row in cluster.rows)


def _fitted_scaler(pipeline) -> _ScalerParametersV2:
    fitted = pipeline.named_steps["scaler"]
    return _ScalerParametersV2(
        tuple(map(float, fitted.mean_)), tuple(map(float, fitted.var_)), tuple(map(float, fitted.scale_)),
        int(fitted.n_samples_seen_),
    )


def _frozen_base(pipeline) -> tuple:
    base = pipeline.named_steps["base"]
    return (
        _fitted_scaler(pipeline), tuple(map(float, base.coef_[0])), float(base.intercept_[0]),
        int(base.n_iter_[0]), tuple(map(int, base.classes_)),
    )


def _check_warnings(warnings: list, convergence_warning: type) -> None:
    if any(issubclass(item.category, convergence_warning) for item in warnings):
        raise ProbabilityModelError("ESTIMATOR_CONVERGENCE_UNAVAILABLE", "pinned estimator convergence warning")


def _training_array(np, rows: tuple[ProbabilityObservationV2, ...]):
    return np.ascontiguousarray([row.feature_values for row in rows], dtype=np.float64)


def _fit_classifier_parameters(
    fit: tuple[_ObservationCluster, ...],
    calibration: tuple[_ObservationCluster, ...],
    probes: tuple[tuple[float, ...], ...],
) -> _ClassifierParametersV2:
    import warnings

    import numpy as np
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.frozen import FrozenEstimator
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    _check_classes(fit, stage="FIT")
    _check_classes(calibration, stage="CALIBRATION")
    fit_rows = _as_rows(fit)
    calibration_rows = _as_rows(calibration)
    pipeline = Pipeline([
        ("scaler", StandardScaler(**dict(_SCALER_OPTIONS))),
        ("base", LogisticRegression(**dict(_LOGISTIC_OPTIONS))),
    ])
    try:
        with warnings.catch_warnings(record=True) as observed:
            warnings.simplefilter("always")
            pipeline.fit(_training_array(np, fit_rows), np.asarray([row.target for row in fit_rows], dtype=np.int64))
            frozen = _frozen_base(pipeline)
            calibrated = CalibratedClassifierCV(FrozenEstimator(pipeline), **dict(_CALIBRATION_OPTIONS))
            calibrated.fit(
                _training_array(np, calibration_rows), np.asarray([row.target for row in calibration_rows], dtype=np.int64),
            )
            _check_warnings(observed, ConvergenceWarning)
        _require(frozen == _frozen_base(pipeline), "held-out calibration changed fitted base")
        _require(len(calibrated.calibrated_classifiers_) == 1 and calibrated.classes_.tolist() == [0, 1],
                 "pinned calibration class or ensemble binding changed")
        calibration = calibrated.calibrated_classifiers_[0]
        _require(
            len(calibration.calibrators) == 1 and calibration.method == "sigmoid"
            and callable(calibration.estimator.decision_function), "calibration response binding changed",
        )
        sigmoid = calibration.calibrators[0]
        parameters = _ClassifierParametersV2(*frozen, float(sigmoid.a_), float(sigmoid.b_))
        X = np.ascontiguousarray(probes, dtype=np.float64)
        native = calibrated.predict_proba(X)[:, 1]
        native_margins = pipeline.decision_function(X)
        native_sigmoid = sigmoid.predict(native_margins)
        for features, reference, reference_margin, sigmoid_reference in zip(
            probes, native, native_margins, native_sigmoid, strict=True,
        ):
            margin, probability = _classifier_predict(parameters, features)
            _require(_exact_parity(probability, float(reference), classification=True)
                     and _exact_parity(float(sigmoid_reference), float(reference), classification=True)
                     and math.isclose(margin, float(reference_margin), abs_tol=1e-12, rel_tol=1e-12),
                     "pinned library and data-only sigmoid inference disagree", stage="MODEL_PARITY_UNAVAILABLE")
        return parameters
    except ProbabilityModelError:
        raise
    except (ArithmeticError, ValueError, RuntimeError) as exc:
        raise ProbabilityModelError("ESTIMATOR_FIT_UNAVAILABLE", "pinned classifier fitting failed") from exc


def _fit_regression_parameters(
    fit: tuple[_ObservationCluster, ...],
    probes: tuple[tuple[float, ...], ...],
) -> _RegressionParametersV2:
    import warnings

    import numpy as np
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.linear_model import HuberRegressor
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    rows = _as_rows(fit)
    pipeline = Pipeline([
        ("scaler", StandardScaler(**dict(_SCALER_OPTIONS))),
        ("base", HuberRegressor(**dict(_HUBER_OPTIONS))),
    ])
    try:
        with warnings.catch_warnings(record=True) as observed:
            warnings.simplefilter("always")
            pipeline.fit(_training_array(np, rows), np.asarray([row.target for row in rows], dtype=np.float64))
            _check_warnings(observed, ConvergenceWarning)
        fitted = pipeline.named_steps["base"]
        parameters = _RegressionParametersV2(
            _fitted_scaler(pipeline), tuple(map(float, fitted.coef_)), float(fitted.intercept_),
            int(fitted.n_iter_), float(fitted.scale_),
        )
        X = np.ascontiguousarray(probes, dtype=np.float64)
        for features, reference in zip(probes, pipeline.predict(X), strict=True):
            _require(
                _exact_parity(_linear_margin(parameters, features), float(reference), classification=False),
                "pinned library and data-only Huber inference disagree", stage="MODEL_PARITY_UNAVAILABLE",
            )
        return parameters
    except ProbabilityModelError:
        raise
    except (ArithmeticError, ValueError, RuntimeError) as exc:
        raise ProbabilityModelError("ESTIMATOR_FIT_UNAVAILABLE", "pinned Huber fitting failed") from exc


def _parity_probes(
    samples: ProbabilityFitSamplesV2, extra: tuple[tuple[float, ...], ...],
) -> tuple[tuple[float, ...], ...]:
    width = len(samples.scope.ordered_feature_names)
    _require(type(extra) is tuple and len(extra) <= 64, "parity probe resource bound")
    for vector in extra:
        _vector(vector, width)
    return (
        *extra, (0.0,) * width, (30.0,) * width, (-30.0,) * width,
        samples.fit[0].rows[0].feature_values, samples.calibration[0].rows[0].feature_values,
        *(
            tuple(((row + 7) * (column + 11) * 37 % 101 - 50) / 23 for column in range(width))
            for row in range(5)
        ),
    )


def _validate_fit_request(
    samples: ProbabilityFitSamplesV2, dependence: DependenceMethodV2, *, classification: bool,
) -> None:
    _require(type(samples) is ProbabilityFitSamplesV2 and _is_classification(samples.scope) == classification,
             "fit request task or input type mismatch")
    _require(
        type(dependence) is DependenceMethodV2 and dependence.acceptance_ref == samples.scope.dependence_policy_ref,
        "fit request lacks exact-scope dependence acceptance", stage="DEPENDENCE_METHOD_UNAVAILABLE",
    )
    fit_lineage = _lineage(samples.fit)
    calibration_lineage = _lineage(samples.calibration)
    clusters = []
    rows = []
    for lineage, minimum in ((fit_lineage, 97), (calibration_lineage, 100), (samples.final_lineage, 30)):
        cluster_ids, row_ids = _validate_lineage(lineage, minimum)
        clusters.append(cluster_ids)
        rows.append(row_ids)
    _require(
        len(set.union(*clusters)) == sum(map(len, clusters))
        and len(set.union(*rows)) == sum(map(len, rows)),
        "fit request carries overlapping source identities",
    )
    for cluster in samples.fit + samples.calibration:
        _require(cluster.ends_at <= samples.fit_cutoff, "fit request contains knowledge beyond its cutoff")
        for row in cluster.rows:
            _require(row.lifecycle_state == "FINAL" and row.cluster_id == cluster.cluster_id
                     and row.label_knowable_at_utc <= samples.fit_cutoff, "unadmitted feature or label in fit request")
            _vector(row.feature_values, len(samples.scope.ordered_feature_names))
            if classification:
                _require(type(row.target) is int and row.target in (0, 1), "binary label is not exact")
            else:
                _require(type(row.target) is Decimal and row.target.is_finite(), "continuous label is not exact")


def _artifact_args(
    samples: ProbabilityFitSamplesV2, dependence: DependenceMethodV2, scaler: _ScalerParametersV2,
) -> tuple:
    scores = tuple(sorted(
        max(abs(value) for row in cluster.rows for value in _standardized(scaler, row.feature_values))
        for cluster in samples.calibration
    ))
    return (
        samples.scope, samples.fit_input_lock_id, samples.split_digest, samples.fit_cutoff, _lineage(samples.fit),
        _lineage(samples.calibration), samples.final_lineage, samples.purged_cluster_ids, samples.lifecycle_counts,
        dependence, scores,
    )


def fit_probability_classifier(
    samples: ProbabilityFitSamplesV2,
    dependence: DependenceMethodV2,
    *,
    parity_vectors: tuple[tuple[float, ...], ...] = (),
) -> ClassificationArtifactV2:
    _validate_fit_request(samples, dependence, classification=True)
    verify_probability_model_environment(samples.scope.environment_ref)
    from threadpoolctl import threadpool_limits

    with threadpool_limits(limits=1):
        parameters = _fit_classifier_parameters(samples.fit, samples.calibration, _parity_probes(samples, parity_vectors))
    rows = _as_rows(samples.fit)
    positives = sum(row.target for row in rows)
    return ClassificationArtifactV2(
        *_artifact_args(samples, dependence, parameters.scaler), parameters,
        positives + 0.5, len(rows) - positives + 0.5,
    )


def fit_continuous_regression(
    samples: ProbabilityFitSamplesV2,
    dependence: DependenceMethodV2,
    *,
    parity_vectors: tuple[tuple[float, ...], ...] = (),
) -> RegressionArtifactV2:
    _validate_fit_request(samples, dependence, classification=False)
    _require(dependence.method == "PAIRED_IID_CLUSTERS" and all(len(item.rows) == 1 for item in samples.calibration),
             "missing exchangeable continuous calibration units", stage="CONFORMAL_INTERVAL_UNAVAILABLE")
    verify_probability_model_environment(samples.scope.environment_ref)
    from threadpoolctl import threadpool_limits

    with threadpool_limits(limits=1):
        parameters = _fit_regression_parameters(samples.fit, _parity_probes(samples, parity_vectors))
    rows = _as_rows(samples.calibration)
    n = len(rows)
    rank = (95 * (n + 1) + 99) // 100
    residuals = sorted(abs(float(row.target) - _linear_margin(parameters, row.feature_values)) for row in rows)
    _require(rank <= n, "calibration residual order statistic unavailable", stage="CONFORMAL_INTERVAL_UNAVAILABLE")
    return RegressionArtifactV2(*_artifact_args(samples, dependence, parameters.scaler), parameters,
                                residuals[rank - 1], rank)


def _plan_for(
    clusters: tuple[_ObservationCluster, ...],
    *,
    lock_id: str,
    cohort_ref: str,
    cutoff: datetime,
    partition: str,
    dependence: DependenceMethodV2,
) -> _PairedClusterPlanV36:
    lineage = _lineage(clusters)
    cluster_ids, row_ids_by_cluster = zip(*lineage, strict=True)
    plan_id = _digest({
        "lock_id": lock_id, "cohort_ref": cohort_ref, "partition": partition,
        "cutoff": _utc_text(cutoff), "lineage": lineage,
        "dependence": {part.name: getattr(dependence, part.name) for part in fields(dependence)},
    })
    return _build_paired_cluster_plan_v36(_PairedClusterPlanSpecV36(
        plan_id, _PAIRED_CLUSTER_PLAN_SCHEMA_V36, lock_id, cohort_ref, partition,
        cluster_ids, row_ids_by_cluster, dependence.method, dependence.block_length,
        _BOOTSTRAP_REPLICATES, dependence.master_seed, "2.5.2",
        dependence.acceptance_ref, dependence.resource_policy_ref, cutoff,
    ))


def select_stationary_dependence(
    reference_series: tuple[tuple[float, ...], ...],
    *,
    reference_ref: str,
    reference_column_names: tuple[str, ...],
    acceptance_ref: str,
    resource_policy_ref: str,
    master_seed: int,
    environment_ref: str,
) -> tuple[DependenceMethodV2, tuple[tuple[str, float | None], ...]]:
    """Select a single block length on the accepted ordered reference series only."""
    _identity(reference_ref)
    _identity(acceptance_ref)
    _identity(resource_policy_ref)
    _identities(reference_column_names, maximum=_MAX_FEATURES)
    _require(type(reference_series) is tuple and 2 <= len(reference_series) <= _MAX_ROWS,
             "missing ordered stationary reference", stage="DEPENDENCE_METHOD_UNAVAILABLE")
    for row in reference_series:
        _vector(row, len(reference_column_names))
    columns = tuple(zip(*reference_series, strict=True))
    selected = tuple(index for index, values in enumerate(columns) if min(values) != max(values))
    _require(bool(selected), "stationary reference has no nonconstant summary",
             stage="DEPENDENCE_METHOD_UNAVAILABLE")
    verify_probability_model_environment(environment_ref)
    import numpy as np
    from arch.bootstrap import optimal_block_length
    from threadpoolctl import threadpool_limits

    try:
        with threadpool_limits(limits=1):
            estimates = tuple(map(float, optimal_block_length(np.ascontiguousarray(
                [tuple(row[index] for index in selected) for row in reference_series], dtype=np.float64,
            ))["stationary"]))
    except (ArithmeticError, KeyError, ValueError, RuntimeError) as exc:
        raise ProbabilityModelError("DEPENDENCE_METHOD_UNAVAILABLE", "stationary block selector failed") from exc
    _require(len(estimates) == len(selected) and all(math.isfinite(value) and value >= 0.0 for value in estimates),
             "stationary block selector returned invalid estimates", stage="DEPENDENCE_METHOD_UNAVAILABLE")
    length = min(len(reference_series), max(1, math.ceil(max(estimates))))
    by_column = dict(zip(selected, estimates, strict=True))
    return (
        DependenceMethodV2(
            "PAIRED_STATIONARY_CLUSTERS", acceptance_ref, resource_policy_ref, master_seed, length, reference_ref,
        ),
        tuple((name, by_column.get(index)) for index, name in enumerate(reference_column_names)),
    )


@dataclass(frozen=True, slots=True)
class BootstrapReplicateRecord:
    replicate: int
    status: Literal["VALID", "INVALID"]
    values: _ClassifierParametersV2 | None
    reason: str | None

    def __post_init__(self) -> None:
        _require(type(self.replicate) is int and 0 <= self.replicate < _BOOTSTRAP_REPLICATES,
                 "bootstrap replicate outside frozen denominator")
        if self.status == "INVALID":
            _require(self.values is None, "invalid bootstrap replicate contains values")
            _identity(self.reason)
        else:
            _require(self.status == "VALID" and type(self.values) is _ClassifierParametersV2 and self.reason is None,
                     "valid bootstrap replicate requires complete parameters")


@dataclass(frozen=True, slots=True)
class ProbabilityUncertaintyBankV2:
    artifact_id: str
    fit_input_lock_id: str
    fit_plan: _PairedClusterPlanV36
    calibration_plan: _PairedClusterPlanV36
    records: tuple[BootstrapReplicateRecord, ...]
    bank_id: str = field(init=False)

    def __post_init__(self) -> None:
        _identity(self.artifact_id)
        _identity(self.fit_input_lock_id)
        _require(type(self.fit_plan) is _PairedClusterPlanV36 and type(self.calibration_plan) is _PairedClusterPlanV36,
                 "unavailable paired fit or calibration plan", stage="UNCERTAINTY_BANK_UNAVAILABLE")
        fit = self.fit_plan.spec
        calibration = self.calibration_plan.spec
        _require(
            fit.partition == "FIT" and calibration.partition == "CALIBRATION"
            and fit.input_lock_id == calibration.input_lock_id == self.fit_input_lock_id
            and fit.cohort_ref == calibration.cohort_ref
            and fit.fit_or_evaluation_cutoff == calibration.fit_or_evaluation_cutoff
            and all(
                getattr(fit, name) == getattr(calibration, name)
                for name in (
                    "method", "block_length", "master_seed", "dependence_acceptance_ref", "resource_policy_ref",
                )
            )
            and set(fit.ordered_source_cluster_ids).isdisjoint(calibration.ordered_source_cluster_ids)
            and {row for cluster in fit.ordered_row_ids_by_cluster for row in cluster}.isdisjoint(
                row for cluster in calibration.ordered_row_ids_by_cluster for row in cluster
            ), "fit and calibration plan lineage or scope disagrees", stage="UNCERTAINTY_BANK_UNAVAILABLE",
        )
        _require(
            type(self.records) is tuple and len(self.records) == _BOOTSTRAP_REPLICATES
            and all(type(record) is BootstrapReplicateRecord and record.replicate == index
                    for index, record in enumerate(self.records)),
            "ordered bootstrap denominator is incomplete", stage="UNCERTAINTY_BANK_UNAVAILABLE",
        )
        expected_sizes = tuple(map(len, fit.ordered_row_ids_by_cluster))
        for record, draw in zip(self.records, self.fit_plan.indices, strict=True):
            if record.status == "VALID":
                _require(record.values.scaler.n_samples_seen == sum(expected_sizes[index] for index in draw),
                         "replicate count disagrees with full fit occurrences", stage="UNCERTAINTY_BANK_UNAVAILABLE")
        object.__setattr__(self, "bank_id", sha256(encode_probability_bank(self)).hexdigest())


def _plan_record(plan: _PairedClusterPlanV36) -> dict:
    spec = plan.spec
    return {
        "spec": {
            part.name: _utc_text(spec.fit_or_evaluation_cutoff) if part.name == "fit_or_evaluation_cutoff"
            else getattr(spec, part.name)
            for part in fields(spec)
        },
        "indices": plan.indices,
    }


def encode_probability_bank(bank: ProbabilityUncertaintyBankV2) -> bytes:
    _require(type(bank) is ProbabilityUncertaintyBankV2, "unrecognized data-only uncertainty bank")
    data = _json_bytes({
        "schema": "QTT_PROBABILITY_FULL_REFIT_BANK_V2",
        "artifact_id": bank.artifact_id,
        "fit_input_lock_id": bank.fit_input_lock_id,
        "fit_plan": _plan_record(bank.fit_plan),
        "calibration_plan": _plan_record(bank.calibration_plan),
        "records": [
            {
                "replicate": record.replicate, "status": record.status, "reason": record.reason,
                "values": _model_parameters_record(record.values) if record.values is not None else None,
            }
            for record in bank.records
        ],
    })
    _require(len(data) <= _MAX_BANK_BYTES, "uncertainty data-only bank exceeds resource bound",
             stage="UNCERTAINTY_BANK_UNAVAILABLE")
    return data


def _decode_plan(value: object) -> _PairedClusterPlanV36:
    record = _record_keys(value, ("spec", "indices"))
    spec = _record_keys(record["spec"], tuple(part.name for part in fields(_PairedClusterPlanSpecV36)))
    binding = _PairedClusterPlanSpecV36(**{
        **spec,
        "ordered_source_cluster_ids": tuple(_array(spec["ordered_source_cluster_ids"])),
        "ordered_row_ids_by_cluster": tuple(tuple(_array(rows)) for rows in _array(spec["ordered_row_ids_by_cluster"])),
    })
    return _PairedClusterPlanV36(binding, tuple(tuple(_array(draw)) for draw in _array(record["indices"], 1000)))


def decode_probability_bank(encoded: bytes) -> ProbabilityUncertaintyBankV2:
    _require(type(encoded) is bytes and 0 < len(encoded) <= _MAX_BANK_BYTES,
             "missing or oversized uncertainty data-only bytes", stage="UNCERTAINTY_BANK_UNAVAILABLE")
    try:
        data = json.loads(
            encoded.decode("utf-8", errors="strict"), object_pairs_hook=_unique_json_pairs,
            parse_constant=_reject_json_number, parse_float=_reject_json_number, parse_int=_parse_json_int,
        )
        _record_keys(data, ("schema", "artifact_id", "fit_input_lock_id", "fit_plan", "calibration_plan", "records"))
        _require(data["schema"] == "QTT_PROBABILITY_FULL_REFIT_BANK_V2", "unrecognized uncertainty bank schema")
        records = []
        for item in _array(data["records"], _BOOTSTRAP_REPLICATES):
            row = _record_keys(item, ("replicate", "status", "reason", "values"))
            values = _decode_parameters(row["values"], True) if row["values"] is not None else None
            records.append(BootstrapReplicateRecord(row["replicate"], row["status"], values, row["reason"]))
        bank = ProbabilityUncertaintyBankV2(
            data["artifact_id"], data["fit_input_lock_id"], _decode_plan(data["fit_plan"]),
            _decode_plan(data["calibration_plan"]), tuple(records),
        )
        _require(encode_probability_bank(bank) == encoded, "uncertainty bytes are not canonical")
        return bank
    except (ValueError, OverflowError, TypeError, RecursionError) as exc:
        raise ProbabilityModelError("UNCERTAINTY_BANK_UNAVAILABLE", "invalid bounded uncertainty payload") from exc


def fit_probability_uncertainty_bank(
    artifact: ClassificationArtifactV2,
    samples: ProbabilityFitSamplesV2,
    *,
    parity_vectors: tuple[tuple[float, ...], ...] = (),
) -> ProbabilityUncertaintyBankV2:
    _require(type(artifact) is ClassificationArtifactV2, "typed classifier required for full refits")
    _validate_fit_request(samples, artifact.dependence, classification=True)
    _require(
        artifact.scope == samples.scope and artifact.fit_input_lock_id == samples.fit_input_lock_id
        and artifact.split_digest == samples.split_digest and artifact.fit_cutoff == samples.fit_cutoff
        and artifact.fit_lineage == _lineage(samples.fit) and artifact.calibration_lineage == _lineage(samples.calibration)
        and artifact.final_lineage == samples.final_lineage,
        "full refit bank does not match original fit lock or cohort", stage="UNCERTAINTY_BANK_UNAVAILABLE",
    )
    verify_probability_model_environment(samples.scope.environment_ref)
    from threadpoolctl import threadpool_limits

    def plan(clusters, partition):
        return _plan_for(
            clusters, lock_id=samples.fit_input_lock_id, cohort_ref=samples.split_digest,
            cutoff=samples.fit_cutoff, partition=partition, dependence=artifact.dependence,
        )

    fit_plan = plan(samples.fit, "FIT")
    calibration_plan = plan(samples.calibration, "CALIBRATION")
    probes = _parity_probes(samples, parity_vectors)
    records = []
    fit_sizes = tuple(len(cluster.rows) for cluster in samples.fit)
    calibration_sizes = tuple(len(cluster.rows) for cluster in samples.calibration)
    with threadpool_limits(limits=1):
        for replicate, (fit_draw, calibration_draw) in enumerate(
            zip(fit_plan.indices, calibration_plan.indices, strict=True)
        ):
            try:
                _require(
                    sum(fit_sizes[index] for index in fit_draw) <= _MAX_ROWS
                    and sum(calibration_sizes[index] for index in calibration_draw) <= _MAX_ROWS,
                    "expanded replicate exceeds accepted row bound", stage="REFIT_RESOURCE_UNAVAILABLE",
                )
                parameters = _fit_classifier_parameters(
                    tuple(samples.fit[index] for index in fit_draw),
                    tuple(samples.calibration[index] for index in calibration_draw),
                    probes,
                )
            except ProbabilityModelError as exc:
                records.append(BootstrapReplicateRecord(replicate, "INVALID", None, exc.probability_reason))
            else:
                records.append(BootstrapReplicateRecord(replicate, "VALID", parameters, None))
    return ProbabilityUncertaintyBankV2(
        artifact.artifact_id, samples.fit_input_lock_id, fit_plan, calibration_plan, tuple(records),
    )


def _check_query_scope(artifact: ProbabilityArtifactV2, query: ProbabilityQueryV2) -> None:
    _require(type(query) is ProbabilityQueryV2 and artifact.scope == query.scope,
             "artifact and request scope differ", stage="MODEL_SCOPE_UNAVAILABLE")


def ood_tail_rank(calibration_scores: tuple[float, ...], score: float) -> Fraction:
    _vector(calibration_scores, len(calibration_scores))
    _binary64(score)
    _require(99 <= len(calibration_scores) <= _MAX_ROWS and calibration_scores[0] >= 0.0
             and calibration_scores == tuple(sorted(calibration_scores)) and score >= 0.0,
             "continuous-support OOD rank unavailable", stage="OOD_SUPPORT_UNAVAILABLE")
    count = len(calibration_scores) - bisect_left(calibration_scores, score)
    return Fraction(1 + count, len(calibration_scores) + 1)


def _check_ood(artifact: ProbabilityArtifactV2, query: ProbabilityQueryV2) -> float:
    score = max(map(abs, _standardized(artifact.parameters.scaler, query.feature_values)))
    p_value = ood_tail_rank(artifact.calibration_ood_scores, score)
    _require(p_value > Fraction(1, 100), "feature vector outside accepted calibration support",
             stage="MODEL_OUT_OF_DISTRIBUTION")
    return float(p_value)


@dataclass(frozen=True, slots=True)
class _PointProbabilityV2:
    artifact_id: str
    input_lock_id: str
    raw_margin: float
    calibrated_probability: float
    ood_p_value: float
    aleatoric_variance: float


@dataclass(frozen=True, slots=True)
class ProbabilityProjectionV2(_PointProbabilityV2):
    bank_id: str
    epistemic_lower: float
    epistemic_upper: float


@dataclass(frozen=True, slots=True)
class ContinuousProjectionV2:
    artifact_id: str
    input_lock_id: str
    predicted_value: float
    lower_value: float
    upper_value: float
    unit: str
    ood_p_value: float


def predict_probability_data_only(
    artifact: ClassificationArtifactV2, query: ProbabilityQueryV2,
) -> _PointProbabilityV2:
    """Data-only point projection for numerical evidence before uncertainty gates."""
    _require(type(artifact) is ClassificationArtifactV2, "typed classifier artifact required")
    _check_query_scope(artifact, query)
    p_ood = _check_ood(artifact, query)
    margin, probability = _classifier_predict(artifact.parameters, query.feature_values)
    return _PointProbabilityV2(artifact.artifact_id, query.input_lock_id, margin, probability, p_ood,
                               probability * (1.0 - probability))


def _check_bank_binding(artifact: ClassificationArtifactV2, bank: ProbabilityUncertaintyBankV2) -> None:
    dependence = artifact.dependence
    _require(
        type(bank) is ProbabilityUncertaintyBankV2 and bank.artifact_id == artifact.artifact_id
        and bank.fit_input_lock_id == artifact.fit_input_lock_id,
        "uncertainty bank differs from exact fitted artifact", stage="UNCERTAINTY_BANK_UNAVAILABLE",
    )
    for plan, lineage in ((bank.fit_plan, artifact.fit_lineage), (bank.calibration_plan, artifact.calibration_lineage)):
        spec = plan.spec
        _require(
            spec.cohort_ref == artifact.split_digest and spec.fit_or_evaluation_cutoff == artifact.fit_cutoff
            and tuple(zip(spec.ordered_source_cluster_ids, spec.ordered_row_ids_by_cluster, strict=True)) == lineage
            and spec.method == dependence.method and spec.master_seed == dependence.master_seed
            and spec.block_length == dependence.block_length
            and spec.dependence_acceptance_ref == dependence.acceptance_ref
            and spec.resource_policy_ref == dependence.resource_policy_ref,
            "uncertainty bank occurrence lineage differs from admitted fit or calibration",
            stage="UNCERTAINTY_BANK_UNAVAILABLE",
        )


def score_probability_offline(
    artifact: ClassificationArtifactV2, bank: ProbabilityUncertaintyBankV2, query: ProbabilityQueryV2,
) -> ProbabilityProjectionV2:
    """Evaluate the complete data-only refit bank for a single admitted immutable input lock."""
    point = predict_probability_data_only(artifact, query)
    _check_bank_binding(artifact, bank)
    _require(all(record.status == "VALID" for record in bank.records),
             "full refit bank contains a required failed replicate", stage="UNCERTAINTY_BANK_UNAVAILABLE")
    width = len(query.feature_values)
    _require(all(len(record.values.scaler.mean) == width for record in bank.records),
             "refit feature schema differs from query", stage="UNCERTAINTY_BANK_UNAVAILABLE")
    predictions = sorted(
        _classifier_predict(record.values, query.feature_values)[1] for record in bank.records
    )
    lower_rank, upper_rank = _BOOTSTRAP_RANKS
    return ProbabilityProjectionV2(
        point.artifact_id, point.input_lock_id, point.raw_margin, point.calibrated_probability,
        point.ood_p_value, point.aleatoric_variance, bank.bank_id, predictions[lower_rank - 1], predictions[upper_rank - 1],
    )


def score_continuous(artifact: RegressionArtifactV2, query: ProbabilityQueryV2) -> ContinuousProjectionV2:
    _require(type(artifact) is RegressionArtifactV2, "typed Huber artifact required")
    _check_query_scope(artifact, query)
    p_ood = _check_ood(artifact, query)
    prediction = _linear_margin(artifact.parameters, query.feature_values)
    lower, upper = prediction - artifact.conformal_radius, prediction + artifact.conformal_radius
    _binary64(lower)
    _binary64(upper)
    return ContinuousProjectionV2(
        artifact.artifact_id, query.input_lock_id, prediction, lower, upper, artifact.scope.label_unit, p_ood,
    )


@dataclass(frozen=True, slots=True)
class MarketBookComparatorV2:
    artifact_id: str
    input_lock_id: str
    yes_bid_probability: Decimal
    yes_mid_probability: Decimal
    yes_ask_probability: Decimal


def terminal_book_comparator(
    artifact: ClassificationArtifactV2,
    query: ProbabilityQueryV2,
    *,
    bid_probability: Decimal,
    ask_probability: Decimal,
) -> MarketBookComparatorV2:
    """Use the already admitted same-book quote bracket under the exact score request."""
    _require(type(artifact) is ClassificationArtifactV2 and artifact.scope.task_id == "PM-SETTLEMENT-YES-V2",
             "terminal comparator requires an exact terminal probability scope")
    _check_query_scope(artifact, query)
    _require(type(bid_probability) is Decimal and type(ask_probability) is Decimal
             and bid_probability.is_finite() and ask_probability.is_finite()
             and 0 <= bid_probability <= ask_probability <= 1,
             "invalid admitted YES probability bracket")
    for value in (bid_probability, ask_probability):
        parts = value.as_tuple()
        _require(len(parts.digits) <= 64 and abs(parts.exponent) <= 64,
                 "admitted book probability exceeds exact-rational containment")
    expected_midpoint = (Fraction(bid_probability) + Fraction(ask_probability)) / 2
    _require(float(expected_midpoint) == query.feature_values[0], "book bracket and feature midpoint differ",
             stage="MODEL_SCOPE_UNAVAILABLE")
    # The fraction denominator has only factors of 2 and 5 because both endpoints are Decimal.
    from decimal import localcontext
    with localcontext() as context:
        context.prec = max(34, len(str(abs(expected_midpoint.numerator))) + len(str(expected_midpoint.denominator)))
        exact_midpoint = Decimal(expected_midpoint.numerator) / Decimal(expected_midpoint.denominator)
    return MarketBookComparatorV2(
        artifact.artifact_id, query.input_lock_id, bid_probability, exact_midpoint, ask_probability,
    )


def jeffreys_comparator_interval(
    artifact: ClassificationArtifactV2, query: ProbabilityQueryV2,
) -> tuple[float, float, float]:
    _require(type(artifact) is ClassificationArtifactV2, "typed Jeffreys fit artifact required")
    _check_query_scope(artifact, query)
    verify_probability_model_environment(artifact.scope.environment_ref)
    from scipy.stats import beta

    alpha, beta_parameter = artifact.jeffreys_alpha, artifact.jeffreys_beta
    mean = alpha / (alpha + beta_parameter)
    low, high = map(float, beta.ppf((0.025, 0.975), alpha, beta_parameter))
    _require(math.isfinite(low) and math.isfinite(high) and 0.0 <= low <= high <= 1.0,
             "Jeffreys posterior quantiles unavailable", stage="COMPARATOR_UNAVAILABLE")
    return mean, low, high


@dataclass(frozen=True, slots=True)
class _EvaluationSurface:
    cutoff: datetime
    eligible: tuple[_ObservationCluster, ...]
    probabilities: tuple[float, ...]
    outcomes: tuple[int, ...]
    total_clusters: int
    total_rows: int
    learned_available: int
    ood_surrendered: int
    book_available: int
    book_available_when_ood: int
    book_brackets: tuple[tuple[str, MarketBookComparatorV2], ...]


def _check_final_lineage(
    artifact: ProbabilityArtifactV2, final: tuple[_ObservationCluster, ...], evaluation_cutoff: datetime,
) -> datetime:
    _require(_lineage(final) == artifact.final_lineage, "held-out final source identities differ from frozen split")
    cutoff = parse_utc(evaluation_cutoff, field_name="final evaluation cutoff")
    _require(artifact.fit_cutoff < cutoff < artifact.scope.valid_until_utc, "invalid final evaluation cutoff")
    _require(all(artifact.fit_cutoff < item.begins_at <= item.ends_at <= cutoff for item in final),
             "held-out information is outside its authorized evaluation cut")
    return cutoff


def _heldout_probability_surface(
    artifact: ClassificationArtifactV2,
    final: tuple[_ObservationCluster, ...],
    evaluation_cutoff: datetime,
) -> _EvaluationSurface:
    _require(type(artifact) is ClassificationArtifactV2, "typed classifier required for held-out evaluation")
    cutoff = _check_final_lineage(artifact, final, evaluation_cutoff)
    eligible = []
    probabilities = []
    outcomes = []
    book_brackets = []
    total_rows = 0
    book_available = 0
    book_available_when_ood = 0
    learned_available = 0
    ood_surrendered = 0
    terminal = artifact.scope.task_id == "PM-SETTLEMENT-YES-V2"
    for cluster in final:
        accepted = []
        for row in cluster.rows:
            total_rows += 1
            _require(type(row.target) is int and row.target in (0, 1) and row.lifecycle_state == "FINAL",
                     "invalid held-out binary label lineage")
            query = ProbabilityQueryV2(artifact.scope, row.row_id, row.feature_values)
            book = None
            if terminal and row.book_probability_bracket is not None:
                bid, ask = row.book_probability_bracket
                book = terminal_book_comparator(artifact, query, bid_probability=bid, ask_probability=ask)
                book_brackets.append((row.row_id, book))
                book_available += 1
            try:
                result = predict_probability_data_only(artifact, query)
            except ProbabilityModelError as exc:
                if exc.probability_reason != "MODEL_OUT_OF_DISTRIBUTION":
                    raise
                ood_surrendered += 1
                if book is not None:
                    book_available_when_ood += 1
                continue
            learned_available += 1
            if terminal and book is None:
                continue
            accepted.append(row)
            probabilities.append(result.calibrated_probability)
            outcomes.append(row.target)
        if accepted:
            eligible.append(_ObservationCluster(cluster.cluster_id, tuple(accepted), cluster.begins_at, cluster.ends_at))
    _require(bool(eligible), "no eligible held-out comparison opportunities", stage="METRIC_SURFACE_UNAVAILABLE")
    return _EvaluationSurface(
        cutoff, tuple(eligible), tuple(probabilities), tuple(outcomes), len(final), total_rows,
        learned_available, ood_surrendered, book_available, book_available_when_ood, tuple(book_brackets),
    )


def _metrics(probabilities: tuple[float, ...], outcomes: tuple[int, ...]) -> dict:
    brier = tuple(compute_math_08_brier_score(p, y) for p, y in zip(probabilities, outcomes, strict=True))
    log_loss = tuple(compute_math_09_log_loss(p, y) for p, y in zip(probabilities, outcomes, strict=True))
    return {
        "mean_brier": math.fsum(brier) / len(brier), "mean_log_loss": math.fsum(log_loss) / len(log_loss),
        "calibration": compute_math_10_expected_calibration_error_v2(probabilities, outcomes, "EQUAL_WIDTH", 10),
    }


def heldout_probability_metrics(
    artifact: ClassificationArtifactV2, final: tuple[_ObservationCluster, ...], *, evaluation_cutoff: datetime,
) -> dict:
    surface = _heldout_probability_surface(artifact, final, evaluation_cutoff)
    return _comparison_metrics(artifact, surface)


def _comparison_probabilities(artifact: ClassificationArtifactV2, surface: _EvaluationSurface) -> dict:
    count = len(surface.probabilities)
    targets = {
        "LEARNED": surface.probabilities,
        "JEFFREYS": (artifact.jeffreys_alpha / (artifact.jeffreys_alpha + artifact.jeffreys_beta),) * count,
    }
    if artifact.scope.task_id == "PM-SETTLEMENT-YES-V2":
        targets["MARKET_MIDPOINT"] = tuple(row.feature_values[0] for row in _as_rows(surface.eligible))
    return targets


def _comparison_metrics(artifact: ClassificationArtifactV2, surface: _EvaluationSurface) -> dict:
    probabilities = _comparison_probabilities(artifact, surface)
    metrics = {name: _metrics(values, surface.outcomes) for name, values in probabilities.items()}
    count = len(surface.probabilities)
    availability = {
        "LEARNED": {"available": surface.learned_available, "surrendered_to_ood": surface.ood_surrendered},
        "JEFFREYS": {"available": surface.total_rows, "available_while_learned_surrendered": surface.ood_surrendered},
    }
    if "MARKET_MIDPOINT" in probabilities:
        availability["MARKET_MIDPOINT"] = {
            "available": surface.book_available, "unavailable": surface.total_rows - surface.book_available,
            "available_while_learned_surrendered": surface.book_available_when_ood,
        }
    return {
        "metric_owner_ids": ("MATH-08", "MATH-09", "MATH-10"),
        "final_clusters": surface.total_clusters, "final_rows": surface.total_rows,
        "eligible_clusters": len(surface.eligible), "eligible_rows": count,
        "ood_abstention_rows": surface.ood_surrendered, "pairing_unavailable_rows": surface.learned_available - count,
        "lifecycle_counts": artifact.lifecycle_counts, "comparators": metrics,
        "comparator_availability": availability, "book_brackets": surface.book_brackets,
        "eligible_lineage": _lineage(surface.eligible),
    }


def _evaluation_row_indices(surface: _EvaluationSurface) -> tuple[range, ...]:
    indices = []
    start = 0
    for cluster in surface.eligible:
        end = start + len(cluster.rows)
        indices.append(range(start, end))
        start = end
    return tuple(indices)


def _evaluation_plan(artifact: ClassificationArtifactV2, surface: _EvaluationSurface) -> _PairedClusterPlanV36:
    cohort_ref = _digest({
        "artifact_id": artifact.artifact_id, "evaluation_lineage": _lineage(surface.eligible),
        "probabilities": tuple(value.hex() for value in surface.probabilities), "outcomes": surface.outcomes,
        "book_brackets": tuple(
            (row_id, str(book.yes_bid_probability), str(book.yes_ask_probability))
            for row_id, book in surface.book_brackets
        ),
    })
    return _plan_for(
        surface.eligible, lock_id=cohort_ref, cohort_ref=cohort_ref, cutoff=surface.cutoff,
        partition="METRIC_CURRENT", dependence=artifact.dependence,
    )


def _paired_metric_bank(
    artifact: ClassificationArtifactV2, surface: _EvaluationSurface, plan: _PairedClusterPlanV36,
) -> dict:
    outcomes = surface.outcomes
    probabilities = _comparison_probabilities(artifact, surface)
    pairs = tuple(name for name in probabilities if name != "LEARNED")
    targets = tuple(
        f"LEARNED_MINUS_{name}::{metric}" for name in pairs for metric in ("MEAN_BRIER", "MEAN_LOG_LOSS", "ECE")
    )
    brier = {
        name: tuple(compute_math_08_brier_score(p, y) for p, y in zip(values, outcomes, strict=True))
        for name, values in probabilities.items()
    }
    losses = {
        name: tuple(compute_math_09_log_loss(p, y) for p, y in zip(values, outcomes, strict=True))
        for name, values in probabilities.items()
    }

    def difference(expanded):
        labels = tuple(outcomes[index] for index in expanded)
        summary = {}
        for name, values in probabilities.items():
            expanded_values = tuple(values[index] for index in expanded)
            summary[name] = (
                math.fsum(brier[name][index] for index in expanded) / len(expanded),
                math.fsum(losses[name][index] for index in expanded) / len(expanded),
                compute_math_10_expected_calibration_error_v2(
                    expanded_values, labels, "EQUAL_WIDTH", 10,
                )["expected_calibration_error"],
            )
        return tuple(
            left - right for name in pairs
            for left, right in zip(summary["LEARNED"], summary[name], strict=True)
        )

    row_indices = _evaluation_row_indices(surface)
    records = []
    for replicate, draw in enumerate(plan.indices):
        if sum(len(row_indices[cluster]) for cluster in draw) > _MAX_ROWS:
            records.append({"replicate": replicate, "status": "INVALID", "values": None,
                            "reason": "PAIRED_METRIC_RESOURCE_UNAVAILABLE"})
            continue
        expanded = tuple(row for cluster in draw for row in row_indices[cluster])
        values = difference(expanded)
        records.append({"replicate": replicate, "status": "VALID", "values": values, "reason": None})
    valid = all(record["status"] == "VALID" for record in records)
    intervals = None
    if valid:
        intervals = tuple(
            tuple(values[rank - 1] for rank in _BOOTSTRAP_RANKS)
            for values in (
                sorted(record["values"][column] for record in records) for column in range(len(targets))
            )
        )
    return {
        "status": "VALID" if valid else "PAIRED_METRIC_INTERVAL_UNAVAILABLE",
        "plan_id": plan.spec.plan_id, "targets": targets, "point_differences": difference(range(len(outcomes))),
        "intervals": intervals, "ranks": _BOOTSTRAP_RANKS, "records": tuple(records),
    }


def heldout_continuous_metrics(
    artifact: RegressionArtifactV2, final: tuple[_ObservationCluster, ...], *, evaluation_cutoff: datetime,
) -> dict:
    _require(type(artifact) is RegressionArtifactV2, "typed Huber artifact required for held-out evaluation")
    _check_final_lineage(artifact, final, evaluation_cutoff)
    eligible = []
    surrendered = []
    for row in _as_rows(final):
        _require(row.lifecycle_state == "FINAL" and type(row.target) is Decimal and row.target.is_finite(),
                 "invalid continuous held-out label lineage")
        try:
            result = score_continuous(artifact, ProbabilityQueryV2(artifact.scope, row.row_id, row.feature_values))
        except ProbabilityModelError as exc:
            if exc.probability_reason != "MODEL_OUT_OF_DISTRIBUTION":
                raise
            surrendered.append(row.row_id)
            continue
        target = float(row.target)
        _binary64(target)
        eligible.append({
            "row_id": row.row_id, "target": row.target, "prediction": result.predicted_value,
            "lower": result.lower_value, "upper": result.upper_value,
            "covered": result.lower_value <= target <= result.upper_value,
            "absolute_error": abs(target - result.predicted_value),
        })
    n = len(eligible)
    covered = sum(row["covered"] for row in eligible)
    return {
        "unit": artifact.scope.label_unit, "final_clusters": len(final), "final_rows": n + len(surrendered),
        "eligible_rows": n, "ood_abstention_rows": len(surrendered), "ood_abstention_lineage": tuple(surrendered),
        "covered_rows": covered, "coverage_rate": covered / n if n else None,
        "mean_interval_width": math.fsum(row["upper"] - row["lower"] for row in eligible) / n if n else None,
        "mean_absolute_error": math.fsum(row["absolute_error"] for row in eligible) / n if n else None,
        "assumption": artifact.dependence.acceptance_ref, "rows": tuple(eligible),
    }


def calibration_diagnostic_logit(probability: float) -> float:
    _binary64(probability)
    _require(0.0 <= probability <= 1.0, "calibration diagnostic input outside probability range")
    p = min(max(probability, math.nextafter(0.0, 1.0)), math.nextafter(1.0, 0.0))
    return math.log(p) - math.log1p(-p)


def _fit_calibration_diagnostic(logits: tuple[float, ...], outcomes: tuple[int, ...]) -> tuple[float, float]:
    import warnings

    import numpy as np
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.linear_model import LogisticRegression

    by_outcome = tuple(tuple(value for value, label in zip(logits, outcomes, strict=True) if label == c)
                       for c in (0, 1))
    negative, positive = by_outcome
    _require(bool(negative) and bool(positive)
             and max(negative) > min(positive) and max(positive) > min(negative),
             "single class, constant logit, or separated calibration diagnostic",
             stage="CALIBRATION_DIAGNOSTIC_UNAVAILABLE")
    options = dict(_LOGISTIC_OPTIONS)
    options.update(C=math.inf, n_jobs=1)
    diagnostic = LogisticRegression(**options)
    try:
        X = np.ascontiguousarray(logits, dtype=np.float64).reshape((-1, 1))
        y = np.ascontiguousarray(outcomes, dtype=np.int64)
        with warnings.catch_warnings(record=True) as observed:
            warnings.simplefilter("always")
            diagnostic.fit(X, y)
            _check_warnings(observed, ConvergenceWarning)
        intercept, slope = float(diagnostic.intercept_[0]), float(diagnostic.coef_[0, 0])
        _binary64(intercept)
        _binary64(slope)
        _require(diagnostic.classes_.tolist() == [0, 1] and 1 <= int(diagnostic.n_iter_[0]) <= 100,
                 "calibration diagnostic class or iteration failure", stage="CALIBRATION_DIAGNOSTIC_UNAVAILABLE")
        for logit, reference in zip(logits, diagnostic.decision_function(X), strict=True):
            _require(_exact_parity(intercept + slope * logit, float(reference), classification=False),
                     "calibration diagnostic inference mismatch", stage="CALIBRATION_DIAGNOSTIC_UNAVAILABLE")
        return intercept, slope
    except (ArithmeticError, ValueError, RuntimeError) as exc:
        raise ProbabilityModelError("CALIBRATION_DIAGNOSTIC_UNAVAILABLE", "unpenalized diagnostic fit failed") from exc


def heldout_calibration_diagnostic(
    artifact: ClassificationArtifactV2, final: tuple[_ObservationCluster, ...], *, evaluation_cutoff: datetime,
) -> dict:
    surface = _heldout_probability_surface(artifact, final, evaluation_cutoff)
    verify_probability_model_environment(artifact.scope.environment_ref)
    return _calibration_diagnostic(surface, _evaluation_plan(artifact, surface))


def _calibration_diagnostic(surface: _EvaluationSurface, plan: _PairedClusterPlanV36) -> dict:
    from threadpoolctl import threadpool_limits

    logits = tuple(map(calibration_diagnostic_logit, surface.probabilities))
    outcomes = surface.outcomes
    indices_by_cluster = _evaluation_row_indices(surface)

    def diagnostic_record(replicate, scores, labels):
        try:
            point = _fit_calibration_diagnostic(scores, labels)
        except ProbabilityModelError as exc:
            return {"replicate": replicate, "status": "INVALID", "values": None, "reason": exc.probability_reason}
        return {"replicate": replicate, "status": "VALID", "values": point, "reason": None}

    records = []
    with threadpool_limits(limits=1):
        original = diagnostic_record(None, logits, outcomes)
        for replicate, draw in enumerate(plan.indices):
            if sum(len(indices_by_cluster[cluster]) for cluster in draw) > _MAX_ROWS:
                records.append({
                    "replicate": replicate, "status": "INVALID", "values": None,
                    "reason": "CALIBRATION_DIAGNOSTIC_RESOURCE_UNAVAILABLE",
                })
                continue
            expanded = tuple(index for cluster in draw for index in indices_by_cluster[cluster])
            records.append(diagnostic_record(
                replicate, tuple(logits[i] for i in expanded), tuple(outcomes[i] for i in expanded),
            ))
    valid = original["status"] == "VALID" and all(record["status"] == "VALID" for record in records)
    intervals = None
    if valid:
        intervals = tuple(
            tuple(values[rank - 1] for rank in _BOOTSTRAP_RANKS)
            for values in (
                sorted(record["values"][column] for record in records)
                for column in (0, 1)
            )
        )
    return {
        "status": "VALID" if valid else "CALIBRATION_DIAGNOSTIC_UNAVAILABLE",
        "targets": ("INTERCEPT", "SLOPE"), "ideal": (0.0, 1.0),
        "constructor": {
            **_constructor_record(True)["LogisticRegression"],
            "C": "UNPENALIZED_C_POSITIVE_INFINITY", "n_jobs": 1,
        },
        "original": original, "intervals": intervals, "plan": _plan_record(plan), "records": tuple(records),
    }


def heldout_probability_evidence(
    artifact: ClassificationArtifactV2,
    final: tuple[_ObservationCluster, ...],
    *,
    evaluation_cutoff: datetime,
) -> tuple[dict, dict]:
    """Reuse the same accepted evaluation occurrence tape for every paired metric and diagnostic."""
    surface = _heldout_probability_surface(artifact, final, evaluation_cutoff)
    verify_probability_model_environment(artifact.scope.environment_ref)
    plan = _evaluation_plan(artifact, surface)
    metrics = _comparison_metrics(artifact, surface)
    metrics["paired"] = _paired_metric_bank(artifact, surface, plan)
    return metrics, _calibration_diagnostic(surface, plan)
