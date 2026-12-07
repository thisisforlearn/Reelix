//! FFmpeg encoder pipe. Frames arrive as tightly packed RGBA and go straight
//! into stdin; Intel Quick Sync does the encode on the iGPU.

use anyhow::{bail, Context, Result};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStderr, ChildStdin, Command, Stdio};

pub struct EncodeOptions<'a> {
    pub out: &'a Path,
    pub width: u32,
    pub height: u32,
    pub fps: u32,
    /// e.g. h264_qsv, hevc_qsv, libx264
    pub codec: &'a str,
    pub bitrate: &'a str,
    pub audio: Option<&'a Path>,
}

pub struct FfmpegEncoder {
    child: Child,
    stdin: Option<ChildStdin>,
    stderr: Option<ChildStderr>,
    out: PathBuf,
}

impl FfmpegEncoder {
    pub fn new(opts: EncodeOptions<'_>) -> Result<Self> {
        if let Some(parent) = opts.out.parent() {
            std::fs::create_dir_all(parent)?;
        }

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

        cmd.arg("-c:v").arg(opts.codec).arg("-b:v").arg(opts.bitrate);

        if opts.audio.is_some() {
            cmd.arg("-map").arg("0:v").arg("-map").arg("1:a");
            cmd.arg("-c:a").arg("aac").arg("-b:a").arg("192k");
        } else {
            cmd.arg("-an");
        }

        cmd.arg("-shortest")
            .arg("-movflags")
            .arg("+faststart")
            .arg(opts.out)
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::piped());

        let mut child = cmd
            .spawn()
            .with_context(|| format!("spawning ffmpeg for {}", opts.out.display()))?;
        let stdin = child.stdin.take();
        let stderr = child.stderr.take();

        Ok(Self { child, stdin, stderr, out: opts.out.to_path_buf() })
    }

    pub fn write_frame(&mut self, rgba: &[u8]) -> Result<()> {
        let stdin = self.stdin.as_mut().context("encoder stdin already closed")?;
        stdin.write_all(rgba).context("writing frame to ffmpeg")?;
        Ok(())
    }

    pub fn finish(mut self) -> Result<PathBuf> {
        drop(self.stdin.take());
        let status = self.child.wait().context("waiting for ffmpeg")?;
        let mut err = String::new();
        if let Some(mut stderr) = self.stderr.take() {
            use std::io::Read;
            let _ = stderr.read_to_string(&mut err);
        }
        if !status.success() {
            bail!("ffmpeg failed ({}): {}", status, err.trim());
        }
        Ok(std::mem::take(&mut self.out))
    }
}

impl Drop for FfmpegEncoder {
    fn drop(&mut self) {
        if self.stdin.is_some() {
            let _ = self.child.kill();
            let _ = self.child.wait();
        }
    }
}
