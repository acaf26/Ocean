//! The real Windows backends. Compiled on Windows only; every decision they
//! make lives in the OS-neutral modules next to this one, tested on any OS.

pub mod ax;
pub mod capture;
pub mod confirm;
pub mod input;
pub mod jpeg;
pub mod mic;
pub mod monitor;
pub mod ownterm;
pub mod probe;

use freefall_client_core::backend::Backends;
use freefall_client_core::privacy::TargetBinding;
use windows::Win32::System::Com::{COINIT_MULTITHREADED, CoInitializeEx};
use windows::Win32::UI::HiDpi::{
    AreDpiAwarenessContextsEqual, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, GetThreadDpiAwarenessContext,
    SetProcessDpiAwarenessContext,
};

use crate::ownterm::Own;
use crate::winlist;

/// Said when a run that acts did not get per-monitor DPI awareness v2.
pub const NOT_DPI_AWARE: &str = "Windows did not give Ocean per-monitor DPI awareness, so on a scaled display \
     its clicks would land in the wrong place; nothing was done. Check that no compatibility setting overrides \
     high DPI scaling for freefall-windows.exe (Properties, Compatibility, Change high DPI settings), then run again.";

/// Once per process, on the thread that runs the session: per-monitor DPI
/// awareness (every coordinate is a physical pixel) and a COM apartment.
/// `acting` (Drive, Background): the awareness must really be per-monitor
/// v2, or an error. Capture is in physical pixels; with any other awareness
/// (a compatibility setting can force one) the metrics input uses are
/// scaled and every click would miss.
pub fn init(acting: bool) -> Result<(), String> {
    // SAFETY: process-wide settings, called before any window or COM object.
    unsafe {
        // Fails when already set (by a manifest): fine if it is the same one,
        // which the check below makes sure of before anything acts.
        let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        if acting
            && !AreDpiAwarenessContextsEqual(
                GetThreadDpiAwarenessContext(),
                DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
            )
            .as_bool()
        {
            return Err(NOT_DPI_AWARE.into());
        }
        let hr = CoInitializeEx(None, COINIT_MULTITHREADED);
        if hr.is_err() {
            return Err(format!("COM: {}", windows::core::Error::from(hr)));
        }
    }
    Ok(())
}

/// The app instance for `--private NAME`: the process of the topmost visible
/// window whose executable is NAME.exe (a Store app's through its frame).
/// When none matches, the error lists the windows that were considered.
pub fn find_target(name: &str) -> Result<TargetBinding, String> {
    winlist::find_target_in(
        &probe::raw_windows(),
        name,
        &probe::memo_start_time(),
        &probe::image_path,
        &probe::title,
    )
}

/// Capture, UI Automation, input and the process probe. `target` is the
/// bound instance in Private mode; None for full screen. `own`: what Drive
/// input must never reach (Ocean's own terminal), `Own::none()` otherwise.
pub fn backends(target: Option<TargetBinding>, background: bool, own: Own) -> Result<Backends, String> {
    Ok(Backends {
        capture: Box::new(capture::WinCapture::new(target)?),
        ax: Box::new(ax::WinAx::new(background)?),
        input: Box::new(input::WinInput::new(own)),
        probe: Box::new(probe::WinProbe),
    })
}
