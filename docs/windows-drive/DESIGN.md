# Freefall on Windows: enable Drive (real click and type)

Base: `/home/claude/freefall` main = v0.3.0. Paths are relative to the repo root. No brain change, no protocol change, no new dependency.

## 1. Why Windows cannot click or type today

The backends exist (`clients/windows/src/keys.rs`, `src/win/input.rs`, `hooks.rs`). Four gates stop them:

1. **Parser.** `clients/core/src/runner.rs:63-73`: `parse_args` returns "drive mode needs the app's consent flow…" for `--mode drive` (TODO(drive) at :63). `USAGE` (:85) does not list drive.
2. **Consent is never set.** `ClientConfig::new` sets `drive_consent: false` (`core/src/session.rs:47`). `run_with_output` builds the config (`runner.rs:212-217`) and never sets it; only tests do. So `session.create` would send `drive_consent: false` (`session.rs:238`) and `check_mode` would answer "bad_command: drive needs consent" (`core/src/safety.rs:138,155`; called at `session.rs:532`).
3. **Brain.** `src/freefall/server/session.py:1420-1426`: a client's `drive_consent` counts only for the owner-verified session (launcher token) or with `drive_allowed` in the brain config (`config.py:237`). `validate_mode` (:437-442) raises "drive requires explicit app consent", and the socket closes with 1008 "invalid session.create or missing consent" (`server/__init__.py:178`). A scripted `fake:` model gets `dry_run_only` (`scripted_ok`, :444). This is correct as it is: the brain the client or launcher starts is the owner, so it accepts Drive once the client sends `true`.
4. **Launcher.** `clients/windows/packaging/freefall.cmd:12-13` prints "It does not click or type yet"; :109 runs `"!CLIENT!" --text "!TASK!"` with no `--mode`, so every task is dry-run. Background is also unreachable from the Start menu (it needs `--private APP`, `runner.rs:76`).

Also: the task budget is `--seconds 30` (`runner.rs:45`), too short for a multi-step acting task.

## 2. Terminal drive-consent flow (Windows binary only)

**What the macOS app does.** Settings toggle "Allow Drive mode — Drive uses your real mouse and keyboard. Press Esc twice to stop." (`app/Sources/FreefallApp/SettingsView.swift:138-142`), off by default, saved in UserDefaults, revocable (`AppState.swift:175`), sent as `drive_consent` in `session.create`. The headless Swift client needs an explicit flag: `--drive-consent` (`app/Sources/freefall-client/Connect.swift:21-22`).

**Recommendation: consent per run, never saved.** Reasons: Drive on Windows is untested on a physical desktop; a terminal has no visible toggle to see or revoke; a saved yes in `client-consent.json` would outlive the user's memory of it. Two ways to give it, both deliberate:

- Interactive: the client prints the notice and the user must type the word `drive` + Enter. Enter alone, `y`, `yes` → refused. No terminal → refused.
- `--drive-consent` (same name and meaning as the Swift headless client): explicit flag for scripts and for the launcher's session consent (section 4). The client still prints the notice.

`--yes` never grants Drive (it accepts recipients only). Nothing the brain sends sets it: `cfg.drive_consent` is written once, before `Client::new`, from the gate.

**Notice text** (stderr, before anything starts):

```
Drive mode is experimental on Windows: tested with fakes and on a CI desktop, not yet on a physical PC.
Freefall will move your real mouse and type with your real keyboard on <display N | only on APP's windows>.
Esc twice stops everything. Moving the mouse or pressing a key interrupts the current step.
Esc twice may not reach Freefall while a window running as administrator has focus (Freefall cannot
act in such a window either): click a normal window first, or close this terminal.
Do not hold Shift, Ctrl, Alt or Win while it works. Steps that need a confirmation are denied.
This is asked on every run and not remembered.
Type drive and press Enter to allow it for this run (anything else stops):
```

**Plumbing.**

