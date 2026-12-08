"""Permanent reproducible test inventory and grand regression runner for Skyra Coding Agent.

Discovers and executes all test suites, reporting exact per-module counts and exit codes.
"""
import os
import sys
import time
import unittest

REPOS = [
    r"c:\Users\hp\OneDrive\Documents\My Docs\Personal Projects\Skyra-Tech\skyra-tech-Jarvis\apps\skyra-coding-agent\tests",
    r"c:\Users\hp\OneDrive\Documents\My Docs\Personal Projects\Skyra-Tech\skyra-tech-Jarvis\apps\skyra-coding-agent\services\coding\src",
    r"c:\Users\hp\OneDrive\Documents\My Docs\Personal Projects\Skyra-Tech\skyra-tech-Jarvis\apps\skyra-coding-agent\packages\file-skills\src",
    r"c:\Users\hp\OneDrive\Documents\My Docs\Personal Projects\Skyra-Tech\skyra-tech-Jarvis\apps\skyra-jarvis\services\core\src",
    r"c:\Users\hp\OneDrive\Documents\My Docs\Personal Projects\Skyra-Tech\skyra-tech-Jarvis\apps\skyra-jarvis\packages\agent-runtime\src",
    r"c:\Users\hp\OneDrive\Documents\My Docs\Personal Projects\Skyra-Tech\skyra-tech-Jarvis\apps\skyra-jarvis\packages\jarvis-core\src",
    r"c:\Users\hp\OneDrive\Documents\My Docs\Personal Projects\Skyra-Tech\skyra-tech-Jarvis\apps\skyra-jarvis\workers\coding\src",
    r"c:\Users\hp\OneDrive\Documents\My Docs\Personal Projects\Skyra-Tech\skyra-tech-Jarvis\apps\skyra-log-hub\services\hub\src",
    r"c:\Users\hp\OneDrive\Documents\My Docs\Personal Projects\Skyra-Tech\skyra-tech-Jarvis\apps\skyra-log-hub\packages\sdk-py\src",
]
for p in REPOS:
    if p not in sys.path:
        sys.path.insert(0, p)

