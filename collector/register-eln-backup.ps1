#
# Lab Monitor - add the ELN backup status task to an installed Windows collector
#
# Run once, as Administrator, on the machine that runs the lab's ELN backup (the weekly job
# in moffitt-ai-tools, policy/eln-backup/weekly-backup.py, which writes a status file).
# It finds the collector from the "Lab Monitor - Metrics Collection" task, in either form:
# the installer's (install-collector-windows.ps1: cmd /c ...\bin\run-metrics-collector.bat)
# or python.exe running collector.py directly (how atlantis's collector is set up). Then it:
#   1. sets "eln_backup": {"paths": [<status file>]} in the collector's config
#      (with config_tool.py, so the Manager token in that file is left alone);
#   2. installer form: writes bin\run-eln-backup-collector.bat next to the other wrappers,
#      with the same python.exe; direct form: no wrapper, the task runs python.exe itself;
#   3. registers the task "Lab Monitor - ELN Backup Status": collector.py --mode eln_backup,
#      daily at -At, as SYSTEM, with the same python.exe and config as the metrics task;
#   4. shows what the collector reads now (--dry-run), then runs the task once.
#
# Usage (Administrator PowerShell):
#   Set-ExecutionPolicy -ExecutionPolicy Bypass -Scope Process
#   .\register-eln-backup.ps1                                  # defaults below
#   .\register-eln-backup.ps1 -At 08:30 -StatusFile D:\x\status.json
#   .\register-eln-backup.ps1 -Remove                          # take the task away again
#
param(
    [string]$StatusFile = "C:\ProgramData\eln-backup\status.json",
    [string]$At = "07:00",
    [string]$RootDir = "",       # installer form only; default: found from the metrics task
    [switch]$Remove
)
$ErrorActionPreference = "Stop"
$TaskName = "Lab Monitor - ELN Backup Status"

$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "ERROR: run this as Administrator." -ForegroundColor Red
    exit 1
}

if ($Remove) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "[OK] Removed the task '$TaskName'." -ForegroundColor Green
    } else {
        Write-Host "No task '$TaskName' to remove." -ForegroundColor Yellow
    }
    Write-Host "The eln_backup setting in the collector config and any .bat file are left as they are."
    exit 0
}

# --- Find the installed collector from its metrics task --------------------------
$Direct = $false
if (-not $RootDir) {
    $metrics = Get-ScheduledTask -TaskName "Lab Monitor - Metrics Collection" -ErrorAction SilentlyContinue
    if (-not $metrics) {
        Write-Host "ERROR: no 'Lab Monitor - Metrics Collection' task; is the collector installed?" -ForegroundColor Red
        Write-Host "       Or pass -RootDir <the install folder, e.g. E:\Users\lab-monitor>." -ForegroundColor Yellow
        exit 1
    }
    $act = $metrics.Actions | Select-Object -First 1
    $arg = [string]$act.Arguments
    if ($arg -match '"([^"]+\\bin\\run-metrics-collector\.bat)"') {
        # installer form: cmd /c "<root>\bin\run-metrics-collector.bat"
        $RootDir = Split-Path (Split-Path $Matches[1] -Parent) -Parent
    } elseif ($arg -match '^\s*(?:"([^"]*collector\.py)"|(\S*collector\.py))(\s|$)') {
        # direct form: <python.exe> <...>\collector.py --config <file> --mode metrics
        $Direct = $true
        $pyScript = if ($Matches[1]) { $Matches[1] } else { $Matches[2] }
        $PythonExe = ([string]$act.Execute).Trim('"')
        $WorkDir = ([string]$act.WorkingDirectory).Trim('"')
        if (-not [IO.Path]::IsPathRooted($pyScript)) {
            if (-not $WorkDir) { Write-Host "ERROR: the metrics task runs '$pyScript' with no working folder." -ForegroundColor Red; exit 1 }
            $pyScript = Join-Path $WorkDir $pyScript
        }
        $CollectorDir = Split-Path $pyScript -Parent
        if (-not $WorkDir) { $WorkDir = $CollectorDir }
        $cfg = "local\config.json"
        if ($arg -match '--config\s+(?:"([^"]+)"|(\S+))') { $cfg = if ($Matches[1]) { $Matches[1] } else { $Matches[2] } }
        $ConfigFile = if ([IO.Path]::IsPathRooted($cfg)) { $cfg } else { Join-Path $WorkDir $cfg }
    } else {
        Write-Host "ERROR: can't tell how the metrics task runs the collector: $($act.Execute) $arg" -ForegroundColor Red
        Write-Host "       Pass -RootDir <the install folder> for an installer-made collector." -ForegroundColor Yellow
        exit 1
    }
}
if (-not $Direct) {
    $MetricsBat = Join-Path $RootDir "bin\run-metrics-collector.bat"
    if (-not (Test-Path $MetricsBat)) {
        Write-Host "ERROR: $MetricsBat not found." -ForegroundColor Red
        exit 1
    }
    $bat = Get-Content -Raw $MetricsBat
    if ($bat -notmatch 'cd /d "([^"]+)"') { Write-Host "ERROR: no collector folder in $MetricsBat" -ForegroundColor Red; exit 1 }
    $CollectorDir = $Matches[1]
    if ($bat -notmatch '"([^"]+python\.exe)" collector\.py') { Write-Host "ERROR: no python.exe in $MetricsBat" -ForegroundColor Red; exit 1 }
    $PythonExe = $Matches[1]
    $ConfigFile = Join-Path $CollectorDir "local\config.json"
}
$Collector = Join-Path $CollectorDir "collector.py"
foreach ($f in @($Collector, $ConfigFile)) {
    if (-not (Test-Path $f)) { Write-Host "ERROR: $f not found." -ForegroundColor Red; exit 1 }
}
Write-Host "Collector: $CollectorDir"
Write-Host "Config:    $ConfigFile"
Write-Host "Python:    $PythonExe"