- `core/src/consent.rs`: add `pub fn drive(flag: bool, notice: &str, ask: &mut dyn FnMut(&str) -> Option<String>, output: &mut dyn FnMut(String)) -> Result<(), String>`. Granted when `flag`, or when the answer trimmed and lowercased is exactly `drive`. Output line: `drive consent: given with --drive-consent` / `…typed for this run`. Errors: `nothing done: Drive needs you to type drive (or pass --drive-consent)`. Make `ask_terminal` `pub(crate)`. Do not touch `Stored` or the file.
- `runner.rs`: `Args` gains `drive_consent: bool` (`--drive-consent`) and `display: Option<u32>` (section 5). Split the parser: `parse_args(args)` keeps refusing drive (Linux unchanged); new `parse_args_for(args, Caps { drive: bool })`, which `parse_args` calls with `drive: false`. `--drive-consent` without `--mode drive` is a usage error. `RunHooks` gains `drive_consent: bool` (false in `RunHooks::fake()`). In `run_with_output`, before connecting: `if a.mode == Mode::Drive && !hooks.drive_consent { return Err("bad_command: drive needs consent") }`, then `cfg.drive_consent = a.mode == Mode::Drive && hooks.drive_consent`.
- `windows/src/lib.rs::main`: parse with `Caps { drive: true }`. If `a.mode == Drive`, call `consent::drive(...)` **first** — before `brain::ensure`, hooks or backends. Pass the result into `RunHooks.drive_consent` in `real()`, the no-`--text` path and the `--fake` path (a fake drive run is gated the same way; it touches nothing).
- Order in one run: drive gate → brain start → `session.create` (`drive_consent: true`; the brain checks it at create, so it must precede connect) → owner proof → existing recipients consent (`Gate::check`, Enter or `--yes`, unchanged, still saved per recipient) → first frame. A no to either sends no frame and no input.
- Brain not owned (started by hand, so "brain not verified"): the brain closes the socket. In `explain()`/`run_real`, when mode is Drive and no owner token, fail before connecting: `Drive needs the brain Freefall starts itself: close the other brain, or set drive_allowed in its config`. (Do not auto-set `drive_allowed`.)
- Keep `ConfirmPolicy::Deny`.

**Linux:** keeps refusing (uses `parse_args`). Not trivially safe: XTest has no OS consent, the RemoteDesktop portal path has never run, and neither has a tested Esc path in Drive.

## 3. "Run on a real desktop" (TODO condition 2)

We cannot meet it (no Windows machine). Precise state: `clients/windows/tests/e2e_windows.rs:372-` drives the real `WinInput` on the `windows-latest` CI desktop (holds, release, on-target); nothing has run on a physical PC, with DPI scaling, or with several monitors. Say exactly that:

- The notice's first line (section 2), printed on every drive run.
- Replace the TODO at `runner.rs:63` with a comment stating condition 1 is met and condition 2 is open, pointing at the README.
- `clients/windows/README.md:70-73`: replace with "Drive mode (experimental)": how consent works, "tested with fakes and on the CI runner's desktop; not yet on a physical PC, a scaled display or a second monitor — reports welcome", the elevated-window limit, confirmations denied.
- Usage line: `--mode dry-run|background|guide|drive` (Windows), `[--drive-consent] [--display N]`.

## 4. Launcher (`freefall.cmd`)

Keep every existing label, the owner-token block, both `--fake` probes (the test counts exactly two `"%CLIENT%" … >nul` lines), CRLF (build script writes it; file stays ASCII), and the exact strings `set /p "TASK=What should Freefall do? "` and `"!CLIENT!" --text "!TASK!"` (the Windows-only cmd test rewrites/asserts them).

