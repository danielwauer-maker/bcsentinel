"""AI-PM 2.2: dated observations never become release approvals or Excel ticks."""
import json
from datetime import date
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent


class CurrentEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((ROOT / "data" / "evidence-status.json").read_text(encoding="utf-8"))

    def test_original_excel_baseline_is_unchanged(self):
        meta = self.data["master_tracker"]
        self.assertEqual(meta["sha256"], "c1978141c8ee70f52be07ba64df765364a56cb16fe51dea4b084951ade60142a")
        self.assertEqual((meta["fiverr_tasks"], meta["saas_tasks"]), (61, 24))
        self.assertEqual((meta["checked_technical"], meta["checked_live"]), (2, 2))
        self.assertEqual(meta["verified_at"], "2026-11-11")
        # The immutable Excel baseline predates independently reviewed later evidence.
        # New verified GitHub events must not be blocked by the first snapshot date.
        reviewed_at = date.fromisoformat(self.data["reviewed_at"])
        self.assertGreaterEqual(reviewed_at, date(2026, 11, 13))
        self.assertGreaterEqual(reviewed_at, date.fromisoformat(meta["verified_at"]))
        self.assertEqual(self.data["observed_gates"]["fiverr"], "NO_GO")

    def test_evidence_is_precise_and_fail_closed(self):
        gates = self.data["observed_gates"]
        self.assertEqual(gates["fiverr"], "NO_GO")
        self.assertEqual(gates["tracker_checkbox_updates"], 0)
        self.assertEqual(gates["dashboard_agent_execution"], "disabled")
        host = gates["host_frontend"]
        self.assertEqual(host["port3000"], "verified_running_image_on_deploy_logs")
        self.assertEqual(host["port3001"], "isolated_full_v6_technical_pass")
        self.assertNotEqual(host["deployed_head"], host["ci_candidate_head"])
        self.assertEqual(host["public_routing"], "frontend_dev_smoke_success")
        self.assertEqual(host["backend_viewer_base_url"], "configured_dev_operator_verified")
        self.assertEqual(host["real_paid_report_e2e"], "not_executed")

    def test_curated_task_inventory_is_not_inflated(self):
        items = self.data["work_items"]
        self.assertEqual(len(items), 15)
        self.assertEqual(len({x["id"] for x in items}), 15)
        by_id = {x["id"]: x for x in items}
        self.assertEqual(by_id["3.02"]["status"], "partial")
        self.assertIn("frontend/pull/13", " ".join(by_id["3.02"]["refs"]))
        self.assertIn("bcsentinel/pull/168", " ".join(by_id["1.03"]["refs"]))
        self.assertEqual(by_id["6.02"]["status"], "editorial_complete")
        self.assertEqual(by_id["7.03"]["status"], "editorial_complete")
        for item in items:
            self.assertNotIn(item["status"], ("approved", "go_live", "completed", "dev_accepted"))

    def test_december_8_pr_evidence_keeps_unverified_gates_open(self):
        # These entries are immutable dated snapshots; the dashboard review can advance.
        self.assertEqual(self.data["reviewed_at"], "2026-12-10")
        self.assertIn("covers only Draft PRs #223 and #225", self.data["review_scope"])
        records = {row["title"]: row for row in self.data["cross_cutting"]}

        metadata = records["PR #223 · SQLAlchemy-Metadatenkorrektur (2026-12-08)"]
        self.assertEqual(metadata["recorded_at"], "2026-12-08")
        self.assertIn("57", metadata["detail"])
        self.assertIn("full_report_revisions", metadata["detail"])
        self.assertIn("4 metadata tests and 1 retention-HTTP test PASS", metadata["detail"])
        self.assertEqual(metadata["gates"]["current_head_github_actions"], "NOT_REVALIDATED")
        self.assertEqual(metadata["gates"]["merge"], "OPEN_DRAFT_NO_MERGE")
        self.assertIn(
            "https://github.com/danielwauer-maker/bcsentinel/commit/"
            "c1bb47451563b24e9da106e8f6af2a37b2bc92bc",
            metadata["refs"],
        )

        impact = records["PR #225 · Issue-Impact-Admin-Runtime (2026-12-08)"]
        self.assertEqual(impact["gates"]["isolated_postgresql_runtime"], "PASS_CONFIRMED")
        self.assertEqual(impact["gates"]["dev_deployment"], "NOT_PERFORMED")
        self.assertEqual(impact["gates"]["customer_release"], "OPEN_NOT_APPROVED")
        self.assertIn("historical impact remains unchanged", impact["detail"])
        self.assertIn(
            "https://github.com/danielwauer-maker/bcsentinel/commit/"
            "e9a5bcd912f01e41a076810cd395643eb915ff40",
            impact["refs"],
        )
        self.assertEqual(len(self.data["work_items"]), 15)
        self.assertEqual(self.data["observed_gates"]["fiverr"], "NO_GO")

    def test_december_10_dev_integration_records_only_confirmed_gates(self):
        gate = self.data["observed_gates"]["dev_pr223_pr225_integration_20261210"]
        self.assertEqual(gate["pr_223_merge_sha"], "84a677d6d9bde25d26ad576f77dc7f0c484bdbd1")
        self.assertEqual(gate["pr_225_merge_sha"], "92f7aa9487979d126f6efcfbb3db61b0b8455d18")
        self.assertEqual(gate["active_backend_image"], "bcsentinel-dev-backend:pr223-pr225-92f7aa94")
        self.assertEqual(gate["backend_health"], "PASS_OPERATOR_CONFIRMED")
        self.assertEqual(gate["ready_endpoint_http"], 200)
        self.assertEqual(gate["alembic_revision"], "0043_full_report_revisions")
        self.assertEqual(gate["post_cutover_counts"], {
            "scans": 3, "findings": 282, "scope_snapshots": 4,
            "grants": 13, "full_report_revisions": 0,
        })
        self.assertEqual(gate["isolated_restore_data_check"], "PASS_OPERATOR_CONFIRMED")
        self.assertEqual(gate["prior_image_rollback_readiness"], "PASS_OPERATOR_CONFIRMED")
        self.assertEqual(gate["financial_impact_admin_page_http"], 200)
        self.assertEqual(set(gate["visible_gl_entries_checks"]), {
            "GL_ENTRIES_MISSING_DIM1", "GL_ENTRIES_MISSING_DIM2",
            "GL_ENTRIES_MISSING_BOTH_DIMS",
        })
        self.assertFalse(gate["postgres_recreate"])
        self.assertEqual(set(gate["open_acceptance_gates"]), {
            "manual_free_full", "validation", "monitoring", "financial_impact_01b",
            "customer_release", "legal_retention",
        })

        record = next(row for row in self.data["cross_cutting"]
                      if row["title"] == "PR #223/#225 · DEV-Integration (2026-12-10)")
        self.assertEqual(record["gates"]["customer_release"], "OPEN_NOT_APPROVED")
        self.assertEqual(record["gates"]["legal_retention"], "OPEN_NOT_APPROVED")
        self.assertEqual(len(self.data["work_items"]), 15)
        self.assertEqual(self.data["observed_gates"]["fiverr"], "NO_GO")

    def test_new_dev_integration_evidence_never_promotes_to_runtime_approval(self):
        records = {x["title"]: x for x in self.data["cross_cutting"]}
        frontend = records["Frontend #14 · DEV-only Full-v6 viewer integration"]
        finding = records["Issues #30/#32 · Finding remediation and monitoring access display"]
        self.assertEqual(frontend["status"], "dev_frontend_deployed_technical_pass_e2e_open")
        self.assertEqual(finding["status"], "staging_merged_ci_pass_runtime_open")
        self.assertIn("Manual exact-SHA DEV deployment completed SUCCESS", frontend["detail"])
        self.assertIn("NOT accepted", finding["detail"])
        self.assertEqual(self.data["observed_gates"]["fiverr"], "NO_GO")
        dev = self.data["observed_gates"]["dev_runtime_release_20261114"]
        self.assertEqual(dev["frontend"]["state"], "deployed_dev")
        self.assertEqual(dev["frontend"]["sha"], "2af0ae555251600c0dccb29899104dbdf0ea818f")
        self.assertEqual(dev["backend"]["state"], "deployed_dev_operator_verified")
        self.assertEqual(dev["backend"]["alembic_current"], "0041_pilot_enrollment")
        self.assertEqual(dev["backend"]["deployment_result"], "DEV_0041_RELEASE_RESULT=PASS")
        self.assertEqual(dev["backend"]["pre_migration_backup"]["isolated_restore_test_of_this_exact_archive"], "NOT_EXECUTED")
        self.assertEqual(dev["backend"]["alembic_current"], "0041_pilot_enrollment")
        self.assertEqual(dev["go_live"], "NO_GO")
        self.assertEqual(dev["tracker_checkbox_updates"], 0)

    def test_current_dev_release_evidence_stays_fail_closed_for_admin_and_bc27(self):
        current = self.data["observed_gates"]["dev_runtime_release_20261116"]
        self.assertEqual(current["backend"]["state"], "deployed_exact_staging_sha")
        self.assertEqual(current["backend"]["sha"], "403709ca2dfdcbcc2ceb2e9dda4461f261d04aae")
        self.assertEqual(current["backend"]["github_run"], 43837211210)
        self.assertEqual(current["ai_control_center"]["runtime"], "operator_verified_8092_proxy_token_mode_and_DEV_nginx_admin_route_browser_loaded_2026-11-16")
        self.assertEqual(current["ai_control_center"]["browser_observations"]["media_catalog"], "15_files_3_sources_loaded_preview_images_unavailable")
        self.assertEqual(current["ai_control_center"]["browser_observations"]["authorized_admin_role_verified"], "NOT_VERIFIED_browser_success_does_not_prove_role_matrix")
        self.assertEqual(current["ai_control_center"]["browser_observations"]["api_positive_through_live_nginx"], "NOT_VERIFIED")
        self.assertIn("three_consecutive_rounds", current["ai_control_center"]["infrastructure_observations"]["nginx_dev"])
        self.assertEqual(current["bc27"]["current_app_artifact"], "NOT_VERIFIED")
        self.assertEqual(current["bc27"]["sandbox_runtime_acceptance"], "NOT_EXECUTED")
        self.assertEqual(current["prod"], "unchanged_by_DEV_workflow")
        self.assertEqual(current["fiverr"], "NO_GO")

    def test_ai_pm26_staging_candidate_requires_manual_dev_cutover(self):
        candidate = self.data["observed_gates"]["ai_pm26_compact_effort"]
        self.assertEqual(candidate["source_sha"], "7f249c70c7f02246ddbaf53749999660da3e97b9")
        self.assertEqual(candidate["state"], "staging_merged_ci_pass_dev_runtime_open")
        self.assertEqual(candidate["runtime"], "NOT_DEPLOYED")
        self.assertEqual(candidate["operator_ui_acceptance"], "NOT_EXECUTED")
        self.assertEqual(candidate["fiverr"], "NO_GO")

    def test_operator_verified_ai_pm25_cutover_does_not_invent_actual_hours(self):
        report = self.data["observed_gates"]["ai_pm25_evidence_progress"]
        self.assertEqual(report["source_sha"], "61d1d27caed3da7efe09b96080901d6a4dd597d6")
        self.assertEqual(report["project_tasks"], 85)
        self.assertEqual(report["verified_planned_fiverr_hours"], 287)
        self.assertEqual(report["observed_timeline_event_count"], 3)
        self.assertIn("No verified actual labor-hours; calendar PR duration is not actual work",
                      report["known_limits"])
        self.assertEqual(report["fiverr"], "NO_GO")
        self.assertEqual(self.data["observed_gates"]["dev_runtime_release_20261116"]
                         ["bc27"]["sandbox_runtime_acceptance"], "NOT_EXECUTED")

    def test_operator_verified_ai_pm24_cutover_never_promotes_bc27(self):
        radar = self.data["observed_gates"]["ai_pm24_sprint_radar"]
        self.assertEqual(radar["state"], "operator_verified_DEV_8092_cutover_pass")
        self.assertEqual(radar["source_sha"], "1ccd607e8755cf7125af9af49564bf15c2975d51")
        self.assertEqual(radar["runtime_checks"]["radar_items_85"], "PASS")
        self.assertEqual(radar["runtime_checks"]["no_false_go_live"], "PASS")
        self.assertEqual(radar["fiverr"], "NO_GO")
        current = self.data["observed_gates"]["dev_runtime_release_20261116"]
        self.assertEqual(current["bc27"]["sandbox_runtime_acceptance"], "NOT_EXECUTED")

    def test_dashboard_displays_review_timestamp_separately(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "executive.js").read_text(encoding="utf-8")
        self.assertIn('id="exec-evidence-asof"', html)
        self.assertIn('id="dev-release-gates"', html)
        for field in ("dev-backend-gate", "dev-frontend-gate", "dev-e2e-gate", "dev-gate-source"):
            self.assertIn('id="' + field + '"', html)
            self.assertIn('set("' + field + '"', js)
        self.assertIn("image_digest_not_independently_verified", self.data["observed_gates"]["admin_integration"]["dashboard_8092_running_sha"])
        self.assertIn("operator_screenshots_dashboard_team_media", self.data["observed_gates"]["admin_integration"]["browser_runtime"])
        self.assertEqual(self.data["observed_gates"]["fiverr"], "NO_GO")
        self.assertIn('snapshot?.sprint_evidence?.reviewed_at', js)
        self.assertIn("kein aktueller Server-Snapshot", js)
        self.assertIn("Reviewstand nicht verfügbar", js)
        for forbidden in ("fetch(", "innerHTML", "/api/approve"):
            self.assertNotIn(forbidden, js)


if __name__ == "__main__":
    unittest.main()
