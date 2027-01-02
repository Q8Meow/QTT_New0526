#!/usr/bin/env python3
from __future__ import annotations

from dataclasses import dataclass
from hashlib import blake2b, sha256
import json
import os
import pathlib
import re
import subprocess
from typing import Callable, Sequence

BRANCH_CONTEXT_ENV_CANDIDATES = (
    "GITHUB_HEAD_REF",
    "GITHUB_REF_NAME",
    "GITHUB_REF",
    "BRANCH_NAME",
    "CI_COMMIT_REF_NAME",
)

CI_DETACHED_HEAD_MODE_MARKER = "CI_DETACHED_HEAD_MODE_ACTIVE"
CI_SHALLOW_FETCH_ANCESTRY_SKIP_MARKER = "CI_SHALLOW_FETCH_ANCESTRY_CHECK_SKIPPED"
DOWNSTREAM_ROADMAP_BRANCH_VALIDATION_MODE_MARKER = (
    "DOWNSTREAM_ROADMAP_BRANCH_VALIDATION_MODE_ACTIVE"
)
REPAIR_BRANCH_PREFIX = "repair/"
MAIN_CUMULATIVE_BRANCH_PREFIX = "repair/main-cumulative-"
CI_RUNTIME_PARALLEL_CACHE_TIMEOUT_BRANCH = "pr-ci-runtime-parallel-cache-timeout"
PR208_CI_RUNTIME_RATIONALIZATION_BRANCH = "pr208-ci-runtime-rationalization"
NO_RUNTIME_CUSTODY_AND_CI_DEPENDENCY_REPAIR_BRANCH = (
    "repair/no-runtime-custody-and-ci-dependency-boundary"
)
ST12_ARCHITECTURE_ORACLE_PREREQUISITE_REPAIR_BRANCH = (
    "repair/st12-architecture-independent-oracle-closure"
)
ST12_ARCHITECTURE_ORACLE_PREREQUISITE_REPAIR_CHANGED_PATHS = frozenset(
    {
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/ci_branch_context.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validate_repair_pr_changed_file_scope.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
ST12_INHERITED_MATH_ROW_RECEIPT_REPAIR_BRANCH = (
    "repair/st12-inherited-math-row-receipt-closure"
)
ST12_INHERITED_MATH_ROW_RECEIPT_REPAIR_CHANGED_PATHS = frozenset(
    {
        "tools/qku_independent_math_row_receipt.py",
        "tools/independent_validate_qku_computation_control_plane_accounting.py",
        "tools/independent_validate_qku_computation_control_plane_execution.py",
        "tools/independent_validate_qku_computation_control_plane_d.py",
        "tools/independent_validate_qku_computation_control_plane_model_risk.py",
        "tools/independent_validate_qku_computation_control_plane_quantum.py",
        "tools/ci_branch_context.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_idempotence_runtime_containment.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/context.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validate_repair_pr_changed_file_scope.py",
        "tests/tools/test_qku_independent_math_row_receipt.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/"
        "test_input_validation.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
NO_RUNTIME_CUSTODY_AND_CI_DEPENDENCY_REPAIR_CHANGED_PATHS = frozenset(
    {
        "tools/validate_no_runtime_artifacts.py",
        "tests/fail_closed/test_no_runtime_artifacts_strict.py",
        "tools/validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tools/ci_branch_context.py",
        "tests/tools/test_ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
VALIDATION_INFRASTRUCTURE_BRANCHES = frozenset(
    {
        "pr-ci-fastfail-validation-context-preflight",
        CI_RUNTIME_PARALLEL_CACHE_TIMEOUT_BRANCH,
        PR208_CI_RUNTIME_RATIONALIZATION_BRANCH,
        NO_RUNTIME_CUSTODY_AND_CI_DEPENDENCY_REPAIR_BRANCH,
    }
)
VALIDATION_INFRASTRUCTURE_CHANGED_PATHS = frozenset(
    {
        ".gitattributes",
        ".github/workflows/qtt_validation.yml",
        "docs/master_plan/generated/PR208_ChangedAreaRoutingPolicy.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_CrossPlatformPathInvariant.report.json",
        "docs/master_plan/generated/PR208_FinalSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_parameter_default_value_materialization_gate/validator.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_field_coverage_enrichment_plan/report.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate/report.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_value_materialization_implementation_bridge/report.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_value_materialization_owner_authorization_gate/report.py",
        "src/qtt/stage1_prediction_markets/"
        "agent_consumable_parameter_default_registry/validator.py",
        "src/qtt/stage1_prediction_markets/"
        "agent_default_binding_universal_intake_gate/validator.py",
        "src/qtt/stage1_prediction_markets/"
        "grand_global_debug_logical_consistency_audit/report.py",
        "src/qtt/stage1_prediction_markets/"
        "grand_global_debug_logical_consistency_audit/constants.py",
        "src/qtt/stage1_prediction_markets/bounded_idempotence.py",
        "src/qtt/stage1_prediction_markets/"
        "master_plan_residual_candidate_coverage/validator.py",
        "src/qtt/stage1_prediction_markets/"
        "official_source_retrieval_target_pack_parameter_defaults/report.py",
        "src/qtt/stage1_prediction_markets/"
        "pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/"
        "pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/"
        "pr163_c_pretrade_infrastructure_rejection_remediation/paths.py",
        "src/qtt/stage1_prediction_markets/"
        "qtt_owner_global_override_directive_currentization_and_internal_gate_release/report.py",
        "src/qtt/stage1_prediction_markets/"
        "source_backed_classical_quantum_parameter_default_target_matrix/report.py",
        "src/qtt/stage1_prediction_markets/"
        "source_intelligence/pr159s_open_intake/validator.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/"
        "test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_bundle_boundary_state_contract.py",
        "tests/atomicrows/test_atomicrows_bundle_materialization_manifest.py",
        "tests/atomicrows/test_atomicrows_sha_freeze_final_readiness_state_contract.py",
        "tests/atomicrows/"
        "test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/fail_closed/test_pytest_fresh_basetemp_helper.py",
        "tests/fail_closed/test_no_runtime_artifacts_strict.py",
        "tests/stage1_prediction_markets/"
        "pr163_c_pretrade_infrastructure_rejection_remediation/"
        "test_pr163_c_repeat_run_determinism.py",
        "tests/stage1_prediction_markets/"
        "pr164_review_provenance_qku_canonical_coverage_audit/"
        "test_pr164_repeat_run_determinism.py",
        "tests/stage1_prediction_markets/"
        "pr166_sm_score_memory_refresh_from_pr166_s_results/"
        "test_pr166_sm_idempotence.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/fixtures/idempotence_runtime_containment_inventory.json",
        "tests/global_debug/test_grand_global_debug_logical_consistency_audit.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_cross_platform_path_invariant.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/tools/test_validate_repair_pr_changed_file_scope.py",
        "tests/tools/test_validation_inventory.py",
        "tools/ci_branch_context.py",
        "tools/changed_area_validation_router.py",
        "tools/cross_platform_path_invariant.py",
        "tools/repo_path_refs.py",
        "tools/run_pytest_fresh_basetemp.py",
        "tools/run_validation_gates.py",
        "tools/validate_atomicrows_sha_freeze_final_readiness_state_contract.py",
        "tools/validate_no_runtime_artifacts.py",
        "tools/validate_validation_inventory.py",
        "tools/validate_ci_branch_context_matrix.py",
        "tools/validate_idempotence_runtime_containment.py",
        "tools/validate_nested_validator_contracts.py",
        "tools/validate_repair_pr_changed_file_scope.py",
        "tools/validation_inventory.py",
        "tools/validation_reliability.py",
    }
)
PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH = (
    "repair/pr163-c-main-branch-context-after-merge"
)
PR159R_BRANCH_CONTEXT_REPAIR_BRANCH = "repair/pr159r-branch-context-relaxation"
PR159R_DETACHED_HEAD_REPAIR_BRANCH = "repair/pr159r-detached-head-branch-context"
PR159S_BRANCH_CONTEXT_REPAIR_BRANCH = (
    "repair/pr159s-open-intake-branch-context-relaxation"
)
PR160_MAIN_ANCESTRY_REPAIR_BRANCH = "repair/pr160-main-ancestry-after-pr176"
PR160_MAIN_PUSH_BRANCH_CONTEXT_REPAIR_BRANCH = (
    "repair/pr160-main-push-branch-context-relaxation"
)
PR166_SM2_BOUNDED_IDEMPOTENCE_CI_REPAIR_BRANCH = (
    "repair/main-pr166-sm2-bounded-idempotence-ci"
)
PR152_HELPER_CLI_TEMP_REPO_GIT_STATUS_REPAIR_BRANCH = (
    "repair-pr152-helper-cli-temp-repo-git-status"
)
VALIDATION_EXECUTION_BRANCHES = frozenset(
    {
        PR152_HELPER_CLI_TEMP_REPO_GIT_STATUS_REPAIR_BRANCH,
    }
)
ST12H_IMPLEMENTATION_BRANCH = (
    "agent/st12h-validation-currentization-operations-publication"
)
S1_LAUNCH_GRAPH_IMPLEMENTATION_BRANCH = (
    "s1-launch-graph-materialization-01"
)
S1_PIT_DATA_PHASE_A_01_IMPLEMENTATION_BRANCH = "s1-pit-data-phase-a-01"
S1_KALSHI_FEE_ROUNDING_CASHFLOW_BRANCH = "s1-kalshi-fee-rounding-cashflows"
S1_KALSHI_QUADRATIC_TAKER_INPUTS_BRANCH = "s1-kalshi-quadratic-taker-inputs"
S1_KALSHI_SERIES_FEE_CANDIDATES_BRANCH = "s1-kalshi-series-fee-candidates"
S1_KALSHI_MARKET_SERIES_LINK_BRANCH = "s1-kalshi-market-series-link"
S1_KALSHI_OBSERVED_FEE_COHORT_BRANCH = "s1-kalshi-observed-fee-cohort"
S1_KALSHI_SCENARIO_BOOTSTRAP_BRANCH = "s1-kalshi-scenario-bootstrap"
S1_SOURCE_USE_CUSTODY_BRANCH = "s1-source-use-custody"
S1_KALSHI_SOURCE_USE_ADMISSION_BRANCH = "s1-kalshi-source-use-admission"
S1_KALSHI_SCHEDULED_FEE_SCENARIO_BRANCH = "s1-kalshi-scheduled-fee-scenario"
S1_LP02_SELECTED_DATA_INTEGRATION_BRANCH = "s1-lp02-selected-data-integration"
S1_LP03_EVIDENCE_PLATFORM_RESTART_BRANCH = "s1-lp03-evidence-platform-restart"
S1_LP04_PROBABILITY_MODEL_BRANCH = "s1-lp04-probability-model-lifecycle"
S1_LP05_EXECUTION_SCIENCE_BRANCH = "s1-lp05-execution-science"
S1_LP06_PORTFOLIO_ECONOMICS_BRANCH = "s1-lp06-portfolio-economics"
S1_LP07_GROUNDED_LLM_BRANCH = "s1-lp07-grounded-llm"
S1_LP08_BOUNDED_RESEARCH_BRANCH = "s1-lp08-bounded-research-scouting"
G1_TREASURY_NO_LLM_QUALIFICATION_BRANCH = "codex/g1-treasury-no-llm-qualification"
G1_TREASURY_VALIDATION_GOVERNANCE_BRANCH = "codex/g1-treasury-validation-governance"
G1_TREASURY_VALIDATION_GOVERNANCE_BASE = "8852e52c84cfc5a489bc16c05f6d95963291909a"
_G1_GOVERNANCE_ENROLLMENT = "cf4dffb738eec3f6b4165042a100977c87bb0cba"
_G1_GOVERNANCE_REPOSITORY = "Q8Meow/QTT_New0526"
_G1_GOVERNANCE_CONTEXT_PATH = "tools/ci_branch_context.py"
_G1_GOVERNANCE_CONTEXT_SHA256 = "ec4ae67b0b77fb5938b623599f2eb1ff13321007ab6ba8c2a7228dd4c18c0ae6"
_G1_GOVERNANCE_POSTIMAGES = {
    "tools/changed_area_validation_router.py": "87eb04ffa8f70972f21bca13fc13524b5df1d528",
    "tools/validate_idempotence_runtime_containment.py": "c68a2df14cb5d008bc6673c0f0a63b30f1afd44d",
    "tools/validation_scope_registry.py": "3db821b792e0227665f37eff9153090d792cc015",
}
G1_TREASURY_VALIDATION_GOVERNANCE_PATHS = frozenset(
    {_G1_GOVERNANCE_CONTEXT_PATH, *_G1_GOVERNANCE_POSTIMAGES}
)
L09_TREASURY_RECEIVER_BRANCH = "codex/l09-treasury-receiver"
L09_TREASURY_RECEIVER_GOVERNANCE_BRANCH = "codex/l09-treasury-receiver-governance"
L09_TREASURY_RECEIVER_GOVERNANCE_BASE = "789b137eb2499a7381469785112b0985d86cc6a7"
_L09_RECEIVER_PUBLISHED_PRODUCT_HEAD = "5681155be4594525d04894de28f3a7e076bd7bdd"
_L09_RECEIVER_PUBLISHED_PRODUCT_TREE = "c35f153f274bf283549b2df1a5539541d43b9083"
L09_SYNTHETIC_HANDOFF_BRANCH = "codex/l09-synthetic-handoff"
L09_SYNTHETIC_HANDOFF_GOVERNANCE_BRANCH = "codex/l09-synthetic-handoff-governance"
L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS = frozenset({
    _G1_GOVERNANCE_CONTEXT_PATH, "tools/validation_scope_registry.py",
})
_L09_SYNTHETIC_BASE = "fbd7e3a4acd1ee636078984c098a02abdf2af4f0"
_L09_SYNTHETIC_BASE_TREE = "1926fa8e1019926d57c407bbe790d69c0198b23f"
_L09_SYNTHETIC_GOVERNANCE_REGISTRY_BLOB = "525b9a9d4b48e377a966a0996fbf311b85f471f6"
_L09_SYNTHETIC_GOVERNANCE_CONTEXT_BLAKE2B = "6783fde32f342a434ae9828ee2e9b01d54b6f8140e5c9e67af82380a6eb87758"
L09_WINDOWS_BOOTSTRAP_REPAIR_BRANCH = "codex/l09-windows-bootstrap-repair"
L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_BRANCH = "codex/l09-windows-bootstrap-repair-governance"
L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_WINDOWS_BOOTSTRAP_REPAIR_BASE = "78e263d00adc80dc832e5a5c5a6d9bbc49559ce2"
_L09_WINDOWS_BOOTSTRAP_REPAIR_BASE_TREE = "39811142bae043d340d953219d146d2a1d143941"
_L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_REGISTRY_BLOB = "d7ff2bb30d49683f628998f15fa1a885fa49a075"
_L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_CONTEXT_BLAKE2B = "a627a3ffc363d98939ff79efba57bf5327fa4f7b0762f326e91a6d88ed8a2457"
L09_OWNER_ENROLLMENT_DIAGNOSTIC_BRANCH = "codex/l09-owner-enrollment-diagnostic"
L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_BRANCH = "codex/l09-owner-enrollment-diagnostic-governance"
L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_OWNER_ENROLLMENT_DIAGNOSTIC_BASE = "01b8b630f7b6bae08ab9b4cff2874fc92fa6d64b"
_L09_OWNER_ENROLLMENT_DIAGNOSTIC_BASE_TREE = "97f0e2ae96d0acb65961040dddbe6497b8ea03da"
_L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_REGISTRY_BLOB = "1ad2ba452c9af4bc6c26d708048c914d52c11e9b"
_L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_CONTEXT_BLAKE2B = "811ee3e15731bb675fab9a33390f6c35883675edbd2361b6a5a87c1b4922e8c7"
L09_TREASURY_OWNER_ACTION_BRANCH = "codex/l09-treasury-owner-action"
L09_TREASURY_OWNER_ACTION_GOVERNANCE_BRANCH = "codex/l09-treasury-owner-action-governance"
L09_TREASURY_OWNER_ACTION_GOVERNANCE_FIXTURE_PATH = "tests/source_evidence/test_s1_pit_data_phase_a_01.py"
L09_TREASURY_OWNER_ACTION_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS | {
    L09_TREASURY_OWNER_ACTION_GOVERNANCE_FIXTURE_PATH,
}
_L09_TREASURY_OWNER_ACTION_BASE = "c9180081339ccdb6df2f65375f349d5ce0870bc4"
_L09_TREASURY_OWNER_ACTION_BASE_TREE = "0974c3ebead38c87e81b95208fb6d8e501d989d3"
_L09_TREASURY_OWNER_ACTION_GOVERNANCE_REGISTRY_BLOB = "e629159e2367d4f7f652e0516bafc749b3110ecd"
_L09_TREASURY_OWNER_ACTION_GOVERNANCE_CONTEXT_BLAKE2B = "97bda5e8a124450331351423f8eca212e428adde96594d730df1cf9805adc997"
L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_BRANCH = "codex/l09-main-validation-fixture-repair-919"
L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_BRANCH = "codex/l09-main-validation-fixture-repair-919-governance"
L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_BASE = "8ec3fcf33d244aa09fa7574c03fd23266832bd2e"
_L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_BASE_TREE = "c03b0000e417786742c1d3d8d9b078f77d0ce996"
_L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_REGISTRY_BLOB = "c153b079409b3a500bdc927e5500595fc4866d1d"
_L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_CONTEXT_BLAKE2B = "63640c9122bd008c58485715a0597713abe52d81c132bf2dbc89ec6151784c57"
L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_BRANCH = "codex/l09-main-validation-fixture-repair-921"
_L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_BASE = "5c9c9308992042ff0abfe83a81918d1c8b91dfc2"
_L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_BASE_TREE = "0f23df03521e6b5aed5b945cda0698d112066a1c"
_L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_REGISTRY_BLOB = "68d7c427884654716ad2882b174bcdb51ea754d1"
_L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_CONTEXT_BLAKE2B = "61296aa1f39d3399fc37b763d2b784b61a51bb6f36383e31deb1c842f845dbd4"
_L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_POSTIMAGES = {
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_integration_snapshot_matrix.py": (
        "M", "e79642d4df744ee200cf19a9c85e132eeaa0e01d",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_policy_state_matrix.py": (
        "M", "c886f1d83565ff84cf081c8d72ea09dc72367f30",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_replay_paper_evidence_matrix.py": (
        "M", "4b6860baed0aa2893d23ce2afe8b31c0bee734c9",
    ),
}
L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS | frozenset(_L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_POSTIMAGES)
L09_TREASURY_OWNER_ACTION_923_BRANCH = "codex/l09-treasury-owner-action-923"
L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_BRANCH = "codex/l09-treasury-owner-action-924-governance"
_L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_FIXTURE_PATH = "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_replay_paper_evidence_matrix.py"
_L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_FIXTURE_POSTIMAGE = ("M", "a3464669a926da7f0b0aca71c8d201d0cde6068d")
L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS | frozenset({
    _L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_FIXTURE_PATH,
})
_L09_TREASURY_OWNER_ACTION_924_BASE = "7956353b9015b0b95bca0a3dbb07cdf91a748f5c"
_L09_TREASURY_OWNER_ACTION_924_BASE_TREE = "43ad8e8ee0543e0d5c8f449ba3fc0946476c0d8e"
_L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_REGISTRY_BLOB = "1aa99e8e4b53a2f0178dea7bc202402a3d1d9494"
_L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_CONTEXT_BLAKE2B = "3a6c2cb5e8f18ed258882ea89a113e2344424e7dca3c729003ce0a9fe8da48ee"
L09_TREASURY_REHEARSAL_928_BRANCH = "codex/l09-treasury-rehearsal-928"
L09_TREASURY_REHEARSAL_928_GOVERNANCE_BRANCH = "codex/l09-treasury-rehearsal-928-governance"
L09_TREASURY_REHEARSAL_928_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_TREASURY_REHEARSAL_928_BASE = "f1b431370ef7a402be0cbc935c7d17c5376a881d"
_L09_TREASURY_REHEARSAL_928_BASE_TREE = "776dd50cfdcaf2dfde76641068a80ad5d078205f"
_L09_TREASURY_REHEARSAL_928_GOVERNANCE_REGISTRY_BLOB = "ccce359232d0f854510ab4a14a43ecaf87d169b4"
_L09_TREASURY_REHEARSAL_928_GOVERNANCE_CONTEXT_BLAKE2B = "8f294f25a507e66c3cfdbd54305fc4b9db983de47efc77377cd828ed12e9f260"
L09_TREASURY_STATION_932_BRANCH = "codex/l09-treasury-station-932"
L09_TREASURY_STATION_932_GOVERNANCE_BRANCH = "codex/l09-treasury-station-932-governance"
L09_TREASURY_STATION_932_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_TREASURY_STATION_932_BASE = "0d9a9372cf8dd58e5a8c7e057ffc5c04ea7f74b6"
_L09_TREASURY_STATION_932_BASE_TREE = "89137c82a27bfc7d5efd2cb08c40ffda7f5eba1d"
_L09_TREASURY_STATION_932_GOVERNANCE_REGISTRY_BLOB = "83279c654b46e7608d2847fb8c758e78d4d019e8"
_L09_TREASURY_STATION_932_GOVERNANCE_CONTEXT_BLAKE2B = "98cebfb91c7bb772c2d9d9902f373993cbc51a03bf395839073335a34131232e"
L09_TREASURY_EXPIRY_BRANCH = "codex/l09-treasury-expiry"
L09_TREASURY_EXPIRY_GOVERNANCE_BRANCH = "codex/l09-treasury-expiry-governance"
L09_TREASURY_EXPIRY_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_TREASURY_EXPIRY_BASE = "60348901bdb54165678ff848ab568f99b127cfa0"
_L09_TREASURY_EXPIRY_BASE_TREE = "e2852e294b62ef6d258a9d90b704a091e12004af"
_L09_TREASURY_EXPIRY_GOVERNANCE_REGISTRY_BLOB = "076747815617c3a2946b7886977a54f1b657aa1e"
_L09_TREASURY_EXPIRY_GOVERNANCE_CONTEXT_BLAKE2B = "939a16490f157a0a6c16c2a48f3f9bb2905220281c80d8c3d0e6b91871f99be9"
L09_COMMISSIONING_CONTROLS_BRANCH = "codex/l09-commissioning-controls"
L09_COMMISSIONING_CONTROLS_GOVERNANCE_BRANCH = "codex/l09-commissioning-controls-941-governance"
_L09_COMMISSIONING_CONTROLS_GOVERNANCE_FIXTURE_PATH = "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_replay_paper_evidence_matrix.py"
_L09_COMMISSIONING_CONTROLS_GOVERNANCE_FIXTURE_POSTIMAGE = ("M", "f548d459703a1c6a3e17bd756c48f967f1d58c7b")
L09_COMMISSIONING_CONTROLS_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS | frozenset({
    _L09_COMMISSIONING_CONTROLS_GOVERNANCE_FIXTURE_PATH,
})
_L09_COMMISSIONING_CONTROLS_BASE = "84c5c02a17befdf8260b8ea613b11300b99bf597"
_L09_COMMISSIONING_CONTROLS_BASE_TREE = "53ef1d851674987c495948d08d146d6eea0df1db"
_L09_COMMISSIONING_CONTROLS_GOVERNANCE_REGISTRY_BLOB = "a9f92694178eaa21e0177e72c06b2d0b733a8afa"
_L09_COMMISSIONING_CONTROLS_GOVERNANCE_CONTEXT_BLAKE2B = "98ec337746299f1c78a29f97a4d89d2517c0abebd1349b2d508b8eb4e507ec85"
L09_OWNER_INTEGRATION_BRANCH = "codex/l09-owner-integration"
L09_OWNER_INTEGRATION_GOVERNANCE_BRANCH = "codex/l09-owner-integration-governance"
L09_OWNER_INTEGRATION_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_OWNER_INTEGRATION_BASE = "e9c6fb69b4992d5c3f9fc55e1c2793ca5676aa77"
_L09_OWNER_INTEGRATION_BASE_TREE = "ba43b6257e7dd20fd60aa2f8bdf01e5b5b71caec"
_L09_OWNER_INTEGRATION_GOVERNANCE_REGISTRY_BLOB = "6d26ef04919464d20e9a9574e8acd7b3b80e2537"
_L09_OWNER_INTEGRATION_GOVERNANCE_CONTEXT_BLAKE2B = "6df5d6ec47b6a7b77c19acb5f9eccb9e712f43abd83980390c8ac81521d724b2"
L09_BOTTOMA_HELLO_BRANCH = "codex/l09-bottoma-hello"
L09_BOTTOMA_HELLO_GOVERNANCE_BRANCH = "codex/l09-bottoma-hello-governance"
L09_BOTTOMA_HELLO_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_BOTTOMA_HELLO_BASE = "933dde18992441f3c2abdfafef52a70a2dd97f21"
_L09_BOTTOMA_HELLO_BASE_TREE = "9ffec8047e3fba47cc8c9d65ba99e2c848f6a337"
_L09_BOTTOMA_HELLO_GOVERNANCE_REGISTRY_BLOB = "021d2f1ba9215ec0dc515744c0ab4ed4bc0e9651"
_L09_BOTTOMA_HELLO_GOVERNANCE_CONTEXT_BLAKE2B = "5110be82be1840226645133d6791b98044c84807b953731c4dd5c9fadbd0ea44"
L09_DEDICATED_OFFLINE_BRANCH = "codex/l09-dedicated-offline"
L09_DEDICATED_OFFLINE_GOVERNANCE_BRANCH = "codex/l09-dedicated-offline-governance"
L09_DEDICATED_OFFLINE_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_DEDICATED_OFFLINE_BASE = "fe8a5b65293d26dccc11ed11ebc978e755da80ed"
_L09_DEDICATED_OFFLINE_BASE_TREE = "efa6b72e2a501ed943ef5670de45a89315167518"
_L09_DEDICATED_OFFLINE_GOVERNANCE_REGISTRY_BLOB = "fa42b9efbfc0a9858eca5a948c1a3837855baea7"
_L09_DEDICATED_OFFLINE_GOVERNANCE_CONTEXT_BLAKE2B = "54569747874a1c0c2c45235ce11291edfbdf3a286b83e53bb1472f165ea3d1d3"
L09_TREASURY_DESKTOP_973_BRANCH = "codex/l09-treasury-desktop-973"
L09_TREASURY_DESKTOP_973_GOVERNANCE_BRANCH = "codex/l09-treasury-desktop-973-governance"
L09_TREASURY_DESKTOP_973_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_TREASURY_DESKTOP_973_BASE = "03a12f6b8b67b3eddcde8f3dae675e5ad7027ef1"
_L09_TREASURY_DESKTOP_973_BASE_TREE = "b1bcf51d0cccb1c12c0710fe4e92d797f3d0c715"
_L09_TREASURY_DESKTOP_973_GOVERNANCE_REGISTRY_BLOB = "3104f1e80a2d71ce3775387d15ec79461ec4459e"
_L09_TREASURY_DESKTOP_973_GOVERNANCE_CONTEXT_BLAKE2B = "59a714929c990e1bdbf6999d5efb9043cca4f3a8512109461a57ab77028d257f"
L09_LP08_MATH06_969_BRANCH = "codex/l09-lp08-equal-later-968"
L09_LP08_MATH06_969_GOVERNANCE_BRANCH = "codex/l09-lp08-math06-969-governance"
L09_LP08_MATH06_969_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_LP08_MATH06_969_BASE = "d21b4008cb11a919b7bf4d23adddf9e1af0d8282"
_L09_LP08_MATH06_969_BASE_TREE = "b0924754b870f55c67b2a4b648bbc1faf4c7dc85"
_L09_LP08_MATH06_969_GOVERNANCE_REGISTRY_BLOB = "7b7e4f845ceff8526b8189cb01b3e29f6314dd93"
_L09_LP08_MATH06_969_GOVERNANCE_CONTEXT_BLAKE2B = "a1c5916e4e3dc74736da9e95cd908077af8baf447de35f3224dfa1302be927d8"
L09_TREASURY_PAIR_964_BRANCH = "codex/l09-treasury-pair-964"
L09_TREASURY_PAIR_964_GOVERNANCE_BRANCH = "codex/l09-treasury-pair-964-governance"
L09_TREASURY_PAIR_964_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_TREASURY_PAIR_964_BASE = "0c5759b58221693ef01de39f573bc1a9b24cf18d"
_L09_TREASURY_PAIR_964_BASE_TREE = "ab1b9711ea643e73cb0577829b6793970eddeb62"
_L09_TREASURY_PAIR_964_GOVERNANCE_REGISTRY_BLOB = "e599de307f67c4c5c4d2e80c649bf0b1e9e13daa"
_L09_TREASURY_PAIR_964_GOVERNANCE_CONTEXT_BLAKE2B = "c494be2936b8e6b4e1f0bc4e54cc7c004d7cbaceaaa3718a647abebde69f202e"
L09_DEDICATED_OFFLINE_959_BRANCH = "codex/l09-dedicated-offline-959"
L09_DEDICATED_OFFLINE_959_GOVERNANCE_BRANCH = "codex/l09-dedicated-offline-959-governance"
L09_DEDICATED_OFFLINE_959_GOVERNANCE_PATHS = L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS
_L09_DEDICATED_OFFLINE_959_BASE = "ba150357e55d1a6749a664525b69f5ead803f528"
_L09_DEDICATED_OFFLINE_959_BASE_TREE = "17c6b620ca059e969d3ae4e8b33d3df97d1e8128"
_L09_DEDICATED_OFFLINE_959_GOVERNANCE_REGISTRY_BLOB = "4d58c3f5854cae04b5e42ab19a8da64e839d534e"
_L09_DEDICATED_OFFLINE_959_GOVERNANCE_CONTEXT_BLAKE2B = "0bbeee364ef2c4ccf73d55680a49ff0c8de2846213083cf023017a13cb53161c"
_L09_PAIRED_GOVERNANCE = {
    L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_BRANCH: (
        _L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_BASE, _L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_BASE_TREE,
        L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_PATHS, _L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_REGISTRY_BLOB,
        "_L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_CONTEXT_BLAKE2B", _L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_CONTEXT_BLAKE2B,
    ),
    L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_BRANCH: (
        _L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_BASE, _L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_BASE_TREE,
        L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_PATHS, _L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_REGISTRY_BLOB,
        "_L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_CONTEXT_BLAKE2B",
        _L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_BRANCH: (
        _L09_OWNER_ENROLLMENT_DIAGNOSTIC_BASE, _L09_OWNER_ENROLLMENT_DIAGNOSTIC_BASE_TREE,
        L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_PATHS, _L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_REGISTRY_BLOB,
        "_L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_CONTEXT_BLAKE2B",
        _L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_BRANCH: (
        _L09_TREASURY_OWNER_ACTION_924_BASE, _L09_TREASURY_OWNER_ACTION_924_BASE_TREE, L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_PATHS,
        _L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_REGISTRY_BLOB,
        "_L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_CONTEXT_BLAKE2B", _L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_TREASURY_OWNER_ACTION_GOVERNANCE_BRANCH: (
        _L09_TREASURY_OWNER_ACTION_BASE, _L09_TREASURY_OWNER_ACTION_BASE_TREE, L09_TREASURY_OWNER_ACTION_GOVERNANCE_PATHS,
        _L09_TREASURY_OWNER_ACTION_GOVERNANCE_REGISTRY_BLOB,
        "_L09_TREASURY_OWNER_ACTION_GOVERNANCE_CONTEXT_BLAKE2B", _L09_TREASURY_OWNER_ACTION_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_TREASURY_REHEARSAL_928_GOVERNANCE_BRANCH: (
        _L09_TREASURY_REHEARSAL_928_BASE, _L09_TREASURY_REHEARSAL_928_BASE_TREE,
        L09_TREASURY_REHEARSAL_928_GOVERNANCE_PATHS, _L09_TREASURY_REHEARSAL_928_GOVERNANCE_REGISTRY_BLOB,
        "_L09_TREASURY_REHEARSAL_928_GOVERNANCE_CONTEXT_BLAKE2B", _L09_TREASURY_REHEARSAL_928_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_TREASURY_STATION_932_GOVERNANCE_BRANCH: (
        _L09_TREASURY_STATION_932_BASE, _L09_TREASURY_STATION_932_BASE_TREE,
        L09_TREASURY_STATION_932_GOVERNANCE_PATHS, _L09_TREASURY_STATION_932_GOVERNANCE_REGISTRY_BLOB,
        "_L09_TREASURY_STATION_932_GOVERNANCE_CONTEXT_BLAKE2B", _L09_TREASURY_STATION_932_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_TREASURY_EXPIRY_GOVERNANCE_BRANCH: (
        _L09_TREASURY_EXPIRY_BASE, _L09_TREASURY_EXPIRY_BASE_TREE,
        L09_TREASURY_EXPIRY_GOVERNANCE_PATHS, _L09_TREASURY_EXPIRY_GOVERNANCE_REGISTRY_BLOB,
        "_L09_TREASURY_EXPIRY_GOVERNANCE_CONTEXT_BLAKE2B", _L09_TREASURY_EXPIRY_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_COMMISSIONING_CONTROLS_GOVERNANCE_BRANCH: (
        _L09_COMMISSIONING_CONTROLS_BASE, _L09_COMMISSIONING_CONTROLS_BASE_TREE,
        L09_COMMISSIONING_CONTROLS_GOVERNANCE_PATHS, _L09_COMMISSIONING_CONTROLS_GOVERNANCE_REGISTRY_BLOB,
        "_L09_COMMISSIONING_CONTROLS_GOVERNANCE_CONTEXT_BLAKE2B", _L09_COMMISSIONING_CONTROLS_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_OWNER_INTEGRATION_GOVERNANCE_BRANCH: (
        _L09_OWNER_INTEGRATION_BASE, _L09_OWNER_INTEGRATION_BASE_TREE,
        L09_OWNER_INTEGRATION_GOVERNANCE_PATHS, _L09_OWNER_INTEGRATION_GOVERNANCE_REGISTRY_BLOB,
        "_L09_OWNER_INTEGRATION_GOVERNANCE_CONTEXT_BLAKE2B", _L09_OWNER_INTEGRATION_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_BOTTOMA_HELLO_GOVERNANCE_BRANCH: (
        _L09_BOTTOMA_HELLO_BASE, _L09_BOTTOMA_HELLO_BASE_TREE,
        L09_BOTTOMA_HELLO_GOVERNANCE_PATHS, _L09_BOTTOMA_HELLO_GOVERNANCE_REGISTRY_BLOB,
        "_L09_BOTTOMA_HELLO_GOVERNANCE_CONTEXT_BLAKE2B", _L09_BOTTOMA_HELLO_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_DEDICATED_OFFLINE_GOVERNANCE_BRANCH: (
        _L09_DEDICATED_OFFLINE_BASE, _L09_DEDICATED_OFFLINE_BASE_TREE,
        L09_DEDICATED_OFFLINE_GOVERNANCE_PATHS, _L09_DEDICATED_OFFLINE_GOVERNANCE_REGISTRY_BLOB,
        "_L09_DEDICATED_OFFLINE_GOVERNANCE_CONTEXT_BLAKE2B", _L09_DEDICATED_OFFLINE_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_TREASURY_DESKTOP_973_GOVERNANCE_BRANCH: (
        _L09_TREASURY_DESKTOP_973_BASE, _L09_TREASURY_DESKTOP_973_BASE_TREE,
        L09_TREASURY_DESKTOP_973_GOVERNANCE_PATHS, _L09_TREASURY_DESKTOP_973_GOVERNANCE_REGISTRY_BLOB,
        "_L09_TREASURY_DESKTOP_973_GOVERNANCE_CONTEXT_BLAKE2B", _L09_TREASURY_DESKTOP_973_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_LP08_MATH06_969_GOVERNANCE_BRANCH: (
        _L09_LP08_MATH06_969_BASE, _L09_LP08_MATH06_969_BASE_TREE,
        L09_LP08_MATH06_969_GOVERNANCE_PATHS, _L09_LP08_MATH06_969_GOVERNANCE_REGISTRY_BLOB,
        "_L09_LP08_MATH06_969_GOVERNANCE_CONTEXT_BLAKE2B", _L09_LP08_MATH06_969_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_TREASURY_PAIR_964_GOVERNANCE_BRANCH: (
        _L09_TREASURY_PAIR_964_BASE, _L09_TREASURY_PAIR_964_BASE_TREE,
        L09_TREASURY_PAIR_964_GOVERNANCE_PATHS, _L09_TREASURY_PAIR_964_GOVERNANCE_REGISTRY_BLOB,
        "_L09_TREASURY_PAIR_964_GOVERNANCE_CONTEXT_BLAKE2B", _L09_TREASURY_PAIR_964_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_DEDICATED_OFFLINE_959_GOVERNANCE_BRANCH: (
        _L09_DEDICATED_OFFLINE_959_BASE, _L09_DEDICATED_OFFLINE_959_BASE_TREE,
        L09_DEDICATED_OFFLINE_959_GOVERNANCE_PATHS, _L09_DEDICATED_OFFLINE_959_GOVERNANCE_REGISTRY_BLOB,
        "_L09_DEDICATED_OFFLINE_959_GOVERNANCE_CONTEXT_BLAKE2B", _L09_DEDICATED_OFFLINE_959_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_SYNTHETIC_HANDOFF_GOVERNANCE_BRANCH: (
        _L09_SYNTHETIC_BASE, _L09_SYNTHETIC_BASE_TREE, L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS,
        _L09_SYNTHETIC_GOVERNANCE_REGISTRY_BLOB,
        "_L09_SYNTHETIC_GOVERNANCE_CONTEXT_BLAKE2B", _L09_SYNTHETIC_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
    L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_BRANCH: (
        _L09_WINDOWS_BOOTSTRAP_REPAIR_BASE, _L09_WINDOWS_BOOTSTRAP_REPAIR_BASE_TREE,
        L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_PATHS, _L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_REGISTRY_BLOB,
        "_L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_CONTEXT_BLAKE2B", _L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_CONTEXT_BLAKE2B,
    ),
}
_L09_PAIRED_PRODUCT_GOVERNANCE = {
    L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_BRANCH: L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_BRANCH,
    L09_OWNER_ENROLLMENT_DIAGNOSTIC_BRANCH: L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_BRANCH,
    L09_TREASURY_OWNER_ACTION_923_BRANCH: L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_BRANCH,
    L09_TREASURY_OWNER_ACTION_BRANCH: L09_TREASURY_OWNER_ACTION_GOVERNANCE_BRANCH,
    L09_TREASURY_REHEARSAL_928_BRANCH: L09_TREASURY_REHEARSAL_928_GOVERNANCE_BRANCH,
    L09_TREASURY_STATION_932_BRANCH: L09_TREASURY_STATION_932_GOVERNANCE_BRANCH,
    L09_TREASURY_EXPIRY_BRANCH: L09_TREASURY_EXPIRY_GOVERNANCE_BRANCH,
    L09_COMMISSIONING_CONTROLS_BRANCH: L09_COMMISSIONING_CONTROLS_GOVERNANCE_BRANCH,
    L09_OWNER_INTEGRATION_BRANCH: L09_OWNER_INTEGRATION_GOVERNANCE_BRANCH,
    L09_BOTTOMA_HELLO_BRANCH: L09_BOTTOMA_HELLO_GOVERNANCE_BRANCH,
    L09_DEDICATED_OFFLINE_BRANCH: L09_DEDICATED_OFFLINE_GOVERNANCE_BRANCH,
    L09_TREASURY_DESKTOP_973_BRANCH: L09_TREASURY_DESKTOP_973_GOVERNANCE_BRANCH,
    L09_LP08_MATH06_969_BRANCH: L09_LP08_MATH06_969_GOVERNANCE_BRANCH,
    L09_TREASURY_PAIR_964_BRANCH: L09_TREASURY_PAIR_964_GOVERNANCE_BRANCH,
    L09_DEDICATED_OFFLINE_959_BRANCH: L09_DEDICATED_OFFLINE_959_GOVERNANCE_BRANCH,
    L09_SYNTHETIC_HANDOFF_BRANCH: L09_SYNTHETIC_HANDOFF_GOVERNANCE_BRANCH,
    L09_WINDOWS_BOOTSTRAP_REPAIR_BRANCH: L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_BRANCH,
}
_L09_SINGLE_PARENT_BRANCHES = frozenset({
    L09_TREASURY_RECEIVER_GOVERNANCE_BRANCH, *_L09_PAIRED_GOVERNANCE, *_L09_PAIRED_PRODUCT_GOVERNANCE,
})
L09_TREASURY_RECEIVER_SCOPE_BRANCHES = frozenset({L09_TREASURY_RECEIVER_BRANCH, *_L09_SINGLE_PARENT_BRANCHES})
_L09_RECEIVER_GOVERNANCE_CONTEXT_BLAKE2B = "8708667ce4b12d342d8f75b7d74f159cacbccf5a459ae5da1bca3a8da9467b46"
_L09_RECEIVER_GOVERNANCE_POSTIMAGES = {
    "src/qtt/service/owner_source_use_windows.py": ("M", "fe8bfd98842a5ec908e494fed0b4a25a2917570f"),
    "tests/fail_closed/test_fail_closed_guards.py": ("M", "240853525a4287722280fa16538ba2cd08b52e41"),
    "tests/source_evidence/test_source_fact_binding_connector_semantic_readiness_static.py": ("M", "49866137e7493d4d4c032ebf9e141500dbc39812"),
    "tests/tools/test_validate_idempotence_runtime_containment.py": ("M", "42ef84179941636dfb89f675034da4151756ea7d"),
    "tools/independent_validate_qku_computation_control_plane_security.py": ("M", "d79bff10d6707956b14c9ea748c7c02401a761b2"),
    "tools/validate_no_runtime_artifacts.py": ("M", "84425fa36875b17b5d17bd75c9fa884cab4fe98c"),
    "tools/validate_source_fact_binding_connector_semantic_readiness_static.py": ("M", "d3fb7e0c3d539f99f211c30c696658bac478fe15"),
    "tools/validation_scope_registry.py": ("M", "c523b1b56148486eb5a51bdc457b897d94f23939"),
}
L09_TREASURY_RECEIVER_GOVERNANCE_PATHS = frozenset(
    {_G1_GOVERNANCE_CONTEXT_PATH, *_L09_RECEIVER_GOVERNANCE_POSTIMAGES}
)
EXACT_SCOPE_LAUNCH_BRANCHES = frozenset(
    {
        S1_LP03_EVIDENCE_PLATFORM_RESTART_BRANCH,
        S1_LP04_PROBABILITY_MODEL_BRANCH,
        S1_LP05_EXECUTION_SCIENCE_BRANCH,
        S1_LP06_PORTFOLIO_ECONOMICS_BRANCH,
        S1_LP07_GROUNDED_LLM_BRANCH,
        S1_LP08_BOUNDED_RESEARCH_BRANCH,
        G1_TREASURY_NO_LLM_QUALIFICATION_BRANCH,
        G1_TREASURY_VALIDATION_GOVERNANCE_BRANCH,
        *L09_TREASURY_RECEIVER_SCOPE_BRANCHES,
    }
)
S1_PLUGIN_PACKAGE_CURRENTIZATION_BRANCH = (
    "s1-plugin-package-currentization-01"
)
F12_EXACT_TIME_COMPOSITION_BRANCH = "f12-exact-time-composition"
F14_PRIVATE_EVIDENCE_JOIN_BRANCH = "f14-private-evidence-join"

F13_PRIVATE_CLOCK_STORAGE_REPLAY_BRANCH = "f13-private-clock-storage-replay"
ENGVR_IMPLEMENTATION_BRANCH = (
    "hardening/eng-validation-reliability-windows-text-integrity"
)
ENGVR_NORMAL_CHANGED_PATHS = frozenset(
    {
        ".gitattributes",
        "tools/validation_reliability.py",
        "tools/run_validation_gates.py",
        "tools/run_pytest_fresh_basetemp.py",
        "tools/validate_idempotence_runtime_containment.py",
        "tools/ci_branch_context.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/fail_closed/test_pytest_fresh_basetemp_helper.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_validate_repair_pr_changed_file_scope.py",
    }
)
ENGVR_TRIGGERED_CONDITIONAL_CHANGED_PATHS = frozenset(
    {
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
ENGVR_CHANGED_PATHS = frozenset(
    (*ENGVR_NORMAL_CHANGED_PATHS, *ENGVR_TRIGGERED_CONDITIONAL_CHANGED_PATHS)
)
OWNER_AUTHORIZED_VALIDATION_BRANCHES = frozenset(
    {
        "agent/st12a-contract-envelope",
        "agent/st12b-contextual-computability-v3",
        "agent/st12c-deterministic-receipts-accounting-v1",
        "agent/st12e-capability-guard",
        "agent/st12d-mode-snapshot-boundary",
        "agent/st12f-evidence-model-risk-v1",
        "agent/st12g-existing-owner-projections-v2",
        ST12H_IMPLEMENTATION_BRANCH,
        S1_LAUNCH_GRAPH_IMPLEMENTATION_BRANCH,
        S1_PIT_DATA_PHASE_A_01_IMPLEMENTATION_BRANCH,
        S1_KALSHI_FEE_ROUNDING_CASHFLOW_BRANCH,
        S1_KALSHI_QUADRATIC_TAKER_INPUTS_BRANCH,
        S1_KALSHI_SERIES_FEE_CANDIDATES_BRANCH,
        S1_KALSHI_MARKET_SERIES_LINK_BRANCH,
        S1_KALSHI_OBSERVED_FEE_COHORT_BRANCH,
        S1_KALSHI_SCENARIO_BOOTSTRAP_BRANCH,
        S1_SOURCE_USE_CUSTODY_BRANCH,
        S1_KALSHI_SOURCE_USE_ADMISSION_BRANCH,
        S1_KALSHI_SCHEDULED_FEE_SCENARIO_BRANCH,
        S1_LP02_SELECTED_DATA_INTEGRATION_BRANCH,
        S1_LP03_EVIDENCE_PLATFORM_RESTART_BRANCH,
        S1_LP04_PROBABILITY_MODEL_BRANCH,
        S1_LP05_EXECUTION_SCIENCE_BRANCH,
        S1_LP06_PORTFOLIO_ECONOMICS_BRANCH,
        S1_LP07_GROUNDED_LLM_BRANCH,
        S1_LP08_BOUNDED_RESEARCH_BRANCH,
        G1_TREASURY_NO_LLM_QUALIFICATION_BRANCH,
        S1_PLUGIN_PACKAGE_CURRENTIZATION_BRANCH,
        F12_EXACT_TIME_COMPOSITION_BRANCH,
        F13_PRIVATE_CLOCK_STORAGE_REPLAY_BRANCH,
        F14_PRIVATE_EVIDENCE_JOIN_BRANCH,
        ENGVR_IMPLEMENTATION_BRANCH,
        ST12_ARCHITECTURE_ORACLE_PREREQUISITE_REPAIR_BRANCH,
        ST12_INHERITED_MATH_ROW_RECEIPT_REPAIR_BRANCH,
    }
)
IDEMPOTENCE_RUNTIME_CONTAINMENT_HARDENING_BRANCH = (
    "hardening/all-idempotence-runtime-containment-audit"
)
IDEMPOTENCE_RUNTIME_CONTAINMENT_HARDENING_CHANGED_PATHS = frozenset(
    {
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/global_debug/test_grand_global_debug_logical_consistency_audit.py",
        "tests/stage1_prediction_markets/"
        "pr163_c_pretrade_infrastructure_rejection_remediation/"
        "test_pr163_c_repeat_run_determinism.py",
        "tests/stage1_prediction_markets/"
        "pr164_review_provenance_qku_canonical_coverage_audit/"
        "test_pr164_repeat_run_determinism.py",
        "tests/stage1_prediction_markets/"
        "pr166_sm_score_memory_refresh_from_pr166_s_results/"
        "test_pr166_sm_idempotence.py",
        "tests/tools/fixtures/idempotence_runtime_containment_inventory.json",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "src/qtt/stage1_prediction_markets/"
        "grand_global_debug_logical_consistency_audit/report.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validate_idempotence_runtime_containment.py",
        "tools/validation_inventory.py",
    }
)
EXPLICIT_DOWNSTREAM_REPAIR_BRANCH_PR_NUMBERS = {
    "repair-pr153r-redo-report-determinism": 153,
    PR152_HELPER_CLI_TEMP_REPO_GIT_STATUS_REPAIR_BRANCH: 152,
    "repair/pr153s-source-value-capture-closure-classifier": 153,
    "pr154-atomicrows-parameter-default-value-materialization-gate": 154,
    "repair/pr154-post-merge-pytest-context-hygiene": 154,
    "pr155-agent-consumable-parameter-default-registry": 155,
    "pr156-agent-default-binding-universal-intake-gate": 156,
    "pr157-pr154-atomicrows-fillpath-owner-agent-bridge": 157,
    "pr158-owner-response-atomicrows-selection-readiness-bridge": 158,
    "pr159-official-source-retry-atomicrows-source-completion-bridge": 159,
    "pr159r-exact-source-locator-value-unit-capture": 159,
    "pr159s-open-source-intelligence-candidate-completion": 159,
    PR159R_BRANCH_CONTEXT_REPAIR_BRANCH: 159,
    PR159R_DETACHED_HEAD_REPAIR_BRANCH: 159,
    PR159S_BRANCH_CONTEXT_REPAIR_BRANCH: 159,
    "pr160-pr154-split-reclassification-route-closure-bridge": 160,
    PR160_MAIN_ANCESTRY_REPAIR_BRANCH: 160,
    PR160_MAIN_PUSH_BRANCH_CONTEXT_REPAIR_BRANCH: 160,
    "pr161a-atomicrows-pr154-value-state-materialization-bridge": 161,
    "repair/pr161a-atomicrows-pr154-value-state-materialization-bridge": 161,
    "pr161b-master-plan-residual-candidate-coverage-assimilation-bridge": 161,
    "repair/pr161b-master-plan-residual-candidate-coverage-assimilation-bridge": 161,
    "pr161c-qku-residual-candidate-assimilation-fill-campaign": 161,
    "pr161d-qku-candidate-quality-scoring-replay-paper-prioritization": 161,
    "pr161e-replay-paper-outcome-capture-scenario-learning-bridge": 161,
    "pr161f-replay-paper-executor-input-run-artifact-generation": 161,
    "pr162-safe-nonlive-replay-paper-executor-data-adapter-quantum-forward-bridge": 162,
    "pr162a-safe-repo-local-nonlive-dataset-materialization-authority-gate": 162,
    "pr162b-qku-formula-algorithm-solver-market-scope-materialization": 162,
    "pr162c-multisource-safe-nonlive-dataset-executable-qku-strict-coverage": 162,
    "pr162d-aggressive-qku-candidate-materialization-agent-routing": 162,
    "pr162d-r1-external-formula-data-quantum-acquisition-expansion": 162,
    "pr162r-a-replay-paper-executability-classification-audit": 162,
    "pr162d-r2a-real-computable-formulations-redo": 162,
    "pr162r-generic-replay-paper-adapter-rerun": 162,
    "pr162r-b-replay-paper-data-binding-completion": 162,
    "pr163-generic-paper-adapter-capture-framework": 163,
    "pr163-b-paired-replay-paper-concurrent-executor": 163,
    "pr163-c-pretrade-infrastructure-rejection-remediation": 163,
    PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH: 163,
    "pr164-review-provenance-qku-canonical-coverage-audit": 164,
    "pr165-evidence-backed-scoring-ranking": 165,
    "pr165-b-condition-scoped-negative-memory": 165,
    "pr165-c-replay-paper-memory-consumer-integration": 165,
    "pr165-d-scenario-qku-combination-selection": 165,
    "pr166-sf-r2-targeted-conversion-repair-retest": 166,
    "pr166-sm3-score-memory-refresh-v3": 166,
    PR166_SM2_BOUNDED_IDEMPOTENCE_CI_REPAIR_BRANCH: 166,
}
EXPLICIT_DOWNSTREAM_REPAIR_BRANCH_CONTEXT_ALLOWANCES = {
    159: frozenset({PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH}),
    160: frozenset({PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH}),
    161: frozenset({PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH}),
}
PR152_CURRENTIZATION_AFTER_FASTFAIL_MERGE_CHANGED_PATHS = frozenset(
    {
        ".github/workflows/qtt_validation.yml",
        "src/qtt/stage1_prediction_markets/"
        "grand_global_debug_logical_consistency_audit/constants.py",
        "src/qtt/stage1_prediction_markets/"
        "grand_global_debug_logical_consistency_audit/report.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/global_debug/test_grand_global_debug_logical_consistency_audit.py",
        "tools/ci_branch_context.py",
    }
)
PR159_BRANCH = "pr159-official-source-retry-atomicrows-source-completion-bridge"
PR159_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR159_",
    "src/qtt/stage1_prediction_markets/pr159_official_source_completion_bridge/",
    "tests/stage1_prediction_markets/pr159_official_source_completion_bridge/",
)
PR160_BRANCH = "pr160-pr154-split-reclassification-route-closure-bridge"
PR160_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR160_",
    "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/",
    "tests/stage1_prediction_markets/pr160_split_reclassification_route_closure/",
)
PR160_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/validate_pr160_split_reclassification_route_closure.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR161A_BRANCH = "pr161a-atomicrows-pr154-value-state-materialization-bridge"
PR161A_REPAIR_BRANCH = "repair/pr161a-atomicrows-pr154-value-state-materialization-bridge"
PR161A_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR161A_",
    "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/",
    "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/schemas/pr161a_",
    "tests/stage1_prediction_markets/atomicrows_pr154_value_state/",
)
PR161A_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/__init__.py",
        "tools/build_pr161a_atomicrows_pr154_value_state_materialization.py",
        "tools/validate_pr161a_atomicrows_pr154_value_state_materialization.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
    }
)
PR161B_BRANCH = "pr161b-master-plan-residual-candidate-coverage-assimilation-bridge"
PR161B_REPAIR_BRANCH = "repair/pr161b-master-plan-residual-candidate-coverage-assimilation-bridge"
PR161B_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR161B_",
    "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/",
    "tests/stage1_prediction_markets/master_plan_residual_candidate_coverage/",
)
PR161B_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr161b_master_plan_residual_candidate_coverage.py",
        "tools/validate_pr161b_master_plan_residual_candidate_coverage.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
    }
)
PR161C_BRANCH = "pr161c-qku-residual-candidate-assimilation-fill-campaign"
PR161C_GENERATED_REPORT_FILENAMES = (
    "PR161C_QKU_RESIDUAL_ASSIMILATION_PREFLIGHT_RECEIPT.report.json",
    "PR161C_PR161APrimaryEntityDiagnostic.report.json",
    "PR161C_PR161AFieldValueFacetDiagnostic.report.json",
    "PR161C_PR161BQueueDiagnostic.report.json",
    "PR161C_PR161BToPR161AFieldCoverageDiagnostic.report.json",
    "PR161C_QKUSupplementalArtifactScout.report.json",
    "PR161C_QKUResidualTypeBreakdown.report.json",
    "PR161C_QKUResidualDiagnosticJustification.report.json",
    "PR161C_QKUFillLaneBreakdown.report.json",
    "PR161C_QKUAuthorityAndProvenanceBreakdown.report.json",
    "PR161C_QKUAgentAndWorkflowBreakdown.report.json",
    "PR161C_QKUMarketBreakdown.report.json",
    "PR161C_QKULaunchStageBreakdown.report.json",
    "PR161C_QKUClassicalQuantumHybridBreakdown.report.json",
    "PR161C_QKU9360PrimaryMaterializationRegistry.report.json",
    "PR161C_QKU22625FieldValueFacetLinkage.report.json",
    "PR161C_QKUExpandedRecordAccounting.report.json",
    "PR161C_QKUDefaultMaterializationCoverage.report.json",
    "PR161C_QKUNumericDefaultMaterialization.report.json",
    "PR161C_QKUFormulaDefaultMaterialization.report.json",
    "PR161C_QKUAlgorithmConfigMaterialization.report.json",
    "PR161C_QKUOptimizerDefaultMaterialization.report.json",
    "PR161C_QKUOwnerFallbackDefaultMaterialization.report.json",
    "PR161C_QKUOnlineSourceMaterialization.report.json",
    "PR161C_QKUAgentLaunchReadinessMaterialization.report.json",
    "PR161C_QKUCanonicalRegistry.report.json",
    "PR161C_QKUAliasMap.report.json",
    "PR161C_QKUTypeTaxonomy.report.json",
    "PR161C_QKUResidualAssimilationRegistry.report.json",
    "PR161C_QKUResidualAssimilationDelta.report.json",
    "PR161C_QKUFormulaAlgorithmAssimilation.report.json",
    "PR161C_QKUParameterRangeAssimilation.report.json",
    "PR161C_QKUQuantumAssimilation.report.json",
    "PR161C_QKUQuantumResidualTrace.report.json",
    "PR161C_QKUClassicalHybridAssimilation.report.json",
    "PR161C_QKUReplayPaperRouteBridge.report.json",
    "PR161C_QKUAgentConsumptionBridge.report.json",
    "PR161C_QKUUpstreamDownstreamTraceability.report.json",
    "PR161C_QKUWorkflowProcessBridge.report.json",
    "PR161C_QKUDownstreamPRFileBridge.report.json",
    "PR161C_QKUOrchestrationCompleteness.report.json",
    "PR161C_QKUOrchestrationGraph.report.json",
    "PR161C_QKUOrchestrationGraphEdges.report.json",
    "PR161C_QKUOrchestrationGraphCompleteness.report.json",
    "PR161C_QKUGraphQualityMetrics.report.json",
    "PR161C_QKUIsolatedNodeAudit.report.json",
    "PR161C_QKUSourceUpgradeQueue.report.json",
    "PR161C_QKUOnlineScoutQueue.report.json",
    "PR161C_QKUSourceIntakeAcceptancePolicy.report.json",
    "PR161C_QKUOnlineRetrievalAudit.report.json",
    "PR161C_QKUMasterInventoryBridge.report.json",
    "PR161C_QKUAtomicRowsCompatibilityBridge.report.json",
    "PR161C_QKUPR154CompatibilityBridge.report.json",
    "PR161C_QKUMarketClassificationInventory.report.json",
    "PR161C_QKULaunchStageClassification.report.json",
    "PR161C_QKUClassicalQuantumHybridInventory.report.json",
    "PR161C_QKUAlgorithmFormulaStrategyInventory.report.json",
    "PR161C_QKUQuantumForwardOptimizationInventory.report.json",
    "PR161C_QKUAgentRetrievalIndex.report.json",
    "PR161C_QKUStage1PredictionMarketRetrievalIndex.report.json",
    "PR161C_QKUStage1Day1LaunchPrepIndex.report.json",
    "PR161C_QKUCrossMarketReuseIndex.report.json",
    "PR161C_QKURangeOptimizerMaterializationAudit.report.json",
    "PR161C_QKUFallbackDefaultExhaustionAudit.report.json",
    "PR161C_QKUFinalAssimilationSummary.report.json",
    "PR161C_ForbiddenAuthorityScan.report.json",
    "PR161C_NoScatteredHardcodedAuthorityAudit.report.json",
    "PR161C_QKUReportShardManifest.report.json",
    "PR161C_BranchContextAndDeterministicAudit.report.json",
)
PR161C_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/pr161c_qku_report_shards/",
    "src/qtt/stage1_prediction_markets/qku_residual_candidate_assimilation/",
    "tests/stage1_prediction_markets/qku_residual_candidate_assimilation/",
)
PR161C_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr161c_qku_residual_candidate_assimilation.py",
        "tools/validate_pr161c_qku_residual_candidate_assimilation.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        *(
            f"docs/master_plan/generated/{filename}"
            for filename in PR161C_GENERATED_REPORT_FILENAMES
        ),
    }
)
PR161D_BRANCH = "pr161d-qku-candidate-quality-scoring-replay-paper-prioritization"
PR161D_GENERATED_REPORT_FILENAMES = (
    "PR161D_QKU_CANDIDATE_QUALITY_PREFLIGHT_RECEIPT.report.json",
    "PR161D_QKUOnlineSearchCapabilityReceipt.report.json",
    "PR161D_QKUQualityScoreRegistry.report.json",
    "PR161D_QKUScoreComponentBreakdown.report.json",
    "PR161D_QKUQualityLaneClassification.report.json",
    "PR161D_QKUReplayPaperPriorityQueue.report.json",
    "PR161D_QKUReplayPaperScenarioInputs.report.json",
    "PR161D_QKUOnlineEnrichmentClusterMap.report.json",
    "PR161D_QKUOnlineEnrichmentCoverage.report.json",
    "PR161D_QKUOnlineSourceCandidateRegistry.report.json",
    "PR161D_QKUQuantumPriorityQueue.report.json",
    "PR161D_QKUClassicalBaselinePriorityQueue.report.json",
    "PR161D_QKUHybridArbitrationPriorityQueue.report.json",
    "PR161D_QKUAtomicRowsPR154PriorityBridge.report.json",
    "PR161D_QKUAgentTaskQueue.report.json",
    "PR161D_QTTAgentRoleNetworkRegistry.report.json",
    "PR161D_QKUAgentGraphRoutingMatrix.report.json",
    "PR161D_QKUAgentLayerCoverage.report.json",
    "PR161D_QKUAgentRoleCoverageGaps.report.json",
    "PR161D_QKUStage1Day1PriorityIndex.report.json",
    "PR161D_QKUOwnerReviewQueue.report.json",
    "PR161D_QKUGraphConsumptionAudit.report.json",
    "PR161D_QKUScoringPolicyConsumptionAudit.report.json",
    "PR161D_QKUScenarioOutcomeMatrix.report.json",
    "PR161D_QKUOrderConditionScenarioRegistry.report.json",
    "PR161D_QKUCombinationCandidateRegistry.report.json",
    "PR161D_QKUCombinationScenarioMap.report.json",
    "PR161D_QKUCombinationReplayPaperPriorityQueue.report.json",
    "PR161D_QKUCombinationGenerationBoundedness.report.json",
    "PR161D_QKUMarketBundleActivationPolicy.report.json",
    "PR161D_QKUMarketBundleActivationDashboardOptions.report.json",
    "PR161D_QKUMarketBundleDormancyQueue.report.json",
    "PR161D_QKUMarketActiveBundleSet.report.json",
    "PR161D_QKUAgentRoleBundleSlice.report.json",
    "PR161D_QKUAgentRoleBundleReferenceFanout.report.json",
    "PR161D_QKUCategoryRankingRegistry.report.json",
    "PR161D_QKUCategoryTopListIndex.report.json",
    "PR161D_QKUCategoryRankingBreakdown.report.json",
    "PR161D_QKUFutureProfitabilityPatternFields.report.json",
    "PR161D_QKUResultBackedRankingSlots.report.json",
    "PR161D_QKUForbiddenAuthorityScan.report.json",
    "PR161D_NoScatteredHardcodedAuthorityAudit.report.json",
    "PR161D_ReportShardManifest.report.json",
    "PR161D_FinalSummary.report.json",
)
PR161D_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/pr161d_qku_candidate_quality_shards/",
    "src/qtt/stage1_prediction_markets/qku_candidate_quality_replay_paper_prioritization/",
    "tests/stage1_prediction_markets/qku_candidate_quality_replay_paper_prioritization/",
)
PR161D_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr161d_qku_candidate_quality_replay_paper_prioritization.py",
        "tools/validate_pr161d_qku_candidate_quality_replay_paper_prioritization.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        *(
            f"docs/master_plan/generated/{filename}"
            for filename in PR161D_GENERATED_REPORT_FILENAMES
        ),
    }
)
PR161E_BRANCH = "pr161e-replay-paper-outcome-capture-scenario-learning-bridge"
PR161E_GENERATED_REPORT_FILENAMES = (
    "PR161E_ReplayPaperOutcomeCapturePreflightReceipt.report.json",
    "PR161E_ReplayPaperResultArtifactDiscovery.report.json",
    "PR161E_ResultAuthenticityClassification.report.json",
    "PR161E_ReplayResultPacketValidation.report.json",
    "PR161E_PaperResultPacketValidation.report.json",
    "PR161E_ReplayPaperOutcomeCaptureRegistry.report.json",
    "PR161E_QKUBundleResultLedger.report.json",
    "PR161E_QKUReplayPaperProfitabilityLedger.report.json",
    "PR161E_QKUScenarioResultAttribution.report.json",
    "PR161E_QKUResultBackedRankingUpdateCandidates.report.json",
    "PR161E_QKUFutureProfitabilityPatternUpdateCandidates.report.json",
    "PR161E_QuantumClassicalHybridOutcomeComparison.report.json",
    "PR161E_AtomicRowsPR154ResultCompatibilityBridge.report.json",
    "PR161E_ResultConfidenceGate.report.json",
    "PR161E_OwnerReviewResultPromotionQueue.report.json",
    "PR161E_AgentOutcomeTaskQueue.report.json",
    "PR161E_OnlineMetricCandidateIntake.report.json",
    "PR161E_OpenIntakeCandidateBridge.report.json",
    "PR161E_MissingValueCandidateMaterialization.report.json",
    "PR161E_QKUGraphTraceabilityBridge.report.json",
    "PR161E_QKUCoverageAndOrphanAudit.report.json",
    "PR161E_ForbiddenAuthorityScan.report.json",
    "PR161E_NoScatteredHardcodedAuthorityAudit.report.json",
    "PR161E_SharedDictionary.report.json",
    "PR161E_ReportShardManifest.report.json",
    "PR161E_FinalSummary.report.json",
)
PR161E_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/pr161e_replay_paper_outcome_capture_shards/",
    "src/qtt/stage1_prediction_markets/replay_paper_outcome_capture_scenario_learning/",
    "tests/stage1_prediction_markets/replay_paper_outcome_capture_scenario_learning/",
)
PR161E_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr161e_replay_paper_outcome_capture_scenario_learning.py",
        "tools/validate_pr161e_replay_paper_outcome_capture_scenario_learning.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        *(
            f"docs/master_plan/generated/{filename}"
            for filename in PR161E_GENERATED_REPORT_FILENAMES
        ),
    }
)
PR161F_BRANCH = "pr161f-replay-paper-executor-input-run-artifact-generation"
PR161F_GENERATED_REPORT_FILENAMES = (
    "PR161F_ReplayPaperExecutorInputPreflightReceipt.report.json",
    "PR161F_ExecutorCapabilityDiscovery.report.json",
    "PR161F_HistoricalDataCandidateDiscovery.report.json",
    "PR161F_DatasetAuthorityClassification.report.json",
    "PR161F_ExecutorInputRegistry.report.json",
    "PR161F_ReplayRunRequestRegistry.report.json",
    "PR161F_PaperRunRequestRegistry.report.json",
    "PR161F_PairedReplayPaperRunPlan.report.json",
    "PR161F_RunArtifactEnvelopeRegistry.report.json",
    "PR161F_SyntheticSmokeRunArtifactRegistry.report.json",
    "PR161F_RealNonLiveRunArtifactRegistry.report.json",
    "PR161F_ResultPacketEmissionEligibilityGate.report.json",
    "PR161F_QuantumClassicalHybridRunPlan.report.json",
    "PR161F_AtomicRowsPR154RunCompatibilityBridge.report.json",
    "PR161F_AgentRunTaskQueue.report.json",
    "PR161F_OwnerReviewRunReadinessQueue.report.json",
    "PR161F_QKUEndToEndTraceabilityMatrix.report.json",
    "PR161F_QTTAgentWorkflowOrchestrationContract.report.json",
    "PR161F_QTTAgentRoleIOContract.report.json",
    "PR161F_QTTAgentHandoffMatrix.report.json",
    "PR161F_QTTAgentFailureResponseMatrix.report.json",
    "PR161F_QTTAgentTaskReceiptLedger.report.json",
    "PR161F_QTTAgentCommunicationProtocol.report.json",
    "PR161F_QTTAgentKPIReadinessBridge.report.json",
    "PR161F_QTTAgentRetryRerouteQuarantinePolicy.report.json",
    "PR161F_QTTAgentOwnerEscalationQueue.report.json",
    "PR161F_OnlineCandidateIntake.report.json",
    "PR161F_MissingValueCandidateMaterialization.report.json",
    "PR161F_QKUGraphTraceabilityBridge.report.json",
    "PR161F_ForbiddenAuthorityScan.report.json",
    "PR161F_NoScatteredHardcodedAuthorityAudit.report.json",
    "PR161F_SharedDictionary.report.json",
    "PR161F_ReportShardManifest.report.json",
    "PR161F_SizeAudit.report.json",
    "PR161F_FinalSummary.report.json",
)
PR161F_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/pr161f_replay_paper_executor_input_run_artifact_generation_shards/",
    "src/qtt/stage1_prediction_markets/replay_paper_executor_input_run_artifact_generation/",
    "tests/stage1_prediction_markets/replay_paper_executor_input_run_artifact_generation/",
)
PR161F_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr161f_replay_paper_executor_input_run_artifact_generation.py",
        "tools/validate_pr161f_replay_paper_executor_input_run_artifact_generation.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "src/qtt/stage1_prediction_markets/qku_residual_candidate_assimilation/validator.py",
        "src/qtt/stage1_prediction_markets/qku_candidate_quality_replay_paper_prioritization/validator.py",
        "src/qtt/stage1_prediction_markets/replay_paper_outcome_capture_scenario_learning/validator.py",
        *(
            f"docs/master_plan/generated/{filename}"
            for filename in PR161F_GENERATED_REPORT_FILENAMES
        ),
    }
)
PR162_BRANCH = "pr162-safe-nonlive-replay-paper-executor-data-adapter-quantum-forward-bridge"
PR162_GENERATED_REPORT_FILENAMES = (
    "PR162_FinalSummary.report.json",
    "PR162_SharedDictionary.report.json",
    "PR162_NonLiveDatasetDiscovery.report.json",
    "PR162_DataAuthorityAndProvenanceGate.report.json",
    "PR162_ReplayDataAdapterContract.report.json",
    "PR162_PaperDataAdapterContract.report.json",
    "PR162_AdapterCapabilityDiscovery.report.json",
    "PR162_SyntheticVsRealNonLiveSeparation.report.json",
    "PR162_RealNonLiveRunArtifactCandidateRegistry.report.json",
    "PR162_ResultPacketReadinessHandoffCandidate.report.json",
    "PR162_PR161EIngestionHandoffCandidate.report.json",
    "PR162_QKUArtifactCoverageBridge.report.json",
    "PR162_QTTAgentExecutorHandoffBridge.report.json",
    "PR162_QuantumClassicalHybridArtifactInputBridge.report.json",
    "PR162_ExternalCandidateIntakeRegistry.report.json",
    "PR162_ForbiddenAuthorityScan.report.json",
    "PR162_QKUQuantumExecutionReadinessBridge.report.json",
    "PR162_QKUQuantumProblemEncodingBlueprint.report.json",
    "PR162_QuantumParameterRangeCandidateRegistry.report.json",
    "PR162_QuantumBackendFitCandidateMatrix.report.json",
    "PR162_QuantumClassicalHybridComparatorBlueprint.report.json",
    "PR162_QuantumReplayPaperWorkOrderQueue.report.json",
    "PR162_QuantumLiveModeControlPlaneBridge.report.json",
    "PR162_QuantumLatencyLivePathReadinessBridge.report.json",
    "PR162_QKUQuantumDownstreamAgentRouteMatrix.report.json",
    "PR162_ReportShardManifest.report.json",
)
PR162_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/pr162_safe_nonlive_replay_paper_quantum_forward_shards/",
    "src/qtt/stage1_prediction_markets/nonlive_replay_paper_data_adapter_quantum_forward_bridge/",
    "tests/stage1_prediction_markets/nonlive_replay_paper_data_adapter_quantum_forward_bridge/",
)
PR162_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr162_safe_nonlive_replay_paper_data_adapter_quantum_forward_bridge.py",
        "tools/validate_pr162_safe_nonlive_replay_paper_data_adapter_quantum_forward_bridge.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        *(
            f"docs/master_plan/generated/{filename}"
            for filename in PR162_GENERATED_REPORT_FILENAMES
        ),
    }
)
PR162A_BRANCH = "pr162a-safe-repo-local-nonlive-dataset-materialization-authority-gate"
PR162A_GENERATED_REPORT_FILENAMES = (
    "PR162A_FinalSummary.report.json",
    "PR162A_SharedDictionary.report.json",
    "PR162A_SourceDiscoveryCandidateRegistry.report.json",
    "PR162A_FetchPlanAndOwnerMaterializationCommandQueue.report.json",
    "PR162A_DatasetMaterializationManifest.report.json",
    "PR162A_DatasetAuthorityGate.report.json",
    "PR162A_DatasetProvenanceAccessRightsLedger.report.json",
    "PR162A_DatasetSafetyAndForbiddenPathScan.report.json",
    "PR162A_DatasetLifecycleStateRegistry.report.json",
    "PR162A_DatasetSchemaNormalizationContract.report.json",
    "PR162A_NormalizedDatasetInventory.report.json",
    "PR162A_DataQualityLeakageAndTimeWindowAudit.report.json",
    "PR162A_MarketScenarioQKUMappingMatrix.report.json",
    "PR162A_PR161FRunPlanDatasetCoverageBridge.report.json",
    "PR162A_PR162AdapterRerunReadinessBridge.report.json",
    "PR162A_PR163ReadinessBlockerStatus.report.json",
    "PR162A_QuantumQKUDatasetFeatureBridge.report.json",
    "PR162A_QuantumFeatureMaterializationWorkOrderQueue.report.json",
    "PR162A_QTTAgentDatasetHandoffBridge.report.json",
    "PR162A_MissingValueCandidateRegistry.report.json",
    "PR162A_ForbiddenAuthorityScan.report.json",
    "PR162A_ReportShardManifest.report.json",
)
PR162A_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/pr162a_safe_repo_local_nonlive_dataset_shards/",
    "src/qtt/stage1_prediction_markets/safe_repo_local_nonlive_dataset_materialization_authority_gate/",
    "tests/stage1_prediction_markets/safe_repo_local_nonlive_dataset_materialization_authority_gate/",
    "data/stage1_prediction_markets/nonlive_datasets/pr162a/",
)
PR162A_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr162a_safe_repo_local_nonlive_dataset_materialization_authority_gate.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/validate_pr162a_safe_repo_local_nonlive_dataset_materialization_authority_gate.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_currentize_pr152_after_generated_artifacts.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        *(
            f"docs/master_plan/generated/{filename}"
            for filename in PR162A_GENERATED_REPORT_FILENAMES
        ),
    }
)
PR162B_BRANCH = "pr162b-qku-formula-algorithm-solver-market-scope-materialization"
PR162B_GENERATED_REPORT_FILENAMES = (
    "PR162B_FinalSummary.report.json",
    "PR162B_SharedDictionary.report.json",
    "PR162B_FormulaSourceRetrievalTargetMatrix.report.json",
    "PR162B_QKUExecutionClassificationAudit.report.json",
    "PR162B_QKUMarketClassificationRegistry.report.json",
    "PR162B_QKUStage1PredictionMarketActivationGate.report.json",
    "PR162B_QKUDormancyRegistry.report.json",
    "PR162B_QKUTradeRoleRegistry.report.json",
    "PR162B_QKUMarketInputFieldRequirementMatrix.report.json",
    "PR162B_QTTAgentStage1QKUActivationAllowlist.report.json",
    "PR162B_QKUMarketClassificationCoverageAudit.report.json",
    "PR162B_QKUFormulaCoverageAudit.report.json",
    "PR162B_QKUFormulaRegistry.report.json",
    "PR162B_QKUAlgorithmRegistry.report.json",
    "PR162B_QKUObjectiveFunctionRegistry.report.json",
    "PR162B_QKUConstraintRegistry.report.json",
    "PR162B_QKUParameterValueRegistry.report.json",
    "PR162B_QKUParameterRangeScaleRegistry.report.json",
    "PR162B_QKUTradableValueCandidateRegistry.report.json",
    "PR162B_QKUSolverMappingRegistry.report.json",
    "PR162B_QKUExecutableComputeContractRegistry.report.json",
    "PR162B_QKUFormulaTestVectorRegistry.report.json",
    "PR162B_QKUAlgorithmTestVectorRegistry.report.json",
    "PR162B_QKUFormulaImplementationBindingRegistry.report.json",
    "PR162B_QKUFormulaBindingProofMatrix.report.json",
    "PR162B_QuantumQUBOIsingFormulaMaterialization.report.json",
    "PR162B_QuantumSolverSmokeExecutionReport.report.json",
    "PR162B_AgentFormulaConsumerRoutingMatrix.report.json",
    "PR162B_LiveModeFormulaGateStatus.report.json",
    "PR162B_MetadataOnlyBlockerAudit.report.json",
    "PR162B_PR162CDataRequirementHandoff.report.json",
    "PR162B_ForbiddenAuthorityScan.report.json",
    "PR162B_ReportShardManifest.report.json",
)
PR162B_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/pr162b_qku_formula_solver_market_scope_shards/",
    "src/qtt/stage1_prediction_markets/qku_formula_algorithm_solver_market_scope_materialization/",
    "tests/stage1_prediction_markets/qku_formula_algorithm_solver_market_scope_materialization/",
)
PR162B_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr162b_qku_formula_algorithm_solver_market_scope_materialization.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/validate_pr162b_qku_formula_algorithm_solver_market_scope_materialization.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_currentize_pr152_after_generated_artifacts.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        *(
            f"docs/master_plan/generated/{filename}"
            for filename in PR162B_GENERATED_REPORT_FILENAMES
        ),
    }
)
PR162C_BRANCH = "pr162c-multisource-safe-nonlive-dataset-executable-qku-strict-coverage"
PR162C_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR162C_",
    "docs/master_plan/generated/PR162C_EXECUTABLE_QKU_AND_DATASET_PREFLIGHT_RECEIPT.report.json",
    "docs/master_plan/generated/pr162c_multisource_safe_nonlive_dataset_shards/",
    "src/qtt/stage1_prediction_markets/multisource_safe_nonlive_dataset_expansion_strict_qku_coverage/",
    "tests/stage1_prediction_markets/multisource_safe_nonlive_dataset_expansion_strict_qku_coverage/",
)
PR162C_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr162c_multisource_safe_nonlive_dataset_expansion_strict_qku_coverage.py",
        "tools/validate_pr162c_multisource_safe_nonlive_dataset_expansion_strict_qku_coverage.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_currentize_pr152_after_generated_artifacts.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "tests/stage1_prediction_markets/pr160_split_reclassification_route_closure/test_pr160_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "tests/stage1_prediction_markets/pr159r_source_locator_value_capture/test_pr159r_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "tests/stage1_prediction_markets/source_intelligence/test_pr159s_branch_context.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "tests/stage1_prediction_markets/atomicrows_pr154_value_state/test_pr161a_branch_context.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "tests/stage1_prediction_markets/master_plan_residual_candidate_coverage/test_pr161b_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
    }
)
PR162D_BRANCH = "pr162d-aggressive-qku-candidate-materialization-agent-routing"
PR162D_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR162D_",
    "docs/master_plan/generated/pr162d_aggressive_qku_candidate_materialization_agent_routing_shards/",
    "src/qtt/stage1_prediction_markets/aggressive_qku_candidate_materialization_agent_routing/",
    "tests/stage1_prediction_markets/aggressive_qku_candidate_materialization_agent_routing/",
)
PR162D_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr162d_aggressive_qku_candidate_materialization_agent_routing.py",
        "tools/validate_pr162d_aggressive_qku_candidate_materialization_agent_routing.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_currentize_pr152_after_generated_artifacts.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "tests/stage1_prediction_markets/pr160_split_reclassification_route_closure/test_pr160_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "tests/stage1_prediction_markets/pr159r_source_locator_value_capture/test_pr159r_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "tests/stage1_prediction_markets/source_intelligence/test_pr159s_branch_context.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "tests/stage1_prediction_markets/atomicrows_pr154_value_state/test_pr161a_branch_context.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "tests/stage1_prediction_markets/master_plan_residual_candidate_coverage/test_pr161b_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
    }
)
PR162D_R1_BRANCH = "pr162d-r1-external-formula-data-quantum-acquisition-expansion"
PR162D_R1_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR162D_R1_",
    "src/qtt/stage1_prediction_markets/"
    "pr162d_r1_external_formula_data_quantum_acquisition_expansion/",
    "tests/stage1_prediction_markets/"
    "pr162d_r1_external_formula_data_quantum_acquisition_expansion/",
)
PR162D_R1_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr162d_r1_external_formula_data_quantum_acquisition_expansion.py",
        "tools/validate_pr162d_r1_external_formula_data_quantum_acquisition_expansion.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/tools/test_ci_branch_context.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/stage1_prediction_markets/"
        "pr160_split_reclassification_route_closure/validator.py",
        "tests/stage1_prediction_markets/"
        "pr160_split_reclassification_route_closure/"
        "test_pr160_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/"
        "pr159r_source_locator_value_capture/validator.py",
        "tests/stage1_prediction_markets/"
        "pr159r_source_locator_value_capture/"
        "test_pr159r_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/"
        "source_intelligence/pr159s_open_intake/validator.py",
        "tests/stage1_prediction_markets/source_intelligence/"
        "test_pr159s_branch_context.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "tests/stage1_prediction_markets/"
        "atomicrows_pr154_value_state/test_pr161a_branch_context.py",
        "src/qtt/stage1_prediction_markets/"
        "master_plan_residual_candidate_coverage/validator.py",
        "tests/stage1_prediction_markets/"
        "master_plan_residual_candidate_coverage/test_pr161b_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/"
        "test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/"
        "test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
    }
)
PR162R_A_BRANCH = "pr162r-a-replay-paper-executability-classification-audit"
PR162R_A_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR162R_A_",
    "src/qtt/stage1_prediction_markets/"
    "pr162r_a_replay_paper_executability_classification_audit/",
    "tests/stage1_prediction_markets/"
    "pr162r_a_replay_paper_executability_classification_audit/",
)
PR162R_A_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr162r_a_replay_paper_executability_classification_audit.py",
        "tools/validate_pr162r_a_replay_paper_executability_classification_audit.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_currentize_pr152_after_generated_artifacts.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/stage1_prediction_markets/"
        "pr160_split_reclassification_route_closure/validator.py",
        "tests/stage1_prediction_markets/"
        "pr160_split_reclassification_route_closure/"
        "test_pr160_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/"
        "pr159r_source_locator_value_capture/validator.py",
        "tests/stage1_prediction_markets/"
        "pr159r_source_locator_value_capture/"
        "test_pr159r_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/"
        "source_intelligence/pr159s_open_intake/validator.py",
        "tests/stage1_prediction_markets/source_intelligence/"
        "test_pr159s_branch_context.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "tests/stage1_prediction_markets/"
        "atomicrows_pr154_value_state/test_pr161a_branch_context.py",
        "src/qtt/stage1_prediction_markets/"
        "master_plan_residual_candidate_coverage/validator.py",
        "tests/stage1_prediction_markets/"
        "master_plan_residual_candidate_coverage/test_pr161b_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/"
        "test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/"
        "test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
    }
)
PR162D_R2A_BRANCH = "pr162d-r2a-real-computable-formulations-redo"
PR162D_R2A_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR162D_R2A_",
    "src/qtt/stage1_prediction_markets/pr162d_r2a_real_formulations/",
    "tests/stage1_prediction_markets/pr162d_r2a_real_formulations/",
)
PR162D_R2A_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr162d_r2a_real_formulations.py",
        "tools/validate_pr162d_r2a_real_formulations.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_currentize_pr152_after_generated_artifacts.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "tests/stage1_prediction_markets/pr159r_source_locator_value_capture/test_pr159r_branch_context_relaxation.py",
        "tests/stage1_prediction_markets/source_intelligence/test_pr159s_branch_context.py",
        "tests/stage1_prediction_markets/pr160_split_reclassification_route_closure/test_pr160_branch_context_relaxation.py",
        "tests/stage1_prediction_markets/atomicrows_pr154_value_state/test_pr161a_branch_context.py",
        "tests/stage1_prediction_markets/master_plan_residual_candidate_coverage/test_pr161b_branch_context.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR162R_BRANCH = "pr162r-generic-replay-paper-adapter-rerun"
