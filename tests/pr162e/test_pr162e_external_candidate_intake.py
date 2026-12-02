from tests.pr162e.helpers import records


def test_external_candidates_are_provisional_and_mapped():
    rows = records("PR162E_ExternalCandidateIntake.report.json")
    assert len(rows) == 12
    assert all(row["source_truth_accepted"] is False for row in rows)
    assert all(row["plugin_family_mapping"] for row in rows)
    from src.qtt.plugins.source_intake import (
        ResearchSubmissionKindV1, ResearchSubmissionV1, _normalize_research_submission_v1,
    )

    for actor, kind in (
        ("owner_scope", ResearchSubmissionKindV1.FORMULA),
        ("research_agent", ResearchSubmissionKindV1.STRATEGY),
    ):
        proposed = ResearchSubmissionV1(
            "Original::Request", kind, "Retained::Evidence", "unknown-component", "9", "Testable research thesis",
        )
        row = _normalize_research_submission_v1(
            proposed, actor_id=actor, actor_admission_ref="Original::Admission",
            maximum_description_bytes=128,
        )
        assert row.disposition == "PROVISIONAL_MATERIALIZATION_BACKLOG"
        assert (row.actor_id, row.actor_admission_ref, row.original_evidence_ref) == (
            actor, "Original::Admission", "Retained::Evidence",
        )
        assert row.kind is kind and row.component_id == "unknown-component"
