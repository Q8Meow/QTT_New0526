#!/usr/bin/env python3
"""Independent ST12-C execution/no-effect validation without production imports."""

from __future__ import annotations

import ast
import hashlib
import base64
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import (
    Context,
    Decimal,
    DivisionByZero,
    FloatOperation,
    InvalidOperation,
    localcontext,
    Overflow,
    ROUND_HALF_EVEN,
)
from fractions import Fraction
import json
from pathlib import Path
import sys
from types import MappingProxyType
import zlib


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.qku_independent_math_row_receipt import (  # noqa: E402
    EVIDENCE_TIER,
    INDEPENDENT_REFERENCE_NO_PRODUCTION_RUNTIME_IMPORT,
    NO_PRODUCTION_SYSTEM_UNDER_TEST,
    TERMINAL_STATE,
    IndependentMathRowEvidenceV1,
    build_envelope,
    evidence_observation,
    format_evidence_line,
    observed_result,
)

PACKAGE = REPO_ROOT / "src" / "qtt" / "stage1_prediction_markets" / "qku_computation_control_plane"
SUCCESS = "QKU_EXECUTION_INDEPENDENTLY_VALIDATED"
SERVICE_METHODS = (
    "resolve_identity", "resolve_contextual_computability", "resolve_applicable_stack",
    "resolve_required_inputs", "compute_component", "compute_stack", "compare_with_no_trade",
    "evaluate_trade_plan", "get_snapshot_view", "explain_resolution",
    "submit_candidate_proposal", "request_materialization_work_order",
    "compile_replay_paper_cohort", "register_replay_paper_result", "build_evidence_bundle",
)
FORBIDDEN_METHODS = {"submit", "cancel", "amend", "sign", "dispatch", "send"}
NEW_MODULES = (
    "economic_math.py", "receipts.py", "persistence.py", "migrations.py", "outbox.py",
    "transaction.py", "idempotency.py", "rollback.py", "accounting.py", "lifecycle.py",
    "sqlite_reference.py", "execution_science.py",
    "cohort_compiler.py", "input_lock.py", "evidence.py", "model_risk.py",
    "quantum_benchmark.py", "llm_gateway.py",
)


def _qualified_callable_name(node: ast.expr) -> str:
    """Return the complete statically qualified name for a call target."""

    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _qualified_callable_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


LP03_SQLITE_TOPOLOGY_V1 = MappingProxyType({
    'input_resolver.py': (
        ('_EvidencePublishedSourceReadV1', '_read_v1', '41628190cc4e285b46c7abdf8e8349b0fb9813cef7397f0db48b526eea86d8df'),
    ),
    'persistence.py': (
        ('_EvidenceBoundStoreV1', '_open_independent_readback_v1', '8e99931816a80a963f6a6a94d0b0b0d83aab86ade22d453c70ae895c4f878bd8'),
        ('_EvidenceBoundStoreV1', '_require_original_objects_v1', 'a29e18aecd1020b760ceecafaee579bcad6b1079fe0d8960b59434a5e2e2f069'),
        ('_EvidenceBoundStoreV1', '_attach_original_adapter_v1', '5e7b29ef7e3f44e099379c1d874d6f8d4ce20f7f5208a322d7232ee722964fb4'),
        ('_EvidenceBoundStoreV1', '_assert_opened_database_v1', '785a835f5281891bf0c2192d9123477df9338dc3fd63efde414f54cad8e0e563'),
        ('_EvidenceBoundStoreV1', '_close_original_database_v1', '187d1f1dca6edbf4fed47afdd93f5e156a0c0e3cda7d7f81446bb3907448e8d1'),
    ),
    'sqlite_reference.py': (
        ('SQLiteReferenceAdapterV1', '__init__', '50375af671a9795df6e6fa88e37024a9f33b15da61e543c7dd873e44a41cd68b'),
    ),
})

_LP08_SQLITE_TOPOLOGY_V1 = (
    ("SQLiteReferenceAdapterV1", "__init__",
     "cc2baf516bb49f52fd3be137822a879e027c3eb253c92bf0dacb75ec8a3cfaa0"),
    ("SQLiteReferenceAdapterV1", "_lp08_store_v1",
     "5bbb1c08ecd73a26f219cfdf8d39651195a5b62f7d44849156104fd4ee719bea"),
    ("SQLiteReferenceAdapterV1", "_configure_lp08_store_v1",
     "0ca24bcbd3a80edc484e7aae30a7ec89d82de4e5b5ae8173688d53290478b716"),
)

_LP05_SYNTHETIC_SQLITE_READBACK_V1 = (
    ("SQLiteReferenceAdapterV1", "_read_lp05_execution_episode_committed_v1",
     "5be2e21b0fbd84eaa57ff02e13e5e8bedc58743c0f5dc798b81f38962c188d72"),
)

_LP07_OFFLINE_SQLITE_METHODS_V1 = MappingProxyType({
    "sqlite_reference.py": ("SQLiteReferenceAdapterV1", (
        ("_configure_offline_llm_store_v1", "b98e56aff8cfed2a52b06979eac70b9ed86d25e88d1d8471ce14919aa19374c9"),
        ("_offline_llm_store_v1", "93aaaf01106ba09e867ee60d603a56457e7bb65ac39a1804674487bda54cdf42"),
        LP03_SQLITE_TOPOLOGY_V1["sqlite_reference.py"][0][1:],
    )),
    "llm_model_intelligence.py": ("LLMModelIntelligenceControlPlaneV1", (
        ("_offline_watch_path_v1", "ea637d8b1dcbaa8406d1ff2b424177594c57c1487a8805474e19d0be099fc84e"),
        ("_connect", "ef488b3a728cc1f298c2c1100d3194d92d3deb03b3c7fa5b05c9535cccf506cd"),
    )),
    "llm_artifact_manager.py": ("LLMArtifactManagerV1", (
        ("provision_v1", "c9d1c5474ce47a16abe4ae8f07dcd93f6adfd1a50f3718c7b92fcea4edf4f53e"),
        ("_transaction", "bb6716649b803778763705f27792dfb9152ff18bb6c01bf81296e716537473c0"),
    )),
})
_LP07_OFFLINE_SQLITE_BOUNDARIES_V1 = frozenset((
    "_offline_llm_store_v1", "_offline_watch_path_v1", "_configure_offline_llm_store_v1",
))
_LP07_OFFLINE_SQLITE_TYPES_V1 = MappingProxyType({
    "_OfflineLLMStoreProfileV1": "0b9ce16d7820bfa118fd3db8ce10278fc40b673188744537eba29e9da0a0f529",
    "_OfflineLLMStoreRowsV1": "9e861ef6b11ff1f7c21093fa07483118bb109d6b8f62563e1071679afbc07786",
    "_OfflineLLMStoreSessionV1": "9cd866816d37797ad0a2bedde23154ef2313425876f18e4cd0edf0c90c8ff45a",
})
_LP07_SQLITE_PACKAGE_PREFIX = PACKAGE.relative_to(REPO_ROOT).as_posix() + "/"
_LP07_WATCH_CONNECTION_PROFILES_V1 = MappingProxyType({
    "__init__": "self._connect()",
    "_initialize_watch": "self._connect(_OfflineLLMStoreProfileV1.WATCH_BOOTSTRAP)",
    "record_scout": "self._connect(_OfflineLLMStoreProfileV1.WATCH_WRITE)",
    "scout_due": "self._connect()",
    "candidate": "self._connect()",
    "shortlist": "self._connect()",
    "preview": "self._connect(_OfflineLLMStoreProfileV1.WATCH_WRITE)",
    "read_owner_view_v1": "self._connect()",
})


def _lp07_offline_sqlite_applies_v1(relpath: str, source: str) -> bool:
    return relpath.startswith("src/") and (
        (relpath.startswith(_LP07_SQLITE_PACKAGE_PREFIX)
         and relpath.removeprefix(_LP07_SQLITE_PACKAGE_PREFIX) in _LP07_OFFLINE_SQLITE_METHODS_V1)
        or any(name in source for name in _LP07_OFFLINE_SQLITE_BOUNDARIES_V1)
    )


def _lp07_offline_sqlite_failures_v1(relpath: str, tree: ast.Module) -> tuple[str, ...]:
    """Prove the closed adapter and exact owner callsites without creating a runtime exception."""
    failures = []
    approved_nodes = set()
    file_name = relpath.removeprefix(_LP07_SQLITE_PACKAGE_PREFIX)
    profile = _LP07_OFFLINE_SQLITE_METHODS_V1.get(file_name) if file_name != relpath else None
    if profile is not None:
        owner_name, expected_methods = profile
        classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
        owners = [node for node in classes if node.name == owner_name]
        if file_name == "sqlite_reference.py":
            topology = _reference_sqlite_topology_v1(tree)
            if topology is None:
                failures.append("LP08 SQLite lease layout changed")
            else:
                expected_methods = (*expected_methods[:-1], topology[0][1:])
            for type_name, expected_hash in _LP07_OFFLINE_SQLITE_TYPES_V1.items():
                types = [node for node in classes if node.name == type_name]
                if len(types) != 1 or hashlib.sha256(
                    ast.dump(types[0], include_attributes=False).encode("utf-8")
                ).hexdigest() != expected_hash:
                    failures.append(f"LP07 SQLite profile or session changed: {type_name}")
        for method_name, expected_hash in expected_methods:
            methods = [] if len(owners) != 1 else [
                node for node in owners[0].body if isinstance(node, ast.FunctionDef) and node.name == method_name
            ]
            if len(methods) != 1 or hashlib.sha256(
                ast.dump(methods[0], include_attributes=False).encode("utf-8")
            ).hexdigest() != expected_hash:
                failures.append(f"LP07 SQLite owner changed: {file_name}:{method_name}")
            else:
                approved_nodes.update(ast.walk(methods[0]))
        if file_name == "llm_model_intelligence.py" and len(owners) == 1:
            allowed_calls = set()
            for method in (node for node in owners[0].body if isinstance(node, ast.FunctionDef)):
                calls = [node for node in ast.walk(method) if isinstance(node, ast.Call)
                         and _qualified_callable_name(node.func) == "self._connect"]
                if method.name in _LP07_WATCH_CONNECTION_PROFILES_V1:
                    expected = _LP07_WATCH_CONNECTION_PROFILES_V1[method.name]
                    if len(calls) == 1 and ast.unparse(calls[0]) == expected:
                        allowed_calls.add(calls[0].func)
            actual_calls = {node for node in ast.walk(owners[0]) if isinstance(node, ast.Attribute)
                            and _qualified_callable_name(node) == "self._connect"}
            if actual_calls != allowed_calls or len(allowed_calls) != len(_LP07_WATCH_CONNECTION_PROFILES_V1):
                failures.append("LP07 SQLite watch connection profile changed")
    for node in ast.walk(tree):
        name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None
        if isinstance(node, ast.Constant) and type(node.value) is str:
            name = node.value
        if name in _LP07_OFFLINE_SQLITE_BOUNDARIES_V1 and node not in approved_nodes:
            failures.append(f"LP07 SQLite owner bypass: {relpath}:{name}")
    return tuple(failures)


def _lp03_sqlite_topology_nodes_v1(file_name: str, tree: ast.Module):
    """Match the selected original SQLite owners, including their guarded reads."""
    profile = (_reference_sqlite_topology_v1(tree) if file_name == "sqlite_reference.py"
               else LP03_SQLITE_TOPOLOGY_V1.get(file_name))
    return _exact_sqlite_topology_nodes_v1(profile, tree)


def _reference_sqlite_topology_v1(tree: ast.Module):
    """Use the protected predecessor or the reviewed LP08 layout as a whole."""
    lp08_present = any(
        (isinstance(node, ast.FunctionDef) and node.name.startswith(("_lp08_", "_configure_lp08_")))
        or (isinstance(node, ast.Attribute) and node.attr.startswith("_lp08_research_"))
        or (isinstance(node, ast.Constant) and type(node.value) is str and node.value.startswith("_lp08_research_"))
        for node in ast.walk(tree)
    )
    if not lp08_present:
        return LP03_SQLITE_TOPOLOGY_V1["sqlite_reference.py"]
    if all(_exact_sqlite_method_v1(tree, *row) is not None for row in _LP08_SQLITE_TOPOLOGY_V1):
        return _LP08_SQLITE_TOPOLOGY_V1
    return None


def _lp05_synthetic_sqlite_readback_nodes_v1(file_name: str, tree: ast.Module):
    """Enroll only the sealed independent readback for the original LP05 local tape."""
    profile = _LP05_SYNTHETIC_SQLITE_READBACK_V1 if file_name == "sqlite_reference.py" else None
    imports, calls = _exact_sqlite_topology_nodes_v1(profile, tree)
    if (len(imports) == len(calls) == 1 and next(iter(imports)).names[0].name == "_sqlite3"
            and _qualified_callable_name(next(iter(calls)).func) == "_sqlite3.connect"):
        return imports, calls
    return set(), set()


def _exact_sqlite_topology_nodes_v1(profiles, tree: ast.Module):
    imports, calls = set(), set()
    if profiles is None:
        return imports, calls
    for owner_name, method_name, expected in profiles:
        method = _exact_sqlite_method_v1(tree, owner_name, method_name, expected)
        if method is None:
            continue
        for node in ast.walk(method):
            if (isinstance(node, ast.Import) and len(node.names) == 1
                    and node.names[0].name in ("sqlite3", "_sqlite3") and node.names[0].asname is None):
                imports.add(node)
            if isinstance(node, ast.Call) and _qualified_callable_name(node.func) in ("_sqlite3.connect", "connect"):
                calls.add(node)
    return imports, calls