- Top: `set "SYS=%SystemRoot%\System32"`. Wait loop: `if exist "%SYS%\timeout.exe" ("%SYS%\timeout.exe" /t 1 /nobreak >nul 2>&1) else ("%SYS%\ping.exe" -n 2 127.0.0.1 >nul 2>&1)`. Not ping alone: the Windows CI cmd test runs 61 probes with stdin from nul, where `timeout` returns at once and ping would take a minute. Everything else the launcher uses is a cmd builtin.
- Banner: replace lines 12-13 with: "Freefall plans each task and shows what it would do (dry-run) unless you pick another mode. Drive mode is experimental."
- After `:ready`: `set "MODE=dry-run"`. Before each task prompt echo `Mode: %MODE%. Type mode to change it.` If the typed task (after quote stripping, compared under delayed expansion: `if /i "!TASK!"=="mode"`) is `mode`, go to `:pick_mode`.
- `:pick_mode`: `1 dry-run  2 background (one app, pointer untouched)  3 drive (real mouse and keyboard, experimental)`. Empty or unknown answer → dry-run (never loop on empty input: stdin may be nul).
  - 2: `set /p APP=` (executable name, e.g. notepad); strip quotes; empty → dry-run.
  - 3: only if `FREEFALL_OWNER_TOKEN` is defined (this launcher started the brain); otherwise say why and stay in dry-run. Echo the notice's key lines, then `set /p` and require `drive` (`if /i`); else dry-run. The consent lives in a variable of this window only.
- Run lines: dry-run unchanged; background `"!CLIENT!" --mode background --private "!APP!" --seconds 300 --text "!TASK!"`; drive `"!CLIENT!" --mode drive --drive-consent --seconds 300 --text "!TASK!"`.

Checks: `scripts/ci/check_msi.py` and `packaging/check-msi.ps1` only check that the file exists, CRLF and the shortcut target — no text. `tests/test_windows_msi_installer.py:201-223` does inspect text: update the notice assertion (:217-218) and replace `"--mode" not in body` (:223) with: the dry-run line has no `--mode`; `--drive-consent` appears only on the `--mode drive` line; `timeout /t` never appears without `%SYS%`. Update README text at `clients/windows/README.md:183-190`.

## 5. Multi-monitor and DPI

Current behaviour (verified):

- `win::init` sets per-monitor DPI v2 (`win/mod.rs:24`); monitor rects, `GetSystemMetrics`, `WindowFromPoint`, capture are all physical pixels. Display 1 = primary, others sorted left/top (`win/capture.rs:233-246`).
- Full screen is hard-wired to display 1 (`session.rs:46`; the runner only changes scope for `--private`).
- Planner pixel → global: `Mapping::to_global` (`core/src/plan.rs:18-29`) with `region` = the monitor's rect in virtual-desktop pixels and `frame` = JPEG size, so the ≤1920 downscale and negative origins are handled. Global → SendInput: `keys::absolute` (`keys.rs:143-149`) normalises over `SM_*VIRTUALSCREEN` with `MOVE|ABSOLUTE|VIRTUALDESK` (`keys.rs:564`), aiming at the pixel centre. I checked the arithmetic (0→17, 1919→65519 on 1920; left monitor at −1920 → 9): **correct**, for any monitor.

So Drive is self-consistent on the primary monitor with no change. Things on another monitor are invisible to the agent, not mis-clicked.

**v1 change (small, fake-testable): `--display N`** for full screen. `run_with_output`: validate N against `capture.displays()` (error lists ids and sizes), set `CaptureScope::FullScreen { display: N }`; `--display` with `--private` is a usage error (Private picks its own). `session.rs:220-225`: rotate the chosen display first for any scope (`self.cfg.scope.display()`), not only Private. `windows/src/lib.rs:49`: disclosure names display N. Not exposed in the launcher in v1; no "monitor under the cursor" magic.

Flags (fix the first; document the rest):

