#!/usr/bin/env python3
"""Centralized narrow changed-path scope registry for validation guards."""

from __future__ import annotations

from fnmatch import fnmatchcase
from types import MappingProxyType

from tools.ci_branch_context import (
    F13_PRIVATE_CLOCK_STORAGE_REPLAY_BRANCH,
    F14_PRIVATE_EVIDENCE_JOIN_BRANCH,
    G1_TREASURY_NO_LLM_QUALIFICATION_BRANCH,
    L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_BRANCH,
    L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_PATHS,
    L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_BRANCH,
    L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_BRANCH,
    L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_PATHS,
    L09_OWNER_ENROLLMENT_DIAGNOSTIC_BRANCH,
    L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_BRANCH,
    L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_PATHS,
    L09_TREASURY_OWNER_ACTION_923_BRANCH,
    L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_BRANCH,
    L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_PATHS,
    L09_TREASURY_OWNER_ACTION_BRANCH,
    L09_TREASURY_OWNER_ACTION_GOVERNANCE_BRANCH,
    L09_TREASURY_OWNER_ACTION_GOVERNANCE_PATHS,
    L09_SYNTHETIC_HANDOFF_BRANCH,
    L09_SYNTHETIC_HANDOFF_GOVERNANCE_BRANCH,
    L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS,
    L09_TREASURY_RECEIVER_BRANCH,
    L09_TREASURY_RECEIVER_GOVERNANCE_BRANCH,
    L09_TREASURY_RECEIVER_GOVERNANCE_PATHS,
    L09_TREASURY_REHEARSAL_928_BRANCH,
    L09_TREASURY_REHEARSAL_928_GOVERNANCE_BRANCH,
    L09_TREASURY_REHEARSAL_928_GOVERNANCE_PATHS,
    L09_TREASURY_STATION_932_BRANCH,
    L09_TREASURY_STATION_932_GOVERNANCE_BRANCH,
    L09_TREASURY_STATION_932_GOVERNANCE_PATHS,
    L09_TREASURY_EXPIRY_BRANCH,
    L09_TREASURY_EXPIRY_GOVERNANCE_BRANCH,
    L09_TREASURY_EXPIRY_GOVERNANCE_PATHS,
    L09_COMMISSIONING_CONTROLS_BRANCH,
    L09_COMMISSIONING_CONTROLS_GOVERNANCE_BRANCH,
    L09_COMMISSIONING_CONTROLS_GOVERNANCE_PATHS,
    L09_OWNER_INTEGRATION_BRANCH,
    L09_OWNER_INTEGRATION_GOVERNANCE_BRANCH,
    L09_OWNER_INTEGRATION_GOVERNANCE_PATHS,
    L09_BOTTOMA_HELLO_BRANCH,
    L09_BOTTOMA_HELLO_GOVERNANCE_BRANCH,
    L09_BOTTOMA_HELLO_GOVERNANCE_PATHS,
    L09_DEDICATED_OFFLINE_BRANCH,
    L09_DEDICATED_OFFLINE_GOVERNANCE_BRANCH,
    L09_DEDICATED_OFFLINE_GOVERNANCE_PATHS,
    L09_TREASURY_DESKTOP_974_BRANCH,
    L09_TREASURY_DESKTOP_974_GOVERNANCE_BRANCH,
    L09_TREASURY_DESKTOP_974_GOVERNANCE_PATHS,
    L09_LP08_MATH06_969_BRANCH,
    L09_LP08_MATH06_969_GOVERNANCE_BRANCH,
    L09_LP08_MATH06_969_GOVERNANCE_PATHS,
    L09_TREASURY_PAIR_964_BRANCH,
    L09_TREASURY_PAIR_964_GOVERNANCE_BRANCH,
    L09_TREASURY_PAIR_964_GOVERNANCE_PATHS,
    L09_DEDICATED_OFFLINE_959_BRANCH,
    L09_DEDICATED_OFFLINE_959_GOVERNANCE_BRANCH,
    L09_DEDICATED_OFFLINE_959_GOVERNANCE_PATHS,
    L09_WINDOWS_BOOTSTRAP_REPAIR_BRANCH,
    L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_BRANCH,
    L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_PATHS,
    is_owner_authorized_validation_branch,
    normalize_branch_context,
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
    S1_LAUNCH_GRAPH_IMPLEMENTATION_BRANCH,
    S1_PIT_DATA_PHASE_A_01_IMPLEMENTATION_BRANCH,
    S1_PLUGIN_PACKAGE_CURRENTIZATION_BRANCH,
)


G1_TREASURY_NO_LLM_QUALIFICATION_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/service/owner_source_use.py",
        "src/qtt/service/owner_source_use_windows.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/evidence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/llm_gateway.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_rights.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_model_risk_llm_matrix.py",
    }
)

L09_TREASURY_RECEIVER_POSTIMAGES = {
    "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json": (
        "M", "1e013bec4a0913cebe5d2dbd7f697657649a051f",
    ),
    "src/qtt/service/owner_source_use.py": ("M", "f0168b5d6cde951e529c440ff5ce29b334a131c4"),
    "src/qtt/service/treasury_public_input.py": ("A", "a8dbf114ad8b1c55efe645c27e95c5b32de84513"),
    "src/qtt/service/treasury_receiver.py": ("A", "bbb42460c84dace43fb0a1a40f6bc80667a7fbdd"),
    "src/qtt/service/treasury_receiver_authority.py": ("A", "dbedccae995dd7685fb8ccbf6482b3256589f2f2"),
    "src/qtt/stage1_prediction_markets/qku_computation_control_plane/llm_gateway.py": (
        "M", "1f826b40bc31cb0d586243e30d3eda7ddb08939c",
    ),
    "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py": (
        "M", "6d93c0e766f0d1d17a696c9f9b59aab04363151b",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_public_input.py": (
        "A", "a98ce42afbaf23053ef2cf2abebb28a309f12edb",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_receiver.py": (
        "A", "a8dbfd50c3be5c39c6bfeee9b1a4d92be8ca6658",
    ),
}

L09_SYNTHETIC_HANDOFF_POSTIMAGES = {
    "src/qtt/service/owner_source_use.py": ("M", "480b56b40b8981829b09f1053fb60889166574a7"),
    "src/qtt/service/treasury_receiver.py": ("M", "358d2bb740388e3af9568b2ce3891d76cd8fea48"),
    "src/qtt/stage1_prediction_markets/qku_computation_control_plane/llm_gateway.py": (
        "M", "5c2d7f54c5e914e248e7dc56526e5d5949f0ce4c",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_receiver.py": (
        "M", "515d2489b4fc3af8560a50f7a4c9fff2140cf1a3",
    ),
}

L09_WINDOWS_BOOTSTRAP_REPAIR_POSTIMAGES = {
    "src/qtt/service/owner_source_use_windows.py": ("M", "f1ffbb07ee996c7d85e4ce4936590f04ed37e339"),
    "tests/source_evidence/test_source_fact_binding_connector_semantic_readiness_static.py": (
        "M", "8938f1301380ada012223988f60abd2d072bfd06",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py": (
        "M", "ac376138d70e5618e2b8c04f4c7f090c6dbe505b",
    ),
    "tools/validate_no_runtime_artifacts.py": ("M", "3928a950be0be13ea290544b58e1d1fa5e44d504"),
}

L09_OWNER_ENROLLMENT_DIAGNOSTIC_POSTIMAGES = {
    "src/qtt/service/owner_source_use.py": ("M", "9250190ad94ffad9061b463ebcaef46fba327e3b"),
    "src/qtt/service/owner_source_use_windows.py": ("M", "5cde1b316909dc359e757b0541211f05b19ecc7b"),
    "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py": (
        "M", "9d795657c9af9b74990df7b1bb398a3df4747b96",
    ),
    "tools/validate_no_runtime_artifacts.py": ("M", "5d9586f5cfc1c72b33c043665b54de5e1572867a"),
}

L09_TREASURY_OWNER_ACTION_POSTIMAGES = {
    "src/qtt/service/owner_source_use.py": ("M", "04962499272d56291392a0de3e98882ef83f77a1"),
    "src/qtt/service/owner_source_use_windows.py": ("M", "a2098d1afa439e3a800a05c55e6632f790d4ac3b"),
    "src/qtt/service/treasury_receiver.py": ("M", "99eab56cb99cd71302cc2eaff99bbebc81454239"),
    "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py": (
        "M", "1266b5ddc825252f0ff7de1a6c9dbceac9b0a92b",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_receiver.py": (
        "M", "e4991ee21ed91e9410fad40b96aef5b5b9709584",
    ),
    "tools/validate_no_runtime_artifacts.py": ("M", "cfde7349cba1ee527b6af6bf96e43fa75c9cb49a"),
}

L09_TREASURY_OWNER_ACTION_GOVERNANCE_FIXTURE_POSTIMAGE = ("M", "ace091f9e6b74d87443ebff1b30da70c194044e9")

L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_POSTIMAGES = {
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_integration_snapshot_matrix.py": (
        "M", "e79642d4df744ee200cf19a9c85e132eeaa0e01d",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_policy_state_matrix.py": (
        "M", "c886f1d83565ff84cf081c8d72ea09dc72367f30",
    ),
}

L09_TREASURY_OWNER_ACTION_923_POSTIMAGES = MappingProxyType({
    "src/qtt/service/owner_source_use.py": (
        "M", "04962499272d56291392a0de3e98882ef83f77a1",
    ),
    "src/qtt/service/owner_source_use_windows.py": (
        "M", "a2098d1afa439e3a800a05c55e6632f790d4ac3b",
    ),
    "src/qtt/service/treasury_receiver.py": (
        "M", "71d15faa6b49796b8dc16c530af0e5e31cdb1067",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py": (
        "M", "1266b5ddc825252f0ff7de1a6c9dbceac9b0a92b",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_receiver.py": (
        "M", "a2c887fb916ed40c5aa2ec4635c92eb51f0ef3a5",
    ),
    "tools/validate_no_runtime_artifacts.py": (
        "M", "cfde7349cba1ee527b6af6bf96e43fa75c9cb49a",
    ),
})

L09_TREASURY_REHEARSAL_928_POSTIMAGES = MappingProxyType({
    "src/qtt/service/owner_source_use.py": ("M", "38884f6969b3f7f428ce406a4c9ddba0efca44c1"),
    "src/qtt/service/treasury_receiver.py": ("M", "9f65cb07184cfaaca33087b823a6c8f80ca71230"),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_receiver.py": (
        "M", "03f6e60ce6d0d1de0fafcb5568ba61a28fa18130",
    ),
})

L09_TREASURY_STATION_932_POSTIMAGES = MappingProxyType({
    "src/qtt/service/owner_source_use.py": ("M", "2c73cd2d1937dbbbe9e52287f53313875e0ff115"),
    "src/qtt/service/treasury_receiver.py": ("M", "07eb9c1160462598254d42dfb7cd85a0d6819675"),
    "src/qtt/service/treasury_receiver_authority.py": ("M", "7bddb4660af267d2d75b1dc08f2c4bd79ae8575c"),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_receiver.py": (
        "M", "903a74de9f32eaae012121e8e44ed63a34c5b769",
    ),
    "tools/validate_no_runtime_artifacts.py": ("M", "19b9a8c8d54af9410708933ff0d8fb6a3cbc3e70"),
})

L09_TREASURY_EXPIRY_POSTIMAGES = MappingProxyType({
    "src/qtt/service/treasury_receiver.py": ("M", "ff5099da3ca5e4a4a3e66e5737dcdc363b51aa03"),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_receiver.py": (
        "M", "258136d56e93bf6ee45f383ff3dcaec7c43d554d",
    ),
})

L09_COMMISSIONING_CONTROLS_POSTIMAGES = MappingProxyType({
    "src/qtt/service/owner_source_use.py": ("M", "6c78d6ae3d4533e13892a7d244ab69b596e0e124"),
    "src/qtt/service/owner_source_use_windows.py": ("M", "2cb44175c50a513146218c601f32bad87af76811"),
    "src/qtt/service/treasury_receiver.py": ("M", "2006f5d603d7f83f5c5bc07c0779031dff5939d1"),
    "src/qtt/service/treasury_receiver_authority.py": ("M", "a5a97d7e84298ab8b4c1e125fd6a340e46c72ff2"),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_receiver.py": (
        "M", "5e7158309df5d76c42235bd99644004a63ae643d",
    ),
    "tools/validate_no_runtime_artifacts.py": ("M", "42991fc03e03965a28b85e59f6d14a824804abd5"),
})

L09_OWNER_INTEGRATION_POSTIMAGES = MappingProxyType({
    "src/qtt/service/owner_source_use.py": ("M", "6f9821bf7fc28a28bc9020615c400953da50d86b"),
    "src/qtt/service/owner_source_use_windows.py": ("M", "1091e9b16a0125efb26264cbda4718af0b7d832f"),
    "src/qtt/service/treasury_receiver_authority.py": ("M", "d9810cb0a58b7f912eeee602c689004551d7772e"),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_receiver.py": (
        "M", "ac456eac1a84244e1cb1617ea3c6d7d9c810438a",
    ),
    "tools/validate_no_runtime_artifacts.py": ("M", "b3fe0f80e28cea073ee190bb5c5f10efa49595fb"),
})

L09_BOTTOMA_HELLO_POSTIMAGES = MappingProxyType({
    "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json": (
        "M", "d15709908b7e297b5c2877248d75687463b2921e",
    ),
    "src/qtt/service/owner_source_use.py": ("M", "0e99979622881830296f9349ae741d7db22a246f"),
    "src/qtt/service/owner_source_use_windows.py": ("M", "237803cb2ee2789d889c8b589ac5e1e2ddc29570"),
    "src/qtt/service/treasury_preparation.py": ("A", "957eadecf676ed40ced146c1806e7ba100df960e"),
    "src/qtt/service/treasury_receiver.py": ("M", "8d2f2f69389d35bb9f0a16bab9a3872de25d7bfc"),
    "src/qtt/service/treasury_receiver_authority.py": ("M", "4c4dbdbeba2681c8b500dfa403f1e9f27f4390e6"),
    "tests/source_evidence/test_source_fact_binding_connector_semantic_readiness_static.py": (
        "M", "2100c2e851f85965cd7f8df754a300e62794f679",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_receiver.py": (
        "M", "e8263cdb65cac7a64ab2d520ea94fde74e8d850d",
    ),
    "tools/validate_no_runtime_artifacts.py": ("M", "8aa752a1a2a5eff14cc1511adab1a169bc7d357d"),
    "tools/validate_source_fact_binding_connector_semantic_readiness_static.py": (
        "M", "dcd03fa93291f5490a63d32ff93a444234124891",
    ),
})

L09_DEDICATED_OFFLINE_POSTIMAGES = MappingProxyType({
    "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json": (
        "M", "a4bb8c6c04df8986d8a42f2222a8fe1212d78557",
    ),
    "src/qtt/service/treasury_dedicated_gate.py": ("A", "58d125de2b6bb52f48fc44a5379b09925096a347"),
    "src/qtt/service/treasury_dedicated_routine.py": ("A", "90eb5d66ade6cb132dc79581a6d08e0367b93753"),
    "src/qtt/service/treasury_dedicated_service.py": ("A", "d293ef95a8f84695fcc63856d11f08bcf8fd6fec"),
    "src/qtt/service/treasury_dedicated_transport.py": ("A", "a435ea21a3acf781410c46e2f16bac3806ef75d2"),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_dedicated_gate.py": (
        "A", "bdd4e04e3bd82a9f90dbcef4dde10fa197b1c0e1",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_dedicated_routine.py": (
        "A", "3c92fc4ca50785119ad004fb1c3ff10861a3149b",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_dedicated_service.py": (
        "A", "f638738c7f46df995da3834826916e78cd6d07e0",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_dedicated_transport.py": (
        "A", "b336732d0a5b35352afeed383093a16f82a9c93c",
    ),
})

L09_DEDICATED_OFFLINE_959_POSTIMAGES = MappingProxyType({
    "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json": (
        "M", "a4bb8c6c04df8986d8a42f2222a8fe1212d78557",
    ),
    "src/qtt/service/treasury_dedicated_gate.py": ("A", "58d125de2b6bb52f48fc44a5379b09925096a347"),
    "src/qtt/service/treasury_dedicated_routine.py": ("A", "90eb5d66ade6cb132dc79581a6d08e0367b93753"),
    "src/qtt/service/treasury_dedicated_service.py": ("A", "d293ef95a8f84695fcc63856d11f08bcf8fd6fec"),
    "src/qtt/service/treasury_dedicated_transport.py": ("A", "a435ea21a3acf781410c46e2f16bac3806ef75d2"),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_policy_state_matrix.py": (
        "M", "57bc8f790631d252a55e0fc500e285b2a0042ab1",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_dedicated_gate.py": (
        "A", "bdd4e04e3bd82a9f90dbcef4dde10fa197b1c0e1",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_dedicated_routine.py": (
        "A", "3c92fc4ca50785119ad004fb1c3ff10861a3149b",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_dedicated_service.py": (
        "A", "f638738c7f46df995da3834826916e78cd6d07e0",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_dedicated_transport.py": (
        "A", "b336732d0a5b35352afeed383093a16f82a9c93c",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_replay_paper_evidence_matrix.py": (
        "M", "ce66d77357b2279cb05d1dbd49e2a020f274f5ed",
    ),
})


L09_TREASURY_PAIR_964_POSTIMAGES = MappingProxyType({
    "src/qtt/stage1_prediction_markets/qku_computation_control_plane/llm_gateway.py": (
        "M", "e71e2ce125522c03130ce039fd1d59ae6d5f1cec",
    ),
    "src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py": (
        "M", "a84954ab4a31719c8a2a83686c9de385088c66a4",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_treasury_receiver.py": (
        "M", "8a259294a58c947a03a74eb46e0536322e1d3a3b",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py": (
        "M", "bec667e94db4b3e2e5d27305b6a244a8e8c02921",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_model_risk_llm_matrix.py": (
        "M", "2df290cfc8433531c4a569d104657dd958972417",
    ),
})


