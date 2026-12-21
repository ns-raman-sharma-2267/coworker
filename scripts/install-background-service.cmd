@echo off
rem Registers a per-user Windows logon task that runs the Coworker scheduler with no window,
rem so scheduled pulls, update watches, reports and audits keep running when the app is closed.
rem
rem   scripts\install-background-service.cmd                 install (or update) and start now
rem   scripts\install-background-service.cmd uninstall       stop and remove
rem   scripts\install-background-service.cmd install "D:\my\data"   custom data folder
rem
rem Runs as YOU (no admin needed) and uses the desktop app's data folder so both share one schedule.
setlocal EnableExtensions

set "TASK=CoworkerScheduler"
set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=install"
if /i "%ACTION%"=="-Uninstall" set "ACTION=uninstall"
if /i "%ACTION%"=="/uninstall" set "ACTION=uninstall"
if /i "%ACTION%"=="--uninstall" set "ACTION=uninstall"

set "DATA_DIR=%~2"
if "%DATA_DIR%"=="" set "DATA_DIR=%APPDATA%\com.coworker.local"

rem Repo root = parent of this script's folder (strip trailing backslash first).
set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"
for %%I in ("%SCRIPT_DIR%\..") do set "REPO_ROOT=%%~fI"

if /i "%ACTION%"=="uninstall" (
    schtasks /End /TN "%TASK%" >nul 2>&1
    schtasks /Delete /TN "%TASK%" /F >nul 2>&1
    echo Removed scheduled task '%TASK%'.
    exit /b 0
)

set "PYTHONW=%REPO_ROOT%\.venv\Scripts\pythonw.exe"
if not exist "%PYTHONW%" (
    echo Missing %PYTHONW% - run 'uv sync' in %REPO_ROOT% first. 1>&2
    exit /b 1
)
if not exist "%DATA_DIR%" mkdir "%DATA_DIR%"

rem schtasks has no flags for battery/restart/no-time-limit, so register from an XML definition.
set "XML=%TEMP%\coworker-task-%RANDOM%.xml"
> "%XML%" (
    echo ^<?xml version="1.0" encoding="UTF-8"?^>
    echo ^<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task"^>
    echo   ^<RegistrationInfo^>^<Description^>Coworker background scheduler ^(pull / watch / report / audit^)^</Description^>^</RegistrationInfo^>
    echo   ^<Triggers^>^<LogonTrigger^>^<Enabled^>true^</Enabled^>^<UserId^>%USERDOMAIN%\%USERNAME%^</UserId^>^</LogonTrigger^>^</Triggers^>
    echo   ^<Principals^>^<Principal id="Author"^>^<UserId^>%USERDOMAIN%\%USERNAME%^</UserId^>^<LogonType^>InteractiveToken^</LogonType^>^<RunLevel^>LeastPrivilege^</RunLevel^>^</Principal^>^</Principals^>
    echo   ^<Settings^>
    echo     ^<MultipleInstancesPolicy^>IgnoreNew^</MultipleInstancesPolicy^>
    echo     ^<DisallowStartIfOnBatteries^>false^</DisallowStartIfOnBatteries^>
    echo     ^<StopIfGoingOnBatteries^>false^</StopIfGoingOnBatteries^>
    echo     ^<StartWhenAvailable^>true^</StartWhenAvailable^>
    echo     ^<ExecutionTimeLimit^>PT0S^</ExecutionTimeLimit^>
    echo     ^<RestartOnFailure^>^<Interval^>PT5M^</Interval^>^<Count^>3^</Count^>^</RestartOnFailure^>
    echo   ^</Settings^>
    echo   ^<Actions Context="Author"^>^<Exec^>
    echo     ^<Command^>cmd.exe^</Command^>
    echo     ^<Arguments^>/c set COWORKER_APP_DATA_DIR=%DATA_DIR%^&amp;^&amp; "%PYTHONW%" -m coworker.scheduler_service^</Arguments^>
    echo     ^<WorkingDirectory^>%REPO_ROOT%^</WorkingDirectory^>
    echo   ^</Exec^>^</Actions^>
    echo ^</Task^>
)

schtasks /Create /TN "%TASK%" /XML "%XML%" /F
set "RC=%ERRORLEVEL%"
del "%XML%" >nul 2>&1
if not "%RC%"=="0" (
    echo Failed to register '%TASK%' ^(exit %RC%^). 1>&2
    exit /b %RC%
)

schtasks /Run /TN "%TASK%" >nul
echo Installed and started '%TASK%'. Data folder: %DATA_DIR%
echo Secrets (SMTP password, GITHUB_TOKEN) are read from %REPO_ROOT%\.env
endlocal