PR162R_GENERATED_REPORT_FILENAMES = (
    "PR162R_InputConsumptionAudit.report.json",
    "PR162R_CandidatePacketV1IngestionLedger.report.json",
    "PR162R_CandidatePacketSchemaCompatibilityAudit.report.json",
    "PR162R_QKUComputabilityClassificationMatrix.report.json",
    "PR162R_QKUNonPlaceholderCompletionAudit.report.json",
    "PR162R_FormulationCallableImportAudit.report.json",
    "PR162R_FormulationSmokeExecutionLedger.report.json",
    "PR162R_SourceCandidateMaterializationQueue.report.json",
    "PR162R_OnlineSourceScoutQueue.report.json",
    "PR162R_ReplayPaperDataBindingRequirementMatrix.report.json",
    "PR162R_MissingDataBindingActionQueue.report.json",
    "PR162R_ReplayAdapterInputPacketRegistry.report.json",
    "PR162R_PaperAdapterInputPacketRegistry.report.json",
    "PR162R_ReplayRunRequestCandidateQueue.report.json",
    "PR162R_PaperRunRequestCandidateQueue.report.json",
    "PR162R_PairedReplayPaperRunRequestCandidatePlan.report.json",
    "PR162R_QuantumBatchPrecomputeRoutingPlan.report.json",
    "PR162R_LatencyPrecomputeRoutingMatrix.report.json",
    "PR162R_RouteTriageCrosswalkConsumptionAudit.report.json",
    "PR162R_MarketSpecificQKUAdapterIndex.report.json",
    "PR162R_CommandActionQKUBindingMatrix.report.json",
    "PR162R_QKUAgentReplayPaperHandoffMatrix.report.json",
    "PR162R_PR163PaperAdapterHandoffSeed.report.json",
    "PR162R_PR164ReviewProvenanceHandoffSeed.report.json",
    "PR162R_PR165ScoringRankingHandoffSeed.report.json",
    "PR162R_PR162EPluginReplayPaperCompatibilitySeed.report.json",
    "PR162R_OrphanCandidateReportAudit.report.json",
    "PR162R_NoReplayPaperResultPacketAudit.report.json",
    "PR162R_NoLiveOrderProfitAuthorityAudit.report.json",
    "PR162R_NoSourceAcceptanceConnectorPrivateStateAudit.report.json",
    "PR162R_NoQuantumBackendAdvantageClaimAudit.report.json",
    "PR162R_NoQTTChecksumFreezeAuthorityAudit.report.json",
    "PR162R_Old548CompatibilityTrace.report.json",
    "PR162R_FinalSummary.report.json",
    "PR162R_DecisionAndNextPRRecommendation.report.json",
    "PR162R_ReportManifest.report.json",
)
PR162R_ALLOWED_CHANGED_PATH_PREFIXES = (
    "src/qtt/stage1_prediction_markets/pr162r_generic_replay_paper_adapter_rerun/",
    "tests/stage1_prediction_markets/pr162r_generic_replay_paper_adapter_rerun/",
)
PR162R_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr162r_generic_replay_paper_adapter_rerun.py",
        "tools/validate_pr162r_generic_replay_paper_adapter_rerun.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "tests/stage1_prediction_markets/pr159r_source_locator_value_capture/test_pr159r_branch_context_relaxation.py",
        "tests/stage1_prediction_markets/source_intelligence/test_pr159s_branch_context.py",
        "tests/stage1_prediction_markets/pr160_split_reclassification_route_closure/test_pr160_branch_context_relaxation.py",
        "tests/stage1_prediction_markets/atomicrows_pr154_value_state/test_pr161a_branch_context.py",
        "tests/stage1_prediction_markets/master_plan_residual_candidate_coverage/test_pr161b_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        *(
            f"docs/master_plan/generated/{filename}"
            for filename in PR162R_GENERATED_REPORT_FILENAMES
        ),
    }
)
PR162R_B_BRANCH = "pr162r-b-replay-paper-data-binding-completion"
PR162R_B_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR162R_B_",
    "docs/master_plan/generated/pr162r_b_shards/",
    "src/qtt/stage1_prediction_markets/pr162r_b_replay_paper_data_binding_completion/",
    "tests/stage1_prediction_markets/pr162r_b_replay_paper_data_binding_completion/",
    "tests/fixtures/stage1_prediction_markets/pr162r_b_replay_paper_data_binding_completion/",
)
PR162R_B_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr162r_b_replay_paper_data_binding_completion.py",
        "tools/validate_pr162r_b_replay_paper_data_binding_completion.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "tests/stage1_prediction_markets/pr160_split_reclassification_route_closure/test_pr160_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "tests/stage1_prediction_markets/pr159r_source_locator_value_capture/test_pr159r_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "tests/stage1_prediction_markets/source_intelligence/test_pr159s_branch_context.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "tests/stage1_prediction_markets/atomicrows_pr154_value_state/test_pr161a_branch_context.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "tests/stage1_prediction_markets/master_plan_residual_candidate_coverage/test_pr161b_branch_context.py",
        "src/qtt/stage1_prediction_markets/pr162r_generic_replay_paper_adapter_rerun/validators.py",
        "tests/stage1_prediction_markets/pr162r_generic_replay_paper_adapter_rerun/test_orphan_audit.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR163_BRANCH = "pr163-generic-paper-adapter-capture-framework"
