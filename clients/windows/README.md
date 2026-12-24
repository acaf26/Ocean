# Ocean for Windows

The Windows client: the shared Rust core (`../core`) plus real Windows
backends. One binary, `freefall-windows`, talks to the brain over the loopback
WebSocket like the macOS app does.

```
freefall-windows [--brain ws://127.0.0.1:8765/v1/session] [--text "..."]
                 [--mode dry-run|background|guide|drive] [--private APP | --display N]
                 [--seconds N] [--yes] [--drive-consent]
freefall-windows --fake ...      # fake backends, any OS: nothing captured or touched
```

Dry-run is the default. Full screen (display 1, the primary monitor) is the
default capture scope; `--display N` shares display N instead. `--private
APP` (the executable name, e.g. `notepad`) binds the session to the topmost
running instance of that app (pid plus process creation time). Background
mode needs `--private APP`: it only acts on the bound app, and a full-screen
session binds none. The client prints what it shares before the first
frame, and Windows draws its yellow capture border around it while the run
lasts. `--private WindowsTerminal` is refused: its tabs can hold other
programs, so the agent could see or type into the wrong one. Start a shell in
a console window of its own (`conhost.exe powershell`) and name the shell.
A Store app is found by its own executable (`Notepad`, `CalculatorApp`), not by
ApplicationFrameHost, which draws every Store app's frame:
`--private ApplicationFrameHost` is refused for that reason. When no window
matches, the error lists the visible windows it considered (title, executable
file name, and why each did not count); titles can name your files, so edit
them before sharing that list.
Esc twice stops everything.

Command results and replies go to stdout. The exit status is 0 when the task
is done, when you stopped it with Esc twice, or when there was no `--text`
(a connection check); 1 when the brain stopped the task, `--seconds` ran out
first or the run failed (no brain, for one), with the reason on stderr; 2 for bad arguments, including a blank
`--text`. The Linux client (`freefall-linux`) shares this runner.

If every build script fails on Windows with `LNK1104: cannot open file
...build_script_build-*.exe`, the checkout path is too long: files under
`clients\target` add about 130 characters, and the linker cannot open paths
over 260. Clone to a shorter path, or point Cargo at a short folder for the
session:

```powershell
$env:CARGO_TARGET_DIR = "C:\ft"
```

## What each part does

