import ast
from copy import deepcopy
from dataclasses import fields
from pathlib import Path

from src.qtt.stage1_prediction_markets.qku_computation_control_plane.existing_owner_projection import (
    ExistingOwnerProjectionCompilerV2,
    ExistingOwnerProjectionCoordinatorV2,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.validation import (
    _lp04_resident_lock_imports_v2,
)

from tools.independent_validate_qku_computation_control_plane_operations import (
    main,
    validate_runtime_topology_source,
)
from tools.independent_validate_qku_computation_control_plane_execution import (
    _f14_receipt_spine_failures_v1, _lp03_sqlite_topology_nodes_v1, _lp07_offline_sqlite_failures_v1,
    _reference_sqlite_topology_v1,
)
from tools.validate_no_runtime_artifacts import _scan_python_content, source_use_native_contract_v1


def test_no_runtime_topology_is_implemented() -> None:
    root = Path(__file__).resolve().parents[4]
    package = (
        root
        / "src"
        / "qtt"
        / "stage1_prediction_markets"
        / "qku_computation_control_plane"
    )
    forbidden = {"runtime.py", "database.py", "backup.py", "supervision.py"}
    assert forbidden.isdisjoint(path.name for path in package.glob("*.py"))
    assert (package / "service.py").is_file()
    cases = (
        (
            "exact-reference-exception",
            "sqlite_reference.py",
            """
import sqlite3
class SQLiteReferenceAdapterV1:
    is_production_adapter = False
    def open(self):
        return sqlite3.connect(':memory:')
""",
            (),
        ),
        (
            "sqlite-import-outside-reference",
            "another.py",
            "import sqlite3\n",
            ("runtime import",),
        ),
        (
            "from-import-rejected",
            "sqlite_reference.py",
            """
from sqlite3 import connect
class SQLiteReferenceAdapterV1:
    is_production_adapter = False
def open_database():
    return connect(':memory:')
""",
            ("runtime import", "runtime call"),
        ),
        (
            "aliased-import-rejected",
            "sqlite_reference.py",
            """
import sqlite3 as another_name
class SQLiteReferenceAdapterV1:
    is_production_adapter = False
def open_database():
    return another_name.connect(':memory:')
""",
            ("runtime import sqlite3", "runtime call another_name.connect"),
        ),
        (
            "bare-connect-rejected",
            "sqlite_reference.py",
            """
import sqlite3
class SQLiteReferenceAdapterV1:
    is_production_adapter = False
def open_database():
    return connect(':memory:')
""",
            ("runtime call connect",),
        ),
        (
            "network-call-remains-rejected",
            "sqlite_reference.py",
            """
import sqlite3
import socket
class SQLiteReferenceAdapterV1:
    is_production_adapter = False
def open_database():
    sqlite3.connect(':memory:')
    return socket.create_connection(('example.invalid', 443))
""",
            ("runtime import socket", "runtime call socket.create_connection"),
        ),
        (
            "missing-production-marker",
            "sqlite_reference.py",
            "import sqlite3\nsqlite3.connect(':memory:')\n",
            ("must be literal False",),
        ),
        (
            "second-reference-connect-rejected",
            "sqlite_reference.py",
            """
import sqlite3
class SQLiteReferenceAdapterV1:
    is_production_adapter = False
sqlite3.connect(':memory:')
sqlite3.connect(':memory:')
""",
            ("requires exactly one call sqlite3.connect",),
        ),
        (
            "non-false-production-marker",
            "sqlite_reference.py",
            """
import sqlite3
class SQLiteReferenceAdapterV1:
    is_production_adapter = True
sqlite3.connect(':memory:')
""",
            ("must be literal False",),
        ),
    )
    for label, file_name, source, expected_fragments in cases:
        failures = validate_runtime_topology_source(
            file_name=file_name,
            source=source,
        )
        if not expected_fragments:
            assert failures == (), f"{label}: {failures!r}"
        else:
            assert all(
                any(fragment in failure for failure in failures)
                for fragment in expected_fragments
            ), f"{label}: {failures!r}"
    adapter_source = (package / "sqlite_reference.py").read_text(encoding="utf-8")
    relative_package = package.relative_to(root)
    adapter_path = (relative_package / "sqlite_reference.py").as_posix()
    existing_modes = 'mode = "ro" if offline.read_only else "rw"'
    assert adapter_source.count(existing_modes) == 1
    assert not validate_runtime_topology_source(file_name="sqlite_reference.py", source=adapter_source)
    assert not _lp07_offline_sqlite_failures_v1(adapter_path, ast.parse(adapter_source))
    for changed_mode in ('mode = "rw"', 'mode = "ro" if offline.read_only else "rwc"'):
        changed_adapter = adapter_source.replace(existing_modes, changed_mode)
        assert validate_runtime_topology_source(file_name="sqlite_reference.py", source=changed_adapter)
    read_only = "return self in (self.WATCH_READ, self.ARTIFACT_READ)"
    session = "return _OfflineLLMStoreRowsV1(self.__connection.execute(statement, parameters))"
    for original, bypass in ((read_only, "return False"),
                             (session, "return self.__connection.execute(statement, parameters)")):
        assert adapter_source.count(original) == 1
        assert _lp07_offline_sqlite_failures_v1(adapter_path, ast.parse(adapter_source.replace(original, bypass)))
    for name in ("llm_artifact_manager.py", "llm_model_intelligence.py"):
        source = (package / name).read_text(encoding="utf-8")
        relative_path = (relative_package / name).as_posix()
        assert not validate_runtime_topology_source(file_name=name, source=source)
        assert not _lp07_offline_sqlite_failures_v1(relative_path, ast.parse(source))
        bypass = source + "\nimport sqlite3\nconnect_to_store = sqlite3.connect\n"
        assert validate_runtime_topology_source(file_name=name, source=bypass)
        profile_alias = source + "\nconnect_to_store = SQLiteReferenceAdapterV1._offline_llm_store_v1\n"
        assert _lp07_offline_sqlite_failures_v1(relative_path, ast.parse(profile_alias))
    watch_source = (package / "llm_model_intelligence.py").read_text(encoding="utf-8")
    substituted_writer = watch_source.replace(
        "self._connect(_OfflineLLMStoreProfileV1.WATCH_WRITE)", "self._connect()", 1,
    )
    watch_path = (relative_package / "llm_model_intelligence.py").as_posix()
    assert _lp07_offline_sqlite_failures_v1(watch_path, ast.parse(substituted_writer))
    artifact_source = (package / "llm_artifact_manager.py").read_text(encoding="utf-8")
    substituted_read = artifact_source.replace("_OfflineLLMStoreProfileV1.ARTIFACT_READ if read_only",
                                               "_OfflineLLMStoreProfileV1.ARTIFACT_WRITE if read_only", 1)
    artifact_path = (relative_package / "llm_artifact_manager.py").as_posix()
    assert _lp07_offline_sqlite_failures_v1(artifact_path, ast.parse(substituted_read))
    neighboring_bypass = "connect_to_store = SQLiteReferenceAdapterV1._offline_llm_store_v1"
    assert any("LP07 SQLite owner bypass" in failure for failure in _scan_python_content(
        Path("src/qtt/neighboring_store.py"), neighboring_bypass, [],
    ))
    _assert_lp08_native_sqlite_topology(package, relative_package, adapter_source)
    _assert_f14_exact_receipt_spine_layouts(package, adapter_source)
    assert main() == 0
    _assert_lp04_resident_lock_topology()


def _assert_lp08_native_sqlite_topology(package, relative_package, adapter_source):
    adapter_path = (relative_package / "sqlite_reference.py").as_posix()
    candidate = ast.parse(adapter_source)
    imports, calls = _lp03_sqlite_topology_nodes_v1("sqlite_reference.py", candidate)
    assert len(imports) == len(calls) == 1
    assert _reference_sqlite_topology_v1(candidate) is not None
    mutations = (
        ("foreign_owner", "type(owner) is LP08ResearchStoreV1", "isinstance(owner, LP08ResearchStoreV1)"),
        ("widened_reader", '"?mode=ro" if research_read_only else "?mode=rw"',
         '"?mode=rw" if research_read_only else "?mode=rw"'),
        ("widened_writer", '"?mode=ro" if research_read_only else "?mode=rw"',
         '"?mode=ro" if research_read_only else "?mode=rwc"'),
        ("sqlite_query_only_mutation", 'connection.execute("PRAGMA query_only=ON")',
         'connection.execute("PRAGMA query_only=OFF")'),
        ("legacy_profile_alias", "retained is None and offline is None and type(research_read_only) is bool",
         "retained is None and type(research_read_only) is bool"),
        ("sqlite_config_companion_missing", "def _configure_lp08_store_v1(", "def _unreviewed_config_v1("),
        ("sqlite_lease_companion_missing", "def _lp08_store_v1(", "def _unreviewed_lease_v1("),
        ("partial_init_with_no_close_boundary", "                cls.__init__(adapter, database, busy_timeout_ms=0, max_transaction_attempts=1)",
         "                return cls.__init__(adapter, database, busy_timeout_ms=0, max_transaction_attempts=1)"),
        ("second_native_open_inside_lease", "                cls.__init__(adapter, database, busy_timeout_ms=0, max_transaction_attempts=1)",
         "                sqlite3.connect(':memory:')\n                cls.__init__(adapter, database, busy_timeout_ms=0, max_transaction_attempts=1)"),
    )
    for label, original, changed in mutations:
        assert original in adapter_source, label
        mutated = adapter_source.replace(original, changed)
        tree = ast.parse(mutated)
        assert _lp03_sqlite_topology_nodes_v1("sqlite_reference.py", tree) == (set(), set()), label
        assert _lp07_offline_sqlite_failures_v1(adapter_path, tree), label
        assert validate_runtime_topology_source(file_name="sqlite_reference.py", source=mutated), label
    extra_open = adapter_source + "\nsqlite3.connect(':memory:')\n"
    assert validate_runtime_topology_source(file_name="sqlite_reference.py", source=extra_open)

    persistence_path = (relative_package / "persistence.py").as_posix()
    owner_source = (package / "persistence.py").read_text(encoding="utf-8")
    assert not source_use_native_contract_v1(persistence_path, ast.parse(owner_source))
    changes = (
        ("def _pin_database_v1(", "def _unreviewed_pin_v1("),
        ("native.kernel.GetDriveTypeW(self._root.anchor) == 3", "native.kernel.GetDriveTypeW(self._root.anchor) in (2, 3)"),
        ("for handle, _, _ in reversed(handles):", "for handle, _, _ in handles[:1]:"),
        ("native = _EvidenceBoundStoreV1._storage_pinning_api_v1()",
         "native = _ForeignSQLitePinOwner._storage_pinning_api_v1()"),
    )
    for original, changed in changes:
        assert original in owner_source
        mutation = ast.parse(owner_source.replace(original, changed))
        assert "SQLITE_NATIVE_PIN_OWNER:LP08ResearchStoreV1._pin_database_v1" in source_use_native_contract_v1(
            persistence_path, mutation,
        )
    for primitive in ("_storage_pinning_api_v1", "_open_original_storage_object_v1"):
        call = f"_EvidenceBoundStoreV1.{primitive}()"
        foreign_caller = f"\ndef unapproved_pin_reader():\n    {call}\n"
        expected = "SQLITE_NATIVE_PIN_CALLER:" + primitive
        assert expected in source_use_native_contract_v1(persistence_path, ast.parse(owner_source + foreign_caller))
        assert expected in source_use_native_contract_v1("src/qtt/foreign_pin_owner.py", ast.parse(foreign_caller))


def _assert_f14_exact_receipt_spine_layouts(package, sqlite_source):
    receipt_source = (package / "receipts.py").read_text(encoding="utf-8")
    memory_source = (package / "persistence.py").read_text(encoding="utf-8")
    current_receipts, current_sqlite, current_memory = map(ast.parse, (receipt_source, sqlite_source, memory_source))
    assert not _f14_receipt_spine_failures_v1(current_receipts, current_sqlite, current_memory)

    def find_class(tree, name):
        return next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == name)

    def payload_table(tree):
        return next(node.value.args[0] for node in tree.body if isinstance(node, ast.AnnAssign)
                    and isinstance(node.target, ast.Name) and node.target.id == "ECONOMIC_RECORD_PAYLOAD_CLASS")

    predecessor_receipts = deepcopy(current_receipts)
    enum_name = "EconomicRecordTypeV1"
    extra_kind = "LP08_RESEARCH_CONTROL_V1"
    enum = find_class(predecessor_receipts, enum_name)
    last = enum.body.pop()
    assert ast.unparse(last) == f"{extra_kind} = '{extra_kind}'"
    payload = payload_table(predecessor_receipts)
    index, = (i for i, key in enumerate(payload.keys) if ast.unparse(key) == enum_name + "." + extra_kind)
    del payload.keys[index]
    del payload.values[index]
    predecessor_receipts.body.remove(find_class(predecessor_receipts, "LP08ResearchControlReceiptRecordV1"))

    # Undo the reviewed LP08 constructor's precise additions. The validator
    # checks this reconstruction against the protected-main AST digest.
    constructor_owner = deepcopy(find_class(current_sqlite, "SQLiteReferenceAdapterV1"))
    constructor, = (node for node in constructor_owner.body if isinstance(node, ast.FunctionDef) and node.name == "__init__")
    constructor_owner.body = [constructor]
    constructor.body = [node for node in constructor.body if ast.unparse(node) != "research_read_only = None"]
    body = next(node for node in constructor.body if isinstance(node, ast.Try))
    body.body = [
        node for node in body.body if not (
            isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "research_read_only"
        ) and not (
            isinstance(node, ast.If) and ast.unparse(node.test) == "research_read_only is not None" and not node.orelse
        )
    ]
    for i, node in enumerate(body.body):
        if not isinstance(node, ast.If):
            continue
        if ast.unparse(node.test) == "retained is not None or offline is not None or research_read_only is not None":
            node.test.values.pop()
        elif ast.unparse(node.test) == "research_read_only is not None":
            body.body[i] = node.orelse[0]
    for handler in body.handlers:
        conditional = handler.body[0]
        assert ast.unparse(conditional.test) == "research_read_only is None and hasattr(self, '_connection')"
        conditional.test = conditional.test.values[1]
    predecessor_sqlite = ast.Module(body=[constructor_owner], type_ignores=[])
    predecessor_memory = ast.Module(body=[find_class(current_memory, "PersistenceAdapterV1")], type_ignores=[])
    assert not _f14_receipt_spine_failures_v1(predecessor_receipts, predecessor_sqlite, predecessor_memory)
    assert _f14_receipt_spine_failures_v1(current_receipts, predecessor_sqlite, predecessor_memory)
    assert _f14_receipt_spine_failures_v1(predecessor_receipts, current_sqlite, current_memory)
    unreviewed = deepcopy(predecessor_sqlite)
    find_class(unreviewed, "SQLiteReferenceAdapterV1").body[0].body.insert(0, ast.Pass())
    assert _f14_receipt_spine_failures_v1(predecessor_receipts, unreviewed, predecessor_memory)

    for after in (
        f'{extra_kind} = "UNAPPROVED"',
        f'{extra_kind} = "{extra_kind}"\n    ALIAS = "{extra_kind}"',
        f'{extra_kind} = "{extra_kind}"\n    OTHER_KIND = "OTHER_KIND"',
        "pass",
    ):
        mutated = ast.parse(receipt_source.replace(f'{extra_kind} = "{extra_kind}"', after, 1))
        assert "exact attributed-action/source-use discriminator roster changed" in _f14_receipt_spine_failures_v1(
            mutated, current_sqlite, current_memory,
        )
    reordered = deepcopy(current_receipts)
    rows = find_class(reordered, enum_name).body
    rows[0], rows[1] = rows[1], rows[0]
    assert _f14_receipt_spine_failures_v1(reordered, current_sqlite, current_memory)
    for key in ("DurableComputationExecutionReceiptRecordV1", "LP08ResearchControlReceiptRecordV1"):
        invalid = ast.parse(receipt_source.replace(f'("receipts", "{key}")', '("receipts", "WrongType")', 1))
        assert "F14 exact typed receipt payload roster changed" in _f14_receipt_spine_failures_v1(
            invalid, current_sqlite, current_memory,
        )
    duplicate_payload = deepcopy(current_receipts)
    table = payload_table(duplicate_payload)
    table.keys.append(table.keys[index])
    table.values.append(table.values[index])
    assert _f14_receipt_spine_failures_v1(duplicate_payload, current_sqlite, current_memory)
    for check in ('_native_require(type(owner) is LP08ResearchStoreV1, "LP08_RESEARCH_RECEIPT_PRIVATE_STORE")',
                  'if record_ref.startswith("LP08_RESEARCH::"):'):
        assert check in sqlite_source
        invalid = ast.parse(sqlite_source.replace(check, "pass" if check.startswith("_native_require") else "if False:", 1))
        assert _f14_receipt_spine_failures_v1(current_receipts, invalid, current_memory)
    changed_memory = ast.parse(memory_source.replace("if _lp08_record_reserved_v1(rows[record_ref]):", "if False:", 1))
    assert _f14_receipt_spine_failures_v1(current_receipts, current_sqlite, changed_memory)


