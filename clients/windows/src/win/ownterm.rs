//! The facts behind [`crate::ownterm`]: the console window, the process
//! chain above us, the shell, the window in front at launch. Also the Drive
//! run's terminal guard: minimized while Freefall works (so it is neither
//! typed into nor in the frames), restored at the end, and its pending
//! input dropped so nothing that reached it is read as the next command.

use std::time::{Duration, Instant};

use windows::Win32::Foundation::{CloseHandle, HWND};
use windows::Win32::System::Console::{FlushConsoleInputBuffer, GetConsoleWindow, GetStdHandle, STD_INPUT_HANDLE};
use windows::Win32::System::Diagnostics::ToolHelp::{
    CreateToolhelp32Snapshot, PROCESSENTRY32W, Process32FirstW, Process32NextW, TH32CS_SNAPPROCESS,
};
use windows::Win32::UI::WindowsAndMessaging::{
    GA_ROOT, GA_ROOTOWNER, GetAncestor, GetForegroundWindow, GetShellWindow, IsIconic, SW_MINIMIZE, SW_RESTORE,
    ShowWindowAsync,
};

use super::probe;
use crate::ownterm::{self, MAX_DEPTH, Own, Proc};

/// The window in front now (0 when none).
pub fn front() -> isize {
    // SAFETY: a plain read.
    unsafe { GetForegroundWindow() }.0 as isize
}

/// The top-level window that holds `h` (itself when it is one).
fn root(h: HWND) -> HWND {
    if h.0.is_null() {
        return h;
    }
    // SAFETY: a plain query; a stale handle yields null.
    let r = unsafe { GetAncestor(h, GA_ROOT) };
    if r.0.is_null() { h } else { r }
}

/// Is the window `h` (or the top-level window holding it) ours?
pub fn is_own_window(own: &Own, h: HWND) -> bool {
    if own.is_empty() || h.0.is_null() {
        return false;
    }
    let r = root(h);
    own.is_own(r.0 as isize, probe::pid_of(r))
}

/// Every process's parent (Toolhelp snapshot), empty on failure.
fn parents() -> Vec<(u32, u32)> {
    let mut out = Vec::new();
    // SAFETY: the snapshot handle is closed below; the entry is a sized out struct.
    unsafe {
        let Ok(snap) = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) else {
            return out;
        };
        let mut e = PROCESSENTRY32W {
            dwSize: size_of::<PROCESSENTRY32W>() as u32,
            ..Default::default()
        };
        let mut ok = Process32FirstW(snap, &mut e).is_ok();
        while ok {
            out.push((e.th32ProcessID, e.th32ParentProcessID));
            ok = Process32NextW(snap, &mut e).is_ok();
        }
        let _ = CloseHandle(snap);
    }
    out
}

/// Rule B: our pid and the pids above it. Start times are read only for the
/// few processes on the way up; one that cannot be read ends the walk.
fn chain_above_us(shell_pid: u32) -> Vec<u32> {
    let me = std::process::id();
    let parents = parents();
    let parent_of = |pid: u32| parents.iter().find(|(p, _)| *p == pid).map(|(_, parent)| *parent);
    let mut procs = Vec::new();
    let mut pid = me;
    for _ in 0..=MAX_DEPTH {
        let Some(parent) = parent_of(pid) else {
            break;
        };
        let Some(started) = probe::start_time(pid) else {
            break;
        };
        procs.push(Proc { pid, parent, started });
        if parent == 0 || procs.iter().any(|p| p.pid == parent) {
            break;
        }
        pid = parent;
    }
    ownterm::ancestors(&procs, me, shell_pid)
}

/// Which windows and processes are ours (rules A, B, C), decided once at
/// launch. `launch_front` is the window that was in front when `main`
/// began. Nothing found is fine: the checks then refuse nothing.
pub fn detect(launch_front: isize) -> Own {
    let mut windows = Vec::new();
    // SAFETY: plain queries; null results are skipped.
    unsafe {
        // A: the console window and its root owner.
        let console = GetConsoleWindow();
        if !console.0.is_null() {
            windows.push(console.0 as isize);
            let owner = GetAncestor(console, GA_ROOTOWNER);
            windows.push(owner.0 as isize);
        }
    }
    // C: a terminal that was in front at launch.
    let launch = probe::hwnd(launch_front);
    windows.extend(ownterm::launch_window(launch_front, &probe::class_name(launch)));
    // B: our process and its ancestors, stopping below the shell.
    // SAFETY: a plain read.
    let shell = unsafe { GetShellWindow() };
    let shell_pid = if shell.0.is_null() { 0 } else { probe::pid_of(shell) };
    Own::new(windows, chain_above_us(shell_pid))
}

/// The Drive run's terminal guard. Dropping it restores the window it
/// minimized (only that one, only if it did) and drops the console's
/// pending input, on every exit path.
pub struct Minimized {
    window: Option<isize>,
}

/// Minimize our terminal if it is in front; Windows then activates the
/// window behind it. Waits up to a second for it to go. A window that does
/// not minimize (an elevated terminal refuses a normal process) is left as
/// it is and never "restored".
pub fn minimize_if_front(own: &Own) -> Minimized {
    // SAFETY: a plain read.
    let front = root(unsafe { GetForegroundWindow() });
    if !is_own_window(own, front) {
        return Minimized { window: None };
    }
    // SAFETY: ShowWindowAsync posts the request; IsIconic is a plain read.
    unsafe {
        if IsIconic(front).as_bool() || !ShowWindowAsync(front, SW_MINIMIZE).as_bool() {
            return Minimized { window: None };
        }
        let deadline = Instant::now() + Duration::from_secs(1);
        while !IsIconic(front).as_bool() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(20));
        }
        if !IsIconic(front).as_bool() {
            return Minimized { window: None };
        }
    }
    Minimized {
        window: Some(front.0 as isize),
    }
}

impl Minimized {
    /// The window this guard minimized, if any.
    pub fn window(&self) -> Option<isize> {
        self.window
    }
}

/// Drop whatever is waiting in our console's input, so keys that reached it
/// are never read by the shell as the next command. Not a console: nothing.
pub fn flush_console_input() {
    // SAFETY: the standard input handle is not owned by us (never closed);
    // flushing a handle that is not a console only fails.
    unsafe {
        if let Ok(stdin) = GetStdHandle(STD_INPUT_HANDLE) {
            let _ = FlushConsoleInputBuffer(stdin);
        }
    }
}

impl Drop for Minimized {
    fn drop(&mut self) {
        flush_console_input();
        if let Some(w) = self.window.take() {
            // SAFETY: posts a restore to the window we minimized; a stale handle fails harmlessly.
            unsafe {
                let _ = ShowWindowAsync(probe::hwnd(w), SW_RESTORE);
            }
        }
    }
}