def _exact_sqlite_method_v1(tree: ast.Module, owner_name: str, method_name: str, expected: str):
    owners = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == owner_name]
    methods = [] if len(owners) != 1 else [node for node in owners[0].body
        if isinstance(node, ast.FunctionDef) and node.name == method_name]
    if len(methods) != 1:
        return None
    method = methods[0]
    actual = hashlib.sha256(ast.dump(method, include_attributes=False).encode("utf-8")).hexdigest()
    return method if actual == expected else None


class _IndependentArtifactRejection(ValueError):
    def __init__(self, failure_family: str, message: str) -> None:
        self.failure_family = failure_family
        super().__init__(message)


_INDEPENDENT_DECIMAL_PRECISION = 34
_INDEPENDENT_DECIMAL_ROUNDING = ROUND_HALF_EVEN


def _independent_decimal_context() -> Context:
    context = Context(
        prec=_INDEPENDENT_DECIMAL_PRECISION,
        rounding=_INDEPENDENT_DECIMAL_ROUNDING,
    )
    context.traps[FloatOperation] = True
    context.traps[InvalidOperation] = True
    context.traps[DivisionByZero] = True
    context.traps[Overflow] = True
    return context


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _IndependentArtifactRejection(
            "MODEL_ARTIFACT_REQUIRED", f"{name} is required"
        )
    return value


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, (bool, float)):
        raise _IndependentArtifactRejection(
            "FLOAT_DECIMAL_CONTAMINATION",
            f"{name} must be Decimal, canonical string, or integer",
        )
    try:
        if isinstance(value, Decimal):
            result = value
        elif isinstance(value, (str, int)):
            result = _independent_decimal_context().create_decimal(value)
        else:
            raise TypeError(f"unsupported exact-Decimal input type: {type(value).__name__}")
    except (InvalidOperation, Overflow, ValueError, TypeError) as exc:
        raise _IndependentArtifactRejection(
            "INVALID_NUMERIC_INPUT", f"{name} is not a valid Decimal"
        ) from exc
    if not result.is_finite():
        raise _IndependentArtifactRejection(
            "NONFINITE_NUMERIC_INPUT", f"{name} must be finite"
        )
    return result


def _utc(value: datetime | str, name: str) -> datetime:
    try:
        result = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise _IndependentArtifactRejection(
            "MODEL_ARTIFACT_REQUIRED", f"{name} must be an ISO datetime"
        ) from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise _IndependentArtifactRejection(
            "MODEL_ARTIFACT_REQUIRED", f"{name} must be timezone-aware"
        )
    return result.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class _IndependentFillProbabilityArtifactV1:
    artifact_id: str
    artifact_version: str
    feature_schema_ref: str
    calibration_receipt_ref: str
    scope_ref: str
    horizon_seconds: int
    probability: object
    feature_snapshot_ref: str
    feature_observed_at: datetime | str
    evaluated_at: datetime | str
    artifact_valid_until: datetime | str
    maximum_feature_age: timedelta
    calibration_state: str

    def __post_init__(self) -> None:
        for name in (
            "artifact_id",
            "artifact_version",
            "feature_schema_ref",
            "calibration_receipt_ref",
            "scope_ref",
            "feature_snapshot_ref",
            "calibration_state",
        ):
            _text(getattr(self, name), name)
        if (
            isinstance(self.horizon_seconds, bool)
            or not isinstance(self.horizon_seconds, int)
            or self.horizon_seconds <= 0
        ):
            raise _IndependentArtifactRejection(
                "OUT_OF_DOMAIN", "horizon_seconds must be positive"
            )
        probability = _decimal(self.probability, "probability")
        if probability < 0 or probability > 1:
            raise _IndependentArtifactRejection(
                "OUT_OF_DOMAIN", "probability must be in [0,1]"
            )
        observed = _utc(self.feature_observed_at, "feature_observed_at")
        evaluated = _utc(self.evaluated_at, "evaluated_at")
        valid_until = _utc(self.artifact_valid_until, "artifact_valid_until")
        if (
            not isinstance(self.maximum_feature_age, timedelta)
            or self.maximum_feature_age <= timedelta(0)
        ):
            raise _IndependentArtifactRejection(
                "MODEL_ARTIFACT_REQUIRED",
                "maximum_feature_age must be explicit and positive",
            )
        if (
            self.calibration_state != "VALIDATED"
            or evaluated < observed
            or evaluated - observed > self.maximum_feature_age
            or evaluated >= valid_until
        ):
            raise _IndependentArtifactRejection(
                "MODEL_ARTIFACT_REQUIRED",
                "model calibration, validity, or feature freshness gate failed",
            )
        object.__setattr__(self, "probability", probability)
        object.__setattr__(self, "feature_observed_at", observed)
        object.__setattr__(self, "evaluated_at", evaluated)
        object.__setattr__(self, "artifact_valid_until", valid_until)


def _independent_fill_probability(
    artifact: _IndependentFillProbabilityArtifactV1 | None,
    *,
    feature_schema_ref: str,
    scope_ref: str,
    horizon_seconds: int,
) -> Decimal:
    if artifact is None:
        raise _IndependentArtifactRejection(
            "MODEL_ARTIFACT_REQUIRED", "no default fill-probability model exists"
        )
    if (
        artifact.feature_schema_ref != feature_schema_ref
        or artifact.scope_ref != scope_ref
        or artifact.horizon_seconds != horizon_seconds
    ):
        raise _IndependentArtifactRejection(
            "MODEL_ARTIFACT_REQUIRED",
            "model artifact is outside declared schema, scope, or horizon",
        )
    assert isinstance(artifact.probability, Decimal)
    return artifact.probability


@dataclass(frozen=True, slots=True)
class _IndependentFillDistributionArtifactV1:
    artifact_id: str
    artifact_version: str
    source_binding_ref: str
    scope_ref: str
    horizon_seconds: int
    evaluated_at: datetime | str
    artifact_valid_until: datetime | str
    order_quantity: object
    normalization_tolerance: object
    fill_quantity_distribution: tuple[tuple[object, object], ...]

    def __post_init__(self) -> None:
        for name in (
            "artifact_id",
            "artifact_version",
            "source_binding_ref",
            "scope_ref",
        ):
            _text(getattr(self, name), name)
        if (
            isinstance(self.horizon_seconds, bool)
            or not isinstance(self.horizon_seconds, int)
            or self.horizon_seconds <= 0
        ):
            raise _IndependentArtifactRejection(
                "MODEL_ARTIFACT_REQUIRED",
                "distribution horizon must be explicit and positive",
            )
        evaluated = _utc(self.evaluated_at, "evaluated_at")
        valid_until = _utc(self.artifact_valid_until, "artifact_valid_until")
        if (
            evaluated >= valid_until
            or not isinstance(self.fill_quantity_distribution, tuple)
            or not self.fill_quantity_distribution
        ):
            raise _IndependentArtifactRejection(
                "MODEL_ARTIFACT_REQUIRED", "distribution artifact is stale or empty"
            )
        maximum = _decimal(self.order_quantity, "order_quantity")
        tolerance = _decimal(self.normalization_tolerance, "normalization_tolerance")
        if maximum < 0 or tolerance < 0:
            raise _IndependentArtifactRejection(
                "OUT_OF_DOMAIN", "distribution bounds must be nonnegative"
            )
        object.__setattr__(self, "evaluated_at", evaluated)
        object.__setattr__(self, "artifact_valid_until", valid_until)
        object.__setattr__(self, "order_quantity", maximum)
        object.__setattr__(self, "normalization_tolerance", tolerance)


@dataclass(frozen=True, slots=True)
class _IndependentExpectedFillComputationV1:
    probability_sum: Decimal
    weighted_sum: Decimal
    normalized_expected_fill: Decimal


def _independent_expected_fill_computation(
    artifact: _IndependentFillDistributionArtifactV1 | None,
) -> _IndependentExpectedFillComputationV1:
    if artifact is None or not isinstance(
        artifact, _IndependentFillDistributionArtifactV1
    ):
        raise _IndependentArtifactRejection(
            "MODEL_ARTIFACT_REQUIRED", "a versioned fill distribution is required"
        )
    maximum = artifact.order_quantity
    tolerance = artifact.normalization_tolerance
    assert isinstance(maximum, Decimal) and isinstance(tolerance, Decimal)
    if tolerance >= 1:
        raise _IndependentArtifactRejection(
            "OUT_OF_DOMAIN", "normalization tolerance must be less than one"
        )
    probability_sum = Decimal(0)
    weighted_sum = Decimal(0)
    with localcontext(_independent_decimal_context()) as context:
        for index, item in enumerate(artifact.fill_quantity_distribution):
            if not isinstance(item, tuple) or len(item) != 2:
                raise _IndependentArtifactRejection(
                    "INVALID_CONTRACT",
                    "distribution rows must be (quantity, probability)",
                )
            quantity = _decimal(item[0], f"distribution[{index}].quantity")
            probability = _decimal(item[1], f"distribution[{index}].probability")
            if quantity < 0 or probability < 0 or probability > 1:
                raise _IndependentArtifactRejection(
                    "OUT_OF_DOMAIN", "distribution quantity/probability is invalid"
                )
            if quantity > maximum:
                raise _IndependentArtifactRejection(
                    "OUT_OF_DOMAIN", "fill support exceeds order quantity"
                )
            probability_sum = context.add(probability_sum, probability)
            weighted_sum = context.add(
                weighted_sum, context.multiply(quantity, probability)
            )
    if probability_sum <= 0 or abs(probability_sum - Decimal(1)) > tolerance:
        raise _IndependentArtifactRejection(
            "OUT_OF_DOMAIN",
            "fill probabilities exceed the explicitly declared normalization tolerance",
        )
    with localcontext(_independent_decimal_context()) as context:
        normalized_expected_fill = context.divide(weighted_sum, probability_sum)
    if normalized_expected_fill < 0 or normalized_expected_fill > maximum:
        raise _IndependentArtifactRejection(
            "OUT_OF_DOMAIN", "expected fill is outside order support"
        )
    return _IndependentExpectedFillComputationV1(
        probability_sum=probability_sum,
        weighted_sum=weighted_sum,
        normalized_expected_fill=normalized_expected_fill,
    )


def _independent_expected_fill(
    artifact: _IndependentFillDistributionArtifactV1 | None,
) -> Decimal:
    return _independent_expected_fill_computation(artifact).normalized_expected_fill


def _assigned_literal(path: Path, name: str) -> object:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise ValueError(f"missing literal {name}")


def _archive_rows(path: Path, name: str) -> tuple[dict[str, object], ...]:
    payload = _assigned_literal(path, name)
    if not isinstance(payload, str):
        raise ValueError(f"{name} is not literal text")
    text = zlib.decompress(base64.b85decode(payload.encode("ascii"))).decode(
        "utf-8-sig"
    )
    rows = tuple(json.loads(line) for line in text.splitlines() if line.strip())
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"{name} contains a nonobject")
    return rows


def _capture_rejection(callable_, family: str, message: str) -> dict[str, object]:
    try:
        callable_()
    except _IndependentArtifactRejection as exc:
        if exc.failure_family != family or message not in str(exc):
            raise ValueError(
                f"wrong independent rejection: {exc.failure_family}::{exc}"
            ) from exc
        return {
            "failure_family": exc.failure_family,
            "exception_type": type(exc).__name__,
            "message": str(exc),
        }
    raise ValueError(f"expected rejection {family}::{message} was accepted")