REGRESSION_SUITE_MODULES = [
    # Store & Persistence Foundations (15 suites)
    "test_coding_store",
    "test_coding_task_store",
    "test_coding_task_store_integration",
    "test_coding_approval_store",
    "test_coding_approval_store_integration",
    "test_proposal_review_store",
    "test_proposal_review_store_integration",
    "test_code_proposal_store",
    "test_model_turn_store",
    "test_attachment_metadata_store",
    "test_attachment_store_integration",
    "test_conversation_store",
    "test_project_chat_store",
    "test_chat_dispatch_store",
    "test_sqlite_concurrency",

    # Goal & Supervision Lifecycle (15 suites)
    "test_goal_run_store",
    "test_goal_supervisor_store_integration",
    "test_goal_lifecycle_store_integration",
    "test_goal_plan_store_integration",
    "test_goal_runs_store_integration",
    "test_goal_outcome_store_integration",
    "test_goal_runs",
    "test_goal_plan",
    "test_goal_outcome",
    "test_goal_supervisor",
    "test_goal_verification",
    "test_goal_verification_policy",
    "test_goal_failure_policy",
    "test_goal_followup",
    "test_goal_api",

    # Proposal & Delivery Lifecycles (10 suites)
    "test_code_proposal",
    "test_proposal_review",
    "test_proposal_delivery",
    "test_proposal_api",
    "test_proposal_delivery_api",
    "test_delivery_recovery",
    "test_delivery_recovery_api",
    "test_coding_delivery_store",
    "test_coding_delivery_recovery",
    "test_coding_delivery_integration",

    # Canonical, Diagnostics & Security Boundaries (11 suites)
    "test_canonical",
    "test_responses",
    "test_test_diagnostics",
    "test_standalone_compatibility",
    "test_exception_compatibility",
    "test_c04ea_characterization",
    "test_attachment_characterization",
    "test_worker_lease_security",
    "test_coding_execution_safety",
    "test_workspace_service",
    "test_workspace_api_e2e",

    # Orchestration, Intelligence, Local Model, Multi-File Change Sets, Rehearsal, Review & C-19 Security Lifecycles (17 suites)
    "test_agent_orchestration",
    "test_c12_intelligence_and_api",
    "test_c13_local_model_and_orchestration",
    "test_c14_sessions_and_protocols",
    "test_c15_changesets_and_sandbox",
    "test_c16_durable_changesets_and_verification",
    "test_live_http_c16",
    "test_c17_review_rehearsal_and_recovery",
    "test_live_http_c17",
    "test_c18_secure_review_and_recovery",
    "test_live_http_c18",
    "test_c19_adversarial_review_feedback",
    "test_c19_approval_races_and_replay",
    "test_c19_lineage_durability",
    "test_c19_practical_coding_intelligence",
    "test_c19_static_verification_and_recovery",
    "test_live_http_c19",

    # SKYRA-C-20 Model Integration, Repository Understanding, Fresh Fixture, Validation & Live Protocols (6 suites)
    "test_c20_security_and_message_roles",
    "test_c20_local_model_workflow",
    "test_c20_repository_understanding",
    "test_c20_practical_coding_and_fresh_fixture",
    "test_c20_genuine_source_validation",
    "test_live_http_c20",

    # SKYRA-C-21 Capabilities, Accuracy Benchmark, Planning, Transport & Live HTTP (6 suites)
    "test_c21_model_capabilities_and_fallback",
    "test_c21_repository_accuracy_benchmark",
    "test_c21_context_planning_and_proposal_quality",
    "test_c21_provider_transport_and_streaming",
    "test_c21_validation_and_review_security",
    "test_live_http_c21",

    # SKYRA-C-22 Onboarding, Project Isolation, Benchmarks, Review Policy & Live HTTP (5 suites)
    "test_c22_model_onboarding_and_capabilities",
    "test_c22_project_isolation",
    "test_c22_expanded_repository_benchmarks",
    "test_c22_proposal_and_review_policy",
    "test_live_http_c22",

    # SKYRA-C-23 Real Application Integration, Model Onboarding, Realistic Tasks, Security & Live HTTP (5 suites)
    "test_c23_model_onboarding_and_capabilities",
    "test_c23_project_isolation",
    "test_c23_realistic_tasks",
    "test_c23_approval_and_security",
    "test_live_http_c23",

    # SKYRA-C-24 Verification & Approval UX, Mock Model Protocol, Unfamiliar Project, Session Reliability & Live HTTP (5 suites)
    "test_c24_approval_and_verification_separation",
    "test_c24_mock_model_protocol_workflow",
    "test_c24_unfamiliar_project_analysis",
    "test_c24_session_reliability_and_isolation",
    "test_live_http_c24",

    # SKYRA-C-25 Independent Mock Server, Unfamiliar Challenge, Provider Durability & Live HTTP (4 suites)
    "test_c25_independent_mock_server_workflow",
    "test_c25_unfamiliar_repository_analysis",
    "test_c25_provider_durability_and_permissions",
    "test_live_http_c25",

    # SKYRA-C-26 No Probing, Unfamiliar Challenge & Security, Mock Model E2E & Live HTTP (4 suites)
    "test_c26_no_probing_and_explicit_authorization",
    "test_c26_unfamiliar_challenge_and_security",
    "test_c26_mock_model_e2e_workflow",
    "test_live_http_c26",

    # SKYRA-C-27 Model State Transitions, Genuine Coding Records, Live HTTP Lifecycle (3 suites)
    "test_c27_model_mode_and_state_transitions",
    "test_c27_genuine_coding_workflow_and_records",
    "test_live_http_c27",

    # SKYRA-C-28 Approval Rehearsal, Error Semantics & Live HTTP (2 suites)
    "test_c28_approval_rehearsal_and_error_semantics",
    "test_live_http_c28",

    # SKYRA-C-29 Standalone Startup, Lifecycle Management & Live HTTP (2 suites)
    "test_c29_standalone_startup_and_lifecycle",
    "test_live_http_c29",

    # SKYRA-C-30 Provider Orchestration, Multi-File Proposals & Live HTTP (2 suites)
    "test_c30_provider_orchestration_and_proposals",
    "test_live_http_c30",

    # SKYRA-C-31 Dynamic Context Budgeting, Trust Boundaries, Reasoning & Live HTTP (2 suites)
    "test_c31_context_budgeting_trust_and_reasoning",
    "test_live_http_c31",

    # SKYRA-C-32 Guided Model Onboarding, Run-Scoped Isolation & Live HTTP (2 suites)
    "test_c32_model_onboarding_and_isolation",
    "test_live_http_c32",

    # SKYRA-C-33 Transport Security, Context Semantics & Live HTTP (2 suites)
    "test_c33_transport_security_and_context_semantics",
    "test_live_http_c33",

    # SKYRA-C-34 Canonical Confinement, Authority & Live HTTP (2 suites)
    "test_c34_canonical_confinement_and_runtime_validation",
    "test_live_http_c34",

    # SKYRA-C-35 Runtime Consolidation, Authority Reconciliation, Persistence Audit & Live HTTP (2 suites)
    "test_c35_runtime_consolidation_and_persistence_audit",
    "test_live_http_c35",

    # SKYRA-C-36 Standalone Runtime Independence, Native Desktop Audit & Live HTTP (2 suites)
    "test_c36_standalone_runtime_and_native_audit",
    "test_live_http_c36",

    # SKYRA-C-37 Standalone Runtime Reliability, API Contract Integrity, Test Isolation & Live HTTP (2 suites)
    "test_c37_standalone_reliability_and_isolation",
    "test_live_http_c37",

    # SKYRA-C-38 End-to-End Positive Coding Workflow Acceptance, Review & Rehearsal, and Readiness (2 suites)
    "test_c38_positive_workflow_and_readiness",
    "test_live_http_c38",

    # SKYRA-C-39 Developer-Visible Coding Workflow, Rehearsal Terminology, and Import Contracts (2 suites)
    "test_c39_rehearsal_and_import_contracts",
    "test_live_http_c39",

    # SKYRA-C-40 Layout Repair, Split-View Flexbox, and Navigation Simplification (1 suite)
    "test_c40_layout_and_navigation",

    # SKYRA-C-41 Backend Connectivity Reliability, Authorization Integrity & Persistence (1 suite)
    "test_c41_authorization_and_identity",

    # SKYRA-C-42 Evidence Accuracy, Authorization Boundaries & Recovery (1 suite)
    "test_c42_evidence_accuracy_and_recovery",

    # SKYRA-C-43 Premium AI Coding Workspace, Authorization Boundaries & Recovery (1 suite)
    "test_c43_ux_and_authentication_recovery",

    # SKYRA-C-44 Model Provider Hardening, Split IDE State & Post-Recovery Authenticated Request (1 suite)
    "test_c44_provider_and_split_ide",

    # SKYRA-C-45 Provider Contracts, Origin Validation, Event Reconciliation & Persistence Invariants (1 suite)
    "test_c45_provider_contracts_and_reconciliation",

    # SKYRA-C-46 Cloud-First Provider Architecture & Multi-Key Offline Contracts (1 suite)
    "test_c46_cloud_provider_and_multi_key",

    # SKYRA-C-47 Cloud AI Provider Integration, Actor-Scoped Credentials & Security (1 suite)
    "test_c47_cloud_integration_and_security",

    # SKYRA-C-48 Cross-Actor Security, Provenance Guard, Idempotency & Status Accuracy (1 suite)
    "test_c48_cloud_security_and_status",

    # SKYRA-C-49 Trusted Provenance, Path Canonicalization, Capability Honesty & Live Gate (1 suite)
    "test_c49_provenance_and_live_gate",

    # SKYRA-C-53 DPAPI Vault, Credential Reuse, Model Intelligence, Routing & Recovery (1 suite)
    "test_c53_dpapi_discovery_benchmark_and_recovery",

    # SKYRA-C-54 Production Credential Reuse, Honest Health, Routing & Recovery Matrix (1 suite)
    "test_c54_production_readiness_and_matrix",
]


