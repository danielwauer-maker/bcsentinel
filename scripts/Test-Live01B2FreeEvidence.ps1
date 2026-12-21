# Run from the checkout containing this script. The source checkout is read-only.
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^[0-9a-fA-F]{40}$')]
    [string]$Commit,

    [string]$RepositoryRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$OutputRoot = [System.IO.Path]::GetTempPath()
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
# Capture stderr in the per-step log and use the explicit process exit code.
$PSNativeCommandUseErrorActionPreference = $false
$source = (Resolve-Path -LiteralPath $RepositoryRoot).Path
$output = (Resolve-Path -LiteralPath $OutputRoot).Path
$sourcePrefix = $source.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
if ($output -eq $source -or $output.StartsWith($sourcePrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'OutputRoot must be outside the source checkout.'
}
$runPath = Join-Path $output ("bcs-live-01b2-" + [Guid]::NewGuid().ToString('N'))
$checkout = Join-Path $runPath 'checkout'
$null = New-Item -ItemType Directory -Path $runPath
$bootstrap = Join-Path $source 'backend\.venv\Scripts\python.exe'
$envNames = @('DATABASE_URL', 'BCSENTINEL_TEST_DATABASE_URL', 'ENV', 'APP_ENV', 'PIP_CACHE_DIR')
$savedEnvironment = @{}
foreach ($name in $envNames) {
    $savedEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
$results = [System.Collections.Generic.List[string]]::new()

function Invoke-Logged {
    param([string]$Name, [string]$Executable, [string[]]$Arguments)
    $logPath = Join-Path $runPath "$Name.log"
    & $Executable @Arguments > $logPath 2>&1
    $code = $LASTEXITCODE
    $results.Add("$Name | exit=$code | $logPath")
    if ($code -ne 0) { throw "$Name failed with exit code $code. Details in $logPath." }
}

$passed = $false
try {
    if (!(Test-Path -LiteralPath $bootstrap -PathType Leaf)) {
        throw 'Missing AGENTS.md interpreter backend\.venv\Scripts\python.exe.'
    }

    $env:ENV = 'test'
    $env:APP_ENV = 'test'
    Remove-Item Env:BCSENTINEL_TEST_DATABASE_URL -ErrorAction SilentlyContinue
    $env:DATABASE_URL = 'sqlite:///' + ((Join-Path $runPath 'isolated.sqlite3').Replace('\', '/'))
    $env:PIP_CACHE_DIR = Join-Path $runPath 'pip-cache'

    Invoke-Logged 'clone' 'git' @('clone', '--no-local', '--no-checkout', '--', $source, $checkout)
    & git -C $checkout cat-file -e "${Commit}^{commit}" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Invoke-Logged 'fetch' 'git' @('-C', $checkout, 'fetch', '--no-tags',
            'https://github.com/danielwauer-maker/bcsentinel.git', $Commit)
    }
    Invoke-Logged 'checkout' 'git' @('-C', $checkout, 'checkout', '--detach', $Commit)
    $actualCommit = (& git -C $checkout rev-parse HEAD).Trim()
    if ($LASTEXITCODE -ne 0 -or $actualCommit -ne $Commit) { throw "Unexpected checkout SHA $actualCommit" }
    $results.Add("Commit $actualCommit")

    $backend = Join-Path $checkout 'backend'
    $venv = Join-Path $backend '.venv'
    Invoke-Logged 'venv' $bootstrap @('-m', 'venv', $venv)
    $python = Join-Path $venv 'Scripts\python.exe'
    Push-Location $backend
    try {
        Invoke-Logged 'dependencies' $python @('-m', 'pip', 'install', '-r', 'requirements.txt')
        Invoke-Logged 'free-v2-contract' $python @('-m', 'pytest', '-c', 'pytest.ini', '-q', '-ra',
            '--junitxml', (Join-Path $runPath 'free-v2-contract.xml'), 'tests/test_free_live_evidence_v2.py')
        Invoke-Logged 'report-and-ingest-regression' $python @('-m', 'pytest', '-c', 'pytest.ini', '-q', '-ra',
            '--junitxml', (Join-Path $runPath 'report-and-ingest-regression.xml'),
            'tests/test_free_live_scoped_grants.py', 'tests/test_free_health_report.py',
            'tests/test_native_full_access.py', 'tests/test_staging_full_v6_projection.py',
            'tests/test_validation_comparison_v2.py', 'tests/test_monitoring_report_mr6.py',
            'tests/test_report_contract_d10.py', 'tests/test_v2_auto_scope_persistence.py',
            'tests/test_scan_expectation_start.py', 'tests/test_partial_check_execution_sync.py')
        foreach ($suite in @('free-v2-contract', 'report-and-ingest-regression')) {
            [xml]$junit = Get-Content -Raw -LiteralPath (Join-Path $runPath "$suite.xml")
            $suiteSummary = $junit.testsuites.testsuite
            $results.Add("$suite | tests=$($suiteSummary.tests) failures=$($suiteSummary.failures) errors=$($suiteSummary.errors) skipped=$($suiteSummary.skipped)")
            if ([int]$suiteSummary.tests -lt 1 -or [int]$suiteSummary.errors -gt 0 -or [int]$suiteSummary.failures -gt 0) {
                throw "$suite did not pass."
            }
            $allowedSkips = if ($suite -eq 'free-v2-contract') { 0 } else { 5 }
            if ([int]$suiteSummary.skipped -ne $allowedSkips) { throw "$suite has an unexpected skip count." }
        }
        $passed = $true
    } finally {
        Pop-Location
    }
} catch {
    $results.Add($_.Exception.Message)
} finally {
    foreach ($name in $envNames) {
        [Environment]::SetEnvironmentVariable($name, $savedEnvironment[$name], 'Process')
    }
    $status = if ($passed) { 'PASS' } else { 'FAIL' }
    @("LIVE-01B.2 Windows acceptance $status", "Requested commit $Commit", "Output $runPath") + $results |
        Set-Content -LiteralPath (Join-Path $runPath 'summary.txt')
    Get-Content -LiteralPath (Join-Path $runPath 'summary.txt')
}

if (!$passed) { exit 1 }
exit 0
