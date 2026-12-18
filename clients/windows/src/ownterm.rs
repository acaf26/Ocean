//! Freefall never types or clicks into its own terminal (Round 2, D3). Pure
//! and tested on any OS: which windows are "ours" is decided once at launch
//! from facts `win::ownterm` gathers, and every Drive batch is checked
//! against them before anything is sent.
//!
//! A top-level window is ours when
//! - A. it is the console window or its root owner (classic conhost, and
//!   Windows Terminal builds that own the hidden pseudo console window);
//! - B. its process is ours or an ancestor of ours ([`ancestors`]): the
//!   terminal app that hosts the shell that started us;
//! - C. it was in front when Freefall started and is a terminal's window
//!   ([`launch_window`]): Windows Terminal as the default terminal started
//!   from the Start menu, which is not our ancestor.
//!
//! Limit: Freefall cannot drive the terminal application that hosts it
//! (any window of that process).

use freefall_client_core::plan::PlannedEvent;

use crate::keys;

/// The refusal for a batch that would reach our own terminal. Nothing was
/// sent, so the brain may plan another step (the only Drive refusal it
/// recovers from).
pub const OWN_TERMINAL: &str = "own_terminal: Freefall's own terminal is in front or under the pointer; \
     click the target app's window or its taskbar button first";

/// Window classes of a terminal: Windows Terminal and classic conhost.
pub const TERMINAL_CLASSES: [&str; 2] = ["CASCADIA_HOSTING_WINDOW_CLASS", "ConsoleWindowClass"];

/// How far up the parent chain a process still counts as ours.
pub const MAX_DEPTH: usize = 8;

/// The windows and processes that are ours, decided once at launch.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Own {
    windows: Vec<isize>,
    pids: Vec<u32>,
}

impl Own {
    /// Nothing is ours: no check refuses anything (not Drive, or nothing found).
    pub fn none() -> Self {
        Own::default()
    }

    /// Zero handles and pids are left out (they name nothing).
    pub fn new(windows: impl IntoIterator<Item = isize>, pids: impl IntoIterator<Item = u32>) -> Self {
        let mut own = Own::none();
        for w in windows {
            if w != 0 && !own.windows.contains(&w) {
                own.windows.push(w);
            }
        }
        for p in pids {
            if p != 0 && !own.pids.contains(&p) {
                own.pids.push(p);
            }
        }
        own
    }

    pub fn is_empty(&self) -> bool {
        self.windows.is_empty() && self.pids.is_empty()
    }

    /// Is the top-level window `root_hwnd`, of process `pid`, ours?
    pub fn is_own(&self, root_hwnd: isize, pid: u32) -> bool {
        (root_hwnd != 0 && self.windows.contains(&root_hwnd)) || (pid != 0 && self.pids.contains(&pid))
    }

    pub fn windows(&self) -> &[isize] {
        &self.windows
    }

    pub fn pids(&self) -> &[u32] {
        &self.pids
    }
}

/// One process from a Toolhelp snapshot: its parent and when it started
/// (any monotonic unit, e.g. FILETIME).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Proc {
    pub pid: u32,
    pub parent: u32,
    pub started: u64,
}

/// Rule B: `me` and its ancestors, nearest first, at most [`MAX_DEPTH`]
/// steps up. Each parent must still exist and have started before its
/// child (a parent id can be reused by a later process); the walk stops
/// before `shell_pid` (Explorer, from GetShellWindow), so the shell and
/// everything above it never count, and at a loop.
pub fn ancestors(procs: &[Proc], me: u32, shell_pid: u32) -> Vec<u32> {
    let find = |pid: u32| procs.iter().find(|p| p.pid == pid);
    let mut chain = vec![me];
    let Some(mut child) = find(me) else {
        return chain;
    };
    for _ in 0..MAX_DEPTH {
        let parent = child.parent;
        if parent == 0 || parent == shell_pid || chain.contains(&parent) {
            break;
        }
        let Some(p) = find(parent) else {
            break;
        };
        if p.started >= child.started {
            break; // started after its child: the pid was reused
        }
        chain.push(parent);
        child = p;
    }
    chain
}

/// Rule C: the window in front when Freefall started counts as ours only
/// when it is a terminal's window, so a delayed start cannot mark Chrome.
pub fn launch_window(front: isize, class: &str) -> Option<isize> {
    (front != 0 && TERMINAL_CLASSES.contains(&class)).then_some(front)
}

/// Checked for the whole batch before anything is sent: keys or text with
/// our terminal in front, or a move, press or scroll at a point whose
/// top-level window is ours, refuse the batch with [`OWN_TERMINAL`]. A click
/// on another window with the terminal in front passes (that is how the
/// agent leaves it); releasing (key up, button up) always passes. `cursor`
/// is where the pointer is now.
pub fn require_not_own(
    events: &[PlannedEvent],
    cursor: (f64, f64),
    own_at: &dyn Fn(f64, f64) -> bool,
    front_is_own: bool,
) -> Result<(), String> {
    keys::require_on_target(events, cursor, &|x, y| !own_at(x, y), !front_is_own).map_err(|_| OWN_TERMINAL.into())
}

#[cfg(test)]
mod tests {
    use super::*;
    use freefall_client_core::lines::Button;