L09_LP08_MATH06_969_POSTIMAGES = MappingProxyType({
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_policy_state_matrix.py": (
        "M", "47166c750fd7f90822b7850227e79c5b702acb84",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_replay_paper_evidence_matrix.py": (
        "M", "3ebb537b2073afa547446f023aa3a9b82cc4f81f",
    ),
})


L09_TREASURY_DESKTOP_974_POSTIMAGES = MappingProxyType({
    "src/qtt/service/owner_source_use.py": ("M", "8c8083217fe0ee152d29c356c53c53f2c4dd69a2"),
    "src/qtt/stage1_prediction_markets/qku_computation_control_plane/llm_gateway.py": (
        "M", "17f03c2259464a77f9314856504c0386c9b02595",
    ),
    "src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py": (
        "M", "31dcbab9f2560b028388d1348a28a5c5c80129b0",
    ),
    "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py": (
        "M", "e1def68d38bf3464bdeb49d04f0f3f37f8d60674",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/test_policy_state_matrix.py": (
        "M", "5ff31be432eb0bc2ffcc3394169ad67e234d71a0",
    ),
    "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_model_risk_llm_matrix.py": (
        "M", "aee156aa93d0fbdae1436a2812e72428449f8909",
    ),
})


_L09_PAIRED_SCOPES = {
    L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_BRANCH: (
        "L09-MAIN-VALIDATION-FIXTURE-REPAIR-921", L09_MAIN_VALIDATION_FIXTURE_REPAIR_921_PATHS,
    ),
    L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_BRANCH: (
        "L09-MAIN-VALIDATION-FIXTURE-REPAIR-919", L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_POSTIMAGES,
    ),
    L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_BRANCH: (
        "L09-MAIN-VALIDATION-FIXTURE-REPAIR-919-GOVERNANCE", L09_MAIN_VALIDATION_FIXTURE_REPAIR_919_GOVERNANCE_PATHS,
    ),
    L09_OWNER_ENROLLMENT_DIAGNOSTIC_BRANCH: (
        "L09-OWNER-ENROLLMENT-DIAGNOSTIC", L09_OWNER_ENROLLMENT_DIAGNOSTIC_POSTIMAGES,
    ),
    L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_BRANCH: (
        "L09-OWNER-ENROLLMENT-DIAGNOSTIC-GOVERNANCE", L09_OWNER_ENROLLMENT_DIAGNOSTIC_GOVERNANCE_PATHS,
    ),
    L09_TREASURY_OWNER_ACTION_923_BRANCH: (
        "L09-TREASURY-OWNER-ACTION-923", L09_TREASURY_OWNER_ACTION_923_POSTIMAGES,
    ),
    L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_BRANCH: (
        "L09-TREASURY-OWNER-ACTION-924-GOVERNANCE", L09_TREASURY_OWNER_ACTION_924_GOVERNANCE_PATHS,
    ),
    L09_TREASURY_OWNER_ACTION_BRANCH: (
        "L09-TREASURY-OWNER-ACTION", L09_TREASURY_OWNER_ACTION_POSTIMAGES,
    ),
    L09_TREASURY_OWNER_ACTION_GOVERNANCE_BRANCH: (
        "L09-TREASURY-OWNER-ACTION-GOVERNANCE", L09_TREASURY_OWNER_ACTION_GOVERNANCE_PATHS,
    ),
    L09_TREASURY_REHEARSAL_928_BRANCH: (
        "L09-TREASURY-REHEARSAL-928", L09_TREASURY_REHEARSAL_928_POSTIMAGES,
    ),
    L09_TREASURY_REHEARSAL_928_GOVERNANCE_BRANCH: (
        "L09-TREASURY-REHEARSAL-928-GOVERNANCE", L09_TREASURY_REHEARSAL_928_GOVERNANCE_PATHS,
    ),
    L09_TREASURY_STATION_932_BRANCH: (
        "L09-TREASURY-STATION-932", L09_TREASURY_STATION_932_POSTIMAGES,
    ),
    L09_TREASURY_STATION_932_GOVERNANCE_BRANCH: (
        "L09-TREASURY-STATION-932-GOVERNANCE", L09_TREASURY_STATION_932_GOVERNANCE_PATHS,
    ),
    L09_TREASURY_EXPIRY_BRANCH: (
        "L09-TREASURY-EXPIRY", L09_TREASURY_EXPIRY_POSTIMAGES,
    ),
    L09_TREASURY_EXPIRY_GOVERNANCE_BRANCH: (
        "L09-TREASURY-EXPIRY-GOVERNANCE", L09_TREASURY_EXPIRY_GOVERNANCE_PATHS,
    ),
    L09_COMMISSIONING_CONTROLS_BRANCH: (
        "L09-COMMISSIONING-CONTROLS", L09_COMMISSIONING_CONTROLS_POSTIMAGES,
    ),
    L09_COMMISSIONING_CONTROLS_GOVERNANCE_BRANCH: (
        "L09-COMMISSIONING-CONTROLS-941-GOVERNANCE", L09_COMMISSIONING_CONTROLS_GOVERNANCE_PATHS,
    ),
    L09_OWNER_INTEGRATION_BRANCH: (
        "L09-OWNER-INTEGRATION", L09_OWNER_INTEGRATION_POSTIMAGES,
    ),
    L09_OWNER_INTEGRATION_GOVERNANCE_BRANCH: (
        "L09-OWNER-INTEGRATION-GOVERNANCE", L09_OWNER_INTEGRATION_GOVERNANCE_PATHS,
    ),
    L09_BOTTOMA_HELLO_BRANCH: ("L09-BOTTOMA-HELLO", L09_BOTTOMA_HELLO_POSTIMAGES),
    L09_BOTTOMA_HELLO_GOVERNANCE_BRANCH: (
        "L09-BOTTOMA-HELLO-GOVERNANCE", L09_BOTTOMA_HELLO_GOVERNANCE_PATHS,
    ),
    L09_DEDICATED_OFFLINE_BRANCH: ("L09-DEDICATED-OFFLINE", L09_DEDICATED_OFFLINE_POSTIMAGES),
    L09_DEDICATED_OFFLINE_GOVERNANCE_BRANCH: (
        "L09-DEDICATED-OFFLINE-GOVERNANCE", L09_DEDICATED_OFFLINE_GOVERNANCE_PATHS,
    ),
    L09_TREASURY_DESKTOP_974_BRANCH: ("L09-TREASURY-DESKTOP-974", L09_TREASURY_DESKTOP_974_POSTIMAGES),
    L09_TREASURY_DESKTOP_974_GOVERNANCE_BRANCH: (
        "L09-TREASURY-DESKTOP-974-GOVERNANCE", L09_TREASURY_DESKTOP_974_GOVERNANCE_PATHS,
    ),
    L09_LP08_MATH06_969_BRANCH: ("L09-LP08-MATH06-969", L09_LP08_MATH06_969_POSTIMAGES),
    L09_LP08_MATH06_969_GOVERNANCE_BRANCH: (
        "L09-LP08-MATH06-969-GOVERNANCE", L09_LP08_MATH06_969_GOVERNANCE_PATHS,
    ),
    L09_TREASURY_PAIR_964_BRANCH: ("L09-TREASURY-PAIR-964", L09_TREASURY_PAIR_964_POSTIMAGES),
    L09_TREASURY_PAIR_964_GOVERNANCE_BRANCH: (
        "L09-TREASURY-PAIR-964-GOVERNANCE", L09_TREASURY_PAIR_964_GOVERNANCE_PATHS,
    ),
    L09_DEDICATED_OFFLINE_959_BRANCH: ("L09-DEDICATED-OFFLINE-959", L09_DEDICATED_OFFLINE_959_POSTIMAGES),
    L09_DEDICATED_OFFLINE_959_GOVERNANCE_BRANCH: (
        "L09-DEDICATED-OFFLINE-959-GOVERNANCE", L09_DEDICATED_OFFLINE_959_GOVERNANCE_PATHS,
    ),
    L09_SYNTHETIC_HANDOFF_BRANCH: ("L09-SYNTHETIC-HANDOFF", L09_SYNTHETIC_HANDOFF_POSTIMAGES),
    L09_SYNTHETIC_HANDOFF_GOVERNANCE_BRANCH: (
        "L09-SYNTHETIC-HANDOFF-GOVERNANCE", L09_SYNTHETIC_HANDOFF_GOVERNANCE_PATHS,
    ),
    L09_WINDOWS_BOOTSTRAP_REPAIR_BRANCH: ("L09-WINDOWS-BOOTSTRAP-REPAIR", L09_WINDOWS_BOOTSTRAP_REPAIR_POSTIMAGES),
    L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_BRANCH: (
        "L09-WINDOWS-BOOTSTRAP-REPAIR-GOVERNANCE", L09_WINDOWS_BOOTSTRAP_REPAIR_GOVERNANCE_PATHS,
    ),
}

S1_LP08_MARKET_ALPHA_PATH = (
    "src/qtt/stage1_prediction_markets/qku_computation_control_plane/market_alpha_intelligence.py"
)
S1_LP08_BOUNDED_RESEARCH_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/agents/pr169_agent_orch1_resolvers.py",
        "src/qtt/memory/pr168_mem1/query_api.py",
        "src/qtt/plugins/source_intake.py",
        "src/qtt/service/owner_source_use.py",
        "src/qtt/service/pr169_svc1_resolvers.py",
        "src/qtt/stage1_prediction_markets/pr168_rp5e_stack_generator/stack_generator.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/agent_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_resolver.py",
        S1_LP08_MARKET_ALPHA_PATH,
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/models.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/parameter_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/point_in_time.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/portfolio_economics.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/serialization.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/service.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/sqlite_reference.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/stage1_launch_graph.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/pr162e/test_pr162e_external_candidate_intake.py",
        "tests/pr168_mem1/test_mem1_drift_cooldown_retest.py",
        "tests/pr168_mem1/test_mem1_no_global_formula_ban.py",
        "tests/pr168_rp5e/test_budget_policy.py",
        "tests/pr168_rp5e/test_context_pool_selector.py",
        "tests/pr169_agent_orch1/test_dag_task_receipts.py",
        "tests/pr169_svc1/test_pr169_svc1.py",
        "tests/source_evidence/test_s1_pit_data_phase_a_01.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/operations/test_runtime_topology.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_integration_snapshot_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_policy_state_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_e/test_adversarial_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_e/test_integration_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_e/test_policy_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_model_risk_llm_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_replay_paper_evidence_matrix.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validate_repair_pr_changed_file_scope.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/changed_area_validation_router.py",
        "tools/ci_branch_context.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/independent_validate_qku_computation_control_plane_e.py",
        "tools/independent_validate_qku_computation_control_plane_execution.py",
        "tools/validate_no_runtime_artifacts.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
    }
)


S1_LP07_MODEL_INTELLIGENCE_PATHS = (
    "src/qtt/stage1_prediction_markets/qku_computation_control_plane/llm_model_intelligence.py",
    "src/qtt/stage1_prediction_markets/qku_computation_control_plane/llm_artifact_manager.py",
)
S1_LP07_GROUNDED_LLM_ALLOWED_EXACT_PATHS = frozenset(
    {
        *S1_LP07_MODEL_INTELLIGENCE_PATHS,
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/agent_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/llm_gateway.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/sqlite_reference.py",
        "src/qtt/service/pr169_svc1_resolvers.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_model_risk_llm_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_replay_paper_evidence_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_threat_model_completeness.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/operations/test_runtime_topology.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/changed_area_validation_router.py",
        "tools/ci_branch_context.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/independent_validate_qku_computation_control_plane_execution.py",
        "tools/independent_validate_qku_computation_control_plane_llm.py",
        "tools/validate_no_runtime_artifacts.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
    }
)

S1_LP06_PORTFOLIO_ECONOMICS_PATH = "src/qtt/stage1_prediction_markets/qku_computation_control_plane/portfolio_economics.py"
S1_LP06_PORTFOLIO_ECONOMICS_ALLOWED_EXACT_PATHS = frozenset(
    {
        S1_LP06_PORTFOLIO_ECONOMICS_PATH,
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_resolver.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/models.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/serialization.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/service.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/sqlite_reference.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_integration_snapshot_matrix.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/changed_area_validation_router.py",
        "tools/ci_branch_context.py",
        "tools/independent_validate_qku_computation_control_plane_accounting.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
    }
)


S1_LP05_EXECUTION_SCIENCE_PATH = "src/qtt/stage1_prediction_markets/qku_computation_control_plane/execution_science.py"
S1_LP05_EXECUTION_SCIENCE_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        S1_LP05_EXECUTION_SCIENCE_PATH,
        "src/qtt/agents/pr169_agent_orch1_resolvers.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_resolver.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/models.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/sqlite_reference.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/execution/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_integration_snapshot_matrix.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/changed_area_validation_router.py",
        "tools/ci_branch_context.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/independent_validate_qku_computation_control_plane_execution.py",
        "tools/independent_validate_qku_computation_control_plane_operations.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
    }
)


S1_LP04_PROBABILITY_MODEL_PATH = "src/qtt/stage1_prediction_markets/qku_computation_control_plane/probability_model.py"
S1_LP04_PROBABILITY_MODEL_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/stage1_prediction_markets/market_data_ingest/adapter.py",
        "src/qtt/stage1_prediction_markets/market_data_ingest/binding.py",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/handoff.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/evidence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/fallback.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/implementation_registry.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_resolver.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/model_risk.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/models.py",
        S1_LP04_PROBABILITY_MODEL_PATH,
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/service.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "tests/fail_closed/test_no_runtime_artifacts_strict.py",
        "tests/source_evidence/test_s1_pit_data_phase_a_01.py",
        "tests/source_evidence/test_source_fact_binding_connector_semantic_readiness_static.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/operations/test_runtime_topology.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_threat_model_completeness.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_model_risk_llm_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_replay_paper_evidence_matrix.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/changed_area_validation_router.py",
        "tools/ci_branch_context.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/independent_validate_qku_computation_control_plane_operations.py",
        "tools/independent_validate_qku_computation_control_plane_security.py",
        "tools/validate_atomicrows_full_bundle_row_expansion_plan.py",
        "tools/validate_no_runtime_artifacts.py",
        "tools/validate_owner_dashboard_approval_static_screen_contract.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
    }
)


S1_LP03_EVIDENCE_PLATFORM_RESTART_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/evidence_execution.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/models.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/protocols.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_lock.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/cohort_compiler.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/evidence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/service.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/agent_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/bindings.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_resolver.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/implementation_registry.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/specification.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/sqlite_reference.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/transaction.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/lifecycle.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/serialization.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/latency_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/parameter_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/oracle_contracts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/model_risk.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/quantum_benchmark.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "src/qtt/agents/pr169_agent_orch1_resolvers.py",
        "src/qtt/readiness/pr169_readiness1_resolvers.py",
        "src/qtt/pretrade/pr169_pretrade1_resolvers.py",
        "src/qtt/service/pr169_svc1_resolvers.py",
        "src/qtt/plugins/registry.py",
        "tools/build_qku_computation_control_plane.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tools/validate_ci_branch_context_matrix.py",
        "tools/validate_no_runtime_artifacts.py",
        "tools/validate_source_fact_binding_connector_semantic_readiness_static.py",
        "tools/independent_validate_qku_computation_control_plane_operations.py",
        "tools/independent_validate_qku_computation_control_plane_execution.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/independent_validate_qku_computation_control_plane_model_risk.py",
        "tools/independent_validate_qku_computation_control_plane_latency.py",
        "tools/independent_validate_qku_computation_control_plane_g.py",
        "tools/independent_validate_qku_computation_control_plane_agent.py",
        "tools/independent_validate_qku_computation_control_plane_accounting.py",
        "tools/independent_validate_qku_computation_control_plane_source.py",
        "tools/independent_validate_qku_computation_control_plane_d.py",
        "tools/independent_validate_qku_computation_control_plane_quantum.py",
        "tools/independent_validate_qku_computation_control_plane_security.py",
        "tools/independent_validate_qku_computation_control_plane.py",
        "tests/source_evidence/test_s1_pit_data_phase_a_01.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_math_oracle_vectors.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_replay_paper_evidence_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_model_risk_llm_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_quantum_benchmark_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/execution/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_adversarial_latency_security_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_g/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_g/test_consumer_integration_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_h/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_operation_contract_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_schema_cross_consistency.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_generated_artifact_ownership.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_no_orphan_consumers.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_ci_branch_context.py",
        "docs/master_plan/generated/qku_control_plane/evidence/cohort_registry.jsonl",
        "docs/master_plan/generated/qku_control_plane/evidence/evidence_bundle_registry.jsonl",
        "docs/master_plan/generated/qku_control_plane/evidence/evidence_metric_registry.jsonl",
        "docs/master_plan/generated/qku_control_plane/evidence/independent_review_contracts.jsonl",
        "docs/master_plan/generated/qku_control_plane/evidence/llm_annotation_contracts.jsonl",
        "docs/master_plan/generated/qku_control_plane/evidence/manifest.json",
        "docs/master_plan/generated/qku_control_plane/evidence/model_risk_adjudications.jsonl",
        "docs/master_plan/generated/qku_control_plane/evidence/no_trade_comparisons.jsonl",
        "docs/master_plan/generated/qku_control_plane/evidence/paper_result_contracts.jsonl",
        "docs/master_plan/generated/qku_control_plane/evidence/parent_input_locks.jsonl",
        "docs/master_plan/generated/qku_control_plane/evidence/quantum_benchmark_contracts.jsonl",
        "docs/master_plan/generated/qku_control_plane/evidence/replay_result_contracts.jsonl",
        "docs/master_plan/generated/qku_control_plane/evidence/validation_summary.json",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/handoff.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/errors.py",
        "tools/run_pytest_fresh_basetemp.py",
        "tests/fail_closed/test_pytest_fresh_basetemp_helper.py",
        "tools/validation_reliability.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tools/validate_pr169_svc1.py",
        "tools/validate_pr169_agent_orch1.py",
        "tests/pr169_agent_orch1/test_no_orphan_raw_scan.py",
        "tools/validate_owner_dashboard_approval_static_screen_contract.py",
        "tools/validate_atomicrows_full_bundle_row_expansion_plan.py",
        "src/qtt/stage1_prediction_markets/pr167_open_trade_simulator_integration/io.py",
        "tests/pr168_map3/_helpers.py",
        "tests/pr168_map3/test_offline_ci.py",
        "tests/pr168_rp5d/_helpers.py",
        "src/qtt/stage1_prediction_markets/pr162e_plugin_framework/io.py",
        "tests/core/test_qtt_cumulative_gate.py",
        "tests/source_evidence/test_official_source_retrieval_target_pack_parameter_defaults.py",
        "tests/source_evidence/test_pr134_generated_reports_are_deterministic.py",
        "src/qtt/stage1_prediction_markets/pr168_rp5d_executability/validator.py",
        "src/qtt/stage1_prediction_markets/pr168_rp5d_executability/runner.py",
        "src/qtt/stage1_prediction_markets/pr168_rp5d_executability/models.py",
        "tools/run_validation_gates.py",
        ".github/workflows/qtt_validation.yml",
        ".gitignore",
    }
)