def _independent_decimal_boundary_evidence() -> dict[str, object]:
    high_precision_text = "0.12345678901234567890123456789012345"
    boundary_context = _independent_decimal_context()
    maximum_exponent = boundary_context.Emax
    maximum_accepted_exponent_text = f"1e{maximum_exponent}"
    maximum_plus_one_overflow_text = f"1e{maximum_exponent + 1}"
    expected_string_conversion = Decimal(
        "0.1234567890123456789012345678901234"
    )
    parsed_string = _decimal(high_precision_text, "high_precision_string")
    parsed_integer = _decimal(100, "integer_input")
    parsed_maximum_exponent = _decimal(
        maximum_accepted_exponent_text,
        "maximum_accepted_exponent",
    )
    decimal_input = Decimal(high_precision_text)
    preserved_decimal = _decimal(decimal_input, "decimal_input")

    class _NumericLookingObject:
        def __str__(self) -> str:
            return "0.5"

    if (
        parsed_string != expected_string_conversion
        or parsed_integer != Decimal(100)
        or not parsed_maximum_exponent.is_finite()
        or parsed_maximum_exponent.adjusted() != maximum_exponent
        or preserved_decimal is not decimal_input
        or preserved_decimal != decimal_input
    ):
        raise ValueError("independent exact-Decimal accepted-input contract differs")

    rejected_inputs = {
        "bool": _capture_rejection(
            lambda: _decimal(True, "bool_input"),
            "FLOAT_DECIMAL_CONTAMINATION",
            "must be Decimal, canonical string, or integer",
        ),
        "float": _capture_rejection(
            lambda: _decimal(0.5, "float_input"),
            "FLOAT_DECIMAL_CONTAMINATION",
            "must be Decimal, canonical string, or integer",
        ),
        "invalid_text": _capture_rejection(
            lambda: _decimal("not-a-number", "invalid_text"),
            "INVALID_NUMERIC_INPUT",
            "is not a valid Decimal",
        ),
        "context_overflow_text": _capture_rejection(
            lambda: _decimal(
                maximum_plus_one_overflow_text,
                "context_overflow_text",
            ),
            "INVALID_NUMERIC_INPUT",
            "is not a valid Decimal",
        ),
        "nonfinite_text": _capture_rejection(
            lambda: _decimal("NaN", "nonfinite_text"),
            "NONFINITE_NUMERIC_INPUT",
            "must be finite",
        ),
        "tuple_decimal_representation": _capture_rejection(
            lambda: _decimal(
                (0, (1, 2, 3), -2),
                "tuple_decimal_representation",
            ),
            "INVALID_NUMERIC_INPUT",
            "is not a valid Decimal",
        ),
        "list_decimal_representation": _capture_rejection(
            lambda: _decimal(
                [0, (1, 2, 3), -2],
                "list_decimal_representation",
            ),
            "INVALID_NUMERIC_INPUT",
            "is not a valid Decimal",
        ),
        "unsupported_object": _capture_rejection(
            lambda: _decimal(_NumericLookingObject(), "unsupported_object"),
            "INVALID_NUMERIC_INPUT",
            "is not a valid Decimal",
        ),
    }
    return {
        "accepted_numeric_input_classes": {
            "canonical_string": {
                "input": high_precision_text,
                "observed": parsed_string,
                "fresh_context_create_decimal": True,
            },
            "integer": {
                "input": 100,
                "observed": parsed_integer,
                "fresh_context_create_decimal": True,
            },
            "context_emax_string": {
                "input": maximum_accepted_exponent_text,
                "observed": parsed_maximum_exponent,
                "fresh_context_create_decimal": True,
            },
            "Decimal": {
                "input": decimal_input,
                "observed": preserved_decimal,
                "input_object_preserved": preserved_decimal is decimal_input,
            },
        },
        "rejected_numeric_input_classes": rejected_inputs,
        "precision": _INDEPENDENT_DECIMAL_PRECISION,
        "rounding": "ROUND_HALF_EVEN",
        "string_and_integer_input_conversion": "FRESH_CONTEXT_CREATE_DECIMAL",
        "decimal_object_input_conversion": "PRESERVE_EXACT_OBJECT",
        "context_overflow_boundary": {
            "maximum_exponent": maximum_exponent,
            "maximum_accepted_exponent_text": maximum_accepted_exponent_text,
            "maximum_plus_one_overflow_text": maximum_plus_one_overflow_text,
            "accepted_maximum_exponent_result": parsed_maximum_exponent,
            "overflow_rejection_family": rejected_inputs[
                "context_overflow_text"
            ]["failure_family"],
            "overflow_exception_type_after_translation": rejected_inputs[
                "context_overflow_text"
            ]["exception_type"],
        },
        "invalid_input_rejection": rejected_inputs["invalid_text"],
        "nonfinite_input_rejection": rejected_inputs["nonfinite_text"],
        "float_contamination_rejection": rejected_inputs["float"],
    }


def _fill_probability_fixture(
    horizon: int,
    probability: object,
    **overrides: object,
) -> _IndependentFillProbabilityArtifactV1:
    observed = datetime(2026, 1, 1, tzinfo=UTC)
    values: dict[str, object] = {
        "artifact_id": f"GOLDEN::MODEL::{horizon}",
        "artifact_version": "1",
        "feature_schema_ref": "GOLDEN::FEATURES",
        "calibration_receipt_ref": "GOLDEN::CALIBRATION",
        "scope_ref": "GOLDEN::SCOPE",
        "horizon_seconds": horizon,
        "probability": probability,
        "feature_snapshot_ref": f"GOLDEN::FEATURE-SNAPSHOT::{horizon}",
        "feature_observed_at": observed,
        "evaluated_at": observed + timedelta(seconds=1),
        "artifact_valid_until": observed + timedelta(minutes=1),
        "maximum_feature_age": timedelta(seconds=5),
        "calibration_state": "VALIDATED",
    }
    values.update(overrides)
    return _IndependentFillProbabilityArtifactV1(**values)  # type: ignore[arg-type]


def _distribution_fixture(
    distribution: tuple[tuple[object, object], ...],
    **overrides: object,
) -> _IndependentFillDistributionArtifactV1:
    evaluated = datetime(2026, 1, 1, tzinfo=UTC)
    values: dict[str, object] = {
        "artifact_id": "GOLDEN::DISTRIBUTION",
        "artifact_version": "1",
        "source_binding_ref": "GOLDEN::SOURCE",
        "scope_ref": "GOLDEN::SCOPE",
        "horizon_seconds": 30,
        "evaluated_at": evaluated,
        "artifact_valid_until": evaluated + timedelta(minutes=1),
        "order_quantity": "100",
        "normalization_tolerance": "0",
        "fill_quantity_distribution": distribution,
    }
    values.update(overrides)
    return _IndependentFillDistributionArtifactV1(**values)  # type: ignore[arg-type]


def _validate_execution_math_owner_ast(
    economic_tree: ast.Module,
    context_tree: ast.Module,
    independent_tree: ast.Module,
) -> None:
    for node in ast.walk(independent_tree):
        modules = (
            [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
        )
        if any(module.split(".", 1)[0] in {"src", "qtt"} for module in modules):
            raise ValueError("independent execution validator imports production source")

    def function(tree: ast.Module, name: str) -> ast.FunctionDef:
        return next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == name
        )

    def assigned_expression(tree: ast.Module, name: str) -> ast.expr:
        return next(
            node.value
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == name
                for target in node.targets
            )
        )

    def context_call_has_contract(
        function_node: ast.FunctionDef,
        precision: str | int,
        rounding: str,
    ) -> bool:
        for call in (
            node for node in ast.walk(function_node) if isinstance(node, ast.Call)
        ):
            if not isinstance(call.func, ast.Name) or call.func.id != "Context":
                continue
            keywords = {keyword.arg: keyword.value for keyword in call.keywords}
            precision_node = keywords.get("prec")
            rounding_node = keywords.get("rounding")
            precision_matches = (
                isinstance(precision, int)
                and isinstance(precision_node, ast.Constant)
                and precision_node.value == precision
            ) or (
                isinstance(precision, str)
                and isinstance(precision_node, ast.Name)
                and precision_node.id == precision
            )
            if (
                precision_matches
                and isinstance(rounding_node, ast.Name)
                and rounding_node.id == rounding
            ):
                return True
        return False

    def enabled_decimal_traps(function_node: ast.FunctionDef) -> set[str]:
        traps: set[str] = set()
        for node in ast.walk(function_node):
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Subscript)
                and isinstance(node.targets[0].value, ast.Attribute)
                and node.targets[0].value.attr == "traps"
                and isinstance(node.targets[0].slice, ast.Name)
                and isinstance(node.value, ast.Constant)
                and node.value.value is True
            ):
                traps.add(node.targets[0].slice.id)
        return traps

    required_traps = {
        "FloatOperation",
        "InvalidOperation",
        "DivisionByZero",
        "Overflow",
    }
    production_context = function(context_tree, "decimal_context_v1")
    precision_assignment = assigned_expression(context_tree, "DECIMAL_PRECISION")
    rounding_assignment = assigned_expression(context_tree, "DECIMAL_ROUNDING")
    if (
        not isinstance(precision_assignment, ast.Constant)
        or precision_assignment.value != 34
        or not isinstance(rounding_assignment, ast.Name)
        or rounding_assignment.id != "ROUND_HALF_EVEN"
        or not context_call_has_contract(
            production_context, "DECIMAL_PRECISION", "DECIMAL_ROUNDING"
        )
        or enabled_decimal_traps(production_context) != required_traps
    ):
        raise ValueError("production exact-Decimal context contract differs")

    production_exact_decimal = function(context_tree, "exact_decimal")

    def value_isinstance_types(node: ast.AST) -> tuple[str, ...] | None:
        if (
            not isinstance(node, ast.Call)
            or not isinstance(node.func, ast.Name)
            or node.func.id != "isinstance"
            or len(node.args) != 2
            or not isinstance(node.args[0], ast.Name)
            or node.args[0].id != "value"
        ):
            return None
        type_node = node.args[1]
        if isinstance(type_node, ast.Name):
            return (type_node.id,)
        if isinstance(type_node, ast.Tuple):
            names = tuple(
                element.id
                for element in type_node.elts
                if isinstance(element, ast.Name)
            )
            return names if len(names) == len(type_node.elts) else None
        return None

    def body_has_reason(node: ast.AST, reason: str) -> bool:
        return any(
            isinstance(child, ast.Attribute)
            and isinstance(child.value, ast.Name)
            and child.value.id == "ReasonCode"
            and child.attr == reason
            for child in ast.walk(node)
        )

    def body_calls_name(node: ast.AST, name: str) -> bool:
        return any(
            isinstance(child, ast.Call)
            and isinstance(child.func, ast.Name)
            and child.func.id == name
            for child in ast.walk(node)
        )

    def exception_type_names(handler: ast.ExceptHandler) -> tuple[str, ...]:
        if isinstance(handler.type, ast.Name):
            return (handler.type.id,)
        if isinstance(handler.type, ast.Tuple):
            names = tuple(
                element.id
                for element in handler.type.elts
                if isinstance(element, ast.Name)
            )
            return names if len(names) == len(handler.type.elts) else ()
        return ()

    def try_uses_context_create_decimal(
        try_node: ast.Try,
        context_factory: str,
    ) -> bool:
        return any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == "create_decimal"
            and isinstance(call.func.value, ast.Call)
            and isinstance(call.func.value.func, ast.Name)
            and call.func.value.func.id == context_factory
            and len(call.args) == 1
            and isinstance(call.args[0], ast.Name)
            and call.args[0].id == "value"
            for statement in try_node.body
            for call in ast.walk(statement)
        )

    contamination_guards = tuple(
        node
        for node in production_exact_decimal.body
        if isinstance(node, ast.If)
        and {
            types[0]
            for child in ast.walk(node.test)
            if (types := value_isinstance_types(child)) is not None
            and len(types) == 1
        }
        == {"bool", "float"}
        and body_has_reason(node, "FLOAT_DECIMAL_CONTAMINATION")
    )
    exact_admission_guards = tuple(
        node
        for node in production_exact_decimal.body
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.UnaryOp)
        and isinstance(node.test.op, ast.Not)
        and value_isinstance_types(node.test.operand) == ("Decimal", "str", "int")
        and body_has_reason(node, "INVALID_NUMERIC_INPUT")
    )
    production_reason_families = {
        node.attr
        for node in ast.walk(production_exact_decimal)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "ReasonCode"
    }
    production_create_decimal_calls = tuple(
        node
        for node in ast.walk(production_exact_decimal)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "create_decimal"
        and isinstance(node.func.value, ast.Call)
        and isinstance(node.func.value.func, ast.Name)
        and node.func.value.func.id == "decimal_context_v1"
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == "value"
    )
    production_decimal_preservation = any(
        isinstance(node, ast.IfExp)
        and isinstance(node.body, ast.Name)
        and node.body.id == "value"
        and any(
            isinstance(child, ast.Name) and child.id == "Decimal"
            for child in ast.walk(node.test)
        )
        for node in ast.walk(production_exact_decimal)
    )
    production_conversion_handlers = tuple(
        handler
        for try_node in ast.walk(production_exact_decimal)
        if isinstance(try_node, ast.Try)
        and try_uses_context_create_decimal(try_node, "decimal_context_v1")
        for handler in try_node.handlers
        if exception_type_names(handler)
        == ("InvalidOperation", "Overflow", "ValueError", "TypeError")
        and body_calls_name(handler, "NumericDomainError")
        and body_has_reason(handler, "INVALID_NUMERIC_INPUT")
    )
    invalid_handlers = tuple(
        handler
        for handler in ast.walk(production_exact_decimal)
        if isinstance(handler, ast.ExceptHandler)
        and body_has_reason(handler, "INVALID_NUMERIC_INPUT")
    )
    nonfinite_guards = tuple(
        node
        for node in production_exact_decimal.body
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.UnaryOp)
        and isinstance(node.test.op, ast.Not)
        and isinstance(node.test.operand, ast.Call)
        and isinstance(node.test.operand.func, ast.Attribute)
        and isinstance(node.test.operand.func.value, ast.Name)
        and node.test.operand.func.value.id == "result"
        and node.test.operand.func.attr == "is_finite"
        and body_has_reason(node, "NONFINITE_NUMERIC_INPUT")
    )
    if (
        len(contamination_guards) != 1
        or len(exact_admission_guards) != 1
        or len(production_create_decimal_calls) != 1
        or not production_decimal_preservation
        or len(production_conversion_handlers) != 1
        or len(invalid_handlers) != 1
        or len(nonfinite_guards) != 1
        or not {
            "FLOAT_DECIMAL_CONTAMINATION",
            "INVALID_NUMERIC_INPUT",
            "NONFINITE_NUMERIC_INPUT",
        }
        <= production_reason_families
        or not any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "is_finite"
            for node in ast.walk(production_exact_decimal)
        )
    ):
        raise ValueError("production exact_decimal input-boundary contract differs")

    production_decimal_adapter = function(economic_tree, "_decimal")
    adapter_calls = tuple(
        node
        for node in ast.walk(production_decimal_adapter)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "exact_decimal"
    )
    if len(adapter_calls) != 1:
        raise ValueError("economic_math._decimal no longer delegates to exact_decimal")

    independent_context = function(independent_tree, "_independent_decimal_context")
    independent_decimal = function(independent_tree, "_decimal")
    independent_precision = assigned_expression(
        independent_tree, "_INDEPENDENT_DECIMAL_PRECISION"
    )
    independent_rounding = assigned_expression(
        independent_tree, "_INDEPENDENT_DECIMAL_ROUNDING"
    )
    if (
        not isinstance(independent_precision, ast.Constant)
        or independent_precision.value != 34
        or not isinstance(independent_rounding, ast.Name)
        or independent_rounding.id != "ROUND_HALF_EVEN"
        or not context_call_has_contract(
            independent_context,
            "_INDEPENDENT_DECIMAL_PRECISION",
            "_INDEPENDENT_DECIMAL_ROUNDING",
        )
        or enabled_decimal_traps(independent_context) != required_traps
    ):
        raise ValueError("independent exact-Decimal context contract differs")

    independent_type_checks = {
        child.id
        for node in ast.walk(independent_decimal)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "isinstance"
        and len(node.args) >= 2
        for child in ast.walk(node.args[1])
        if isinstance(child, ast.Name)
    }
    independent_failure_families = {
        node.value
        for node in ast.walk(independent_decimal)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value
        in {
            "FLOAT_DECIMAL_CONTAMINATION",
            "INVALID_NUMERIC_INPUT",
            "NONFINITE_NUMERIC_INPUT",
        }
    }
    independent_create_decimal_calls = tuple(
        node
        for node in ast.walk(independent_decimal)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "create_decimal"
        and isinstance(node.func.value, ast.Call)
        and isinstance(node.func.value.func, ast.Name)
        and node.func.value.func.id == "_independent_decimal_context"
    )
    independent_conversion_handlers = tuple(
        handler
        for try_node in ast.walk(independent_decimal)
        if isinstance(try_node, ast.Try)
        and try_uses_context_create_decimal(
            try_node,
            "_independent_decimal_context",
        )
        for handler in try_node.handlers
        if exception_type_names(handler)
        == ("InvalidOperation", "Overflow", "ValueError", "TypeError")
        and body_calls_name(handler, "_IndependentArtifactRejection")
        and any(
            isinstance(child, ast.Constant)
            and child.value == "INVALID_NUMERIC_INPUT"
            for child in ast.walk(handler)
        )
    )
    decimal_str_calls = tuple(
        node
        for node in ast.walk(independent_decimal)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "Decimal"
        and node.args
        and isinstance(node.args[0], ast.Call)
        and isinstance(node.args[0].func, ast.Name)
        and node.args[0].func.id == "str"
    )
    decimal_object_preservation = any(
        isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Name)
        and node.value.id == "value"
        and any(
            isinstance(target, ast.Name) and target.id == "result"
            for target in node.targets
        )
        for node in ast.walk(independent_decimal)
    )
    if (
        not {"bool", "float", "Decimal", "str", "int"}
        <= independent_type_checks
        or len(independent_create_decimal_calls) != 1
        or len(independent_conversion_handlers) != 1
        or decimal_str_calls
        or not decimal_object_preservation
        or independent_failure_families
        != {
            "FLOAT_DECIMAL_CONTAMINATION",
            "INVALID_NUMERIC_INPUT",
            "NONFINITE_NUMERIC_INPUT",
        }
    ):
        raise ValueError("independent exact-Decimal input-boundary contract differs")

    tree = economic_tree
    artifact = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "FillProbabilityModelArtifactV1"
    )
    fields = tuple(
        node.target.id
        for node in artifact.body
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
    )
    if fields != (
        "artifact_id",
        "artifact_version",
        "feature_schema_ref",
        "calibration_receipt_ref",
        "scope_ref",
        "horizon_seconds",
        "probability",
        "feature_snapshot_ref",
        "feature_observed_at",
        "evaluated_at",
        "artifact_valid_until",
        "maximum_feature_age",
        "calibration_state",
    ):
        raise ValueError("MATH-37 production artifact field contract differs")
    artifact_post_init = next(
        node
        for node in artifact.body
        if isinstance(node, ast.FunctionDef) and node.name == "__post_init__"
    )
    if not any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_probability"
        and node.args
        and isinstance(node.args[0], ast.Attribute)
        and isinstance(node.args[0].value, ast.Name)
        and node.args[0].value.id == "self"
        and node.args[0].attr == "probability"
        for node in ast.walk(artifact_post_init)
    ):
        raise ValueError("MATH-37 probability no longer passes through _probability")
    fill_function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "fill_probability_v1"
    )
    source = ast.unparse(fill_function)
    for token in (
        "artifact is None",
        "feature_schema_ref",
        "scope_ref",
        "horizon_seconds",
        "artifact.probability",
    ):
        if token not in source:
            raise ValueError(f"MATH-37 production owner guard differs: {token}")

    distribution_artifact = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "FillQuantityDistributionArtifactV1"
    )
    distribution_fields = tuple(
        node.target.id
        for node in distribution_artifact.body
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
    )
    if distribution_fields != (
        "artifact_id",
        "artifact_version",
        "source_binding_ref",
        "scope_ref",
        "horizon_seconds",
        "evaluated_at",
        "artifact_valid_until",
        "order_quantity",
        "normalization_tolerance",
        "fill_quantity_distribution",
    ):
        raise ValueError("MATH-38 production artifact field contract differs")
    distribution_artifact_source = ast.unparse(distribution_artifact)
    for token in (
        "distribution horizon must be explicit and positive",
        "distribution artifact is stale or empty",
        "_nonnegative(self.order_quantity, 'order_quantity')",
        "_nonnegative(self.normalization_tolerance, 'normalization_tolerance')",
    ):
        if token not in distribution_artifact_source:
            raise ValueError(
                f"MATH-38 production artifact guard differs: {token}"
            )
    expected_fill_function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "expected_partial_fill_quantity_v1"
    )
    expected_fill_source = ast.unparse(expected_fill_function)
    for token in (
        "artifact is None",
        "FillQuantityDistributionArtifactV1",
        "artifact.normalization_tolerance",
        "localcontext(decimal_context_v1())",
        "probability_sum",
        "_nonnegative(item[0]",
        "_probability(item[1]",
        "context.add(probability_sum, probability)",
        "context.multiply(quantity, probability)",
        "abs(probability_sum - Decimal(1)) > tolerance",
        "context.divide(expected, probability_sum)",
        "quantity > maximum",
        "distribution rows must be (quantity, probability)",
        "fill probabilities exceed the explicitly declared normalization tolerance",
        "expected fill is outside order support",
    ):
        if token not in expected_fill_source:
            raise ValueError(f"MATH-38 production owner guard differs: {token}")
    expected_fill_calls = tuple(
        node
        for node in ast.walk(expected_fill_function)
        if isinstance(node, ast.Call)
    )
    if not any(
        isinstance(call.func, ast.Attribute)
        and call.func.attr == "divide"
        and len(call.args) == 2
        and isinstance(call.args[1], ast.Name)
        and call.args[1].id == "probability_sum"
        for call in expected_fill_calls
    ):
        raise ValueError("MATH-38 production normalization division differs")
    typed_rejections = {
        call.func.id
        for call in expected_fill_calls
        if isinstance(call.func, ast.Name)
        and call.func.id in {"ContractValidationError", "NumericDomainError"}
    }
    if typed_rejections != {"ContractValidationError", "NumericDomainError"}:
        raise ValueError("MATH-38 production typed rejection contract differs")

    independent_probability_artifact = next(
        node
        for node in independent_tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "_IndependentFillProbabilityArtifactV1"
    )
    independent_distribution_artifact = next(
        node
        for node in independent_tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "_IndependentFillDistributionArtifactV1"
    )
    independent_expected_fill = function(
        independent_tree, "_independent_expected_fill_computation"
    )
    independent_boundary_source = "\n".join(
        (
            ast.unparse(independent_probability_artifact),
            ast.unparse(independent_distribution_artifact),
            ast.unparse(independent_expected_fill),
        )
    )
    for token in (
        "_decimal(self.probability, 'probability')",
        "_decimal(self.order_quantity, 'order_quantity')",
        "_decimal(self.normalization_tolerance, 'normalization_tolerance')",
        "_decimal(item[0], f'distribution[{index}].quantity')",
        "_decimal(item[1], f'distribution[{index}].probability')",
        "localcontext(_independent_decimal_context())",
    ):
        if token not in independent_boundary_source:
            raise ValueError(
                f"independent MATH-37/MATH-38 Decimal boundary differs: {token}"
            )


