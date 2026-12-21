codeunit 53145 "DH Run ID Mgt."
{
    Permissions = tabledata "DH Setup" = RM;

    procedure GetNextRunId(var Setup: Record "DH Setup"): Code[50]
    var
        RunDate: Date;
        NextCounter: Integer;
        CounterText: Text;
        UniqueSuffix: Text;
    begin
        RunDate := Today();

        if Setup."Primary Key" = '' then begin
            Setup.Init();
            Setup."Primary Key" := 'SETUP';
            Setup.Insert(true);
        end else
            if not Setup.Get(Setup."Primary Key") then
                Setup.Get('SETUP');

        if Setup."Last Run ID Date" <> RunDate then begin
            Setup."Last Run ID Date" := RunDate;
            Setup."Last Run ID Counter" := 0;
        end;

        NextCounter := Setup."Last Run ID Counter" + 1;
        Setup."Last Run ID Counter" := NextCounter;
        Setup.Modify(true);

        CounterText := PadLeft(Format(NextCounter), 6, '0');
        UniqueSuffix := DelChr(LowerCase(Format(CreateGuid())), '=', '{}-');
        exit(CopyStr(
            'RUN_' + Format(RunDate, 0, '<Year4><Month,2><Day,2>') + '_' + CounterText + '_' + CopyStr(UniqueSuffix, 1, 29),
            1,
            50));
    end;

    procedure FormatCustomerScanId(TechnicalId: Code[50]): Text[50]
    var
        Counter: Integer;
        CounterText: Text;
    begin
        // Existing generated IDs already contain a date and a daily sequence.
        // Never change the technical identifier used by existing callers.
        if (StrLen(TechnicalId) <> 49) or (CopyStr(TechnicalId, 1, 4) <> 'RUN_') then
            exit(TechnicalId);
        if (CopyStr(TechnicalId, 13, 1) <> '_') or (CopyStr(TechnicalId, 20, 1) <> '_') then
            exit(TechnicalId);
        if DelChr(CopyStr(TechnicalId, 5, 8), '=', '0123456789') <> '' then
            exit(TechnicalId);
        if DelChr(CopyStr(TechnicalId, 14, 6), '=', '0123456789') <> '' then
            exit(TechnicalId);
        if DelChr(CopyStr(TechnicalId, 21, 29), '=', '0123456789ABCDEFabcdef') <> '' then
            exit(TechnicalId);
        if not Evaluate(Counter, CopyStr(TechnicalId, 14, 6)) then
            exit(TechnicalId);
        if Counter < 1 then
            exit(TechnicalId);
        CounterText := Format(Counter, 0, 9);
        while StrLen(CounterText) < 3 do
            CounterText := '0' + CounterText;
        exit(CopyStr(TechnicalId, 1, 13) + CounterText);
    end;

    local procedure PadLeft(Value: Text; TargetLength: Integer; PadChar: Text[1]): Text
    begin
        while StrLen(Value) < TargetLength do
            Value := PadChar + Value;

        exit(Value);
    end;
}