S1_LP02_SELECTED_DATA_INTEGRATION_ALLOWED_EXACT_PATHS = frozenset(
    {
        'src/qtt/plugins/registry.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py',
        'tests/stage1_prediction_markets/qku_computation_control_plane/test_policy_state_matrix.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/context.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/point_in_time.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/serialization.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_rights.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/sqlite_reference.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/migrations.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/transaction.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_resolver.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/bindings.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/service.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/contextual_computability.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/economic_math.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/stage1_launch_graph.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/existing_owner_projection.py',
        'src/qtt/stage1_prediction_markets/market_data_ingest/adapter.py',
        'src/qtt/stage1_prediction_markets/market_data_ingest/binding.py',
        'src/qtt/stage1_prediction_markets/market_data_ingest/policy.py',
        'src/qtt/stage1_prediction_markets/market_data_ingest/source_dependency.py',
        'src/qtt/stage1_prediction_markets/market_data_ingest/validator.py',
        'src/qtt/stage1_prediction_markets/market_data_ingest/handoff.py',
        'src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/builder.py',
        'src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/policy.py',
        'src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/integrity.py',
        'src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/input_lock.py',
        'src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/handoff.py',
        'src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/validator.py',
        'src/qtt/pretrade/pr169_pretrade1_resolvers.py',
        'src/qtt/service/owner_source_use.py',
        'src/qtt/service/owner_source_use_windows.py',
        'src/qtt/stage1_prediction_markets/selected_venues/__init__.py',
        'src/qtt/stage1_prediction_markets/selected_venues/market_data.py',
        'tools/independent_validate_qku_computation_control_plane_architecture.py',
        'tools/independent_validate_qku_computation_control_plane_source.py',
        'tools/independent_validate_qku_computation_control_plane_accounting.py',
        'tools/independent_validate_qku_computation_control_plane_security.py',
        'tools/independent_validate_qku_computation_control_plane_operations.py',
        'tools/independent_validate_qku_computation_control_plane_execution.py',
        'tools/validate_no_runtime_artifacts.py',
        'tools/validate_source_fact_binding_connector_semantic_readiness_static.py',
        'tools/validate_qtt_roadmap_execution_state_controller.py',
        'tools/validation_scope_registry.py',
        'tools/ci_branch_context.py',
        'tests/source_evidence/test_s1_pit_data_phase_a_01.py',
        'tests/source_evidence/test_source_fact_binding_connector_semantic_readiness_static.py',
        'tests/fail_closed/test_no_runtime_artifacts_strict.py',
        'tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py',
        'tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py',
        'tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py',
        'tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_resolution_pipeline.py',
        'tests/stage1_prediction_markets/qku_computation_control_plane/source/test_effective_epoch.py',
        'tests/stage1_prediction_markets/qku_computation_control_plane/source/test_conflict_resolution.py',
        'tests/tools/test_validation_scope_registry.py',
        'tests/tools/test_ci_branch_context.py',
        'docs/roadmap/QTT_Roadmap_Execution_State_Controller_v1_0.json',
        'schemas/roadmap/qtt_roadmap_execution_state_controller.schema.json',
        'docs/roadmap/QTT_PR_Identity_Roster_v1_0.json',
        'docs/master_plan/generated/QttRoadmapExecutionStateController.report.json',
        'docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json',
    }
)


F14_ALLOWED_EXACT_PATHS = frozenset(('src/qtt/stage1_prediction_markets/qku_computation_control_plane/context.py', 'src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py', 'src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py', 'src/qtt/stage1_prediction_markets/qku_computation_control_plane/serialization.py', 'src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py', 'src/qtt/stage1_prediction_markets/qku_computation_control_plane/sqlite_reference.py', 'src/qtt/stage1_prediction_markets/qku_computation_control_plane/transaction.py', 'src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_resolver.py', 'tests/source_evidence/test_s1_pit_data_phase_a_01.py', 'tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py', 'tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py', 'tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_resolution_pipeline.py', 'tests/tools/test_ci_branch_context.py', 'tools/ci_branch_context.py', 'tools/validation_scope_registry.py', 'tools/independent_validate_qku_computation_control_plane_execution.py', 'src/qtt/stage1_prediction_markets/private_state_receipts/request.py', 'src/qtt/stage1_prediction_markets/private_state_receipts/receipt.py', 'src/qtt/stage1_prediction_markets/private_state_receipts/handoff.py', 'tools/validate_source_fact_binding_connector_semantic_readiness_static.py', 'tools/validate_no_runtime_artifacts.py', 'tests/source_evidence/test_source_fact_binding_connector_semantic_readiness_static.py', 'tests/fail_closed/test_no_runtime_artifacts_strict.py', '.github/workflows/qtt_validation.yml', '.gitignore', 'tools/validation_reliability.py', 'tools/run_validation_gates.py', 'src/qtt/core/testing/gate_result.py', 'tests/fail_closed/test_run_validation_gates.py', 'tests/fail_closed/test_pytest_fresh_basetemp_helper.py', 'tools/independent_validate_qku_computation_control_plane.py', 'src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py', 'tools/currentize_pr152_after_generated_artifacts.py', 'tests/tools/test_currentize_pr152_after_generated_artifacts.py', 'tests/atomicrows/test_atomicrows_semantic_field_coverage_enrichment_plan.py', 'tests/atomicrows/test_atomicrows_semantic_value_materialization_owner_authorization_gate.py', 'tests/atomicrows/test_atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate.py'))

F13_ALLOWED_EXACT_PATHS = frozenset(
    {
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/context.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/serialization.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/sqlite_reference.py',
        'src/qtt/stage1_prediction_markets/qku_computation_control_plane/transaction.py',
        'tests/source_evidence/test_s1_pit_data_phase_a_01.py',
        'tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py',
        'tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py',
        'tests/tools/test_ci_branch_context.py',
        'tools/ci_branch_context.py',
        'tools/independent_validate_qku_computation_control_plane_execution.py',
        'tools/validation_scope_registry.py',
    }
)


PR168_GFP_BRANCH = "pr168-gfp-global-formula-discovery-real-computation"
PR168_RP_BRANCH = "pr168-rp-formula-based-replay-paper-recompute"
PR168_RANK_BRANCH = "pr168-rank-evidence-backed-ranking"
PR168_DATA1_BRANCH = "pr168-data1-public-market-data-snapshots"
PR168_DATA1A_BRANCH = "pr168-data1a-focused-audit-gfp2r-readiness"
PR168_GFP2R_BRANCH = "pr168-gfp2r-data1a-gated-candidate-recompute"
PR168_RP2_BRANCH = "pr168-rp2-map2-gfp2r-replay-paper-recompute"
PR168_MAP3_BRANCH = "pr168-map3-qku-formula-id-intake"
PR168_RP3_BRANCH = "pr168-rp3-map3-formula-replay-paper-evidence"
PR168_RANK3_BRANCH = "pr168-rank3-rp3-evidence-stack-ranking"
PR168_RP5A_BRANCH = "pr168-rp5a-legacy-semantic-audit"
PR168_RP5B_BRANCH = "pr168-rp5b-active-registry-safe-legacy-cleanup"
PR168_RP5C_BRANCH = "pr168-rp5c-immutable-qku-formula-library"
PR168_RP5C_POST_MERGE_REPAIR_BRANCH = "pr168-rp5c-postmerge-ci-repair"
PR168_VS1_BRANCH = "pr168-vs1-trading-intelligence-vertical-slice"
PR168_RP5D_BRANCH = "pr168-rp5d-replay-paper-executability-tiers"
PR168_RP5E_BRANCH = "pr168-rp5e-stack-gen"
PR168_RP5D_R1_BRANCH = "pr168-rp5d-r1-exec-now-unlock"
PR168_RP5F_BRANCH = "pr168-rp5f-dynamic-target-order-grid"
PR168_RP5G_BRANCH = "pr168-rp5g-trade-plan-sim-engine"
PR168_RANK4_BRANCH = "pr168-rank4-exec-advisory-ranking"
PR168_QOPT1_BRANCH = "pr168-qopt1-quantum-classical-batch-optimization"
PR168_VS2_BRANCH = "pr168-vs2-paper-intent-candidate-generator"
PR168_MEM1_BRANCH = "pr168-mem1-condition-scoped-outcome-memory"
PR169_DASH1_BRANCH = "pr169-dash1-owner-dashboard-interactive-research-v6"
PR169_DASH1_UI1_BRANCH = "pr169-dash1-ui1-theme-switch-safe-renderer-v9"
PR169_DASH1_UI1_R1_BRANCH = "pr169-dash1-ui1-r1-v3-owner12"
PR169_DASH1_UI1_R2_BRANCH = "pr169-dash1-ui1-r2-guided-owner-coach-v7"
PR169_DASH1_UI1_R2_R1_BRANCH = "pr169-dash1-ui1-r2-r1-interaction-v4"
PR169_DASH1_UI1_R2_R2_BRANCH = "pr169-dash1-ui1-r2-r2-owner-product-ux"
PR169_DASH1_UI1_R2_R3_BRANCH = "pr169-dash1-ui1-r2-r3-owner-product-polish"
PR169_DASH1_UI1_R2_R4_BRANCH = "pr169-dash1-ui1-r2-r4-owner-visual-acceptance-agent-monitoring"
PR169_DASH1_UI1_R2_R5_BRANCH = "pr169-dash1-ui1-r2-r5-owner-visual-qa-truth-repair"
PR169_DASH1_UI1_R2_R6_BRANCH = "pr169-ui1-r2r6"
PR169_READINESS1_BRANCH = "pr169-readiness1"
PR169_PRETRADE1_BRANCH = "pr169-pretrade1"
PR169_SVC1_BRANCH = "pr169-svc1"
PR169_AGENT_ORCH1_BRANCH = "pr169-agent-orch1"
PR169_VAL1_BRANCH = "pr169-val1"
PR169_QKU_FORMULA_EXP1_ROLLBACK_BRANCH = "pr169-qku-formula-exp1-rollback"
VALIDATION_FIXTURE_BRANCH = "pr-ci-fastfail-validation-context-preflight"
ST12A_BRANCH = "agent/st12a-contract-envelope"
ST12B_BRANCH = "agent/st12b-contextual-computability-v3"
ST12C_BRANCH = "agent/st12c-deterministic-receipts-accounting-v1"
ST12E_BRANCH = "agent/st12e-capability-guard"
ST12D_BRANCH = "agent/st12d-mode-snapshot-boundary"
ST12F_BRANCH = "agent/st12f-evidence-model-risk-v1"
ST12G_BRANCH = "agent/st12g-existing-owner-projections-v2"
ST12H_BRANCH = "agent/st12h-validation-currentization-operations-publication"
ST12G_INDEPENDENT_ARCHITECTURE_SCRIPT_NAME = (
    "independent_validate_qku_computation_control_plane_architecture.py"
)
ST12G_ARCHITECTURE_ADDITIVE_MODULES = ("existing_owner_projection.py",)


def build_st12g_architecture_validation_command(
    python_executable: str,
) -> tuple[str, ...]:
    """Build the one authoritative additive architecture validation command."""

    if type(python_executable) is not str or not python_executable.strip():
        raise ValueError("python_executable must be nonempty text")
    additive_modules = repr(ST12G_ARCHITECTURE_ADDITIVE_MODULES)
    return (
        python_executable,
        "-c",
        (
            "from tools import "
            "independent_validate_qku_computation_control_plane_architecture "
            "as validator; "
            "validator.PRODUCTION_NAMES = "
            "tuple(dict.fromkeys((*validator.PRODUCTION_NAMES, "
            f"*{additive_modules}))); "
            "raise SystemExit(validator.main("
            "emit_stage1_launch_graph_marker=False))"
        ),
    )

_PR168_BRANCHES = frozenset(
    {
        PR168_GFP_BRANCH,
        PR168_RP_BRANCH,
        PR168_RANK_BRANCH,
        PR168_DATA1_BRANCH,
        PR168_DATA1A_BRANCH,
        PR168_GFP2R_BRANCH,
        PR168_RP2_BRANCH,
        PR168_MAP3_BRANCH,
        PR168_RP3_BRANCH,
        PR168_RANK3_BRANCH,
        PR168_RP5A_BRANCH,
        PR168_RP5B_BRANCH,
        PR168_RP5C_BRANCH,
        PR168_RP5C_POST_MERGE_REPAIR_BRANCH,
        PR168_VS1_BRANCH,
        PR168_RP5D_BRANCH,
        PR168_RP5E_BRANCH,
        PR168_RP5D_R1_BRANCH,
        PR168_RP5F_BRANCH,
        PR168_RP5G_BRANCH,
        PR168_RANK4_BRANCH,
        PR168_QOPT1_BRANCH,
        PR168_VS2_BRANCH,
        PR168_MEM1_BRANCH,
        PR169_DASH1_BRANCH,
        PR169_DASH1_UI1_BRANCH,
        PR169_DASH1_UI1_R1_BRANCH,
        PR169_DASH1_UI1_R2_BRANCH,
        PR169_DASH1_UI1_R2_R1_BRANCH,
        PR169_DASH1_UI1_R2_R2_BRANCH,
        PR169_DASH1_UI1_R2_R3_BRANCH,
        PR169_DASH1_UI1_R2_R4_BRANCH,
        PR169_DASH1_UI1_R2_R5_BRANCH,
        PR169_DASH1_UI1_R2_R6_BRANCH,
        PR169_READINESS1_BRANCH,
        PR169_PRETRADE1_BRANCH,
        PR169_SVC1_BRANCH,
        PR169_AGENT_ORCH1_BRANCH,
        PR169_VAL1_BRANCH,
        PR169_QKU_FORMULA_EXP1_ROLLBACK_BRANCH,
        VALIDATION_FIXTURE_BRANCH,
        ST12A_BRANCH,
    }
)
_VALIDATION_CONTEXT_BRANCHES = frozenset({VALIDATION_FIXTURE_BRANCH})

ST12A_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/authority.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/bindings.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/context.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/dependency_graph.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/errors.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/identity_adapter.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/implementation_registry.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/models.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/oracle_contracts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/parameter_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/plugin_adapter.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/protocols.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/quantum_adapter.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/serialization.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_rights.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/specification.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_canonical_owner_uniqueness.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_consume_not_rebuild.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_contextual_computability.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_contract_envelope_completeness.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_control_plane_boundary.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_cross_platform_paths.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_current_repository_reconciliation.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_dependency_graph_soundness.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_generated_artifact_ownership.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_identity_plane_binding.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_mode_evidence_orthogonality.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_no_orphan_consumers.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_operation_contract_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_route_not_runtime.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_schema_cross_consistency.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_snapshot_boundary.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_step12_tranche_readiness.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_tranche_dag_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_transaction_boundary.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/operations/test_configuration_control.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/operations/test_health_readiness.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/operations/test_lifecycle_supervision.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/operations/test_runtime_topology.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/quantum/test_constraint_mapping.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/quantum/test_consume_existing_mapper.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/quantum/test_model_semantics.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/quantum/test_objective_sense_and_scale.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/quantum/test_problem_shape_classification.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/quantum/test_variable_encoding.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_authentication_binding.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_authorization_least_privilege.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_default_deny_capabilities.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_input_validation.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_secret_isolation.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_threat_model_completeness.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/source/test_all_29_revalidated.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/source/test_conflict_resolution.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/source/test_effective_epoch.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/source/test_fact_atomicity.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/source/test_source_precedence.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/build_qku_computation_control_plane.py",
        "tools/changed_area_validation_router.py",
        "tools/ci_branch_context.py",
        "tools/independent_validate_qku_computation_control_plane.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/independent_validate_qku_computation_control_plane_operations.py",
        "tools/independent_validate_qku_computation_control_plane_quantum.py",
        "tools/independent_validate_qku_computation_control_plane_security.py",
        "tools/independent_validate_qku_computation_control_plane_source.py",
        "tools/run_validation_gates.py",
        "tools/validate_qku_computation_control_plane.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
    }
)
ST12A_SHARED_CURRENTIZATION_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/PR168_RP5A_FinalSummary.report.json",
        "docs/master_plan/generated/PR168_RP5A_NoDeletionProof.report.json",
        "tests/pr168_rp5a/test_no_validation_scope_removal.py",
        "tools/build_pr168_rp5a_legacy_semantic_audit.py",
        "tools/pr168_rp5a_validator.py",
    }
)
ST12B_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/contextual_computability.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/fallback.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/freshness.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_resolver.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/point_in_time.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/service.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/stack_resolver.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/unit_conversion.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/bindings.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/dependency_graph.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/errors.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/implementation_registry.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/models.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/oracle_contracts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/parameter_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/quantum_adapter.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/specification.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/operations/test_runtime_topology.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_manifest_and_ownership.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_math_oracle_vectors.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_resolution_pipeline.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_source_quantum_model_risk.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/build_qku_computation_control_plane.py",
        "tools/changed_area_validation_router.py",
        "tools/ci_branch_context.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/independent_validate_qku_computation_control_plane_latency.py",
        "tools/independent_validate_qku_computation_control_plane_model_risk.py",
        "tools/independent_validate_qku_computation_control_plane_operations.py",
        "tools/independent_validate_qku_computation_control_plane_source.py",
        "tools/run_validation_gates.py",
        "tools/validate_qku_computation_control_plane.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