PR163_B_BRANCH = "pr163-b-paired-replay-paper-concurrent-executor"
PR163_C_BRANCH = "pr163-c-pretrade-infrastructure-rejection-remediation"
PR164_BRANCH = "pr164-review-provenance-qku-canonical-coverage-audit"
PR165_BRANCH = "pr165-evidence-backed-scoring-ranking"
PR165_B_BRANCH = "pr165-b-condition-scoped-negative-memory"
PR165_C_BRANCH = "pr165-c-replay-paper-memory-consumer-integration"
PR165_D_BRANCH = "pr165-d-scenario-qku-combination-selection"
PR166_S_BRANCH = "pr166-s-replay-paper-scenario-retest-execution"
PR166_SM_BRANCH = "pr166-sm-score-memory-refresh-from-pr166-s-results"
PR166_SF_BRANCH = "pr166-sf-repair-materialization-before-retest"
PR166_S2_BRANCH = "pr166-s2-replay-paper-retest-loop-v2"
PR166_SM2_BRANCH = "pr166-sm2-score-memory-refresh-v2"
PR166_SF_R2_BRANCH = "pr166-sf-r2-targeted-conversion-repair-retest"
PR166_SM3_BRANCH = "pr166-sm3-score-memory-refresh-v3"
PR166_Q_BRANCH = "pr166-q-quantum-classical-hybrid-comparator"
PR166_QB_BRANCH = "pr166-qb-bounded-nonlive-quantum-optimizer-benchmark"
PR166_QC_BRANCH = "pr166-qc-quantum-selected-replay-paper-retest"
PR162E_Q_BRANCH = "pr162e-q-quantum-automapper"
PR162E_BRANCH = "pr162e-plugin-framework"
PR167_BRANCH = "pr167-open-trade-simulator-integration"
PR168_GFP_BRANCH = "pr168-gfp-global-formula-discovery-real-computation"
PR165_D2_BRANCH = "pr165-d2-score-refreshed-scenario-selection-v2"
PR165_D3_BRANCH = "pr165-d3-quantum-aware-scenario-selection-v3"
PR165_D2_MAIN_PUSH_BRANCH_CONTEXT_REPAIR_BRANCH = (
    "pr165-d2-main-push-branch-context-repair"
)
PR163_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR163_",
    "docs/master_plan/generated/pr163_shards/",
    "src/qtt/stage1_prediction_markets/pr163_generic_paper_adapter_capture_framework/",
    "tests/stage1_prediction_markets/pr163_generic_paper_adapter_capture_framework/",
)
PR163_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr163_generic_paper_adapter_capture_framework.py",
        "tools/validate_pr163_generic_paper_adapter_capture_framework.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "tests/stage1_prediction_markets/pr160_split_reclassification_route_closure/test_pr160_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "tests/stage1_prediction_markets/pr159r_source_locator_value_capture/test_pr159r_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "tests/stage1_prediction_markets/source_intelligence/test_pr159s_branch_context.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "tests/stage1_prediction_markets/atomicrows_pr154_value_state/test_pr161a_branch_context.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "tests/stage1_prediction_markets/master_plan_residual_candidate_coverage/test_pr161b_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR163_B_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR163_B_",
    "docs/master_plan/generated/pr163_b_shards/",
    "src/qtt/stage1_prediction_markets/pr163_b_paired_replay_paper_concurrent_executor/",
    "tests/stage1_prediction_markets/pr163_b_paired_replay_paper_concurrent_executor/",
)
PR163_B_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr163_b_paired_replay_paper_concurrent_executor.py",
        "tools/validate_pr163_b_paired_replay_paper_concurrent_executor.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR163_C_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR163_C_",
    "docs/master_plan/generated/pr163_c_shards/",
    "src/qtt/stage1_prediction_markets/pr163_c_pretrade_infrastructure_rejection_remediation/",
    "tests/stage1_prediction_markets/pr163_c_pretrade_infrastructure_rejection_remediation/",
)
PR163_C_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr163_c_pretrade_infrastructure_rejection_remediation.py",
        "tools/validate_pr163_c_pretrade_infrastructure_rejection_remediation.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "tests/stage1_prediction_markets/pr159r_source_locator_value_capture/test_pr159r_branch_context_relaxation.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "tests/stage1_prediction_markets/source_intelligence/test_pr159s_branch_context.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "tests/stage1_prediction_markets/atomicrows_pr154_value_state/test_pr161a_branch_context.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "tests/stage1_prediction_markets/master_plan_residual_candidate_coverage/test_pr161b_branch_context.py",
        "src/qtt/stage1_prediction_markets/safe_repo_local_nonlive_dataset_materialization_authority_gate/validator.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR164_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR164_",
    "docs/master_plan/generated/pr164_shards/",
    "src/qtt/stage1_prediction_markets/pr164_review_provenance_qku_canonical_coverage_audit/",
    "tests/stage1_prediction_markets/pr164_review_provenance_qku_canonical_coverage_audit/",
)
PR164_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr164_review_provenance_qku_canonical_coverage_audit.py",
        "tools/validate_pr164_review_provenance_qku_canonical_coverage_audit.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/pr161a_materialization_bridge/validator.py",
        "src/qtt/stage1_prediction_markets/master_plan_residual_candidate_coverage/validator.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR165_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR165_",
    "docs/master_plan/generated/pr165_shards/",
    "src/qtt/stage1_prediction_markets/pr165_evidence_backed_scoring_ranking/",
    "tests/stage1_prediction_markets/pr165_evidence_backed_scoring_ranking/",
)
PR165_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr165_evidence_backed_scoring_ranking.py",
        "tools/validate_pr165_evidence_backed_scoring_ranking.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR165_B_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR165_B_",
    "docs/master_plan/generated/pr165_b_shards/",
    "src/qtt/stage1_prediction_markets/pr165_b_condition_scoped_negative_memory/",
    "tests/stage1_prediction_markets/pr165_b_condition_scoped_negative_memory/",
)
PR165_B_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr165_b_condition_scoped_negative_memory.py",
        "tools/validate_pr165_b_condition_scoped_negative_memory.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR165_C_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR165_C_",
    "docs/master_plan/generated/pr165_c_shards/",
    "src/qtt/stage1_prediction_markets/pr165_c_replay_paper_memory_consumer_integration/",
    "tests/stage1_prediction_markets/pr165_c_replay_paper_memory_consumer_integration/",
)
PR165_C_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr165_c_replay_paper_memory_consumer_integration.py",
        "tools/validate_pr165_c_replay_paper_memory_consumer_integration.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR165_D_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR165_D_",
    "docs/master_plan/generated/pr165_d_shards/",
    "src/qtt/stage1_prediction_markets/pr165_d_scenario_qku_combination_selection/",
    "tests/stage1_prediction_markets/pr165_d_scenario_qku_combination_selection/",
)
PR165_D_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr165_d_scenario_qku_combination_selection.py",
        "tools/validate_pr165_d_scenario_qku_combination_selection.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR166_S_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR166_S_",
    "docs/master_plan/generated/pr166_s_shards/",
    "src/qtt/stage1_prediction_markets/"
    "pr166_s_replay_paper_scenario_retest_execution/",
    "tests/stage1_prediction_markets/"
    "pr166_s_replay_paper_scenario_retest_execution/",
)
PR166_S_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr166_s_replay_paper_scenario_retest_execution.py",
        "tools/validate_pr166_s_replay_paper_scenario_retest_execution.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR166_SM_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR166_SM_",
    "docs/master_plan/generated/pr166_sm_shards/",
    "src/qtt/stage1_prediction_markets/"
    "pr166_sm_score_memory_refresh_from_pr166_s_results/",
    "tests/stage1_prediction_markets/"
    "pr166_sm_score_memory_refresh_from_pr166_s_results/",
)
PR166_SM_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr166_sm_score_memory_refresh_from_pr166_s_results.py",
        "tools/validate_pr166_sm_score_memory_refresh_from_pr166_s_results.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR166_SF_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR166_SF_",
    "docs/master_plan/generated/pr166_sf_shards/",
    "src/qtt/stage1_prediction_markets/"
    "pr166_sf_repair_materialization_before_retest/",
    "tests/stage1_prediction_markets/"
    "pr166_sf_repair_materialization_before_retest/",
)
PR166_SF_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr166_sf_repair_materialization_before_retest.py",
        "tools/validate_pr166_sf_repair_materialization_before_retest.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/changed_area_validation_router.py",
        "src/qtt/stage1_prediction_markets/"
        "pr165_d2_score_refreshed_scenario_selection_v2/validator.py",
        "tests/stage1_prediction_markets/"
        "pr165_d2_score_refreshed_scenario_selection_v2/"
        "test_pr165_d2_optional_pr166_sf_handling.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR166_S2_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR166_S2_",
    "docs/master_plan/generated/pr166_s2_shards/",
    "src/qtt/stage1_prediction_markets/"
    "pr166_s2_replay_paper_retest_loop_v2/",
    "tests/stage1_prediction_markets/"
    "pr166_s2_replay_paper_retest_loop_v2/",
)
PR166_S2_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr166_s2_replay_paper_retest_loop_v2.py",
        "tools/validate_pr166_s2_replay_paper_retest_loop_v2.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR166_SM2_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR166_SM2_",
    "docs/master_plan/generated/pr166_sm2_shards/",
    "src/qtt/stage1_prediction_markets/"
    "pr166_sm2_score_memory_refresh_v2/",
    "tests/stage1_prediction_markets/"
    "pr166_sm2_score_memory_refresh_v2/",
)
PR166_SM2_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr166_sm2_score_memory_refresh_v2.py",
        "tools/validate_pr166_sm2_score_memory_refresh_v2.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/changed_area_validation_router.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_s2_replay_paper_retest_loop_v2/io.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_sf_repair_materialization_before_retest/io.py",
        "tests/fail_closed/test_fail_closed_guards.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/global_debug/test_grand_global_debug_logical_consistency_audit.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR166_SF_R2_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR166_SF_R2_",
    "docs/master_plan/generated/pr166_sf_r2_shards/",
    "src/qtt/stage1_prediction_markets/"
    "pr166_sf_r2_targeted_conversion_repair_retest/",
    "tests/stage1_prediction_markets/"
    "pr166_sf_r2_targeted_conversion_repair_retest/",
)
PR166_SF_R2_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr166_sf_r2_targeted_conversion_repair_retest.py",
        "tools/validate_pr166_sf_r2_targeted_conversion_repair_retest.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_s2_replay_paper_retest_loop_v2/io.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_sf_repair_materialization_before_retest/io.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_sm2_score_memory_refresh_v2/io.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR166_SM3_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR166_SM3_",
    "docs/master_plan/generated/pr166_sm3_shards/",
    "src/qtt/stage1_prediction_markets/"
    "pr166_sm3_score_memory_refresh_v3/",
    "tests/stage1_prediction_markets/"
    "pr166_sm3_score_memory_refresh_v3/",
)
PR166_SM3_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr166_sm3_score_memory_refresh_v3.py",
        "tools/validate_pr166_sm3_score_memory_refresh_v3.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_s2_replay_paper_retest_loop_v2/io.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_sf_repair_materialization_before_retest/io.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_sm2_score_memory_refresh_v2/io.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_sf_r2_targeted_conversion_repair_retest/io.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR166_Q_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR166_Q_",
    "docs/master_plan/generated/pr166_q_shards/",
    "src/qtt/stage1_prediction_markets/"
    "pr166_q_quantum_classical_hybrid_comparator/",
    "tests/stage1_prediction_markets/"
    "pr166_q_quantum_classical_hybrid_comparator/",
)
PR166_Q_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr166_q_quantum_classical_hybrid_comparator.py",
        "tools/validate_pr166_q_quantum_classical_hybrid_comparator.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validate_idempotence_runtime_containment.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/tools/fixtures/idempotence_runtime_containment_inventory.json",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR166_QB_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR166_QB_",
    "docs/master_plan/generated/pr166_qb_shards/",
    "src/qtt/stage1_prediction_markets/"
    "pr166_qb_bounded_quantum_benchmark/",
    "tests/stage1_prediction_markets/"
    "pr166_qb_bounded_quantum_benchmark/",
)
PR166_QB_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr166_qb_bounded_quantum_benchmark.py",
        "tools/validate_pr166_qb_bounded_quantum_benchmark.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validate_idempotence_runtime_containment.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/tools/fixtures/idempotence_runtime_containment_inventory.json",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR166_QC_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR166_QC_",
    "docs/master_plan/generated/pr166_qc_shards/",
    "src/qtt/stage1_prediction_markets/"
    "pr166_qc_quantum_selected_replay_paper_retest/",
    "tests/stage1_prediction_markets/"
    "pr166_qc_quantum_selected_replay_paper_retest/",
)
PR166_QC_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr166_qc_quantum_selected_replay_paper_retest.py",
        "tools/validate_pr166_qc_quantum_selected_replay_paper_retest.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validate_idempotence_runtime_containment.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_field_coverage_enrichment_plan/report.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate/report.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_value_materialization_owner_authorization_gate/report.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/tools/fixtures/idempotence_runtime_containment_inventory.json",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR162E_Q_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR162E_Q_",
    "docs/master_plan/generated/pr162e_q_shards/",
    "src/qtt/stage1_prediction_markets/pr162e_q_quantum_automapper/",
    "tests/stage1_prediction_markets/pr162e_q_quantum_automapper/",
)
PR162E_Q_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr162e_q_quantum_automapper.py",
        "tools/validate_pr162e_q_quantum_automapper.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validate_idempotence_runtime_containment.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_field_coverage_enrichment_plan/report.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate/report.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_value_materialization_owner_authorization_gate/report.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/tools/fixtures/idempotence_runtime_containment_inventory.json",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR162E_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR162E_",
    "src/qtt/stage1_prediction_markets/pr162e_plugin_framework/",
    "src/qtt/plugins/",
    "tests/pr162e/",
)
PR162E_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr162e_plugin_framework.py",
        "tools/validate_pr162e_plugin_framework.py",
        "tools/validate_pr162e_negative_repair_factory.py",
        "tools/validate_pr162e_no_orphan_lineage.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validate_idempotence_runtime_containment.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_field_coverage_enrichment_plan/report.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_value_materialization_owner_authorization_gate/report.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate/report.py",
        "src/qtt/stage1_prediction_markets/pr167_open_trade_simulator_integration/io.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/tools/fixtures/idempotence_runtime_containment_inventory.json",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR167_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR167_",
    "docs/master_plan/generated/pr167_shards/",
    "src/qtt/stage1_prediction_markets/pr167_open_trade_simulator_integration/",
    "tests/stage1_prediction_markets/pr167_open_trade_simulator_integration/",
)
PR167_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr167_open_trade_simulator_integration.py",
        "tools/validate_pr167_open_trade_simulator_integration.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validate_idempotence_runtime_containment.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_field_coverage_enrichment_plan/report.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate/report.py",
        "src/qtt/stage1_prediction_markets/"
        "atomicrows_semantic_value_materialization_owner_authorization_gate/report.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/tools/fixtures/idempotence_runtime_containment_inventory.json",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR165_D2_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR165_D2_",
    "docs/master_plan/generated/pr165_d2_shards/",
    "src/qtt/stage1_prediction_markets/"
    "pr165_d2_score_refreshed_scenario_selection_v2/",
    "tests/stage1_prediction_markets/"
    "pr165_d2_score_refreshed_scenario_selection_v2/",
)
PR165_D2_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr165_d2_score_refreshed_scenario_selection_v2.py",
        "tools/validate_pr165_d2_score_refreshed_scenario_selection_v2.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR165_D3_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR165_D3_",
    "docs/master_plan/generated/pr165_d3_shards/",
    "src/qtt/stage1_prediction_markets/"
    "pr165_d3_quantum_aware_scenario_selection_v3/",
    "tests/stage1_prediction_markets/"
    "pr165_d3_quantum_aware_scenario_selection_v3/",
)
PR165_D3_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/build_pr165_d3_quantum_aware_scenario_selection_v3.py",
        "tools/validate_pr165_d3_quantum_aware_scenario_selection_v3.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tools/validate_atomicrows_sha_freeze_final_readiness_state_contract.py",
        "tools/validate_no_runtime_artifacts.py",
        "tools/validation_inventory.py",
        "tools/changed_area_validation_router.py",
        ".github/workflows/qtt_validation.yml",
        "src/qtt/stage1_prediction_markets/"
        "pr166_s2_replay_paper_retest_loop_v2/io.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_s2_replay_paper_retest_loop_v2/report_writer.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_sf_repair_materialization_before_retest/io.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_sf_r2_targeted_conversion_repair_retest/io.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_sm2_score_memory_refresh_v2/io.py",
        "src/qtt/stage1_prediction_markets/"
        "pr166_sm3_score_memory_refresh_v3/io.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/fail_closed/test_no_runtime_artifacts_strict.py",
        "tests/atomicrows/test_atomicrows_bundle_boundary_state_contract.py",
        "tests/atomicrows/test_atomicrows_bundle_materialization_manifest.py",
        "tests/atomicrows/test_atomicrows_sha_freeze_final_readiness_state_contract.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/stage1_prediction_markets/"
        "pr166_sf_r2_targeted_conversion_repair_retest/"
        "test_pr166_sf_r2_idempotence.py",
        "tests/stage1_prediction_markets/"
        "pr166_sm3_score_memory_refresh_v3/"
        "test_pr166_sm3_idempotence.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR208_CIRuntimeRationalizationSummary.report.json",
        "docs/master_plan/generated/PR208_ValidatorClassificationRegistry.report.json",
    }
)
PR165_D2_MAIN_PUSH_BRANCH_CONTEXT_REPAIR_CHANGED_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/"
        "pr165_d2_score_refreshed_scenario_selection_v2/io.py",
        "tests/stage1_prediction_markets/"
        "pr165_d2_score_refreshed_scenario_selection_v2/test_pr165_d2_idempotence.py",
        "tools/ci_branch_context.py",
        "tests/tools/test_ci_branch_context.py",
    }
)
PR166_SM2_BOUNDED_IDEMPOTENCE_CI_REPAIR_CHANGED_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/bounded_idempotence.py",
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tests/stage1_prediction_markets/"
        "pr165_d3_quantum_aware_scenario_selection_v3/test_pr165_d3_idempotence.py",
        "tests/stage1_prediction_markets/"
        "pr165_d2_score_refreshed_scenario_selection_v2/"
        "test_pr165_d2_idempotence.py",
        "tests/stage1_prediction_markets/"
        "pr166_s2_replay_paper_retest_loop_v2/test_pr166_s2_idempotence.py",
        "tests/stage1_prediction_markets/"
        "pr166_sf_repair_materialization_before_retest/test_pr166_sf_idempotence.py",
        "tests/stage1_prediction_markets/"
        "pr166_sm2_score_memory_refresh_v2/test_pr166_sm2_idempotence.py",
        "tools/ci_branch_context.py",
        "tools/validate_repair_pr_changed_file_scope.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validate_repair_pr_changed_file_scope.py",
    }
)
PR159_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/validate_pr159_official_source_completion_bridge.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR159R_BRANCH = "pr159r-exact-source-locator-value-unit-capture"
PR159R_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR159R_",
    "docs/master_plan/generated/PR159S_",
    "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/",
    "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/",
    "src/qtt/stage1_prediction_markets/source_intelligence/schemas/",
    "tests/stage1_prediction_markets/pr159r_source_locator_value_capture/",
    "tests/stage1_prediction_markets/source_intelligence/",
)
PR159R_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "tools/validate_pr159r_source_locator_value_capture.py",
        "tools/build_pr159s_open_intake_completion.py",
        "tools/validate_pr159s_open_intake_completion.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/__init__.py",
        "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
        "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/constants.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