def _build_execution_receipt_rows(
    oracles: tuple[dict[str, object], ...],
    vectors: tuple[dict[str, object], ...],
) -> tuple[IndependentMathRowEvidenceV1, ...]:
    oracle_by_id = {str(row["math_spec_ref"]): row for row in oracles}
    vector_by_id = {str(row["math_spec_ref"]): row for row in vectors}
    decimal_boundary = _independent_decimal_boundary_evidence()

    oracle37 = oracle_by_id["MATH-37"]
    vector37 = vector_by_id["MATH-37"]
    horizons = vector37["inputs"]["same_order_context_horizons_seconds"]  # type: ignore[index]
    if horizons != [1, 5, 30]:
        raise ValueError("MATH-37 tracked horizon roster differs")
    artifacts = tuple(
        _fill_probability_fixture(horizon, probability)
        for horizon, probability in zip(horizons, ("0.1", "0.4", "0.8"), strict=True)
    )
    probabilities = tuple(
        _independent_fill_probability(
            artifact,
            feature_schema_ref="GOLDEN::FEATURES",
            scope_ref="GOLDEN::SCOPE",
            horizon_seconds=horizon,
        )
        for artifact, horizon in zip(artifacts, horizons, strict=True)
    )
    high_precision_text = "0.12345678901234567890123456789012345"
    high_precision_string_probability = _independent_fill_probability(
        _fill_probability_fixture(5, high_precision_text),
        feature_schema_ref="GOLDEN::FEATURES",
        scope_ref="GOLDEN::SCOPE",
        horizon_seconds=5,
    )
    high_precision_decimal_input = Decimal(high_precision_text)
    high_precision_decimal_artifact = _fill_probability_fixture(
        5, high_precision_decimal_input
    )
    high_precision_decimal_probability = _independent_fill_probability(
        high_precision_decimal_artifact,
        feature_schema_ref="GOLDEN::FEATURES",
        scope_ref="GOLDEN::SCOPE",
        horizon_seconds=5,
    )
    if (
        high_precision_string_probability
        != Decimal("0.1234567890123456789012345678901234")
        or high_precision_decimal_probability != high_precision_decimal_input
        or high_precision_decimal_artifact.probability
        is not high_precision_decimal_input
    ):
        raise ValueError("MATH-37 exact-Decimal input-boundary execution differs")
    actual37 = {
        "calibration_receipt_required": all(
            bool(artifact.calibration_receipt_ref) for artifact in artifacts
        ),
        "probabilities_bounded_0_1": all(0 <= value <= 1 for value in probabilities),
        "probability_non_decreasing_by_horizon": probabilities
        == tuple(sorted(probabilities)),
    }
    expected37 = vector37["expected"]
    if actual37 != expected37:
        raise ValueError("MATH-37 independent artifact result differs")
    missing_rejection = _capture_rejection(
        lambda: _independent_fill_probability(
            None,
            feature_schema_ref="GOLDEN::FEATURES",
            scope_ref="GOLDEN::SCOPE",
            horizon_seconds=5,
        ),
        "MODEL_ARTIFACT_REQUIRED",
        "no default fill-probability model exists",
    )
    negative37 = {
        "missing_artifact": missing_rejection,
        "stale_artifact": _capture_rejection(
            lambda: _fill_probability_fixture(
                5,
                "0.4",
                evaluated_at=datetime(2026, 1, 1, 0, 2, tzinfo=UTC),
                artifact_valid_until=datetime(2026, 1, 1, 0, 1, tzinfo=UTC),
            ),
            "MODEL_ARTIFACT_REQUIRED",
            "model calibration, validity, or feature freshness gate failed",
        ),
        "uncalibrated_artifact": _capture_rejection(
            lambda: _fill_probability_fixture(5, "0.4", calibration_state="PENDING"),
            "MODEL_ARTIFACT_REQUIRED",
            "model calibration, validity, or feature freshness gate failed",
        ),
        "nonfinite_probability": _capture_rejection(
            lambda: _fill_probability_fixture(5, "NaN"),
            "NONFINITE_NUMERIC_INPUT",
            "probability must be finite",
        ),
        "invalid_numeric_probability": _capture_rejection(
            lambda: _fill_probability_fixture(5, "not-a-number"),
            "INVALID_NUMERIC_INPUT",
            "probability is not a valid Decimal",
        ),
        "float_contamination": _capture_rejection(
            lambda: _fill_probability_fixture(5, 0.4),
            "FLOAT_DECIMAL_CONTAMINATION",
            "probability must be Decimal, canonical string, or integer",
        ),
    }
    binding37 = {
        name: _capture_rejection(
            lambda artifact=artifact, schema=schema, scope=scope, horizon=horizon: _independent_fill_probability(
                artifact,
                feature_schema_ref=schema,
                scope_ref=scope,
                horizon_seconds=horizon,
            ),
            "MODEL_ARTIFACT_REQUIRED",
            "model artifact is outside declared schema, scope, or horizon",
        )
        for name, artifact, schema, scope, horizon in (
            (
                "wrong_schema",
                artifacts[1],
                "GOLDEN::FEATURES::OTHER",
                "GOLDEN::SCOPE",
                5,
            ),
            (
                "wrong_scope",
                artifacts[1],
                "GOLDEN::FEATURES",
                "GOLDEN::SCOPE::OTHER",
                5,
            ),
            (
                "wrong_horizon",
                artifacts[1],
                "GOLDEN::FEATURES",
                "GOLDEN::SCOPE",
                30,
            ),
        )
    }
    boundary_artifact = _fill_probability_fixture(
        5,
        "0",
        evaluated_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=5),
    )
    upper_boundary = _fill_probability_fixture(5, "1")
    boundary37 = {
        "probability_zero": str(
            _independent_fill_probability(
                boundary_artifact,
                feature_schema_ref="GOLDEN::FEATURES",
                scope_ref="GOLDEN::SCOPE",
                horizon_seconds=5,
            )
        ),
        "probability_one": str(
            _independent_fill_probability(
                upper_boundary,
                feature_schema_ref="GOLDEN::FEATURES",
                scope_ref="GOLDEN::SCOPE",
                horizon_seconds=5,
            )
        ),
        "maximum_feature_age_inclusive": True,
    }
    precision37 = {
        "exact_maximum_age_probability": boundary37["probability_zero"],
        "over_maximum_age_rejection": _capture_rejection(
            lambda: _fill_probability_fixture(
                5,
                "0.4",
                evaluated_at=datetime(2026, 1, 1, tzinfo=UTC)
                + timedelta(seconds=5, microseconds=1),
            ),
            "MODEL_ARTIFACT_REQUIRED",
            "model calibration, validity, or feature freshness gate failed",
        ),
        "exact_decimal_input_boundary": {
            "shared_owner_execution": decimal_boundary,
            "high_precision_string_input": high_precision_text,
            "high_precision_string_observed": high_precision_string_probability,
            "high_precision_decimal_input": high_precision_decimal_input,
            "high_precision_decimal_observed": high_precision_decimal_probability,
            "decimal_object_preserved": (
                high_precision_decimal_artifact.probability
                is high_precision_decimal_input
            ),
            "production_owner_contract_guard": "STATIC_AST_EXECUTED",
        },
    }
    mutated_probability = _independent_fill_probability(
        replace(artifacts[1], probability=Decimal("0.5")),
        feature_schema_ref="GOLDEN::FEATURES",
        scope_ref="GOLDEN::SCOPE",
        horizon_seconds=5,
    )
    if mutated_probability == probabilities[1]:
        raise ValueError("MATH-37 probability mutation was not observed")

    oracle38 = oracle_by_id["MATH-38"]
    vector38 = vector_by_id["MATH-38"]
    distribution_rows = vector38["inputs"]["fill_quantity_distribution"]  # type: ignore[index]
    distribution = tuple(
        (row["quantity"], row["probability"]) for row in distribution_rows
    )
    artifact38 = _distribution_fixture(distribution)
    computation38 = _independent_expected_fill_computation(artifact38)
    expected_fill = computation38.normalized_expected_fill
    actual38 = {
        "expected_fill_quantity": expected_fill,
        "probability_sum": computation38.probability_sum,
        "weighted_sum": computation38.weighted_sum,
        "normalized_expected_fill": computation38.normalized_expected_fill,
    }
    expected38 = vector38["expected"]
    if expected_fill != _decimal(  # type: ignore[index]
        expected38["expected_fill_quantity"], "tracked_expected_fill_quantity"
    ):
        raise ValueError("MATH-38 independent expectation differs")
    mutated_distribution = _distribution_fixture(
        (("0", ".3"), ("50", ".3"), ("100", ".4"))
    )
    mutated_fill = _independent_expected_fill(mutated_distribution)
    if mutated_fill != Decimal("55") or mutated_fill == expected_fill:
        raise ValueError("MATH-38 distribution mutation was not observed")
    boundary_fill = _independent_expected_fill(_distribution_fixture((("0", "1"),)))
    negative38 = {
        "missing": _capture_rejection(
            lambda: _independent_expected_fill(None),
            "MODEL_ARTIFACT_REQUIRED",
            "a versioned fill distribution is required",
        ),
        "empty": _capture_rejection(
            lambda: _distribution_fixture(()),
            "MODEL_ARTIFACT_REQUIRED",
            "distribution artifact is stale or empty",
        ),
        "stale": _capture_rejection(
            lambda: _distribution_fixture(
                distribution,
                artifact_valid_until=datetime(2026, 1, 1, tzinfo=UTC),
            ),
            "MODEL_ARTIFACT_REQUIRED",
            "distribution artifact is stale or empty",
        ),
        "malformed": _capture_rejection(
            lambda: _independent_expected_fill(
                _distribution_fixture((("0", ".2", "EXTRA"),))  # type: ignore[arg-type]
            ),
            "INVALID_CONTRACT",
            "distribution rows must be (quantity, probability)",
        ),
        "nonnormalized": _capture_rejection(
            lambda: _independent_expected_fill(
                _distribution_fixture((("0", ".2"), ("100", ".7")))
            ),
            "OUT_OF_DOMAIN",
            "fill probabilities exceed",
        ),
        "over_quantity": _capture_rejection(
            lambda: _independent_expected_fill(
                _distribution_fixture((("0", ".2"), ("101", ".8")))
            ),
            "OUT_OF_DOMAIN",
            "fill support exceeds order quantity",
        ),
        "decimal_input_boundary": {
            "float_order_quantity": _capture_rejection(
                lambda: _distribution_fixture(
                    distribution, order_quantity=100.0
                ),
                "FLOAT_DECIMAL_CONTAMINATION",
                "order_quantity must be Decimal, canonical string, or integer",
            ),
            "float_normalization_tolerance": _capture_rejection(
                lambda: _distribution_fixture(
                    distribution, normalization_tolerance=0.0
                ),
                "FLOAT_DECIMAL_CONTAMINATION",
                "normalization_tolerance must be Decimal, canonical string, or integer",
            ),
            "float_distribution_quantity": _capture_rejection(
                lambda: _independent_expected_fill(
                    _distribution_fixture(((0.0, "0.5"), ("100", "0.5")))
                ),
                "FLOAT_DECIMAL_CONTAMINATION",
                "distribution[0].quantity must be Decimal, canonical string, or integer",
            ),
            "float_distribution_probability": _capture_rejection(
                lambda: _independent_expected_fill(
                    _distribution_fixture((("0", 0.5), ("100", "0.5")))
                ),
                "FLOAT_DECIMAL_CONTAMINATION",
                "distribution[0].probability must be Decimal, canonical string, or integer",
            ),
            "invalid_numeric_text": _capture_rejection(
                lambda: _independent_expected_fill(
                    _distribution_fixture(
                        (("not-a-number", "0.5"), ("100", "0.5"))
                    )
                ),
                "INVALID_NUMERIC_INPUT",
                "distribution[0].quantity is not a valid Decimal",
            ),
            "nonfinite_numeric_text": _capture_rejection(
                lambda: _independent_expected_fill(
                    _distribution_fixture((("0", "NaN"), ("100", "0.5")))
                ),
                "NONFINITE_NUMERIC_INPUT",
                "distribution[0].probability must be finite",
            ),
            "boolean_input": _capture_rejection(
                lambda: _distribution_fixture(distribution, order_quantity=True),
                "FLOAT_DECIMAL_CONTAMINATION",
                "order_quantity must be Decimal, canonical string, or integer",
            ),
        },
    }
    domain38 = _capture_rejection(
        lambda: _independent_expected_fill(
            _distribution_fixture((("-1", ".2"), ("100", ".8")))
        ),
        "OUT_OF_DOMAIN",
        "distribution quantity/probability is invalid",
    )
    within_tolerance = _independent_expected_fill_computation(
        _distribution_fixture(
            (("0", ".2"), ("50", ".3"), ("100", ".5000000000005")),
            normalization_tolerance="0.000000000001",
        )
    )
    if within_tolerance != _IndependentExpectedFillComputationV1(
        probability_sum=Decimal("1.0000000000005"),
        weighted_sum=Decimal("65.0000000000500"),
        normalized_expected_fill=Decimal(
            "65.00000000001749999999999125000000"
        ),
    ):
        raise ValueError("MATH-38 within-tolerance normalization differs")
    exact_tolerance = _independent_expected_fill_computation(
        _distribution_fixture(
            (("0", ".2"), ("50", ".3"), ("100", ".500000000001")),
            normalization_tolerance="0.000000000001",
        )
    )
    if exact_tolerance != _IndependentExpectedFillComputationV1(
        probability_sum=Decimal("1.000000000001"),
        weighted_sum=Decimal("65.000000000100"),
        normalized_expected_fill=Decimal(
            "65.00000000003499999999996500000000"
        ),
    ):
        raise ValueError("MATH-38 exact-tolerance normalization differs")
    outside_tolerance = _capture_rejection(
        lambda: _independent_expected_fill(
            _distribution_fixture(
                (("0", ".2"), ("50", ".3"), ("100", ".500000000002")),
                normalization_tolerance="0.000000000001",
            )
        ),
        "OUT_OF_DOMAIN",
        "fill probabilities exceed",
    )
    high_precision_rounding = _independent_expected_fill_computation(
        _distribution_fixture(
            (
                ("76.619839145498174104090161033962172", "0.5"),
                ("0", "0.5"),
            ),
            normalization_tolerance="0",
        )
    )
    high_precision_expected = Decimal("38.30991957274908705204508051698108")
    high_precision_false_result = Decimal("38.30991957274908705204508051698109")
    if (
        high_precision_rounding.probability_sum != Decimal("1.0")
        or high_precision_rounding.normalized_expected_fill
        != high_precision_expected
        or high_precision_rounding.normalized_expected_fill
        == high_precision_false_result
    ):
        raise ValueError("MATH-38 exact-Decimal input-time rounding differs")
    negative38.update(
        {
            "zero_probability_sum": _capture_rejection(
                lambda: _independent_expected_fill(
                    _distribution_fixture((("0", "0"), ("100", "0")))
                ),
                "OUT_OF_DOMAIN",
                "fill probabilities exceed",
            ),
            "probability_above_one": _capture_rejection(
                lambda: _independent_expected_fill(
                    _distribution_fixture((("0", "0"), ("100", "1.0000000000001")))
                ),
                "OUT_OF_DOMAIN",
                "distribution quantity/probability is invalid",
            ),
        }
    )
    binding38 = {
        "missing_source": _capture_rejection(
            lambda: _distribution_fixture(distribution, source_binding_ref=""),
            "MODEL_ARTIFACT_REQUIRED",
            "source_binding_ref is required",
        ),
        "invalid_horizon": _capture_rejection(
            lambda: _distribution_fixture(distribution, horizon_seconds=0),
            "MODEL_ARTIFACT_REQUIRED",
            "distribution horizon must be explicit and positive",
        ),
        "order_quantity_custody": negative38["over_quantity"],
    }

    shared = {
        "domain_owner": (
            "tools/independent_validate_qku_computation_control_plane_execution.py"
        ),
        "evidence_tier": EVIDENCE_TIER,
        "independence_class": INDEPENDENT_REFERENCE_NO_PRODUCTION_RUNTIME_IMPORT,
        "production_system_under_test_invocation_count": 0,
        "production_expected_value_import_count": 0,
        "production_oracle_call_count": 0,
        "external_effect_count": 0,
        "terminal_state": TERMINAL_STATE,
    }
    return (
        IndependentMathRowEvidenceV1(
            math_id="MATH-37",
            oracle_id=str(oracle37["oracle_id"]),
            golden_vector_id=str(vector37["vector_id"]),
            comparison_policy=str(vector37["comparison_policy"]),
            observed_result=observed_result(
                independent_observation=actual37,
                independent_expected_result=expected37,  # type: ignore[arg-type]
                system_under_test_observation=NO_PRODUCTION_SYSTEM_UNDER_TEST,
                comparison_passed=True,
            ),
            boundary_or_invariant_observation=evidence_observation(
                "FILL_PROBABILITY_ENDPOINT_AND_FEATURE_AGE_BOUNDARIES",
                "BOUNDARY_PASS",
                boundary37,
            ),
            negative_or_abstention_observation=evidence_observation(
                "FILL_PROBABILITY_ARTIFACT_REJECTION_AND_ABSTENTION_MATRIX",
                "TYPED_REJECTION",
                negative37,
            ),
            formula_or_procedure_mutation_observation=evidence_observation(
                "CALIBRATED_PROBABILITY_OUTPUT_MUTATION",
                "OBSERVED_OUTPUT_CHANGE",
                {
                    "input_path": ["probability"],
                    "baseline_value": str(probabilities[1]),
                    "replacement_value": "0.5",
                    "baseline_result": str(probabilities[1]),
                    "mutated_result": str(mutated_probability),
                },
            ),
            domain_guard_observation=evidence_observation(
                "POSITIVE_INTEGER_HORIZON_GUARD",
                "TYPED_REJECTION",
                _capture_rejection(
                    lambda: _fill_probability_fixture(0, "0.4"),
                    "OUT_OF_DOMAIN",
                    "horizon_seconds must be positive",
                ),
            ),
            precision_or_tolerance_observation=evidence_observation(
                "MAXIMUM_FEATURE_AGE_INCLUSIVE_BOUNDARY",
                "BOUNDARY_PASS_AND_TYPED_REJECTION",
                precision37,
            ),
            source_unit_or_binding_observation=evidence_observation(
                "FEATURE_SCHEMA_SCOPE_AND_HORIZON_BINDING_MUTATIONS",
                "TYPED_REJECTION",
                binding37,
            ),
            **shared,
        ),
        IndependentMathRowEvidenceV1(
            math_id="MATH-38",
            oracle_id=str(oracle38["oracle_id"]),
            golden_vector_id=str(vector38["vector_id"]),
            comparison_policy=str(vector38["comparison_policy"]),
            observed_result=observed_result(
                independent_observation=actual38,
                independent_expected_result=expected38,  # type: ignore[arg-type]
                system_under_test_observation=NO_PRODUCTION_SYSTEM_UNDER_TEST,
                comparison_passed=True,
            ),
            boundary_or_invariant_observation=evidence_observation(
                "ZERO_FILL_EXACT_NORMALIZATION_BOUNDARY",
                "BOUNDARY_PASS",
                {"distribution": [["0", "1"]], "observed_result": boundary_fill},
            ),
            negative_or_abstention_observation=evidence_observation(
                "FILL_DISTRIBUTION_REJECTION_MATRIX",
                "TYPED_REJECTION",
                negative38,
            ),
            formula_or_procedure_mutation_observation=evidence_observation(
                "FILL_DISTRIBUTION_PROBABILITY_MUTATION",
                "OBSERVED_OUTPUT_CHANGE",
                {
                    "baseline_distribution": distribution,
                    "mutated_distribution": mutated_distribution.fill_quantity_distribution,
                    "baseline_result": expected_fill,
                    "mutated_result": mutated_fill,
                },
            ),
            domain_guard_observation=evidence_observation(
                "NONNEGATIVE_FILL_QUANTITY_GUARD",
                "TYPED_REJECTION",
                domain38,
            ),
            precision_or_tolerance_observation=evidence_observation(
                "EXPLICIT_NORMALIZATION_TOLERANCE_BOUNDARY",
                "BOUNDARY_PASS_AND_TYPED_REJECTION",
                {
                    "normalization_tolerance": "0.000000000001",
                    "within_tolerance": {
                        "probability_sum": within_tolerance.probability_sum,
                        "weighted_sum": within_tolerance.weighted_sum,
                        "normalized_expected_fill": (
                            within_tolerance.normalized_expected_fill
                        ),
                        "accepted": True,
                    },
                    "exact_tolerance": {
                        "probability_sum": exact_tolerance.probability_sum,
                        "weighted_sum": exact_tolerance.weighted_sum,
                        "normalized_expected_fill": (
                            exact_tolerance.normalized_expected_fill
                        ),
                        "accepted": True,
                    },
                    "outside_tolerance_rejection": outside_tolerance,
                    "exact_decimal_input_boundary": {
                        "shared_owner_execution": decimal_boundary,
                        "high_precision_distribution": [
                            ["76.619839145498174104090161033962172", "0.5"],
                            ["0", "0.5"],
                        ],
                        "probability_sum": high_precision_rounding.probability_sum,
                        "weighted_sum": high_precision_rounding.weighted_sum,
                        "normalized_expected_fill": (
                            high_precision_rounding.normalized_expected_fill
                        ),
                        "prior_false_result_rejected": (
                            high_precision_rounding.normalized_expected_fill
                            != high_precision_false_result
                        ),
                        "production_owner_contract_guard": "STATIC_AST_EXECUTED",
                    },
                },
            ),
            source_unit_or_binding_observation=evidence_observation(
                "SOURCE_HORIZON_AND_ORDER_QUANTITY_CUSTODY_MUTATIONS",
                "TYPED_REJECTION",
                binding38,
            ),
            **shared,
        ),
    )