ST12B_VALIDATION_CONTEXT_EXACT_PATHS = frozenset(
    ST12B_ALLOWED_EXACT_PATHS
    - (
        ST12A_ALLOWED_EXACT_PATHS
        | ST12A_SHARED_CURRENTIZATION_EXACT_PATHS
    )
)

ST12C_PREDECESSOR_CURRENTIZATION_EXACT_PATHS = frozenset(
    {
        "tests/atomicrows/test_source_backed_classical_quantum_parameter_default_target_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/operations/test_runtime_topology.py",
        "tools/independent_validate_qku_computation_control_plane_operations.py",
    }
)
ST12C_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/accounting.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/context.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/economic_math.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/errors.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/idempotency.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/implementation_registry.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/lifecycle.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/migrations.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/models.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/oracle_contracts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/outbox.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/parameter_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/rollback.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/service.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/sqlite_reference.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/transaction.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/__init__.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/execution/__init__.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/execution/test_contract_matrix.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/build_qku_computation_control_plane.py",
        "tools/changed_area_validation_router.py",
        "tools/ci_branch_context.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/independent_validate_qku_computation_control_plane_accounting.py",
        "tools/independent_validate_qku_computation_control_plane_execution.py",
        "tools/run_validation_gates.py",
        "tools/validate_qku_computation_control_plane.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
) | ST12C_PREDECESSOR_CURRENTIZATION_EXACT_PATHS
ST12C_VALIDATION_CONTEXT_EXACT_PATHS = frozenset(
    ST12C_ALLOWED_EXACT_PATHS
    - (
        ST12A_ALLOWED_EXACT_PATHS
        | ST12A_SHARED_CURRENTIZATION_EXACT_PATHS
        | ST12B_ALLOWED_EXACT_PATHS
        | ST12C_PREDECESSOR_CURRENTIZATION_EXACT_PATHS
    )
)

ST12E_PREDECESSOR_CURRENTIZATION_EXACT_PATHS = frozenset(
    {
        "tests/stage1_prediction_markets/"
        "qku_computation_control_plane/"
        "tranche_b/test_service_operations.py",
    }
)
ST12E_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/agents/pr169_agent_orch1_resolvers.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/agent_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/errors.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/models.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/parameter_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/protocols.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/service.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "docs/master_plan/generated/qku_control_plane/agent_capability/manifest.json",
        "docs/master_plan/generated/qku_control_plane/agent_capability/policy.jsonl",
        "docs/master_plan/generated/qku_control_plane/agent_capability/parameter_scope.jsonl",
        "tools/build_qku_computation_control_plane.py",
        "tools/validate_qku_computation_control_plane.py",
        "tools/independent_validate_qku_computation_control_plane_e.py",
        "tools/independent_validate_qku_computation_control_plane_agent.py",
        "tools/independent_validate_qku_computation_control_plane_llm.py",
        "tools/independent_validate_qku_computation_control_plane_security.py",
        "tools/independent_validate_qku_computation_control_plane.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_e/__init__.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_e/test_policy_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_e/test_integration_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_e/test_adversarial_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_consume_not_rebuild.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_operation_contract_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/operations/test_runtime_topology.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tools/validation_inventory.py",
        "tools/changed_area_validation_router.py",
        "tools/run_validation_gates.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
) | ST12E_PREDECESSOR_CURRENTIZATION_EXACT_PATHS
ST12E_VALIDATION_CONTEXT_EXACT_PATHS = frozenset(
    ST12E_ALLOWED_EXACT_PATHS
    - (
        ST12A_ALLOWED_EXACT_PATHS
        | ST12A_SHARED_CURRENTIZATION_EXACT_PATHS
        | ST12B_ALLOWED_EXACT_PATHS
        | ST12C_ALLOWED_EXACT_PATHS
        | ST12E_PREDECESSOR_CURRENTIZATION_EXACT_PATHS
    )
)

ST12D_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/bindings.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/contextual_computability.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/errors.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/implementation_registry.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_resolver.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/latency_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/mode_snapshot_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/models.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/oracle_contracts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/parameter_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/protocols.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/service.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/specification.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/stack_resolver.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_policy_state_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_integration_snapshot_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_adversarial_latency_security_matrix.py",
        "tools/independent_validate_qku_computation_control_plane_d.py",
        "tools/independent_validate_qku_computation_control_plane.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/validate_qku_computation_control_plane.py",
        "tools/build_qku_computation_control_plane.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/changed_area_validation_router.py",
        "tools/ci_branch_context.py",
        "tools/run_validation_gates.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/qku_control_plane/mode_snapshot/manifest.json",
        "docs/master_plan/generated/qku_control_plane/mode_snapshot/control_closure.jsonl",
        "docs/master_plan/generated/qku_control_plane/mode_snapshot/parameter_binding_refs.jsonl",
        "docs/master_plan/generated/qku_control_plane/mode_snapshot/mode_state_registry.jsonl",
        "docs/master_plan/generated/qku_control_plane/mode_snapshot/transition_matrix.jsonl",
        "docs/master_plan/generated/qku_control_plane/mode_snapshot/d_input_universe.jsonl",
        "docs/master_plan/generated/qku_control_plane/mode_snapshot/computability_dispositions.jsonl",
        "docs/master_plan/generated/qku_control_plane/mode_snapshot/artifact_connectivity.jsonl",
        "docs/master_plan/generated/qku_control_plane/mode_snapshot/validation_summary.json",
    }
)
ST12D_VALIDATION_CONTEXT_EXACT_PATHS = frozenset(
    ST12D_ALLOWED_EXACT_PATHS
    - (
        ST12A_ALLOWED_EXACT_PATHS
        | ST12A_SHARED_CURRENTIZATION_EXACT_PATHS
        | ST12B_ALLOWED_EXACT_PATHS
        | ST12C_ALLOWED_EXACT_PATHS
        | ST12E_ALLOWED_EXACT_PATHS
    )
)

_ST12F_RESOURCE_NAMES = (
    "st12f_parameter_resources_manifest.json",
    "st12f_parameter_rows_0001_0320.jsonl",
    "st12f_parameter_rows_0321_0640.jsonl",
    "st12f_parameter_rows_0641_0960.jsonl",
    "st12f_parameter_rows_0961_1280.jsonl",
    "st12f_parameter_rows_1281_1600.jsonl",
    "st12f_parameter_rows_1601_1920.jsonl",
    "st12f_parameter_rows_1921_2240.jsonl",
    "st12f_parameter_rows_2241_2560.jsonl",
    "st12f_parameter_rows_2561_2880.jsonl",
    "st12f_parameter_rows_2881_3200.jsonl",
    "st12f_parameter_rows_3201_3520.jsonl",
    "st12f_parameter_rows_3521_3840.jsonl",
)
_ST12F_PROJECTION_NAMES = (
    "cohort_registry.jsonl",
    "evidence_bundle_registry.jsonl",
    "evidence_metric_registry.jsonl",
    "independent_review_contracts.jsonl",
    "llm_annotation_contracts.jsonl",
    "manifest.json",
    "model_risk_adjudications.jsonl",
    "no_trade_comparisons.jsonl",
    "paper_result_contracts.jsonl",
    "parent_input_locks.jsonl",
    "quantum_benchmark_contracts.jsonl",
    "replay_result_contracts.jsonl",
    "validation_summary.json",
)
ST12F_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        *(f"src/qtt/stage1_prediction_markets/qku_computation_control_plane/data/{name}" for name in _ST12F_RESOURCE_NAMES),
        *(f"docs/master_plan/generated/qku_control_plane/evidence/{name}" for name in _ST12F_PROJECTION_NAMES),
        "src/qtt/core/testing/gate_result.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/agent_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/cohort_compiler.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/errors.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/evidence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/fallback.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/implementation_registry.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_lock.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_resolver.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/llm_gateway.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/model_risk.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/models.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/oracle_contracts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/parameter_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/protocols.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/quantum_adapter.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/quantum_benchmark.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/service.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/specification.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "tests/core/test_qtt_cumulative_gate.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_mode_evidence_orthogonality.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_policy_state_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_e/test_adversarial_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_e/test_integration_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_model_risk_llm_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_quantum_benchmark_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_replay_paper_evidence_matrix.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/build_qku_computation_control_plane.py",
        "tools/changed_area_validation_router.py",
        "tools/ci_branch_context.py",
        "tools/independent_validate_qku_computation_control_plane.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/independent_validate_qku_computation_control_plane_d.py",
        "tools/independent_validate_qku_computation_control_plane_execution.py",
        "tools/independent_validate_qku_computation_control_plane_llm.py",
        "tools/independent_validate_qku_computation_control_plane_model_risk.py",
        "tools/independent_validate_qku_computation_control_plane_operations.py",
        "tools/independent_validate_qku_computation_control_plane_quantum.py",
        "tools/independent_validate_qku_computation_control_plane_security.py",
        "tools/independent_validate_qku_computation_control_plane_source.py",
        "tools/run_validation_gates.py",
        "tools/validate_qku_computation_control_plane.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
    }
)
if len(ST12F_ALLOWED_EXACT_PATHS) != 82:
    raise RuntimeError("ST12-F exact current-main scope must contain 82 paths")

ST12G_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/existing_owner_projection.py",
        "tools/independent_validate_qku_computation_control_plane_g.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_g/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_g/test_consumer_integration_matrix.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/protocols.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "tools/build_qku_computation_control_plane.py",
        "tools/validate_qku_computation_control_plane.py",
        "tools/independent_validate_qku_computation_control_plane.py",
        "tools/build_pr169_readiness1.py",
        "src/qtt/readiness/pr169_readiness1_resolvers.py",
        "tools/validate_pr169_readiness1.py",
        "tools/build_pr169_pretrade1.py",
        "src/qtt/pretrade/pr169_pretrade1_resolvers.py",
        "tools/validate_pr169_pretrade1.py",
        "tools/build_pr169_agent_orch1.py",
        "src/qtt/agents/pr169_agent_orch1_resolvers.py",
        "tools/validate_pr169_agent_orch1.py",
        "tools/build_pr169_svc1.py",
        "src/qtt/service/pr169_svc1_resolvers.py",
        "tools/validate_pr169_svc1.py",
        "src/qtt/dashboard/owner_surface_models.py",
        "src/qtt/dashboard/owner_dashboard_projection_builder.py",
        "src/qtt/dashboard/owner_surface_resolver.py",
        "src/qtt/dashboard/owner_dashboard_validator.py",
        "tools/build_pr169_dash1_owner_dashboard_ui.py",
        "tools/validate_pr169_dash1_owner_dashboard_ui.py",
        "tools/validation_scope_registry.py",
        "tools/validation_inventory.py",
        "tools/changed_area_validation_router.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/operations/test_runtime_topology.py",
        "docs/master_plan/generated/qku_control_plane/existing_owner_projection/st12g_projection_contract_manifest.json",
        "docs/master_plan/generated/pr169_readiness1/st12g_evidence_projection_contract.generated.jsonl",
        "docs/master_plan/generated/pr169_pretrade1/st12g_evidence_projection_contract.generated.jsonl",
        "docs/master_plan/generated/pr169_agent_orch1/st12g_evidence_handoff_contract.generated.jsonl",
        "docs/master_plan/generated/pr169_svc1/st12g_evidence_view_contract.generated.jsonl",
        "docs/master_plan/generated/pr169_dash1/st12g_evidence_owner_view_contract.generated.jsonl",
        "docs/master_plan/generated/pr169_readiness1/readiness_manifest.json",
        "docs/master_plan/generated/pr169_readiness1/no_orphan.report.json",
        "docs/master_plan/generated/pr169_pretrade1/pretrade_manifest.json",
        "docs/master_plan/generated/pr169_pretrade1/no_orphan.report.json",
        "docs/master_plan/generated/pr169_agent_orch1/manifest.json",
        "docs/master_plan/generated/pr169_agent_orch1/no_orphan.report.json",
        "docs/master_plan/generated/pr169_svc1/service_manifest.json",
        "docs/master_plan/generated/pr169_svc1/no_orphan.report.json",
        "docs/master_plan/generated/pr169_dash1/owner_dashboard_registry_manifest.json",
        "docs/master_plan/generated/pr169_dash1/owner_dashboard_no_orphan.report.json",
        "docs/master_plan/generated/pr169_dash1/owner_data_value_route_map.generated.jsonl",
        "docs/master_plan/generated/pr169_dash1/owner_surface_projection_manifest.generated.jsonl",
        "docs/master_plan/generated/pr169_dash1/validation_summary.report.json",
        "docs/master_plan/generated/pr169_dash1/owner_dashboard_ui_manifest.json",
        "docs/master_plan/generated/pr169_dash1/ui/owner_dashboard_review_data.generated.json",
        "docs/master_plan/generated/pr169_dash1/ui/owner_dashboard_review_bootstrap.generated.js",
        "docs/master_plan/generated/pr169_dash1/ui1_r2r6/truth.generated.json",
        "docs/master_plan/generated/pr169_dash1/ui1_r2r6/centralization_manifest.json",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
if len(ST12G_ALLOWED_EXACT_PATHS) != 65:
    raise RuntimeError("ST12-G exact authorized scope must contain 65 paths")

ST12H_ALLOWED_EXACT_PATHS = frozenset(
    {
        ".github/workflows/qtt_validation.yml",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/models.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/lifecycle.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/parameter_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "tools/build_qku_computation_control_plane.py",
        "tools/validate_qku_computation_control_plane.py",
        "tools/independent_validate_qku_computation_control_plane.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/changed_area_validation_router.py",
        "tools/run_validation_gates.py",
        "tools/ci_branch_context.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_h/test_contract_matrix.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "docs/master_plan/generated/qku_control_plane/st12_h_validation_currentization_operations_publication.report.json",
        "docs/master_plan/generated/qku_control_plane/st12_h_final_step12_handoff.report.json",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

_ST12H_VALIDATION_CONTEXT_EXACT_PATHS = frozenset(
    ST12H_ALLOWED_EXACT_PATHS
    - (
        ST12A_ALLOWED_EXACT_PATHS
        | ST12A_SHARED_CURRENTIZATION_EXACT_PATHS
        | ST12B_ALLOWED_EXACT_PATHS
        | ST12C_ALLOWED_EXACT_PATHS
        | ST12D_ALLOWED_EXACT_PATHS
        | ST12E_ALLOWED_EXACT_PATHS
        | ST12F_ALLOWED_EXACT_PATHS
        | ST12G_ALLOWED_EXACT_PATHS
    )
)

ST12H_READ_ONLY_PREDECESSOR_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/accounting.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/agent_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/authority.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/bindings.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/cohort_compiler.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/context.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/contextual_computability.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/dependency_graph.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/economic_math.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/errors.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/evidence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/existing_owner_projection.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/fallback.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/freshness.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/idempotency.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/identity_adapter.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/implementation_registry.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_lock.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_resolver.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/latency_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/llm_gateway.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/migrations.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/mode_snapshot_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/model_risk.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/oracle_contracts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/outbox.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/plugin_adapter.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/point_in_time.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/protocols.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/quantum_adapter.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/quantum_benchmark.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/rollback.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/serialization.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/service.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_rights.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/specification.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/sqlite_reference.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/stack_resolver.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/transaction.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/unit_conversion.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/independent_validate_qku_computation_control_plane_accounting.py",
        "tools/independent_validate_qku_computation_control_plane_d.py",
        "tools/independent_validate_qku_computation_control_plane_execution.py",
        "tools/independent_validate_qku_computation_control_plane_latency.py",
        "tools/independent_validate_qku_computation_control_plane_llm.py",
        "tools/independent_validate_qku_computation_control_plane_model_risk.py",
        "tools/independent_validate_qku_computation_control_plane_operations.py",
        "tools/independent_validate_qku_computation_control_plane_quantum.py",
        "tools/independent_validate_qku_computation_control_plane_security.py",
        "tools/independent_validate_qku_computation_control_plane_source.py",
        "tools/independent_validate_qku_computation_control_plane_g.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/execution/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_model_risk_llm_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/operations/test_runtime_topology.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_adversarial_latency_security_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/source/test_all_29_revalidated.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_g/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_g/test_consumer_integration_matrix.py",
        "tools/validate_validation_inventory.py",
        "tools/validate_validation_scope_registry.py",
        "tools/validate_ci_branch_context_matrix.py",
        "tools/currentize_pr152_after_generated_artifacts.py",
        "tools/validate_grand_global_debug_logical_consistency_audit.py",
    }
)

S1_KALSHI_FEE_ROUNDING_CASHFLOW_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/economic_math.py",
        "src/qtt/pretrade/pr169_pretrade1_resolvers.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/qtt_test_gate.py",
        "tools/validate_no_runtime_artifacts.py",
        "tests/core/test_qtt_cumulative_gate.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

S1_KALSHI_SCHEDULED_FEE_SCENARIO_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/pretrade/pr169_pretrade1_resolvers.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tools/independent_validate_qku_computation_control_plane_source.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

