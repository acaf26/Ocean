# Windows Drive, round 2: fixes from the first real-PC test

Base: main at 2d6b58c. Read [DESIGN.md](DESIGN.md) first. Paths are relative to the repo root.
Nothing here changes `keys.rs` mapping or pacing, the drive consent gate, or the Linux client's behaviour.

## 1. Problem from the test

Run from PowerShell in a loop: `freefall-windows.exe --mode drive --drive-consent --seconds 300 --text <task>`.

1. **Drive typed into its own terminal.** Run 1 ("open gmail in chrome"): one command ran, the task ended, and
   the planner's sentence was sitting at the script's next prompt. The terminal had focus (the user had just
   pressed Enter in it), so keys went to the console input buffer and the parent shell read them as the next
   task: run 2 was started by text the agent typed. With a trailing Enter this needs no human at all.
   The log does not print command lines, so which line c_1 was is not known.
2. **Every confirmation stops the task.** Run 2: `confirm false: type "https://mail.google.com\n"`. The
   session answers `confirm.request` from `ClientConfig.confirm`, always `ConfirmPolicy::Deny`
   (`core/src/session.rs:429`), and the brain stops on a denial (`server/dispatch.py:567`). With the offline
   `local` checker, ordinary steps ask, so most real tasks die here.
3. **Key not found from the Start menu.** `OPENROUTER_API_KEY` was set at User scope (HKCU\Environment) after
   login. Explorer keeps its old environment, so `freefall.cmd` and the brain it starts never see the key.

Also found while reading: in Drive the brain stops on *any* client refusal (`recoverable`,
`server/dispatch.py:392`, allows only background and dry-run), so a guard that refuses a step would end the
task unless the brain learns that this one refusal is safe to recover from.

## 2. Decisions

### D1. Ask with a topmost Yes/No box, not on stdin
A `MessageBoxW` (`MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2 | MB_TOPMOST | MB_SETFOREGROUND`, no owner) on
a helper thread.
- stdin loses: D3 minimizes the terminal; reading a line blocks the session thread (no frames, no Esc poll,
  no ping answers); and focusing the terminal is exactly the state D3 forbids.
- Default button is No, so a stray Enter or Space denies. `MB_YESNO` has no Cancel, so one Esc does nothing.
- Windows may refuse to give a background process the foreground; `MB_TOPMOST` keeps the box visible anyway.

### D2. The ask never blocks the session
Core gets a small seam: `Confirmer { begin(summary, timeout); poll() -> Option<bool>; cancel() }`. On
`confirm.request` the session calls `begin` and returns; `pump` (run every 100 ms by `wait_for_task`) calls
`poll`. Frames, pings and the hooks go on meanwhile.
- **While the question is open** the session passes `agent_busy = false` to the arbiter: answering with the
  mouse or keyboard is not a takeover. Esc twice is still `KillAll` (the arbiter checks it before `busy`):
  the session cancels the box, replies `approved: false`, and stops as today.
- **Timeout:** `clamp(countdown_s - 5, 5, 55)` seconds (the brain waits 60). No answer is No.
- **After Yes:** the Windows confirmer puts back the window that was in front before the box (saved
  `GetForegroundWindow`; closing the box normally re-activates it; if not, one `SetForegroundWindow`, which
  is allowed because our box held the foreground; checked for up to 500 ms). No `AttachThreadInput`: it is
  not needed here and it ties input queues together. If the old window cannot be brought back, the answer
  becomes **No** ("could not return to the window that was in front"): an approved `type` must not land
  somewhere else. If nothing was in front before, there is nothing to restore and Yes stands.
- **Settle:** after Yes the session waits until the user has been quiet for 300 ms (2 s cap) before
  replying, so the hand leaving the mouse does not interrupt the approved step.
