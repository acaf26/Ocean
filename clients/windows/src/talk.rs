//! Push to talk in the terminal: what the user is told and when a recording
//! ends. The recording itself is `win::mic` (Windows only); everything
//! decided here is tested on any OS.

use std::time::Duration;

/// The brain's `audio_in`: PCM16 little endian, mono.
pub const SAMPLE_RATE: u32 = 24_000;
/// One buffer handed to the brain: 100 ms.
pub const CHUNK_BYTES: usize = (SAMPLE_RATE as usize / 10) * 2;
/// The longest recording. The brain drops a recording past 120 s; this
/// stops a little before, so a forgotten microphone still gets an answer.
pub const MAX_RECORDING: Duration = Duration::from_secs(110);

/// Printed when the microphone is open.
pub const PROMPT: &str = "Listening. Say what you want done, then press Enter.";
/// `--talk` without a terminal: nobody can press Enter to end the recording.
pub const NEEDS_TERMINAL: &str = "--talk needs a terminal: the recording ends when you press Enter";

/// Set by the Ocean window: it has no terminal, and ends the recording by
/// writing a line to the client's stdin.
pub const PIPE_ENV: &str = "FREEFALL_TALK_PIPE";

/// May a recording start? Someone must be able to end it: a terminal
/// (Enter), or the Ocean window (`pipe`: the value of [`PIPE_ENV`]). A script
/// with stdin from nowhere would otherwise send an empty recording.
pub fn can_end(terminal: bool, pipe: Option<&str>) -> bool {
    terminal || pipe == Some("1")
}

/// Is the recording over? `enter`: the user pressed Enter.
pub fn over(enter: bool, elapsed: Duration) -> bool {
    enter || elapsed >= MAX_RECORDING
}

/// What to say when Windows gives no microphone (`code`: the waveIn error).
pub fn no_microphone(code: u32) -> String {
    format!(
        "no microphone could be opened (Windows sound error {code}). Plug one in or pick it in Settings > \
         System > Sound > Input, and turn on Settings > Privacy & security > Microphone > Let desktop apps \
         access your microphone; or type the request instead"
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_recording_ends_on_enter_or_before_the_brains_limit() {
        assert!(!over(false, Duration::from_secs(5)));
        assert!(over(true, Duration::ZERO));
        assert!(over(false, MAX_RECORDING));
        // The brain refuses a recording longer than 120 s (MAX_TALK_S).
        assert!(MAX_RECORDING < Duration::from_secs(120));
        assert_eq!(CHUNK_BYTES, 4800, "100 ms of 24 kHz mono PCM16");
        assert!(no_microphone(2).contains("error 2"));
        // Enter in a terminal or the Ocean window's line ends it; nothing else.
        assert!(can_end(true, None) && can_end(false, Some("1")));
        assert!(!can_end(false, None) && !can_end(false, Some("0")));
    }
}