PR159S_BRANCH = "pr159s-open-source-intelligence-candidate-completion"
PR159S_ALLOWED_CHANGED_PATH_PREFIXES = (
    "docs/master_plan/generated/PR159S_",
    "src/qtt/stage1_prediction_markets/source_intelligence/pr159s_open_intake/",
    "src/qtt/stage1_prediction_markets/source_intelligence/schemas/",
    "tests/stage1_prediction_markets/source_intelligence/",
)
PR159S_ALLOWED_CHANGED_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tools/build_pr159s_open_intake_completion.py",
        "tools/validate_pr159s_open_intake_completion.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "src/qtt/stage1_prediction_markets/source_intelligence/__init__.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/constants.py",
        "src/qtt/stage1_prediction_markets/pr159r_source_locator_value_capture/validator.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/constants.py",
        "src/qtt/stage1_prediction_markets/pr160_split_reclassification_route_closure/validator.py",
    }
)
EXPLICIT_DOWNSTREAM_REPAIR_BRANCH_CHANGED_PATHS = {
    ENGVR_IMPLEMENTATION_BRANCH: ENGVR_CHANGED_PATHS,
    ST12_ARCHITECTURE_ORACLE_PREREQUISITE_REPAIR_BRANCH: (
        ST12_ARCHITECTURE_ORACLE_PREREQUISITE_REPAIR_CHANGED_PATHS
    ),
    ST12_INHERITED_MATH_ROW_RECEIPT_REPAIR_BRANCH: (
        ST12_INHERITED_MATH_ROW_RECEIPT_REPAIR_CHANGED_PATHS
    ),
    NO_RUNTIME_CUSTODY_AND_CI_DEPENDENCY_REPAIR_BRANCH: (
        NO_RUNTIME_CUSTODY_AND_CI_DEPENDENCY_REPAIR_CHANGED_PATHS
    ),
    PR152_HELPER_CLI_TEMP_REPO_GIT_STATUS_REPAIR_BRANCH: frozenset(
        {
            ".github/workflows/qtt_validation.yml",
            "tests/fail_closed/test_run_validation_gates.py",
            "tests/source_evidence/test_pr123_pr106_preserves_run_validation_gates_fresh_tempdir.py",
            "tests/tools/fixtures/idempotence_runtime_containment_inventory.json",
            "tests/tools/test_changed_area_validation_router.py",
            "tests/tools/test_ci_branch_context.py",
            "tests/tools/test_currentize_pr152_after_generated_artifacts.py",
            "tests/tools/test_validate_idempotence_runtime_containment.py",
            "tests/tools/test_validation_inventory.py",
            "tools/changed_area_validation_router.py",
            "tools/ci_branch_context.py",
            "tools/currentize_pr152_after_generated_artifacts.py",
            "tools/run_validation_gates.py",
            "tools/validate_idempotence_runtime_containment.py",
            "tools/validation_inventory.py",
        }
    ),
    PR166_SM2_BOUNDED_IDEMPOTENCE_CI_REPAIR_BRANCH: (
        PR166_SM2_BOUNDED_IDEMPOTENCE_CI_REPAIR_CHANGED_PATHS
    ),
    PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH: frozenset(
        {
            "tools/ci_branch_context.py",
            "tests/tools/test_ci_branch_context.py",
            "tests/fail_closed/test_run_validation_gates.py",
            "src/qtt/stage1_prediction_markets/"
            "pr159r_source_locator_value_capture/validator.py",
            "tests/stage1_prediction_markets/"
            "pr159r_source_locator_value_capture/"
            "test_pr159r_branch_context_relaxation.py",
            "src/qtt/stage1_prediction_markets/"
            "source_intelligence/pr159s_open_intake/validator.py",
            "tests/stage1_prediction_markets/"
            "source_intelligence/test_pr159s_branch_context.py",
            "src/qtt/stage1_prediction_markets/"
            "pr160_split_reclassification_route_closure/validator.py",
            "tests/stage1_prediction_markets/"
            "pr160_split_reclassification_route_closure/"
            "test_pr160_branch_context_relaxation.py",
            "src/qtt/stage1_prediction_markets/atomicrows_pr154_value_state/"
            "pr161a_materialization_bridge/validator.py",
            "tests/stage1_prediction_markets/atomicrows_pr154_value_state/"
            "test_pr161a_branch_context.py",
            "src/qtt/stage1_prediction_markets/"
            "master_plan_residual_candidate_coverage/validator.py",
            "tests/stage1_prediction_markets/"
            "master_plan_residual_candidate_coverage/"
            "test_pr161b_branch_context.py",
            "src/qtt/stage1_prediction_markets/"
            "safe_repo_local_nonlive_dataset_materialization_authority_gate/"
            "validator.py",
            "src/qtt/stage1_prediction_markets/"
            "pr163_c_pretrade_infrastructure_rejection_remediation/paths.py",
            "tests/stage1_prediction_markets/"
            "pr163_c_pretrade_infrastructure_rejection_remediation/"
            "test_pr163_c_repeat_run_determinism.py",
        }
    ),
    "repair-pr153r-redo-report-determinism": frozenset(
        {
            "tools/ci_branch_context.py",
            "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
        }
    ),
    "repair/pr153s-source-value-capture-closure-classifier": frozenset(
        {
            "docs/master_plan/generated/PR153S_SourceValueCaptureClosureClassifier.report.json",
            "src/qtt/stage1_prediction_markets/pr153s_source_value_capture_closure_classifier/__init__.py",
            "src/qtt/stage1_prediction_markets/pr153s_source_value_capture_closure_classifier/classifier.py",
            "src/qtt/stage1_prediction_markets/pr153s_source_value_capture_closure_classifier/inputs.py",
            "src/qtt/stage1_prediction_markets/pr153s_source_value_capture_closure_classifier/report.py",
            "src/qtt/stage1_prediction_markets/pr153s_source_value_capture_closure_classifier/taxonomy.py",
            "src/qtt/stage1_prediction_markets/pr153s_source_value_capture_closure_classifier/validator.py",
            "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
            "tests/fail_closed/test_run_validation_gates.py",
            "tests/source_evidence/test_pr153s_source_value_capture_closure_classifier.py",
            "tools/ci_branch_context.py",
            "tools/run_validation_gates.py",
            "tools/validate_pr153s_source_value_capture_closure_classifier.py",
        }
    ),
    "repair/pr154-post-merge-pytest-context-hygiene": frozenset(
        {
            "tests/atomicrows/test_atomicrows_parameter_default_value_materialization_gate.py",
            "tests/tools/test_ci_branch_context.py",
            "tools/ci_branch_context.py",
        }
    ),
    "pr154-atomicrows-parameter-default-value-materialization-gate": frozenset(
        {
            "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
            "docs/master_plan/generated/PR154_AtomicRowsParameterDefaultValueMaterializationGate.report.json",
            "src/qtt/stage1_prediction_markets/atomicrows_parameter_default_value_materialization_gate/__init__.py",
            "src/qtt/stage1_prediction_markets/atomicrows_parameter_default_value_materialization_gate/inputs.py",
            "src/qtt/stage1_prediction_markets/atomicrows_parameter_default_value_materialization_gate/materializer.py",
            "src/qtt/stage1_prediction_markets/atomicrows_parameter_default_value_materialization_gate/report.py",
            "src/qtt/stage1_prediction_markets/atomicrows_parameter_default_value_materialization_gate/taxonomy.py",
            "src/qtt/stage1_prediction_markets/atomicrows_parameter_default_value_materialization_gate/validator.py",
            "tests/atomicrows/test_atomicrows_parameter_default_value_materialization_gate.py",
            "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
            "tests/fail_closed/test_run_validation_gates.py",
            "tests/tools/test_ci_branch_context.py",
            "tools/ci_branch_context.py",
            "tools/run_validation_gates.py",
            "tools/validate_atomicrows_parameter_default_value_materialization_gate.py",
        }
    ),
    "pr155-agent-consumable-parameter-default-registry": frozenset(
        {
            "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
            "docs/master_plan/generated/PR155_AgentConsumableParameterDefaultRegistry.registry.json",
            "docs/master_plan/generated/PR155_AgentConsumableParameterDefaultRegistry.report.json",
            "src/qtt/stage1_prediction_markets/agent_consumable_parameter_default_registry/__init__.py",
            "src/qtt/stage1_prediction_markets/agent_consumable_parameter_default_registry/builder.py",
            "src/qtt/stage1_prediction_markets/agent_consumable_parameter_default_registry/constants.py",
            "src/qtt/stage1_prediction_markets/agent_consumable_parameter_default_registry/input_discovery.py",
            "src/qtt/stage1_prediction_markets/agent_consumable_parameter_default_registry/io.py",
            "src/qtt/stage1_prediction_markets/agent_consumable_parameter_default_registry/mapper.py",
            "src/qtt/stage1_prediction_markets/agent_consumable_parameter_default_registry/models.py",
            "src/qtt/stage1_prediction_markets/agent_consumable_parameter_default_registry/orchestration_preflight.py",
            "src/qtt/stage1_prediction_markets/agent_consumable_parameter_default_registry/report.py",
            "src/qtt/stage1_prediction_markets/agent_consumable_parameter_default_registry/schema_projection.py",
            "src/qtt/stage1_prediction_markets/agent_consumable_parameter_default_registry/validator.py",
            "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
            "tests/stage1_prediction_markets/agent_consumable_parameter_default_registry/test_agent_consumable_parameter_default_registry.py",
            "tests/fail_closed/test_run_validation_gates.py",
            "tests/tools/test_ci_branch_context.py",
            "tools/ci_branch_context.py",
            "tools/run_validation_gates.py",
            "tools/validate_agent_consumable_parameter_default_registry.py",
        }
    ),
    "pr156-agent-default-binding-universal-intake-gate": frozenset(
        {
            "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
            "docs/master_plan/generated/PR156_AgentDefaultBindingUniversalIntakeGate.registry.json",
            "docs/master_plan/generated/PR156_AgentDefaultBindingUniversalIntakeGate.report.json",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/__init__.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/agent_binding.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/atomicrows_ingestion.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/builder.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/classical_quantum_applicability.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/constants.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/future_routing.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/input_discovery.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/intake_templates.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/io.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/models.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/orchestration_preflight.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/population_router.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/report.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/schema_projection.py",
            "src/qtt/stage1_prediction_markets/agent_default_binding_universal_intake_gate/validator.py",
            "tests/stage1_prediction_markets/agent_default_binding_universal_intake_gate/test_agent_default_binding_universal_intake_gate.py",
            "tests/stage1_prediction_markets/agent_consumable_parameter_default_registry/test_agent_consumable_parameter_default_registry.py",
            "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
            "tests/fail_closed/test_run_validation_gates.py",
            "tests/tools/test_ci_branch_context.py",
            "tools/ci_branch_context.py",
            "tools/run_validation_gates.py",
            "tools/validate_agent_default_binding_universal_intake_gate.py",
        }
    ),
    "pr157-pr154-atomicrows-fillpath-owner-agent-bridge": frozenset(
        {
            "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
            "docs/master_plan/generated/PR157_PR154BlockedRecordCompletionBridge.report.json",
            "docs/master_plan/generated/PR157_PR154BlockedRecordCompletionBridge.registry.json",
            "docs/master_plan/generated/PR157_AtomicRows4183CompletionMaterialization.report.json",
            "docs/master_plan/generated/PR157_AtomicRows4183CompletionMaterialization.registry.json",
            "docs/master_plan/generated/PR157_OwnerCompletionInputRequest.packet.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0001.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0002.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0003.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0004.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0005.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0006.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0007.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0008.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0009.json",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/__init__.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/agent_responsibility_bridge.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/atomicrows_4183_completion.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/atomicrows_fill_path.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/atomicrows_source_requirement_classification.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/completion_registry.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/constants.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/input_discovery.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/io.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/models.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/orchestration_preflight.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/owner_editability.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/owner_input_request.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/owner_input_validator.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/private_doc_attestation.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/pr154_completion.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/report.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/source_authority_state.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/split_reclassification.py",
            "src/qtt/stage1_prediction_markets/pr157_completion_materialization_bridge/validator.py",
            "tests/fail_closed/test_run_validation_gates.py",
            "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_agent_responsibility_does_not_invent_exact_agent_ids.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_atomicrows_4183_universe_reconciles.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_atomicrows_classification_counts_sum_to_4183.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_atomicrows_no_placeholder_values.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_atomicrows_source_requirement_classification_exactly_one_primary.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_classical_quantum_hybrid_metadata_only.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_constants_centralize_blockers_and_authority_profiles.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_fill_paths_have_exact_steps_acceptance_criteria_and_unblock_validator.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_generated_artifacts_are_deterministic.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_mandatory_orchestration_inputs_consumed.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/"
            "test_pr157_no_atomicrows_bundle_check"
            "sum_hash_authority.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_no_orphan_status_for_all_targets_and_rows.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/"
            "test_pr157_no_qtt_check"
            "sum_freeze_global_"
            "digest_authority.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_no_runtime_live_connector_replay_paper_scoring_optimizer_quantum_profit_authority.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_no_scattered_hardcoded_no_authority_vocabulary.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_orphan_count_zero.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_owner_editability_classification_for_all_targets_and_rows.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_owner_editable_changes_do_not_mutate_open_orders_or_positions.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_owner_editable_changes_route_to_replay_paper_and_block_live.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_owner_editable_external_facts_forbidden.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_owner_input_request_packet_generated.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_owner_response_absent_does_not_fabricate_values.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_owner_response_validator_rejects_ambiguous_or_external_fact_values.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_pr154_count_invariants.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_private_doc_requires_attestation.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_public_external_requires_existing_source_evidence.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_public_external_subpartition_invariant.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_retry_records_do_not_execute_future_source_retry_scope.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_run_validation_gates_includes_pr157.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_split_reclassification_requires_basis.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_unresolved_atomicrows_fields_have_fill_path.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_unresolved_items_have_exact_next_action.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_support.py",
            "tests/tools/test_ci_branch_context.py",
            "tools/ci_branch_context.py",
            "tools/run_validation_gates.py",
            "tools/validate_pr157_pr154_atomicrows_completion_materialization_bridge.py",
        }
    ),
    "pr158-owner-response-atomicrows-selection-readiness-bridge": frozenset(
        {
            "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
            "docs/master_plan/generated/PR157_AtomicRows4183CompletionMaterialization.registry.json",
            "docs/master_plan/generated/PR157_AtomicRows4183CompletionMaterialization.report.json",
            "docs/master_plan/generated/PR157_OwnerCompletionInputRequest.packet.json",
            "docs/master_plan/generated/PR157_PR154BlockedRecordCompletionBridge.registry.json",
            "docs/master_plan/generated/PR157_PR154BlockedRecordCompletionBridge.report.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0001.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0002.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0003.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0004.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0005.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0006.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0007.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0008.json",
            "docs/master_plan/generated/pr157_atomicrows_completion_shards/PR157_AtomicRows4183CompletionMaterialization.shard_0009.json",
            "docs/master_plan/generated/PR158_AgentAssignmentCandidateMap.registry.json",
            "docs/master_plan/generated/PR158_AgentAssignmentCandidateMap.report.json",
            "docs/master_plan/generated/PR158_AgentFormulaAlgorithmSelectionCompatibilityMap.registry.json",
            "docs/master_plan/generated/PR158_AgentFormulaAlgorithmSelectionCompatibilityMap.report.json",
            "docs/master_plan/generated/PR158_AtomicRowsSelectionReadinessOverlay.registry.json",
            "docs/master_plan/generated/PR158_AtomicRowsSelectionReadinessOverlay.report.json",
            "docs/master_plan/generated/PR158_FutureResearchAdditionIntakeCompatibility.report.json",
            "docs/master_plan/generated/PR158_MasterPlanOwnerResponseSelectionReadinessBridge.registry.json",
            "docs/master_plan/generated/PR158_MasterPlanOwnerResponseSelectionReadinessBridge.report.json",
            "docs/master_plan/generated/PR158_OwnerDecisionSummaryForReview.md",
            "docs/master_plan/generated/PR158_OwnerPolicyDefaultCandidateMap.registry.json",
            "docs/master_plan/generated/PR158_OwnerPolicyDefaultCandidateMap.report.json",
            "docs/master_plan/generated/PR158_OwnerResponseMaterializationPreview.report.json",
            "docs/master_plan/generated/PR158_PR154OwnerRouteCandidateMap.registry.json",
            "docs/master_plan/generated/PR158_PR154OwnerRouteCandidateMap.report.json",
            "docs/master_plan/generated/PR158_PR154SplitReclassificationCandidateMap.registry.json",
            "docs/master_plan/generated/PR158_PR154SplitReclassificationCandidateMap.report.json",
            "docs/master_plan/generated/PR158_ParameterRangeOwnerPolicyCandidateMap.registry.json",
            "docs/master_plan/generated/PR158_ParameterRangeOwnerPolicyCandidateMap.report.json",
            "docs/master_plan/generated/PR158_PrecomputedLowLatencySelectionReadinessIndex.report.json",
            "docs/master_plan/generated/PR158_PrivateDocAttestationOwnerReview.md",
            "docs/master_plan/generated/PR158_TradeContextScoringFeatureMap.report.json",
            "docs/master_plan/owner_inputs/PR157_OwnerCompletionInputResponse.json",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/__init__.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/atomicrows_selection_readiness_overlay.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/constants.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/future_research_addition_intake.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/input_discovery.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/io.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/lane_a_agent_assignment.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/lane_b_owner_policy_default.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/lane_c_parameter_range_owner_policy.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/lane_d_pr154_owner_route.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/lane_e_split_reclassification.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/lane_f_private_doc_attestation.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/low_latency_precomputed_index.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/master_plan_authority.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/models.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/orchestration_preflight.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/owner_decision_summary.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/owner_response_builder.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/owner_response_validator.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/prior_artifact_reconciliation.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/private_doc_attestation.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/registry.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/report.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/scoring_ranking_readiness.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/trade_context_selection_readiness.py",
            "src/qtt/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/validator.py",
            "tests/fail_closed/test_run_validation_gates.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_atomicrows_selection_readiness_overlay_count_4183.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_atomicrows_semantic_contract_compatibility_preserved.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_constants_centralize_blockers_and_authority_profiles.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_future_research_addition_intake_compatibility.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_generated_artifacts_are_deterministic.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_a_agent_assignment_uses_prior_artifacts.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_a_defer_exact_agent_id_to_pr163_when_ambiguous.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_a_exact_agent_ids_only_when_uniquely_supported.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_b_conservative_policy_defaults_replay_paper_required.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_b_owner_policy_defaults_use_prior_artifacts_first.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_count_invariants.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_c_no_fake_numeric_ranges.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_c_parameter_ranges_use_prior_artifacts_first.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_d_pr154_owner_routes_internal_metadata_only.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_e_ambiguous_records_route_to_pr160.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_e_split_reclassification_deterministic_only.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_f_private_doc_requires_owner_attestation.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_lane_f_raw_secret_capture_forbidden.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_low_latency_precomputed_index_static_metadata_only.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_mandatory_orchestration_inputs_consumed.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_master_plan_consumed_not_edited.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/"
            "test_pr158_no_atomicrows_bundle_check"
            "sum_hash_authority.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_no_fake_owner_response_values.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_no_invented_external_facts.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_no_invented_numeric_ranges.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_no_orphans.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_no_placeholder_values.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/"
            "test_pr158_no_qtt_check"
            "sum_freeze_global_"
            "digest_authority.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_no_execution_authority.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_no_scattered_hardcoded_no_authority_vocabulary.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_owner_changes_route_to_replay_paper_and_block_live.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_owner_decision_summary_is_human_readable.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_owner_editability_lifecycle_preserved.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_owner_response_items_map_to_request_ids.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_pr157_owner_request_packet_count_invariant.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_quantum_metadata_only_no_backend_execution.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_run_validation_gates_includes_pr158.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_scoring_ranking_readiness_no_scoring_execution.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_selection_readiness_overlay_has_scoring_feature_roles.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_source_evidence_packet_consumed.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_source_required_records_route_to_pr159.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/test_pr158_trade_context_selection_readiness_no_selection_execution.py",
            "tests/stage1_prediction_markets/pr158_owner_response_selection_readiness_bridge/pr158_test_support.py",
            "tests/stage1_prediction_markets/pr157_completion_materialization_bridge/test_pr157_owner_response_absent_does_not_fabricate_values.py",
            "tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py",
            "tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py",
            "tests/governance/test_qtt_owner_global_override_directive_currentization_and_internal_gate_release.py",
            "tests/tools/test_ci_branch_context.py",
            "tools/ci_branch_context.py",
            "tools/run_validation_gates.py",
            "tools/validate_pr158_owner_response_selection_readiness_bridge.py",
        }
    ),
}