S1_KALSHI_SOURCE_USE_ADMISSION_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/service/owner_source_use.py",
        "src/qtt/service/owner_source_use_windows.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/transaction.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/sqlite_reference.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/pretrade/pr169_pretrade1_resolvers.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "tools/validate_no_runtime_artifacts.py",
        "tools/validate_source_fact_binding_connector_semantic_readiness_static.py",
        "tools/independent_validate_qku_computation_control_plane_execution.py",
        "tools/independent_validate_qku_computation_control_plane_source.py",
        "tools/independent_validate_qku_computation_control_plane_security.py",
        "tools/independent_validate_qku_computation_control_plane_operations.py",
        ".github/workflows/qtt_validation.yml",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tests/source_evidence/test_s1_pit_data_phase_a_01.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_source_quantum_model_risk.py",
        "tests/fail_closed/test_no_runtime_artifacts_strict.py",
        "tests/source_evidence/test_source_fact_binding_connector_semantic_readiness_static.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

S1_SOURCE_USE_CUSTODY_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/persistence.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/sqlite_reference.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/transaction.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py",
        "tools/independent_validate_qku_computation_control_plane_execution.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

S1_KALSHI_SCENARIO_BOOTSTRAP_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/pretrade/pr169_pretrade1_resolvers.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

S1_KALSHI_OBSERVED_FEE_COHORT_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/validation.py",
        "src/qtt/pretrade/pr169_pretrade1_resolvers.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_source_quantum_model_risk.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/validate_no_runtime_artifacts.py",
        "tools/validate_source_fact_binding_connector_semantic_readiness_static.py",
        "tests/source_evidence/test_source_fact_binding_connector_semantic_readiness_static.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

S1_KALSHI_MARKET_SERIES_LINK_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/pretrade/pr169_pretrade1_resolvers.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

S1_KALSHI_SERIES_FEE_CANDIDATES_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/pretrade/pr169_pretrade1_resolvers.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/security/test_deserialization_safety.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

S1_KALSHI_QUADRATIC_TAKER_INPUTS_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/economic_math.py",
        "src/qtt/pretrade/pr169_pretrade1_resolvers.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/accounting/test_contract_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_b/test_service_operations.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

S1_LAUNCH_GRAPH_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/stage1_launch_graph.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "tools/build_qku_computation_control_plane.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tools/validation_inventory.py",
        "tools/changed_area_validation_router.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_policy_state_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_integration_snapshot_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_adversarial_latency_security_matrix.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/architecture/test_repository_file_closure.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

S1_PIT_DATA_PHASE_A_01_NORMAL_CHANGED_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/point_in_time.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/freshness.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/input_resolver.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/receipts.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/source_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "src/qtt/stage1_prediction_markets/market_data_ingest/policy.py",
        "src/qtt/stage1_prediction_markets/market_data_ingest/adapter.py",
        "src/qtt/stage1_prediction_markets/market_data_ingest/binding.py",
        "src/qtt/stage1_prediction_markets/market_data_ingest/source_dependency.py",
        "src/qtt/stage1_prediction_markets/market_data_ingest/validator.py",
        "src/qtt/stage1_prediction_markets/market_data_ingest/canonical_market_data_ingest_event.schema.json",
        "src/qtt/stage1_prediction_markets/market_data_ingest/market_data_source_dependency.schema.json",
        "src/qtt/stage1_prediction_markets/market_data_ingest/market_data_no_live_network_attestation.schema.json",
        "src/qtt/stage1_prediction_markets/market_data_ingest/handoff.py",
        "src/qtt/stage1_prediction_markets/market_data_ingest/market_data_ingest_downstream_handoff.schema.json",
        "src/qtt/stage1_prediction_markets/market_data_ingest/__init__.py",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/policy.py",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/builder.py",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/integrity.py",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/input_lock.py",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/validator.py",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/event_state_snapshot.schema.json",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/orderbook_snapshot.schema.json",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/snapshot_builder_binding.schema.json",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/handoff.py",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/snapshot_downstream_handoff.schema.json",
        "src/qtt/stage1_prediction_markets/orderbook_event_state_snapshot/__init__.py",
        "tests/source_evidence/test_pr132_schema_enums_and_quantum_fields_match_policy_constants.py",
        "tests/source_evidence/test_s1_pit_data_phase_a_01.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tools/validation_inventory.py",
        "tools/changed_area_validation_router.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
    }
)
S1_PIT_DATA_PHASE_A_01_CONDITIONAL_CHANGED_PATHS = frozenset(
    {
        "docs/master_plan/generated/"
        "PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)
S1_PIT_DATA_PHASE_A_01_ALLOWED_EXACT_PATHS = frozenset(
    (
        *S1_PIT_DATA_PHASE_A_01_NORMAL_CHANGED_PATHS,
        *S1_PIT_DATA_PHASE_A_01_CONDITIONAL_CHANGED_PATHS,
    )
)
if (
    len(S1_PIT_DATA_PHASE_A_01_NORMAL_CHANGED_PATHS) != 38
    or len(S1_PIT_DATA_PHASE_A_01_CONDITIONAL_CHANGED_PATHS) != 1
    or S1_PIT_DATA_PHASE_A_01_NORMAL_CHANGED_PATHS.intersection(
        S1_PIT_DATA_PHASE_A_01_CONDITIONAL_CHANGED_PATHS
    )
    or len(S1_PIT_DATA_PHASE_A_01_ALLOWED_EXACT_PATHS) != 39
    or not S1_PIT_DATA_PHASE_A_01_NORMAL_CHANGED_PATHS.issubset(
        S1_PIT_DATA_PHASE_A_01_ALLOWED_EXACT_PATHS
    )
    or not S1_PIT_DATA_PHASE_A_01_CONDITIONAL_CHANGED_PATHS.issubset(
        S1_PIT_DATA_PHASE_A_01_ALLOWED_EXACT_PATHS
    )
):
    raise RuntimeError("S1 PIT Phase A-01 exact path closure must remain exact")

S1_PLUGIN_PACKAGE_CURRENTIZATION_ALLOWED_EXACT_PATHS = frozenset(
    {
        "src/qtt/plugins/contracts.py",
        "src/qtt/stage1_prediction_markets/pr162e_plugin_framework/constants.py",
        "src/qtt/plugins/dag.py",
        "src/qtt/plugins/registry.py",
        "src/qtt/plugins/__init__.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/plugin_adapter.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/serialization.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/agent_policy.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/__init__.py",
        "tools/build_qku_computation_control_plane.py",
        "tools/independent_validate_qku_computation_control_plane_architecture.py",
        "tools/ci_branch_context.py",
        "tools/validation_scope_registry.py",
        "tools/validation_inventory.py",
        "tools/changed_area_validation_router.py",
        "tests/pr162e/test_pr162e_plugin_abi.py",
        "tests/pr162e/test_pr162e_dependency_dag.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/test_integration_snapshot_matrix.py",
        "tests/tools/test_ci_branch_context.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "docs/master_plan/generated/qku_control_plane/agent_capability/manifest.json",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

ST12H_EXACT_VALIDATION_COMMANDS = (
    ("python", "tools/independent_validate_qku_computation_control_plane_accounting.py"),
    ("python", "tools/independent_validate_qku_computation_control_plane_execution.py"),
    ("python", "tools/independent_validate_qku_computation_control_plane_llm.py"),
    ("python", "tools/independent_validate_qku_computation_control_plane_operations.py"),
    ("python", "tools/independent_validate_qku_computation_control_plane_security.py"),
    ("python", "tools/independent_validate_qku_computation_control_plane_source.py"),
    ("python", "tools/validate_qku_computation_control_plane.py", "--domain", "accounting"),
    ("python", "tools/validate_qku_computation_control_plane.py", "--domain", "execution"),
    ("python", "tools/validate_qku_computation_control_plane.py", "--domain", "llm"),
    ("python", "tools/validate_qku_computation_control_plane.py", "--domain", "operations"),
    ("python", "tools/validate_qku_computation_control_plane.py", "--domain", "security"),
    ("python", "tools/validate_qku_computation_control_plane.py", "--domain", "source"),
)


def build_st12h_validation_commands(
    python_executable: str,
) -> tuple[tuple[str, ...], ...]:
    if (
        type(python_executable) is not str
        or not python_executable
        or python_executable.strip() != python_executable
    ):
        raise ValueError("python_executable must be canonical nonempty text")
    return tuple(
        (python_executable, *command[1:])
        for command in ST12H_EXACT_VALIDATION_COMMANDS
    )


if (
    len(ST12H_ALLOWED_EXACT_PATHS) != 25
    or len(ST12H_READ_ONLY_PREDECESSOR_PATHS) != 66
    or ST12H_ALLOWED_EXACT_PATHS.intersection(ST12H_READ_ONLY_PREDECESSOR_PATHS)
    or len(ST12H_EXACT_VALIDATION_COMMANDS) != 12
):
    raise RuntimeError("ST12-H path and command closure must remain exact")

ST12G_FORBIDDEN_EXACT_PATHS = frozenset(
    {
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/readiness_projection.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/pretrade_projection.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/svc_projection.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/agent_orch_projection.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/dashboard_projection.py",
        "src/qtt/stage1_prediction_markets/qku_computation_control_plane/projection_manifest.py",
        "tests/qku_computation_control_plane/test_projection_integrity.py",
    }
)

_PR168_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tools/build_pr168_gfp_global_formula_discovery_real_computation.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/stage1_prediction_markets/pr167_open_trade_simulator_integration/test_pr167_idempotence.py",
        "src/qtt/stage1_prediction_markets/atomicrows_semantic_field_coverage_enrichment_plan/report.py",
        "src/qtt/stage1_prediction_markets/atomicrows_semantic_value_materialization_authorization_handoff_readiness_gate/report.py",
        "src/qtt/stage1_prediction_markets/atomicrows_semantic_value_materialization_owner_authorization_gate/report.py",
        "src/qtt/stage1_prediction_markets/grand_global_debug_logical_consistency_audit/report.py",
        "src/qtt/stage1_prediction_markets/qtt_owner_global_override_directive_currentization_and_internal_gate_release/report.py",
        "tools/ci_branch_context.py",
        "tools/validate_idempotence_runtime_containment.py",
    }
)

_PR168_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_GFP_*.report.json",
    "docs/master_plan/generated/pr168_gfp_shards/PR168_GFP_*.json",
    "src/qtt/stage1_prediction_markets/pr168_gfp_real_computation/**",
    "tests/pr168_gfp/**",
    "tools/validate_pr168_gfp_*.py",
)

_PR168_RP_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/qtt_authority_reason_code_registry.py",
        "tools/validate_qtt_authority_reason_code_registry.py",
        "tests/tools/test_qtt_authority_reason_code_registry.py",
        "tools/validation_inventory.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tools/build_pr168_rp_formula_based_replay_paper_recompute.py",
        "tools/run_validation_gates.py",
    }
)

_PR168_RP_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_RP_*.report.json",
    "docs/master_plan/generated/pr168_rp_shards/PR168_RP_*.report.json",
    "tools/pr168_rp_*.py",
    "tools/validate_pr168_rp_*.py",
    "tests/pr168_rp/**",
)

_PR168_RANK_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/qtt_authority_reason_code_registry.py",
        "tools/validate_qtt_authority_reason_code_registry.py",
        "tests/tools/test_qtt_authority_reason_code_registry.py",
        "tools/validation_inventory.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tools/run_validation_gates.py",
        "tools/build_pr168_rank_evidence_backed_ranking.py",
    }
)

_PR168_RANK_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_RANK_*.report.json",
    "docs/master_plan/generated/pr168_rank_shards/PR168_RANK_*.report.json",
    "tools/pr168_rank_*.py",
    "tools/validate_pr168_rank_*.py",
    "tests/pr168_rank/**",
)

_PR168_DATA1_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tools/build_pr168_data1_public_market_data_snapshots.py",
        "tools/validate_pr168_data1_public_market_data_snapshots.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
    }
)

_PR168_DATA1_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_DATA1_*.report.json",
    "docs/master_plan/generated/pr168_data1_snapshots/**/*.jsonl",
    "docs/master_plan/generated/pr168_data1_snapshots/**/*.manifest.json",
    "docs/master_plan/generated/pr168_data1_forward_l2/**/*.jsonl",
    "docs/master_plan/generated/pr168_data1_forward_l2/**/*.manifest.json",
    "docs/master_plan/generated/pr168_data1_historical_replay_candidates/**/*.jsonl",
    "docs/master_plan/generated/pr168_data1_historical_replay_candidates/**/*.manifest.json",
    "tools/pr168_data1_*.py",
    "tests/pr168_data1/**",
)

_PR168_DATA1A_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tools/build_pr168_data1a_focused_audit.py",
        "tools/validate_pr168_data1a_focused_audit.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR168_DATA1A_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_DATA1A_*.report.json",
    "docs/master_plan/generated/pr168_data1a_audit/*.jsonl",
    "docs/master_plan/generated/pr168_data1a_audit/*.manifest.json",
    "docs/master_plan/generated/pr168_data1a_audit/**/*.jsonl",
    "docs/master_plan/generated/pr168_data1a_audit/**/*.manifest.json",
    "tools/pr168_data1a_*.py",
    "tests/pr168_data1a/**",
)

_PR168_GFP2R_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tools/build_pr168_gfp2r_data1a_gated_candidate_recompute.py",
        "tools/validate_pr168_gfp2r_data1a_gated_candidate_recompute.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR168_GFP2R_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_GFP2R_*.report.json",
    "docs/master_plan/generated/pr168_gfp2r_candidate_compute/*.jsonl",
    "docs/master_plan/generated/pr168_gfp2r_candidate_compute/*.manifest.json",
    "docs/master_plan/generated/pr168_gfp2r_candidate_compute/**/*.jsonl",
    "docs/master_plan/generated/pr168_gfp2r_candidate_compute/**/*.manifest.json",
    "tools/pr168_gfp2r_*.py",
    "tests/pr168_gfp2r/**",
)

