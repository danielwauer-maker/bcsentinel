page 53130 "DH Deep Scan Runs"
{
    PageType = List;
    SourceTable = "DH Scan Header";
    ApplicationArea = All;
    UsageCategory = Administration;
    Caption = 'BCSentinel Scan History';
    Editable = false;
    InsertAllowed = false;
    DeleteAllowed = false;
    ModifyAllowed = false;

    layout
    {
        area(Content)
        {
            group(EmptyState)
            {
                ShowCaption = false;
                Visible = EmptyStateVisible;
                field(EmptyStateText; EmptyStateTxt)
                {
                    ApplicationArea = All;
                    ShowCaption = false;
                    Editable = false;
                    MultiLine = true;
                    ToolTip = 'Explains that no scan history is available.';
                }
            }
            repeater(Runs)
            {
                field(DisplayRunId; Rec.GetCustomerScanId())
                {
                    ApplicationArea = All;
                    Caption = 'Scan ID';
                    ToolTip = 'Specifies Run ID.';
                    StyleExpr = RunIdStyle;

                    trigger OnDrillDown()
                    begin
                        OpenMonitorForCurrentScan();
                    end;
                }

                /*field("Scan Type"; Rec."Scan Type")
                {
                    ApplicationArea = All;
                }*/

                field("Scan DateTime"; Rec."Scan DateTime")
                {
                    ApplicationArea = All;
                    Caption = 'Scan Date';
                    ToolTip = 'Specifies Scan Date.';
                }

                field(ScanTypeDisplay; ScanTypeTxt)
                {
                    ApplicationArea = All;
                    Caption = 'Scan Type';
                    ToolTip = 'Specifies the customer-facing scan type.';
                }

                field(RatingDisplay; RatingTxt)
                {
                    ApplicationArea = All;
                    Caption = 'Rating';
                    ToolTip = 'Specifies the rating.';
                    StyleExpr = RatingStyle;
                }

                field(ScoreDisplay; ScoreTxt)
                {
                    ApplicationArea = All;
                    Caption = 'Score';
                    ToolTip = 'Specifies Score.';
                    StyleExpr = ScoreStyle;
                }

                field(ModulesDisplay; ModulesTxt)
                {
                    ApplicationArea = All;
                    Caption = 'Modules';
                    ToolTip = 'Shows completed modules compared with the total stored for this scan.';
                }

                field(ChecksDisplay; ChecksTxt)
                {
                    ApplicationArea = All;
                    Caption = 'Checks';
                    ToolTip = 'Shows the check count stored for this scan.';
                }

                field("Issues Count"; Rec."Issues Count")
                {
                    ApplicationArea = All;
                    Caption = 'Findings';
                    ToolTip = 'Specifies Issues Count.';
                }

                field(ImpactDisplay; ImpactTxt)
                {
                    ApplicationArea = All;
                    Caption = 'Business Impact';
                    ToolTip = 'Shows qualitative impact for Free scans and modeled financial impact when authorized.';
                }

                field("Headline"; Rec."Headline")
                {
                    ApplicationArea = All;
                    Caption = 'Technical Message';
                    ToolTip = 'Specifies the technical backend message.';
                    Visible = false;
                }

                field(ResultDisplay; ResultTxt)
                {
                    ApplicationArea = All;
                    Caption = 'Result';
                    ToolTip = 'Specifies the scan result.';
                    StyleExpr = ResultStyle;
                }

                /*field("Premium"; GetIsPremiumRun())
                {
                    ApplicationArea = All;
                    Caption = 'Product Access';
                }*/
            }
        }
    }

    actions
    {
        area(Processing)
        {
            action(OpenDashboardAction)
            {
                Caption = 'Scan Details';
                ToolTip = 'Opens the selected scan.';
                ApplicationArea = All;
                Image = Navigate;

                trigger OnAction()
                begin
                    OpenMonitorForCurrentScan();
                end;
            }

            action(OpenAllIssues)
            {
                Caption = 'Open Findings';
                ToolTip = 'Opens authorized findings for the selected completed scan.';
                ApplicationArea = All;
                Image = List;
                Enabled = CanOpenSelectedFindings;

                trigger OnAction()
                var
                    DeepScanRun: Record "DH Deep Scan Run";
                    AccessGuard: Codeunit "DH Access Guard";
                    Links: Codeunit "DH Report Link Mgt.";
                    ArchiveFindingsPage: Page "DH Full Archive Findings";
                    FindingsPage: Page "DH Deep Scan Findings";
                    Variant: Text;
                    ScanId: Code[50];
                    FindingsUnavailableErr: Label 'Detailed findings are not available for the selected scan.';
                begin
                    AccessGuard.EnsureIssuesAccess();
                    if not FindDeepScanRun(DeepScanRun) then
                        Error(FindingsUnavailableErr);
                    ScanId := GetBackendDeleteIdFor(Rec);
                    if ScanId = '' then
                        Error(FindingsUnavailableErr);
                    Variant := Links.GetCompletedReportVariant(DeepScanRun);
                    case Variant of
                        'full':
                            begin
                                if not AccessGuard.HasFreshFullOrMonitoringAccess() then
                                    Error(FindingsUnavailableErr);
                                if not Links.IsFullArchiveAvailable(ScanId) then
                                    Error(FindingsUnavailableErr);
                                ArchiveFindingsPage.SetScanId(ScanId);
                                ArchiveFindingsPage.RunModal();
                            end;
                        'validation', 'monitoring':
                            begin
                                if not AccessGuard.HasFreshFinancialDisplayAccess(DeepScanRun."Scan Mode") then
                                    Error(FindingsUnavailableErr);
                                FindingsPage.SetDeepScanEntryNo(DeepScanRun."Entry No.");
                                FindingsPage.RunModal();
                            end;
                        else
                            Error(FindingsUnavailableErr);
                    end;
                end;
            }

            action(OpenMonitor)
            {
                Visible = false;
                Caption = 'Open Scan Monitor';
                ToolTip = 'Opens the scan monitor for the selected run.';
                ApplicationArea = All;
                Image = ViewDetails;

                trigger OnAction()
                var
                    DeepScanRun: Record "DH Deep Scan Run";
                begin
                    if Rec."Scan Type" <> Rec."Scan Type"::Deep then
                        Error(MonitorDeepOnlyErr);

                    DeepScanRun.SetRange("Run ID", Rec.GetDisplayRunId());
                    if not DeepScanRun.FindFirst() then
                        Error(MonitorNotFoundErr, Rec.GetDisplayRunId());

                    Page.Run(Page::"DH Deep Scan Monitor", DeepScanRun);
                end;
            }

            action(OpenSelectedReport)
            {
                Caption = 'Open Report';
                ToolTip = 'Opens the authorized report for the selected scan.';
                ApplicationArea = All;
                Image = Report;
                Scope = Repeater;
                Enabled = CanOpenSelectedReport;

                trigger OnAction()
                var
                    DeepScanRun: Record "DH Deep Scan Run";
                    Links: Codeunit "DH Report Link Mgt.";
                    Variant: Text;
                    ScanId: Code[50];
                    ReportUnavailableErr: Label 'No report is available for the selected scan.';
                begin
                    if not FindDeepScanRun(DeepScanRun) then
                        Error(ReportUnavailableErr);
                    ScanId := GetBackendDeleteIdFor(Rec);
                    if ScanId = '' then
                        Error(ReportUnavailableErr);
                    Variant := Links.GetCompletedReportVariant(DeepScanRun);
                    case Variant of
                        'free':
                            Links.OpenFreeHealthReport(ScanId);
                        'full':
                            Links.ReviewScopeAndOpenFullV6(ScanId);
                        'validation', 'monitoring':
                            Links.OpenReportVariantV2(ScanId, Variant);
                        else
                            Error(ReportUnavailableErr);
                    end;
                end;
            }

            group(HistoryAdministration)
            {
                Caption = 'Administration';
                AccessByPermission = Codeunit "DH Findings Diagnostics Mgt." = X;

                action(DeleteSelectedScan)
                {
                    AccessByPermission = Codeunit "DH Findings Diagnostics Mgt." = X;
                    Caption = 'Delete Selected Scan(s)';
                    ToolTip = 'Deletes the selected scan history entries after confirmation.';
                    ApplicationArea = All;
                    Image = Delete;
                    Scope = Repeater;

                    trigger OnAction()
                    begin
                        EnsureHistoryAdministrationAccess();
                        DeleteSelectedScans();
                    end;
                }

                action(DeleteCurrentScan)
                {
                    AccessByPermission = Codeunit "DH Findings Diagnostics Mgt." = X;
                    Caption = 'Delete This Scan';
                    ToolTip = 'Deletes the current scan history entry after confirmation.';
                    ApplicationArea = All;
                    Image = Delete;
                    Scope = Repeater;

                    trigger OnAction()
                    var
                        Setup: Record "DH Setup";
                        ApiClient: Codeunit "DH API Client";
                    begin
                        EnsureHistoryAdministrationAccess();
                        if Rec."Entry No." = 0 then
                            Error(SelectScanErr);

                        if not Confirm(DeleteOneQst, false, Rec.GetDisplayRunId()) then
                            exit;

                        DeleteSingleScan(Rec, Setup, ApiClient);
                        CurrPage.Update(false);
                        Message(DeleteOneMsg);
                    end;
                }

                action(ReconcileScanHistory)
                {
                    AccessByPermission = Codeunit "DH Findings Diagnostics Mgt." = X;
                    Caption = 'Reconcile Scan History';
                    ToolTip = 'Synchronizes the Business Central scan history with the backend.';
                    ApplicationArea = All;
                    Image = RefreshLines;

                    trigger OnAction()
                    var
                        Setup: Record "DH Setup";
                        ApiClient: Codeunit "DH API Client";
                    begin
                        EnsureHistoryAdministrationAccess();
                        if not Setup.Get('SETUP') then
                            Error(SetupNotFoundErr);

                        if not Confirm(ReconcileQst, false) then
                            exit;

                        ApiClient.ReconcileScansWithBackend(Setup);
                        Message(ReconcileMsg);
                        CurrPage.Update(false);
                    end;
                }

            }

            action(Refresh)
            {
                Caption = 'Refresh';
                ToolTip = 'Refreshes the scan history.';
                ApplicationArea = All;
                Image = Refresh;

                trigger OnAction()
                begin
                    CurrPage.Update(false);
                end;
            }
        }
    }

    trigger OnOpenPage()
    begin
        Rec.SetCurrentKey("Scan DateTime");
        Rec.Ascending(false);
        EmptyStateTxt := NoScanHistoryLbl;
        EmptyStateVisible := Rec.IsEmpty();
    end;

    trigger OnAfterGetRecord()
    begin
        EmptyStateVisible := false;
        ScoreStyle := GetScoreStyle();
        ScoreTxt := GetScoreText();
        ModulesTxt := GetModulesText();
        ChecksTxt := GetChecksText();
        ImpactTxt := GetImpactText();
        ResultTxt := GetResultText();
        ResultStyle := GetResultStyle();
        RatingTxt := GetRatingText(Rec."Rating");
        RatingStyle := GetRatingStyle(Rec."Rating");
        ScanTypeTxt := GetScanTypeText();
        RunIdStyle := 'Strong';
    end;

    trigger OnAfterGetCurrRecord()
    var
        DeepScanRun: Record "DH Deep Scan Run";
        Links: Codeunit "DH Report Link Mgt.";
        Variant: Text;
        AccessGuard: Codeunit "DH Access Guard";
    begin
        if (Rec."Scan Type" = Rec."Scan Type"::Deep) and FindDeepScanRun(DeepScanRun) then
            if GetBackendDeleteIdFor(Rec) <> '' then
                Variant := Links.GetCompletedReportVariant(DeepScanRun);

        CanOpenSelectedReport := Variant <> '';
        CanOpenSelectedFindings := false;
        case Variant of
            'full':
                if AccessGuard.HasFreshFullOrMonitoringAccess() then
                    CanOpenSelectedFindings := Links.IsFullArchiveAvailable(GetBackendDeleteIdFor(Rec));
            'validation', 'monitoring':
                CanOpenSelectedFindings := AccessGuard.HasFreshFinancialDisplayAccess(DeepScanRun."Scan Mode");
        end;
    end;

    var
        CanOpenSelectedReport: Boolean;
        CanOpenSelectedFindings: Boolean;
        EmptyStateTxt: Text[100];
        EmptyStateVisible: Boolean;
        NoScanHistoryLbl: Label 'No scan history is available yet.';
        ScoreStyle: Text[30];
        ResultStyle: Text[30];
        RatingStyle: Text[30];
        RunIdStyle: Text[30];
        ChecksTxt: Text[30];
        ModulesTxt: Text[30];
        ImpactTxt: Text[50];
        RatingTxt: Text[30];
        ResultTxt: Text[30];
        ScoreTxt: Text[30];
        ScanTypeTxt: Text[50];

        SelectScanErr: Label 'Please select a scan first.';
        SetupNotFoundErr: Label 'BCSentinel setup was not found.';
        MonitorDeepOnlyErr: Label 'The scan monitor is only available for deep scans.';
        MonitorNotFoundErr: Label 'The scan monitor could not find details for scan %1.', Comment = '%1 = runtime value';
        DeleteOneQst: Label 'Do you want to delete scan %1?', Comment = '%1 = runtime value';
        DeleteManyQst: Label 'Do you want to delete %1 selected scans?', Comment = '%1 = runtime value';
        DeleteOneMsg: Label 'Scan deleted.';
        DeleteManyMsg: Label '%1 scan(s) deleted.', Comment = '%1 = runtime value';
        CompletedLbl: Label 'Completed';
        CriticalLbl: Label 'Critical';
        FailedLbl: Label 'Failed';
        CompletedSyncFailedLbl: Label 'Completed; sync failed';
        CompletedSyncPendingLbl: Label 'Completed; synchronization pending';
        FreeScanLbl: Label 'Free Scan';
        GoodLbl: Label 'Good';
        ManualScanLbl: Label 'Manual Scan';
        MediumLbl: Label 'Medium';
        MonitoringScanLbl: Label 'Monitoring Scan';
        ReconcileQst: Label 'This synchronizes the backend scan history with the current Business Central scan list and removes orphan backend scans. Continue?';
        ReconcileMsg: Label 'Scan history successfully synchronized with the backend.';
        RunningLbl: Label 'Running';
        RejectedLbl: Label 'Rejected';
        UnknownLbl: Label 'Unknown';
        ValidationScanLbl: Label 'Validation Scan';

    local procedure OpenMonitorForCurrentScan()
    var
        DeepScanRun: Record "DH Deep Scan Run";
    begin
        if Rec."Scan Type" <> Rec."Scan Type"::Deep then
            Error(MonitorDeepOnlyErr);

        DeepScanRun.SetRange("Run ID", Rec.GetDisplayRunId());
        if not DeepScanRun.FindFirst() then
            Error(MonitorNotFoundErr, Rec.GetDisplayRunId());

        Page.Run(Page::"DH Deep Scan Monitor", DeepScanRun);
    end;

    local procedure EnsureHistoryAdministrationAccess()
    var
        Diagnostics: Codeunit "DH Findings Diagnostics Mgt.";
        AdminRequiredErr: Label 'BCSentinel administrator permissions are required for this action.';
    begin
        if not Diagnostics.ExecutePermission() then
            Error(AdminRequiredErr);
    end;

    local procedure DeleteSingleScan(var ScanHeader: Record "DH Scan Header"; var Setup: Record "DH Setup"; var ApiClient: Codeunit "DH API Client")
    var
        BackendDeleteId: Code[50];
    begin
        BackendDeleteId := GetBackendDeleteIdFor(ScanHeader);

        if Setup.Get('SETUP') then
            if (Setup."Tenant ID" <> '') and HasApiToken(Setup) and (BackendDeleteId <> '') then
                ApiClient.DeleteScanFromBackend(Setup, BackendDeleteId);

        DeleteLinkedDeepRunIfNeededFor(ScanHeader);
        ScanHeader.Delete(true);
    end;

    local procedure DeleteSelectedScans()
    var
        Setup: Record "DH Setup";
        SelectedScans: Record "DH Scan Header";
        ApiClient: Codeunit "DH API Client";
        TotalToDelete: Integer;
        DeletedCount: Integer;
    begin
        CurrPage.SetSelectionFilter(SelectedScans);
        if SelectedScans.IsEmpty() then
            Error(SelectScanErr);

        TotalToDelete := SelectedScans.Count();
        if TotalToDelete = 1 then begin
            if not SelectedScans.FindFirst() then
                exit;

            if not Confirm(DeleteOneQst, false, SelectedScans.GetDisplayRunId()) then
                exit;
        end else
            if not Confirm(DeleteManyQst, false, TotalToDelete) then
                exit;

        if SelectedScans.FindSet() then
            repeat
                DeleteSingleScan(SelectedScans, Setup, ApiClient);
                DeletedCount += 1;
            until SelectedScans.Next() = 0;

        CurrPage.Update(false);
        Message(DeleteManyMsg, DeletedCount);
    end;

    local procedure DeleteLinkedDeepRunIfNeededFor(var ScanHeader: Record "DH Scan Header")
    var
        DeepScanRun: Record "DH Deep Scan Run";
    begin
        if ScanHeader."Scan Type" <> ScanHeader."Scan Type"::Deep then
            exit;

        if ScanHeader.GetDisplayRunId() = '' then
            exit;

        DeepScanRun.SetRange("Run ID", ScanHeader.GetDisplayRunId());
        if DeepScanRun.FindFirst() then
            DeepScanRun.Delete(true);
    end;

    local procedure GetBackendDeleteIdFor(var ScanHeader: Record "DH Scan Header"): Code[50]
    begin
        if ScanHeader."Backend Scan Id" <> '' then
            exit(ScanHeader."Backend Scan Id");

        exit(ScanHeader.GetDisplayRunId());
    end;

    local procedure GetScoreStyle(): Text[30]
    begin
        if Rec."Data Score" >= 86 then
            exit('Favorable');

        if Rec."Data Score" >= 61 then
            exit('Ambiguous');

        if Rec."Data Score" > 0 then
            exit('Unfavorable');

        exit('Standard');
    end;

    local procedure GetScoreText(): Text[30]
    begin
        if Rec."Data Score" <= 0 then
            exit('');

        exit(CopyStr(StrSubstNo('%1 / 100', Rec."Data Score"), 1, 30));
    end;

    local procedure GetModulesText(): Text[30]
    var
        DeepScanRun: Record "DH Deep Scan Run";
    begin
        if not FindDeepScanRun(DeepScanRun) then
            exit('');
        if DeepScanRun."Total Modules" <= 0 then
            exit(CopyStr(StrSubstNo('%1 / ?', DeepScanRun."Completed Modules"), 1, 30));
        exit(CopyStr(StrSubstNo('%1 / %2', DeepScanRun."Completed Modules", DeepScanRun."Total Modules"), 1, 30));
    end;

    local procedure GetChecksText(): Text[30]
    begin
        // Historical headers do not persist a verified selected-check denominator.
        // Never reconstruct it from today's configuration.
        if Rec."Checks Count" <= 0 then
            exit('');
        exit(CopyStr(Format(Rec."Checks Count", 0, 9), 1, 30));
    end;

    local procedure GetImpactText(): Text[50]
    var
        CurrencyMgt: Codeunit "DH Currency Mgt.";
        DeepScanRun: Record "DH Deep Scan Run";
        AccessGuard: Codeunit "DH Access Guard";
        ImpactUnavailableLbl: Label 'Not available';
    begin
        if Rec."Scan Type" = Rec."Scan Type"::Quick then
            exit(ImpactUnavailableLbl);
        if not FindDeepScanRun(DeepScanRun) then
            exit(ImpactUnavailableLbl);
        if LowerCase(DeepScanRun."Scan Mode") = 'data_health_score' then
            exit(CopyStr(DeepScanRun.GetImpactBandText(), 1, 50));
        if not AccessGuard.HasFreshFinancialDisplayAccess(DeepScanRun."Scan Mode") then
            exit(ImpactUnavailableLbl);
        exit(CurrencyMgt.FormatLocalAmount(Rec."Estimated Loss (EUR)"));
    end;

    local procedure GetScanTypeText(): Text[50]
    var
        DeepScanRun: Record "DH Deep Scan Run";
        ScanMode: Text;
    begin
        if Rec."Scan Type" = Rec."Scan Type"::Quick then
            exit(CopyStr(FreeScanLbl, 1, 50));

        if FindDeepScanRun(DeepScanRun) then
            ScanMode := LowerCase(DeepScanRun."Scan Mode")
        else
            exit(CopyStr(ManualScanLbl, 1, 50));

        if HasMonitoringRunMarker(DeepScanRun) then
            exit(CopyStr(MonitoringScanLbl, 1, 50));

        case ScanMode of
            'data_health_score', 'free':
                exit(CopyStr(FreeScanLbl, 1, 50));
            'monitoring', 'scheduled':
                exit(CopyStr(MonitoringScanLbl, 1, 50));
            'validation', 'validation_scan', 'full_analysis', 'one_time', 'credit':
                exit(CopyStr(ValidationScanLbl, 1, 50));
            'deep':
                exit(CopyStr(ManualScanLbl, 1, 50));
        end;

        exit(CopyStr(ManualScanLbl, 1, 50));
    end;

    local procedure GetResultText(): Text[30]
    var
        DeepScanRun: Record "DH Deep Scan Run";
    begin
        if Rec."Scan Type" = Rec."Scan Type"::Quick then
            exit(CopyStr(CompletedLbl, 1, 30));

        if not FindDeepScanRun(DeepScanRun) then
            exit(CopyStr(UnknownLbl, 1, 30));

        if LowerCase(DeepScanRun."Backend Status") = 'rejected' then
            exit(CopyStr(RejectedLbl, 1, 30));

        if (DeepScanRun.Status = DeepScanRun.Status::Completed) and
           (DeepScanRun."Backend Sync Status" = DeepScanRun."Backend Sync Status"::Failed) then
            exit(CopyStr(CompletedSyncFailedLbl, 1, 30));

        if (DeepScanRun.Status = DeepScanRun.Status::Completed) and
           (DeepScanRun."Backend Sync Status" in [DeepScanRun."Backend Sync Status"::NotStarted, DeepScanRun."Backend Sync Status"::Pending, DeepScanRun."Backend Sync Status"::RetryRequired]) then
            exit(CopyStr(CompletedSyncPendingLbl, 1, 30));

        if IsDeepScanCompleted(DeepScanRun) then
            exit(CopyStr(CompletedLbl, 1, 30));

        if IsDeepScanFailed(DeepScanRun) then
            exit(CopyStr(FailedLbl, 1, 30));

        if IsDeepScanRunning(DeepScanRun) then
            exit(CopyStr(RunningLbl, 1, 30));

        exit(CopyStr(UnknownLbl, 1, 30));
    end;

    local procedure GetResultStyle(): Text[30]
    var
        DeepScanRun: Record "DH Deep Scan Run";
    begin
        if Rec."Scan Type" = Rec."Scan Type"::Quick then
            exit('Favorable');

        if not FindDeepScanRun(DeepScanRun) then
            exit('Standard');

        if LowerCase(DeepScanRun."Backend Status") = 'rejected' then
            exit('Unfavorable');

        if (DeepScanRun.Status = DeepScanRun.Status::Completed) and
           (DeepScanRun."Backend Sync Status" <> DeepScanRun."Backend Sync Status"::Synchronized)
        then
            exit('Ambiguous');

        if IsDeepScanCompleted(DeepScanRun) then
            exit('Favorable');

        if IsDeepScanFailed(DeepScanRun) then
            exit('Unfavorable');

        if IsDeepScanRunning(DeepScanRun) then
            exit('Ambiguous');

        exit('Standard');
    end;

    local procedure GetRatingText(RatingValue: Code[20]): Text[30]
    begin
        case LowerCase(Format(RatingValue)) of
            'good', 'excellent':
                exit(CopyStr(GoodLbl, 1, 30));
            'medium', 'moderate', 'warning', 'high':
                exit(CopyStr(MediumLbl, 1, 30));
            'critical':
                exit(CopyStr(CriticalLbl, 1, 30));
        end;

        if RatingValue = '' then
            exit(CopyStr(UnknownLbl, 1, 30));

        exit(CopyStr(UnknownLbl, 1, 30));
    end;

    local procedure GetRatingStyle(RatingValue: Code[20]): Text[30]
    begin
        case LowerCase(Format(RatingValue)) of
            'good', 'excellent':
                exit('Favorable');
            'medium', 'moderate', 'warning', 'high':
                exit('Ambiguous');
            'critical':
                exit('Unfavorable');
        end;

        exit('Standard');
    end;

    local procedure FindDeepScanRun(var DeepScanRun: Record "DH Deep Scan Run"): Boolean
    begin
        if Rec.GetDisplayRunId() = '' then
            exit(false);

        DeepScanRun.Reset();
        DeepScanRun.SetRange("Run ID", Rec.GetDisplayRunId());
        exit(DeepScanRun.FindFirst());
    end;

    local procedure IsDeepScanCompleted(var DeepScanRun: Record "DH Deep Scan Run"): Boolean
    begin
        if DeepScanRun.Status = DeepScanRun.Status::Completed then
            exit(true);

        case LowerCase(DeepScanRun."Backend Status") of
            'completed', 'completed_with_warnings':
                exit(true);
        end;

        exit(DeepScanRun."Finished At" <> 0DT);
    end;

    local procedure IsDeepScanRunning(var DeepScanRun: Record "DH Deep Scan Run"): Boolean
    begin
        if DeepScanRun.Status in [DeepScanRun.Status::Queued, DeepScanRun.Status::Running] then
            exit(true);

        case LowerCase(DeepScanRun."Backend Status") of
            'queued', 'preparing', 'running', 'finalizing':
                exit(true);
        end;

        exit(false);
    end;

    local procedure HasMonitoringRunMarker(var DeepScanRun: Record "DH Deep Scan Run"): Boolean
    var
        RecentEvents: Text;
        ScanMode: Text;
    begin
        ScanMode := LowerCase(DeepScanRun."Scan Mode");
        if ScanMode in ['monitoring', 'scheduled'] then
            exit(true);

        RecentEvents := LowerCase(DeepScanRun."Recent Events");
        exit((StrPos(RecentEvents, 'monitoring') > 0) or (StrPos(RecentEvents, 'skipped checks') > 0));
    end;

    local procedure GetTotalDeepScanModules(): Integer
    begin
        exit(10);
    end;

    local procedure IsDeepScanFailed(var DeepScanRun: Record "DH Deep Scan Run"): Boolean
    begin
        if DeepScanRun.Status in [DeepScanRun.Status::Failed, DeepScanRun.Status::Canceled] then
            exit(true);

        case LowerCase(DeepScanRun."Backend Status") of
            'failed', 'error', 'stalled', 'expired', 'cancelled', 'canceled':
                exit(true);
        end;

        exit(false);
    end;

    local procedure HasApiToken(var Setup: Record "DH Setup"): Boolean
    var
        SecretMgt: Codeunit "DH Secret Mgt.";
    begin
        exit(SecretMgt.HasApiToken(Setup));
    end;
}
