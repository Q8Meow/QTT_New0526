from .test_support import read_jsonl


def test_drift_cooldown_retest_are_context_scoped() -> None:
    assert read_jsonl("drift_monitor.jsonl")
    assert read_jsonl("cooldown_policy.jsonl")
    assert read_jsonl("retest_queue.jsonl")
    for row in read_jsonl("cooldown_policy.jsonl") + read_jsonl("cooldown_state.jsonl"):
        assert row["cooldown_scope_key"]
        assert row["global_formula_ban_flag"] is False
        assert row["global_qku_ban_flag"] is False
        assert row["retest_required"] is True
    from dataclasses import replace
    from datetime import UTC, datetime, timedelta
    from src.qtt.memory.pr168_mem1.query_api import (
        ResearchConditionVersionV1, ResearchNegativeMemoryV1,
        ResearchRetestDispositionV1, _research_retest_disposition_v1,
    )

    now = datetime(2026, 12, 3, tzinfo=UTC)
    expires = now + timedelta(seconds=25)
    condition = ResearchConditionVersionV1("cpi-context", "release-1", "regime-1", "cost-1", "model-1")
    retained = ResearchNegativeMemoryV1("candidate-A", condition, "SOURCE_TOO_LATE", expires, 0)
    request = dict(
        candidate_ref="candidate-A", current_time=now, opportunity_expires_at=expires,
        retest_limit=1, budget_available=True,
    )
    disposition = _research_retest_disposition_v1
    assert disposition(retained, condition=condition, **request) is ResearchRetestDispositionV1.SUPPRESSED
    changed = replace(condition, source_version="release-2")
    assert disposition(retained, condition=changed, **request) is ResearchRetestDispositionV1.RETEST
    for previous, candidate_condition, overrides in (
        (retained, replace(changed, condition_ref="unrelated-condition"), {}),
        (replace(retained, retests_consumed=1), changed, {}),
        (retained, changed, {"budget_available": False}),
        (retained, changed, {"current_time": expires}),
        (retained, changed, {"candidate_ref": "candidate-other"}),
    ):
        assert disposition(previous, condition=candidate_condition, **{**request, **overrides}) is (
            ResearchRetestDispositionV1.SUPPRESSED
        )
