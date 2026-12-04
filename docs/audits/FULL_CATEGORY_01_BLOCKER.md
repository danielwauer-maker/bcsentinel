# FULL-CATEGORY-01 – Voranalyse und Blockierung

Basis: `8c91473dbbdad9bace5594795a250c0cd03e8a54`. Der Audit-Commit
`702c0544ad141427df520ae5c06f99fb75bb673e` ist lokal verfügbar.

## Historische Reports

`backend/app/services/report_archive_service.py` gibt ein vorhandenes Full-Archiv
unverändert zurück; der BC-native Renderer liest dessen Payload und prüft den
Hash (`backend/app/routers/report_render_data.py`). Ein historischer Scan ohne
Archiv wird bei der ersten Archivierung dagegen mit der aktuellen Projektion
ausgewertet. Die Legacy-Endpunkte in `backend/app/routers/reports.py` und
`backend/app/routers/report_legacy_family.py` rufen den Report-Builder direkt auf,
auch wenn bereits ein Archiv vorhanden ist. Die Archivexistenz belegt daher weder,
dass ein Report zuvor auf einem Legacy-Pfad ausgestellt wurde, noch dass dessen
erneuter Abruf dieselben Werte liefert.

Eine globale Änderung von `_apply_confirmed_scope` könnte historische Legacy-
Abrufe rückwirkend verändern. Für den vom Auftrag verlangten Schutz bereits
ausgestellter Reports fehlt damit eine zuverlässig nachgewiesene Unterscheidung.
Kein Mapping wurde in die Runtime eingebaut. Ein versionierter Ausgabevertrag
oder ein anderer ausdrücklich freigegebener Umgang mit historischen Legacy-
Ausgaben ist vor einer sicheren Integration zu klären. Die bestätigten Scope-
Scores und gespeicherten Scans wurden nicht geändert.

## Stand der Untersuchung

Die AL-Registry enthält 199 `AddCheck`-Aufrufe; das allein belegt keine 199
tatsächlich ausgeführten Checks. Die vollständige fachliche Matrix und der
Abgleich aller Ausführungspfade stehen noch aus. Die sechs genannten ITEM-Checks
und acht VENDOR-Checks sind in der Registry und im Runner vorhanden. Die zwei
LEDGER-Checks sind ebenfalls vorhanden; ihre endgültige fachliche Zuordnung ist
noch nicht abgeschlossen. Ein pauschaler Kategorie-Fallback wäre für Custom-
Checks nicht sicher.

Das benutzerseitig mitgeteilte DEV-Audit nennt 95 gegenüber 79 Findings und
60.243,32 EUR gegenüber 55.017,20 EUR. Diese Werte wurden hier nicht durch eine
Datenbankabfrage oder einen synthetischen Test unabhängig verifiziert. Bei einer
korrigierten Live-Projektion könnten Count und Impact historischer Scans steigen;
der bestätigte Full-Score muss unverändert bleiben. Archivierte Payloads werden
durch den jetzigen Code nicht neu berechnet.

## Prüfstatus

Keine Implementierung und keine Regressionstests. Der im Repository vorgeschriebene
Interpreter `backend/.venv/Scripts/python.exe` ist in dieser Linux-Umgebung nicht
vorhanden. `git diff --check` ist vor Abschluss erneut auszuführen. Keine Runtime-
Abnahme, kein Deployment und keine Datenbankänderung.
