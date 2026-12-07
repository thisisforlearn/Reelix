//! Theme + layout constants for the Reelix look.
//!
//! Shorts safe area: YouTube overlays the right side and the bottom of the
//! frame with UI, so captions sit above the bottom ~320 px and content keeps
//! 96 px side margins.

pub const WIDTH: f32 = 1080.0;
pub const HEIGHT: f32 = 1920.0;
pub const MARGIN: f32 = 96.0;
pub const SAFE_BOTTOM: f32 = 340.0;
pub const SAFE_TOP: f32 = 160.0;

pub mod color {
    pub type Rgba = [f32; 4];

    pub const BG_TOP: Rgba = [0.012, 0.016, 0.035, 1.0];
    pub const BG_BOTTOM: Rgba = [0.025, 0.055, 0.095, 1.0];

    pub const INK: Rgba = [0.93, 0.96, 1.0, 1.0];
    pub const MUTED: Rgba = [0.55, 0.62, 0.72, 1.0];
    pub const FAINT: Rgba = [0.30, 0.36, 0.45, 1.0];

    pub const CYAN: Rgba = [0.20, 0.85, 0.95, 1.0];
    pub const AMBER: Rgba = [1.0, 0.72, 0.25, 1.0];
    pub const GREEN: Rgba = [0.30, 0.92, 0.55, 1.0];
    pub const RED: Rgba = [1.0, 0.38, 0.40, 1.0];
    pub const VIOLET: Rgba = [0.62, 0.48, 1.0, 1.0];

    pub fn alpha(c: Rgba, a: f32) -> Rgba {
        [c[0], c[1], c[2], c[3] * a]
    }
}

pub mod font {
    pub const HOOK: f32 = 108.0;
    pub const TITLE: f32 = 64.0;
    pub const SUB: f32 = 40.0;
    pub const CAPTION: f32 = 62.0;
    pub const STAT: f32 = 84.0;
    pub const LABEL: f32 = 34.0;
    pub const MONO: f32 = 30.0;
}