_PR168_RP2_ALLOWED_EXACT_PATHS = frozenset(
    {
        "tools/build_pr168_rp2_map2.py",
        "tools/validate_pr168_rp2_map2.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR168_RP2_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_RP2_*.report.json",
    "docs/master_plan/generated/rp2p/*.jsonl",
    "docs/master_plan/generated/rp2p/*.manifest.json",
    "docs/master_plan/generated/rp2p/**/*.jsonl",
    "docs/master_plan/generated/rp2p/**/*.manifest.json",
    "tools/pr168_rp2_*.py",
    "tests/pr168_rp2/**",
)

_PR168_MAP3_ALLOWED_EXACT_PATHS = frozenset(
    {
        "tools/build_pr168_map3.py",
        "tools/validate_pr168_map3.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/validation_inventory.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tools/run_validation_gates.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

_PR168_MAP3_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_MAP3_*.report.json",
    "docs/master_plan/generated/map3/*.jsonl",
    "docs/master_plan/generated/map3/*.manifest.json",
    "docs/master_plan/generated/map3/**/*.jsonl",
    "docs/master_plan/generated/map3/**/*.manifest.json",
    "tools/pr168_map3_*.py",
    "tests/pr168_map3/**",
)

_PR168_RP3_ALLOWED_EXACT_PATHS = frozenset(
    {
        "tools/build_pr168_rp3.py",
        "tools/validate_pr168_rp3.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR168_RP3_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_RP3_*.report.json",
    "docs/master_plan/generated/rp3/*.jsonl",
    "docs/master_plan/generated/rp3/*.manifest.json",
    "docs/master_plan/generated/rp3/**/*.jsonl",
    "docs/master_plan/generated/rp3/**/*.manifest.json",
    "tools/pr168_rp3_*.py",
    "tests/pr168_rp3/**",
)

_PR168_RANK3_ALLOWED_EXACT_PATHS = frozenset(
    {
        "tools/build_pr168_rank3.py",
        "tools/validate_pr168_rank3.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR168_RANK3_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_RANK3_*.report.json",
    "docs/master_plan/generated/rank3/*.jsonl",
    "docs/master_plan/generated/rank3/*.manifest.json",
    "docs/master_plan/generated/rank3/**/*.jsonl",
    "docs/master_plan/generated/rank3/**/*.manifest.json",
    "tools/pr168_rank3_*.py",
    "tests/pr168_rank3/**",
)

_PR168_RP5A_ALLOWED_EXACT_PATHS = frozenset(
    {
        "tools/build_pr168_rp5a_legacy_semantic_audit.py",
        "tools/validate_pr168_rp5a_legacy_semantic_audit.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

_PR168_RP5A_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_RP5A_*.report.json",
    "docs/master_plan/generated/rp5a/*.jsonl",
    "docs/master_plan/generated/rp5a/*.manifest.json",
    "docs/master_plan/generated/rp5a/**/*.jsonl",
    "docs/master_plan/generated/rp5a/**/*.manifest.json",
    "tools/pr168_rp5a_*.py",
    "tests/pr168_rp5a/**",
)

_PR168_RP5B_ALLOWED_EXACT_PATHS = frozenset(
    {
        "tools/build_pr168_rp5b_active_registry_safe_cleanup.py",
        "tools/validate_pr168_rp5b_active_registry_safe_cleanup.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

_PR168_RP5B_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_RP5B_*.report.json",
    "docs/master_plan/generated/rp5b/*.jsonl",
    "docs/master_plan/generated/rp5b/*.manifest.json",
    "docs/master_plan/generated/rp5b/**/*.jsonl",
    "docs/master_plan/generated/rp5b/**/*.manifest.json",
    "tools/pr168_rp5b_*.py",
    "tests/pr168_rp5b/**",
)

_PR168_RP5C_ALLOWED_EXACT_PATHS = frozenset(
    {
        "tools/build_pr168_rp5c_immutable_qku_formula_library.py",
        "tools/validate_pr168_rp5c_immutable_qku_formula_library.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

_PR168_RP5C_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/PR168_RP5C_*.report.json",
    "docs/master_plan/generated/rp5c/*.jsonl",
    "docs/master_plan/generated/rp5c/*.manifest.json",
    "docs/master_plan/generated/rp5c/**/*.jsonl",
    "docs/master_plan/generated/rp5c/**/*.manifest.json",
    "tools/pr168_rp5c_*.py",
    "tests/pr168_rp5c/**",
)

_PR168_VS1_ALLOWED_EXACT_PATHS = frozenset(
    {
        "tools/run_pr168_vs1_trading_intelligence_slice.py",
        "tools/validate_pr168_vs1_trading_intelligence_slice.py",
        "tools/pr168_rp5c_config.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

_PR168_VS1_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr168_vs1/*.jsonl",
    "docs/master_plan/generated/pr168_vs1/*.manifest.json",
    "docs/master_plan/generated/pr168_vs1/*.report.json",
    "src/qtt/stage1_prediction_markets/pr168_vs1_trading_intelligence/**",
    "tools/pr168_vs1_*.py",
    "tools/*pr168_vs1*.py",
    "tests/pr168_vs1/**",
)

_PR168_RP5D_ALLOWED_EXACT_PATHS = frozenset(
    {
        "tools/build_pr168_rp5d_replay_paper_executability_tiers.py",
        "tools/validate_pr168_rp5d_replay_paper_executability_tiers.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

_PR168_RP5D_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr168_rp5d/*.jsonl",
    "docs/master_plan/generated/pr168_rp5d/*.manifest.json",
    "docs/master_plan/generated/pr168_rp5d/*.report.json",
    "docs/master_plan/generated/pr168_rp5d/*.json",
    "src/qtt/stage1_prediction_markets/pr168_rp5d_executability/**",
    "tools/*pr168_rp5d*.py",
    "tests/pr168_rp5d/**",
)

_PR168_RP5E_ALLOWED_EXACT_PATHS = frozenset(
    {
        "tools/build_pr168_rp5e_stack_gen.py",
        "tools/validate_pr168_rp5e_stack_gen.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/pr168_rp5c_config.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/pr168_rp5d/rp5d_input_consumption.jsonl",
        "docs/master_plan/generated/pr168_rp5d/rp5d_input_inventory.jsonl",
        "docs/master_plan/generated/pr168_rp5d/rp5d_reading_receipts.jsonl",
    }
)

_PR168_RP5E_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr168_rp5e/*.jsonl",
    "docs/master_plan/generated/pr168_rp5e/*.manifest.json",
    "docs/master_plan/generated/pr168_rp5e/*.report.json",
    "docs/master_plan/generated/pr168_rp5e/*.json",
    "src/qtt/stage1_prediction_markets/pr168_rp5e_stack_generator/**",
    "tools/*pr168_rp5e*.py",
    "tests/pr168_rp5e/**",
)

_PR168_RP5D_R1_ALLOWED_EXACT_PATHS = frozenset(
    {
        "tools/build_pr168_rp5d_r1_exec_now_unlock.py",
        "tools/validate_pr168_rp5d_r1_exec_now_unlock.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/pr168_rp5c_config.py",
        "tools/validate_validation_scope_registry.py",
        "src/qtt/stage1_prediction_markets/pr168_rp5d_executability/validator.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
    }
)

_PR168_RP5D_R1_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr168_rp5d_r1/*.jsonl",
    "docs/master_plan/generated/pr168_rp5d_r1/*.manifest.json",
    "docs/master_plan/generated/pr168_rp5d_r1/*.report.json",
    "docs/master_plan/generated/pr168_rp5d_r1/*.json",
    "src/qtt/stage1_prediction_markets/pr168_rp5d_r1_unlock/**",
    "tools/*pr168_rp5d_r1*.py",
    "tests/pr168_rp5d_r1/**",
)

_PR168_RP5F_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tools/build_pr168_rp5f_dynamic_targets.py",
        "tools/validate_pr168_rp5f_dynamic_targets.py",
        "tools/pr168_rp5c_config.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/pr168_rp5c/test_rp5c_input_integrity.py",
    }
)

_PR168_RP5F_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr168_rp5f/*.jsonl",
    "docs/master_plan/generated/pr168_rp5f/*.manifest.json",
    "docs/master_plan/generated/pr168_rp5f/*.report.json",
    "docs/master_plan/generated/pr168_rp5f/*.json",
    "src/qtt/stage1_prediction_markets/pr168_rp5f_dynamic_targets/**",
    "tools/*pr168_rp5f*.py",
    "tests/pr168_rp5f/**",
)

_PR168_RP5G_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "tools/build_pr168_rp5g_trade_plan_sim.py",
        "tools/validate_pr168_rp5g_trade_plan_sim.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR168_RP5G_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr168_rp5g/*.jsonl",
    "docs/master_plan/generated/pr168_rp5g/*.manifest.json",
    "docs/master_plan/generated/pr168_rp5g/*.report.json",
    "docs/master_plan/generated/pr168_rp5g/*.json",
    "docs/master_plan/generated/pr168_rp5g/*.md",
    "src/qtt/stage1_prediction_markets/pr168_rp5g_trade_plan_sim/**",
    "tools/*pr168_rp5g*.py",
    "tests/pr168_rp5g/**",
)

_PR168_RANK4_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/ranking/__init__.py",
        "tools/build_pr168_rank4_advisory_ranking.py",
        "tools/validate_pr168_rank4_advisory_ranking.py",
        "tools/pr168_rp5c_config.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/tools/test_validate_idempotence_runtime_containment.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR168_RANK4_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr168_rank4/*.jsonl",
    "docs/master_plan/generated/pr168_rank4/*.manifest.json",
    "docs/master_plan/generated/pr168_rank4/*.report.json",
    "docs/master_plan/generated/pr168_rank4/*.json",
    "docs/master_plan/generated/pr168_rank4/*.md",
    "src/qtt/ranking/pr168_rank4/**",
    "tools/*pr168_rank4*.py",
    "tests/pr168_rank4/**",
)

_PR168_QOPT1_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/optimization/__init__.py",
        "tools/build_pr168_qopt1_batch_optimization.py",
        "tools/pr168_rp5c_config.py",
        "tools/validate_pr168_qopt1_batch_optimization.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR168_QOPT1_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr168_qopt1/*.jsonl",
    "docs/master_plan/generated/pr168_qopt1/*.manifest.json",
    "docs/master_plan/generated/pr168_qopt1/*.report.json",
    "docs/master_plan/generated/pr168_qopt1/*.json",
    "docs/master_plan/generated/pr168_qopt1/*.md",
    "src/qtt/optimization/pr168_qopt1/**",
    "tools/*pr168_qopt1*.py",
    "tests/pr168_qopt1/**",
)

_PR168_VS2_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/paper/__init__.py",
        "tools/build_pr168_vs2_paper_intent_candidates.py",
        "tools/pr168_rp5c_config.py",
        "tools/validate_pr168_vs2_paper_intent_candidates.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR168_VS2_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr168_vs2/*.jsonl",
    "docs/master_plan/generated/pr168_vs2/*.manifest.json",
    "docs/master_plan/generated/pr168_vs2/*.report.json",
    "docs/master_plan/generated/pr168_vs2/*.json",
    "docs/master_plan/generated/pr168_vs2/*.md",
    "src/qtt/paper/pr168_vs2/**",
    "tools/*pr168_vs2*.py",
    "tests/pr168_vs2/**",
)

_PR168_MEM1_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/memory/__init__.py",
        "tools/build_pr168_mem1_condition_scoped_memory.py",
        "tools/query_pr168_mem1_memory.py",
        "tools/validate_pr168_mem1_condition_scoped_memory.py",
        "tools/run_validation_gates.py",
        "tools/pr168_rp5c_config.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR168_MEM1_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr168_mem1/*.jsonl",
    "docs/master_plan/generated/pr168_mem1/*.manifest.json",
    "docs/master_plan/generated/pr168_mem1/*.report.json",
    "docs/master_plan/generated/pr168_mem1/*.json",
    "docs/master_plan/generated/pr168_mem1/*.md",
    "src/qtt/memory/pr168_mem1/**",
    "tools/*pr168_mem1*.py",
    "tests/pr168_mem1/**",
)

_PR169_DASH1_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/dashboard/__init__.py",
        "src/qtt/dashboard/owner_surface_models.py",
        "src/qtt/dashboard/owner_surface_registry.py",
        "src/qtt/dashboard/owner_surface_resolver.py",
        "src/qtt/dashboard/owner_action_registry.py",
        "src/qtt/dashboard/owner_dashboard_packet_builder.py",
        "src/qtt/dashboard/owner_dashboard_projection_builder.py",
        "src/qtt/dashboard/owner_dashboard_validator.py",
        "tools/build_pr168_rp5b_active_registry_safe_cleanup.py",
        "tools/build_pr169_dash1_owner_dashboard.py",
        "tools/pr168_rp5c_config.py",
        "tools/validate_pr169_dash1_owner_dashboard.py",
        "tools/validate_no_runtime_artifacts.py",
        "tools/pr168_rp5c_config.py",
        "tools/validate_source_fact_binding_connector_semantic_readiness_static.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/fail_closed/test_no_runtime_artifacts_strict.py",
        "tests/pr168_rp5c/test_rp5c_input_integrity.py",
        "tests/source_evidence/test_source_fact_binding_connector_semantic_readiness_static.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR169_DASH1_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr169_dash1/**",
    "src/qtt/dashboard/**",
    "tools/*pr169_dash1*.py",
    "tests/pr169_dash1/**",
    "tests/pr169_dash1_ui1/**",
)

_PR169_READINESS1_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/readiness/__init__.py",
        "src/qtt/readiness/pr169_readiness1_resolvers.py",
        "tools/build_pr169_readiness1.py",
        "tools/validate_pr169_readiness1.py",
        "tools/changed_area_validation_router.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/pr169_readiness1/test_pr169_readiness1.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR169_READINESS1_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr169_readiness1/**",
    "src/qtt/readiness/**",
    "tools/*pr169_readiness1*.py",
    "tests/pr169_readiness1/**",
)

_PR169_PRETRADE1_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/pretrade/__init__.py",
        "src/qtt/pretrade/pr169_pretrade1_resolvers.py",
        "tools/build_pr169_pretrade1.py",
        "tools/validate_pr169_pretrade1.py",
        "tools/changed_area_validation_router.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/pr169_pretrade1/test_pr169_pretrade1.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR169_PRETRADE1_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr169_pretrade1/**",
    "src/qtt/pretrade/**",
    "tools/*pr169_pretrade1*.py",
    "tests/pr169_pretrade1/**",
)

_PR169_SVC1_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/service/__init__.py",
        "src/qtt/service/pr169_svc1_resolvers.py",
        "src/qtt/stage1_prediction_markets/pr168_vs1_trading_intelligence/runner.py",
        "tools/build_pr169_svc1.py",
        "tools/pr168_rp5c_config.py",
        "tools/validate_pr169_svc1.py",
        "tools/changed_area_validation_router.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/pr169_svc1/test_pr169_svc1.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR169_SVC1_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr169_svc1/**",
    "src/qtt/service/**",
    "tools/*pr169_svc1*.py",
    "tests/pr169_svc1/**",
)

_PR169_AGENT_ORCH1_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "src/qtt/agents/__init__.py",
        "src/qtt/agents/pr169_agent_orch1_resolvers.py",
        "tools/build_pr169_agent_orch1.py",
        "tools/validate_pr169_agent_orch1.py",
        "tools/pr168_rp5c_config.py",
        "tools/changed_area_validation_router.py",
        "tools/run_validation_gates.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
        "tools/validate_validation_scope_registry.py",
        "tests/pr169_agent_orch1/__init__.py",
        "tests/pr169_agent_orch1/conftest.py",
        "tests/pr169_agent_orch1/test_registry_projection_integrity.py",
        "tests/pr169_agent_orch1/test_dag_task_receipts.py",
        "tests/pr169_agent_orch1/test_no_authority.py",
        "tests/pr169_agent_orch1/test_qku_formula_mem_routes.py",
        "tests/pr169_agent_orch1/test_no_orphan_raw_scan.py",
        "tests/pr169_agent_orch1/test_resolvers.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_changed_area_validation_router.py",
        "tests/fail_closed/test_run_validation_gates.py",
    }
)

_PR169_AGENT_ORCH1_ALLOWED_PATTERNS = (
    "docs/master_plan/generated/pr169_agent_orch1/**",
    "src/qtt/agents/**",
    "tools/*pr169_agent_orch1*.py",
    "tests/pr169_agent_orch1/**",
)

_PR169_VAL1_ALLOWED_EXACT_PATHS = frozenset(
    {
        ".github/workflows/qtt_validation.yml",
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/pr169_val1/acceptance.report.json",
        "docs/master_plan/generated/pr169_val1/manifest.json",
        "docs/master_plan/generated/pr169_val1/parity.report.json",
        "docs/master_plan/generated/pr169_val1/readability.report.json",
        "docs/master_plan/generated/pr169_val1/shards.report.json",
        "docs/master_plan/generated/pr169_val1/timing.report.json",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/stage1_prediction_markets/qku_computation_control_plane/tranche_f/test_replay_paper_evidence_matrix.py",
        "tests/tools/test_qtt_validation_workflow_matrix.py",
        "tests/tools/test_validation_inventory.py",
        "tests/tools/test_validation_readability_guard.py",
        "tests/tools/test_validation_scope_registry.py",
        "tests/tools/test_validation_shard_partition.py",
        "tests/tools/test_validation_timing_artifacts.py",
        "tools/build_pr169_val1.py",
        "tools/pr168_rp5c_config.py",
        "tools/run_validation_gates.py",
        "tools/validate_idempotence_runtime_containment.py",
        "tools/validate_pr169_val1.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
    }
)

_PR169_VAL1_ALLOWED_PATTERNS: tuple[str, ...] = ()

_PR169_QKU_FORMULA_EXP1_ROLLBACK_ALLOWED_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/generated/PR152_GrandGlobalDebugLogicalConsistencyAuditEntireQTTRepo.report.json",
        "docs/master_plan/generated/pr169_qku_formula_exp1/acceptance.report.json",
        "docs/master_plan/generated/pr169_qku_formula_exp1/bindings.jsonl",
        "docs/master_plan/generated/pr169_qku_formula_exp1/family_j_receipts.jsonl",
        "docs/master_plan/generated/pr169_qku_formula_exp1/integration.jsonl",
        "docs/master_plan/generated/pr169_qku_formula_exp1/manifest.json",
        "docs/master_plan/generated/pr169_qku_formula_exp1/objects.jsonl",
        "docs/master_plan/generated/pr169_qku_formula_exp1/policy.json",
        "docs/master_plan/generated/pr169_qku_formula_exp1/reading.jsonl",
        "docs/master_plan/generated/pr169_qku_formula_exp1/requirements.jsonl",
        "docs/master_plan/generated/pr169_qku_formula_exp1/sources.jsonl",
        "docs/master_plan/generated/pr169_qku_formula_exp1/strategies.jsonl",
        "docs/master_plan/generated/pr169_qku_formula_exp1/tool_manifest.jsonl",
        "docs/master_plan/generated/pr169_qku_formula_exp1/validator_rules.jsonl",
        "src/qtt/stage1_prediction_markets/pr169_qku_formula_exp1/__init__.py",
        "src/qtt/stage1_prediction_markets/pr169_qku_formula_exp1/catalog.py",
        "src/qtt/stage1_prediction_markets/pr169_qku_formula_exp1/family_j.py",
        "src/qtt/stage1_prediction_markets/pr169_qku_formula_exp1/objects.py",
        "src/qtt/stage1_prediction_markets/pr169_qku_formula_exp1/policy.py",
        "src/qtt/stage1_prediction_markets/pr169_qku_formula_exp1/runtime.py",
        "tests/fail_closed/test_run_validation_gates.py",
        "tests/pr168_rp5b/test_deleted_manifest_matches_git_deletions.py",
        "tests/pr168_rp5c/test_rp5c_input_integrity.py",
        "tests/pr169_qku_formula_exp1/__init__.py",
        "tests/pr169_qku_formula_exp1/test_contracts.py",
        "tests/pr169_qku_formula_exp1/test_family_j.py",
        "tests/pr169_qku_formula_exp1/test_runtime.py",
        "tests/tools/test_validation_scope_registry.py",
        "tools/build_pr169_qku_formula_exp1.py",
        "tools/pr168_rp5b_validator.py",
        "tools/pr168_rp5c_config.py",
        "tools/run_validation_gates.py",
        "tools/validate_pr169_qku_formula_exp1.py",
        "tools/validation_inventory.py",
        "tools/validation_scope_registry.py",
    }
)

_PR169_QKU_FORMULA_EXP1_ROLLBACK_ALLOWED_PATTERNS: tuple[str, ...] = ()

_FORBIDDEN_EXACT_PATHS = frozenset(
    {
        "docs/master_plan/QTT_MasterPlan_Current.md",
        "AtomicRows.bundle.sha256",
        "docs/master_plan/generated/AtomicRows.bundle.sha256",
    }
)

_FORBIDDEN_PREFIXES = (
    ".tmp/",
    "src/qtt/live_connectors/",
    "src/qtt/connectors/live/",
    "src/qtt/private_state/",
    "src/qtt/live_order",
    "private-state/",
    "private_state/",
    "cash/",
    "secrets/",
)

_FORBIDDEN_NAME_TOKENS = (
    "live_order",
    "private_state",
    "private-state",
    "cash_account",
    "account_cash",
    "secret",
    "atomicrows.bundle.sha256",
    "qtt_sha",
    "qtt-sha",
    "qtt_freeze",
    "qtt-freeze",
    "qtt_checksum",
    "qtt-checksum",
    "qtt_global_digest",
    "qtt-global-digest",
)

_FORBIDDEN_TOKEN_EXACT_PROOF_REPORT_EXCEPTIONS = frozenset(
    {
        "docs/master_plan/generated/pr169_agent_orch1/no_qtt_sha.report.json",
    }
)


def normalize_changed_path(path: str) -> str:
    """Normalize a changed path into repo-relative POSIX form."""
    normalized = str(path).strip().replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def is_validation_context_branch(branch: str) -> bool:
    return str(branch).strip() in _VALIDATION_CONTEXT_BRANCHES


def _registered_exact_repair_scope_decision(
    branch: str,
    path: str,
) -> dict[str, object] | None:
    from tools.ci_branch_context import (
        EXPLICIT_DOWNSTREAM_REPAIR_BRANCH_CHANGED_PATHS,
        is_repair_branch,
        normalize_branch_context,
    )

    branch_name = normalize_branch_context(str(branch))
    normalized = normalize_changed_path(path)
    if not is_repair_branch(branch_name):
        return None
    exact_scope = EXPLICIT_DOWNSTREAM_REPAIR_BRANCH_CHANGED_PATHS.get(branch_name)
    if exact_scope is None:
        return None
    allowed = normalized in exact_scope
    return {
        "allowed": allowed,
        "branch": branch_name,
        "normalized_path": normalized,
        "pr_id": "REGISTERED-EXACT-REPAIR",
        "matched_rule": (
            f"exact:{normalized}"
            if allowed
            else "registered_exact_repair_scope_denial"
        ),
        "reason": (
            "registered_exact_path"
            if allowed
            else "path_not_registered_for_exact_repair_scope"
        ),
    }


def is_pr_scoped_changed_path_allowed(branch: str, path: str) -> bool:
    return bool(explain_pr_scope_decision(branch, path)["allowed"])


def _pr168_rp_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RP_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RP_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RP",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rank_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RANK_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RANK",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RANK_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RANK",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_data1_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_DATA1_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-DATA1",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_DATA1_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-DATA1",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_data1a_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_DATA1A_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-DATA1A",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_DATA1A_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-DATA1A",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_gfp2r_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_GFP2R_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-GFP2R",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_GFP2R_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-GFP2R",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rp2_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RP2_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP2",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RP2_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RP2",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_map3_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_MAP3_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-MAP3",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_MAP3_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-MAP3",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rp3_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RP3_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP3",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RP3_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RP3",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rank3_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RANK3_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RANK3",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RANK3_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RANK3",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rp5a_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RP5A_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5A",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RP5A_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RP5A",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rp5b_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RP5B_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5B",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RP5B_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RP5B",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rp5c_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RP5C_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5C",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RP5C_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RP5C",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_vs1_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_VS1_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-VS1",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_VS1_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-VS1",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rp5d_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RP5D_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5D",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RP5D_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RP5D",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rp5e_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RP5E_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5E",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RP5E_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RP5E",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rp5d_r1_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RP5D_R1_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5D-R1",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RP5D_R1_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RP5D-R1",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rp5f_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RP5F_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5F",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RP5F_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RP5F",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rp5g_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RP5G_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5G",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RP5G_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RP5G",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_rank4_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_RANK4_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RANK4",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_RANK4_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-RANK4",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_qopt1_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_QOPT1_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-QOPT1",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_QOPT1_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-QOPT1",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_vs2_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_VS2_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-VS2",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_VS2_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-VS2",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr168_mem1_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR168_MEM1_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-MEM1",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_MEM1_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-MEM1",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr169_readiness1_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR169_READINESS1_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-READINESS1",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR169_READINESS1_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR169-READINESS1",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr169_pretrade1_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR169_PRETRADE1_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-PRETRADE1",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR169_PRETRADE1_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR169-PRETRADE1",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr169_svc1_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR169_SVC1_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-SVC1",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR169_SVC1_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR169-SVC1",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr169_agent_orch1_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR169_AGENT_ORCH1_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-AGENT-ORCH1",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR169_AGENT_ORCH1_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR169-AGENT-ORCH1",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr169_val1_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR169_VAL1_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-VAL1",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR169_VAL1_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR169-VAL1",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr169_qku_formula_exp1_rollback_scope_decision(
    branch_name: str,
    normalized: str,
) -> dict[str, object] | None:
    if normalized in _PR169_QKU_FORMULA_EXP1_ROLLBACK_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-QKU-FORMULA-EXP1-ROLLBACK",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR169_QKU_FORMULA_EXP1_ROLLBACK_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR169-QKU-FORMULA-EXP1-ROLLBACK",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def _pr169_dash1_scope_decision(branch_name: str, normalized: str) -> dict[str, object] | None:
    if normalized in _PR169_DASH1_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-DASH1",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR169_DASH1_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR169-DASH1",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return None


def explain_pr_scope_decision(branch: str, path: str) -> dict[str, object]:
    repair_decision = _registered_exact_repair_scope_decision(branch, path)
    if repair_decision is not None:
        return repair_decision

    normalized = normalize_changed_path(path)
    branch_name = str(branch).strip()
    if normalize_branch_context(str(branch)) == F14_PRIVATE_EVIDENCE_JOIN_BRANCH:
        allowed = normalized in F14_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": F14_PRIVATE_EVIDENCE_JOIN_BRANCH,
            "normalized_path": normalized,
            "pr_id": "F14",
            "matched_rule": (
                f"exact:{normalized}" if allowed else "no_f14_exact_scope_rule"
            ),
            "reason": (
                "registered_exact_path" if allowed else "path_not_registered_for_pr_scope"
            ),
        }
    if normalize_branch_context(str(branch)) == F13_PRIVATE_CLOCK_STORAGE_REPLAY_BRANCH:
        allowed = normalized in F13_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": F13_PRIVATE_CLOCK_STORAGE_REPLAY_BRANCH,
            "normalized_path": normalized,
            "pr_id": "F13",
            "matched_rule": (
                f"exact:{normalized}" if allowed else "no_f13_exact_scope_rule"
            ),
            "reason": (
                "registered_exact_path" if allowed else "path_not_registered_for_pr_scope"
            ),
        }
    if (
        branch_name == S1_PIT_DATA_PHASE_A_01_IMPLEMENTATION_BRANCH
        and normalized in S1_PIT_DATA_PHASE_A_01_ALLOWED_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-PIT-DATA-PHASE-A-01",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    if branch_name == S1_PLUGIN_PACKAGE_CURRENTIZATION_BRANCH:
        allowed = (
            normalized
            in S1_PLUGIN_PACKAGE_CURRENTIZATION_ALLOWED_EXACT_PATHS
        )
        return {
            "allowed": allowed,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-PLUGIN-PACKAGE-CURRENTIZATION-01",
            "matched_rule": (
                f"exact:{normalized}"
                if allowed
                else "no_s1_plugin_package_exact_scope_rule"
            ),
            "reason": (
                "registered_exact_path"
                if allowed
                else "path_not_registered_for_pr_scope"
            ),
        }
    if (
        branch_name == S1_LAUNCH_GRAPH_IMPLEMENTATION_BRANCH
        and normalized in S1_LAUNCH_GRAPH_ALLOWED_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-LAUNCH-GRAPH-MATERIALIZATION-01",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    from tools.ci_branch_context import ENGVR_CHANGED_PATHS, ENGVR_IMPLEMENTATION_BRANCH

    if branch_name == ENGVR_IMPLEMENTATION_BRANCH:
        allowed = normalized in ENGVR_CHANGED_PATHS
        return {
            "allowed": allowed,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ENG-VALIDATION-RELIABILITY-01",
            "matched_rule": (
                f"exact:{normalized}"
                if allowed
                else "no_engvr_scope_rule"
            ),
            "reason": (
                "registered_exact_path"
                if allowed
                else "path_not_registered_for_pr_scope"
            ),
        }
    if branch_name == ST12H_BRANCH:
        if normalized in ST12H_ALLOWED_EXACT_PATHS:
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "ST12-TRANCHE-H",
                "matched_rule": f"exact:{normalized}",
                "reason": "registered_exact_path",
            }
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-H",
            "matched_rule": "no_st12h_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }
    if branch_name == ST12G_BRANCH and normalized in ST12G_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-G",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    if branch_name == ST12F_BRANCH and normalized in ST12F_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-F",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    if branch_name == ST12D_BRANCH and normalized in ST12D_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-D",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    if branch_name == ST12E_BRANCH and normalized in ST12E_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-E",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    if branch_name == ST12C_BRANCH and normalized in ST12C_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-C",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    if branch_name == ST12B_BRANCH and normalized in ST12B_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-B",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    if branch_name == ST12A_BRANCH and normalized in ST12A_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-A",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    if (
        branch_name == ST12A_BRANCH
        and normalized in ST12A_SHARED_CURRENTIZATION_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-A",
            "matched_rule": f"shared_currentization_exact:{normalized}",
            "reason": "registered_shared_currentization_exact_path",
        }
    if (
        is_validation_context_branch(branch_name)
        and normalized in ST12A_ALLOWED_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-A",
            "matched_rule": f"validation_context_exact:{normalized}",
            "reason": "registered_validation_context_exact_path",
        }
    if (
        is_validation_context_branch(branch_name)
        and normalized in ST12A_SHARED_CURRENTIZATION_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-A",
            "matched_rule": f"validation_context_shared_currentization_exact:{normalized}",
            "reason": "registered_validation_context_shared_currentization_exact_path",
        }
    if (
        is_validation_context_branch(branch_name)
        and normalized.endswith(".copy")
        and normalized.removesuffix(".copy")
        in ST12A_SHARED_CURRENTIZATION_EXACT_PATHS
    ):
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-A",
            "matched_rule": "no_shared_currentization_exact_near_name",
            "reason": "path_not_registered_for_pr_scope",
        }
    if (
        is_validation_context_branch(branch_name)
        and normalized in ST12B_VALIDATION_CONTEXT_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-B",
            "matched_rule": f"validation_context_exact:{normalized}",
            "reason": "registered_validation_context_exact_path",
        }
    if (
        is_validation_context_branch(branch_name)
        and normalized in ST12C_PREDECESSOR_CURRENTIZATION_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-C",
            "matched_rule": (
                f"validation_context_predecessor_currentization_exact:{normalized}"
            ),
            "reason": (
                "registered_validation_context_"
                "predecessor_currentization_exact_path"
            ),
        }
    if (
        is_validation_context_branch(branch_name)
        and normalized in ST12C_VALIDATION_CONTEXT_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-C",
            "matched_rule": f"validation_context_exact:{normalized}",
            "reason": "registered_validation_context_exact_path",
        }
    if (
        is_validation_context_branch(branch_name)
        and normalized in ST12E_VALIDATION_CONTEXT_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-E",
            "matched_rule": f"validation_context_exact:{normalized}",
            "reason": "registered_validation_context_exact_path",
        }
    if (
        is_validation_context_branch(branch_name)
        and normalized in ST12D_VALIDATION_CONTEXT_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-D",
            "matched_rule": f"validation_context_exact:{normalized}",
            "reason": "registered_validation_context_exact_path",
        }
    if (
        is_validation_context_branch(branch_name)
        and normalized in ST12F_ALLOWED_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-F",
            "matched_rule": f"validation_context_exact:{normalized}",
            "reason": "registered_validation_context_exact_path",
        }
    if (
        is_validation_context_branch(branch_name)
        and normalized in _ST12H_VALIDATION_CONTEXT_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-H",
            "matched_rule": f"validation_context_exact:{normalized}",
            "reason": "registered_validation_context_exact_path",
        }
    if (
        is_validation_context_branch(branch_name)
        and normalized in S1_PIT_DATA_PHASE_A_01_ALLOWED_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-PIT-DATA-PHASE-A-01",
            "matched_rule": f"validation_context_exact:{normalized}",
            "reason": "registered_validation_context_exact_path",
        }
    if (
        is_validation_context_branch(branch_name)
        and normalized in S1_LAUNCH_GRAPH_ALLOWED_EXACT_PATHS
    ):
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-LAUNCH-GRAPH-MATERIALIZATION-01",
            "matched_rule": f"validation_context_exact:{normalized}",
            "reason": "registered_validation_context_exact_path",
        }
    forbidden_reason = _forbidden_reason(normalized)
    if forbidden_reason:
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": None,
            "matched_rule": forbidden_reason,
            "reason": "forbidden_path",
        }
    if normalize_branch_context(branch_name) == G1_TREASURY_NO_LLM_QUALIFICATION_BRANCH:
        allowed = path in G1_TREASURY_NO_LLM_QUALIFICATION_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": G1_TREASURY_NO_LLM_QUALIFICATION_BRANCH,
            "normalized_path": normalized,
            "pr_id": "PR321",
            "matched_rule": f"exact:{path}" if allowed else "no_g1_treasury_exact_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    receiver_branch = normalize_branch_context(branch_name)
    if receiver_branch in _L09_PAIRED_SCOPES:
        scope_id, paths = _L09_PAIRED_SCOPES[receiver_branch]
        registered = path in paths
        allowed = registered and is_owner_authorized_validation_branch(receiver_branch)
        return {
            "allowed": allowed,
            "branch": receiver_branch,
            "normalized_path": normalized,
            "pr_id": scope_id,
            "matched_rule": f"exact:{path}" if allowed else (
                "no_admitted_l09_synthetic_scope_rule" if scope_id.startswith("L09-SYNTHETIC-")
                else f"no_admitted_{scope_id.removesuffix('-GOVERNANCE').lower().replace('-', '_')}_scope_rule"
            ),
            "reason": ("registered_exact_path" if allowed else "checkout_outside_approved_change" if registered
                       else "path_not_registered_for_pr_scope"),
        }
    if receiver_branch in {L09_TREASURY_RECEIVER_BRANCH, L09_TREASURY_RECEIVER_GOVERNANCE_BRANCH}:
        paths = (L09_TREASURY_RECEIVER_POSTIMAGES if receiver_branch == L09_TREASURY_RECEIVER_BRANCH
                 else L09_TREASURY_RECEIVER_GOVERNANCE_PATHS)
        allowed = path in paths
        return {
            "allowed": allowed,
            "branch": receiver_branch,
            "normalized_path": normalized,
            "pr_id": "L09-TREASURY-RECEIVER" if receiver_branch == L09_TREASURY_RECEIVER_BRANCH
                     else "L09-TREASURY-RECEIVER-GOVERNANCE",
            "matched_rule": f"exact:{path}" if allowed else "no_l09_receiver_exact_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if normalize_branch_context(branch_name) == S1_LP08_BOUNDED_RESEARCH_BRANCH:
        allowed = normalized in S1_LP08_BOUNDED_RESEARCH_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": S1_LP08_BOUNDED_RESEARCH_BRANCH,
            "normalized_path": normalized,
            "pr_id": "S1-LP08-BOUNDED-RESEARCH",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_lp08_exact_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if normalize_branch_context(branch_name) == S1_LP07_GROUNDED_LLM_BRANCH:
        allowed = normalized in S1_LP07_GROUNDED_LLM_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": S1_LP07_GROUNDED_LLM_BRANCH,
            "normalized_path": normalized,
            "pr_id": "S1-LP07-GROUNDED-LLM",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_lp07_exact_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if normalize_branch_context(branch_name) == S1_LP06_PORTFOLIO_ECONOMICS_BRANCH:
        allowed = normalized in S1_LP06_PORTFOLIO_ECONOMICS_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": S1_LP06_PORTFOLIO_ECONOMICS_BRANCH,
            "normalized_path": normalized,
            "pr_id": "S1-PORTFOLIO-ECONOMICS-PHASE-A-01",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_lp06_exact_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if normalize_branch_context(branch_name) == S1_LP05_EXECUTION_SCIENCE_BRANCH:
        allowed = normalized in S1_LP05_EXECUTION_SCIENCE_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": S1_LP05_EXECUTION_SCIENCE_BRANCH,
            "normalized_path": normalized,
            "pr_id": "S1-EXECUTION-SCIENCE-PHASE-A-01",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_lp05_exact_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if normalize_branch_context(branch_name) == S1_LP04_PROBABILITY_MODEL_BRANCH:
        allowed = normalized in S1_LP04_PROBABILITY_MODEL_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": S1_LP04_PROBABILITY_MODEL_BRANCH,
            "normalized_path": normalized,
            "pr_id": "S1_LP04_PROBABILITY_MODEL_LIFECYCLE",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_lp04_exact_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if normalize_branch_context(branch_name) == S1_LP03_EVIDENCE_PLATFORM_RESTART_BRANCH:
        allowed = normalized in S1_LP03_EVIDENCE_PLATFORM_RESTART_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": S1_LP03_EVIDENCE_PLATFORM_RESTART_BRANCH,
            "normalized_path": normalized,
            "pr_id": "S1_LP03_EVIDENCE_PLATFORM",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_lp03_exact_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if normalize_branch_context(str(branch)) == S1_LP02_SELECTED_DATA_INTEGRATION_BRANCH:
        allowed = normalized in S1_LP02_SELECTED_DATA_INTEGRATION_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed, "branch": S1_LP02_SELECTED_DATA_INTEGRATION_BRANCH,
            "normalized_path": normalized, "pr_id": "S1_LP02_SELECTED_DATA_INTEGRATION",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_lp02_exact_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if normalize_branch_context(str(branch)) == S1_KALSHI_SCHEDULED_FEE_SCENARIO_BRANCH:
        allowed = normalized in S1_KALSHI_SCHEDULED_FEE_SCENARIO_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed, "branch": S1_KALSHI_SCHEDULED_FEE_SCENARIO_BRANCH,
            "normalized_path": normalized,
            "pr_id": "S1-VENUE-SEMANTICS-PHASE-A-01",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_kalshi_scheduled_fee_scenario_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if branch_name == S1_KALSHI_SOURCE_USE_ADMISSION_BRANCH:
        allowed = normalized in S1_KALSHI_SOURCE_USE_ADMISSION_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed, "branch": branch_name, "normalized_path": normalized,
            "pr_id": "S1-VENUE-SEMANTICS-PHASE-A-01",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_kalshi_source_use_admission_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if branch_name == S1_SOURCE_USE_CUSTODY_BRANCH:
        allowed = normalized in S1_SOURCE_USE_CUSTODY_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-VENUE-SEMANTICS-PHASE-A-01",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_source_use_custody_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if branch_name == S1_KALSHI_SCENARIO_BOOTSTRAP_BRANCH:
        allowed = normalized in S1_KALSHI_SCENARIO_BOOTSTRAP_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-VENUE-SEMANTICS-PHASE-A-01",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_kalshi_scenario_bootstrap_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if branch_name == S1_KALSHI_OBSERVED_FEE_COHORT_BRANCH:
        allowed = normalized in S1_KALSHI_OBSERVED_FEE_COHORT_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-VENUE-SEMANTICS-PHASE-A-01",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_kalshi_observed_fee_cohort_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if branch_name == S1_KALSHI_MARKET_SERIES_LINK_BRANCH:
        allowed = normalized in S1_KALSHI_MARKET_SERIES_LINK_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-VENUE-SEMANTICS-PHASE-A-01",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_kalshi_market_series_link_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if branch_name == S1_KALSHI_SERIES_FEE_CANDIDATES_BRANCH:
        allowed = normalized in S1_KALSHI_SERIES_FEE_CANDIDATES_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-VENUE-SEMANTICS-PHASE-A-01",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_kalshi_series_fee_candidates_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if branch_name == S1_KALSHI_QUADRATIC_TAKER_INPUTS_BRANCH:
        allowed = normalized in S1_KALSHI_QUADRATIC_TAKER_INPUTS_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-VENUE-SEMANTICS-PHASE-A-01",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_kalshi_quadratic_taker_inputs_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if branch_name == S1_KALSHI_FEE_ROUNDING_CASHFLOW_BRANCH:
        allowed = normalized in S1_KALSHI_FEE_ROUNDING_CASHFLOW_ALLOWED_EXACT_PATHS
        return {
            "allowed": allowed,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-VENUE-SEMANTICS-PHASE-A-01",
            "matched_rule": f"exact:{normalized}" if allowed else "no_s1_kalshi_fee_rounding_cashflows_scope_rule",
            "reason": "registered_exact_path" if allowed else "path_not_registered_for_pr_scope",
        }
    if branch_name == S1_LAUNCH_GRAPH_IMPLEMENTATION_BRANCH:
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-LAUNCH-GRAPH-MATERIALIZATION-01",
            "matched_rule": "no_s1_launch_graph_exact_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }
    if branch_name == S1_PIT_DATA_PHASE_A_01_IMPLEMENTATION_BRANCH:
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "S1-PIT-DATA-PHASE-A-01",
            "matched_rule": "no_s1_pit_data_phase_a_01_exact_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }
    if branch_name == ST12A_BRANCH:
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-A",
            "matched_rule": "no_st12a_exact_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }
    if branch_name == ST12B_BRANCH:
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-B",
            "matched_rule": "no_st12b_exact_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }
    if branch_name == ST12C_BRANCH:
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-C",
            "matched_rule": "no_st12c_exact_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }
    if branch_name == ST12E_BRANCH:
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-E",
            "matched_rule": "no_st12e_exact_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }
    if branch_name == ST12F_BRANCH:
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-F",
            "matched_rule": "no_st12f_exact_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }
    if branch_name == ST12G_BRANCH:
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-G",
            "matched_rule": "no_st12g_exact_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }
    if branch_name == ST12D_BRANCH:
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "ST12-TRANCHE-D",
            "matched_rule": "no_st12d_exact_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }
    if branch_name not in _PR168_BRANCHES:
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": None,
            "matched_rule": "branch_not_registered_for_pr_scope",
            "reason": "branch_not_registered",
        }
    if branch_name == PR168_RP_BRANCH:
        rp_decision = _pr168_rp_scope_decision(branch_name, normalized)
        if rp_decision:
            return rp_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP",
            "matched_rule": "no_pr168_rp_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_RANK_BRANCH:
        rank_decision = _pr168_rank_scope_decision(branch_name, normalized)
        if rank_decision:
            return rank_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RANK",
            "matched_rule": "no_pr168_rank_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_DATA1_BRANCH:
        data1_decision = _pr168_data1_scope_decision(branch_name, normalized)
        if data1_decision:
            return data1_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-DATA1",
            "matched_rule": "no_pr168_data1_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_DATA1A_BRANCH:
        data1a_decision = _pr168_data1a_scope_decision(branch_name, normalized)
        if data1a_decision:
            return data1a_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-DATA1A",
            "matched_rule": "no_pr168_data1a_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_GFP2R_BRANCH:
        gfp2r_decision = _pr168_gfp2r_scope_decision(branch_name, normalized)
        if gfp2r_decision:
            return gfp2r_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-GFP2R",
            "matched_rule": "no_pr168_gfp2r_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_RP2_BRANCH:
        rp2_decision = _pr168_rp2_scope_decision(branch_name, normalized)
        if rp2_decision:
            return rp2_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP2",
            "matched_rule": "no_pr168_rp2_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_MAP3_BRANCH:
        map3_decision = _pr168_map3_scope_decision(branch_name, normalized)
        if map3_decision:
            return map3_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-MAP3",
            "matched_rule": "no_pr168_map3_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_RP3_BRANCH:
        rp3_decision = _pr168_rp3_scope_decision(branch_name, normalized)
        if rp3_decision:
            return rp3_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP3",
            "matched_rule": "no_pr168_rp3_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_RANK3_BRANCH:
        rank3_decision = _pr168_rank3_scope_decision(branch_name, normalized)
        if rank3_decision:
            return rank3_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RANK3",
            "matched_rule": "no_pr168_rank3_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_RP5A_BRANCH:
        rp5a_decision = _pr168_rp5a_scope_decision(branch_name, normalized)
        if rp5a_decision:
            return rp5a_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5A",
            "matched_rule": "no_pr168_rp5a_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_RP5B_BRANCH:
        rp5b_decision = _pr168_rp5b_scope_decision(branch_name, normalized)
        if rp5b_decision:
            return rp5b_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5B",
            "matched_rule": "no_pr168_rp5b_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name in {PR168_RP5C_BRANCH, PR168_RP5C_POST_MERGE_REPAIR_BRANCH}:
        rp5c_decision = _pr168_rp5c_scope_decision(branch_name, normalized)
        if rp5c_decision:
            return rp5c_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5C",
            "matched_rule": "no_pr168_rp5c_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_VS1_BRANCH:
        vs1_decision = _pr168_vs1_scope_decision(branch_name, normalized)
        if vs1_decision:
            return vs1_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-VS1",
            "matched_rule": "no_pr168_vs1_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_RP5D_BRANCH:
        rp5d_decision = _pr168_rp5d_scope_decision(branch_name, normalized)
        if rp5d_decision:
            return rp5d_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5D",
            "matched_rule": "no_pr168_rp5d_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_RP5E_BRANCH:
        rp5e_decision = _pr168_rp5e_scope_decision(branch_name, normalized)
        if rp5e_decision:
            return rp5e_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5E",
            "matched_rule": "no_pr168_rp5e_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_RP5D_R1_BRANCH:
        rp5d_r1_decision = _pr168_rp5d_r1_scope_decision(branch_name, normalized)
        if rp5d_r1_decision:
            return rp5d_r1_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5D-R1",
            "matched_rule": "no_pr168_rp5d_r1_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_RP5F_BRANCH:
        rp5f_decision = _pr168_rp5f_scope_decision(branch_name, normalized)
        if rp5f_decision:
            return rp5f_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5F",
            "matched_rule": "no_pr168_rp5f_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_RP5G_BRANCH:
        rp5g_decision = _pr168_rp5g_scope_decision(branch_name, normalized)
        if rp5g_decision:
            return rp5g_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RP5G",
            "matched_rule": "no_pr168_rp5g_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_RANK4_BRANCH:
        rank4_decision = _pr168_rank4_scope_decision(branch_name, normalized)
        if rank4_decision:
            return rank4_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-RANK4",
            "matched_rule": "no_pr168_rank4_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_QOPT1_BRANCH:
        qopt1_decision = _pr168_qopt1_scope_decision(branch_name, normalized)
        if qopt1_decision:
            return qopt1_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-QOPT1",
            "matched_rule": "no_pr168_qopt1_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_VS2_BRANCH:
        vs2_decision = _pr168_vs2_scope_decision(branch_name, normalized)
        if vs2_decision:
            return vs2_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-VS2",
            "matched_rule": "no_pr168_vs2_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR168_MEM1_BRANCH:
        mem1_decision = _pr168_mem1_scope_decision(branch_name, normalized)
        if mem1_decision:
            return mem1_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-MEM1",
            "matched_rule": "no_pr168_mem1_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR169_READINESS1_BRANCH:
        readiness1_decision = _pr169_readiness1_scope_decision(branch_name, normalized)
        if readiness1_decision:
            return readiness1_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-READINESS1",
            "matched_rule": "no_pr169_readiness1_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR169_PRETRADE1_BRANCH:
        pretrade1_decision = _pr169_pretrade1_scope_decision(branch_name, normalized)
        if pretrade1_decision:
            return pretrade1_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-PRETRADE1",
            "matched_rule": "no_pr169_pretrade1_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR169_SVC1_BRANCH:
        svc1_decision = _pr169_svc1_scope_decision(branch_name, normalized)
        if svc1_decision:
            return svc1_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-SVC1",
            "matched_rule": "no_pr169_svc1_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR169_AGENT_ORCH1_BRANCH:
        agent_orch1_decision = _pr169_agent_orch1_scope_decision(branch_name, normalized)
        if agent_orch1_decision:
            return agent_orch1_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-AGENT-ORCH1",
            "matched_rule": "no_pr169_agent_orch1_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR169_VAL1_BRANCH:
        val1_decision = _pr169_val1_scope_decision(branch_name, normalized)
        if val1_decision:
            return val1_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-VAL1",
            "matched_rule": "no_pr169_val1_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == PR169_QKU_FORMULA_EXP1_ROLLBACK_BRANCH:
        rollback_decision = _pr169_qku_formula_exp1_rollback_scope_decision(
            branch_name,
            normalized,
        )
        if rollback_decision:
            return rollback_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-QKU-FORMULA-EXP1-ROLLBACK",
            "matched_rule": "no_pr169_qku_formula_exp1_rollback_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name in {
        PR169_DASH1_BRANCH,
        PR169_DASH1_UI1_BRANCH,
        PR169_DASH1_UI1_R1_BRANCH,
        PR169_DASH1_UI1_R2_BRANCH,
        PR169_DASH1_UI1_R2_R1_BRANCH,
        PR169_DASH1_UI1_R2_R2_BRANCH,
        PR169_DASH1_UI1_R2_R3_BRANCH,
        PR169_DASH1_UI1_R2_R4_BRANCH,
        PR169_DASH1_UI1_R2_R5_BRANCH,
        PR169_DASH1_UI1_R2_R6_BRANCH,
    }:
        dash1_decision = _pr169_dash1_scope_decision(branch_name, normalized)
        if dash1_decision:
            return dash1_decision
        return {
            "allowed": False,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR169-DASH1",
            "matched_rule": "no_pr169_dash1_scope_rule",
            "reason": "path_not_registered_for_pr_scope",
        }

    if branch_name == VALIDATION_FIXTURE_BRANCH:
        from tools.ci_branch_context import (
            EXPLICIT_DOWNSTREAM_REPAIR_BRANCH_CHANGED_PATHS,
        )

        for registered_repair_branch in sorted(
            EXPLICIT_DOWNSTREAM_REPAIR_BRANCH_CHANGED_PATHS
        ):
            registered_repair_decision = _registered_exact_repair_scope_decision(
                registered_repair_branch,
                normalized,
            )
            if (
                registered_repair_decision is not None
                and registered_repair_decision["allowed"] is True
            ):
                return {
                    **registered_repair_decision,
                    "branch": branch_name,
                    "matched_rule": (
                        "validation_context_registered_exact_repair:"
                        f"{registered_repair_branch}:{normalized}"
                    ),
                    "reason": "registered_validation_context_exact_repair_path",
                }
        rp_decision = _pr168_rp_scope_decision(branch_name, normalized)
        if rp_decision:
            return rp_decision
        rank_decision = _pr168_rank_scope_decision(branch_name, normalized)
        if rank_decision:
            return rank_decision
        data1_decision = _pr168_data1_scope_decision(branch_name, normalized)
        if data1_decision:
            return data1_decision
        data1a_decision = _pr168_data1a_scope_decision(branch_name, normalized)
        if data1a_decision:
            return data1a_decision
        gfp2r_decision = _pr168_gfp2r_scope_decision(branch_name, normalized)
        if gfp2r_decision:
            return gfp2r_decision
        rp2_decision = _pr168_rp2_scope_decision(branch_name, normalized)
        if rp2_decision:
            return rp2_decision
        map3_decision = _pr168_map3_scope_decision(branch_name, normalized)
        if map3_decision:
            return map3_decision
        rp3_decision = _pr168_rp3_scope_decision(branch_name, normalized)
        if rp3_decision:
            return rp3_decision
        rank3_decision = _pr168_rank3_scope_decision(branch_name, normalized)
        if rank3_decision:
            return rank3_decision
        rank4_decision = _pr168_rank4_scope_decision(branch_name, normalized)
        if rank4_decision:
            return rank4_decision
        rp5a_decision = _pr168_rp5a_scope_decision(branch_name, normalized)
        if rp5a_decision:
            return rp5a_decision
        rp5b_decision = _pr168_rp5b_scope_decision(branch_name, normalized)
        if rp5b_decision:
            return rp5b_decision
        rp5c_decision = _pr168_rp5c_scope_decision(branch_name, normalized)
        if rp5c_decision:
            return rp5c_decision
        vs1_decision = _pr168_vs1_scope_decision(branch_name, normalized)
        if vs1_decision:
            return vs1_decision
        rp5d_decision = _pr168_rp5d_scope_decision(branch_name, normalized)
        if rp5d_decision:
            return rp5d_decision
        rp5e_decision = _pr168_rp5e_scope_decision(branch_name, normalized)
        if rp5e_decision:
            return rp5e_decision
        rp5d_r1_decision = _pr168_rp5d_r1_scope_decision(branch_name, normalized)
        if rp5d_r1_decision:
            return rp5d_r1_decision
        rp5f_decision = _pr168_rp5f_scope_decision(branch_name, normalized)
        if rp5f_decision:
            return rp5f_decision
        rp5g_decision = _pr168_rp5g_scope_decision(branch_name, normalized)
        if rp5g_decision:
            return rp5g_decision
        qopt1_decision = _pr168_qopt1_scope_decision(branch_name, normalized)
        if qopt1_decision:
            return qopt1_decision
        vs2_decision = _pr168_vs2_scope_decision(branch_name, normalized)
        if vs2_decision:
            return vs2_decision
        mem1_decision = _pr168_mem1_scope_decision(branch_name, normalized)
        if mem1_decision:
            return mem1_decision
        readiness1_decision = _pr169_readiness1_scope_decision(branch_name, normalized)
        if readiness1_decision:
            return readiness1_decision
        pretrade1_decision = _pr169_pretrade1_scope_decision(branch_name, normalized)
        if pretrade1_decision:
            return pretrade1_decision
        svc1_decision = _pr169_svc1_scope_decision(branch_name, normalized)
        if svc1_decision:
            return svc1_decision
        agent_orch1_decision = _pr169_agent_orch1_scope_decision(branch_name, normalized)
        if agent_orch1_decision:
            return agent_orch1_decision
        dash1_decision = _pr169_dash1_scope_decision(branch_name, normalized)
        if dash1_decision:
            return dash1_decision

    if normalized in _PR168_ALLOWED_EXACT_PATHS:
        return {
            "allowed": True,
            "branch": branch_name,
            "normalized_path": normalized,
            "pr_id": "PR168-GFP",
            "matched_rule": f"exact:{normalized}",
            "reason": "registered_exact_path",
        }
    for pattern in _PR168_ALLOWED_PATTERNS:
        if fnmatchcase(normalized, pattern):
            return {
                "allowed": True,
                "branch": branch_name,
                "normalized_path": normalized,
                "pr_id": "PR168-GFP",
                "matched_rule": f"pattern:{pattern}",
                "reason": "registered_pattern",
            }
    return {
        "allowed": False,
        "branch": branch_name,
        "normalized_path": normalized,
        "pr_id": "PR168-GFP",
        "matched_rule": "no_pr168_scope_rule",
        "reason": "path_not_registered_for_pr_scope",
    }


def _forbidden_reason(normalized: str) -> str | None:
    if normalized in ST12G_FORBIDDEN_EXACT_PATHS:
        return "st12g_forbidden_exact_path"
    lowered = normalized.lower()
    if lowered in _FORBIDDEN_TOKEN_EXACT_PROOF_REPORT_EXCEPTIONS:
        return None
    if lowered.startswith("docs/master_plan/generated/pr168_vs2/no_private_state.") or lowered in {
        "docs/master_plan/generated/pr168_vs2/no_private_state.jsonl",
        "docs/master_plan/generated/pr168_vs2/no_private_state.manifest.json",
    }:
        return None
    if normalized in _FORBIDDEN_EXACT_PATHS:
        return f"forbidden_exact:{normalized}"
    if lowered.endswith("/atomicrows.bundle.sha256") or lowered == "atomicrows.bundle.sha256":
        return "forbidden_atomicrows_bundle_sha"
    for prefix in _FORBIDDEN_PREFIXES:
        if lowered.startswith(prefix):
            return f"forbidden_prefix:{prefix}"
    for token in _FORBIDDEN_NAME_TOKENS:
        if token in lowered:
            if (
                token == "live_order"
                and lowered.startswith("tests/")
                and "/test_no_live_order" in lowered
            ):
                continue
            if (
                token in {"qtt_sha", "qtt-sha"}
                and lowered.startswith("tests/pr169_dash1/")
                and "/test_dash1_no_qtt_sha" in lowered
            ):
                continue
            return f"forbidden_token:{token}"
    return None
