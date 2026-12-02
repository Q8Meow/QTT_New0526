from __future__ import annotations

import json
from pathlib import Path

from src.qtt.service import pr169_svc1_resolvers as resolvers
from tools import build_pr169_svc1 as builder
from tools import validate_pr169_svc1 as validator


REPO_ROOT = Path(__file__).resolve().parents[2]
ARTIFACT_DIR = REPO_ROOT / "docs/master_plan/generated/pr169_svc1"


def _jsonl(name: str) -> list[dict]:
    with (ARTIFACT_DIR / name).open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _json(name: str) -> dict:
    return json.loads((ARTIFACT_DIR / name).read_text(encoding="utf-8"))


def _assert_false(rows: list[dict], *fields: str) -> None:
    for row in rows:
        for field in fields:
            if field in row:
                assert row[field] is False, f"{field} widened in {row.get('registry_row_id')}"


def test_pr169_svc1_registry_projection_integrity():
    validator.validate(REPO_ROOT, ARTIFACT_DIR)
    registry = _jsonl("service_registry.jsonl")
    manifest = _json("service_manifest.json")
    assert registry
    assert manifest["canonical_registry_ref"] == builder.REGISTRY_REF
    assert manifest["baseline_consumed"]["PR268_PRETRADE1_commit"] == "fc0f72088aeb70f7a3aa835dd5e86561a5a89d02"
    assert any(
        row["current_equivalent_path_or_absent"] == builder.PRETRADE_EXEC_LADDER_EQUIVALENT_REF
        for row in manifest["phase0_mapping"]
    )
    assert not (ARTIFACT_DIR / "pretrade_execution_ladder_handoff.generated.jsonl").exists()
    assert all(row["generated_from"] == builder.REGISTRY_REF for row in registry)
    assert all(row["manual_edit_allowed"] is False for row in registry)
    assert all(row["orphan_status"] in {"NOT_ORPHAN", "SCOPED_GAP_ROUTED"} for row in registry)
    assert all(row["lifecycle_state"] for row in registry)
    assert all(row["timing_state"] for row in registry)
    assert all(row["provider_state"] for row in registry)
    assert all(row["freshness_state"] for row in registry)
    assert all(row["authority_state"] for row in registry)

    registry_ids = {row["registry_row_id"] for row in registry}
    for artifact in builder.JSONL_ARTIFACTS:
        rows = _jsonl(artifact)
        assert rows, artifact
        assert "_hint" not in artifact
        assert "future" not in artifact.lower()
        for row in rows:
            assert row["registry_row_id"] in registry_ids
            assert row["source_registry_row_id"] in registry_ids
            assert row["generated_from"] == builder.REGISTRY_REF


def test_pr169_svc1_action_event_receipt_authority_boundaries():
    actions = _jsonl("owner_action_requests.generated.jsonl")
    next_steps = _jsonl("owner_next_step_routes.generated.jsonl")
    events = _jsonl("event_stream_contracts.generated.jsonl")
    receipts = _jsonl("owner_action_receipts.generated.jsonl")
    assert set(builder.ACTION_REQUEST_CLASSES) <= {row["action_code"] for row in actions}
    assert set(builder.EVENT_CLASSES) <= {row["event_class"] for row in events}
    assert any(row["next_step_route_id"] == "LIVE_ORDER_SUBMIT_DISABLED" for row in next_steps)
    for row in actions:
        assert row["owner_trading_command_authority_allowed"] is True
        assert row["action_request_natural_key"]
        assert row["dedupe_policy_ref_or_gap"]
        assert row["required_confirmation_class"]
        assert row["risk_class"]
        if row["eligible_state"].startswith("ELIGIBLE"):
            assert row["eligibility_proof_ref_or_gap"]
        else:
            assert row["denied_reason_ref_or_gap"]
        assert row["what_will_not_happen_now"]
    assert all(row["event_sample_state"] == "CONTRACT_SAMPLE_NOT_RUNTIME_EVENT" for row in events)
    assert all(row["receipt_contract_only"] is True for row in receipts)
    _assert_false(
        actions + next_steps + events + receipts,
        "direct_venue_submit_authority_created",
        "execution_router_release_authority_created",
        "order_submission_created",
        "replay_execution_created",
        "paper_execution_created",
        "shadow_execution_created",
        "live_execution_created",
        "connector_read_created",
        "private_cash_account_read_created",
        "runtime_llm_call_created",
        "runtime_agent_execution_created",
        "fake_receipt_created",
        "profit_claim_created",
        "qtt_sha_authority_created",
        "atomicrows_hash_authority_created",
    )