def _tree(name: str) -> ast.Module:
    path = PACKAGE / name
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _class_methods(tree: ast.Module, class_name: str) -> tuple[str, ...]:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return tuple(item.name for item in node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and not item.name.startswith("_"))
    raise ValueError(f"missing class {class_name}")


def _assigned_tuple(tree: ast.Module, name: str) -> tuple[object, ...]:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
            value = ast.literal_eval(node.value)
            if isinstance(value, tuple):
                return value
    raise ValueError(f"missing tuple {name}")


def _class_method_node(
    tree: ast.Module, class_name: str, method_name: str
) -> ast.FunctionDef:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == method_name:
                    return item
    raise ValueError(f"missing {class_name}.{method_name}")


def _assigned_value(function: ast.FunctionDef, name: str) -> ast.expr:
    for node in ast.walk(function):
        if (
            isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == name
                for target in node.targets
            )
        ):
            return node.value
    raise ValueError(f"missing assignment {name}")


def _attributes(node: ast.AST) -> set[str]:
    return {
        child.attr for child in ast.walk(node)
        if isinstance(child, ast.Attribute)
    }


def _call_order(tree: ast.Module) -> tuple[str, ...]:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "execute":
            calls: list[tuple[int, int, str]] = []
            for child in ast.walk(node):
                if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute) and isinstance(child.func.value, ast.Attribute) and isinstance(child.func.value.value, ast.Name) and child.func.value.value.id == "self" and child.func.value.attr == "_adapter":
                    calls.append((child.lineno, child.col_offset, child.func.attr))
            return tuple(name for _, _, name in sorted(calls))
    raise ValueError("unit-of-work execute method missing")



