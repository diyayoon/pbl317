[CmdletBinding()]
param(
    [Parameter(Position = 0, ValueFromRemainingArguments = $true)]
    [ValidateSet('lint', 'dockerfile-lint', 'test', 'migration-test', 'build', 'smoke')]
    [string[]]$Stages = @()
)

$ErrorActionPreference = 'Stop'

# Pakai Git for Windows Bash secara eksplisit, bukan bash/WSL dari akun lain.
$gitBashCandidates = @(
    (Join-Path $env:ProgramFiles 'Git\bin\bash.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Git\bin\bash.exe')
)

$gitBash = $gitBashCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $gitBash) {
    Write-Error 'Git Bash tidak ditemukan. Instal Git for Windows, lalu buka ulang VS Code.'
    exit 127
}

$drive = $PSScriptRoot.Substring(0, 1).ToLowerInvariant()
$pathAfterDrive = $PSScriptRoot.Substring(2).Replace('\', '/')
$bashRoot = "/$drive$pathAfterDrive"
$stageArgs = if ($Stages.Count -gt 0) { ' ' + ($Stages -join ' ') } else { '' }
$bashCommand = "cd '$bashRoot' && ./albis-ci.sh$stageArgs"

& $gitBash -lc $bashCommand
exit $LASTEXITCODE