def test_pr169_svc1_institutional_quantum_agent_llm_routes():
    ranking = _jsonl("execution_adjusted_ranking_views.generated.jsonl")
    tca = _jsonl("tca_decomposition_views.generated.jsonl")
    memory = _jsonl("regime_memory_prior_views.generated.jsonl")
    quantum = _jsonl("quantum_structural_readiness_views.generated.jsonl")
    qku = _jsonl("qku_formula_compute_route_views.generated.jsonl")
    agent_ops = _jsonl("agent_operations_views.generated.jsonl")
    team = _jsonl("team_workflow_queue_views.generated.jsonl")
    assert ranking and tca and memory and quantum and qku and agent_ops and team
    assert all(row["ranking_is_view_only"] is True for row in ranking)
    assert all(row["ranking_recomputed_by_svc1"] is False for row in ranking)
    assert all(row["tca_is_explicit_not_vague_score"] is True for row in tca)
    assert all(row["memory_is_prior_not_proof"] is True for row in memory)
    for row in quantum:
        assert row["objective_function_route_ref_or_gap"]
        assert row["variable_encoding_route_ref_or_gap"]
        assert row["constraint_route_ref_or_gap"]
        assert row["penalty_scaling_route_ref_or_gap"]
        assert row["classical_exact_or_heuristic_comparator_ref_or_gap"]
        assert row["fallback_route_ref_or_gap"]
    for row in qku + agent_ops + team:
        assert row["responsible_agent_role_refs"]
        assert row["agent_roster_discovery_audit_ref_or_gap"]
        assert row["agent_duty_source_crosswalk_ref_or_gap"]
        assert row["llm_grounding_route_ref_or_gap"]
    _assert_false(quantum + qku + agent_ops + team, "quantum_backend_execution_created", "quantum_advantage_claim_created", "runtime_llm_call_created", "runtime_agent_execution_created", "order_authority_created")


def test_pr169_svc1_surface_chat_mobile_expansion_contracts():
    intents = _jsonl("owner_plain_english_intent_routes.generated.jsonl")
    surface = _jsonl("cross_surface_state_contract.generated.jsonl")
    mobile = _jsonl("mobile_app_shell_contract_views.generated.jsonl")
    expansion = _jsonl("market_venue_expansion_socket_routes.generated.jsonl")
    ladder = _jsonl("execution_ladder_stage_views.generated.jsonl")
    charts = _jsonl("professional_provider_pending_frames.generated.jsonl")
    required_intents = {intent for intent, _request in builder.PLAIN_ENGLISH_INTENT_ROUTES}
    assert required_intents <= {row["intent_class"] for row in intents}
    assert all(row["parser_contract_ref"].startswith("NaturalLanguageOwnerIntentParserContractV1") for row in intents)
    assert all(row["source_truth_created"] is False for row in intents)
    for row in surface + mobile:
        assert row["shared_state_id_state"]
        assert row["shared_action_id_state"]
        assert row["shared_widget_id_state"]
        assert row["shared_chart_id_state"]
        assert row["shared_chat_id_state"]
        assert row["shared_receipt_id_state"]
        assert row["no_mobile_only_fork_proof"]
        assert row["no_telegram_second_governance_plane_proof"]
    assert all(row["fake_pnl_cash_fill_live_position_data_created"] is False for row in charts)
    assert all(row["no_scattered_market_logic_proof"] for row in expansion)
    assert all(row["upstream_current_equivalent_ref"] == builder.PRETRADE_EXEC_LADDER_EQUIVALENT_REF for row in ladder)
    _assert_false(surface + mobile + expansion + ladder, "service_worker_runtime_created", "push_notification_runtime_created", "native_mobile_runtime_created", "connector_read_created", "order_execution_created")