def _f14_execution_contract_failures_v1(repo_root):
    from tools.validate_no_runtime_artifacts import f14_native_admission_v1
    failures = []
    native_path = 'src/qtt/stage1_prediction_markets/private_state_receipts/request.py'
    native_tree = ast.parse((repo_root / native_path).read_text(encoding='utf-8'))
    positions, errors = f14_native_admission_v1(native_path, native_tree)
    failures.extend(errors)
    if len(positions) != 4:
        failures.append('F14 native import/construction roster is not exactly four positions')
    owner = repo_root / 'src/qtt/stage1_prediction_markets/qku_computation_control_plane'
    trees = {name: ast.parse((owner / name).read_text(encoding='utf-8'))
             for name in ('receipts.py', 'persistence.py', 'sqlite_reference.py')}
    failures.extend(_f14_receipt_spine_failures_v1(trees["receipts.py"], trees["sqlite_reference.py"], trees["persistence.py"]))
    for name, cls in (('persistence.py', 'PersistenceAdapterV1'), ('persistence.py', 'InMemoryPersistenceAdapterV1'),
            ('sqlite_reference.py', 'SQLiteReferenceAdapterV1')):
        tree = trees[name]
        methods = set(_class_methods(tree, cls))
        inherited_denials = {'load_committed_source_action_v1', 'load_committed_source_action_head_v1',
            'load_source_action_for_update_v1', 'load_source_action_head_for_update_v1',
            'load_committed_public_capture_v1', 'load_committed_public_publication_v1'}
        required = _F14_EXPECTED_METHODS if cls == 'PersistenceAdapterV1' else _F14_EXPECTED_METHODS - inherited_denials
        if (cls == 'PersistenceAdapterV1' and methods != required) or not required <= methods:
            failures.append('F14 committed reader/interface roster changed: ' + cls)
    handoff = ast.parse((repo_root / 'src/qtt/stage1_prediction_markets/private_state_receipts/handoff.py').read_text(encoding='utf-8'))
    function = next(n for n in handoff.body if isinstance(n, ast.FunctionDef) and n.name == 'run_retail_private_observation_once_v1')
    calls = {ast.unparse(n.func) for n in ast.walk(function) if isinstance(n, ast.Call)}
    required = {'ingress.read_rest_once', 'ingress.read_private_message_once',
        'adapter.load_committed_private_evidence_snapshot_v1', '_f14_execute_phase_v1',
        '_native_retail_private_evidence_join_v1', 'publisher.publish_private_reference_v1',
        'publisher.resolve_committed_private_observation_v1', 'source_registry.fenced'}
    if not required <= calls:
        failures.append('F14 native/grouped consumer composition is incomplete')
    text = (repo_root / '.github/workflows/qtt_validation.yml').read_text(encoding='utf-8')
    line = '          ' + _F14_EXPECTED_NATIVE_INSTALL + '\n'
    if text.count(line) != 1 or 'run: &install_pytest |\n          python -m pip install pytest==9.1.1\n' + line not in text:
        failures.append('F14 native install is not the single exact line under the inherited anchor')
    return failures

_F14_EXPECTED_DISCRIMINATORS = frozenset(('DURABLE_COMPUTATION_RECEIPT', 'ECONOMIC_EVENT', 'JOURNAL_TRANSACTION', 'JOURNAL_POSTING', 'STATE_TRANSITION', 'IDEMPOTENCY_CLAIM', 'OUTBOX_INTENT', 'REVERSAL', 'RECONCILIATION_BREAK', 'ORDER_INTENT', 'EXECUTION_CUSTODY', 'MODE_SNAPSHOT_CONTROL', 'ST12F_EVIDENCE_CONTROL', 'PIT_COMMIT_INTENT', 'PIT_COMMIT_COMPLETION', 'PIT_AVAILABILITY', 'PIT_CANONICAL_EVENT', 'PIT_CAPTURE_AND_GAP', 'PIT_CHECKPOINT', 'PRIVATE_OBSERVATION_CLOCK', 'PRIVATE_EVIDENCE_WITNESS', 'SOURCE_USE_CONTROL', 'SOURCE_USE_ATTRIBUTED_ACTION'))
_F14_EXPECTED_METHODS = frozenset(('availability', 'begin_transaction', 'insert_receipt_record', 'insert_value_lineage_edge', 'insert_economic_event', 'insert_journal_transaction', 'insert_journal_posting', 'insert_state_transition', 'acquire_idempotency_claim', 'bind_idempotency_result', 'insert_outbox_intent', 'insert_reversal_link', 'load_committed_reversal_history', 'insert_reconciliation_break', 'get_record', 'load_committed_private_clock_receipt_v1', 'get_idempotency_result', 'reconstruct_as_of', 'load_committed_private_evidence_witness_v1', 'load_committed_private_evidence_snapshot_v1', 'load_committed_source_use_record_v1', 'load_committed_source_use_head_v1', 'load_source_use_head_for_update_v1', 'load_source_use_record_for_update_v1', 'load_committed_source_action_v1', 'load_committed_source_action_head_v1', 'load_source_action_for_update_v1', 'load_source_action_head_for_update_v1'))
_F14_EXPECTED_NATIVE_INSTALL = 'python -m pip install --only-binary=:all: --no-deps --index-url https://pypi.org/simple websockets==17.0.1 cryptography==50.0.1 cffi==2.1.1 pycparser==3.0 fido2==2.2.1'

# LP02 adds only these exact public-purpose records/read interfaces. The
# inherited private roster and each reference adapter's default denial remain.
_F14_EXPECTED_DISCRIMINATORS = _F14_EXPECTED_DISCRIMINATORS | frozenset((
    'PUBLIC_SOURCE_USE_CONTROL', 'PUBLIC_NATIVE_CAPTURE', 'PUBLIC_NATIVE_PUBLICATION'))
_F14_EXPECTED_METHODS = _F14_EXPECTED_METHODS | frozenset((
    'load_committed_public_capture_v1', 'load_committed_public_publication_v1'))


# LP03 adds one typed discriminator to the existing storage owner.
_F14_EXPECTED_DISCRIMINATORS = _F14_EXPECTED_DISCRIMINATORS | {"LP03_EVIDENCE_CONTROL_V1"}

_F14_EVENT_SPINE_AST_V1 = (
    ('bb09db153b9c75ec4ca27ba23fb5d6ccdac4815c7f1d5c1766d5b34065be6598',
     '17feec6957ff11121b9f635ebc984ab9254e3eecb946cbf832e5034229a84d41'),
    ('869cc450318c1971629f9902d44f51f8f6cbcfe71c8d4451a21444bb78f5a2db',
     'cc91e0426c21351a6f30290c501d90362122a82607528c1ef756aeeb970dcde9'),
)

_LP08_F14_PRIVATE_SQLITE_METHODS_V1 = (
    ("SQLiteReferenceAdapterV1", "insert_receipt_record", "3716a73d2a5fcf7f7cceaca2f7d85817302d3da42cdcba24838a9223a88f2885"),
    ("SQLiteReferenceAdapterV1", "get_record", "6677df08fb0da2df0ac883dbdbd3618a0b51a3d8e13e542e7de0a9427fa9e2b6"),
    ("SQLiteReferenceAdapterV1", "reconstruct_as_of", "f07370329244865c07f94bc444f2515e9cc531732eaaee0969728c891ad9fde1"),
    ("SQLiteReferenceAdapterV1", "_lp08_read_row_v1", "1a00d7000f7daf53aa08b731158f06db9da255e7f48178d2f4e8cf1cd9e2a879"),
)

_LP08_F14_PRIVATE_MEMORY_METHODS_V1 = (
    ("InMemoryPersistenceAdapterV1", "insert_receipt_record", "aa70af5dccf40c8eb0a64b8fe2a5a17b16cd6ccddf35756b3605acd9e37a25ca"),
    ("InMemoryPersistenceAdapterV1", "get_record", "08c4780be9a3156433a7d5b5e99af5f70ba90a627dbd94892afc01ba1309e395"),
    ("InMemoryPersistenceAdapterV1", "reconstruct_as_of", "e15eca2b257c20fe39a8760a4130b9e42831e8ce32e58b3d388ecb5c8022073c"),
    ("LP08ResearchStoreV1", "_verify_spine_v1", "ee02c9dd979b86e29873e56c0f61215cfdccb16261a8e63df510e81060f7facd"),
    ("LP08ResearchStoreV1", "_read_v1", "be418237e0d61f42c21c7c6fced5143f6e1faae4ae6342cad8682051364d4dbd"),
)


def _exact_f14_node_v1(nodes, expected):
    return len(nodes) == 1 and hashlib.sha256(
        ast.dump(nodes[0], include_attributes=False).encode("utf-8")
    ).hexdigest() == expected


