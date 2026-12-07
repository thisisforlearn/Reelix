//! Bridge from the Rust CLI to the Python brain.
//!
//! The contract is deliberately boring: run
//! `python -m reelix_brain.cli <command> --project <dir>` and parse one JSON
//! document from stdout. Progress/logs go to stderr and are surfaced on failure.

use anyhow::{bail, Context, Result};
use std::path::{Path, PathBuf};
use std::process::Command;

pub struct Brain {
    root: PathBuf,
}

impl Brain {
    pub fn new(root: impl Into<PathBuf>) -> Self {
        Self { root: root.into() }
    }

    pub fn root(&self) -> &Path {
        &self.root
    }

    pub fn python(&self) -> PathBuf {
        self.root.join(".venv").join("Scripts").join("python.exe")
    }

    pub fn available(&self) -> bool {
        self.python().is_file()
    }

    /// Run a brain command. `extra` are appended after `--project`.
    pub fn run(&self, command: &str, project: &Path, extra: &[&str]) -> Result<serde_json::Value> {
        if !self.available() {
            bail!(
                "python venv missing at {} - run: uv venv --system-site-packages .venv",
                self.python().display()
            );
        }
        let mut cmd = Command::new(self.python());
        cmd.arg("-m")
            .arg("reelix_brain.cli")
            .arg(command)
            .arg("--project")
            .arg(project)
            .args(extra)
            .current_dir(&self.root)
            .env("PYTHONPATH", self.root.join("brain"))
            .env("PYTHONUTF8", "1");
        // 16 GB is shared with the iGPU: uncapped BLAS threads exhaust memory
        // ("OpenBLAS error: Memory allocation still failed").
        for key in [
            "OPENBLAS_NUM_THREADS",
            "OMP_NUM_THREADS",
            "MKL_NUM_THREADS",
            "NUMEXPR_NUM_THREADS",
        ] {
            if std::env::var_os(key).is_none() {
                cmd.env(key, "2");
            }
        }
        let output = cmd
            .output()
            .with_context(|| format!("running brain command {command}"))?;

        if !output.status.success() {
            let stderr = String::from_utf8_lossy(&output.stderr);
            bail!("brain {command} failed with {}:\n{stderr}", output.status);
        }
        let stdout = String::from_utf8_lossy(&output.stdout);
        serde_json::from_str(stdout.trim())
            .with_context(|| format!("brain {command} returned invalid JSON: {}", stdout.trim()))
    }
}