| Part | Windows API | Decisions (tested on any OS) |
|---|---|---|
| Process identity, window list | `OpenProcess` + `GetProcessTimes` (exited processes refused), `EnumWindows`, `IsWindowVisible`, `IsIconic`, `DWMWA_CLOAKED`, `DWMWA_EXTENDED_FRAME_BOUNDS` | `winlist.rs` |
| Capture, full screen | Windows.Graphics.Capture monitor item, D3D11 staging readback, WIC JPEG | `frame.rs` (crop, fit the longer edge to 1920) |
| Capture, Private mode | one capture item per top-level window of the target, composited on black; no window or a failed window capture means no frame; `Frame.owner` is the target | `frame.rs` (composite), `winlist.rs` (paint order) |
| Accessibility | `IUIAutomation`, `ElementFromHandleBuildCache` on the target's windows, one cache request (control view, subtree) | `uia.rs` (`to_ax`, rect mapping, re-locating an element) |
| Secure fields | `IsPassword` cached; the value is never in the cache request and is read afterwards for plain fields only, never for a password field or under one; a password field is never acted on by element | `uia.rs` (`reads_value`, `plan_act`) |
| Act, background | `InvokePattern`, `TogglePattern`, `SelectionItemPattern`, `ExpandCollapsePattern`, `ValuePattern.SetValue`, `SetFocus`; raw lines as messages posted to the target's own windows (`WindowFromPoint` checked against the target; keys go to the target thread's focus window, or, when Windows reports none because the app is in the background, its caret window, active window, then topmost window). The pointer never moves. Shortcuts with modifiers need drive mode. | `uia.rs` (`plan_act`), `background.rs`, `winlist.rs` (`first_window`) |
| Act, drive | `SendInput`, every record tagged `EVENT_TAG` in `dwExtraInfo`; typed text goes one character per call with a 15 ms pause at every length (one burst lost and repeated characters in Windows 11 Notepad, and squeezing long lines down to 6 ms still corrupted 2,000-character runs, public #939); the brain refuses a Drive `type` line over 1,000 characters (about 15 s) and tells the model to split it; before each character after the first, a user key or button press, a scroll, lost hooks, a held modifier or another window in front stops the line and lets go of held keys; refused while the user holds left or right Shift, Ctrl, Alt or Win (keys the agent holds itself are left out); in Private mode every point and press must be on the target's window and keys go out only while it is in front; punctuation through `VkKeyScanExW` on the foreground layout | `keys.rs` (`drive`, `pace_typing`, `modifier_guard`, `require_on_target`) |
| Held keys and buttons | what the agent holds (`hold control`, `hold mouse`) is tracked and let go of on Esc twice, takeover, `release all`, a `SendInput` that Windows cuts short (including a character left half typed) and exit; `computer.input.nack` lists what was released | core `plan::Held`, `Input::release_all`; `keys.rs` |
| Esc twice, takeover | `WH_KEYBOARD_LL` and `WH_MOUSE_LL` on their own thread, never swallowing input; the session polls them between brain messages and before every command; if the hook loop fails (`GetMessageW` returns -1) the session stops as if Esc was pressed twice | `hooks.rs`, core `safety.rs`, `session.rs` (`poll_user`) |

Esc twice stops the session in every mode. Takeover (user input interrupting
the agent) applies while commands run or the agent holds a key or button,
and not in background or guide mode, as in the macOS app: the rest of the
batch never runs and held keys are let go.

Esc twice may not reach Ocean while a window running as administrator
has focus: Windows does not pass input meant for an elevated window to a
non-elevated process's hooks. Click a normal window first, or close the
terminal running `freefall-windows`. The client says so before the first frame.

### Drive mode (experimental)

`--mode drive` moves your real mouse and types with your real keyboard
(`SendInput`). It runs only after your consent for that one run:

- Without a flag, the client prints a notice (what Drive does, where:
  display N or only the `--private` app's windows, how to stop it, what is
  untested) and asks you to type `drive` and press Enter. Enter alone, `y`,
  `yes` or anything else stops; no terminal (a pipe, a menu entry) stops.
- `--drive-consent` (the same flag as the macOS headless client) gives it for
  this run without the question, for scripts and the Start menu entry; the
  notice is still printed.
- The consent is never saved: every Drive run asks again. `--yes` accepts the
  recipients only and never grants Drive; nothing the brain sends can set it.
  It is asked first, before the brain starts or anything is captured; the
  recipients question (Enter, or `--yes`) still follows.
- Drive needs the brain this launch started (or the Start menu entry
  started): the client proves its owner token. A brain started some other
  way is refused before anything connects.
- Drive and Background need per-monitor DPI awareness v2; if Windows forces
  another (a compatibility setting on the exe), the run stops with what to
  change instead of clicking in the wrong place.
- Steps that need a confirmation (a step the brain's safety check holds for
  your yes, such as sending or deleting) ask you in a topmost Yes/No box
  titled "Ocean: allow this step?", in Drive and Background runs with a
  terminal on stdin and without `--yes`. No is the default button, so a stray
  Enter or Space denies; one Esc does nothing; no answer in 55 seconds is No;
  Esc twice closes the box and stops everything. Clicking or typing to
  answer is not a takeover. After Yes, the window that was in front before
  the box must come back to the front, or the answer becomes No (an approved
  `type` never lands somewhere else). Without a terminal on stdin (a pipe, a
  file), with `--yes`, with `--fake`, and in dry-run and guide, these steps
  are denied as before. Answers are never remembered.
- Ocean never types into or clicks on its own terminal. It is decided once
  at launch which windows are its own: the console window (and its owner),
  every window of the processes above `freefall-windows` up to (not
  including) Explorer, such as Windows Terminal, VS Code or conhost, and a
  terminal window (Windows Terminal or conhost) that was in front when it
  started. When a Drive run starts its first frame, that terminal is
  minimized if it is in front (Windows activates the window behind it, and
  the terminal is not in the frames), and it is restored when the run ends.
  A Drive batch with keys or text while the terminal is in front, or that
  moves, presses or scrolls on it, is refused before anything is sent with
  `own_terminal`; the brain then gets another turn to click the right app
  (at most twice in a row). When the run ends, whatever is waiting in the
  console's input is dropped, so nothing the agent typed can become the
  next command. Limit: Ocean cannot drive the terminal application that
  hosts it (any window of that process), and an elevated terminal cannot be
  minimized from a normal process.

Status: tested with fakes on any OS and on the `windows-latest` CI runner's
desktop (`tests/e2e_windows.rs`: holds, release, on-target), not yet on a
physical PC, a scaled display or a second monitor. Reports welcome. Known
limits: Esc twice may not arrive, and input may be dropped without an error,
while a window running as administrator has focus (Windows blocks input to
elevated windows from a normal process); a drag is sent as one move, down,
move, up batch, which some apps may not follow.

Safest first run: Notepad open, then
`freefall-windows --mode drive --private notepad --text "type hello world"`
(input stays on Notepad's windows), type `drive`. Then full screen.

The session sends `platform: "windows"` in `session.create`, so the brain plans
ctrl shortcuts (`cmd` is the Windows key there), the safety gate confirms
Shift+Delete and checks other combos for risk, and typed text goes through
the Windows shell deny rules.

Coordinates: the client is per-monitor DPI aware (v2), so global points are
physical pixels and every display reports scale 1. Full-screen capture uses
the primary monitor (display 1), or display N with `--display N` (displays
after 1 are numbered left to right, then top to bottom; an unknown N lists
the displays there are). At startup, `--private APP` picks the monitor
showing the largest part of the app's topmost visible window. It stays on
that monitor for the session. If you move the app to another monitor, start
a new session there.

## Picking the model

The Start menu window takes `model` at the task prompt (and `freefall model`
does the same from the bundled brain:
`brain\python\python.exe -I -B -m freefall.cli model`). It lists the models
this computer can use now, one numbered row each, with who gets the screen:

- a hosted service appears when its key is set (`OPENROUTER_API_KEY`,
  `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`,
  `DEEPSEEK_API_KEY`; a key saved with `keys` and the user environment
  variables count), with the model
  the benchmark picked for it;
- every model pulled in Ollama on this computer, for example
  `ollama:gemma4:e4b`. Ollama says whether a model takes images
  (`capabilities`); one that does not cannot be picked, because it cannot
  see the screen;
- `fake:demo`, and any `service:model` typed in full.

The choice is saved in `model-pick.json` in the data folder (`~\.freefall`).
A running brain reads it when a session starts, and every task is a session,
so the next task uses the new model; a task that is running keeps the one it
started with. The client then names the new recipients and asks before the
first frame, as it does whenever they change. A pick that stopped working
(its key is gone) is not used, and the brain's window says so. A planner
named for the launch (`--provider`, `FREEFALL_PROVIDER`) wins over the pick;
`freefall model reset` removes it. Picking a model on this computer keeps
the safety check and speech-to-text you did not name on it too; picking a
hosted one never turns a hosted safety checker on.

**The conversation follows the model.** The Start menu entry starts its
brain with `--keep-conversation`: the brain keeps the last six tasks of the
Ocean that started it (the request and how it ended, per mode, for 30
minutes, in memory only) and gives them to the planner of the next task as
untrusted context, the same rows the Mac app's Memory keeps within one
session. So "do that again" works after a model change. A `freefall-windows`
run from a terminal starts and stops its own brain: it uses the picked model
and keeps no conversation.

Not measured: no local model has been benchmarked on Windows
(`model_picks.json` has no Ollama row), and none has run on a physical PC.
A model on the CPU can take minutes per step; the Start menu entry gives
every task five minutes (`--seconds 300`).

## Tests

```
make test-windows      # every decision above, on any OS
make check-windows     # the real backends type-check for x86_64-pc-windows-msvc, warnings denied
make test-clients      # plus the real brain: tests/brain_platform.rs checks ctrl is planned for this client
```

`tests/e2e_windows.rs` runs on a real Windows desktop only (the
`windows-latest` CI job sets `FREEFALL_WINDOWS_E2E=1`): it starts the brain
with a scripted fake model and the fixture app (`src/bin/fixture.rs`: a Name
field, a Password field holding a known secret, a button), binds to the
fixture in Private mode, types into the field and presses the button through
UI Automation, and checks that the fixture saw the press, the secret never
appeared in any tree, every read and frame was the fixture's, a full-screen
frame is a JPEG of the primary display, and the hooks turn the user's Esc
twice into a stop while ignoring the agent's own tagged Esc.

## Windows CI coverage

The [CI workflow](../../.github/workflows/ci.yml) runs Clippy and the Rust
client tests on a Windows runner, then the desktop end-to-end tests against
the fixture app: capture, UI Automation and the hooks. The separate `msi` job
builds the installer, then installs, checks and removes it.

Try the release on your own setup and report differences, especially for
particular apps, Windows versions and display configurations.

## Packaging

`packaging/build-msi.ps1` builds `Ocean-<version>-x64.msi` (WiX 5, pinned):
the release client in `bin\` (added to PATH), the python.org Windows
embeddable Python in `brain\python\` (version and SHA-256 pinned in the
script), the brain and its dependencies next to it, `freefall-brain.cmd`
to start it on loopback, and `freefall.cmd`, the Start menu entry. Only
`bin\` goes on PATH, so `bin\freefall-brain.cmd` runs the brain launcher one
folder up: `freefall-brain.cmd` (arguments pass through, e.g. `--port 8799`)
and `freefall-windows` both work by name in a new terminal (public #1105).

- **Started by hand.** `freefall-windows` run from a terminal, without
  `--fake`, starts the bundled brain itself when nothing listens at `--brain`
  (public #1213: it used to stop at "connection refused"). It finds the brain
  one folder above its own `bin\` (`brain\python\python.exe`), runs it the
  way `freefall-brain.cmd` does on the `--brain` port, waits up to a minute
  for it to listen, prints its notes (a missing model key, for one), and
  stops it when the run ends; the brain also exits when the client's pipe to
  it closes. If the brain exits before it listens, never listens, or dies
  during the run, the error ends with the brain's own output, one `brain:`
  line each. `--fake` never starts one (it is the Start menu entry's check),
  and a client outside an install adds how to start a brain to "cannot reach
  the brain".

- **The brain proves it is ours.** A brain the client or the Start menu entry
  starts gets a fresh 32-byte owner token in `FREEFALL_OWNER_TOKEN` (the
  entry makes it with the bundled Python). Every client run sends a fresh
  nonce and HMAC-SHA256(token, "freefall owner app\n" + nonce) in
  `session.create` and needs HMAC-SHA256(token, "freefall owner brain\n" +
  nonce) back in `session.created`: the Mac app's handshake. Until then the
  client acts on nothing the brain sends (no command, element table or
  confirmation reply), and without it the run stops with "brain not
  verified" before any frame. The token never crosses the socket. If another
  program (not a Ocean brain) holds the asked port, the client starts its
  brain on the next free one, up to 10 ports on. A brain started by hand
  (`freefall-brain.cmd`, no token) is used as it is, and the run prints
  "brain not verified: this launch did not start the brain".

- **A second launch.** A brain started with a token serves only the
  Ocean that started it. A second Start menu launch, or
  `freefall-windows` in a terminal, while that brain runs is refused by
  it: the client says "another Ocean is running ... Close that Ocean
  first (on Windows, the "Ocean brain" window on the taskbar)" and exits
  3, and the Start menu entry prints "Ocean is already running" at once
  instead of waiting a minute for a second brain that cannot get the port.
  If the first launch's brain window was closed, `freefall-windows` starts
  its own brain with a fresh token.

- **Local models to download.** Type `download` at the task prompt (or `get`
  in the model picker; `freefall model get`). It lists the newest model of
  each family in Ollama's library that takes images (Gemma 4, Qwen 3.5 and
  3.8, Ministral 3, Nemotron 3.5 Bolt, MiMo V2.6), with the download size,
  a rough memory need and whether that fits this computer's memory. The
  list is written by hand and dated (`src/freefall/local_models.py`); the
  screen asks Ollama's registry for each tag's size as offered now and marks
  a tag that is gone, and says so when the registry does not answer. A
  number downloads that model through Ollama on this computer (`/api/pull`,
  with progress) and offers to use it; any other Ollama model name works
  too. Memory is an estimate and none of these models has been measured
  with this app.
- **Speak a request.** Type `talk` at the task prompt (or run
  `freefall-windows --talk`): the client records the default microphone
  (waveIn, PCM16 24 kHz mono) until Enter, at most 110 s, and sends it to the
  brain, which transcribes it on this computer with a downloaded speech
  model. Type `speech` (`freefall speech`) to list the models with their
  download size and download one; `whisper:ivrit-turbo` is ivrit.ai's Whisper trained for
  Hebrew. The
  recording starts only after the recipients are accepted, is not written to
  a file, and goes to a hosted speech service only when the launch names one
  (`--stt`). Tested with a fake microphone and type-checked for Windows; not
  yet run on a physical PC. `win/mic.rs`, `talk.rs`, `speech_pick.py`.
- **API key settings.** Type `keys` (or `settings`) at the Start menu
  window's task prompt, or run `freefall keys` with the bundled brain. It
  lists OpenRouter, OpenAI, Anthropic, Gemini and DeepSeek; pick a number and
  paste the key (hidden), `d` and a number removes one. Each key is a generic
  credential of your Windows account in Credential Manager
  (`Ocean:OPENROUTER_API_KEY` and so on; Windows encrypts it with your
  logon secret, DPAPI), never a file, and is never printed. A saved key wins
  over the same environment variable; the environment stays the fallback for
  a provider with no saved key. The brain reads the saved keys again when a
  task starts, so there is nothing to restart. `freefall keys set <provider>`
  takes the key from piped stdin, `freefall keys delete <provider>` removes
  it, and `FREEFALL_NO_SAVED_KEYS=1` turns reading them off.
- **Keys and hosted services.** The brain the client or the Start menu entry
  starts keeps the keys set in the shell (that is where the planner's key
  lives on Windows). A key variable the brain's process lacks is read from
  your user environment variables (`HKCU\Environment`, where `setx` and the
  Settings dialog put it), so a key set after you logged in works from the
  Start menu without signing out; a variable set in the process wins, only
  the key variables the brain's config names are read (never base URLs or
  model choices), the value is never printed (the note says "uses
  OPENROUTER_API_KEY, from your Windows user environment variables"), and
  `FREEFALL_NO_USER_ENV_KEYS=1` turns this off. The brain runs with
  `serve --only-named-hosted`: the safety
  check and speech-to-text use a hosted model only when you named one
  (`decider` / `stt` in the brain's config file, `FREEFALL_DECIDER` /
  `FREEFALL_STT`, or `--decider` / `--stt` to `freefall-brain.cmd`).
  Otherwise the safety check is the offline `local` checker and push to talk
  is off, even with `OPENAI_API_KEY` set, and the brain prints a `note:`
  saying so (public #1250). Every run then prints which hosted services the
  brain sends the screen, text or audio to, from its `session.created`, for
  example `hosted services the brain sends screen, text or audio to:
  Anthropic (planner)`. A self-hosted server is named when its
  `FREEFALL_<VENDOR>_BASE_URL` in this shell is not loopback; an
  OpenAI-compatible server without one is named as "set in the brain's
  config". `freefall-brain.cmd` run by hand does not add the flag.

- **What a user sees.** The installer shows the license, its progress and a
  last page that says where Ocean was installed and that it is in the
  Start menu (WiX's UI extension, pinned to the WiX version). The Start menu
  entry "Ocean" (all users) runs `freefall.cmd`. It first says that
  Ocean plans each task and shows what it would do (dry-run) unless you
  pick another mode, and that Drive is experimental. It starts the brain in
  its own minimized window through `freefall-brain.cmd`, unless a brain
  already answers. It waits up to a minute for the connection check to pass
  (`freefall-windows --fake` with no task: fake backends, so the check
  installs no input hooks and captures no screen), then asks for tasks and
  runs each one with `freefall-windows` in dry-run. Typing `mode` instead of
  a task picks the mode for this window: 1 dry-run, 2 background (asks for
  the app, then `--mode background --private APP`), 3 drive (only when this
  window started the brain; shows the Drive notice and needs `drive` typed,
  then `--mode drive --drive-consent`). Acting modes get `--seconds 300`.
  Enter alone keeps dry-run, and the choice is never saved. It calls
  `timeout` (or `ping`) from `%SystemRoot%\System32`, so it does not need
  System32 on PATH. `cmd.exe` runs both launchers, so no new program ships
  for them; the build writes them with CRLF line ends. Apps and features lists Ocean
  with links to the project and its issues, and removes it.
- **Package check.** Before installing anything, the `msi` CI job and the
  release job run `scripts/ci/check_msi.py tables` on the built MSI. It reads
  the MSI's own database and fails unless it ships `freefall.cmd`, both
  `freefall-brain.cmd` copies, the client, the brain's `python.exe` and
  `LICENSE.txt`, the Start menu entry running `freefall.cmd`, the PATH entry,
  the setup pages and the upgrade code. The v0.2.0 MSI had no launchers, no
  Start menu entry and no setup pages (public #1440, #1462). The same script
  runs locally with msitools: `python3 scripts/ci/check_msi.py tables <msi>`.
- **No Visual C++ runtime needed.** The client links the C runtime in
  (`+crt-static`): a clean Windows has no Visual C++ runtime, and the
  v0.2.0 client needed `VCRUNTIME140.dll`. The CI runners have that runtime,
  so the build checks the client's imports (`check_msi.py imports`) instead.
- **Install check.** The `msi` CI job and the release job run
  `packaging/check-msi.ps1` on the runner after the build. It installs the
  MSI silently and checks the Apps and features entry (name, version,
  publisher, uninstall command), the Start menu entry and its target, the
  installed files, that the installed brain imports, and, with the PATH a
  new terminal gets, that `freefall-brain.cmd` and `freefall-windows` are
  found by name and the brain starts by name. Then it uninstalls
  and checks that the entry, the Start menu entry and the folder are gone.

- **Signed Python.** Windows Smart App Control, which runs only signed or
  reputable code, blocked the unsigned `_asyncio.pyd` and `_overlapped.pyd` of
  the earlier standalone CPython, so the brain could not start (public #810).
  python.org's embeddable Python is signed, and the build fails unless every
  `.exe`, `.dll` and `.pyd` in it has a valid signature from an exact,
  expected signer, matched by certificate thumbprint and common name: the
  Python Software Foundation for everything except `vcruntime140.dll` and
  `vcruntime140_1.dll`, which are Microsoft's: their own signature ("Microsoft
  Windows Software Compatibility Publisher"), or the Windows system catalog's
  ("Microsoft Windows"), which Windows can report instead because it ships the
  same DLLs. The SHA-256 pin on the archive fixes the files themselves. A
  failed check lists every file that did not match.
- **Hash-locked dependencies,** as the macOS DMG does: every dependency is an
  exact pin in `pyproject.toml` (with `pywin32`, mcp's Windows-only
  dependency, under a `sys_platform == 'win32'` marker), installed from
  `scripts/brain-lock-windows.txt` (`python3 scripts/dmg_brain.py lock`
  regenerates it with `uv pip compile --python-platform x86_64-pc-windows-msvc
  --generate-hashes`) with `--require-hashes --no-deps`, wheels only, from
  PyPI only, with `PIP_CONFIG_FILE` set to the null device and no `PIP_*`
  variable from the build machine. The build fails if the lock and the pins
  differ or if pip installed anything that is not an exact pin. The embeddable
  Python has no pip, so a host Python of the same minor version installs into
  its `Lib\site-packages` through a throwaway build venv, and the brain itself
  is built offline (`--no-build-isolation --no-index`) with the locked
  setuptools.
- **Only what the brain runs,** as the macOS DMG does (`PRUNE_SITE` in
  `scripts/dmg_brain.py`). setuptools is left out after the build: its
  unsigned launchers would ship, and its `distutils-precedence.pth` would run
  at every brain start. Of pywin32 only what mcp imports stays: `pywintypes`,
  `win32api`, `win32con` and `win32job` (with `_win32sysloader` and the
  pywintypes DLL). Pythonwin, COM, ISAPI, the service host, the demos, tests,
  headers and the other extension modules are left out. The build, and the
  install check on the installed copy, import these modules and fail if they
  do not load.
- **Still unsigned:** the client and the compiled parts of some dependency
  wheels (cffi, cryptography, msgpack, pillow, pydantic-core, pywin32,
  rpds-py, websockets). The build prints them; Smart App Control judges those
  by reputation.
- **Isolated brain:** `freefall-brain.cmd` runs `python.exe -I -B`, so user
  site-packages, `PYTHONPATH` and `PYTHONUSERBASE` cannot load code into it.
- **No build-machine paths:** the client is built with `--remap-path-prefix`
  for the checkout and the cargo home, pip installs with `--no-compile`,
  `direct_url.json` and the console-script launchers are removed, byte-code is
  compiled once with
  `python -B -m compileall -f -s <stage> -p brain\python --invalidation-mode unchecked-hash`,
  and the build fails if any staged file still names the checkout, the stage
  folder or the cargo home.

- **A setup .exe.** After the MSI, the build wraps it in
  `Ocean-<version>-x64-setup.exe` (`FreefallSetup.wxs`, a WiX Burn bundle
  with the bootstrapper extension pinned to the WiX version): one file to
  download and run, with the license and progress pages, one elevation
  prompt and one Apps and features entry that removes both. It carries
  nothing but the MSI and downloads nothing. `check-setup.ps1` installs it
  silently on the runner, checks the entry, the files, the Start menu entry
  and the installed brain's model picker, removes it and checks that
  nothing is left. Unsigned, like the MSI: SmartScreen says "unknown
  publisher" the first time, and Smart App Control may block it.
- **The download.** `.github/workflows/windows-installer.yml` ("Windows
  installer") builds and checks both files when run by hand and keeps them
  as artifacts; on a `windows-v<version>` tag it also publishes
  `Ocean-windows-x64-setup.exe`, `Ocean-windows-x64.msi` and
  `SHA256SUMS` as a pre-release. Install and test guide (Hebrew):
  `docs/windows/INSTALL.he.md`.

It builds files; it does not sign, upload or publish. The `msi` CI job runs it
on every pull request, with Python 3.13 as the host.

```
pwsh clients/windows/packaging/build-msi.ps1 -HostPython python
```