def _f14_receipt_spine_failures_v1(receipt_tree, sqlite_tree, persistence_tree):
    """Admit the protected spine or its exact LP08 purpose-only extension."""
    failures = []
    topology = _reference_sqlite_topology_v1(sqlite_tree)
    if topology is None or _exact_sqlite_method_v1(sqlite_tree, *topology[0]) is None:
        return ("F14 receipt spine has no exact recognized SQLite layout",)
    lp08 = topology == _LP08_SQLITE_TOPOLOGY_V1
    enum_hash, payload_hash = _F14_EVENT_SPINE_AST_V1[int(lp08)]
    discriminators = [node for node in receipt_tree.body if isinstance(node, ast.ClassDef)
                      and node.name == "EconomicRecordTypeV1"]
    count = len(_F14_EXPECTED_DISCRIMINATORS) + int(lp08)
    if (not _exact_f14_node_v1(discriminators, enum_hash)
            or sum(isinstance(node, ast.Assign) for node in discriminators[0].body) != count):
        failures.append("exact attributed-action/source-use discriminator roster changed")
    bindings = [node for node in receipt_tree.body if isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name) and node.target.id == "ECONOMIC_RECORD_PAYLOAD_CLASS"]
    if not _exact_f14_node_v1(bindings, payload_hash):
        failures.append("F14 exact typed receipt payload roster changed")
    interface = [node for node in persistence_tree.body if isinstance(node, ast.ClassDef)
                 and node.name == "PersistenceAdapterV1"]
    if (not _exact_f14_node_v1(interface, "a96e381efaec86e5bc81323234a2bd2f0c370bebe9be2ecc8a1d5b0c88d648ad")
            or sum(isinstance(node, ast.FunctionDef) for node in interface[0].body) != 30):
        failures.append("F14 protected 30-method persistence interface changed")
    wrappers = [node for node in receipt_tree.body if isinstance(node, ast.ClassDef)
                and node.name == "LP08ResearchControlReceiptRecordV1"]
    reserved = [node for node in persistence_tree.body if isinstance(node, ast.FunctionDef)
                and node.name == "_lp08_record_reserved_v1"]
    if not lp08:
        if wrappers or reserved:
            failures.append("F14 predecessor SQLite layout mixed with LP08 storage")
        return tuple(failures)
    if not _exact_f14_node_v1(wrappers, "8f3713dd07de2d9de5970e8b60713db35fa1e255ad336265cd9040f130bb4252"):
        failures.append("LP08 exact signed receipt wrapper changed")
    if not _exact_f14_node_v1(reserved, "651126a640d22586ae2c5b12207ed981140c6ca2ae5510adaa90892655420c8b"):
        failures.append("LP08 exact private namespace reservation changed")
    for tree, rows in ((sqlite_tree, _LP08_F14_PRIVATE_SQLITE_METHODS_V1),
                       (persistence_tree, _LP08_F14_PRIVATE_MEMORY_METHODS_V1)):
        for owner, method, expected in rows:
            if _exact_sqlite_method_v1(tree, owner, method, expected) is None:
                failures.append("LP08 exact private receipt access or denial changed: " + owner + "." + method)
    return tuple(failures)


_REFERENCE_INSERT_PREFIXES = {
    "SQLiteReferenceAdapterV1": """
_evidence_deny_legacy_store_access_v1(self)
if record.record_type is EconomicRecordTypeV1.LP03_EVIDENCE_CONTROL_V1:
    raise PersistenceContractError(ReasonCode.PERSISTENCE_UNAVAILABLE,
                                   "LP03_CONTROL_REQUIRES_ORIGINAL_ROLE_STORE")
if _source_action_reserved_v1(record) or _public_record_reserved_v1(record):
    raise PersistenceContractError(ReasonCode.PERSISTENCE_UNAVAILABLE, "attributed actions are ephemeral only")
""",
    "InMemoryPersistenceAdapterV1": """
if _source_action_reserved_v1(record) or _public_record_reserved_v1(record):
    raise PersistenceContractError(ReasonCode.PERSISTENCE_UNAVAILABLE, "attributed actions require original owner composition")
if record.record_type is EconomicRecordTypeV1.LP03_EVIDENCE_CONTROL_V1:
    raise PersistenceContractError(ReasonCode.PERSISTENCE_UNAVAILABLE,
                                   "LP03_CONTROL_REQUIRES_ORIGINAL_ROLE_STORE")
""",
}


def _reference_insert_denials_v1(insert: ast.FunctionDef, owner: str) -> bool:
    expected = ast.parse(_REFERENCE_INSERT_PREFIXES[owner]).body
    actual = insert.body[:len(expected)]
    return tuple(ast.dump(statement) for statement in actual) == tuple(
        ast.dump(statement) for statement in expected
    )


def _source_use_execution_contract_failures_v1(trees):
    """Joint census for the new discriminator, storage denies and atomic UOW."""
    failures = []
    def method(file, owner, name):
        outer = [trees[file]] if owner is None else [n for n in trees[file].body
            if isinstance(n, ast.ClassDef) and n.name == owner]
        found = [n for cls in outer for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name]
        if len(found) != 1:
            raise ValueError("attributed-action execution member missing: " + name)
        return found[0]
    def named_calls(node):
        return {ast.unparse(n.func) for n in ast.walk(node) if isinstance(n, ast.Call)}
    try:
        for name in ("_source_action_validate_spine_v1", "_source_action_reconstruct_spine_v1",
                     "_source_action_from_storage_v1"):
            method("receipts.py", None, name)
        rebuilt = method("receipts.py", None, "_source_action_reconstruct_spine_v1")
        if not {"_source_use_fields_v1", "EconomicReceiptEventSpineV1"} <= named_calls(rebuilt):
            failures.append("attributed action reconstruction is not typed")
        for file, owner in (("persistence.py", "InMemoryPersistenceAdapterV1"),
                            ("sqlite_reference.py", "SQLiteReferenceAdapterV1")):
            insert = method(file, owner, "insert_receipt_record")
            if not _reference_insert_denials_v1(insert, owner):
                failures.append("reference attributed-action insert denial missing: " + owner)
            getter = method(file, owner, "get_record")
            if not any(isinstance(n, ast.Constant) and n.value == "SOURCE_ACTION::" for n in ast.walk(getter)):
                failures.append("generic attributed-action namespace rejection missing: " + owner)
        readers = ("load_committed_source_action_v1", "load_committed_source_action_head_v1",
                   "load_source_action_for_update_v1", "load_source_action_head_for_update_v1")
        for name in readers:
            default = method("persistence.py", "PersistenceAdapterV1", name)
            if not any(isinstance(n, ast.Raise) for n in ast.walk(default)):
                failures.append("default source-action reader is not deny-only: " + name)
            selected = method("persistence.py", "OwnerControlMemoryAdapterV1", name)
            if "self._action_read_v1" not in named_calls(selected):
                failures.append("ephemeral source-action reader lacks strict reconstruction: " + name)
        memory = next(n for n in trees["persistence.py"].body if isinstance(n, ast.ClassDef)
                      and n.name == "OwnerControlMemoryAdapterV1")
        aliases = {t.id: ast.unparse(n.value) for n in memory.body if isinstance(n, ast.Assign)
                   for t in n.targets if isinstance(t, ast.Name)}
        if aliases.get("get_record") != "_deny_v1" or aliases.get("reconstruct_as_of") != "_deny_v1":
            failures.append("ephemeral generic/replay denial missing")
        insert = method("persistence.py", "OwnerControlMemoryAdapterV1", "insert_receipt_record")
        if not {"self._transaction", "self._insert", "_source_use_require_v1"} <= named_calls(insert):
            failures.append("ephemeral insertion bypasses original registered transaction")
        commit = method("transaction.py", "TrancheCUnitOfWorkV1", "commit_source_use_action_v1")
        required = {"_source_action_reconstruct_spine_v1", "_source_use_reconstruct_spine_v1",
                    "adapter._prepare_action_batch_v1", "adapter.begin_transaction",
                    "adapter._validate_action_batch_v1", "adapter.insert_receipt_record",
                    "transaction.commit", "transaction.rollback", "SourceUseActionCommitResultV1",
                    "adapter.load_committed_source_action_v1", "adapter.load_committed_source_action_head_v1"}
        if not required <= named_calls(commit):
            failures.append("specialized attributed-action atomic/duplicate/rollback census incomplete")
        expressions = {ast.unparse(n) for n in ast.walk(commit)}
        if not {"type(adapter) is OwnerControlMemoryAdapterV1", "type(verified_action) is _VerifiedSourceUseActionV1",
                "verified_action._attempted = True", 'adapter._source_use_integrity_failed_v1 = True'} <= expressions:
            failures.append("specialized UOW original authority/attempt/integrity checks missing")
        generic = method("transaction.py", "TrancheCUnitOfWorkV1", "execute")
        if not any(isinstance(n, ast.Attribute) and n.attr == "AVAILABLE_REFERENCE" for n in ast.walk(generic)):
            failures.append("generic UOW can admit ephemeral source-control storage")
    except (KeyError, StopIteration, ValueError) as error:
        failures.append(str(error))
    return failures


def _lp02_public_execution_contract_failures_v1(trees):
    """Independently inspect the added public storage boundary without imports."""
    failures = []

    def member(file, owner, name):
        parents = [trees[file]] if owner is None else [n for n in trees[file].body
            if isinstance(n, ast.ClassDef) and n.name == owner]
        found = [n for parent in parents for n in parent.body if isinstance(n, ast.FunctionDef) and n.name == name]
        if len(found) != 1:
            raise ValueError('LP02 public execution member missing: ' + name)
        return found[0]

    def calls(node):
        return {ast.unparse(n.func) for n in ast.walk(node) if isinstance(n, ast.Call)}

    try:
        validator = member('receipts.py', None, '_public_validate_spine_v1')
        dispatch = next(n.value for n in validator.body if isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == 'types' for t in n.targets))
        expected = {
            'EconomicRecordTypeV1.PUBLIC_SOURCE_USE_CONTROL': ('PublicSourceUseOriginalV1', 'PublicDataSourceUseActionV1'),
            'EconomicRecordTypeV1.PUBLIC_NATIVE_CAPTURE': ('PublicNativeObservationV1',),
            'EconomicRecordTypeV1.PUBLIC_NATIVE_PUBLICATION': ('PublicPublicationRecordV1',),
        }
        actual = {ast.unparse(k): tuple(ast.unparse(v) for v in values.elts)
                  for k, values in zip(dispatch.keys, dispatch.values, strict=True)}
        if actual != expected:
            failures.append('LP02 public discriminator/payload closure changed')
        for name in ('load_committed_public_capture_v1', 'load_committed_public_publication_v1'):
            denied = member('persistence.py', 'PersistenceAdapterV1', name)
            if not any(isinstance(n, ast.Raise) for n in ast.walk(denied)):
                failures.append('LP02 base public read default denial missing: ' + name)
            selected = member('sqlite_reference.py', 'SQLitePhaseAAdapterV1', name)
            if 'self._read_public_v1' not in calls(selected):
                failures.append('LP02 public read escaped scoped owner: ' + name)
        for file, owner in (('persistence.py', 'InMemoryPersistenceAdapterV1'),
                            ('sqlite_reference.py', 'SQLiteReferenceAdapterV1')):
            insert = member(file, owner, 'insert_receipt_record')
            if not _reference_insert_denials_v1(insert, owner):
                failures.append('LP02 reference public insert denial missing: ' + owner)
            for name in ('get_record', 'reconstruct_as_of'):
                body = member(file, owner, name)
                constants = {n.value for n in ast.walk(body) if isinstance(n, ast.Constant) and type(n.value) is str}
                if '["PUBLIC_' not in constants and '_public_record_reserved_v1' not in calls(body):
                    failures.append('LP02 reference generic public read denial missing: ' + owner + '.' + name)
        read = member('sqlite_reference.py', 'SQLitePhaseAAdapterV1', '_read_public_v1')
        if not {'request.__post_init__', 'self._check_public_store_v1', '_public_spine_from_json_v1'} <= calls(read):
            failures.append('LP02 public read scope/closed reconstruction missing')
        append = member('sqlite_reference.py', 'SQLitePhaseAAdapterV1', 'insert_receipt_record')
        if not {'self._transaction', 'self._check_public_store_v1', '_public_validate_spine_v1'} <= calls(append):
            failures.append('LP02 public append owner/permission validation missing')
        commit = member('sqlite_reference.py', '_SQLitePhaseATransactionV1', 'commit')
        commits = [n for n in ast.walk(commit) if isinstance(n, ast.Call) and ast.unparse(n.func) == 'adapter._connection.execute'
                   and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value == 'COMMIT']
        readbacks = [n for n in ast.walk(commit) if isinstance(n, ast.Call) and ast.unparse(n.func) == 'adapter._connection.execute'
                    and n.args and isinstance(n.args[0], ast.Constant)
                    and n.args[0].value == 'SELECT payload_json FROM receipt_records WHERE record_id=?']
        issuance = [n for n in ast.walk(commit) if isinstance(n, ast.Assign)
                    and any(ast.unparse(t) == 'self.completion_witness' for t in n.targets)]
        if len(commits) != 1 or len(readbacks) != 1 or len(issuance) != 1 or not (
                commits[0].lineno < readbacks[0].lineno < issuance[0].lineno):
            failures.append('LP02 commit/readback/witness ordering missing')
    except (ValueError, StopIteration, AttributeError, TypeError, KeyError) as exc:
        failures.append(str(exc))
    return failures


