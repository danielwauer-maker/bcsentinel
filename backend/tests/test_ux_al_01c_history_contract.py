from pathlib import Path

PAGE = Path(__file__).resolve().parents[2] / "bc-extension/app/src/pages/DHDeepScanRuns.Page.al"


def source():
    return PAGE.read_text(encoding="utf-8-sig")


def test_history_uses_stored_coverage():
    block = source().split("local procedure GetModulesText()", 1)[1].split("local procedure GetImpactText()", 1)[0]
    assert 'DeepScanRun."Completed Modules"' in block
    assert 'DeepScanRun."Total Modules"' in block
    assert 'Rec."Checks Count"' in block
    assert "GetTotalModuleChecksCount" not in block
    assert "GetTotalDeepScanModules" not in block


def test_history_administration_requires_execution_guard():
    code = source()
    assert "action(DeleteSelectedScan)" not in code
    assert "action(DeleteCurrentScan)" not in code
    assert "DeleteAllowed = false;" in code
    block = code.split("action(ReconcileScanHistory)", 1)[1].split("action(", 1)[0]
    assert 'AccessByPermission = Codeunit "DH Findings Diagnostics Mgt." = X;' in block
    assert "EnsureHistoryAdministrationAccess();" in block
    assert "Diagnostics.ExecutePermission()" in code


def test_findings_action_checks_selected_scan():
    block = source().split("action(OpenAllIssues)", 1)[1].split("action(OpenMonitor)", 1)[0]
    assert "AccessGuard.EnsureIssuesAccess();" in block
    assert "Links.GetCompletedReportVariant(DeepScanRun)" in block
    assert "Links.IsFullArchiveAvailable(ScanId)" in block
    assert 'FindingsPage.SetDeepScanEntryNo(DeepScanRun."Entry No.");' in block
    assert "RefreshDashboardIssueCache" not in block