    fn p(pid: u32, parent: u32, started: u64) -> Proc {
        Proc { pid, parent, started }
    }

    #[test]
    fn ancestors_climb_to_just_below_the_shell() {
        // explorer 10 > Terminal 20 > PowerShell 30 > freefall 40
        let procs = [p(10, 4, 1), p(20, 10, 2), p(30, 20, 3), p(40, 30, 4)];
        assert_eq!(ancestors(&procs, 40, 10), [40, 30, 20]);
        // No shell window (Explorer not running): System (4) is not listed, so the walk ends there.
        assert_eq!(ancestors(&procs, 40, 0), [40, 30, 20, 10]);
        // Not in the snapshot: only ourselves.
        assert_eq!(ancestors(&procs, 99, 10), [99]);
    }

    #[test]
    fn a_reused_parent_id_a_loop_and_a_long_chain_stop_the_walk() {
        // The shell 30 exited; 20 is a later process that took its parent's id.
        let reused = [p(20, 7, 50), p(30, 20, 3), p(40, 30, 4)];
        assert_eq!(ancestors(&reused, 40, 1), [40, 30]);
        // A loop in a corrupt snapshot ends.
        let looped = [p(1, 2, 0), p(2, 1, 0)];
        assert_eq!(ancestors(&looped, 1, 99), [1]);
        let looped = [p(1, 2, 5), p(2, 3, 4), p(3, 1, 3)];
        assert_eq!(ancestors(&looped, 1, 99), [1, 2, 3]);
        // At most MAX_DEPTH steps up.
        let chain: Vec<Proc> = (1..=20).map(|i| p(i, i + 1, u64::from(100 - i))).collect();
        let up = ancestors(&chain, 1, 0);
        assert_eq!(up.len(), MAX_DEPTH + 1);
        assert_eq!(up.last(), Some(&(MAX_DEPTH as u32 + 1)));
    }

    #[test]
    fn only_a_terminal_in_front_at_launch_counts() {
        assert_eq!(launch_window(5, "CASCADIA_HOSTING_WINDOW_CLASS"), Some(5));
        assert_eq!(launch_window(5, "ConsoleWindowClass"), Some(5));
        assert_eq!(launch_window(5, "Chrome_WidgetWin_1"), None);
        assert_eq!(launch_window(0, "ConsoleWindowClass"), None);
    }

    #[test]
    fn own_holds_windows_and_processes() {
        let own = Own::new([0, 7, 7], [0, 30, 40]);
        assert_eq!((own.windows(), own.pids()), (&[7][..], &[30, 40][..]));
        assert!(own.is_own(7, 999));
        assert!(own.is_own(8, 30));
        assert!(!own.is_own(8, 31));
        assert!(!own.is_own(0, 0));
        assert!(Own::none().is_empty() && !Own::none().is_own(7, 30));
    }

    #[test]
    fn our_terminal_never_gets_keys_clicks_or_scrolls() {
        // Our terminal covers x < 100.
        let own_at = |x: f64, _y: f64| x < 100.0;
        let typing = [
            PlannedEvent::KeyDown { key: "a".into() },
            PlannedEvent::KeyUp { key: "a".into() },
        ];
        let text = [PlannedEvent::Unicode { text: "hi".into() }];
        assert_eq!(
            require_not_own(&typing, (500.0, 5.0), &own_at, true),
            Err(OWN_TERMINAL.into())
        );
        assert_eq!(
            require_not_own(&text, (500.0, 5.0), &own_at, true),
            Err(OWN_TERMINAL.into())
        );
        assert_eq!(require_not_own(&typing, (500.0, 5.0), &own_at, false), Ok(()));

        // A click on another window while the terminal is in front: how the agent leaves it.
        let click = |x| {
            [
                PlannedEvent::MouseMove { x, y: 5.0 },
                PlannedEvent::MouseDown { button: Button::Left },
                PlannedEvent::MouseUp { button: Button::Left },
            ]
        };
        assert_eq!(require_not_own(&click(500.0), (50.0, 5.0), &own_at, true), Ok(()));
        assert_eq!(
            require_not_own(&click(50.0), (500.0, 5.0), &own_at, false),
            Err(OWN_TERMINAL.into())
        );
        // Pressing or scrolling where the pointer already is: on the terminal, refused.
        let press = [PlannedEvent::MouseDown { button: Button::Left }];
        let scroll = [PlannedEvent::Scroll { dx: 0, dy: -3 }];
        assert_eq!(
            require_not_own(&press, (50.0, 5.0), &own_at, false),
            Err(OWN_TERMINAL.into())
        );
        assert_eq!(
            require_not_own(&scroll, (50.0, 5.0), &own_at, false),
            Err(OWN_TERMINAL.into())
        );
        assert_eq!(require_not_own(&scroll, (500.0, 5.0), &own_at, true), Ok(()));
        // Letting go always passes.
        let ups = [
            PlannedEvent::KeyUp { key: "shift".into() },
            PlannedEvent::MouseUp { button: Button::Left },
        ];
        assert_eq!(require_not_own(&ups, (50.0, 5.0), &own_at, true), Ok(()));
        // The message starts with the code the brain recovers from.
        assert!(OWN_TERMINAL.starts_with("own_terminal:"));
    }
}