def _assert_lp04_resident_lock_topology() -> None:
    positive = {
        "model_risk.py": """
class ContractualProbabilityValidityOwnerV2:
    def __init__(self):
        from threading import RLock
        self._lock = RLock()
class CalibratedProbabilityModelOwnerV1:
    def __init__(self):
        from threading import RLock
        self._lock = RLock()
""",
        "evidence.py": """
class ComputationEvidenceServiceV1:
    def bind_probability_research_v2(cls, reviewer_id, review_context, verifier_host):
        from threading import RLock
        result = object.__new__(cls)
        result._probability_review_binding = (result, reviewer_id, review_context, RLock(), {}, verifier_host)
        return result
""",
        "input_resolver.py": """
class CanonicalOwnerPacketRegistryV1:
    def __init__(self):
        from threading import Lock
        self._terminal_probability_bind_lock_v2 = Lock()
""",
    }
    for file_name, source in positive.items():
        assert validate_runtime_topology_source(file_name=file_name, source=source) == ()
        count = 2 if file_name == "model_risk.py" else 1
        assert len(_lp04_resident_lock_imports_v2(file_name, ast.parse(source))) == count

    source = positive["model_risk.py"]
    variants = (
        source.replace("from threading import RLock", "from threading import RLock as Another", 1),
        source.replace("self._lock = RLock()", "self._lock = RLock()\n        other_lock = RLock()", 1),
        source.replace("self._lock = RLock()", "self._lock = RLock()\n        return RLock", 1),
        source.replace("self._lock = RLock()", "self._lock = RLock()\n        RLock = self._lock", 1),
        source.replace("self._lock = RLock()", "self._lock = RLock()\n        self._lock = object()", 1),
        source.replace("self._lock = RLock()", "self._lock = RLock(timeout=1)", 1),
        source.replace("    def __init__(self):", "    def make_worker(self):", 1),
    )
    for mutated in variants:
        failures = validate_runtime_topology_source(file_name="model_risk.py", source=mutated)
        assert any("runtime import threading" in message for message in failures)
        assert not _lp04_resident_lock_imports_v2("model_risk.py", ast.parse(mutated))
    evidence_escape = positive["evidence.py"].replace("return result", "return RLock")
    assert validate_runtime_topology_source(file_name="evidence.py", source=evidence_escape)
    relocated = validate_runtime_topology_source(file_name="unrelated.py", source=source)
    assert any("runtime import threading" in message for message in relocated)
    worker = validate_runtime_topology_source(
        file_name="probability_model.py",
        source="from concurrent.futures import ThreadPoolExecutor\nThreadPoolExecutor()",
    )
    assert worker == ("runtime import concurrent.futures", "runtime call ThreadPoolExecutor")


