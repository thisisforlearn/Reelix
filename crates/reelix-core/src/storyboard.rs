//! The storyboard is the contract between the Python brain and the Rust
//! renderer. Python decides *what* happens; Rust decides how it looks.

use serde::{Deserialize, Serialize};

fn default_fps() -> u32 {
    30
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Storyboard {
    pub width: u32,
    pub height: u32,
    #[serde(default = "default_fps")]
    pub fps: u32,
    pub duration: f64,
    #[serde(default)]
    pub style: String,
    #[serde(default)]
    pub title: String,
    /// Mixed soundtrack (voice + music + sfx) relative to the project dir.
    #[serde(default)]
    pub audio: Option<String>,
    #[serde(default)]
    pub scenes: Vec<Scene>,
    #[serde(default)]
    pub captions: Vec<CaptionLine>,
    /// Beat times in seconds from the music bed, for audio-reactive visuals.
    #[serde(default)]
    pub beats: Vec<f64>,
    /// Numbered sources backing the claims in the script.
    #[serde(default)]
    pub sources: Vec<String>,
}

impl Storyboard {
    pub fn load(path: &std::path::Path) -> anyhow::Result<Self> {
        let raw = std::fs::read_to_string(path)?;
        Ok(serde_json::from_str(&raw)?)
    }
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct SceneBase {
    pub start: f64,
    pub end: f64,
    /// "fade", "slide_up", "wipe", "zoom", "none"
    #[serde(default)]
    pub transition_in: String,
}

impl SceneBase {
    pub fn duration(&self) -> f64 {
        (self.end - self.start).max(0.0)
    }
    /// Local progress in [0,1].
    pub fn progress(&self, t: f64) -> f64 {
        let d = self.duration();
        if d <= f64::EPSILON {
            1.0
        } else {
            ((t - self.start) / d).clamp(0.0, 1.0)
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Scene {
    Hook {
        #[serde(flatten)]
        base: SceneBase,
        kicker: String,
        title: String,
    },
    Bars3d {
        #[serde(flatten)]
        base: SceneBase,
        #[serde(default)]
        title: Option<String>,
        values: Vec<f32>,
        #[serde(default)]
        labels: Vec<String>,
        #[serde(default)]
        unit: Option<String>,
    },
    Chart {
        #[serde(flatten)]
        base: SceneBase,
        #[serde(default)]
        title: Option<String>,
        series: Vec<f32>,
        #[serde(default)]
        baseline: Option<f32>,
        #[serde(default)]
        color: Option<String>,
        /// Shaded windows (e.g. the max-drawdown period) and trade markers.
        #[serde(default)]
        annotations: Vec<ChartAnnotation>,
        #[serde(default)]
        markers: Vec<usize>,
    },
    Stats {
        #[serde(flatten)]
        base: SceneBase,
        #[serde(default)]
        title: Option<String>,
        items: Vec<StatItem>,
    },
    Cards {
        #[serde(flatten)]
        base: SceneBase,
        #[serde(default)]
        title: Option<String>,
        cards: Vec<Card>,
    },
    Globe {
        #[serde(flatten)]
        base: SceneBase,
        #[serde(default)]
        title: Option<String>,
        points: Vec<GlobePoint>,
    },
    Quote {
        #[serde(flatten)]
        base: SceneBase,
        text: String,
        #[serde(default)]
        source: Option<String>,
    },
    Outro {
        #[serde(flatten)]
        base: SceneBase,
        title: String,
        #[serde(default)]
        subtitle: Option<String>,
    },
}

impl Scene {
    pub fn base(&self) -> &SceneBase {
        match self {
            Self::Hook { base, .. }
            | Self::Bars3d { base, .. }
            | Self::Chart { base, .. }
            | Self::Stats { base, .. }
            | Self::Cards { base, .. }
            | Self::Globe { base, .. }
            | Self::Quote { base, .. }
            | Self::Outro { base, .. } => base,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChartAnnotation {
    /// Inclusive index range into the chart's series.
    pub start: usize,
    pub end: usize,
    pub label: String,
    /// "bad" | "good" | "accent"
    #[serde(default)]
    pub tone: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StatItem {
    pub label: String,
    pub value: String,
    #[serde(default)]
    pub tone: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Card {
    pub title: String,
    pub body: String,
    #[serde(default)]
    pub accent: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GlobePoint {
    pub lat: f32,
    pub lon: f32,
    pub label: String,
    #[serde(default)]
    pub weight: f32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CaptionLine {
    pub start: f64,
    pub end: f64,
    pub text: String,
    #[serde(default)]
    pub words: Vec<CaptionWord>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CaptionWord {
    pub text: String,
    pub start: f64,
    pub end: f64,
}
