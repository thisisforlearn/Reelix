//! Per-style color palettes.
//!
//! The look is a system: each style pack swaps this palette, while layout,
//! motion and typography stay consistent. Colors are linear-ish RGBA in 0..1.

#[derive(Clone, Copy, Debug)]
pub struct Palette {
    /// Primary accent: data lines, highlights, captions.
    pub accent: [f32; 4],
    /// Secondary accent: atmosphere, second series, comparison.
    pub accent2: [f32; 4],
    pub ink: [f32; 4],
    pub muted: [f32; 4],
    pub good: [f32; 4],
    pub bad: [f32; 4],
    pub bg_top: [f32; 4],
    pub bg_bottom: [f32; 4],
}

impl Palette {
    pub fn for_style(style: &str) -> Self {
        match style {
            "tech" => Self {
                accent: [0.45, 1.0, 0.55, 1.0],
                accent2: [0.65, 0.45, 1.0, 1.0],
                ink: [0.93, 0.98, 1.0, 1.0],
                muted: [0.52, 0.62, 0.70, 1.0],
                good: [0.30, 0.92, 0.55, 1.0],
                bad: [1.0, 0.38, 0.40, 1.0],
                bg_top: [0.010, 0.020, 0.030, 1.0],
                bg_bottom: [0.015, 0.055, 0.060, 1.0],
            },
            "documentary" => Self {
                accent: [1.0, 0.72, 0.25, 1.0],
                accent2: [0.85, 0.45, 0.30, 1.0],
                ink: [1.0, 0.97, 0.92, 1.0],
                muted: [0.72, 0.65, 0.55, 1.0],
                good: [0.45, 0.85, 0.50, 1.0],
                bad: [0.95, 0.35, 0.30, 1.0],
                bg_top: [0.030, 0.018, 0.010, 1.0],
                bg_bottom: [0.080, 0.045, 0.020, 1.0],
            },
            "cinematic" => Self {
                accent: [1.0, 0.88, 0.75, 1.0],
                accent2: [0.55, 0.70, 1.0, 1.0],
                ink: [0.98, 0.96, 0.93, 1.0],
                muted: [0.60, 0.62, 0.66, 1.0],
                good: [0.55, 0.90, 0.65, 1.0],
                bad: [1.0, 0.45, 0.45, 1.0],
                bg_top: [0.008, 0.010, 0.018, 1.0],
                bg_bottom: [0.020, 0.030, 0.050, 1.0],
            },
            // "finance" and anything unknown: the Reelix default cyan/navy.
            _ => Self {
                accent: [0.20, 0.85, 0.95, 1.0],
                accent2: [0.62, 0.48, 1.0, 1.0],
                ink: [0.93, 0.96, 1.0, 1.0],
                muted: [0.55, 0.62, 0.72, 1.0],
                good: [0.30, 0.92, 0.55, 1.0],
                bad: [1.0, 0.38, 0.40, 1.0],
                bg_top: [0.012, 0.016, 0.035, 1.0],
                bg_bottom: [0.025, 0.055, 0.095, 1.0],
            },
        }
    }

    pub fn alpha(c: [f32; 4], a: f32) -> [f32; 4] {
        [c[0], c[1], c[2], c[3] * a]
    }
}