def inventory():
    """Print the exact inventory of suites and tests without executing."""
    loader = unittest.TestLoader()
    total_tests = 0
    print("=" * 80)
    print("SKYRA TECH CODING AGENT — REPRODUCIBLE TEST INVENTORY")
    print("=" * 80)
    for idx, mod_name in enumerate(REGRESSION_SUITE_MODULES, 1):
        mod = __import__(mod_name)
        suite = loader.loadTestsFromModule(mod)
        count = suite.countTestCases()
        total_tests += count
        print(f"[{idx:02d}/{len(REGRESSION_SUITE_MODULES)}] {mod_name:<46} : {count:>3} test(s)")
    print("-" * 80)
    print(f"Total Suites: {len(REGRESSION_SUITE_MODULES)} | Total Tests: {total_tests}")
    print("=" * 80)
    return total_tests


def run_regressions():
    """Run all suites sequentially and output summary with process exit code."""
    loader = unittest.TestLoader()
    master_suite = unittest.TestSuite()
    loaded_count = 0

    print("=" * 80)
    print(f"RUNNING ALL {len(REGRESSION_SUITE_MODULES)} REGRESSION SUITES")
    print("=" * 80)

    for mod_name in REGRESSION_SUITE_MODULES:
        try:
            mod = __import__(mod_name)
            suite = loader.loadTestsFromModule(mod)
            master_suite.addTest(suite)
            count = suite.countTestCases()
            loaded_count += 1
            print(f"[{loaded_count:02d}/{len(REGRESSION_SUITE_MODULES)}] Loaded {mod_name:<44} ({count} tests)")
        except Exception as e:
            print(f"[ERR] Failed to load {mod_name}: {e}")
            sys.exit(1)

    print("-" * 80)
    print(f"Total test cases to execute: {master_suite.countTestCases()}")
    print("-" * 80)

    runner = unittest.TextTestRunner(verbosity=1)
    start = time.time()
    result = runner.run(master_suite)
    elapsed = time.time() - start

    print("=" * 80)
    print("REGRESSION RUN SUMMARY")
    print("=" * 80)
    print(f"Suites loaded: {loaded_count}")
    print(f"Tests run:     {result.testsRun}")
    print(f"Errors:        {len(result.errors)}")
    print(f"Failures:      {len(result.failures)}")
    print(f"Skipped:       {len(result.skipped)}")
    print(f"Duration:      {elapsed:.2f}s")
    print("=" * 80)

    if result.wasSuccessful():
        print(f"ALL {loaded_count} REGRESSION SUITES PASSED SUCCESSFULLY (100% PASS RATE)")
        return 0
    else:
        print("REGRESSION RUN DETECTED FAILURES OR ERRORS")
        return 1


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--inventory":
        inventory()
        sys.exit(0)
    exit_code = run_regressions()
    sys.exit(exit_code)
