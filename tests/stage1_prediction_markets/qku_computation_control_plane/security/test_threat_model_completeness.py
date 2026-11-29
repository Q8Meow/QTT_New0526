import ast
from pathlib import Path

from src.qtt.stage1_prediction_markets.qku_computation_control_plane.authority import (
    TRANCHE_A_TRUST_BOUNDARIES,
    TrustBoundary,
)
from src.qtt.stage1_prediction_markets.qku_computation_control_plane.validation import (
    validate_domain,
)


def test_declared_trust_boundaries_cover_all_frozen_security_surfaces(monkeypatch) -> None:
    assert TRANCHE_A_TRUST_BOUNDARIES == tuple(TrustBoundary)
    assert {item.value for item in TRANCHE_A_TRUST_BOUNDARIES} == {
        "DATA_FLOW",
        "PRINCIPAL",
        "TOOL",
        "STORE",
        "PROVIDER_INTERFACE",
        "DASHBOARD_REQUEST",
        "RELEASE_SURFACE",
    }
    assert validate_domain("security").passed
    repository = Path(__file__).resolve().parents[4]
    monkeypatch.syspath_prepend(str(repository / "tools"))
    _assert_lp04_security_imports(repository)


def _assert_lp04_security_imports(repository: Path) -> None:
    from independent_validate_qku_computation_control_plane_security import (
        _lp04_security_import_failures,
        _lp04_security_lock_imports,
        _lp04_security_metadata_import,
    )

    package = repository / "src/qtt/stage1_prediction_markets/qku_computation_control_plane"
    sources = {
        name: (package / name).read_text(encoding="utf-8")
        for name in ("evidence.py", "input_resolver.py", "model_risk.py", "implementation_registry.py", "probability_model.py")
    }

    def inspect(name, source):
        tree = ast.parse(source, filename=name)
        locks = _lp04_security_lock_imports(name, tree)
        metadata = _lp04_security_metadata_import(name, tree)
        return (len(locks), metadata is not None,
                _lp04_security_import_failures(name, tree, locks, metadata))

    for name, count in (("evidence.py", 1), ("input_resolver.py", 1), ("model_risk.py", 2)):
        assert inspect(name, sources[name]) == (count, False, ())
    for name in ("implementation_registry.py", "probability_model.py"):
        assert inspect(name, sources[name]) == (0, True, ())

    owners = sources["model_risk.py"]
    resident = "self._lock = RLock()"
    metadata_source = sources["probability_model.py"]
    metadata_import = "from importlib.metadata import PackageNotFoundError, version"
    mutants = (
        ("model_risk.py", owners.replace(resident, resident + "\n        leaked = RLock", 1), "resident lock owner"),
        ("model_risk.py", owners.replace(resident, resident + "\n        second = RLock()", 1), "resident lock owner"),
        ("model_risk.py", owners.replace(resident, resident + "\n        self._lock = object()", 1), "resident lock owner"),
        ("model_risk.py", owners + "\nfrom threading import Thread\nThread()\n", "unauthorized worker call"),
        ("probability_model.py", metadata_source.replace(metadata_import, metadata_import + " as alias", 1),
         "offline distribution metadata"),
        ("probability_model.py", metadata_source.replace("observed = version(name)", "observed = version('other')", 1),
         "offline distribution metadata"),
        ("probability_model.py", metadata_source.replace("observed = version(name)",
                                                         "observed = version(name)\n            keep = version", 1),
         "offline distribution metadata"),
        ("implementation_registry.py", sources["implementation_registry.py"].replace(
            "available_version = version(\"numpy\")", "available_version = version(spec.numpy_version)", 1),
         "offline distribution metadata"),
    )
    for name, changed, expected in mutants:
        assert changed != sources[name]
        assert any(expected in finding for finding in inspect(name, changed)[2])
    assert inspect("unrelated.py", metadata_source)[1] is False