- **Never auto-approve.** A confirmer exists only on a real Windows run in Drive or Background when stdin
  is a terminal and `--yes` was not given. Otherwise (no console, piped stdin, `--yes`, `--fake`, dry-run,
  guide, Linux) the session answers from `ConfirmPolicy::Deny` exactly as today. `ConfirmPolicy::Approve`
  stays test-only. A second request while one is open is denied.
- **Background mode gets the same box.** The alternative is the same dead task as today. It needs no
  foreground for its input, but the old foreground is restored the same way so the user's typing goes back
  where it was.
- The box shows the brain's `summary` (control characters replaced, cut at 300 characters), the seconds
  left at the start, and "Esc twice stops everything". The summary is data: nothing in it is interpreted.

### D3. Freefall never types or clicks into its own terminal
Three layers, each useful alone:
1. **Get out of the way.** In Drive, after the last terminal question (recipients consent) and before the
   first capture, minimize our terminal window if it is in front. Windows then activates the app behind it
   (in the test: Chrome), and the terminal, with whatever is printed in it, is not in the frames sent to
   the hosted model. Restored (`SW_RESTORE`) by a drop guard when the run ends, on every exit path, only if
   we minimized it. The notice says so. No flag for it.
2. **Refuse.** Before every Drive batch: if the batch has key or text events and the foreground window is
   ours, or it moves, presses or scrolls at a point whose top-level window is ours, nothing is sent and the
   command fails with `own_terminal: Freefall's own terminal is in front or under the pointer; click the
   target app's window or its taskbar button first`. Between typed characters the existing `TypingWatch`
   also stops when our terminal comes to the front. A click on another window is allowed while the
   terminal is in front (that is how the agent leaves it).
3. **Flush.** When a Drive run ends, `FlushConsoleInputBuffer` on stdin, so keys that reached the console
   by a path the check missed are never read by the shell as the next command.

**"Ours" is decided once at launch** (pure rule in `ownterm.rs`, facts gathered in `win/ownterm.rs`). A
top-level window is ours when any of these holds:
- A. it is `GetConsoleWindow()` or that window's root owner (`GetAncestor(GA_ROOTOWNER)`): classic conhost,
  and Windows Terminal builds that own the hidden pseudo console window;
- B. its process is ours or an ancestor of ours (Toolhelp parent chain, at most 8 steps, each parent must
  have started before its child, stop before the shell process from `GetShellWindow`, so Explorer and
  everything above it never count). Covers PowerShell in Windows Terminal, VS Code's terminal, cmd in conhost;
- C. it was the foreground window when `main` began **and** its class is `CASCADIA_HOSTING_WINDOW_CLASS` or
  `ConsoleWindowClass`. Covers Windows Terminal as default terminal started from the Start menu, where
  Terminal is not our ancestor and older builds do not own the pseudo window. The class test keeps a
  delayed start from marking Chrome as ours.

Comparing only `GetConsoleWindow()` would fail under Windows Terminal (it is a hidden window in another
process tree); comparing only process ids would fail for the Start menu handoff. Limit, documented: Freefall
cannot drive the terminal application that hosts it (any window of that process).

**The brain may recover from this one refusal in Drive.** `own_terminal` is checked before anything is
sent, so another turn is safe. `recoverable()` gets a Drive allow-list with this single code and a hint
("your own terminal is in front; click the app you need, do not type"). `MAX_RECOVERIES = 2` still applies.
Every other Drive refusal still stops the task.

