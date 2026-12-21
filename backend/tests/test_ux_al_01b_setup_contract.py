"""Static AL contracts; runtime permission and visibility tests remain required."""
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
SETUP = (ROOT / "bc-extension/app/src/pages/DHSetup.Page.al").read_text(encoding="utf-8-sig")

def block(start, end):
    return SETUP.split(start, 1)[1].split(end, 1)[0]

def test_scheduler_groups_are_monitoring_only():
    for name in ("ScheduledScans", "SchedulerActions"):
        assert "Visible = CanUseScheduler;" in SETUP.split(f"group({name})", 1)[1].split("}", 1)[0]
    assert 'CanUseScheduler := (Rec."Tenant ID" <> \'\') and Rec."Monitoring Active";' in SETUP

def test_validation_purchase_independent_of_monitoring():
    line = next(line for line in SETUP.splitlines() if "ShowBuyValidationCheck :=" in line)
    assert "HasCompletedFreeScore" in line
    assert "Monitoring Active" not in line

def test_setup_findings_route_completed_full_to_archive():
    body = block("local procedure OpenFindingsForLatestScan()", "local procedure OpenReportForLatestScan()")
    assert "AccessGuard.EnsureIssuesAccess();" in body
    assert 'DeepScanRun.SetRange(Status, DeepScanRun.Status::Completed);' in body
    assert "ArchiveFindingsPage.RunModal();" in body

def test_sandbox_actions_have_environment_and_permission_visibility():
    for name in ("ResetSandboxBCSentinelData", "ShowFindingsPersistenceDiagnostics"):
        body = SETUP.split(f"action({name})", 1)[1].split("trigger OnAction()", 1)[0]
        assert "Visible = IsSandboxEnvironment;" in body
        assert "AccessByPermission" in body
    assert "IsSandboxEnvironment := EnvironmentInfo.IsSandbox();" in SETUP

def test_module_score_does_not_claim_verified_usage():
    body = block("local procedure FormatModuleScore(", "local procedure GetAccessStyle(")
    assert "not ScanCompleted or (Progress <> 100)" in body
    assert "usage unverified" in body

def test_updated_german_setup_captions():
    tree = ET.parse(ROOT / "bc-extension/Translations/BCSentinel.de-DE.xlf")
    ns = {"x": "urn:oasis:names:tc:xliff:document:1.2"}
    pairs = {}
    for unit in tree.findall(".//x:trans-unit", ns):
        if any("Page DH Setup - " in (n.text or "") for n in unit.findall("x:note", ns)):
            pairs[unit.findtext("x:source", namespaces=ns)] = unit.findtext("x:target", namespaces=ns)
    assert pairs["Analysis Scope"] == "Analyseumfang"
    assert pairs["Scan Scheduling"] == "Scan-Planung"
    assert pairs["Start Free Data Health Check"] == "Kostenlosen Erstscan starten"