def test_st12g_adds_no_runtime_owner_or_effect_topology() -> None:
    root = Path(__file__).resolve().parents[4]
    central_path = (
        root
        / "src/qtt/stage1_prediction_markets/qku_computation_control_plane/"
        "existing_owner_projection.py"
    )
    tree = ast.parse(central_path.read_text(encoding="utf-8"))
    assert ExistingOwnerProjectionCompilerV2.__slots__ == ()
    assert tuple(field.name for field in fields(ExistingOwnerProjectionCoordinatorV2)) == (
        "evidence_service",
        "owner_views",
        "compiler",
    )
    class_names = {
        node.name.casefold()
        for node in tree.body
        if isinstance(node, ast.ClassDef)
    }
    assert not any(
        token in name
        for name in class_names
        for token in ("database", "queue", "cache", "registry", "runtime_service")
    )
    imported_roots = {
        alias.name.split(".", 1)[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module.split(".", 1)[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert imported_roots.isdisjoint(
        {"sqlite3", "socket", "requests", "httpx", "openai", "subprocess"}
    )
    compiler = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "ExistingOwnerProjectionCompilerV2"
    )
    assert not any(isinstance(node, (ast.Global, ast.Nonlocal)) for node in ast.walk(compiler))
    assert not any(
        isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign))
        and any(
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == "self"
            for target in (
                node.targets if isinstance(node, ast.Assign) else (node.target,)
            )
        )
        for node in ast.walk(compiler)
    )