1. `init` ignores a failed `SetProcessDpiAwarenessContext`. If Windows forces another awareness (compatibility setting), metrics are scaled while capture is physical and every click is off. Fix: after the call, require `AreDpiAwarenessContextsEqual(GetThreadDpiAwarenessContext(), PER_MONITOR_AWARE_V2)` when mode is Drive or Background, else error. `Win32_UI_HiDpi` is already enabled.
2. A drag is move, down, move, up in one `SendInput` batch (`plan.rs:207-212`); many apps need intermediate moves. Untested; document, do not redesign now.
3. `SendInput` blocked by UIPI may report full success, so "cut short" detection (`keys.rs` `drive`) will not always fire on elevated windows. The notice covers it.

## 6. Files, tests, docs

Change:
- `clients/core/src/consent.rs` — `drive()`.
- `clients/core/src/runner.rs` — `Caps`, `parse_args_for`, `--drive-consent`, `--display`, `RunHooks.drive_consent`, config plumbing, USAGE, TODO comment, module doc.
- `clients/core/src/session.rs` — display rotation for any scope.
- `clients/windows/src/lib.rs` — gate in `main`, hooks, disclosure, unowned-brain message.
- `clients/windows/src/win/mod.rs` — DPI check.
- `clients/linux/src/lib.rs` — only `RunHooks { .., drive_consent: false }` if struct literals need it.
- `clients/windows/packaging/freefall.cmd`; `tests/test_windows_msi_installer.py`.
- `clients/windows/README.md`, `clients/README.md:34-37` (modes paragraph), `e2e_windows.rs:372` comment. There is no CHANGELOG.md: add an "Unreleased" note for the next `docs/release-notes/` file: "Windows: Drive mode (experimental) — real mouse and keyboard after typed consent; Start menu entry lets you pick dry-run, background or drive; `--display N`; launcher no longer needs System32 on PATH."

Tests (all run on Linux with fakes):
- `runner.rs`: rename `dry_run_is_the_default_and_drive_is_refused` → `…_refused_without_the_drive_capability`: keep `parse_args(["--mode","drive"]).is_err()`; add `parse_args_for(.., drive:true)` ok; `--drive-consent` parsed; `--drive-consent` without drive is an error; `--display 0`/non-number errors; `--display` + `--private` error.
- `consent.rs`: `drive` accepts only `drive`/`DRIVE `/flag; refuses empty, `y`, `yes`, None; writes no file.
- `runner.rs` with the stub brain: drive without `hooks.drive_consent` fails before connecting (stub receives nothing); with it, `session.create` carries `"mode":"drive","drive_consent":true`; `--yes` alone does not set it; recipients consent still asked after.
- `core/tests/session_fake.rs`: drive + consent posts to the fake recorder; a brain command with `mode: drive` in a dry-run session is refused (exists in `safety.rs`; add the session-level case); `--display 2` with a two-display fake maps a click into display 2's region and lists it first.
- `windows/src/lib.rs`: disclosure names the display.

Gates: `make test-windows`, `make check-windows`, `cargo clippy --all-targets -- -D warnings`, `make test-clients`, `pytest tests/test_windows_msi_installer.py tests/test_check_msi.py`.

## 7. Risks and what not to do

- Do not save drive consent to disk, let `--yes` imply it, or let any brain event set it.
- Do not set `drive_allowed` for the user, weaken the brain's owner rule, or switch confirmations to Approve.
- Do not enable Drive on Linux here.
- Do not change `keys.rs` mapping or pacing: it is correct and CI-covered; unverifiable edits add risk.
- Do not claim "tested on Windows 11". The first real run is the user's: advise Notepad with `--private notepad --mode drive` first (input stays on one app), then full screen.
- Elevated windows: Esc twice may not arrive and input may silently vanish. A foreground-elevation guard (token query) is a good follow-up but is new unsafe code nobody can run; leave it out of v1.
- 30 s default budget stays for the CLI; only the launcher passes `--seconds 300`.
- The cmd launcher is fragile (special characters, delayed expansion): keep new prompts out of the code path the CI cmd test replaces, and keep the default path identical to today's.