### D4. Provider keys from the user environment: in the brain, not in cmd or Rust
On Windows only, `freefall serve` fills each **missing** key variable from `HKCU\Environment` before its
notes are computed. Names come from `cfg.key_envs` (defaults: `OPENROUTER_API_KEY`, `OPENAI_API_KEY`,
`ANTHROPIC_API_KEY`, `CLAUDE_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `DEEPSEEK_API_KEY`,
`AI_GATEWAY_API_KEY`, `OPENAI_COMPATIBLE_API_KEY`, `OLLAMA_API_KEY`, `DEEPGRAM_API_KEY`, `TYPESAFE_API_KEY`,
`DASHSCOPE_API_KEY`, `FREEFALL_DEXTER_KEY`, plus any `--key-env` / config name).
- One place covers all three ways a brain starts (Start menu launcher, the client's own start,
  `freefall-brain.cmd` by hand) and honours custom key names, which a launcher cannot know.
- No `reg query` parsing in cmd (keys with `&`, `^`, `%`, `!`), no new unsafe Rust; plain `winreg`, tested
  with pytest on any OS through an injected reader.
- A set process variable always wins. Only key variables are read: never base URLs (they decide where the
  screen goes) and never model choices. `--only-named-hosted` is unchanged, so a found key still cannot
  pick a hosted checker or speech model by itself.
- Never printed: the note names the variable only ("uses OPENROUTER_API_KEY, from your Windows user
  environment variables"). Values enter `os.environ`, so `redact.py` covers them as before.
- Opt out: `FREEFALL_NO_USER_ENV_KEYS=1`. HKLM is not read.
This differs from "launcher and/or client" in the ask; the result is the same and neither needs a change.

## 3. Exact changes per file

**`clients/core/src/safety.rs`**
- `pub trait Confirmer { fn begin(&mut self, summary: &str, timeout: Duration); fn poll(&mut self) -> Option<bool>; fn cancel(&mut self); }`
- `pub fn confirm_timeout(countdown_s: f64) -> Duration` (clamp above; NaN or negative gives 5 s).

**`clients/core/src/session.rs`**
- Fields: `confirmer: Option<Box<dyn Confirmer>>`, `asking: Option<Asking { confirm_id, summary, deadline, yes_at: Option<Instant> }>`, `last_user: Option<Instant>`. `pub fn set_confirmer`.
- `BrainEvent::ConfirmRequest`: if `confirmer.is_some() && !stopped && asking.is_none()`, log
  `confirm asked: <summary>`, `begin`, set `asking`; else the current policy reply, unchanged.
- `fn poll_confirm()` at the top of `pump`: deadline passed gives `cancel` + No ("no answer"); `poll()`
  `Some(false)` gives No; `Some(true)` starts settle and replies Yes when quiet. One helper
  `finish_confirm(approved, why)` sends `confirm.reply`, logs `confirm <approved>: <summary> (<why>)`
  (same prefix as today), clears `asking`.
- `on_user_event`: record `last_user` for untagged events; `busy` is false while `asking`; on `KillAll`
  call `cancel` and `finish_confirm(false, "stopped")` before the nack.
- Label `Paused`/`Listening` while asking, and `Drop`: `cancel` (reply No when the socket is still up).

**`clients/core/src/fakes.rs`**: `FakeConfirmer` (scripted `poll` answers, shared record of summaries,
timeouts and cancels).

**`clients/core/src/runner.rs`**
- `RunHooks` gains `confirmer: Option<Box<dyn Confirmer>>` (None in `fake()`) and
  `before_capture: Box<dyn FnMut()>` (no-op in `fake()`), called after `gate.check` and before
  `capture_once`. `run_with_output` passes the confirmer to `set_confirmer`.
- Struct literals that list every field get the two lines: `clients/linux/src/lib.rs:153`,
  `clients/linux/tests/xvfb_e2e.rs:232`, `core/tests/brain_e2e.rs`. Linux passes `None` and a no-op.

**`clients/windows/src/confirm.rs`** (new, pure): `TITLE = "Freefall: allow this step?"`,
`box_text(summary, seconds) -> String`, `clean(summary)`.

**`clients/windows/src/win/confirm.rs`** (new): `WinConfirmer`. `begin`: save the foreground HWND, spawn a
thread that sends its thread id, runs `MessageBoxW`, sends `IDYES`/other. `poll`: no result gives None; on
a result run the restore step (None while it waits), then `Some`. `cancel`: `EnumThreadWindows(thread)`,
and for the `#32770` dialog `PostMessageW(WM_COMMAND, IDNO)`; the result is ignored afterwards.

**`clients/windows/src/ownterm.rs`** (new, pure)
- `pub struct Own { windows: Vec<isize>, pids: Vec<u32> }`, `Own::none()`, `is_own(root_hwnd, pid) -> bool`.
- `ancestors(procs: &[Proc { pid, parent, started }], me, shell_pid) -> Vec<u32>` (rule B).
- `launch_window(front, class) -> Option<isize>` (rule C).
- `pub const OWN_TERMINAL: &str` (the error above).
- `require_not_own(events, cursor, own_at, front_is_own)`: calls the existing
  `keys::require_on_target(events, cursor, &|x, y| !own_at(x, y), !front_is_own)` and maps its error to
  `OWN_TERMINAL`. No change inside `keys.rs`.

**`clients/windows/src/win/ownterm.rs`** (new): `front() -> isize`; `detect(launch_front) -> Own`
(GetConsoleWindow, GetAncestor, IsWindowVisible, class name, Toolhelp snapshot, GetShellWindow);
`Minimized` guard: `minimize_if_front(&Own) -> Minimized`, `Drop` restores and flushes the console input.

**`clients/windows/src/win/input.rs`**: `WinInput { own: Own, .. }`. In `drive`, after the modifier guard
and before the Private-mode check: `ownterm::require_not_own(...)` using `GetAncestor(WindowFromPoint,
GA_ROOT)`, `GetForegroundWindow` and `probe::pid_of`. The `TypingWatch` `on_target` closure also requires
the front window not to be ours. Background path untouched.

**`clients/windows/src/win/mod.rs`**: `pub mod confirm; pub mod ownterm;`, `backends(target, background, own)`.

**`clients/windows/src/lib.rs`**
- `main`: first statement on Windows records `win::ownterm::front()`; pass it to `real`.
- `real`: in Drive, `own = detect(launch_front)`, else `Own::none()`. `interactive = stdin.is_terminal() &&
  !a.yes`. Hooks: `confirmer = Some(WinConfirmer)` when interactive and mode is Drive or Background;
  `before_capture` minimizes in Drive and stores the guard in a cell that `real` owns.
- `drive_notice(a, asks: bool)`: "Steps that need a confirmation ask you in a Yes/No box; no answer in 55
  seconds means No." or, when not interactive, the current "are denied" sentence. Add "This terminal is
  minimized while Freefall works and comes back when it ends; Freefall never types into it."

**`clients/windows/Cargo.toml`**: features `Win32_System_Console`, `Win32_System_Diagnostics_ToolHelp`.
No new crate.

**Brain**
- `src/freefall/winenv.py` (new): `fill_keys(names, environ=os.environ, read=None) -> list[str]`; `read`
  defaults to a `winreg` reader on `win32` and to "nothing" elsewhere; accepts `REG_SZ` and
  `REG_EXPAND_SZ`, strips, skips empty; returns the names it filled.
- `src/freefall/cli.py` `cmd_serve`: call it right after `_config_from_args` with every name in
  `cfg.key_envs`; `serve_notes` says "from your Windows user environment variables" for a filled name, and
  the win32 missing-key note drops "restart both the brain and Freefall" for "start Freefall again".
- `src/freefall/server/dispatch.py`: `RECOVERY_HINTS["own_terminal"]`; `DRIVE_RECOVERABLE = {"own_terminal"}`;
  `recoverable()` returns the hint in Drive only for those codes. Update the comment above the table.
- `protocol/freefall-protocol.v1.json`: add `own_terminal` to `x-client-errors`.

**Launcher and docs**: `freefall.cmd:186` notice line (same new sentence; the launcher runs in a console,
so it asks); `clients/windows/README.md` Drive section (confirmation box, own-terminal rule and its limit,
key lookup); `docs/release-notes/unreleased.md`.

## 4. Tests (all on Linux with fakes unless marked)

- `core/src/safety.rs`: `confirm_timeout` for 60, 3, 0, NaN, 1e9.
- `core/tests/session_fake.rs` with `FakeConfirmer` and the scripted transport:
  yes gives `approved: true` and the next command posts; no and timeout give `false`; no confirmer gives
  `false` at once (today's behaviour, also in a dry-run and a `--yes` style config); user clicks and keys
  while asking send no `input.nack`; Esc twice while asking cancels, replies `false`, sends the Escape
  nack and stops; settle: Yes is not sent while events keep coming and is sent after the quiet gap or the
  cap; a second request while asking is denied; `Paused` while asking cancels.
- `core/src/runner.rs` (stub brain): `before_capture` runs once, after consent, before the first frame, and
  not at all on a run without `--text`; a hooks confirmer reaches the session.
- `windows/src/confirm.rs`: text has the summary, the seconds and "Esc twice"; control characters and a
  2,000-character summary are cleaned and cut; ASCII-only chrome.
- `windows/src/ownterm.rs`: `ancestors` (PowerShell under Terminal under Explorer stops before Explorer;
  a parent that started after its child is dropped: pid reuse; a cycle ends; depth cap); rule C accepts
  only the two classes; `require_not_own`: typing with our terminal in front is refused, a click on
  another window with it in front passes, a click or scroll on it is refused, key-up and button-up pass.
- `windows/src/lib.rs`: notice text for both cases (update `...confirmation are denied` assertion).
- `clients/windows/tests/e2e_windows.rs` (CI desktop, Windows only): `detect` contains the test's console
  or process; a batch typed with an own window in front returns `own_terminal` and sends nothing;
  `WinConfirmer` begin then cancel ends with no window left and `poll` not `Some(true)`.
- pytest: `tests/test_winenv_keys.py` (fills only missing names, process value wins, empty skipped,
  opt-out, non-Windows reads nothing, the value never appears in `serve_notes` output);
  `tests/test_drive_own_terminal_recovery.py` (`recoverable("own_terminal: ...", "drive")` gives the hint,
  `off_target_window` in Drive still gives None, third refusal in a row stops);
  `tests/test_windows_msi_installer.py` notice line.
- Gates: `cargo fmt --check`, `make ci-rust`, `make test-windows`, `make check-windows`, `make test-clients`,
  the pytest files above plus `tests/test_protocol_spec.py tests/test_missing_key.py`.

## 5. Risks

- None of the new Win32 code has run on a real PC: foreground rules, the Toolhelp walk and the box cancel
  are the parts to watch. Each fails safe: if the terminal is not identified, layers 1 and 2 do nothing
  (as today) and layer 3 still flushes; a failed restore means No; a failed cancel leaves a box whose
  answer is ignored.
- The box can open behind a full-screen exclusive app. Timeout gives No.
- With the offline checker many steps ask. That is the brain's policy; this round only makes Yes possible.
- Rule B blocks every window of the hosting process (all Windows Terminal windows, all VS Code windows).
- An elevated terminal cannot be minimized from a normal process; then only layers 2 and 3 apply.
- Reading HKCU adds a key the process did not have. Limited to key names the config already trusts, with
  an opt-out; it cannot change where data goes.
- `RunHooks` grows by two fields: every full struct literal must be touched (compiler finds them).

## 6. Out of scope

- Printing each command's line next to its result (it would have named c_1). Small, separate change.
- A real window or tray UI, remembering answers ("always allow"), or approving from the terminal.
- Confirmations in dry-run and guide, and anything on Linux or macOS.
- An elevated-foreground guard, drag smoothing, HKLM keys, base URLs from the registry.
- Changing what the brain's checker asks about, or `MAX_RECOVERIES`.
