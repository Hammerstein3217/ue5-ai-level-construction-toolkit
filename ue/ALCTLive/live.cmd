@echo off
setlocal
if not defined ALCT_UE_ROOT set "ALCT_UE_ROOT=%ProgramFiles%\Epic Games\UE_5.8"
set "ALCT_LIVE_PY=%ALCT_UE_ROOT%\Engine\Binaries\ThirdParty\Python3\Win64\python.exe"
if not exist "%ALCT_LIVE_PY%" (
    echo Set ALCT_UE_ROOT to your UE installation or run live.py with Python 3.10+. 1>&2
    exit /b 1
)
"%ALCT_LIVE_PY%" -X utf8 "%~dp0live.py" %*
exit /b %errorlevel%
