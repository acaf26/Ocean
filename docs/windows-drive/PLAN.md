# Windows Drive mode: plan

Goal: Freefall on Windows actually clicks and types (Drive mode), with typed consent per run.
Design: [DESIGN.md](DESIGN.md). Branch: `windows-drive` in partham20/freefall (private copy of walidboulanouar/freefall v0.3.0, MIT).

## Steps
- [x] 1. Private copy of upstream v0.3.0, branch `windows-drive`
- [x] 2. Design (DESIGN.md)
- [x] 3. Core: `consent::drive`, `parse_args_for` + `Caps`, `--drive-consent`, `RunHooks.drive_consent`, config plumbing, USAGE, TODO comment
- [x] 4. Core: `--display N` for full screen, session display rotation for any scope
- [x] 5. Windows: drive gate in `main` before brain start, unowned-brain message, disclosure names display, DPI-awareness check in `win::init`
- [x] 6. Launcher `freefall.cmd`: mode picker (dry-run / background / drive), `%SystemRoot%\System32\timeout.exe` with ping fallback, `--seconds 300` for acting modes
- [x] 7. Tests: runner, consent, session_fake, launcher pytest; gates `make test-windows`, `make check-windows`, clippy `-D warnings`, `make test-clients`
- [x] 8. Docs: clients/windows/README.md "Drive mode (experimental)", clients/README.md modes, release-notes Unreleased entry
- [x] 9. PR into `main` of partham20/freefall (not upstream). No merge, no release.

## How to test on Windows (once built)
1. Get the MSI: open the latest CI run on main (Actions tab), download the artifact "Freefall-windows-x64-msi", unzip, install. Or build it: `pwsh clients/windows/packaging/build-msi.ps1 -HostPython python`.
2. Or from source, without the MSI: `cargo build --release --manifest-path clients/Cargo.toml -p freefall-windows`. Drive refuses a brain this launch did not start, and a source build has no bundled brain to start, so give the brain and the client the same owner token. In one PowerShell window, with the brain installed (`pip install -e .`):
   `$env:FREEFALL_OWNER_TOKEN = python -c "import secrets; print(secrets.token_hex(32))"`
   `$env:FREEFALL_OWNER_BRAIN = "ws://127.0.0.1:8765/v1/session"`
   `Start-Process python -ArgumentList "-m","freefall.cli","serve","--only-named-hosted"` (inherits the token), then run `clients\target\release\freefall-windows.exe ...` from the same window.
3. Safest first run: open Notepad, then `freefall-windows --mode drive --private notepad --text "type hello world"` (input stays on Notepad), type `drive` at the prompt, then press Enter at the recipients question.
4. Then full screen from the Start menu entry: type `mode`, pick 3, type `drive`, then a task.
5. Report: scaled display (125%/150%), a second monitor (`--display 2`), Esc twice mid-task, moving the mouse mid-task.

## Round 2

Fixes from the first real-PC run. Design: [DESIGN-2.md](DESIGN-2.md). Each step is one commit; run its checks before the next. `cargo fmt --check` means `cargo fmt --check --manifest-path clients/Cargo.toml`.

- [x] R1. Core ask seam: `safety::Confirmer`, `confirm_timeout`; session `set_confirmer`, `asking`, `poll_confirm`, `finish_confirm`, not busy while asking, Esc twice cancels, settle after Yes; `fakes::FakeConfirmer`; tests in `safety.rs` and `core/tests/session_fake.rs`. No confirmer set anywhere yet, so behaviour is unchanged. Checks: `cargo fmt --check`, `make test-clients`, `make ci-rust`.
- [x] R2. Core hooks: `RunHooks.confirmer` and `RunHooks.before_capture` (after consent, before the first frame); add the two fields to the Linux and test struct literals (None, no-op); runner tests. Checks: `cargo fmt --check`, `make test-clients`, `make ci-rust`, `make check-linux`.
- [x] R3. Windows, pure: `clients/windows/src/confirm.rs` (title, `box_text`, `clean`) and `ownterm.rs` (`Own`, `ancestors`, `launch_window`, `OWN_TERMINAL`, `require_not_own` on top of `keys::require_on_target`) with their tests. Nothing calls them yet. Checks: `cargo fmt --check`, `make test-windows`, `make check-windows`.
- [x] R4. Windows, own-terminal guard: Cargo features `Win32_System_Console`, `Win32_System_Diagnostics_ToolHelp`; `win/ownterm.rs` (`front`, `detect`, `Minimized` guard with restore and console flush); `WinInput.own` and the check in `drive` plus the `TypingWatch` closure; `win::backends(.., own)`; `lib.rs` records the launch foreground window first thing and wires `before_capture`; e2e case in `tests/e2e_windows.rs`. Checks: `cargo fmt --check`, `make check-windows`, `make test-windows`, `make ci-rust`.
- [x] R5. Brain: `own_terminal` recoverable in Drive only (`RECOVERY_HINTS`, `DRIVE_RECOVERABLE`, `recoverable`), `protocol/freefall-protocol.v1.json` `x-client-errors`; `tests/test_drive_own_terminal_recovery.py`. Checks: `pytest tests/test_drive_own_terminal_recovery.py tests/test_protocol_spec.py`, `make test-protocol`, `make ci-lint`.
- [x] R6. Windows, confirmation box: `win/confirm.rs` (`WinConfirmer`: helper thread, saved foreground window, restore, cancel); `lib.rs` sets it when stdin is a terminal, `--yes` is absent and the mode is Drive or Background; `drive_notice(a, asks)` with both sentences and the "terminal is minimized" line; update the notice tests; e2e begin/cancel case. Checks: `cargo fmt --check`, `make check-windows`, `make test-windows`, `make ci-rust`.
- [x] R7. Brain keys: `src/freefall/winenv.py` (`fill_keys`), call in `cmd_serve`, `serve_notes` wording, `FREEFALL_NO_USER_ENV_KEYS`; `tests/test_winenv_keys.py`. Checks: `pytest tests/test_winenv_keys.py tests/test_missing_key.py tests/test_missing_key_544.py`, `make ci-lint`.
- [x] R8. Launcher and docs: `freefall.cmd` notice line, `tests/test_windows_msi_installer.py`, `clients/windows/README.md` Drive section, `docs/release-notes/unreleased.md`, LOG.md and PROGRESS.md. Checks: `pytest tests/test_windows_msi_installer.py tests/test_check_msi.py`, then the full set once: `cargo fmt --check`, `make ci-rust`, `make test-windows`, `make check-windows`, `make test-clients`.
- [ ] R9. PR into `main` of partham20/freefall (not upstream); CI builds the MSI artifact.

### Retest on the real PC (after R9)
1. Start menu entry with the key only at User scope: the brain window's note names the variable and "user environment variables"; the key itself is never shown.
2. Drive from PowerShell in Windows Terminal, terminal in front: it minimizes, the task works in the app behind it, the terminal comes back at the end with nothing typed at the prompt.
3. Same from the Start menu (`cmd` window) and from classic conhost.
4. A step that asks: the box shows the step; Yes continues in the right window; No stops the task; no answer for 55 s stops it; Esc twice while the box is open stops everything and closes the box.
5. With `--yes` or stdin from a file: the same step is denied without a box.
6. Report the Windows build, whether Windows Terminal is the default terminal, display scaling.
