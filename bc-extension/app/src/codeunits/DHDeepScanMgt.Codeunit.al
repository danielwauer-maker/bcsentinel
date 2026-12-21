codeunit 53124 "DH Deep Scan Mgt."
{
    procedure QueueDeepScan(var Setup: Record "DH Setup"): Integer
    begin
        exit(QueueDeepScanInternal(Setup, Enum::"DH Scan Trigger Context"::Manual, true, false, ''));
    end;

    procedure QueueValidationScan(var Setup: Record "DH Setup"): Integer
    begin
        exit(QueueDeepScanInternal(Setup, Enum::"DH Scan Trigger Context"::Manual, true, false, 'validation'));
    end;

    procedure QueueMonitoringScan(var Setup: Record "DH Setup"): Integer
    begin
        exit(QueueDeepScanInternal(Setup, Enum::"DH Scan Trigger Context"::Manual, true, false, 'monitoring'));
    end;

    procedure QueueDeepScanInBackground(var Setup: Record "DH Setup"): Integer
    begin
        exit(QueueDeepScanInternal(Setup, Enum::"DH Scan Trigger Context"::Scheduled, false, false, ''));
    end;

    procedure QueueDeepScanInNewSession(var Setup: Record "DH Setup"): Integer
    begin
        exit(QueueDeepScanInternal(Setup, Enum::"DH Scan Trigger Context"::Scheduled, false, true, ''));
    end;

    procedure QueueDeepScanWithContext(var Setup: Record "DH Setup"; TriggerContext: Enum "DH Scan Trigger Context"): Integer
    begin
        exit(QueueDeepScanInternal(Setup, TriggerContext, TriggerContext = TriggerContext::Manual, false, ''));
    end;

    procedure QueueSandboxQAScan(var Setup: Record "DH Setup"): Integer
    var
        EnvironmentInformation: Codeunit "Environment Information";
        ApiClient: Codeunit "DH API Client";
    begin
        if not EnvironmentInformation.IsSandbox() then
            Error('Sandbox QA Deep Scans are available only in a Business Central sandbox.');
        EnsureLocalScanPreconditions(Setup);
        ApiClient.RefreshLicenseStatus(Setup);
        if not Setup."Sandbox QA Scan Available" then
            Error('No server-authorized Sandbox QA scan grant is available.');
        exit(QueueDeepScanInternal(Setup, Enum::"DH Scan Trigger Context"::Manual, true, false, 'sandbox_qa'));
    end;

    local procedure QueueDeepScanInternal(var Setup: Record "DH Setup"; TriggerContext: Enum "DH Scan Trigger Context"; ShowStartedMessage: Boolean; StartInNewSession: Boolean; RequestedScanMode: Text): Integer
    var
        DeepScanRun: Record "DH Deep Scan Run";
        RunIdMgt: Codeunit "DH Run ID Mgt.";
        ApiClient: Codeunit "DH API Client";
        ScanCheckMgt: Codeunit "DH Scan Check Mgt.";
        EntryNo: Integer;
        TotalModules: Integer;
        ScanStartedMsg: Label 'The data health scan has been started.';
    begin
        EnsureLocalScanPreconditions(Setup);
        TotalModules := Setup.GetEnabledDeepScanModuleCount();
        if TotalModules <= 0 then
            Error(EnableScanModuleErr);

        if not ConfirmManualScanStart(TriggerContext) then
            exit(0);

        RefreshActiveRunsFromBackend(Setup);

        // Resolve legacy callers before recovery so a paid scan cannot resume a Free or QA request.
        if RequestedScanMode = '' then begin
            ApiClient.RefreshLicenseStatus(Setup);
            RequestedScanMode := GetDeepScanMode(Setup, TriggerContext);
        end;

        if FindUnacceptedRun(RequestedScanMode, DeepScanRun) then begin
            StartBackendScanWithRecovery(Setup, DeepScanRun, DeepScanRun."Total Modules");
            if StartInNewSession then
                StartDeepScanSession(DeepScanRun)
            else
                RunDeepScanNow(DeepScanRun);
            if ShowStartedMessage then
                ShowScanResultMessage(DeepScanRun, ScanStartedMsg);
            exit(DeepScanRun."Entry No.");
        end;

        EnsureNoActiveScan();
        case RequestedScanMode of
            'validation':
                begin
                    EnsureDeepScanAllowed(Setup);
                    if Setup."Validation Credits Available" <= 0 then
                        Error(ValidationOrMonitoringRequiredErr);
                end;
            'monitoring':
                begin
                    EnsureDeepScanAllowed(Setup);
                    if not Setup."Can Use Monitoring" then
                        Error(ValidationOrMonitoringRequiredErr);
                end;
            'sandbox_qa':
                begin
                end;
            else
                EnsureDeepScanAllowed(Setup);
        end;

        EntryNo := GetNextRunEntryNo();

        DeepScanRun.Init();
        DeepScanRun."Entry No." := EntryNo;
        DeepScanRun."Run ID" := RunIdMgt.GetNextRunId(Setup);
        DeepScanRun."Client Request ID" := CreateGuid();
        DeepScanRun."Start Request Status" := DeepScanRun."Start Request Status"::Pending;
        DeepScanRun."Backend Sync Status" := DeepScanRun."Backend Sync Status"::NotStarted;
        DeepScanRun.Status := DeepScanRun.Status::Queued;
        DeepScanRun."Requested At" := CurrentDateTime();
        DeepScanRun."Requested By" := CopyStr(UserId(), 1, MaxStrLen(DeepScanRun."Requested By"));
        DeepScanRun."Company Name" := CopyStr(CompanyName(), 1, MaxStrLen(DeepScanRun."Company Name"));
        if RequestedScanMode <> '' then
            DeepScanRun."Scan Mode" := CopyStr(RequestedScanMode, 1, MaxStrLen(DeepScanRun."Scan Mode"))
        else
            DeepScanRun."Scan Mode" := GetDeepScanMode(Setup, TriggerContext);
        DeepScanRun."Headline" := 'Deep scan queued';
        DeepScanRun."Current Module" := 'Preparing';
        DeepScanRun."Progress %" := 0;
        DeepScanRun."Completed Modules" := 0;
        DeepScanRun."Total Modules" := TotalModules;
        DeepScanRun."ETA Text" := 'Pending';
        DeepScanRun."Backend Status" := 'queued';
        DeepScanRun."Current Step" := 'Waiting to start';
        DeepScanRun."Recent Events" := ScanCheckMgt.BuildCheckSelectionEventText(Setup);
        DeepScanRun."Last Heartbeat" := CurrentDateTime();

        DeepScanRun.Insert(true);
        CreateOrUpdateScanHeader(DeepScanRun);
        Commit();

        StartBackendScanWithRecovery(Setup, DeepScanRun, TotalModules);

        TryUpdateBackendQueued(Setup, DeepScanRun);

        Commit();

        if StartInNewSession then
            StartDeepScanSession(DeepScanRun)
        else
            RunDeepScanNow(DeepScanRun);

        if ShowStartedMessage then
            ShowScanResultMessage(DeepScanRun, ScanStartedMsg);

        exit(EntryNo);
    end;

    local procedure QueueDeepScanInternal(var Setup: Record "DH Setup"; TriggerContext: Enum "DH Scan Trigger Context"; ShowStartedMessage: Boolean): Integer
    begin
        exit(QueueDeepScanInternal(Setup, TriggerContext, ShowStartedMessage, false, ''));
    end;

    procedure QueueDataHealthScore(var Setup: Record "DH Setup"): Integer
    var
        DeepScanRun: Record "DH Deep Scan Run";
        RunIdMgt: Codeunit "DH Run ID Mgt.";
        ApiClient: Codeunit "DH API Client";
        ScanCheckMgt: Codeunit "DH Scan Check Mgt.";
        EntryNo: Integer;
        TotalModules: Integer;
        ScanStartedMsg: Label 'The data health scan has been started.';
    begin
        EnsureLocalScanPreconditions(Setup);
        TotalModules := Setup.GetEnabledDeepScanModuleCount();
        if TotalModules <= 0 then
            Error(EnableScanModuleErr);

        if not ConfirmManualScanStart(Enum::"DH Scan Trigger Context"::Manual) then
            exit(0);

        RefreshActiveRunsFromBackend(Setup);

        if FindUnacceptedRun('data_health_score', DeepScanRun) then begin
            StartBackendScanWithRecovery(Setup, DeepScanRun, DeepScanRun."Total Modules");
            RunDeepScanNow(DeepScanRun);
            ShowScanResultMessage(DeepScanRun, ScanStartedMsg);
            exit(DeepScanRun."Entry No.");
        end;

        EnsureNoActiveScan();
        ApiClient.RefreshLicenseStatus(Setup);
        if not Setup."Can Run Data Health Score" or Setup."Free Assessment Used" then
            Error(FreeScanUnavailableErr);

        EntryNo := GetNextRunEntryNo();

        DeepScanRun.Init();
        DeepScanRun."Entry No." := EntryNo;
        DeepScanRun."Run ID" := RunIdMgt.GetNextRunId(Setup);
        DeepScanRun."Client Request ID" := CreateGuid();
        DeepScanRun."Start Request Status" := DeepScanRun."Start Request Status"::Pending;
        DeepScanRun."Backend Sync Status" := DeepScanRun."Backend Sync Status"::NotStarted;
        DeepScanRun.Status := DeepScanRun.Status::Queued;
        DeepScanRun."Requested At" := CurrentDateTime();
        DeepScanRun."Requested By" := CopyStr(UserId(), 1, MaxStrLen(DeepScanRun."Requested By"));
        DeepScanRun."Company Name" := CopyStr(CompanyName(), 1, MaxStrLen(DeepScanRun."Company Name"));
        DeepScanRun."Scan Mode" := 'data_health_score';
        DeepScanRun."Headline" := 'Data Health Score queued';
        DeepScanRun."Current Module" := 'Preparing';
        DeepScanRun."Progress %" := 0;
        DeepScanRun."Completed Modules" := 0;
        DeepScanRun."Total Modules" := TotalModules;
        DeepScanRun."ETA Text" := 'Pending';
        DeepScanRun."Backend Status" := 'queued';
        DeepScanRun."Current Step" := 'Waiting to start';
        DeepScanRun."Recent Events" := ScanCheckMgt.BuildCheckSelectionEventText(Setup);
        DeepScanRun."Last Heartbeat" := CurrentDateTime();

        DeepScanRun.Insert(true);
        CreateOrUpdateScanHeader(DeepScanRun);
        Commit();

        StartBackendScanWithRecovery(Setup, DeepScanRun, TotalModules);
        TryUpdateBackendQueued(Setup, DeepScanRun);
        Commit();

        RunDeepScanNow(DeepScanRun);
        ShowScanResultMessage(DeepScanRun, ScanStartedMsg);
        exit(EntryNo);
    end;

    local procedure TryUpdateBackendQueued(var Setup: Record "DH Setup"; var DeepScanRun: Record "DH Deep Scan Run")
    begin
        if not SendBackendQueued(Setup, DeepScanRun) then;
    end;

    [TryFunction]
    local procedure SendBackendQueued(var Setup: Record "DH Setup"; var DeepScanRun: Record "DH Deep Scan Run")
    var
        ApiClient: Codeunit "DH API Client";
    begin
        ApiClient.UpdateScanProgress(Setup, DeepScanRun, 'queued', 'Waiting to start', 'Scan queued');
        DeepScanRun.Modify(true);
    end;

    local procedure RunDeepScanNow(var DeepScanRun: Record "DH Deep Scan Run")
    var
        DeepScanFailure: Codeunit "DH Deep Scan Failure";
        FailureText: Text;
    begin
        if TryRunDeepScan(DeepScanRun) then
            exit;

        FailureText := GetLastErrorText();
        if FailureText = '' then
            FailureText := 'The scan stopped because of an unexpected processing error.';
        DeepScanFailure.MarkRunAsFailed(DeepScanRun, FailureText);
        Error(FailureText);
    end;

    local procedure StartDeepScanSession(var DeepScanRun: Record "DH Deep Scan Run")
    var
        DeepScanFailure: Codeunit "DH Deep Scan Failure";
        SessionId: Integer;
    begin
        if Session.StartSession(SessionId, Codeunit::"DH Deep Scan Runner", CompanyName(), DeepScanRun) then
            exit;

        DeepScanFailure.MarkRunAsFailed(DeepScanRun, BackgroundSessionStartErr);
        Error(BackgroundSessionStartErr);
    end;

    local procedure RefreshActiveRunsFromBackend(var Setup: Record "DH Setup")
    var
        DeepScanRun: Record "DH Deep Scan Run";
        DeepScanFailure: Codeunit "DH Deep Scan Failure";
    begin
        DeepScanRun.SetRange(Status, DeepScanRun.Status::Failed);
        DeepScanRun.SetRange("Backend Sync Status", DeepScanRun."Backend Sync Status"::RetryRequired);
        if DeepScanRun.FindSet(true) then
            repeat
                DeepScanFailure.RetryFailedEvidence(DeepScanRun);
            until DeepScanRun.Next() = 0;
        DeepScanRun.Reset();
        DeepScanRun.SetFilter(Status, '%1|%2', DeepScanRun.Status::Queued, DeepScanRun.Status::Running);
        if not DeepScanRun.FindSet(true) then
            exit;

        repeat
            if TryRefreshActiveRunFromBackend(Setup, DeepScanRun) then
                Commit();
        until DeepScanRun.Next() = 0;
    end;

    [TryFunction]
    local procedure TryRefreshActiveRunFromBackend(var Setup: Record "DH Setup"; var DeepScanRun: Record "DH Deep Scan Run")
    var
        ApiClient: Codeunit "DH API Client";
    begin
        ApiClient.RefreshScanStatus(Setup, DeepScanRun);
    end;

    [TryFunction]
    local procedure TryRunDeepScan(var DeepScanRun: Record "DH Deep Scan Run")
    var
        DeepScanRunner: Codeunit "DH Deep Scan Runner";
    begin
        DeepScanRunner.RunSynchronously(DeepScanRun);
    end;

    local procedure StartBackendScanWithRecovery(var Setup: Record "DH Setup"; var DeepScanRun: Record "DH Deep Scan Run"; TotalModules: Integer)
    var
        StartFailedErr: Label 'The scan start could not be confirmed. Retry the same scan from the start action. The existing request ID will be reused. Details: %1';
        StartUnexpectedErr: Label 'The scan start could not be confirmed because of an unexpected error. Retry the same scan.';
        ErrorText: Text;
        StartAccepted: Boolean;
        TerminalFailure: Boolean;
        ScanCheckMgt: Codeunit "DH Scan Check Mgt.";
    begin
        // Persist before the network request: a timeout or client restart must
        // reuse the original declaration rather than current mutable settings.
        if DeepScanRun.GetStartExpectationText() = '' then
            DeepScanRun.SetStartExpectationOnce(ScanCheckMgt.BuildStartExpectation(Setup));
        DeepScanRun."Start Attempt Count" += 1;
        DeepScanRun."Last Start Attempt" := CurrentDateTime();
        DeepScanRun."Start Request Status" := DeepScanRun."Start Request Status"::Pending;
        DeepScanRun.Modify(true);
        Commit();

        if not TrySendBackendScanStart(Setup, DeepScanRun, TotalModules, StartAccepted, TerminalFailure, ErrorText) then begin
            ErrorText := CopyStr(GetLastErrorText(), 1, MaxStrLen(DeepScanRun."Error Message"));
            if ErrorText = '' then
                ErrorText := StartUnexpectedErr;
            MarkStartAsRetryRequired(DeepScanRun, ErrorText);
            Error(StartFailedErr, ErrorText);
        end;

        if not StartAccepted then begin
            ErrorText := CopyStr(ErrorText, 1, MaxStrLen(DeepScanRun."Error Message"));
            if TerminalFailure then begin
                MarkStartAsRejected(DeepScanRun, ErrorText);
                Error(ErrorText);
            end;
            MarkStartAsRetryRequired(DeepScanRun, ErrorText);
            Error(StartFailedErr, ErrorText);
        end;

        DeepScanRun.Get(DeepScanRun."Entry No.");
        DeepScanRun."Start Request Status" := DeepScanRun."Start Request Status"::Accepted;
        DeepScanRun."Backend Sync Status" := DeepScanRun."Backend Sync Status"::Pending;
        DeepScanRun."Backend Sync Error" := '';
        DeepScanRun."Backend Run Id" := DeepScanRun."Run ID";
        DeepScanRun."Error Message" := '';
        DeepScanRun.Modify(true);
        Commit();
    end;

    local procedure ShowScanResultMessage(var DeepScanRun: Record "DH Deep Scan Run"; ScanStartedMsg: Text)
    begin
        DeepScanRun.Get(DeepScanRun."Entry No.");
        if DeepScanRun."Backend Sync Status" in [DeepScanRun."Backend Sync Status"::Failed, DeepScanRun."Backend Sync Status"::RetryRequired] then begin
            if DeepScanRun."Backend Sync Error" <> '' then
                Message(DeepScanRun."Backend Sync Error");
            exit;
        end;
        Message(ScanStartedMsg);
    end;

    [TryFunction]
    local procedure TrySendBackendScanStart(var Setup: Record "DH Setup"; var DeepScanRun: Record "DH Deep Scan Run"; TotalModules: Integer; var StartAccepted: Boolean; var TerminalFailure: Boolean; var ErrorText: Text)
    var
        ApiClient: Codeunit "DH API Client";
    begin
        StartAccepted := ApiClient.TryStartDeepScan(Setup, DeepScanRun, TotalModules, ErrorText, TerminalFailure);
    end;

    local procedure MarkStartAsRetryRequired(var DeepScanRun: Record "DH Deep Scan Run"; ErrorText: Text)
    begin
        DeepScanRun.Get(DeepScanRun."Entry No.");
        DeepScanRun."Start Request Status" := DeepScanRun."Start Request Status"::RetryRequired;
        DeepScanRun."Error Message" := CopyStr(ErrorText, 1, MaxStrLen(DeepScanRun."Error Message"));
        DeepScanRun.Modify(true);
        Commit();
    end;

    local procedure MarkStartAsRejected(var DeepScanRun: Record "DH Deep Scan Run"; ErrorText: Text)
    var
        StartRejectedLbl: Label 'Scan start rejected';
    begin
        DeepScanRun.Get(DeepScanRun."Entry No.");
        DeepScanRun."Start Request Status" := DeepScanRun."Start Request Status"::Rejected;
        DeepScanRun.Status := DeepScanRun.Status::Failed;
        DeepScanRun."Finished At" := CurrentDateTime();
        DeepScanRun.Headline := StartRejectedLbl;
        DeepScanRun."Current Module" := '';
        DeepScanRun."Current Step" := StartRejectedLbl;
        DeepScanRun."Backend Status" := 'rejected';
        DeepScanRun."ETA Text" := 'Stopped';
        Clear(DeepScanRun."Last Heartbeat");
        DeepScanRun."Error Message" := CopyStr(ErrorText, 1, MaxStrLen(DeepScanRun."Error Message"));
        DeepScanRun.Modify(true);
        CreateOrUpdateScanHeader(DeepScanRun);
        Commit();
    end;

    local procedure FindUnacceptedRun(ScanMode: Text; var DeepScanRun: Record "DH Deep Scan Run"): Boolean
    var
        EmptyGuid: Guid;
    begin
        DeepScanRun.Reset();
        if ScanMode = '' then
            exit(false);
        DeepScanRun.SetRange("Scan Mode", ScanMode);
        DeepScanRun.SetFilter("Client Request ID", '<>%1', EmptyGuid);
        DeepScanRun.SetFilter("Start Request Status", '%1|%2', DeepScanRun."Start Request Status"::Pending, DeepScanRun."Start Request Status"::RetryRequired);
        exit(DeepScanRun.FindLast());
    end;

    local procedure CreateOrUpdateScanHeader(var DeepScanRun: Record "DH Deep Scan Run")
    var
        ScanHeader: Record "DH Scan Header";
    begin
        ScanHeader.Reset();
        ScanHeader.SetRange("Scan Type", ScanHeader."Scan Type"::Deep);
        ScanHeader.SetRange("Run ID", DeepScanRun."Run ID");

        if not ScanHeader.FindFirst() then begin
            ScanHeader.Reset();
            ScanHeader.SetRange("Scan Type", ScanHeader."Scan Type"::Deep);
            ScanHeader.SetRange("Backend Scan Id", DeepScanRun."Run ID");

            if not ScanHeader.FindFirst() then begin
                ScanHeader.Init();
                ScanHeader."Entry No." := GetNextHeaderEntryNo();
                ScanHeader."Scan Type" := ScanHeader."Scan Type"::Deep;
                ScanHeader."Run ID" := DeepScanRun."Run ID";
                ScanHeader."Backend Scan Id" := DeepScanRun."Run ID";
                ScanHeader.Insert(true);
            end;
        end;

        if ScanHeader."Run ID" = '' then
            ScanHeader."Run ID" := DeepScanRun."Run ID";

        if ScanHeader."Backend Scan Id" = '' then
            ScanHeader."Backend Scan Id" := DeepScanRun."Run ID";

        ScanHeader."Scan DateTime" := DeepScanRun."Requested At";
        ScanHeader."Data Score" := DeepScanRun."Deep Score";
        ScanHeader."Checks Count" := DeepScanRun."Checks Count";
        ScanHeader."Issues Count" := DeepScanRun."Issues Count";
        ScanHeader."Affected Records" := DeepScanRun."Affected Records";
        ScanHeader."System Score" := DeepScanRun."System Score";
        ScanHeader."Finance Score" := DeepScanRun."Finance Score";
        ScanHeader."Sales Score" := DeepScanRun."Sales Score";
        ScanHeader."Purchasing Score" := DeepScanRun."Purchasing Score";
        ScanHeader."Inventory Score" := DeepScanRun."Inventory Score";
        ScanHeader."CRM Score" := DeepScanRun."CRM Score";
        ScanHeader."Manufacturing Score" := DeepScanRun."Manufacturing Score";
        ScanHeader."Service Score" := DeepScanRun."Service Score";
        ScanHeader."Jobs Score" := DeepScanRun."Jobs Score";
        ScanHeader."HR Score" := DeepScanRun."HR Score";
        ScanHeader."Estimated Loss (EUR)" := DeepScanRun."Estimated Loss (EUR)";
        ScanHeader."Potential Saving (EUR)" := DeepScanRun."Potential Saving (EUR)";
        ScanHeader."Est. Loss" := DeepScanRun."Estimated Loss (EUR)";
        ScanHeader."Potential Saving" := DeepScanRun."Potential Saving (EUR)";
        ScanHeader."Total Records" := DeepScanRun."Total Records";
        ScanHeader."Est. Premium Price" := DeepScanRun."Est. Premium Price";
        ScanHeader."ROI" := DeepScanRun."ROI";
        ScanHeader."Headline" := CopyStr(DeepScanRun."Headline", 1, MaxStrLen(ScanHeader."Headline"));
        ScanHeader."Rating" := CopyStr(DeepScanRun."Rating", 1, MaxStrLen(ScanHeader."Rating"));

        ScanHeader.Modify(true);
    end;

    local procedure GetNextHeaderEntryNo(): Integer
    var
        ScanHeader: Record "DH Scan Header";
    begin
        if ScanHeader.FindLast() then
            exit(ScanHeader."Entry No." + 1);

        exit(1);
    end;

    local procedure EnsureDeepScanAllowed(var Setup: Record "DH Setup")
    var
        ApiClient: Codeunit "DH API Client";
    begin
        EnsureLocalScanPreconditions(Setup);
        ApiClient.RefreshLicenseStatus(Setup);

        if not Setup."Can Run Deep Scan" then
            Error(ValidationOrMonitoringRequiredErr);
    end;

    local procedure EnsureLocalScanPreconditions(var Setup: Record "DH Setup")
    begin
        if Setup."API Base URL" = '' then
            Error(ConfigureApiBaseUrlErr);

        if Setup."Tenant ID" = '' then
            Error(RegisterTenantErr);
    end;

    local procedure ConfirmManualScanStart(TriggerContext: Enum "DH Scan Trigger Context"): Boolean
    begin
        if TriggerContext <> TriggerContext::Manual then
            exit(true);

        exit(Confirm(ScanStartConfirmationQst, false));
    end;

    local procedure EnsureNoActiveScan()
    var
        DeepScanRun: Record "DH Deep Scan Run";
    begin
        DeepScanRun.Reset();
        DeepScanRun.SetFilter(Status, '%1|%2', DeepScanRun.Status::Queued, DeepScanRun.Status::Running);
        if DeepScanRun.FindFirst() then
            Error(ScanAlreadyRunningErr);
    end;

    local procedure GetDeepScanMode(var Setup: Record "DH Setup"; TriggerContext: Enum "DH Scan Trigger Context"): Text[30]
    var
        AccessModel: Text;
    begin
        if TriggerContext in [TriggerContext::Scheduled, TriggerContext::Monitoring] then
            exit('monitoring');

        if Setup."Monitoring Active" then
            exit('monitoring');
        if Setup."Validation Credits Available" > 0 then
            exit('validation');

        AccessModel := LowerCase(Setup."Product Access Model");
        case AccessModel of
            'validation', 'validation_scan':
                exit('validation');
            'monitoring', 'subscription':
                exit('monitoring');
        end;

        exit('validation');
    end;

    local procedure GetNextRunEntryNo(): Integer
    var
        DeepScanRun: Record "DH Deep Scan Run";
    begin
        if DeepScanRun.FindLast() then
            exit(DeepScanRun."Entry No." + 1);

        exit(1);
    end;

    var
        FreeScanUnavailableErr: Label 'The free Data Health Score is no longer available.';
        ConfigureApiBaseUrlErr: Label 'Configure the API Base URL first.';
        EnableScanModuleErr: Label 'Enable at least one scan module on the BCSentinel setup page.';
        RegisterTenantErr: Label 'Register the tenant first.';
        ValidationOrMonitoringRequiredErr: Label 'A new scan requires a Validation Check or active Monitoring.';
        ScanAlreadyRunningErr: Label 'A scan is already running. Please wait until the current scan has finished.';
        ScanStartConfirmationQst: Label 'Start scan\Do you want to start the complete data health scan now?\The scan analyzes all relevant company data and may take some time depending on the data volume.';
        BackgroundSessionStartErr: Label 'The scan was accepted, but the Business Central background session could not be started. Retry the scan from the start action.';

}