def test_pr169_svc1_resolver_contracts(tmp_path, monkeypatch):
    import os
    import pytest

    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import ContractValidationError, ReasonCode

    unbound = resolvers.DashboardReadModelService()
    with pytest.raises(ContractValidationError) as missing_receiver:
        unbound.receive_research_proposal_v1("SYN::LP08::DELIVERY", receiver_context=object())
    assert missing_receiver.value.reason_code is ReasonCode.INPUT_OWNER_MISSING
    with pytest.raises(ContractValidationError) as missing_reader:
        unbound.read_research_proposal_v1("SYN::LP08::ITEM", reader_context=object())
    assert missing_reader.value.reason_code is ReasonCode.INPUT_OWNER_MISSING
    with pytest.raises(TypeError, match="original enrolled store"):
        resolvers.DashboardReadModelService(lp08_research_store=object(), lp08_research_context=object())
    api = resolvers.OwnerDashboardAPI(ARTIFACT_DIR)
    manifest = api.load_service_manifest()
    snapshots = api.list_read_model_snapshots()
    candidate_id = snapshots[0]["candidate_id"]
    assert manifest["canonical_registry_ref"] == builder.REGISTRY_REF
    assert api.get_snapshot(snapshots[0]["snapshot_id"])["snapshot_id"] == snapshots[0]["snapshot_id"]
    assert api.list_event_contracts()
    assert api.list_action_requests()
    assert api.get_action_eligibility("REQUEST_PRETRADE_RECHECK")["action_code"] == "REQUEST_PRETRADE_RECHECK"
    assert api.get_action_denied_reason("REQUEST_EXECUTION_ROUTER_SUBMIT_REVIEW")["denied_reason_ref_or_gap"] == "LIVE_ORDER_SUBMIT_DISABLED"
    assert api.get_pretrade_view(candidate_id)["candidate_id"] == candidate_id
    assert api.get_tca_view(candidate_id)["tca_is_explicit_not_vague_score"] is True
    assert api.get_quantum_readiness_view(candidate_id)["quantum_backend_execution_created"] is False
    assert api.get_agent_operations_view()
    assert api.get_team_workflow_queue()
    assert api.get_owner_next_step_route("REQUEST_PRETRADE_RECHECK")["runtime_side_effect_allowed"] is False
    assert api.get_trade_workbench_route(candidate_id)["execution_router_boundary_route_ref_or_gap"]
    assert api.get_execution_ladder(candidate_id)["upstream_current_equivalent_ref"] == builder.PRETRADE_EXEC_LADDER_EQUIVALENT_REF
    parsed = api.parse_owner_plain_english_intent_preview("Why did no-trade win here?")
    assert parsed["intent_class"] == "NO_TRADE_EXPLANATION_REQUEST"
    assert parsed["parser_runtime"] == "DETERMINISTIC_ROUTE_PREVIEW_NO_LLM_CALL"
    if os.name == "nt":
        _assert_lp08_original_storage_cleanup(tmp_path, monkeypatch)


