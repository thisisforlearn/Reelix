//! Shared domain types for Reelix: config, project state and the storyboard
//! contract between the Python brain and the Rust renderer.

pub mod config;
pub mod project;
pub mod storyboard;

pub use config::Config;
pub use project::{Project, ProjectKind, StageState};
pub use storyboard::{
    CaptionLine, CaptionWord, Card, ChartAnnotation, GlobePoint, Scene, SceneBase, StatItem,
    Storyboard,
};
