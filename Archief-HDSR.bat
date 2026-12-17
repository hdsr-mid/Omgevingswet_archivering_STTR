@echo off
setlocal enabledelayedexpansion

title Archief HDSR
cd /d "%~dp0"

REM Archives the Waterschapsverordening of HDSR (CVDR707248) per besluit, with
REM every version of its toepasbare regels: code\archief.py with all its steps,
REM into archief\.  Each run adds what is new, so it can be run again at any
REM time; the log is in log\.  Options after the file name go to archief.py:
REM     Archief-HDSR.bat --stappen zoeken,publicaties
set "CONFIG=data\archief_CVDR707248.json"
set "RATE=4"

REM -- Pick a Python: the py launcher if present, else python on PATH --
set "PY=python"
where py >nul 2>&1 && set "PY=py -3"

%PY% --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo   Python is niet gevonden op deze machine.
    echo   Installeer Python 3.12 van https://www.python.org/downloads/ en vink
    echo   "Add python.exe to PATH" aan; start dit bestand daarna opnieuw.
    echo.
    pause
    exit /b 1
)
for /f "delims=" %%i in ('%PY% -c "import sys; print(sys.executable)"') do set "PYEXE=%%i"
set "SYSTEEM=%PYEXE%"

REM -- Dependencies: xlsxwriter, and Playwright to print the whole regeling --
REM This Python if it has both; else .venv\, made and filled on the first run.
"%PYEXE%" -c "import xlsxwriter, playwright" >nul 2>&1 && goto draai
set "PYEXE=%CD%\.venv\Scripts\python.exe"
if not exist "%PYEXE%" (
    echo   Eerste run: virtuele omgeving maken in .venv ...
    %PY% -m venv .venv
)
"%PYEXE%" -c "import xlsxwriter, playwright" >nul 2>&1 && goto draai
if exist "%PYEXE%" (
    echo   xlsxwriter en Playwright installeren in .venv ...
    "%PYEXE%" -m pip install --disable-pip-version-check -r requirements.txt -r requirements-archief.txt && goto draai
)

REM pip could not install everything.  Carry on with a Python that has
REM xlsxwriter: archief.py then says the regeling was not printed.
"%PYEXE%" -c "import xlsxwriter" >nul 2>&1 && goto zonder_playwright
set "PYEXE=%SYSTEEM%"
"%PYEXE%" -c "import xlsxwriter" >nul 2>&1 && goto zonder_playwright
echo.
echo   De benodigde pakketten konden niet worden geinstalleerd, zie hierboven.
echo   Installeer ze zelf en start dit bestand daarna opnieuw:
echo       python -m pip install -r requirements.txt -r requirements-archief.txt
echo.
pause
exit /b 1

:zonder_playwright
echo.
echo   Let op: Playwright ontbreekt, dus de hele regeling wordt niet als PDF afgedrukt.

:draai
set "POGING=1"

:opnieuw
echo.
echo   Archief HDSR: %CONFIG%, alle stappen, %RATE% verzoeken per seconde aan de RTR
echo   Python: %PYEXE%
echo.
"%PYEXE%" code\archief.py "%CONFIG%" --rate %RATE% %*
set "CODE=%errorlevel%"

REM 4: a server's certificate chain ends at a root this machine does not trust.
REM archief.py has already had Windows fetch the root and tried again in the
REM same run.  A new run reads the Windows certificate store afresh, so try
REM that too; what the archive already has is not fetched again.
if "%CODE%"=="4" if %POGING% lss 3 (
    set /a POGING+=1
    echo.
    echo   Een certificaat werd niet vertrouwd. Nieuwe run, !POGING! van 3; wat er al is, blijft staan.
    goto opnieuw
)

echo.
if "%CODE%"=="0" echo   Klaar. Het archief staat in archief\, het logboek in log\.
if "%CODE%"=="1" echo   Het archief mist versies van toepasbare regels, of er ging iets mis: zie hierboven en log\.
if "%CODE%"=="2" echo   Het JSON-bestand of een optie is onbruikbaar: zie de melding hierboven.
if "%CODE%"=="3" echo   Regelingen van het Rijk worden niet ondersteund: zie de melding hierboven.
if "%CODE%"=="4" (
    echo   Deze machine vertrouwt de certificaatketen van een server niet, ook niet na
    echo   drie runs. Open het adres uit de melding hierboven eenmaal in Edge, of laat
    echo   het root-certificaat in het Windows-certificaatarchief zetten. Start dit
    echo   bestand daarna opnieuw.
)
echo.
pause
exit /b %CODE%