if (-not (Test-Path $StatusFile)) {
    Write-Host "NOTE: $StatusFile doesn't exist yet; the weekly backup job writes it." -ForegroundColor Yellow
    Write-Host "      Until then the chip shows 'status file missing'." -ForegroundColor Yellow
}

# --- 1. The collector config --------------------------------------------------
# Python builds the JSON list itself: a JSON argument with quotes in it doesn't survive
# PowerShell's passing to native programs the same way in every PowerShell version.
$setter = "import json, subprocess, sys; sys.exit(subprocess.call([sys.executable, 'config_tool.py', " +
          "'--config', sys.argv[2], 'set', 'eln_backup.paths', json.dumps([sys.argv[1]])]))"
Push-Location $CollectorDir
try {
    & $PythonExe -c $setter $StatusFile $ConfigFile
    if ($LASTEXITCODE -ne 0) { throw "config_tool.py set failed (exit $LASTEXITCODE)" }
} finally { Pop-Location }
Write-Host "[OK] eln_backup.paths set in $ConfigFile" -ForegroundColor Green

# --- 2. How the task runs the collector ---------------------------------------------
if ($Direct) {
    # like the metrics task: python.exe and collector.py, no wrapper
    $action = New-ScheduledTaskAction -Execute $PythonExe `
        -Argument "`"$Collector`" --config `"$ConfigFile`" --mode eln_backup" -WorkingDirectory $CollectorDir
    Write-Host "[OK] No wrapper: the task runs $PythonExe directly, like the metrics task" -ForegroundColor Green
} else {
    $EBat = Join-Path $RootDir "bin\run-eln-backup-collector.bat"
    $EBatContent = @"
@echo off
REM Lab Monitor - ELN Backup Status
REM Written by collector\register-eln-backup.ps1 -- rerun it rather than editing this file.
REM Python: $PythonExe
setlocal
cd /d "$CollectorDir"
"$PythonExe" collector.py --config local\config.json --mode eln_backup
endlocal
"@
    Set-Content -Path $EBat -Value $EBatContent -Encoding ASCII
    Write-Host "[OK] Wrapper: $EBat" -ForegroundColor Green
    $action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$EBat`""
}

# --- 3. The task --------------------------------------------------------------
$trigger  = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Hours 1) -StartWhenAvailable
$system   = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName $TaskName -Description "Lab Monitor: report the ELN backup's status file (daily at $At)" `
    -Action $action -Trigger $trigger -Settings $settings -Principal $system -Force | Out-Null
Write-Host "[OK] Task '$TaskName': daily at $At, as SYSTEM" -ForegroundColor Green

# --- 4. Check -------------------------------------------------------------------
Write-Host ""
Write-Host "What the collector reads now (dry run, nothing sent):" -ForegroundColor Cyan
Push-Location $CollectorDir
try { & $PythonExe collector.py --config $ConfigFile --mode eln_backup --dry-run } finally { Pop-Location }
Write-Host ""
Start-ScheduledTask -TaskName $TaskName
Write-Host "Started the task once; the chip appears on the Dashboard within about 10 minutes." -ForegroundColor Cyan
Write-Host "Change the time later with:  .\register-eln-backup.ps1 -At HH:MM"
