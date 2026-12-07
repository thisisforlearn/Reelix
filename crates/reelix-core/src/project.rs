use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

pub const PROJECT_FILE: &str = "project.json";

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ProjectKind {
    Finance,
    Essay,
    Facts,
}

impl std::fmt::Display for ProjectKind {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Finance => write!(f, "finance"),
            Self::Essay => write!(f, "essay"),
            Self::Facts => write!(f, "facts"),
        }
    }
}

impl std::str::FromStr for ProjectKind {
    type Err = anyhow::Error;
    fn from_str(s: &str) -> Result<Self> {
        match s {
            "finance" => Ok(Self::Finance),
            "essay" => Ok(Self::Essay),
            "facts" => Ok(Self::Facts),
            other => anyhow::bail!("unknown project type {other:?} (finance|essay|facts)"),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum StageState {
    Pending,
    Running,
    Done,
    Failed,
    Skipped,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Project {
    pub name: String,
    pub kind: ProjectKind,
    pub topic: String,
    pub created: String,
    pub stages: BTreeMap<String, StageState>,
}

impl Project {
    pub fn new(name: impl Into<String>, kind: ProjectKind, topic: impl Into<String>) -> Self {
        let mut stages = BTreeMap::new();
        for stage in [
            "research",
            "script",
            "storyboard",
            "voice",
            "visuals",
            "audio",
            "render",
            "package",
        ] {
            stages.insert(stage.to_string(), StageState::Pending);
        }
        Self {
            name: name.into(),
            kind,
            topic: topic.into(),
            created: chrono::Utc::now().to_rfc3339(),
            stages,
        }
    }

    pub fn dir(root: &Path) -> PathBuf {
        root.to_path_buf()
    }

    pub fn load(dir: &Path) -> Result<Self> {
        let path = dir.join(PROJECT_FILE);
        let raw = std::fs::read_to_string(&path)
            .with_context(|| format!("reading project {}", path.display()))?;
        serde_json::from_str(&raw).with_context(|| format!("parsing project {}", path.display()))
    }

    pub fn save(&self, dir: &Path) -> Result<()> {
        std::fs::create_dir_all(dir)?;
        let path = dir.join(PROJECT_FILE);
        let raw = serde_json::to_string_pretty(self)?;
        std::fs::write(&path, raw)?;
        Ok(())
    }

    pub fn set_stage(&mut self, stage: &str, state: StageState) {
        self.stages.insert(stage.to_string(), state);
    }

    pub fn stage_done(&self, stage: &str) -> bool {
        self.stages.get(stage) == Some(&StageState::Done)
    }
}
