@echo off
rem Ocean (the Start menu entry): start the bundled brain in its own window
rem unless one already answers, then ask for tasks and run each one with the
rem Windows client, in dry-run unless the user types mode and picks another:
rem background (one app, pointer untouched) or drive (real mouse and keyboard,
rem experimental, after typing drive in this window; never saved).
rem Typing model picks the model (freefall model, run by the bundled Python):
rem the next task uses it, and the brain keeps the earlier tasks of this
rem window as context for it (serve --keep-conversation).
rem Typing keys (or settings) opens the API key settings (freefall keys): each
rem hosted provider's key is pasted there and kept in Windows Credential
rem Manager; the brain reads it when the next task starts.
rem No program of its own: cmd.exe runs this, and the brain runs through
rem freefall-brain.cmd (python.exe -I -B).
setlocal EnableExtensions DisableDelayedExpansion
title Ocean
set "HERE=%~dp0"
set "CLIENT=%HERE%bin\freefall-windows.exe"
set "PYTHON=%HERE%brain\python\python.exe"
rem timeout and ping by full path: System32 need not be on PATH.
set "SYS=%SystemRoot%\System32"

echo Ocean plans each task and shows what it would do (dry-run) unless you pick another mode.
echo Drive mode is experimental.
echo.

rem Is a brain answering? --fake: fake backends, so the check installs no
rem input hooks and captures nothing from the screen; without --text it only
rem connects, and exits 0 when the brain answers and 1 when none does. Any
rem other code (2, 4 and up, or negative when Windows cannot load or stops the
rem client) means the client itself failed: stop and say so, never "ready".
rem An ERRORLEVEL variable in the environment would hide the real code.
set "ERRORLEVEL="
rem The owner token of the brain this launcher starts (below). One left in
rem the environment from elsewhere would make the client refuse every brain.
set "FREEFALL_OWNER_TOKEN="
set "FREEFALL_OWNER_BRAIN="
set "STARTED_BRAIN="
if not exist "%CLIENT%" goto no_client
"%CLIENT%" --fake >nul 2>&1
set "CODE=%errorlevel%"
if "%CODE%"=="0" goto ready
rem 3: another Ocean's brain answers and serves only the Ocean that
rem started it. A second brain could not get the port: say so instead.
if "%CODE%"=="3" goto other_freefall
if not "%CODE%"=="1" goto client_failed
rem No brain answers: start one, but only when its files are there. A brain
rem that already answers needs none of them.
set "MISSING=%HERE%freefall-brain.cmd"
if not exist "%MISSING%" goto missing
set "MISSING=%HERE%brain\python\python.exe"
if not exist "%MISSING%" goto missing
rem A fresh 32-byte owner token for the brain started here. The brain reads
rem it once (FREEFALL_OWNER_TOKEN) and every client run below proves it holds
rem the same token and checks the brain's answer before anything is sent, so
rem a program that only holds the port gets nothing (same handshake as the
rem Mac app). The check below waits for that proof, not for any reply.
for /f "delims=" %%t in ('call "%MISSING%" -I -B -c "import secrets; print(secrets.token_hex(32))"') do set "FREEFALL_OWNER_TOKEN=%%t"
if not defined FREEFALL_OWNER_TOKEN goto no_token
set "FREEFALL_OWNER_BRAIN=ws://127.0.0.1:8765/v1/session"
echo Starting the Ocean brain in its own window...
rem --only-named-hosted: a key in the environment alone never picks a hosted
rem safety checker or speech-to-text (as the client's own brain start).
rem --keep-conversation: every task below is a session of its own, so the
rem brain keeps what was asked and done (in memory, 30 minutes) for
rem follow-ups, also after the model is changed.
start "Ocean brain" /min "%HERE%freefall-brain.cmd" --only-named-hosted --keep-conversation
set "STARTED_BRAIN=1"
rem timeout returns at once when stdin is not a console (the CI test runs this
rem with stdin from nul); ping is the fallback only when timeout is missing.
for /l %%i in (1,1,60) do (
  if exist "%SYS%\timeout.exe" ("%SYS%\timeout.exe" /t 1 /nobreak >nul 2>&1) else ("%SYS%\ping.exe" -n 2 127.0.0.1 >nul 2>&1)
  "%CLIENT%" --fake >nul 2>&1 && goto ready
)
echo The brain did not answer within a minute. Open the "Ocean brain"
echo window on the taskbar to see why.
pause
exit /b 1

:other_freefall
echo Ocean is already running: its brain serves only the Ocean that
echo started it. Close the "Ocean brain" window on the taskbar (and the
echo other Ocean window), then start Ocean again.
goto stop

:no_token
echo Ocean cannot start its brain: the bundled Python made no owner token:
echo   "%MISSING%"
echo Reinstall Ocean to put it back.
goto stop

:no_client
echo Ocean cannot start: the Windows client is missing:
echo   "%CLIENT%"
echo Reinstall Ocean to put it back.
goto stop

:client_failed
echo Ocean cannot start: the Windows client exited with code %CODE%:
echo   "%CLIENT%"
echo Run that file in a terminal to see the error, or reinstall Ocean.
goto stop

:missing
echo Ocean cannot start its brain: this file is missing:
echo   "%MISSING%"
echo Reinstall Ocean to put it back.
goto stop

:stop
pause
exit /b 1

:ready
rem The Ocean window: the same commands as the prompt below, in one page
rem (freefall window, run by the bundled Python, served to this computer
rem only). OCEAN_TEXT=1, or a window that cannot open, leaves the prompt.
if defined OCEAN_TEXT goto text_ready
if not exist "%PYTHON%" goto text_ready
echo Ocean is open in its own window. Closing that window closes Ocean.
"%PYTHON%" -I -B -m freefall.cli window --client "%CLIENT%"
if errorlevel 1 goto text_ready
rem The brain this launcher started ends with the window.
if defined STARTED_BRAIN "%SYS%\taskkill.exe" /fi "WINDOWTITLE eq Ocean brain*" /t /f >nul 2>&1
exit /b 0

:text_ready
echo Ocean is ready. Esc twice stops a task.
echo The brain keeps running in its own window; close that window to stop it.
echo.
rem The mode of this window only: dry-run until the user types mode. Drive's
rem yes lives in MODE alone, never on disk, and ends with this window.
set "MODE=dry-run"
set "APP="

:ask_mode
if "%MODE%"=="background" goto ask_mode_app
echo Mode: %MODE%. Type mode to change it, model to pick the model, keys for API keys, talk to speak.
goto ask
:ask_mode_app
setlocal EnableDelayedExpansion
echo Mode: background, only in !APP!. Type mode to change it, model to pick the model, keys for API keys, talk to speak.
endlocal

:ask
set "TASK="
set /p "TASK=What should Ocean do? "
if not defined TASK goto ask
rem Delayed expansion keeps & | < > ^ in the task as text; quotes are dropped
rem so the task stays one argument.
setlocal EnableDelayedExpansion
set "TASK=!TASK:"=!"
if /i "!TASK!"=="mode" goto mode_typed
if /i "!TASK!"=="model" goto model_typed
if /i "!TASK!"=="download" goto get_typed
if /i "!TASK!"=="keys" goto keys_typed
if /i "!TASK!"=="settings" goto keys_typed
if /i "!TASK!"=="speech" goto speech_typed
if /i "!TASK!"=="talk" goto run_talk
if "!MODE!"=="background" goto run_background
if "!MODE!"=="drive" goto run_drive
"!CLIENT!" --seconds 300 --text "!TASK!"
goto task_done
:run_background
"!CLIENT!" --mode background --private "!APP!" --seconds 300 --text "!TASK!"
goto task_done
:run_drive
"!CLIENT!" --mode drive --drive-consent --seconds 300 --text "!TASK!"
goto task_done
:run_talk
rem A spoken request: the client records the microphone until Enter and the
rem brain transcribes it on this computer (a model from the speech screen).
if "!MODE!"=="background" goto talk_background
if "!MODE!"=="drive" goto talk_drive
"!CLIENT!" --seconds 300 --talk
goto task_done
:talk_background
"!CLIENT!" --mode background --private "!APP!" --seconds 300 --talk
goto task_done
:talk_drive
"!CLIENT!" --mode drive --drive-consent --seconds 300 --talk
:task_done
endlocal
echo.
goto ask_mode

:model_typed
endlocal
rem The model picker: lists the models whose key is set and the ones pulled
rem in Ollama on this computer, says who gets the screen for each, and saves
rem the choice in the data folder. The brain reads it when the next task
rem starts; the client then names the new recipients before the first frame.
if not exist "%PYTHON%" goto no_picker
echo.
"%PYTHON%" -I -B -m freefall.cli model
echo.
goto ask_mode

:get_typed
endlocal
rem The download screen: current local models that take images, with the
rem download size and rough memory need of each, downloaded through Ollama
rem on this computer (freefall model get). model, then get, opens it too.
if not exist "%PYTHON%" goto no_picker
echo.
"%PYTHON%" -I -B -m freefall.cli model get
echo.
goto ask_mode

:keys_typed
endlocal
rem The API key settings: paste, replace or remove the key of OpenRouter,
rem OpenAI, Anthropic, Gemini and DeepSeek. Windows Credential Manager keeps
rem them for this Windows account; the screen never shows a saved key.
if not exist "%PYTHON%" goto no_picker
echo.
"%PYTHON%" -I -B -m freefall.cli keys
echo.
goto ask_mode

:speech_typed
endlocal
rem The speech screen: the speech models that run on this computer, with
rem their download size, and the download of one (freefall speech).
if not exist "%PYTHON%" goto no_picker
echo.
"%PYTHON%" -I -B -m freefall.cli speech
echo.
goto ask_mode

:no_picker
echo The model picker and the API key settings need the bundled Python, which is missing:
echo   "%PYTHON%"
echo Reinstall Ocean to put it back.
echo.
goto ask_mode

:mode_typed
endlocal
:pick_mode
rem Enter alone or anything else keeps dry-run: never loop on an empty answer
rem (stdin may be nul).
echo.
echo   1  dry-run     plans and shows what it would do; nothing is clicked or typed
echo   2  background  acts in one app only; your pointer is not moved
echo   3  drive       your real mouse and keyboard, experimental
set "PICK="
set /p "PICK=Pick 1, 2 or 3 (Enter keeps dry-run): "
setlocal EnableDelayedExpansion
set "N=1"
if "!PICK!"=="2" set "N=2"
if "!PICK!"=="3" set "N=3"
for %%n in (!N!) do endlocal & set "N=%%n"
if "%N%"=="2" goto pick_background
if "%N%"=="3" goto pick_drive
goto keep_dry_run

:pick_background
set "APP="
set /p "APP=Which app? Its program name, for example notepad: "
if not defined APP goto keep_dry_run
setlocal EnableDelayedExpansion
set "APP=!APP:"=!"
rem The x keeps the loop running when the name was only quotes.
for /f "delims=" %%a in ("x!APP!") do endlocal & set "APP=%%a"
set "APP=%APP:~1%"
if not defined APP goto keep_dry_run
set "MODE=background"
echo.
goto ask_mode

:pick_drive
rem Drive needs the brain this window started: the client proves its token.
if not defined FREEFALL_OWNER_TOKEN goto drive_not_ours
echo.
echo Drive mode is experimental on Windows: tested with fakes and on a CI desktop, not yet on a physical PC.
echo Ocean will move your real mouse and type with your real keyboard on your main display.
echo Esc twice stops everything. Moving the mouse or pressing a key interrupts the current step.
echo Esc twice may not reach Ocean while a window running as administrator has focus:
echo click a normal window first, or close this window.
echo Do not hold Shift, Ctrl, Alt or Win while it works.
echo Steps that need a confirmation ask you in a Yes/No box; no answer in 55 seconds means No.
echo This window is minimized while Ocean works and comes back when it ends; Ocean never types into it.
echo This yes lasts until you change the mode or close this window. It is not saved.
set "YES="
set /p "YES=Type drive and press Enter to allow it (anything else keeps dry-run): "
setlocal EnableDelayedExpansion
set "OK=0"
if /i "!YES!"=="drive" set "OK=1"
for %%o in (!OK!) do endlocal & set "OK=%%o"
if not "%OK%"=="1" goto keep_dry_run
set "MODE=drive"
echo.
goto ask_mode

:drive_not_ours
echo Drive needs the brain this window starts, and a brain was already running
echo when Ocean started. Close the "Ocean brain" window and this one, then
echo start Ocean again.
goto keep_dry_run

:keep_dry_run
set "MODE=dry-run"
set "APP="
echo.
goto ask_mode
