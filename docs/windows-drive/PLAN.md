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
