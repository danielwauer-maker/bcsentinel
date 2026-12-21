page 53349 "DH Full Archive Findings"
{
    PageType = List;
    SourceTable = "DH Deep Scan Finding";
    SourceTableTemporary = true;
    ApplicationArea = All;
    UsageCategory = None;
    Caption = 'Full Assessment Findings';
    Editable = false;
    InsertAllowed = false;
    ModifyAllowed = false;
    DeleteAllowed = false;

    layout
    {
        area(Content)
        {
            repeater(Findings)
            {
                field(Category; Rec.Category) { ApplicationArea = All; }
                field("Issue Code"; Rec."Issue Code") { ApplicationArea = All; }
                field(Title; Rec.Title) { ApplicationArea = All; }
                field(Severity; Rec.Severity) { ApplicationArea = All; }
                field("Affected Count"; Rec."Affected Count") { ApplicationArea = All; }
                field("Estimated Impact (EUR)"; Rec."Estimated Impact (EUR)")
                {
                    ApplicationArea = All;
                    Caption = 'Modeled Impact (EUR)';
                }
                field("Recommendation Preview"; Rec."Recommendation Preview") { ApplicationArea = All; }
            }
        }
    }

    actions
    {
        area(Processing)
        {
            action(RefreshFindings)
            {
                ApplicationArea = All;
                Caption = 'Refresh Findings';
                Image = Refresh;
                trigger OnAction()
                begin
                    ReloadFindings();
                    CurrPage.Update(false);
                end;
            }
        }
    }

    trigger OnOpenPage()
    begin
        ReloadFindings();
    end;

    trigger OnAfterGetCurrRecord()
    var
        AccessGuard: Codeunit "DH Access Guard";
    begin
        if not AccessGuard.HasFreshFullOrMonitoringAccess() then begin
            Rec.Reset();
            Rec.DeleteAll();
            CurrPage.Close();
        end;
    end;

    procedure SetScanId(Value: Code[50])
    begin
        ScanId := Value;
    end;

    local procedure ReloadFindings()
    var
        Links: Codeunit "DH Report Link Mgt.";
        AccessGuard: Codeunit "DH Access Guard";
        Findings: JsonArray;
        Item: JsonToken;
        Finding: JsonObject;
        Value: JsonToken;
        EntryNo: Integer;
    begin
        Rec.Reset();
        Rec.DeleteAll();
        AccessGuard.RefreshAccessSnapshot();
        if not AccessGuard.HasFreshFullOrMonitoringAccess() then
            Error('Active Full Assessment access is required.');
        Links.LoadFullFindings(ScanId, Findings);
        foreach Item in Findings do begin
            Finding := Item.AsObject();
            EntryNo += 1;
            Rec.Init();
            Rec."Entry No." := EntryNo;
            Rec."Issue Code" := CopyStr(RequiredText(Finding, 'code'), 1, MaxStrLen(Rec."Issue Code"));
            Rec.Category := CopyStr(RequiredText(Finding, 'category'), 1, MaxStrLen(Rec.Category));
            Rec.Title := CopyStr(RequiredText(Finding, 'title'), 1, MaxStrLen(Rec.Title));
            Rec.Severity := CopyStr(RequiredText(Finding, 'severity'), 1, MaxStrLen(Rec.Severity));
            Rec."Recommendation Preview" := CopyStr(RequiredText(Finding, 'recommendation'), 1, MaxStrLen(Rec."Recommendation Preview"));
            if not Finding.Get('affected_count', Value) then
                Error('Full Findings affected count missing.');
            Rec."Affected Count" := Value.AsValue().AsInteger();
            if not Finding.Get('estimated_impact_eur', Value) then
                Error('Full Findings impact missing.');
            Rec."Estimated Impact (EUR)" := Value.AsValue().AsDecimal();
            Rec.Insert();
        end;
    end;

    local procedure RequiredText(Finding: JsonObject; JsonFieldName: Text): Text
    var
        Value: JsonToken;
    begin
        if not Finding.Get(JsonFieldName, Value) then
            Error('Full Findings field missing: %1.', JsonFieldName);
        exit(Value.AsValue().AsText());
    end;

    var
        ScanId: Code[50];
}
