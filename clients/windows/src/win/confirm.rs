//! The Yes/No box that asks the user about one step, on its own thread so
//! the session goes on (frames, pings, Esc twice) while the user decides.
//! The decisions (text, what a Yes needs afterwards) are in
//! [`crate::confirm`].
//!
//! The box has no owner and is topmost; No is the default button, so a stray
//! Enter or Space denies, and Yes/No has no Cancel, so one Esc does nothing.
//! After a Yes the window that was in front before the box must be back in
//! front, or the answer becomes No: an approved `type` must not land
//! somewhere else.

use std::sync::mpsc::{Receiver, TryRecvError, channel};
use std::time::{Duration, Instant};

use freefall_client_core::safety::Confirmer;
use windows::Win32::Foundation::{HWND, LPARAM, WPARAM};
use windows::Win32::System::Threading::GetCurrentThreadId;
use windows::Win32::UI::WindowsAndMessaging::{
    EnumThreadWindows, GetForegroundWindow, IDNO, IDYES, MB_DEFBUTTON2, MB_ICONQUESTION, MB_SETFOREGROUND, MB_TOPMOST,
    MB_YESNO, MessageBoxW, PostMessageW, SetForegroundWindow, WM_COMMAND,
};
use windows::core::{BOOL, HSTRING};

use super::probe;
use crate::confirm::{self, AfterYes};

/// The dialog class of a message box.
const DIALOG_CLASS: &str = "#32770";

enum FromBox {
    Thread(u32),
    Answer(bool),
}

enum State {
    Idle,
    Open {
        rx: Receiver<FromBox>,
        thread: Option<u32>,
        saved: isize,
    },
    Restoring {
        saved: isize,
        since: Instant,
        nudged: bool,
    },
}

/// One question at a time (the session never opens a second).
pub struct WinConfirmer {
    state: State,
    /// The thread of the last box, kept after cancel to find a late box.
    last_thread: Option<u32>,
}

impl Default for WinConfirmer {
    fn default() -> Self {
        Self::new()
    }
}

impl WinConfirmer {
    pub fn new() -> Self {
        WinConfirmer {
            state: State::Idle,
            last_thread: None,
        }
    }

    /// The box thread's message boxes (normally one, or none).
    fn boxes(thread: u32) -> Vec<HWND> {
        unsafe extern "system" fn collect(h: HWND, lparam: LPARAM) -> BOOL {
            // SAFETY: lparam is the &mut Vec<HWND> below, alive for the call.
            let out = unsafe { &mut *(lparam.0 as *mut Vec<HWND>) };
            if probe::class_name(h) == DIALOG_CLASS {
                out.push(h);
            }
            BOOL(1)
        }
        let mut found: Vec<HWND> = Vec::new();
        // SAFETY: the callback only pushes into `found`, which outlives the call.
        unsafe {
            let _ = EnumThreadWindows(thread, Some(collect), LPARAM(&mut found as *mut Vec<HWND> as isize));
        }
        found
    }

    /// Is a box of this confirmer on screen now (the end-to-end test)?
    pub fn box_open(&self) -> bool {
        self.thread().is_some_and(|t| !Self::boxes(t).is_empty())
    }

    fn thread(&self) -> Option<u32> {
        match &self.state {
            State::Open { thread: Some(t), .. } => Some(*t),
            _ => self.last_thread,
        }
    }
}

fn front() -> isize {
    // SAFETY: a plain read.
    unsafe { GetForegroundWindow() }.0 as isize
}

impl Confirmer for WinConfirmer {
    fn begin(&mut self, summary: &str, timeout: Duration) {
        self.cancel();
        let saved = front();
        let text = HSTRING::from(confirm::box_text(summary, timeout.as_secs()));
        let (tx, rx) = channel();
        let spawned = std::thread::Builder::new()
            .name("freefall-confirm".into())
            .spawn(move || {
                // SAFETY: a plain read of this thread's id.
                let _ = tx.send(FromBox::Thread(unsafe { GetCurrentThreadId() }));
                let title = HSTRING::from(confirm::TITLE);
                // SAFETY: both strings live for the call; no owner window.
                let answer = unsafe {
                    MessageBoxW(
                        None,
                        &text,
                        &title,
                        MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2 | MB_TOPMOST | MB_SETFOREGROUND,
                    )
                };
                let _ = tx.send(FromBox::Answer(answer == IDYES));
            });
        self.state = match spawned {
            Ok(_) => State::Open {
                rx,
                thread: None,
                saved,
            },
            // No thread, no box: poll answers No at once.
            Err(_) => State::Open {
                rx: channel().1,
                thread: None,
                saved,
            },
        };
    }

    fn poll(&mut self) -> Option<bool> {
        loop {
            match &mut self.state {
                State::Idle => return Some(false),
                State::Open { rx, thread, saved } => match rx.try_recv() {
                    Ok(FromBox::Thread(t)) => {
                        *thread = Some(t);
                        self.last_thread = Some(t);
                    }
                    Ok(FromBox::Answer(false)) | Err(TryRecvError::Disconnected) => {
                        self.state = State::Idle;
                        return Some(false);
                    }
                    Ok(FromBox::Answer(true)) => {
                        let saved = *saved;
                        self.state = State::Restoring {
                            saved,
                            since: Instant::now(),
                            nudged: false,
                        };
                    }
                    Err(TryRecvError::Empty) => return None,
                },
                State::Restoring { saved, since, nudged } => {
                    match confirm::after_yes(*saved, front(), since.elapsed(), *nudged) {
                        AfterYes::Yes => {
                            self.state = State::Idle;
                            return Some(true);
                        }
                        AfterYes::No => {
                            eprintln!("{}", confirm::NOT_RESTORED);
                            self.state = State::Idle;
                            return Some(false);
                        }
                        AfterYes::Nudge => {
                            *nudged = true;
                            // SAFETY: asks Windows to bring back the window that was in
                            // front; allowed because our box just held the foreground.
                            unsafe {
                                let _ = SetForegroundWindow(probe::hwnd(*saved));
                            }
                            return None;
                        }
                        AfterYes::Wait => return None,
                    }
                }
            }
        }
    }

    fn cancel(&mut self) {
        let open = matches!(self.state, State::Open { .. });
        // Read what the box thread said so far (its id may not be in yet).
        if let State::Open { rx, thread, .. } = &mut self.state {
            let deadline = Instant::now() + Duration::from_millis(200);
            while thread.is_none() && Instant::now() < deadline {
                match rx.recv_timeout(Duration::from_millis(20)) {
                    Ok(FromBox::Thread(t)) => *thread = Some(t),
                    Ok(FromBox::Answer(_)) | Err(_) => break,
                }
            }
            if let Some(t) = *thread {
                self.last_thread = Some(t);
            }
        }
        self.state = State::Idle;
        if !open {
            return;
        }
        let Some(thread) = self.last_thread else {
            return;
        };
        // The box may still be on its way: look for it a little while.
        let deadline = Instant::now() + Duration::from_millis(300);
        loop {
            let boxes = Self::boxes(thread);
            for b in &boxes {
                // SAFETY: posts "No" to our own box; its answer is ignored now.
                unsafe {
                    let _ = PostMessageW(Some(*b), WM_COMMAND, WPARAM(IDNO.0 as usize), LPARAM(0));
                }
            }
            if !boxes.is_empty() || Instant::now() >= deadline {
                break;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
    }
}

impl Drop for WinConfirmer {
    fn drop(&mut self) {
        self.cancel();
    }
}