def _assert_lp08_original_storage_cleanup(tmp_path, monkeypatch):
    import sqlite3
    import pytest

    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import (
        ContractValidationError, PersistenceContractError, ReasonCode,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.parameter_policy import (
        LP08_RESEARCH_CONFORMANCE_PROFILE_REF_V1,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.persistence import (
        LP08ResearchStoreV1, _EvidenceBoundStoreV1,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.sqlite_reference import SQLiteReferenceAdapterV1

    store, _ = LP08ResearchStoreV1.for_software_conformance_v1(
        tmp_path, profile_ref=LP08_RESEARCH_CONFORMANCE_PROFILE_REF_V1,
    )
    sqlite_owner = SQLiteReferenceAdapterV1
    configure = sqlite_owner._configure_lp08_store_v1
    close = sqlite_owner.close
    connections = []

    def refuse_identity(adapter, original_path, read_only):
        connections.append(adapter._connection)
        configure(adapter, original_path.with_name("foreign.sqlite3"), read_only)

    def report_failed_sqlite_close(adapter):
        close(adapter)
        raise RuntimeError("injected close report")

    with monkeypatch.context() as mutation:
        mutation.setattr(sqlite_owner, "_configure_lp08_store_v1", refuse_identity)
        with pytest.raises(ContractValidationError, match="LP08_ORIGINAL_SQLITE_DATABASE") as original:
            with store._database_v1(read_only=True):
                pytest.fail("invalid database identity opened a usable lease")
        assert original.value.reason_code is ReasonCode.INVALID_CONTRACT
        with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
            connections[-1].execute("SELECT 1")
        mutation.setattr(sqlite_owner, "close", report_failed_sqlite_close)
        with pytest.raises(ContractValidationError, match="LP08_ORIGINAL_SQLITE_DATABASE") as during_close:
            with store._database_v1(read_only=True):
                pytest.fail("invalid database identity opened a usable lease")
        assert during_close.value.__notes__ == ["LP08_SQLITE_CLOSE_UNPROVEN: RuntimeError"]
        with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
            connections[-1].execute("SELECT 1")
    assert len(connections) == 2
    with store._database_v1(read_only=True) as reader:
        store._require_enrollment_v1(reader)

    native = _EvidenceBoundStoreV1._storage_pinning_api_v1()
    native_open = _EvidenceBoundStoreV1._open_original_storage_object_v1
    native_close = native.kernel.CloseHandle
    acquired, attempted, deferred = [], [], []

    def track_open(api, path, directory, *, lease_file):
        handle = native_open(api, path, directory, lease_file=lease_file)
        acquired.append(handle)
        return handle

    def close_with_middle_failure(handle):
        attempted.append(handle)
        if len(attempted) == 2:
            # The fixture owns this deliberately deferred native close.
            deferred.append(handle)
            return 0
        return native_close(handle)

    def close_deferred_handle():
        assert len(deferred) == 1 and native_close(deferred.pop())
        assert len(acquired) >= 3 and attempted == list(reversed(acquired))
        acquired.clear()
        attempted.clear()

    with monkeypatch.context() as mutation:
        mutation.setattr(_EvidenceBoundStoreV1, "_storage_pinning_api_v1", staticmethod(lambda: native))
        mutation.setattr(_EvidenceBoundStoreV1, "_open_original_storage_object_v1", staticmethod(track_open))
        mutation.setattr(native.kernel, "CloseHandle", close_with_middle_failure)
        try:
            with pytest.raises(PersistenceContractError, match="LP08_STORAGE_HANDLE_CLOSE_UNPROVEN") as close_failure:
                with store._pin_database_v1():
                    pass
            assert close_failure.value.reason_code is ReasonCode.PERSISTENCE_UNAVAILABLE
        finally:
            close_deferred_handle()
        refusal = ContractValidationError(ReasonCode.INVALID_CONTRACT, "original operation refused")
        try:
            with pytest.raises(ContractValidationError, match="original operation refused") as refused:
                with store._pin_database_v1():
                    raise refusal
            assert refused.value is refusal
            assert refused.value.__notes__ == ["LP08_STORAGE_HANDLE_CLOSE_UNPROVEN: FALSE_RETURN"]
        finally:
            close_deferred_handle()
    with store._database_v1(read_only=True) as reader:
        store._require_enrollment_v1(reader)
    _assert_lp08_generic_storage_refusals(store)


def _assert_lp08_generic_storage_refusals(store):
    from dataclasses import replace
    import pytest

    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.errors import (
        ContractValidationError, PersistenceContractError, ReasonCode,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.persistence import (
        InMemoryPersistenceAdapterV1, _lp08_ref_v1,
    )
    from src.qtt.stage1_prediction_markets.qku_computation_control_plane.sqlite_reference import SQLiteReferenceAdapterV1
    from tests.stage1_prediction_markets.qku_computation_control_plane.accounting.test_contract_matrix import _atomic_records

    ordinary, = _atomic_records(no_fill=True).receipt_records
    reserved_ref = _lp08_ref_v1("ORIGIN_OBSERVED", "synthetic-memory-denial")
    research = store._seal_v1("ORIGIN_OBSERVED", reserved_ref, ordinary.aggregate_id, {"fixture": "LP08"},
                             store._now_v1(), store._expires)
    addressed = replace(ordinary, record_id=reserved_ref)
    memory = InMemoryPersistenceAdapterV1()
    tx = memory.begin_transaction()
    memory.insert_receipt_record(tx, ordinary)
    tx.commit()
    at = max(ordinary.effective_at, ordinary.recorded_at, research.effective_at, research.recorded_at)
    cutoffs = dict(effective_cutoff=at, recorded_cutoff=at)
    assert memory.get_record(ordinary.record_id) == ordinary
    for scope in ((), (ordinary.aggregate_id,)):
        assert memory.reconstruct_as_of(**cutoffs, aggregate_scope=scope) == (ordinary,)
    with pytest.raises(PersistenceContractError, match="typed owner reader"):
        memory.get_record(reserved_ref)
    for denied in (research, addressed):
        tx = memory.begin_transaction()
        try:
            with pytest.raises(PersistenceContractError, match="original signed store") as refusal:
                memory.insert_receipt_record(tx, denied)
            assert refusal.value.reason_code is ReasonCode.PERSISTENCE_UNAVAILABLE
        finally:
            tx.rollback()
    table = memory._tables["receipt_records"]
    for key, resident in (("fixture-misaddressed-research", research), (reserved_ref, ordinary)):
        table[key] = resident
        try:
            with pytest.raises(PersistenceContractError, match="typed owner reader"):
                memory.get_record(key)
            for scope in ((), (ordinary.aggregate_id,)):
                with pytest.raises(PersistenceContractError, match="typed owner reader"):
                    memory.reconstruct_as_of(**cutoffs, aggregate_scope=scope)
        finally:
            del table[key]
    assert memory.reconstruct_as_of(**cutoffs, aggregate_scope=()) == (ordinary,)
    reference = SQLiteReferenceAdapterV1(":memory:", busy_timeout_ms=0, max_transaction_attempts=1)
    try:
        with pytest.raises(PersistenceContractError, match="typed owner reader"):
            reference.get_record(reserved_ref)
        tx = reference.begin_transaction()
        try:
            with pytest.raises((PersistenceContractError, ContractValidationError), match="LP08_RESEARCH_RECEIPT_PRIVATE_STORE"):
                reference.insert_receipt_record(tx, research)
        finally:
            tx.rollback()
        assert reference.reconstruct_as_of(**cutoffs, aggregate_scope=()) == ()
    finally:
        reference.close()
