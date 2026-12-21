# Registers a per-user Windows logon task that runs the Coworker scheduler with no window,
# so scheduled pulls, update watches, reports and audits keep running when the app is closed.
#
#   .\scripts\install-background-service.ps1            # install (or update) and start now
#   .\scripts\install-background-service.ps1 -Uninstall # stop and remove
#
# It runs as YOU (no admin needed) and uses the desktop app's data folder so both share one schedule.
param(
    [switch]$Uninstall,
    [string]$DataDir = (Join-Path $env:APPDATA "com.coworker.local")
)

$TaskName = "CoworkerScheduler"
$RepoRoot = Split-Path -Parent $PSScriptRoot

if ($Uninstall) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed scheduled task '$TaskName'."
    return
}

$PythonW = Join-Path $RepoRoot ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $PythonW)) {
    throw "Missing $PythonW - run 'uv sync' in $RepoRoot first."
}
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null

# cmd /c lets us set the data-dir env var for just this process; pythonw keeps it windowless.
$Command = "/c set COWORKER_APP_DATA_DIR=$DataDir&& `"$PythonW`" -m coworker.scheduler_service"
$Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument $Command -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings `
    -Description "Coworker background scheduler (pull / watch / report / audit)" -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "Installed and started '$TaskName'. Data folder: $DataDir"
Write-Host "Secrets (SMTP password, GITHUB_TOKEN) are read from $RepoRoot\.env"
