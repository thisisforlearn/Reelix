use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};
use std::path::Path;

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct Config {
    #[serde(default)]
    pub general: General,
    #[serde(default)]
    pub render: Render,
    #[serde(default)]
    pub paths: Paths,
    #[serde(default)]
    pub llm: Llm,
    #[serde(default)]
    pub tts: Tts,
    #[serde(default)]
    pub finance: Finance,
    #[serde(default)]
    pub upload: Upload,
}

impl Config {
    pub fn load(path: &Path) -> Result<Self> {
        let raw = std::fs::read_to_string(path)
            .with_context(|| format!("reading config {}", path.display()))?;
        toml::from_str(&raw).with_context(|| format!("parsing config {}", path.display()))
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct General {
    pub out_dir: String,
    pub language: String,
}

impl Default for General {
    fn default() -> Self {
        Self {
            out_dir: "out".into(),
            language: "en".into(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Render {
    pub width: u32,
    pub height: u32,
    pub fps: u32,
    pub codec: String,
    pub bitrate: String,
    pub style: String,
}

impl Default for Render {
    fn default() -> Self {
        Self {
            width: 1080,
            height: 1920,
            fps: 30,
            codec: "h264_qsv".into(),
            bitrate: "12M".into(),
            style: "finance".into(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Paths {
    pub data_dir: String,
    pub models_dir: String,
    pub tools_dir: String,
    pub fonts_dir: String,
    pub music_dir: String,
}

impl Default for Paths {
    fn default() -> Self {
        Self {
            data_dir: "D:/data-stocks-read-only-not-delete-anything".into(),
            models_dir: "models".into(),
            tools_dir: "tools".into(),
            fonts_dir: "assets/fonts".into(),
            music_dir: "assets/music".into(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Llm {
    pub backend: String,
    pub server: String,
    pub model: String,
}

impl Default for Llm {
    fn default() -> Self {
        Self {
            backend: "llama_cpp".into(),
            server: "http://127.0.0.1:8080".into(),
            model: "D:/models-ggif/Spark-X2.6-4B-Q6_K.gguf".into(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Tts {
    pub engine: String,
    pub voice: String,
    pub speed: f32,
}

impl Default for Tts {
    fn default() -> Self {
        Self {
            engine: "kokoro".into(),
            voice: "af_heart".into(),
            speed: 1.0,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Finance {
    pub risk_free: f64,
    pub commission_bps: f64,
    pub slippage_bps: f64,
}

impl Default for Finance {
    fn default() -> Self {
        Self {
            risk_free: 0.0,
            commission_bps: 5.0,
            slippage_bps: 5.0,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct Upload {
    pub enabled: bool,
}