GitStdout = Callable[[pathlib.Path, Sequence[str]], tuple[int, str, str]]


@dataclass(frozen=True)
class BranchContext:
    branch: str
    source: str
    git_error: str = ""


@dataclass(frozen=True)
class UpstreamBranchGatePolicy:
    gate_id: str
    upstream_pr: int
    allowed_branches: frozenset[str]
    local_repair_branches_requiring_ancestry: frozenset[str]
    detached_head_ref_branches: frozenset[str]
    main_push_allowed: bool = True


PR162_THROUGH_PR164_BRANCH_CONTEXT_BRANCHES = frozenset(
    {
        PR162_BRANCH,
        PR162A_BRANCH,
        PR162B_BRANCH,
        PR162C_BRANCH,
        PR162D_BRANCH,
        PR162D_R1_BRANCH,
        PR162R_A_BRANCH,
        PR162D_R2A_BRANCH,
        PR162R_BRANCH,
        PR162R_B_BRANCH,
        PR163_BRANCH,
        PR163_B_BRANCH,
        PR163_C_BRANCH,
        PR164_BRANCH,
        PR165_BRANCH,
        PR165_B_BRANCH,
        PR165_C_BRANCH,
        PR165_D_BRANCH,
        PR165_D2_BRANCH,
        PR166_S2_BRANCH,
        PR166_SM2_BRANCH,
        PR166_SF_R2_BRANCH,
        PR166_SM3_BRANCH,
        PR166_Q_BRANCH,
        PR166_QB_BRANCH,
        PR166_QC_BRANCH,
        PR162E_Q_BRANCH,
        PR162E_BRANCH,
        PR167_BRANCH,
        PR165_D3_BRANCH,
        PR166_SM2_BOUNDED_IDEMPOTENCE_CI_REPAIR_BRANCH,
    }
)
PR161C_THROUGH_PR164_BRANCH_CONTEXT_BRANCHES = frozenset(
    {
        PR161C_BRANCH,
        PR161D_BRANCH,
        PR161E_BRANCH,
        PR161F_BRANCH,
        *PR162_THROUGH_PR164_BRANCH_CONTEXT_BRANCHES,
    }
)
PR161B_THROUGH_PR164_BRANCH_CONTEXT_BRANCHES = frozenset(
    {
        PR161B_BRANCH,
        *PR161C_THROUGH_PR164_BRANCH_CONTEXT_BRANCHES,
    }
)
PR161A_THROUGH_PR164_BRANCH_CONTEXT_BRANCHES = frozenset(
    {
        PR161A_BRANCH,
        *PR161B_THROUGH_PR164_BRANCH_CONTEXT_BRANCHES,
    }
)
PR159R_LOCAL_REPAIR_BRANCHES_REQUIRING_ANCESTRY = frozenset(
    {
        PR159R_BRANCH_CONTEXT_REPAIR_BRANCH,
        PR159R_DETACHED_HEAD_REPAIR_BRANCH,
        PR159S_BRANCH_CONTEXT_REPAIR_BRANCH,
    }
)
PR160_LOCAL_REPAIR_BRANCHES_REQUIRING_ANCESTRY = frozenset(
    {
        PR159S_BRANCH_CONTEXT_REPAIR_BRANCH,
        PR160_MAIN_ANCESTRY_REPAIR_BRANCH,
        PR160_MAIN_PUSH_BRANCH_CONTEXT_REPAIR_BRANCH,
    }
)
PR159R_DETACHED_HEAD_REPAIR_BRANCHES = frozenset(
    {
        *PR159R_LOCAL_REPAIR_BRANCHES_REQUIRING_ANCESTRY,
        PR160_MAIN_ANCESTRY_REPAIR_BRANCH,
    }
)
PR160_DETACHED_HEAD_REPAIR_BRANCHES = frozenset(
    {
        *PR160_LOCAL_REPAIR_BRANCHES_REQUIRING_ANCESTRY,
        PR159R_DETACHED_HEAD_REPAIR_BRANCH,
    }
)
BRANCH_CONTEXT_GATE_POLICIES = {
    "PR159R": UpstreamBranchGatePolicy(
        gate_id="PR159R",
        upstream_pr=159,
        allowed_branches=frozenset(
            {
                PR159R_BRANCH,
                PR159S_BRANCH,
                PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH,
                *PR161A_THROUGH_PR164_BRANCH_CONTEXT_BRANCHES,
            }
        ),
        local_repair_branches_requiring_ancestry=(
            PR159R_LOCAL_REPAIR_BRANCHES_REQUIRING_ANCESTRY
        ),
        detached_head_ref_branches=PR159R_DETACHED_HEAD_REPAIR_BRANCHES,
    ),
    "PR159S": UpstreamBranchGatePolicy(
        gate_id="PR159S",
        upstream_pr=159,
        allowed_branches=frozenset(
            {
                PR159S_BRANCH,
                PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH,
                *PR161A_THROUGH_PR164_BRANCH_CONTEXT_BRANCHES,
            }
        ),
        local_repair_branches_requiring_ancestry=frozenset(
            {PR159S_BRANCH_CONTEXT_REPAIR_BRANCH}
        ),
        detached_head_ref_branches=frozenset(
            {
                PR159S_BRANCH_CONTEXT_REPAIR_BRANCH,
                PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH,
            }
        ),
    ),
    "PR160": UpstreamBranchGatePolicy(
        gate_id="PR160",
        upstream_pr=160,
        allowed_branches=frozenset(
            {
                PR160_BRANCH,
                PR159R_BRANCH,
                PR159S_BRANCH,
                PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH,
                *PR161A_THROUGH_PR164_BRANCH_CONTEXT_BRANCHES,
            }
        ),
        local_repair_branches_requiring_ancestry=(
            PR160_LOCAL_REPAIR_BRANCHES_REQUIRING_ANCESTRY
        ),
        detached_head_ref_branches=PR160_DETACHED_HEAD_REPAIR_BRANCHES,
    ),
    "PR161A": UpstreamBranchGatePolicy(
        gate_id="PR161A",
        upstream_pr=161,
        allowed_branches=frozenset(
            {
                PR161A_BRANCH,
                PR161A_REPAIR_BRANCH,
                PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH,
                *PR161B_THROUGH_PR164_BRANCH_CONTEXT_BRANCHES,
            }
        ),
        local_repair_branches_requiring_ancestry=frozenset(),
        detached_head_ref_branches=frozenset(
            {
                PR161A_REPAIR_BRANCH,
                PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH,
            }
        ),
    ),
    "PR161B": UpstreamBranchGatePolicy(
        gate_id="PR161B",
        upstream_pr=161,
        allowed_branches=frozenset(
            {
                PR161B_BRANCH,
                PR161B_REPAIR_BRANCH,
                PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH,
                *PR161C_THROUGH_PR164_BRANCH_CONTEXT_BRANCHES,
            }
        ),
        local_repair_branches_requiring_ancestry=frozenset(),
        detached_head_ref_branches=frozenset(
            {
                PR161B_REPAIR_BRANCH,
                PR163_C_MAIN_BRANCH_CONTEXT_REPAIR_BRANCH,
            }
        ),
    ),
    "PR162A": UpstreamBranchGatePolicy(
        gate_id="PR162A",
        upstream_pr=162,
        allowed_branches=frozenset(
            {
                PR162A_BRANCH,
                PR162B_BRANCH,
                PR162C_BRANCH,
                PR162D_BRANCH,
                PR162D_R1_BRANCH,
                PR162R_A_BRANCH,
                PR162D_R2A_BRANCH,
                PR162R_BRANCH,
                PR162R_B_BRANCH,
                PR163_BRANCH,
                PR163_B_BRANCH,
                PR163_C_BRANCH,
                PR164_BRANCH,
            }
        ),
        local_repair_branches_requiring_ancestry=frozenset(),
        detached_head_ref_branches=frozenset(),
    ),
    "PR163-C": UpstreamBranchGatePolicy(
        gate_id="PR163-C",
        upstream_pr=163,
        allowed_branches=frozenset({PR163_C_BRANCH}),
        local_repair_branches_requiring_ancestry=frozenset(),
        detached_head_ref_branches=frozenset(),
    ),
}