def _lp05_execution_contract_failures_v1(tree: ast.Module) -> list[str]:
    """Inspect the private entry points and reconstruct references without importing them."""
    failures = []
    functions = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    required = {
        "fit_execution_fill_quantities_v1",
        "replay_execution_fill_counts_v1",
        "advance_execution_queue_interval_v1",
        "walk_execution_depth_v1",
        "project_execution_shortfall_v1",
        "project_execution_markout_v1",
        "evaluate_execution_capacity_v1",
    }
    if missing := sorted(required - functions):
        failures.append(f"LP05 private execution computations missing: {missing}")

    # Seconds relative to order rest. Each row contains the end of observation
    # and exact event times with cumulative quantity and terminal status.
    initial = (0, False)
    episodes = (
        (2, {1: (5, False), 2: (10, True)}),
        (1, {1: (0, True)}),
        (1, {}),
        (2, {}),
    )
    masses = Counter({initial: Fraction(1)})
    fill_summaries = []
    for time in (1, 2):
        risk_sets = Counter()
        transitions = Counter()
        for observed_until, events in episodes:
            previous_time = max((event_time for event_time in events if event_time < time), default=0)
            previous = events.get(previous_time, initial)
            if observed_until >= time and not previous[1]:
                risk_sets[previous] += 1
                if time in events:
                    transitions[previous, events[time]] += 1
        updated = masses.copy()
        for (origin, destination), count in transitions.items():
            transfer = masses[origin] * Fraction(count, risk_sets[origin])
            updated[origin] -= transfer
            updated[destination] += transfer
        masses = updated
        pmf = Counter()
        for (quantity, _terminal), mass in masses.items():
            pmf[quantity] += mass
        fill_summaries.append((
            (pmf[0], pmf[5], pmf[10]), 1 - pmf[0], pmf[10],
            sum(quantity * mass for quantity, mass in pmf.items()),
        ))
    if fill_summaries != [
        ((Fraction(3, 4), Fraction(1, 4), 0), Fraction(1, 4), 0, Fraction(5, 4)),
        ((Fraction(3, 4), 0, Fraction(1, 4)), Fraction(1, 4), Fraction(1, 4), Fraction(5, 2)),
    ]:
        failures.append("LP05 event-before-censor quantity PMF reference differs")

    possible_queue_ahead = {ahead - canceled_ahead for ahead in range(100, 121) for canceled_ahead in range(21)}
    if (min(possible_queue_ahead), max(possible_queue_ahead)) != (80, 120):
        failures.append("LP05 unattributed queue-cancel interval reference differs")
    for acquisition, liquidation, benchmark in ((55, 47, 50), (-45, -53, -50)):
        if (10 * (acquisition - benchmark), 10 * (acquisition - liquidation)) != (50, 80):
            failures.append("LP05 signed shortfall or executable markout reference differs")
    native_grid = ((0, 0, 0), (10, 8, 10), (20, 14, 25), (30, 18, 60))
    feasible = tuple(quantity for quantity, fill, cost in native_grid if fill >= 10 and cost <= 30)
    if feasible != (20,):
        failures.append("LP05 exhaustive capacity grid reference differs")
    return failures


def main() -> int:
    failures: list[str] = []
    receipt_rows: tuple[IndependentMathRowEvidenceV1, ...] = ()
    try:
        trees = {name: _tree(name) for name in NEW_MODULES}
        service_tree = _tree("service.py")
        validation_tree = _tree("validation.py")
        context_tree = _tree("context.py")
        independent_tree = ast.parse(
            Path(__file__).read_text(encoding="utf-8"), filename=__file__
        )
        _validate_execution_math_owner_ast(
            trees["economic_math.py"], context_tree, independent_tree
        )
    except (OSError, SyntaxError) as exc:
        print(f"source parse failed: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        failures.append(str(exc))
    try:
        oracles = _archive_rows(
            PACKAGE / "oracle_contracts.py", "_ST12C_ORACLE_ARCHIVE_B85"
        )
        vectors = _archive_rows(
            PACKAGE / "oracle_contracts.py", "_ST12C_VECTOR_ARCHIVE_B85"
        )
        receipt_rows = _build_execution_receipt_rows(oracles, vectors)
    except (
        OSError,
        SyntaxError,
        ValueError,
        KeyError,
        TypeError,
        zlib.error,
    ) as exc:
        failures.append(f"execution row-receipt reconstruction failed: {exc}")
    try:
        if _class_methods(service_tree, "QKUComputationControlPlaneV1") != SERVICE_METHODS:
            failures.append("existing public service method roster changed")
        gates = _assigned_tuple(trees["lifecycle.py"], "PREFLIGHT_GATE_CLASSES")
        if gates != ("SOURCE", "MODEL", "FRESHNESS", "VENUE", "CAP", "RISK", "CASH", "ACCOUNTING", "CONDUCT", "KILL", "MODE", "SNAPSHOT", "IDEMPOTENCY"):
            failures.append("preflight gate roster is not exact")
    except ValueError as exc:
        failures.append(str(exc))
    defined = {
        node.name
        for tree in trees.values()
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    if defined & FORBIDDEN_METHODS:
        failures.append(f"provider-write method implemented: {sorted(defined & FORBIDDEN_METHODS)}")
    forbidden_imports = {"requests", "httpx", "socket", "subprocess", "asyncio", "multiprocessing"}
    sqlite_roots = {"sqlite3", "_sqlite3"}
    for name, tree in trees.items():
        imports = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports[node] = {alias.name.split(".", 1)[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports[node] = {node.module.split(".", 1)[0]}
        roots = set().union(*imports.values())
        if roots & forbidden_imports:
            failures.append(f"forbidden operational import in {name}: {sorted(roots & forbidden_imports)}")
        if name != "sqlite_reference.py" and roots & sqlite_roots:
            actual = {node for node, imported in imports.items() if imported & sqlite_roots}
            approved, _ = _lp03_sqlite_topology_nodes_v1(name, tree)
            if actual != approved:
                failures.append(f"SQLite ownership leaked into {name}")
    for path in sorted(PACKAGE.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        relpath = path.relative_to(REPO_ROOT).as_posix()
        if _lp07_offline_sqlite_applies_v1(relpath, source):
            failures.extend(_lp07_offline_sqlite_failures_v1(relpath, ast.parse(source, filename=str(path))))
    lifecycle_text = (PACKAGE / "lifecycle.py").read_text(encoding="utf-8")
    outbox_text = (PACKAGE / "outbox.py").read_text(encoding="utf-8")
    persistence_text = (PACKAGE / "persistence.py").read_text(encoding="utf-8")
    idempotency_text = (PACKAGE / "idempotency.py").read_text(encoding="utf-8")
    if "ExecutionRouterV1_FUTURE_SOLE_OWNER_NOT_IMPLEMENTED" not in lifecycle_text:
        failures.append("future sole release authority boundary missing")
    if "RECORDED_NOT_DISPATCHABLE" not in outbox_text or "OUTBOX_DISPATCHER_IMPLEMENTED = False" not in outbox_text:
        failures.append("outbox no-dispatch contract missing")
    if "NO_DEFAULT_REQUIRES_SEPARATE_RUNTIME_PLATFORM_AUTHORIZATION_AND_BENCHMARK" not in (PACKAGE / "migrations.py").read_text(encoding="utf-8"):
        failures.append("production persistence blocker missing")
    if "REFERENCE_STORE_LIFETIME_NO_TIME_BASED_PURGE_API" not in idempotency_text or "deterministic_json" not in idempotency_text:
        failures.append("idempotency canonical-text/retention law missing")
    persistence_methods = set(_class_methods(trees["persistence.py"], "PersistenceAdapterV1"))
    expected_methods = {
        "availability", "begin_transaction", "insert_receipt_record", "insert_value_lineage_edge",
        "insert_economic_event", "insert_journal_transaction", "insert_journal_posting",
        "insert_state_transition", "acquire_idempotency_claim", "bind_idempotency_result",
        "insert_outbox_intent", "insert_reversal_link", "insert_reconciliation_break",
        "load_committed_reversal_history", "get_record", "get_idempotency_result",
        "load_committed_private_clock_receipt_v1",
        "load_committed_private_evidence_witness_v1",
        "load_committed_private_evidence_snapshot_v1",
        "load_committed_source_use_record_v1", "load_committed_source_use_head_v1",
        "load_source_use_head_for_update_v1", "load_source_use_record_for_update_v1",
        "load_committed_source_action_v1", "load_committed_source_action_head_v1",
        "load_source_action_for_update_v1", "load_source_action_head_for_update_v1",
        "load_committed_public_capture_v1", "load_committed_public_publication_v1",
        "reconstruct_as_of",
    }
    if persistence_methods != expected_methods:
        failures.append(f"typed persistence interface mismatch: {sorted(persistence_methods ^ expected_methods)}")
    for module_name, class_name in (
        ("persistence.py", "InMemoryPersistenceAdapterV1"),
        ("sqlite_reference.py", "SQLiteReferenceAdapterV1"),
    ):
        if "load_committed_reversal_history" not in _class_methods(
            trees[module_name],
            class_name,
        ):
            failures.append(
                f"{class_name}: committed reversal-history read contract missing"
            )
    try:
        atomic_post_init = _class_method_node(
            trees["transaction.py"],
            "TrancheCAtomicRecordSetV1",
            "__post_init__",
        )
        journal_is_reversal = _assigned_value(
            atomic_post_init, "journal_is_reversal"
        )
        reversal_link_count = _assigned_value(
            atomic_post_init, "reversal_link_count"
        )
        bijection_compare = any(
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Name)
            and node.left.id == "journal_is_reversal"
            and any(
                isinstance(child, ast.Name)
                and child.id == "reversal_link_count"
                for comparator in node.comparators
                for child in ast.walk(comparator)
            )
            for node in ast.walk(atomic_post_init)
        )
        bounded_link_count = any(
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Name)
            and node.left.id == "reversal_link_count"
            and any(isinstance(operator, ast.NotIn) for operator in node.ops)
            for node in ast.walk(atomic_post_init)
        )
        if (
            not {"journal_transaction", "reversal_of_transaction_id"}
            <= _attributes(journal_is_reversal)
            or "reversal_links" not in _attributes(reversal_link_count)
            or not bijection_compare
            or not bounded_link_count
            or not {
                "original_event_or_transaction_ref",
                "reversal_transaction_ref",
                "reversal_event_ref",
                "economic_event_refs",
            } <= _attributes(atomic_post_init)
        ):
            failures.append(
                "atomic record set does not enforce reversal-journal/link bijection"
            )

        execute = _class_method_node(
            trees["transaction.py"], "TrancheCUnitOfWorkV1", "execute"
        )
        original_reversal_ref = _assigned_value(execute, "original_reversal_ref")
        history_calls = tuple(
            node for node in ast.walk(execute)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "load_committed_reversal_history"
        )
        history_uses_typed_ref = (
            len(history_calls) == 1
            and len(history_calls[0].args) >= 2
            and isinstance(history_calls[0].args[1], ast.Name)
            and history_calls[0].args[1].id == "original_reversal_ref"
        )
        typed_admission = any(
            isinstance(node, ast.If)
            and any(
                isinstance(child, ast.Name)
                and child.id == "original_reversal_ref"
                for child in ast.walk(node.test)
            )
            for node in ast.walk(execute)
        )
        bool_link_gates = tuple(
            node for node in ast.walk(execute)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "bool"
            and any(
                isinstance(child, ast.Attribute)
                and child.attr == "reversal_links"
                for child in ast.walk(node)
            )
        )
        if (
            not {"journal_transaction", "reversal_of_transaction_id"}
            <= _attributes(original_reversal_ref)
            or not typed_admission
            or not history_uses_typed_ref
            or bool_link_gates
            or not {
                "reversal_links",
                "original_event_or_transaction_ref",
                "reversal_transaction_ref",
                "reversal_event_ref",
                "economic_event_refs",
            } <= _attributes(execute)
        ):
            failures.append(
                "unit of work does not derive reversal history admission from the typed journal"
            )
    except ValueError as exc:
        failures.append(str(exc))
    ordered = _call_order(trees["transaction.py"])
    required_order = (
        "acquire_idempotency_claim", "load_committed_reversal_history",
        "insert_receipt_record", "insert_economic_event",
        "insert_value_lineage_edge", "insert_journal_transaction", "insert_journal_posting",
        "insert_state_transition", "insert_outbox_intent", "insert_reversal_link",
        "insert_reconciliation_break", "bind_idempotency_result",
    )
    positions = [ordered.index(name) if name in ordered else -1 for name in required_order]
    if -1 in positions or positions != sorted(positions):
        failures.append(f"atomic unit-of-work call order mismatch: {ordered}")
    identity_fields = _class_methods(trees["lifecycle.py"], "EconomicIdentitySetV1")
    # A frozen dataclass has only __post_init__ as a method; inspect annotated fields instead.
    identity_class = next(node for node in trees["lifecycle.py"].body if isinstance(node, ast.ClassDef) and node.name == "EconomicIdentitySetV1")
    identity_names = tuple(node.target.id for node in identity_class.body if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name))
    if identity_names != ("semantic_economic_intent_id", "command_id", "attempt_id", "provider_request_id", "request_id", "trace_id", "transaction_id", "event_id"):
        failures.append("economic identity separation fields are not exact")
    fill_distribution = ((Decimal(0), Decimal(".2")), (Decimal(50), Decimal(".3")), (Decimal(100), Decimal(".5")))
    if sum((quantity * probability for quantity, probability in fill_distribution), Decimal(0)) != Decimal(65):
        failures.append("independent expected partial-fill oracle failed")
    probabilities = (Decimal(".1"), Decimal(".4"), Decimal(".8"))
    if not all(Decimal(0) <= value <= Decimal(1) for value in probabilities) or tuple(sorted(probabilities)) != probabilities:
        failures.append("independent fill-probability structural invariant failed")
    blocker_mapping = next(
        (node.value for node in validation_tree.body if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "ST12C_LATER_PHASE_BLOCKERS" for target in node.targets)),
        None,
    )
    if not isinstance(blocker_mapping, ast.Call) or not blocker_mapping.args or not isinstance(blocker_mapping.args[0], ast.Dict) or len(blocker_mapping.args[0].keys) != 9:
        failures.append("nine later-phase blockers are not explicit")
    matrix_root = REPO_ROOT / "tests" / "stage1_prediction_markets" / "qku_computation_control_plane"
    if not (matrix_root / "accounting" / "test_contract_matrix.py").is_file() or not (matrix_root / "execution" / "test_contract_matrix.py").is_file():
        failures.append("centralized contract matrices are missing")
    failures.extend(_f14_execution_contract_failures_v1(REPO_ROOT))
    failures.extend(_source_use_execution_contract_failures_v1(trees))
    failures.extend(_lp02_public_execution_contract_failures_v1(trees))
    failures.extend(_lp05_execution_contract_failures_v1(trees["execution_science.py"]))
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print(format_evidence_line(build_envelope("EXECUTION", receipt_rows)))
    print(f"{SUCCESS} controls=9 identities=8 gates=13 lifecycle=NO_WRITE effects=0 blockers=9")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
