//! FFmpeg encoder pipe. Frames arrive as tightly packed RGBA and go straight
//! into stdin; Intel Quick Sync does the encode on the iGPU.
//!
//! Writes to a `.part.mp4` and renames on success, so a failed render never
//! leaves a half-written file that later gates treat as real output.

use anyhow::{bail, Context, Result};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};

pub struct EncodeOptions<'a> {
    pub out: &'a Path,
    pub width: u32,
    pub height: u32,
    pub fps: u32,
    /// e.g. h264_qsv, hevc_qsv, libx264
    pub codec: &'a str,
    pub bitrate: &'a str,
    pub audio: Option<&'a Path>,
    /// Exact video duration in seconds (audio is padded/trimmed to it).
    pub duration: f64,
}

fn part_path(out: &Path) -> PathBuf {
    let stem = out.file_stem().and_then(|s| s.to_str()).unwrap_or("render");
    let ext = out.extension().and_then(|s| s.to_str()).unwrap_or("mp4");
    out.with_file_name(format!("{stem}.part.{ext}"))
}

fn memory_hint(log: &str) -> &'static str {
    let lower = log.to_lowercase();
    if lower.contains("cannot allocate memory") || lower.contains("out of memory") {
        "\n[hint] the machine is low on RAM (16 GB is shared with the iGPU). Close other apps and retry."
    } else {
        ""
    }
}

pub struct FfmpegEncoder {
    child: Child,
    stdin: Option<ChildStdin>,
    stderr_thread: Option<std::thread::JoinHandle<String>>,
    out: PathBuf,
    part: PathBuf,
}

impl FfmpegEncoder {
    pub fn new(opts: EncodeOptions<'_>) -> Result<Self> {
        if let Some(parent) = opts.out.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let part = part_path(opts.out);

        let mut cmd = Command::new("ffmpeg");
        cmd.arg("-y")
            .arg("-hide_banner")
            .arg("-loglevel")
            .arg("error")
            .arg("-f")
            .arg("rawvideo")
            .arg("-pix_fmt")
            .arg("rgba")
            .arg("-s")
            .arg(format!("{}x{}", opts.width, opts.height))
            .arg("-r")
            .arg(opts.fps.to_string())
            .arg("-i")
            .arg("pipe:0");

        if let Some(audio) = opts.audio {
            cmd.arg("-i").arg(audio);
        }

        cmd.arg("-c:v")
            .arg(opts.codec)
            .arg("-b:v")
            .arg(opts.bitrate);
        if !opts.codec.contains("qsv") {
            // QSV handles its own conversion; software encoders must not emit 4:4:4.
            cmd.arg("-pix_fmt").arg("yuv420p");
        }

        if opts.audio.is_some() {
            cmd.arg("-map").arg("0:v").arg("-map").arg("1:a");
            // EBU R128 to YouTube's -14 LUFS, pad the tail so audio is never shorter
            // than the video (which used to kill the render through -shortest).
            cmd.arg("-af").arg("loudnorm=I=-14:TP=-1.0:LRA=11,apad");
            cmd.arg("-ar").arg("48000");
            cmd.arg("-c:a").arg("aac").arg("-b:a").arg("192k");
        } else {
            cmd.arg("-an");
        }

        cmd.arg("-t")
            .arg(format!("{:.3}", opts.duration))
            .arg("-movflags")
            .arg("+faststart")
            .arg(&part)
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::piped());

        let mut child = cmd
            .spawn()
            .with_context(|| format!("spawning ffmpeg for {}", opts.out.display()))?;
        let stdin = child.stdin.take();
        // Drain stderr continuously: a full pipe would block ffmpeg and deadlock
        // the render while we wait on it.
        let stderr = child.stderr.take();
        let stderr_thread = std::thread::spawn(move || {
            let mut buf = String::new();
            if let Some(mut s) = stderr {
                let _ = s.read_to_string(&mut buf);
            }
            buf
        });

        Ok(Self {
            child,
            stdin,
            stderr_thread: Some(stderr_thread),
            out: opts.out.to_path_buf(),
            part,
        })
    }

    pub fn write_frame(&mut self, rgba: &[u8]) -> Result<()> {
        let result = match self.stdin.as_mut() {
            Some(stdin) => stdin.write_all(rgba),
            None => bail!("encoder stdin already closed"),
        };
        if let Err(err) = result {
            // Surface ffmpeg's own message instead of a bare broken pipe.
            drop(self.stdin.take());
            let _ = self.child.wait();
            let log = self
                .stderr_thread
                .take()
                .and_then(|h| h.join().ok())
                .unwrap_or_default();
            let _ = std::fs::remove_file(&self.part);
            bail!(
                "writing frame to ffmpeg failed ({err}); ffmpeg said: {}{}",
                log.trim(),
                memory_hint(&log)
            );
        }
        Ok(())
    }

    pub fn finish(mut self) -> Result<PathBuf> {
        drop(self.stdin.take());
        let status = self.child.wait().context("waiting for ffmpeg")?;
        let err = self
            .stderr_thread
            .take()
            .and_then(|h| h.join().ok())
            .unwrap_or_default();
        if !status.success() {
            let _ = std::fs::remove_file(&self.part);
            bail!(
                "ffmpeg failed ({}): {}{}",
                status,
                err.trim(),
                memory_hint(&err)
            );
        }
        std::fs::rename(&self.part, &self.out).with_context(|| {
            format!("renaming {} to {}", self.part.display(), self.out.display())
        })?;
        Ok(self.out.clone())
    }
}

impl Drop for FfmpegEncoder {
    fn drop(&mut self) {
        if self.stdin.is_some() {
            let _ = self.child.kill();
            let _ = self.child.wait();
            if let Some(h) = self.stderr_thread.take() {
                let _ = h.join();
            }
            let _ = std::fs::remove_file(&self.part);
        }
    }
}