def _git_stdout(repo_root: pathlib.Path, args: Sequence[str]) -> tuple[int, str, str]:
    completed = subprocess.run(
        ["git", *args],
        cwd=repo_root,
        check=False,
        capture_output=True,
        text=True,
    )
    return completed.returncode, completed.stdout.strip(), completed.stderr.strip()


def github_actions_active() -> bool:
    return os.getenv("GITHUB_ACTIONS") == "true"


def normalize_branch_context(value: str) -> str:
    branch = value.strip()
    if not branch or branch == "HEAD":
        return ""
    if branch.startswith("refs/pull/"):
        return ""
    if re.match(r"^[0-9]+/(head|merge)$", branch):
        return ""
    for prefix in ("refs/heads/", "refs/remotes/origin/", "origin/"):
        if branch.startswith(prefix):
            return branch[len(prefix) :]
    return branch


def current_branch_context(
    repo_root: pathlib.Path,
    env_candidates: Sequence[str] = BRANCH_CONTEXT_ENV_CANDIDATES,
    *,
    git_stdout: GitStdout | None = None,
) -> BranchContext:
    git_stdout = git_stdout or _git_stdout
    for env_name in env_candidates:
        branch = normalize_branch_context(os.getenv(env_name, ""))
        if branch:
            return BranchContext(branch=branch, source=env_name)

    git_errors: list[str] = []
    for args in (["branch", "--show-current"], ["rev-parse", "--abbrev-ref", "HEAD"]):
        branch_rc, branch_stdout, branch_err = git_stdout(repo_root, args)
        if branch_rc != 0:
            git_errors.append(branch_err or f"git {' '.join(args)} failed")
            continue
        branch = normalize_branch_context(branch_stdout)
        if branch:
            return BranchContext(branch=branch, source=f"git {' '.join(args)}")

    return BranchContext(branch="", source="", git_error="; ".join(git_errors))


