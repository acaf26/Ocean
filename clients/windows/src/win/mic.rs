//! The microphone, for push to talk: the default input device through
//! waveIn, as PCM16 24 kHz mono (Windows converts from the device's own
//! format). Nothing is recorded before the user accepted the run and
//! nothing is kept: each buffer goes to the brain on this computer.

use std::io::IsTerminal;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use freefall_client_core::backend::Recorder;
use windows::Win32::Media::Audio::{
    CALLBACK_NULL, HWAVEIN, WAVE_FORMAT_PCM, WAVE_MAPPER, WAVEFORMATEX, WAVEHDR, WHDR_DONE, waveInAddBuffer,
    waveInClose, waveInOpen, waveInPrepareHeader, waveInReset, waveInStart, waveInUnprepareHeader,
};
use windows::core::PSTR;

use crate::talk;

const BUFFERS: usize = 8;
const HDR: u32 = std::mem::size_of::<WAVEHDR>() as u32;

/// An open, recording input device. The buffers and headers stay where they
/// are for as long as the device holds them (until `Drop` resets it).
struct Mic {
    handle: HWAVEIN,
    headers: Box<[WAVEHDR]>,
    data: Vec<Box<[u8]>>,
    /// The buffer the device fills next (it fills them in the order queued).
    next: usize,
}

impl Mic {
    fn open() -> Result<Mic, String> {
        let format = WAVEFORMATEX {
            wFormatTag: WAVE_FORMAT_PCM as u16,
            nChannels: 1,
            nSamplesPerSec: talk::SAMPLE_RATE,
            nAvgBytesPerSec: talk::SAMPLE_RATE * 2,
            nBlockAlign: 2,
            wBitsPerSample: 16,
            cbSize: 0,
        };
        let mut handle = HWAVEIN::default();
        // SAFETY: `handle` and `format` live across the call; no callback.
        let code = unsafe { waveInOpen(Some(&mut handle), WAVE_MAPPER, &format, None, None, CALLBACK_NULL) };
        if code != 0 {
            return Err(talk::no_microphone(code));
        }
        let mut data: Vec<Box<[u8]>> = (0..BUFFERS)
            .map(|_| vec![0u8; talk::CHUNK_BYTES].into_boxed_slice())
            .collect();
        let headers: Box<[WAVEHDR]> = data
            .iter_mut()
            .map(|d| WAVEHDR {
                lpData: PSTR(d.as_mut_ptr()),
                dwBufferLength: d.len() as u32,
                ..Default::default()
            })
            .collect();
        let mut mic = Mic {
            handle,
            headers,
            data,
            next: 0,
        };
        for i in 0..BUFFERS {
            mic.queue(i)?;
        }
        // SAFETY: an open device with its buffers queued.
        let code = unsafe { waveInStart(mic.handle) };
        if code != 0 {
            return Err(talk::no_microphone(code));
        }
        Ok(mic)
    }

    /// Hand buffer `i` (back) to the device.
    fn queue(&mut self, i: usize) -> Result<(), String> {
        let header: *mut WAVEHDR = &mut self.headers[i];
        // SAFETY: the header and its buffer are boxed and outlive the device
        // (Drop resets and unprepares before they are freed); the device does
        // not hold this header now (it is new, or it was returned done).
        unsafe {
            (*header).dwFlags = 0;
            (*header).dwBytesRecorded = 0;
            let mut code = waveInPrepareHeader(self.handle, header, HDR);
            if code == 0 {
                code = waveInAddBuffer(self.handle, header, HDR);
            }
            if code != 0 {
                return Err(talk::no_microphone(code));
            }
        }
        Ok(())
    }

    /// The next filled buffer, if the device has returned it.
    fn take(&mut self) -> Option<(usize, usize)> {
        let i = self.next;
        let header: *const WAVEHDR = &self.headers[i];
        // SAFETY: the driver writes these fields from its own thread; read
        // them as they are now. Once DONE is set the buffer is ours again.
        let (flags, recorded) = unsafe {
            (
                std::ptr::read_volatile(&raw const (*header).dwFlags),
                std::ptr::read_volatile(&raw const (*header).dwBytesRecorded),
            )
        };
        if flags & WHDR_DONE == 0 {
            return None;
        }
        self.next = (i + 1) % BUFFERS;
        Some((i, (recorded as usize).min(talk::CHUNK_BYTES)))
    }
}

impl Drop for Mic {
    fn drop(&mut self) {
        // SAFETY: reset returns every queued buffer; then nothing of ours is
        // held by the device and it can be closed.
        unsafe {
            waveInReset(self.handle);
            for header in self.headers.iter_mut() {
                waveInUnprepareHeader(self.handle, header, HDR);
            }
            waveInClose(self.handle);
        }
    }
}

/// Records from the default microphone until Enter (or `talk::MAX_RECORDING`).
pub fn recorder() -> Recorder {
    Box::new(|sink| {
        let pipe = std::env::var(talk::PIPE_ENV).ok();
        if !talk::can_end(std::io::stdin().is_terminal(), pipe.as_deref()) {
            return Err(talk::NEEDS_TERMINAL.into());
        }
        let mut mic = Mic::open()?;
        println!("{}", talk::PROMPT);
        let enter = Arc::new(AtomicBool::new(false));
        let pressed = enter.clone();
        std::thread::spawn(move || {
            let mut line = String::new();
            let _ = std::io::stdin().read_line(&mut line);
            pressed.store(true, Ordering::SeqCst);
        });
        let start = Instant::now();
        loop {
            while let Some((i, n)) = mic.take() {
                sink(&mic.data[i][..n])?;
                mic.queue(i)?;
            }
            if talk::over(enter.load(Ordering::SeqCst), start.elapsed()) {
                break;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        // Stop: the device returns what it holds, the last one part full.
        // SAFETY: an open device.
        unsafe { waveInReset(mic.handle) };
        for _ in 0..BUFFERS {
            match mic.take() {
                Some((i, n)) if n > 0 => sink(&mic.data[i][..n])?,
                Some(_) => {}
                None => break,
            }
        }
        Ok(())
    })
}
