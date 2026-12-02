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


def test_lp07_inert_artifact_quarantine_exact_admission_and_durable_quota(tmp_path, monkeypatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import closing
    from dataclasses import asdict, replace
    from datetime import UTC, datetime, timedelta
    from hashlib import sha256
    import os
    import sqlite3
    from types import SimpleNamespace

    import pytest
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import llm_artifact_manager as artifact
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane import llm_model_intelligence as model
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import (
        ComputationControlPlaneError, ReasonCode,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.llm_gateway import (
        lp07_frozen_evaluation_corpus_v1,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.sqlite_reference import (
        SQLiteReferenceAdapterV1, _OfflineLLMStoreProfileV1,
    )

    now = datetime.now(UTC)
    known_at, expires_at = now - timedelta(minutes=5), now + timedelta(minutes=5)
    purposes = model.LLMModelEvidencePurposeV1
    host_id, source_id, rights_ref = "fixture-host", "fixture-source", "fixture-source-rights"
    quarantine_rights, license_ref, supply_chain = "fixture-quarantine-rights", "fixture-license", "fixture-review"
    slot = model.LLMModelSlotV1.S3_HOST_LIVE_01_RESIDENT_FAST_LANE
    scopes = {
        purposes.SCOUT: source_id, purposes.ARTIFACT_GATE_A: host_id, purposes.ARTIFACT_ROLLBACK: host_id,
        purposes.HOST: host_id, purposes.QUALIFICATION: slot.value, purposes.BENCHMARK: slot.value,
    }
    signing = {purpose: Ed25519PrivateKey.generate() for purpose in scopes}
    keys = tuple(
        model.LLMModelEvidenceKeyV1(
            purpose.value, purpose, (scopes[purpose],), key.public_key().public_bytes_raw().hex(), known_at, expires_at,
        )
        for purpose, key in signing.items()
    )

    def sign(payload, purpose, scope, *, signer=None, start=known_at, expiry=expires_at):
        envelope = model.LLMModelEvidenceEnvelopeV1(purpose.value, purpose, scope, start, expiry, "0" * 128)
        private = signing[purpose] if signer is None else signer
        return replace(envelope, signature_hex=private.sign(model.llm_model_evidence_bytes_v1(payload, envelope)).hex())

    domain = model.LLMScoutDomainV1.MAJOR_LAB_RELEASES
    source = model.LLMModelSourceV1(source_id, "https://example.invalid/model", model.LLMSourceKindV1.OFFICIAL,
                                    (domain,), rights_ref, quarantine_rights_ref=quarantine_rights)
    incumbent, fallback = "fixture-incumbent", "no-llm"
    slot_binding = model.LLMModelSlotBindingV1(
        slot, (host_id,), (), incumbent, "fixture-slot-rollback", "fixture-slot", ((host_id, 800),),
        slot_memory_limit_bytes=10_000_000_000,
    )
    corpus = lp07_frozen_evaluation_corpus_v1()
    authority = model.LLMModelIntelligenceAuthorityV1(
        keys, (source,), (slot_binding,), corpus.evaluation_protocol_ref, corpus.corpus_sha256, fallback,
    )
    model_path = tmp_path / "watch.sqlite3"
    unrelated_database = tmp_path / "unrelated.sqlite3"
    with closing(sqlite3.connect(unrelated_database)) as connection, connection:
        connection.execute("CREATE TABLE unrelated (value TEXT)")
        connection.execute("INSERT INTO unrelated VALUES ('keep')")
    unrelated_bytes = unrelated_database.read_bytes()
    with pytest.raises(ComputationControlPlaneError, match="no exact initialized schema"):
        model.LLMModelIntelligenceControlPlaneV1(unrelated_database, authority)
    assert unrelated_database.read_bytes() == unrelated_bytes
    control = model.LLMModelIntelligenceControlPlaneV1(model_path, authority)
    for owner, profile in (
        (unrelated_database, _OfflineLLMStoreProfileV1.WATCH_WRITE),
        (control, _OfflineLLMStoreProfileV1.WATCH_BOOTSTRAP),
        (control, _OfflineLLMStoreProfileV1.ARTIFACT_WRITE),
    ):
        with pytest.raises(ComputationControlPlaneError):
            with SQLiteReferenceAdapterV1._offline_llm_store_v1(owner, profile):
                pytest.fail("offline profile opened without its exact owner")
    with control._connect() as reader:
        assert reader.execute("PRAGMA query_only").fetchone() == (1,)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            reader.execute("CREATE TABLE unauthorized_read_effect (value TEXT)")
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            reader.execute("ATTACH DATABASE ? AS unbound", (str(tmp_path / "unbound.sqlite3"),))
    assert not (tmp_path / "unbound.sqlite3").exists()

    def candidate(name, data, *, admitted=True):
        reviews = dict(quarantine_rights_ref=quarantine_rights, license_ref=license_ref,
                       supply_chain_review_ref=supply_chain) if admitted else {}
        return model.LLMModelCandidateFactsV1(
            "fixture", name, "r1", model.LLMModelClassV1.DOWNLOADABLE_LOCAL_MODEL,
            "2" * 64, sha256(data).hexdigest(), len(data), **reviews,
        )

    first, second, third, wrong_bytes, watch_only = (
        candidate("first", b"test"), candidate("second", b"go"), candidate("third", b"z"),
        candidate("wrong-bytes", b"ok"), candidate("watch-only", b"w", admitted=False),
    )
    batch = model.LLMScoutBatchV1("fixture-batch", source_id, source.uri, rights_ref, domain,
                                 (first, second, third, wrong_bytes, watch_only))
    control.record_scout(batch, sign(batch, purposes.SCOUT, source_id), evaluated_at=now)

    destination = (tmp_path / "external").resolve()
    destination.mkdir()
    sentinel = destination / "unrelated.txt"
    sentinel.write_text("keep", encoding="utf-8")
    manager = artifact.LLMArtifactManagerV1.provision_v1(destination, host_id=host_id, max_bytes=12,
                                                        control_plane=control)
    control.bind_artifact_manager_v1(manager)

    def policy(facts, *, budget="shared-budget", limit=6):
        return artifact.LLMArtifactAcquisitionPolicyV1(
            "grant-" + facts.model, facts.candidate_id, facts.revision, facts.artifact_sha256, facts.artifact_bytes,
            source_id, rights_ref, batch.batch_id, facts.source_document_sha256, quarantine_rights, license_ref, supply_chain,
            manager.binding.store_id, manager.binding.destination, host_id, budget, limit,
        )

    def gate(scope, **options):
        return artifact.LLMArtifactGateAV1(scope, sign(asdict(scope), purposes.ARTIFACT_GATE_A, host_id, **options))

    exact = policy(first)
    retention_expiry = now + timedelta(minutes=2)
    permit = gate(exact, expiry=retention_expiry)
    expired = gate(exact, expiry=now - timedelta(seconds=1))
    for rejected in (False, replace(permit, policy=replace(exact, budget_bytes=7)), expired,
                     gate(exact, signer=Ed25519PrivateKey.generate()), gate(policy(watch_only)),
                     gate(replace(exact, destination=str(tmp_path))), gate(replace(exact, license_ref="unknown")),
                     gate(replace(exact, total_bytes=3)), gate(replace(exact, operation="INSTALL"))):
        with pytest.raises(ComputationControlPlaneError):
            manager.append_v1(rejected, offset=0, data=b"te")

    times = iter((now, now, retention_expiry))

    class DeferredClock:
        @staticmethod
        def now(zone):
            return next(times)

    with monkeypatch.context() as temporary:
        temporary.setattr(artifact, "datetime", DeferredClock)
        with pytest.raises(ComputationControlPlaneError):
            manager.append_v1(permit, offset=0, data=b"xx")

    chunk = manager.append_v1(permit, offset=0, data=b"te")
    restarted_control = model.LLMModelIntelligenceControlPlaneV1(model_path, authority)
    restarted = artifact.LLMArtifactManagerV1(manager.binding, restarted_control)
    foreign_control = model.LLMModelIntelligenceControlPlaneV1(tmp_path / "foreign-watch.sqlite3", authority)
    with pytest.raises(ComputationControlPlaneError, match=ReasonCode.EVIDENCE_STORE_ISOLATION_INVALID):
        artifact.LLMArtifactManagerV1(manager.binding, foreign_control)
    assert restarted.append_v1(permit, offset=0, data=b"te") == chunk
    with pytest.raises(ComputationControlPlaneError, match=ReasonCode.IDEMPOTENCY_CONFLICT):
        restarted.append_v1(permit, offset=0, data=b"xx")
    with pytest.raises(ComputationControlPlaneError):
        restarted.seal_v1(permit)
    with pytest.raises(ComputationControlPlaneError):
        restarted.append_v1(expired, offset=2, data=b"st")
    with ThreadPoolExecutor(max_workers=2) as workers:
        chunks = tuple(workers.map(lambda item: item.append_v1(permit, offset=2, data=b"st"), (manager, restarted)))
    assert chunks[0] == chunks[1]
    sealed = restarted.seal_v1(permit)
    assert sealed.state == "SEALED_INERT_QUARANTINE"
    assert sealed.integrity == artifact.LLMArtifactIntegrityReceiptV1(first.candidate_id, "r1", first.artifact_sha256, 4)
    assert manager.seal_v1(permit) == sealed
    with pytest.raises(ComputationControlPlaneError):
        manager.seal_v1(expired)

    lookup = dict(candidate_id=first.candidate_id, revision="r1", sha256=first.artifact_sha256,
                  total_bytes=4, host_id=host_id, store_id=sealed.store_id, quarantine_ref=sealed.quarantine_ref)
    database = destination / ".qtt-llm-quarantine-v1" / "quarantine.sqlite3"
    before_read = database.stat().st_mtime_ns
    assert restarted.read_current_quarantine_v1(**lookup) == sealed
    assert restarted.read_current_quarantine_v1(**(lookup | {"store_id": "0" * 64})) is None
    assert restarted.read_current_quarantine_v1(**(lookup | {"quarantine_ref": "forged"})) is None
    assert database.stat().st_mtime_ns == before_read

    proof = artifact.deterministic_json(permit)
    forged_proof = artifact.deterministic_json(replace(permit, evidence=replace(permit.evidence, signature_hex="0" * 128)))
    forged_receipt = replace(sealed, gate_a_sha256=sha256(forged_proof.encode("utf-8")).hexdigest())

    def alter_disposable_store(statement, parameters=()):
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("PRAGMA journal_mode=TRUNCATE")
            connection.execute(statement, parameters)

    update_proof = "UPDATE acquisition SET sealed_gate=? WHERE id=?"
    alter_disposable_store(update_proof, (forged_proof, exact.grant_id))
    assert restarted.read_current_quarantine_v1(**(lookup | {"quarantine_ref": forged_receipt.quarantine_ref})) is None
    alter_disposable_store(update_proof, (proof, exact.grant_id))
    alter_disposable_store("PRAGMA user_version=0")
    assert restarted.read_current_quarantine_v1(**lookup) is None
    with pytest.raises(ComputationControlPlaneError, match=ReasonCode.SCHEMA_MISMATCH):
        restarted.seal_v1(permit)
    alter_disposable_store("PRAGMA user_version=1")
    assert restarted.read_current_quarantine_v1(**lookup) == sealed
    with monkeypatch.context() as temporary:
        temporary.setattr(artifact, "datetime", SimpleNamespace(now=lambda zone: retention_expiry))
        assert control.require_acquisition_candidate_v1(
            first.candidate_id, first.revision, first.artifact_sha256, evaluated_at=retention_expiry,
        ).facts == first
        assert restarted.read_current_quarantine_v1(**lookup) is None

    qualified = model.LLMReviewResultV1.QUALIFIED
    qualification = model.LLMModelQualificationV1(
        first.candidate_id, slot, batch.batch_id, first.source_document_sha256, first.artifact_sha256,
        qualified, qualified, qualified, qualified, qualified,
        license_ref, supply_chain, "fixture-runtime", "fixture-quantization", "fixture-provider-boundary",
        sealed.quarantine_ref, host_id, sealed.store_id,
    )
    host = model.LLMHostFitAndCapacityReceiptV1(host_id, first.candidate_id, slot, "fixture-manifest",
                                               2000, 1000, 800, qualified)
    case_count = len(corpus.cases)
    benchmark = model.LLMModelBenchmarkEvidenceV1(
        first.candidate_id, first.artifact_sha256, slot, corpus.evaluation_protocol_ref, corpus.corpus_sha256,
        incumbent, fallback, "synthetic-research-receipt", model.LLMModelEvidenceScopeV1.AUTHORIZED_ISOLATED_RESEARCH,
        case_count, 1, 0, case_count, 0,
    )
    proposal = control.preview(
        first.candidate_id, slot, evaluated_at=now,
        qualification=(qualification, sign(qualification, purposes.QUALIFICATION, slot.value)),
        hosts=((host, sign(host, purposes.HOST, host_id)),),
        benchmark=(benchmark, sign(benchmark, purposes.BENCHMARK, slot.value)),
    )
    assert proposal.gate_b == "G1_PENDING" and proposal.quarantine_verified
    assert proposal.promotion_authorized is False and proposal.inference_authorized is False
    assert control.read_owner_view_v1(first.candidate_id, slot, evaluated_at=now).latest_preview == proposal

    rollback_id = "fixture-rollback"
    removal = {"operation": "ROLLBACK_QUARANTINE", "rollback_id": rollback_id, "acquisition": asdict(exact)}
    reversal = artifact.LLMArtifactRollbackV1(rollback_id, exact, sign(removal, purposes.ARTIFACT_ROLLBACK, host_id))
    with pytest.raises(ComputationControlPlaneError):
        manager.rollback_v1(replace(reversal, evidence=permit.evidence))
    assert manager.rollback_v1(reversal).removed_bytes == 4
    assert restarted.rollback_v1(reversal) == manager.rollback_v1(reversal)
    assert restarted.read_current_quarantine_v1(**lookup) is None
    withdrawn = control.read_owner_view_v1(first.candidate_id, slot, evaluated_at=now).latest_preview
    assert withdrawn.gate_b == "G1_PENDING" and not withdrawn.quarantine_verified
    assert "CURRENT_SEALED_QUARANTINE_UNAVAILABLE" in withdrawn.reasons
    with pytest.raises(ComputationControlPlaneError):
        restarted.append_v1(permit, offset=0, data=b"te")
    with pytest.raises(ComputationControlPlaneError, match=ReasonCode.BUDGET_EXCEEDED):
        restarted.append_v1(gate(policy(second, limit=7)), offset=0, data=b"go")
    second_gate = gate(policy(second))
    restarted.append_v1(second_gate, offset=0, data=b"go")
    second_seal = restarted.seal_v1(second_gate)
    with pytest.raises(ComputationControlPlaneError, match=ReasonCode.BUDGET_EXCEEDED):
        restarted.append_v1(gate(policy(third)), offset=0, data=b"z")
    invalid = gate(policy(wrong_bytes, budget="digest-budget"))
    restarted.append_v1(invalid, offset=0, data=b"no")
    with pytest.raises(ComputationControlPlaneError, match=ReasonCode.QUARANTINED):
        restarted.seal_v1(invalid)

    second_lookup = lookup | {
        "candidate_id": second.candidate_id, "sha256": second.artifact_sha256,
        "total_bytes": second.artifact_bytes, "quarantine_ref": second_seal.quarantine_ref,
    }
    assert restarted.read_current_quarantine_v1(**second_lookup) == second_seal
    superseding_facts = replace(second, license_ref="subsequent-license", supply_chain_review_ref="subsequent-review")
    superseding_batch = replace(batch, batch_id="superseding-source-rights", candidates=(superseding_facts,))
    superseding_expiry = now + timedelta(minutes=1)
    superseding_proof = sign(superseding_batch, purposes.SCOUT, source_id,
                             start=now - timedelta(minutes=1), expiry=superseding_expiry)
    control.record_scout(superseding_batch, superseding_proof, evaluated_at=now)
    current = control.require_acquisition_candidate_v1(
        second.candidate_id, second.revision, second.artifact_sha256, evaluated_at=now,
    )
    assert current.facts == superseding_facts
    assert restarted.read_current_quarantine_v1(**second_lookup) is None
    with monkeypatch.context() as temporary:
        temporary.setattr(artifact, "datetime", SimpleNamespace(now=lambda zone: superseding_expiry))
        assert restarted.read_current_quarantine_v1(**second_lookup) is None

    quarantine = destination / ".qtt-llm-quarantine-v1"
    database = quarantine / "quarantine.sqlite3"
    alias = tmp_path / "hardlinked.sqlite3"
    try:
        os.link(database, alias)
    except PermissionError:
        # Some Windows test accounts cannot create links. Exercise the same
        # manager check with a simulated link count on its next file observation.
        original_lstat = os.lstat

        def lstat(path, *args, **kwargs):
            info = original_lstat(path, *args, **kwargs)
            if Path(path) != database:
                return info
            return SimpleNamespace(st_mode=info.st_mode, st_nlink=2)

        with monkeypatch.context() as temporary:
            temporary.setattr(os, "lstat", lstat)
            with pytest.raises(ComputationControlPlaneError, match=ReasonCode.PATH_UNSAFE):
                restarted.seal_v1(invalid)
    else:
        try:
            with pytest.raises(ComputationControlPlaneError, match=ReasonCode.PATH_UNSAFE):
                restarted.seal_v1(invalid)
        finally:
            alias.unlink()
    displaced = quarantine.with_name("displaced")
    quarantine.rename(displaced)
    quarantine.mkdir()
    for original in displaced.iterdir():
        (quarantine / original.name).write_bytes(original.read_bytes())
    with pytest.raises(ComputationControlPlaneError, match=ReasonCode.EVIDENCE_STORE_ISOLATION_INVALID):
        restarted.seal_v1(invalid)
    assert sentinel.read_text(encoding="utf-8") == "keep"
    with pytest.raises(ComputationControlPlaneError, match=ReasonCode.PATH_UNSAFE):
        artifact.LLMArtifactManagerV1.provision_v1(Path(__file__).resolve().parents[4], host_id=host_id, max_bytes=12,
                                                   control_plane=control)