def github_actions_branch_context() -> str:
    if github_actions_active() and os.getenv("GITHUB_EVENT_NAME") == "pull_request":
        return github_actions_head_ref_branch_context()
    for env_name in ("GITHUB_HEAD_REF", "GITHUB_REF_NAME", "GITHUB_REF"):
        branch = normalize_branch_context(os.getenv(env_name, ""))
        if branch:
            return branch
    return ""


def github_actions_head_ref_branch_context() -> str:
    return normalize_branch_context(os.getenv("GITHUB_HEAD_REF", ""))


def github_actions_pull_request_detached_context_active(
    *,
    branch_returncode: int | None = None,
    branch: str = "",
) -> bool:
    if not github_actions_active():
        return False
    event_name = os.getenv("GITHUB_EVENT_NAME", "")
    github_ref = os.getenv("GITHUB_REF", "")
    github_ref_name = os.getenv("GITHUB_REF_NAME", "")
    pull_request_event = event_name in {"pull_request", "pull_request_target"}
    pull_request_ref = (
        github_ref.startswith("refs/pull/")
        or re.match(r"^[0-9]+/(head|merge)$", github_ref_name) is not None
    )
    if branch_returncode is None:
        return pull_request_event or pull_request_ref

    merge_ref = (
        re.match(r"^refs/(?:remotes/)?pull/[0-9]+/merge$", github_ref) is not None
        or re.match(r"^[0-9]+/merge$", github_ref_name) is not None
    )
    detached_branch = branch_returncode != 0 or branch.strip() in {"", "HEAD"}
    return merge_ref or (pull_request_event and detached_branch)


def github_actions_main_push_context_active() -> bool:
    if not github_actions_active():
        return False
    return (
        os.getenv("GITHUB_EVENT_NAME") == "push"
        and os.getenv("GITHUB_REF") == "refs/heads/main"
        and os.getenv("GITHUB_REF_NAME") == "main"
    )


def normalize_upstream_branch_gate(value: str | int) -> str:
    if isinstance(value, int):
        return f"PR{value}"
    gate_id = str(value).strip().upper().replace("_", "-")
    if gate_id == "PR163C":
        return "PR163-C"
    return gate_id


def upstream_branch_gate_policy(value: str | int) -> UpstreamBranchGatePolicy:
    gate_id = normalize_upstream_branch_gate(value)
    try:
        return BRANCH_CONTEXT_GATE_POLICIES[gate_id]
    except KeyError as exc:
        raise KeyError(f"unknown upstream branch gate: {value!r}") from exc


def upstream_branch_gate_pr_number(value: str | int) -> int | None:
    gate_id = normalize_upstream_branch_gate(value)
    match = re.match(r"^PR(?P<number>[0-9]+)", gate_id)
    if match is None:
        return None
    return int(match.group("number"))


def is_explicit_repair_branch_allowed_for_upstream_pr_gate(
    branch: str,
    upstream_gate: str | int,
) -> bool:
    normalized = normalize_branch_context(branch)
    if not is_repair_branch(normalized):
        return False
    policy = upstream_branch_gate_policy(upstream_gate)
    return (
        normalized in policy.allowed_branches
        or normalized in policy.local_repair_branches_requiring_ancestry
        or normalized in policy.detached_head_ref_branches
    )


def is_branch_allowed_for_upstream_pr_gate(
    branch: str,
    upstream_gate: str | int,
    *,
    ancestry_present: bool = False,
    include_main: bool = False,
) -> bool:
    normalized = normalize_branch_context(branch)
    if not normalized:
        return False
    policy = upstream_branch_gate_policy(upstream_gate)
    if (
        is_idempotence_runtime_containment_hardening_branch(normalized)
        or is_validation_infrastructure_branch(normalized)
        or is_validation_execution_branch(normalized)
        or is_owner_authorized_validation_branch(normalized)
    ):
        return True
    if normalized == "main":
        return include_main and ancestry_present
    if normalized in policy.allowed_branches:
        return True
    gate_pr_number = upstream_branch_gate_pr_number(upstream_gate)
    branch_pr_number = roadmap_pr_number(normalized)
    if (
        ancestry_present
        and gate_pr_number is not None
        and branch_pr_number is not None
        and branch_pr_number >= gate_pr_number
    ):
        return True
    return (
        normalized in policy.local_repair_branches_requiring_ancestry
        and ancestry_present
    )


def is_pull_request_detached_head_context_allowed_for_upstream_pr_gate(
    branch_context: str,
    upstream_gate: str | int,
) -> bool:
    normalized = normalize_branch_context(branch_context)
    if not normalized:
        return False
    policy = upstream_branch_gate_policy(upstream_gate)
    return (
        is_idempotence_runtime_containment_hardening_branch(normalized)
        or is_validation_infrastructure_branch(normalized)
        or is_validation_execution_branch(normalized)
        or is_owner_authorized_validation_branch(normalized)
        or normalized in policy.allowed_branches
        or normalized in policy.local_repair_branches_requiring_ancestry
        or normalized in policy.detached_head_ref_branches
        or (
            upstream_branch_gate_pr_number(upstream_gate) is not None
            and roadmap_pr_number(normalized) is not None
            and roadmap_pr_number(normalized)
            >= upstream_branch_gate_pr_number(upstream_gate)
        )
    )


def is_main_push_context_allowed_for_upstream_pr_gate(
    branch_context: str,
    upstream_gate: str | int,
    *,
    ancestry_present: bool,
) -> bool:
    return (
        github_actions_main_push_context_active()
        and upstream_branch_gate_policy(upstream_gate).main_push_allowed
        and normalize_branch_context(branch_context) == "main"
        and ancestry_present
    )


def changed_path_allowed_for_explicit_repair_branch(branch: str, path: str) -> bool:
    normalized = normalize_branch_context(branch)
    if not is_repair_branch(normalized):
        return False
    return is_explicit_downstream_repair_changed_path(normalized, path)


def is_validation_infrastructure_branch(branch: str) -> bool:
    normalized = normalize_branch_context(branch)
    return normalized in VALIDATION_INFRASTRUCTURE_BRANCHES


def is_validation_execution_branch(branch: str) -> bool:
    normalized = normalize_branch_context(branch)
    return normalized in VALIDATION_EXECUTION_BRANCHES


def _g1_governance_checkout_head(repo_root: pathlib.Path) -> str:
    branch_rc, branch, _ = _git_stdout(repo_root, ["symbolic-ref", "--quiet", "HEAD"])
    if not github_actions_active():
        if (branch_rc, branch) != (0, f"refs/heads/{G1_TREASURY_VALIDATION_GOVERNANCE_BRANCH}"):
            return ""
        rc, head, _ = _git_stdout(repo_root, ["rev-parse", "--verify", "HEAD"])
        return head if rc == 0 else ""

    pull_ref = re.fullmatch(r"refs/pull/([1-9][0-9]*)/merge", os.getenv("GITHUB_REF", ""))
    if (
        branch_rc != 1
        or not pull_ref
        or os.getenv("GITHUB_REF_NAME") != f"{pull_ref[1]}/merge"
        or os.getenv("GITHUB_EVENT_NAME") != "pull_request"
        or os.getenv("GITHUB_HEAD_REF") != G1_TREASURY_VALIDATION_GOVERNANCE_BRANCH
        or os.getenv("GITHUB_BASE_REF") != "main"
        or os.getenv("GITHUB_REPOSITORY") != _G1_GOVERNANCE_REPOSITORY
    ):
        return ""
    rc, merge, _ = _git_stdout(
        repo_root, ["--no-replace-objects", "show", "-s", "--format=%H %T %P", "HEAD"]
    )
    merge_fields = merge.split()
    if rc or len(merge_fields) != 4:
        return ""
    merge_sha, merge_tree, base, head = merge_fields
    if merge_sha != os.getenv("GITHUB_SHA") or base != G1_TREASURY_VALIDATION_GOVERNANCE_BASE:
        return ""

    event = json.loads(pathlib.Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    if type(event["number"]) is not int or str(event["number"]) != pull_ref[1]:
        return ""
    request = event["pull_request"]
    for role, ref, sha in (
        ("head", G1_TREASURY_VALIDATION_GOVERNANCE_BRANCH, head),
        ("base", "main", base),
    ):
        endpoint = request[role]
        if (
            endpoint["ref"] != ref
            or endpoint["sha"] != sha
            or endpoint["repo"]["full_name"] != _G1_GOVERNANCE_REPOSITORY
        ):
            return ""
    rc, head_tree, _ = _git_stdout(
        repo_root, ["--no-replace-objects", "rev-parse", "--verify", f"{head}^{{tree}}"]
    )
    return head if (rc, head_tree) == (0, merge_tree) else ""


def _g1_governance_postimages_match(repo_root: pathlib.Path, head: str) -> bool:
    rc, parent, _ = _git_stdout(
        repo_root, ["--no-replace-objects", "show", "-s", "--format=%P", head]
    )
    if (rc, parent) != (0, _G1_GOVERNANCE_ENROLLMENT):
        return False
    delta = subprocess.check_output(
        [
            "git", "--no-replace-objects", "diff-tree", "--raw", "--no-abbrev",
            "--no-commit-id", "--no-renames", "--ignore-submodules=none", "-r", "-z",
            G1_TREASURY_VALIDATION_GOVERNANCE_BASE, head, "--",
        ],
        cwd=repo_root,
    )
    entries = delta.split(b"\0")[:-1]
    if len(entries) != 2 * len(G1_TREASURY_VALIDATION_GOVERNANCE_PATHS):
        return False
    postimages: dict[str, str] = {}
    for metadata, path_bytes in zip(entries[::2], entries[1::2], strict=True):
        match = re.fullmatch(rb":100644 100644 [0-9a-f]{40} ([0-9a-f]{40}) M", metadata)
        path = path_bytes.decode("utf-8")
        if not match or path not in G1_TREASURY_VALIDATION_GOVERNANCE_PATHS:
            return False
        postimages[path] = match[1].decode("ascii")
    if set(postimages) != G1_TREASURY_VALIDATION_GOVERNANCE_PATHS:
        return False
    if any(postimages[path] != blob for path, blob in _G1_GOVERNANCE_POSTIMAGES.items()):
        return False

    source = subprocess.check_output(
        ["git", "--no-replace-objects", "cat-file", "blob", postimages[_G1_GOVERNANCE_CONTEXT_PATH]],
        cwd=repo_root,
    )
    # Only the exact digest assignment is zeroed to avoid a self-referential hash.
    expected = _G1_GOVERNANCE_CONTEXT_SHA256
    assignment = f'\n_G1_GOVERNANCE_CONTEXT_SHA256 = "{expected}"\n'.encode("ascii")
    neutral = assignment.replace(expected.encode("ascii"), b"0" * 64)
    if source.count(assignment) != 1:
        return False
    if sha256(source.replace(assignment, neutral)).hexdigest() != expected:
        return False

    paths = sorted(postimages)
    if any((repo_root / path).is_symlink() for path in paths):
        return False
    rc, worktree, _ = _git_stdout(repo_root, ["hash-object", "--no-filters", "--", *paths])
    if rc or worktree.splitlines() != [postimages[path] for path in paths]:
        return False
    rc, _, _ = _git_stdout(repo_root, ["diff", "--cached", "--quiet", "HEAD", "--", *paths])
    return rc == 0


def g1_governance_checkout_admitted(repo_root: pathlib.Path) -> bool:
    """Recognize the one reviewed governance child in a native PR or local checkout."""
    try:
        head = _g1_governance_checkout_head(repo_root)
        return bool(head and _g1_governance_postimages_match(repo_root, head))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return False


def _l09_receiver_commit(repo_root: pathlib.Path, ref: str) -> list[str]:
    rc, output, _ = _git_stdout(repo_root, ["--no-replace-objects", "show", "-s", "--format=%H %T %P", ref])
    fields = output.split()
    if rc or not all(re.fullmatch(r"[0-9a-f]{40}", field) for field in fields):
        return []
    return fields


def _l09_receiver_checkout(repo_root: pathlib.Path, branch: str) -> tuple[str, str, str] | None:
    branch_rc, symbolic, _ = _git_stdout(repo_root, ["symbolic-ref", "--quiet", "HEAD"])
    fields = _l09_receiver_commit(repo_root, "HEAD")
    if not github_actions_active():
        required_fields = 3 if branch in _L09_SINGLE_PARENT_BRANCHES else 4
        if (branch_rc, symbolic) != (0, f"refs/heads/{branch}") or len(fields) != required_fields:
            return None
        head, _, base = fields[:3]
        return base, head, head

    pull_ref = re.fullmatch(r"refs/pull/([1-9][0-9]*)/merge", os.getenv("GITHUB_REF", ""))
    if (branch_rc != 1 or len(fields) != 4 or not pull_ref
        or os.getenv("GITHUB_REF_NAME") != f"{pull_ref[1]}/merge"
        or os.getenv("GITHUB_EVENT_NAME") != "pull_request" or os.getenv("GITHUB_HEAD_REF") != branch
        or os.getenv("GITHUB_BASE_REF") != "main" or os.getenv("GITHUB_REPOSITORY") != _G1_GOVERNANCE_REPOSITORY):
        return None
    merge_sha, _, base, head = fields
    if os.getenv("GITHUB_SHA") != merge_sha:
        return None
    event = json.loads(pathlib.Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    if type(event["number"]) is not int or str(event["number"]) != pull_ref[1]:
        return None
    for role, ref, sha in (("base", "main", base), ("head", branch, head)):
        endpoint = event["pull_request"][role]
        if endpoint["ref"] != ref or endpoint["sha"] != sha or endpoint["repo"]["full_name"] != _G1_GOVERNANCE_REPOSITORY:
            return None
    return base, head, merge_sha


def _l09_receiver_delta(repo_root: pathlib.Path, base: str, head: str) -> dict[str, tuple[str, str]]:
    raw = subprocess.check_output(
        ["git", "--no-replace-objects", "diff-tree", "--raw", "--no-abbrev", "--no-commit-id",
         "--no-renames", "--ignore-submodules=none", "-r", "-z", base, head, "--"], cwd=repo_root,
    ).split(b"\0")[:-1]
    entries = {}
    for metadata, path in zip(raw[::2], raw[1::2], strict=True):
        change = re.fullmatch(rb":(100644|000000) 100644 ([0-9a-f]{40}) ([0-9a-f]{40}) ([AM])", metadata)
        if not change or (change[1] == b"000000") != (change[4] == b"A"):
            raise ValueError("L09 receiver candidate contains an unapproved Git path shape")
        entries[path.decode("utf-8")] = change[4].decode("ascii"), change[3].decode("ascii")
    return entries


def _l09_receiver_governance_matches(repo_root: pathlib.Path, head: str) -> bool:
    fields = _l09_receiver_commit(repo_root, head)
    protected_base = L09_TREASURY_RECEIVER_GOVERNANCE_BASE
    if len(fields) != 3 or fields[2] != protected_base:
        return False
    delta = _l09_receiver_delta(repo_root, protected_base, head)
    if (set(delta) != L09_TREASURY_RECEIVER_GOVERNANCE_PATHS
        or any(delta[path] != postimage for path, postimage in _L09_RECEIVER_GOVERNANCE_POSTIMAGES.items())
        or delta[_G1_GOVERNANCE_CONTEXT_PATH][0] != "M"):
        return False
    context = subprocess.check_output(
        ["git", "--no-replace-objects", "cat-file", "blob", delta[_G1_GOVERNANCE_CONTEXT_PATH][1]], cwd=repo_root,
    )
    digest = _L09_RECEIVER_GOVERNANCE_CONTEXT_BLAKE2B
    assignment = f'\n_L09_RECEIVER_GOVERNANCE_CONTEXT_BLAKE2B = "{digest}"\n'.encode("ascii")
    if context.count(assignment) != 1:
        return False
    neutral = assignment.replace(digest.encode("ascii"), b"0" * 64)
    return blake2b(context.replace(assignment, neutral), digest_size=32).hexdigest() == digest


def _l09_paired_governance_matches(repo_root: pathlib.Path, fields: list[str], branch: str) -> bool:
    base, tree, paths, registry_blob, digest_name, digest = _L09_PAIRED_GOVERNANCE[branch]
    if (len(fields) != 3 or fields[2] != base
        or _l09_receiver_commit(repo_root, base)[:2] != [base, tree]):
        return False
    delta = _l09_receiver_delta(repo_root, base, fields[0])
    if (set(delta) != paths
        or delta["tools/validation_scope_registry.py"] != ("M", registry_blob)
        or delta[_G1_GOVERNANCE_CONTEXT_PATH][0] != "M"):
        return False
    if branch == L09_TREASURY_OWNER_ACTION_GOVERNANCE_BRANCH:
        from tools.validation_scope_registry import L09_TREASURY_OWNER_ACTION_GOVERNANCE_FIXTURE_POSTIMAGE

        if delta[L09_TREASURY_OWNER_ACTION_GOVERNANCE_FIXTURE_PATH] != L09_TREASURY_OWNER_ACTION_GOVERNANCE_FIXTURE_POSTIMAGE:
            return False
    if (
        branch == L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_BRANCH
        and delta[_L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_FIXTURE_PATH] != _L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_FIXTURE_POSTIMAGE
    ):
        return False
    if (
        branch == L09_COMMISSIONING_CONTROLS_GOVERNANCE_BRANCH
        and delta[_L09_COMMISSIONING_CONTROLS_GOVERNANCE_FIXTURE_PATH] != _L09_COMMISSIONING_CONTROLS_GOVERNANCE_FIXTURE_POSTIMAGE
    ):
        return False
    if branch == L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_BRANCH and any(
        delta[path] != postimage for path, postimage in _L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_POSTIMAGES.items()
    ):
        return False
    context = subprocess.check_output(
        ["git", "--no-replace-objects", "cat-file", "blob", delta[_G1_GOVERNANCE_CONTEXT_PATH][1]], cwd=repo_root,
    )
    assignment = f'\n{digest_name} = "{digest}"\n'.encode("ascii")
    if context.count(assignment) != 1:
        return False
    neutral = assignment.replace(digest.encode("ascii"), b"0" * 64)
    return blake2b(context.replace(assignment, neutral), digest_size=32).hexdigest() == digest


def l09_receiver_checkout_admitted(repo_root: pathlib.Path, branch: str) -> bool:
    """Admit an exact reviewed L09 governance or product checkout."""
    from tools.validation_scope_registry import (
        L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_POSTIMAGES,
        L09_OWNER_ENROLLMENT_DIAGNOSTIC_POSTIMAGES,
        L09_TREASURY_OWNER_ACTION_923_POSTIMAGES,
        L09_TREASURY_OWNER_ACTION_POSTIMAGES,
        L09_SYNTHETIC_HANDOFF_POSTIMAGES,
        L09_TREASURY_RECEIVER_POSTIMAGES,
        L09_TREASURY_REHEARSAL_928_POSTIMAGES,
        L09_TREASURY_STATION_932_POSTIMAGES,
        L09_TREASURY_EXPIRY_POSTIMAGES,
        L09_COMMISSIONING_CONTROLS_POSTIMAGES,
        L09_OWNER_INTEGRATION_POSTIMAGES,
        L09_BOTTOMA_HELLO_POSTIMAGES,
        L09_DEDICATED_OFFLINE_POSTIMAGES,
        L09_TREASURY_DESKTOP_973_POSTIMAGES,
        L09_LP08_MATH06_969_POSTIMAGES,
        L09_TREASURY_PAIR_964_POSTIMAGES,
        L09_DEDICATED_OFFLINE_959_POSTIMAGES,
        L09_WINDOWS_BOOTSTRAP_REPAIR_POSTIMAGES,
    )

    if branch not in L09_TREASURY_RECEIVER_SCOPE_BRANCHES:
        return False
    try:
        checkout = _l09_receiver_checkout(repo_root, branch)
        if checkout is None:
            return False
        base, head, tested = checkout
        head_fields = _l09_receiver_commit(repo_root, head)
        tested_fields = _l09_receiver_commit(repo_root, tested)
        required_fields = 3 if branch in _L09_SINGLE_PARENT_BRANCHES else 4
        if len(head_fields) != required_fields or head_fields[1] != tested_fields[1]:
            return False
        if branch in _L09_PAIRED_GOVERNANCE:
            if base != _L09_PAIRED_GOVERNANCE[branch][0] or not _l09_paired_governance_matches(repo_root, head_fields, branch):
                return False
        elif branch in _L09_PAIRED_PRODUCT_GOVERNANCE:
            governance_branch = _L09_PAIRED_PRODUCT_GOVERNANCE[branch]
            protected_base = _L09_PAIRED_GOVERNANCE[governance_branch][0]
            approved_base = _l09_receiver_commit(repo_root, base)
            if head_fields[2] != base or len(approved_base) != 4 or approved_base[2] != protected_base:
                return False
            governance = _l09_receiver_commit(repo_root, approved_base[3])
            postimages = {
                L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_BRANCH: L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_POSTIMAGES,
                L09_OWNER_ENROLLMENT_DIAGNOSTIC_BRANCH: L09_OWNER_ENROLLMENT_DIAGNOSTIC_POSTIMAGES,
                L09_TREASURY_OWNER_ACTION_923_BRANCH: L09_TREASURY_OWNER_ACTION_923_POSTIMAGES,
                L09_TREASURY_OWNER_ACTION_BRANCH: L09_TREASURY_OWNER_ACTION_POSTIMAGES,
                L09_TREASURY_REHEARSAL_928_BRANCH: L09_TREASURY_REHEARSAL_928_POSTIMAGES,
                L09_TREASURY_STATION_932_BRANCH: L09_TREASURY_STATION_932_POSTIMAGES,
                L09_TREASURY_EXPIRY_BRANCH: L09_TREASURY_EXPIRY_POSTIMAGES,
                L09_COMMISSIONING_CONTROLS_BRANCH: L09_COMMISSIONING_CONTROLS_POSTIMAGES,
                L09_OWNER_INTEGRATION_BRANCH: L09_OWNER_INTEGRATION_POSTIMAGES,
                L09_BOTTOMA_HELLO_BRANCH: L09_BOTTOMA_HELLO_POSTIMAGES,
                L09_DEDICATED_OFFLINE_BRANCH: L09_DEDICATED_OFFLINE_POSTIMAGES,
                L09_TREASURY_DESKTOP_973_BRANCH: L09_TREASURY_DESKTOP_973_POSTIMAGES,
                L09_LP08_MATH06_969_BRANCH: L09_LP08_MATH06_969_POSTIMAGES,
                L09_TREASURY_PAIR_964_BRANCH: L09_TREASURY_PAIR_964_POSTIMAGES,
                L09_DEDICATED_OFFLINE_959_BRANCH: L09_DEDICATED_OFFLINE_959_POSTIMAGES,
                L09_SYNTHETIC_HANDOFF_BRANCH: L09_SYNTHETIC_HANDOFF_POSTIMAGES,
                L09_WINDOWS_BOOTSTRAP_REPAIR_BRANCH: L09_WINDOWS_BOOTSTRAP_REPAIR_POSTIMAGES,
            }[branch]
            if (not _l09_paired_governance_matches(repo_root, governance, governance_branch)
                or approved_base[1] != governance[1] or _l09_receiver_delta(repo_root, base, tested) != postimages):
                return False
        elif branch == L09_TREASURY_RECEIVER_GOVERNANCE_BRANCH:
            if base != L09_TREASURY_RECEIVER_GOVERNANCE_BASE or not _l09_receiver_governance_matches(repo_root, head):
                return False
        else:
            approved_base = _l09_receiver_commit(repo_root, base)
            published = _L09_RECEIVER_PUBLISHED_PRODUCT_HEAD
            published_identity = [published, _L09_RECEIVER_PUBLISHED_PRODUCT_TREE, L09_TREASURY_RECEIVER_GOVERNANCE_BASE]
            if (head_fields[2:] != [base, published]
                or _l09_receiver_commit(repo_root, published) != published_identity
                or len(approved_base) != 4
                or approved_base[2] != L09_TREASURY_RECEIVER_GOVERNANCE_BASE
                or not _l09_receiver_governance_matches(repo_root, approved_base[3])
                or approved_base[1] != _l09_receiver_commit(repo_root, approved_base[3])[1]
                or _l09_receiver_delta(repo_root, base, tested) != L09_TREASURY_RECEIVER_POSTIMAGES):
                return False
        delta = _l09_receiver_delta(repo_root, base, tested)
        if branch in _L09_PAIRED_PRODUCT_GOVERNANCE:
            # An exact product delta needs the sealed policy on disk as well.
            delta.update(_l09_receiver_delta(repo_root, protected_base, base))
        paths = sorted(delta)
        if any((repo_root / path).is_symlink() for path in paths):
            return False
        rc, worktree, _ = _git_stdout(repo_root, ["hash-object", "--no-filters", "--", *paths])
        if rc or worktree.splitlines() != [delta[path][1] for path in paths]:
            return False
        rc, changes, _ = _git_stdout(repo_root, ["status", "--porcelain=v1", "--untracked-files=all"])
        return rc == 0 and not changes
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError):
        return False


def is_owner_authorized_validation_branch(branch: str) -> bool:
    """Recognize an exact validation-only branch without roadmap authority."""

    normalized = normalize_branch_context(branch)
    if normalized in L09_TREASURY_RECEIVER_SCOPE_BRANCHES:
        return l09_receiver_checkout_admitted(pathlib.Path(__file__).resolve().parents[1], normalized)
    if normalized == G1_TREASURY_VALIDATION_GOVERNANCE_BRANCH:
        return g1_governance_checkout_admitted(pathlib.Path(__file__).resolve().parents[1])
    if (
        normalized == G1_TREASURY_NO_LLM_QUALIFICATION_BRANCH
        and github_actions_pull_request_detached_context_active()
    ):
        return os.getenv("GITHUB_HEAD_REF") == G1_TREASURY_NO_LLM_QUALIFICATION_BRANCH
    return normalized in OWNER_AUTHORIZED_VALIDATION_BRANCHES


def is_validation_infrastructure_changed_path(branch: str, path: str) -> bool:
    if not is_validation_infrastructure_branch(branch):
        return False
    normalized = path.replace("\\", "/")
    return (
        normalized in VALIDATION_INFRASTRUCTURE_CHANGED_PATHS
        or _is_pr165_scoring_changed_path(normalized)
        or _is_pr165_b_condition_memory_changed_path(normalized)
        or _is_pr165_c_memory_consumer_changed_path(normalized)
        or _is_pr165_d_scenario_selection_changed_path(normalized)
        or _is_pr165_d2_score_refreshed_selection_changed_path(normalized)
        or _is_pr165_d3_quantum_selection_changed_path(normalized)
        or _is_pr166_s_replay_paper_retest_changed_path(normalized)
        or _is_pr166_sm_score_memory_refresh_changed_path(normalized)
        or _is_pr166_sf_repair_materialization_changed_path(normalized)
        or _is_pr166_s2_replay_paper_retest_changed_path(normalized)
        or _is_pr166_sm2_score_memory_refresh_changed_path(normalized)
        or _is_pr166_sf_r2_targeted_conversion_repair_changed_path(normalized)
        or _is_pr166_sm3_score_memory_refresh_changed_path(normalized)
        or _is_pr166_q_quantum_classical_hybrid_changed_path(normalized)
        or _is_pr166_qb_bounded_quantum_benchmark_changed_path(normalized)
    )


def is_idempotence_runtime_containment_hardening_changed_path(
    branch: str,
    path: str,
) -> bool:
    normalized_path = path.replace("\\", "/")
    return (
        normalize_branch_context(branch)
        == IDEMPOTENCE_RUNTIME_CONTAINMENT_HARDENING_BRANCH
        and normalized_path in IDEMPOTENCE_RUNTIME_CONTAINMENT_HARDENING_CHANGED_PATHS
    )


def is_idempotence_runtime_containment_hardening_branch(branch: str) -> bool:
    return (
        normalize_branch_context(branch)
        == IDEMPOTENCE_RUNTIME_CONTAINMENT_HARDENING_BRANCH
    )


def is_repair_branch(branch: str) -> bool:
    return branch.startswith(REPAIR_BRANCH_PREFIX)


def is_main_cumulative_branch(branch: str) -> bool:
    return (
        branch == "main"
        or branch in VALIDATION_INFRASTRUCTURE_BRANCHES
        or branch.startswith(MAIN_CUMULATIVE_BRANCH_PREFIX)
    )


def roadmap_pr_number(branch: str) -> int | None:
    if normalize_branch_context(branch).startswith(PR208_CI_RUNTIME_RATIONALIZATION_BRANCH):
        return None
    match = re.match(r"^pr(?P<number>[0-9]+)[a-z]*-", branch)
    if match is None:
        return None
    return int(match.group("number"))


def is_same_pr_repair_branch(branch: str, pr_number: int) -> bool:
    if not is_repair_branch(branch):
        return False
    repair_target = branch[len(REPAIR_BRANCH_PREFIX) :]
    return roadmap_pr_number(repair_target) == pr_number


def pr_branch_ancestry_ref_candidates(branch: str) -> tuple[str, ...]:
    normalized = normalize_branch_context(branch)
    if not normalized:
        return ()
    return (
        normalized,
        f"refs/heads/{normalized}",
        f"origin/{normalized}",
        f"refs/remotes/origin/{normalized}",
    )


def pr_branch_ancestry_present(
    repo_root: pathlib.Path,
    branch: str,
    *,
    descendant: str = "HEAD",
    git_stdout: GitStdout | None = None,
) -> bool:
    git_stdout = git_stdout or _git_stdout
    for ancestor_ref in pr_branch_ancestry_ref_candidates(branch):
        ancestor_rc, _ancestor_out, _ancestor_err = git_stdout(
            repo_root,
            ["merge-base", "--is-ancestor", ancestor_ref, descendant],
        )
        if ancestor_rc == 0:
            return True
    return False


def github_merge_commit_subject_mentions_branch(subject: str, branch: str) -> bool:
    normalized = normalize_branch_context(branch)
    if not normalized:
        return False
    return (
        re.match(
            rf"^Merge pull request #[0-9]+ from [^\s/]+/{re.escape(normalized)}$",
            subject.strip(),
        )
        is not None
    )


def pr_branch_merged_ancestry_present(
    repo_root: pathlib.Path,
    branch: str,
    *,
    descendant: str = "HEAD",
    git_stdout: GitStdout | None = None,
) -> bool:
    git_stdout = git_stdout or _git_stdout
    if pr_branch_ancestry_present(
        repo_root,
        branch,
        descendant=descendant,
        git_stdout=git_stdout,
    ):
        return True

    normalized = normalize_branch_context(branch)
    if not normalized:
        return False
    log_rc, log_out, _log_err = git_stdout(
        repo_root,
        [
            "log",
            "--format=%s",
            "--fixed-strings",
            f"--grep=/{normalized}",
            descendant,
        ],
    )
    if log_rc != 0:
        return False
    return any(
        github_merge_commit_subject_mentions_branch(line, normalized)
        for line in log_out.splitlines()
    )


def _shallow_repository(
    repo_root: pathlib.Path,
    *,
    git_stdout: GitStdout,
) -> bool:
    shallow_rc, shallow_out, _shallow_err = git_stdout(
        repo_root,
        ["rev-parse", "--is-shallow-repository"],
    )
    return shallow_rc == 0 and shallow_out.strip().lower() == "true"


def _refresh_shallow_repository_history(
    repo_root: pathlib.Path,
    *,
    git_stdout: GitStdout,
) -> bool:
    fetch_attempts = (
        ["fetch", "--no-tags", "--prune", "--unshallow", "origin"],
        ["fetch", "--no-tags", "--prune", "--depth=2147483647", "origin"],
    )
    for args in fetch_attempts:
        fetch_rc, _fetch_out, _fetch_err = git_stdout(repo_root, args)
        if fetch_rc == 0:
            return True
    return False


def pr_branch_merged_ancestry_present_with_shallow_refresh(
    repo_root: pathlib.Path,
    branch: str,
    *,
    descendant: str = "HEAD",
    git_stdout: GitStdout | None = None,
) -> bool:
    git_stdout = git_stdout or _git_stdout
    if pr_branch_merged_ancestry_present(
        repo_root,
        branch,
        descendant=descendant,
        git_stdout=git_stdout,
    ):
        return True
    if not _shallow_repository(repo_root, git_stdout=git_stdout):
        return False
    if not _refresh_shallow_repository_history(repo_root, git_stdout=git_stdout):
        return False
    return pr_branch_merged_ancestry_present(
        repo_root,
        branch,
        descendant=descendant,
        git_stdout=git_stdout,
    )


def _explicit_downstream_repair_branch_pr_number(branch: str) -> int | None:
    return EXPLICIT_DOWNSTREAM_REPAIR_BRANCH_PR_NUMBERS.get(branch)


def is_explicit_downstream_repair_branch_context_allowed(
    branch: str,
    *,
    upstream_pr: int,
) -> bool:
    normalized = normalize_branch_context(branch)
    if not is_repair_branch(normalized):
        return False
    repair_pr = _explicit_downstream_repair_branch_pr_number(normalized)
    return (
        repair_pr is not None
        and repair_pr > upstream_pr
        and (
            normalized
            in EXPLICIT_DOWNSTREAM_REPAIR_BRANCH_CONTEXT_ALLOWANCES.get(
                upstream_pr,
                frozenset(),
            )
        )
    )


def is_explicit_downstream_repair_changed_path(branch: str, path: str) -> bool:
    branch = normalize_branch_context(branch)
    normalized = path.replace("\\", "/")
    if branch == ENGVR_IMPLEMENTATION_BRANCH:
        return normalized in ENGVR_CHANGED_PATHS
    exact_repair_scope = EXPLICIT_DOWNSTREAM_REPAIR_BRANCH_CHANGED_PATHS.get(branch)
    if is_repair_branch(branch) and exact_repair_scope is not None:
        return normalized in exact_repair_scope
    if is_idempotence_runtime_containment_hardening_changed_path(branch, normalized):
        return True
    if is_pr168_gfp_changed_path(normalized, branch):
        return True
    if (
        is_pr_or_later_branch(
            branch,
            152,
            allow_main=False,
            allow_repair=False,
        )
        and normalized in PR152_CURRENTIZATION_AFTER_FASTFAIL_MERGE_CHANGED_PATHS
    ):
        return True
    if branch == PR163_BRANCH:
        return normalized in PR163_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR163_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR163_B_BRANCH:
        return normalized in PR163_B_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR163_B_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR163_C_BRANCH:
        return normalized in PR163_C_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR163_C_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR164_BRANCH:
        return normalized in PR164_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR164_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR165_BRANCH:
        return _is_pr165_scoring_changed_path(normalized)
    if branch == PR165_B_BRANCH:
        return _is_pr165_b_condition_memory_changed_path(normalized)
    if branch == PR165_C_BRANCH:
        return _is_pr165_c_memory_consumer_changed_path(normalized)
    if branch == PR165_D_BRANCH:
        return _is_pr165_d_scenario_selection_changed_path(normalized)
    if branch == PR165_D2_MAIN_PUSH_BRANCH_CONTEXT_REPAIR_BRANCH:
        return normalized in PR165_D2_MAIN_PUSH_BRANCH_CONTEXT_REPAIR_CHANGED_PATHS
    if branch == PR165_D2_BRANCH:
        return _is_pr165_d2_score_refreshed_selection_changed_path(normalized)
    if branch == PR165_D3_BRANCH:
        return _is_pr165_d3_quantum_selection_changed_path(normalized)
    if branch == PR166_S_BRANCH:
        return _is_pr166_s_replay_paper_retest_changed_path(normalized)
    if branch == PR166_SM_BRANCH:
        return _is_pr166_sm_score_memory_refresh_changed_path(normalized)
    if branch == PR166_SF_BRANCH:
        return _is_pr166_sf_repair_materialization_changed_path(normalized)
    if branch == PR166_S2_BRANCH:
        return _is_pr166_s2_replay_paper_retest_changed_path(normalized)
    if branch == PR166_SM2_BRANCH:
        return _is_pr166_sm2_score_memory_refresh_changed_path(normalized)
    if branch == PR166_SF_R2_BRANCH:
        return _is_pr166_sf_r2_targeted_conversion_repair_changed_path(normalized)
    if branch == PR166_SM3_BRANCH:
        return _is_pr166_sm3_score_memory_refresh_changed_path(normalized)
    if branch == PR166_Q_BRANCH:
        return _is_pr166_q_quantum_classical_hybrid_changed_path(normalized)
    if branch == PR166_QB_BRANCH:
        return _is_pr166_qb_bounded_quantum_benchmark_changed_path(normalized)
    if branch == PR166_QC_BRANCH:
        return _is_pr166_qc_quantum_selected_replay_paper_changed_path(normalized)
    if branch == PR162E_Q_BRANCH:
        return _is_pr162e_q_quantum_automapper_changed_path(normalized)
    if branch == PR162E_BRANCH:
        return _is_pr162e_plugin_framework_changed_path(normalized)
    if branch == PR167_BRANCH:
        return _is_pr167_open_trade_simulator_changed_path(normalized)
    if branch == PR162R_B_BRANCH:
        return normalized in PR162R_B_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR162R_B_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR162R_BRANCH:
        return normalized in PR162R_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR162R_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR162D_R2A_BRANCH:
        return normalized in PR162D_R2A_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR162D_R2A_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR162R_A_BRANCH:
        return normalized in PR162R_A_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR162R_A_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR162D_R1_BRANCH:
        return normalized in PR162D_R1_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR162D_R1_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR162D_BRANCH:
        return normalized in PR162D_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR162D_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR162C_BRANCH:
        return normalized in PR162C_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR162C_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR162B_BRANCH:
        return normalized in PR162B_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR162B_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR162A_BRANCH:
        return normalized in PR162A_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR162A_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR162_BRANCH:
        return normalized in PR162_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR162_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR161F_BRANCH:
        return normalized in PR161F_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR161F_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR161E_BRANCH:
        return normalized in PR161E_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR161E_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR161D_BRANCH:
        return normalized in PR161D_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR161D_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR161C_BRANCH:
        return normalized in PR161C_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR161C_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR159_BRANCH:
        return normalized in PR159_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR159_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR159S_BRANCH or ci_branch_context_pr159s_repair(branch):
        return normalized in PR159S_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR159S_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch in {
        PR159R_BRANCH,
        PR159R_BRANCH_CONTEXT_REPAIR_BRANCH,
        PR159R_DETACHED_HEAD_REPAIR_BRANCH,
    }:
        return normalized in PR159R_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR159R_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch in {
        PR160_BRANCH,
        PR160_MAIN_ANCESTRY_REPAIR_BRANCH,
        PR160_MAIN_PUSH_BRANCH_CONTEXT_REPAIR_BRANCH,
    }:
        return normalized in PR160_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR160_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR161B_BRANCH or branch == PR161B_REPAIR_BRANCH:
        return normalized in PR161B_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR161B_ALLOWED_CHANGED_PATH_PREFIXES
        )
    if branch == PR161A_BRANCH or branch == PR161A_REPAIR_BRANCH:
        return normalized in PR161A_ALLOWED_CHANGED_PATHS or any(
            normalized.startswith(prefix)
            for prefix in PR161A_ALLOWED_CHANGED_PATH_PREFIXES
        )
    return normalized in EXPLICIT_DOWNSTREAM_REPAIR_BRANCH_CHANGED_PATHS.get(
        branch,
        frozenset(),
    )


def is_pr168_gfp_changed_path(path: str, branch: str) -> bool:
    from tools.validation_scope_registry import is_pr_scoped_changed_path_allowed

    return is_pr_scoped_changed_path_allowed(branch, path)


def _is_pr165_scoring_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR165_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR165_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr165_b_condition_memory_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR165_B_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR165_B_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr165_c_memory_consumer_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR165_C_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR165_C_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr165_d_scenario_selection_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR165_D_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR165_D_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr165_d2_score_refreshed_selection_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR165_D2_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR165_D2_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr165_d3_quantum_selection_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR165_D3_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR165_D3_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr166_s_replay_paper_retest_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR166_S_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR166_S_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr166_sm_score_memory_refresh_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR166_SM_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR166_SM_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr166_sf_repair_materialization_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR166_SF_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR166_SF_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr166_s2_replay_paper_retest_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR166_S2_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR166_S2_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr166_sm2_score_memory_refresh_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR166_SM2_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR166_SM2_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr166_sf_r2_targeted_conversion_repair_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR166_SF_R2_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR166_SF_R2_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr166_sm3_score_memory_refresh_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR166_SM3_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR166_SM3_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr166_q_quantum_classical_hybrid_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR166_Q_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR166_Q_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr166_qb_bounded_quantum_benchmark_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR166_QB_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR166_QB_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr166_qc_quantum_selected_replay_paper_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR166_QC_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR166_QC_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr162e_q_quantum_automapper_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR162E_Q_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR162E_Q_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr162e_plugin_framework_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR162E_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR162E_ALLOWED_CHANGED_PATH_PREFIXES
    )


def _is_pr167_open_trade_simulator_changed_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized in PR167_ALLOWED_CHANGED_PATHS or any(
        normalized.startswith(prefix)
        for prefix in PR167_ALLOWED_CHANGED_PATH_PREFIXES
    )


def ci_branch_context_pr159s_repair(branch: str) -> bool:
    return branch == PR159S_BRANCH_CONTEXT_REPAIR_BRANCH


def is_downstream_roadmap_branch(
    branch: str,
    after_pr: int,
    *,
    allow_repair: bool = True,
) -> bool:
    explicit_repair_pr = _explicit_downstream_repair_branch_pr_number(branch)
    if explicit_repair_pr is not None:
        return explicit_repair_pr > after_pr
    if allow_repair and is_repair_branch(branch):
        return True
    pr_number = roadmap_pr_number(branch)
    return pr_number is not None and pr_number > after_pr


def is_downstream_or_main_validation_branch(
    branch: str,
    after_pr: int,
    *,
    allow_repair: bool = True,
) -> bool:
    if (
        not branch
        and after_pr == 93
        and github_actions_active()
        and os.getenv("GITHUB_HEAD_REF") in {
            G1_TREASURY_VALIDATION_GOVERNANCE_BRANCH, *L09_TREASURY_RECEIVER_SCOPE_BRANCHES,
        }
    ):
        # PR93 supplies the empty symbolic branch from a detached native checkout.
        branch = os.environ["GITHUB_HEAD_REF"]
    return (
        is_idempotence_runtime_containment_hardening_branch(branch)
        or is_validation_execution_branch(branch)
        or is_owner_authorized_validation_branch(branch)
        or is_main_cumulative_branch(branch)
        or is_downstream_roadmap_branch(
            branch,
            after_pr,
            allow_repair=allow_repair,
        )
    )


def is_pr_or_later_branch(
    branch: str,
    minimum_pr: int,
    *,
    allow_main: bool = True,
    allow_repair: bool = True,
) -> bool:
    if normalize_branch_context(branch) in EXACT_SCOPE_LAUNCH_BRANCHES:
        # Each launch branch has an explicit changed-path scope.
        return False
    if (
        is_idempotence_runtime_containment_hardening_branch(branch)
        or is_owner_authorized_validation_branch(branch)
    ):
        return True
    if allow_main and is_main_cumulative_branch(branch):
        return True
    explicit_repair_pr = _explicit_downstream_repair_branch_pr_number(branch)
    if explicit_repair_pr is not None:
        return explicit_repair_pr >= minimum_pr
    if allow_repair and is_repair_branch(branch):
        return True
    pr_number = roadmap_pr_number(branch)
    return pr_number is not None and pr_number >= minimum_pr
