//! Storyboard -> per-frame draw data.
//!
//! This is where the Reelix look lives: layout grid, typography, motion and
//! the 3D/2D layering. Every scene is deterministic given the time.

use crate::anim::*;
use crate::draw::DrawList;
use crate::palette::Palette;
use crate::text::{Align, FontId, TextEngine, TextStyle};
use crate::theme::{color, font, HEIGHT, MARGIN, SAFE_BOTTOM, SAFE_TOP, WIDTH};
use glam::{Mat4, Vec3};
use reelix_core::{CaptionLine, Scene, SceneBase, StatItem, Storyboard};

pub struct Frame {
    pub draw: DrawList,
    pub view_proj: Mat4,
    pub camera_eye: Vec3,
}

#[derive(Clone, Copy)]
pub struct Camera {
    pub eye: Vec3,
    pub target: Vec3,
    pub fov_y: f32,
}

impl Default for Camera {
    fn default() -> Self {
        Self {
            eye: Vec3::new(0.0, 2.5, 10.0),
            target: Vec3::new(0.0, 1.0, 0.0),
            fov_y: 40.0,
        }
    }
}

impl Camera {
    pub fn view_proj(&self, aspect: f32) -> Mat4 {
        Mat4::perspective_rh(self.fov_y.to_radians(), aspect, 0.1, 120.0)
            * Mat4::look_at_rh(self.eye, self.target, Vec3::Y)
    }
}

fn project(vp: Mat4, p: Vec3) -> Option<(f32, f32)> {
    let clip = vp * p.extend(1.0);
    if clip.w <= 0.0 {
        return None;
    }
    let ndc = clip.truncate() / clip.w;
    Some(((ndc.x * 0.5 + 0.5) * WIDTH, (0.5 - ndc.y * 0.5) * HEIGHT))
}

/// 0..1 kick from the most recent music beat, decaying in ~150 ms.
/// `beats` must be sorted ascending (the brain writes them in order).
fn beat_pulse(beats: &[f64], t: f32) -> f32 {
    let t = t as f64;
    let idx = beats.partition_point(|&b| b <= t);
    if idx == 0 {
        0.0
    } else {
        (-((t - beats[idx - 1]) as f32) * 7.0).exp()
    }
}

fn with_alpha(style: &TextStyle, a: f32) -> TextStyle {
    let mut st = *style;
    st.color = [
        style.color[0],
        style.color[1],
        style.color[2],
        style.color[3] * a,
    ];
    st
}

fn scene_alpha(base: &SceneBase, t: f64) -> f32 {
    // Overlapping crossfade: a scene fades in during the tail of the previous
    // one instead of leaving a blank frame at every cut.
    let dur = base.duration().max(0.001);
    let fade_in = 0.35_f64.min(dur * 0.4);
    let fade_out = 0.30_f64.min(dur * 0.4);
    let a = ((t - (base.start - fade_in)) / fade_in).clamp(0.0, 1.0) as f32;
    let b = (((base.end + fade_out) - t) / fade_out).clamp(0.0, 1.0) as f32;
    smoothstep(a.min(b))
}

fn tone_color(pal: &Palette, tone: &Option<String>) -> [f32; 4] {
    match tone.as_deref() {
        Some("good") => pal.good,
        Some("bad") => pal.bad,
        Some("warn") => pal.accent2,
        Some("accent") => pal.accent,
        _ => pal.accent,
    }
}

fn accent_color(pal: &Palette, name: &Option<String>) -> [f32; 4] {
    match name.as_deref() {
        Some("green") => pal.good,
        Some("red") => pal.bad,
        Some("violet") => pal.accent2,
        Some("amber") => pal.accent,
        _ => pal.accent,
    }
}

struct Ctx<'a> {
    text: &'a mut TextEngine,
    queue: &'a wgpu::Queue,
    dl: DrawList,
    camera: Camera,
    vp: Mat4,
    /// Color system of the active style pack.
    palette: Palette,
    /// 0..1 kick from the nearest music beat, decays over ~150 ms.
    pulse: f32,
}

impl Ctx<'_> {
    fn string(&mut self, s: &str, x: f32, y: f32, style: &TextStyle, alpha: f32) -> f32 {
        let st = with_alpha(style, alpha);
        self.text
            .push_text(self.queue, &mut self.dl.text, s, x, y, &st)
    }

    fn centered(&mut self, s: &str, y: f32, style: &TextStyle, alpha: f32) -> f32 {
        let mut st = with_alpha(style, alpha);
        st.align = Align::Center;
        self.text
            .push_text(self.queue, &mut self.dl.text, s, WIDTH * 0.5, y, &st)
    }

    fn string_at(
        &mut self,
        s: &str,
        x: f32,
        y: f32,
        align: Align,
        style: &TextStyle,
        alpha: f32,
    ) -> f32 {
        let mut st = with_alpha(style, alpha);
        st.align = align;
        self.text
            .push_text(self.queue, &mut self.dl.text, s, x, y, &st)
    }

    fn section_title(&mut self, title: &Option<String>, alpha: f32) {
        let pal = self.palette;
        let Some(t) = title else { return };
        self.dl.rect(
            MARGIN,
            SAFE_TOP + 26.0,
            8.0,
            46.0,
            color::alpha(pal.accent, alpha),
            4.0,
        );
        self.string(
            t,
            MARGIN + 26.0,
            SAFE_TOP + 18.0,
            &TextStyle::new(FontId::Bold, 46.0, pal.ink),
            alpha,
        );
    }

    fn particles(&mut self, t: f32, accent: [f32; 4], count: usize) {
        for i in 0..count {
            let seed = i as u32 * 7 + 13;
            let speed = 18.0 + hash(seed) * 42.0;
            let x = hash(seed + 1) * WIDTH;
            let phase = hash(seed + 2) * HEIGHT;
            let y = (phase - t * speed).rem_euclid(HEIGHT);
            let r = 2.0 + hash(seed + 3) * 7.0;
            let a = 0.04 + hash(seed + 4) * 0.10;
            self.dl.glow(
                x,
                y,
                r * 4.0 * (1.0 + self.pulse * 0.45),
                color::alpha(accent, a),
                4.0,
            );
        }
    }

    fn hook(&mut self, kicker: &str, title: &str, p: f32, alpha: f32) {
        let pal = self.palette;
        let rise = (1.0 - ease_out_cubic((p * 2.2).clamp(0.0, 1.0))) * 46.0;

        // Oversized ghost glyph, cropped by the right edge: depth without noise.
        let ghost: String = title
            .trim_start()
            .chars()
            .next()
            .map(|c| c.to_uppercase().to_string())
            .unwrap_or_default();
        if !ghost.is_empty() {
            self.string_at(
                &ghost,
                WIDTH + 30.0 - p * 40.0,
                540.0 + rise,
                Align::Right,
                &TextStyle::new(FontId::Display, 480.0, pal.accent),
                alpha * (0.030 + 0.015 * smoothstep(p * 2.0)),
            );
        }
        self.dl.glow(
            WIDTH - 90.0,
            820.0,
            520.0,
            color::alpha(pal.accent, (0.035 + self.pulse * 0.02) * alpha),
            3.0,
        );

        // Kicker: a short rule, then a quiet mono label.
        if !kicker.is_empty() {
            let ka = alpha * smoothstep(p * 4.0);
            let rule = 56.0 * smoothstep(p * 5.0);
            self.dl.rect(
                MARGIN,
                392.0 + rise,
                rule,
                3.0,
                color::alpha(pal.accent, ka),
                1.5,
            );
            self.string(
                &kicker.to_uppercase(),
                MARGIN + 76.0,
                374.0 + rise,
                &TextStyle::new(FontId::Mono, 28.0, pal.accent),
                ka,
            );
        }

        // The one loud thing on the frame.
        let ty = self.string(
            title,
            MARGIN,
            452.0 + rise,
            &TextStyle::new(FontId::Display, font::HOOK * 1.12, pal.ink)
                .with_width(WIDTH - 2.0 * MARGIN)
                .with_line_height(1.02),
            alpha,
        );

        // Accent rule grows out of the margin under the block.
        let line_a = smoothstep((p - 0.15) * 3.0);
        let bar_w = 220.0 * line_a;
        self.dl.rect(
            MARGIN,
            452.0 + rise + ty + 40.0,
            bar_w,
            5.0,
            color::alpha(pal.accent, alpha * line_a),
            2.5,
        );
    }

    fn bars3d(
        &mut self,
        title: &Option<String>,
        values: &[f32],
        labels: &[String],
        unit: &Option<String>,
        p: f32,
        alpha: f32,
    ) {
        let pal = self.palette;
        self.section_title(title, alpha);
        if values.is_empty() {
            return;
        }
        let angle = -0.45 + p * 0.55;
        self.camera = Camera {
            eye: Vec3::new(angle.sin() * 11.0, 3.8, angle.cos() * 11.0),
            target: Vec3::new(0.0, 1.6, 0.0),
            fov_y: 36.0,
        };
        self.vp = self.camera.view_proj(WIDTH / HEIGHT);

        // Floor glow so the bars sit on something instead of floating.
        if let Some((fx, fy)) = project(self.vp, Vec3::new(0.0, -0.1, 0.0)) {
            self.dl.ellipse(
                fx,
                fy,
                440.0,
                98.0,
                color::alpha(pal.accent, 0.06 * alpha),
            );
            self.dl.glow(
                fx,
                fy,
                380.0,
                color::alpha(pal.accent, 0.05 * alpha),
                3.0,
            );
        }

        let max = values.iter().fold(0.0f32, |a, &b| a.max(b.abs())).max(1e-6);
        let gap = 2.6;
        let n = values.len();
        for (i, &v) in values.iter().enumerate() {
            let reveal = stagger(p, i, 0.10, 0.55);
            let h = (v.abs() / max) * 3.4 * ease_out_back(reveal);
            let x = (i as f32 - (n as f32 - 1.0) * 0.5) * gap;
            let tone = if v < 0.0 { pal.bad } else { pal.accent };
            let center_y = if v < 0.0 { -h * 0.5 } else { h * 0.5 };
            self.dl.bar(
                self.vp,
                Vec3::new(x, center_y, 0.0),
                Vec3::new(0.66, h.max(0.02), 0.66),
                color::alpha(tone, alpha * (0.55 + 0.45 * reveal)),
            );
            if reveal > 0.4 {
                let label = labels.get(i).map(String::as_str).unwrap_or("");
                let sign = if v < 0.0 { -1.0 } else { 1.0 };
                let anchor = Vec3::new(x, center_y + sign * (h * 0.5 + 0.45), 0.0);
                if let Some((sx, sy)) = project(self.vp, anchor) {
                    let a = alpha * smoothstep((reveal - 0.4) / 0.6);
                    let txt = if unit.is_some() {
                        format!("{:.1}{}", v, unit.as_deref().unwrap_or(""))
                    } else {
                        format!("{:.1}", v)
                    };
                    self.string_at(
                        &txt,
                        sx,
                        sy - 34.0,
                        Align::Center,
                        &TextStyle::new(FontId::Mono, 32.0, tone),
                        a,
                    );
                    if !label.is_empty() {
                        self.string_at(
                            label,
                            sx,
                            sy + 6.0,
                            Align::Center,
                            &TextStyle::new(FontId::Regular, 26.0, pal.accent),
                            a * 0.75,
                        );
                    }
                }
            }
        }
    }

    fn chart(
        &mut self,
        title: &Option<String>,
        series: &[f32],
        baseline: Option<f32>,
        annotations: &[reelix_core::ChartAnnotation],
        markers: &[usize],
        p: f32,
        alpha: f32,
    ) {
        let pal = self.palette;
        self.section_title(title, alpha);
        if series.len() < 2 {
            return;
        }
        let x0 = MARGIN;
        let x1 = WIDTH - MARGIN;
        let y0 = 540.0;
        let y1 = 1250.0;
        let n = series.len();
        let map_x = |i: usize| x0 + (i as f32 / (n - 1) as f32) * (x1 - x0);

        self.dl.rect(
            x0 - 28.0,
            y0 - 28.0,
            (x1 - x0) + 56.0,
            (y1 - y0) + 56.0,
            color::alpha(pal.ink, 0.03 * alpha),
            32.0,
        );

        let min = series.iter().fold(f32::INFINITY, |a, &b| a.min(b));
        let max = series.iter().fold(f32::NEG_INFINITY, |a, &b| a.max(b));
        let (lo, hi) = if (max - min).abs() < 1e-6 {
            (min - 0.01, max + 0.01)
        } else {
            (min, max)
        };
        let span = hi - lo;
        let map_y = |v: f32| y1 - ((v - lo) / span) * (y1 - y0);

        // Tick marks: faint horizontal rules with small edge ticks.
        for k in 0..=4 {
            let ty = y0 + (y1 - y0) * (k as f32 / 4.0);
            self.dl.dashed_h(
                x0,
                ty,
                x1 - x0,
                (2.0, 10.0),
                color::alpha(pal.muted, 0.10 * alpha),
                1.5,
            );
            self.dl.rect(
                x0 - 16.0,
                ty - 1.0,
                10.0,
                2.0,
                color::alpha(pal.muted, 0.35 * alpha),
                0.0,
            );
            self.dl.rect(
                x1 + 6.0,
                ty - 1.0,
                10.0,
                2.0,
                color::alpha(pal.muted, 0.35 * alpha),
                0.0,
            );
        }

        let eased = ease_in_out_cubic(p);
        let reveal = (n - 1) as f32 * eased;
        let drawn = (reveal.floor() as usize).min(n - 1);
        let i1 = (drawn + 1).min(n - 1);
        let frac = (reveal - drawn as f32).clamp(0.0, 1.0);
        let tip_x = map_x(drawn) + frac * (map_x(i1) - map_x(drawn));
        let tip_y = map_y(series[drawn]) + frac * (map_y(series[i1]) - map_y(series[drawn]));

        // Caller annotations: shade an index window and label it.
        for ann in annotations {
            let s = ann.start.min(n - 1);
            let e = ann.end.min(n - 1).max(s);
            if reveal < s as f32 {
                continue;
            }
            let xa = map_x(s);
            let xb = map_x(e).min(tip_x).max(xa + 1.0);
            let tone = tone_color(&pal, &ann.tone);
            let a = alpha * smoothstep(((reveal - s as f32) / 3.0).clamp(0.0, 1.0));
            self.dl.rect(
                xa,
                y0,
                xb - xa,
                y1 - y0,
                color::alpha(tone, 0.055 * a),
                0.0,
            );
            self.dl.rect(
                xa,
                y0,
                1.5,
                y1 - y0,
                color::alpha(tone, 0.30 * a),
                0.0,
            );
            if xb - xa > 70.0 {
                self.string(
                    &ann.label.to_uppercase(),
                    xa + 12.0,
                    y0 + 12.0,
                    &TextStyle::new(FontId::Mono, 22.0, tone),
                    a,
                );
            }
        }

        // Max drawdown window (running peak -> trough) gets a quiet bad-tone wash.
        let mut run_peak = 0usize;
        let mut dd = (0usize, 0usize, 0.0f32);
        for i in 0..n {
            if series[i] > series[run_peak] {
                run_peak = i;
            }
            let depth = series[run_peak] - series[i];
            if depth > dd.2 {
                dd = (run_peak, i, depth);
            }
        }
        let (peak_i, trough_i, _) = dd;
        if trough_i > peak_i && reveal >= peak_i as f32 {
            let xa = map_x(peak_i);
            let xb = map_x(trough_i).min(tip_x).max(xa + 2.0);
            let a = alpha * smoothstep(((reveal - peak_i as f32) / 5.0).clamp(0.0, 1.0));
            self.dl.rect(
                xa,
                y0,
                xb - xa,
                y1 - y0,
                color::alpha(pal.bad, 0.045 * a),
                0.0,
            );
            self.dl.rect(
                xa,
                y0,
                1.5,
                y1 - y0,
                color::alpha(pal.bad, 0.30 * a),
                0.0,
            );
        }

        if let Some(b) = baseline {
            self.dl.dashed_h(
                x0,
                map_y(b),
                x1 - x0,
                (14.0, 12.0),
                color::alpha(pal.muted, 0.8 * alpha),
                2.0,
            );
        }

        // The line, including the animated tip point.
        let mut pts: Vec<(f32, f32)> = (0..=drawn).map(|i| (map_x(i), map_y(series[i]))).collect();
        if frac > 0.001 && i1 > drawn {
            pts.push((tip_x, tip_y));
        }

        // area fill
        let floor = baseline.map(|b| map_y(b)).unwrap_or(y1);
        for pair in pts.windows(2) {
            let (xa, ya) = pair[0];
            let (_, yb) = pair[1];
            let top = ya.min(yb);
            let h = (floor - top).max(0.0);
            self.dl.rect(
                xa,
                top,
                (x1 - x0) / n as f32 + 2.0,
                h,
                color::alpha(pal.accent, 0.045 * alpha),
                0.0,
            );
        }

        self.dl
            .glow_line(&pts, 30.0, color::alpha(pal.accent, 0.20 * alpha), 7.0);
        self.dl
            .solid_line(&pts, 6.0, color::alpha(pal.accent, 0.95 * alpha));

        // Trade markers ride the line as it reaches them.
        for &m in markers {
            if m >= n || m as f32 > reveal {
                continue;
            }
            let (mx, my) = (map_x(m), map_y(series[m]));
            let a = alpha * smoothstep(((reveal - m as f32) / 2.0).clamp(0.0, 1.0));
            self.dl
                .glow(mx, my, 18.0, color::alpha(pal.accent, 0.25 * a), 3.0);
            self.dl.circle(mx, my, 5.5, color::alpha(pal.ink, a));
            self.dl.circle(mx, my, 3.0, color::alpha(pal.accent, a));
        }

        // Peak / trough of the drawdown window.
        if trough_i > peak_i {
            if reveal >= peak_i as f32 {
                let (px, py) = (map_x(peak_i), map_y(series[peak_i]));
                let a =
                    alpha * smoothstep(((reveal - peak_i as f32) / 3.0).clamp(0.0, 1.0));
                self.dl.glow(px, py, 26.0, color::alpha(pal.good, 0.25 * a), 3.0);
                self.dl.circle(px, py, 6.5, color::alpha(pal.good, a));
                let ly = if py < y0 + 70.0 { py + 20.0 } else { py - 44.0 };
                let (lx, align) = if px < x0 + 90.0 {
                    (px + 12.0, Align::Left)
                } else {
                    (px, Align::Center)
                };
                self.string_at(
                    &format!("PEAK {:.1}", series[peak_i]),
                    lx,
                    ly,
                    align,
                    &TextStyle::new(FontId::Mono, 22.0, pal.good),
                    a * 0.95,
                );
            }
            if reveal >= trough_i as f32 {
                let (tx, ty) = (map_x(trough_i), map_y(series[trough_i]));
                let a =
                    alpha * smoothstep(((reveal - trough_i as f32) / 3.0).clamp(0.0, 1.0));
                self.dl.glow(tx, ty, 26.0, color::alpha(pal.bad, 0.25 * a), 3.0);
                self.dl.circle(tx, ty, 6.5, color::alpha(pal.bad, a));
                let ly = if ty > y1 - 70.0 { ty - 44.0 } else { ty + 18.0 };
                let (lx, align) = if tx > x1 - 90.0 {
                    (tx - 12.0, Align::Right)
                } else {
                    (tx, Align::Center)
                };
                self.string_at(
                    &format!("TROUGH {:.1}", series[trough_i]),
                    lx,
                    ly,
                    align,
                    &TextStyle::new(FontId::Mono, 22.0, pal.bad),
                    a * 0.95,
                );
            }
        }

        // Min / max axis labels on the left edge.
        if (max - min).abs() > 1e-6 {
            let ya = map_y(max);
            self.dl.rect(
                x0 - 16.0,
                ya - 1.0,
                10.0,
                2.0,
                color::alpha(pal.accent, 0.7 * alpha),
                0.0,
            );
            self.string(
                &format!("{max:.1}"),
                x0 - 24.0,
                ya - 28.0,
                &TextStyle::new(FontId::Mono, 22.0, pal.accent).with_align_right(),
                alpha * 0.9,
            );
            let yb = map_y(min);
            self.dl.rect(
                x0 - 16.0,
                yb - 1.0,
                10.0,
                2.0,
                color::alpha(pal.bad, 0.7 * alpha),
                0.0,
            );
            self.string(
                &format!("{min:.1}"),
                x0 - 24.0,
                yb + 6.0,
                &TextStyle::new(FontId::Mono, 22.0, pal.bad).with_align_right(),
                alpha * 0.9,
            );
        }

        // Animated end dot.
        let appear = ease_out_back((p * 1.8).clamp(0.0, 1.0));
        if appear > 0.01 {
            let pulse = 1.0 + 0.12 * (p * 18.0).sin();
            self.dl.glow(
                tip_x,
                tip_y,
                42.0 * pulse * appear,
                color::alpha(pal.accent, 0.35 * alpha),
                3.0,
            );
            self.dl
                .circle(tip_x, tip_y, 9.0 * appear, color::alpha(pal.ink, alpha));
            self.dl.circle(
                tip_x,
                tip_y,
                4.5 * appear,
                color::alpha(pal.accent, alpha),
            );
        }

        let change = (series[n - 1] / series[0] - 1.0) * 100.0;
        let tone = if change >= 0.0 { pal.good } else { pal.bad };
        self.string(
            &format!("{change:+.1}%"),
            x1 - 8.0,
            y0 - 8.0,
            &TextStyle::new(FontId::Display, 64.0, tone).with_align_right(),
            alpha,
        );
        self.string(
            &format!("{:.2}", series[0]),
            x0,
            y1 + 18.0,
            &TextStyle::new(FontId::Mono, 28.0, pal.muted),
            alpha * 0.9,
        );
        self.string(
            &format!("{:.2}", series[n - 1]),
            x1 - 8.0,
            y1 + 18.0,
            &TextStyle::new(FontId::Mono, 28.0, pal.muted).with_align_right(),
            alpha * 0.9,
        );
    }

    fn stats(&mut self, title: &Option<String>, items: &[StatItem], p: f32, alpha: f32) {
        let pal = self.palette;
        self.section_title(title, alpha);
        let top = 560.0;
        let cw = (WIDTH - 2.0 * MARGIN) / 2.0;
        let ch = 296.0;

        // Hairline grid instead of cards: the numbers carry the frame.
        let sep_a = alpha * smoothstep(p * 3.0);
        if items.len() > 1 {
            self.dl.rect(
                WIDTH * 0.5,
                top,
                1.5,
                ch * 2.0,
                color::alpha(pal.ink, 0.08 * sep_a),
                0.0,
            );
        }
        if items.len() > 2 {
            self.dl.rect(
                MARGIN,
                top + ch,
                WIDTH - 2.0 * MARGIN,
                1.5,
                color::alpha(pal.ink, 0.08 * sep_a),
                0.0,
            );
        }

        for (i, item) in items.iter().take(4).enumerate() {
            let col = (i % 2) as f32;
            let row = (i / 2) as f32;
            let x = MARGIN + col * cw;
            let y = top + row * ch;
            let a = stagger(p, i, 0.10, 0.5) * alpha;
            let yy = y + (1.0 - a / alpha.max(0.001)) * 30.0;
            let tone = tone_color(&pal, &item.tone);
            let dominant = i == 0;
            let size = if dominant { 116.0 } else { 78.0 };
            let colr = if dominant { tone } else { pal.ink };

            self.string(
                &format!("{:02}", i + 1),
                x + 6.0,
                yy + 20.0,
                &TextStyle::new(FontId::Mono, 22.0, pal.muted),
                a * 0.55,
            );
            self.string(
                &item.value,
                x + 6.0,
                yy + 60.0,
                &TextStyle::new(FontId::Display, size, colr),
                a,
            );
            if dominant {
                self.dl.rect(
                    x + 6.0,
                    yy + 216.0,
                    64.0,
                    3.0,
                    color::alpha(tone, 0.6 * a),
                    1.5,
                );
            }
            self.string(
                &item.label.to_uppercase(),
                x + 8.0,
                yy + ch - 52.0,
                &TextStyle::new(FontId::Mono, 26.0, pal.muted),
                a * 0.9,
            );
        }
    }

    fn cards(&mut self, title: &Option<String>, cards: &[reelix_core::Card], p: f32, alpha: f32) {
        let pal = self.palette;
        self.section_title(title, alpha);
        let w = WIDTH - 2.0 * MARGIN;
        let h = 186.0;
        let gap = 20.0;
        for (i, card) in cards.iter().take(4).enumerate() {
            let a = stagger(p, i, 0.14, 0.5) * alpha;
            let y = 560.0 + i as f32 * (h + gap) + (1.0 - a / alpha.max(0.001)) * 44.0;
            let accent = accent_color(&pal, &card.accent);
            self.dl
                .rect(MARGIN, y, w, h, color::alpha(pal.ink, 0.03 * a), 20.0);
            self.dl
                .rect(MARGIN, y, 4.0, h, color::alpha(accent, 0.75 * a), 2.0);
            // Numbered index chip keeps the stack scannable.
            self.dl.rect(
                MARGIN + 28.0,
                y + 26.0,
                48.0,
                48.0,
                color::alpha(accent, 0.14 * a),
                12.0,
            );
            self.string(
                &format!("{:02}", i + 1),
                MARGIN + 34.0,
                y + 32.0,
                &TextStyle::new(FontId::Mono, 25.0, accent),
                a,
            );
            let title_h = self.string(
                &card.title,
                MARGIN + 94.0,
                y + 26.0,
                &TextStyle::new(FontId::Bold, 42.0, pal.ink).with_width(w - 126.0),
                a,
            );
            self.string(
                &card.body,
                MARGIN + 94.0,
                y + 26.0 + title_h.max(42.0) + 14.0,
                &TextStyle::new(FontId::Regular, 30.0, pal.muted).with_width(w - 126.0),
                a,
            );
        }
    }

    fn globe(
        &mut self,
        title: &Option<String>,
        points: &[reelix_core::GlobePoint],
        p: f32,
        alpha: f32,
    ) {
        self.section_title(title, alpha);
        let cx = WIDTH * 0.5;
        let cy = 980.0;
        let r = 330.0;
        let rot = p * 2.4;

        // dotted sphere: latitude rings
        for lat_i in 0..9 {
            let lat = (-80.0 + lat_i as f32 * 20.0).to_radians();
            for lon_i in 0..48 {
                let lon = lon_i as f32 / 48.0 * std::f32::consts::TAU + rot;
                let x = lat.cos() * lon.sin();
                let y = lat.sin();
                let z = lat.cos() * lon.cos();
                if z <= 0.0 {
                    continue;
                }
                let sx = cx + x * r;
                let sy = cy - y * r;
                let a = alpha * (0.05 + 0.10 * z);
                self.dl
                    .circle(sx, sy, 1.6 + z * 1.2, color::alpha(color::CYAN, a));
            }
        }

        for (i, point) in points.iter().enumerate() {
            let lat = point.lat.to_radians();
            let lon = point.lon.to_radians() + rot;
            let x = lat.cos() * lon.sin();
            let y = lat.sin();
            let z = lat.cos() * lon.cos();
            if z <= 0.0 {
                continue;
            }
            let sx = cx + x * r;
            let sy = cy - y * r;
            let a = stagger(p, i, 0.08, 0.5) * alpha;
            self.dl.glow(
                sx,
                sy,
                26.0 + point.weight * 18.0,
                color::alpha(color::AMBER, 0.30 * a),
                3.0,
            );
            self.dl.circle(sx, sy, 5.0, color::alpha(color::AMBER, a));
            self.string(
                &point.label,
                sx + 16.0,
                sy - 14.0,
                &TextStyle::new(FontId::Mono, 24.0, color::INK),
                a * 0.9,
            );
        }
    }

    fn quote(&mut self, text: &str, source: &Option<String>, p: f32, alpha: f32) {
        let pal = self.palette;
        let rise = (1.0 - ease_out_cubic(p)) * 26.0;
        self.dl.glow(
            WIDTH * 0.5,
            900.0,
            520.0,
            color::alpha(pal.accent2, 0.04 * alpha),
            3.0,
        );
        self.centered(
            "“",
            540.0 + rise,
            &TextStyle::new(FontId::Display, 150.0, color::alpha(pal.accent2, 0.30)),
            alpha,
        );
        let text_h = self.centered(
            text,
            760.0 + rise,
            &TextStyle::new(FontId::Regular, 56.0, pal.ink)
                .with_width(820.0)
                .with_line_height(1.30),
            alpha,
        );
        if let Some(src) = source {
            let a = alpha * smoothstep((p - 0.2) * 2.5);
            let src_y = (760.0 + rise + text_h + 72.0).max(1000.0);
            self.dl.rect(
                WIDTH * 0.5 - 30.0,
                src_y - 30.0,
                60.0,
                2.0,
                color::alpha(pal.accent2, 0.5 * a),
                1.0,
            );
            self.centered(
                src,
                src_y,
                &TextStyle::new(FontId::Mono, 26.0, pal.muted),
                a * 0.9,
            );
        }
    }

    fn outro(
        &mut self,
        title: &str,
        subtitle: &Option<String>,
        sources: &[String],
        p: f32,
        alpha: f32,
    ) {
        let pal = self.palette;
        let rise = (1.0 - ease_out_cubic(p)) * 36.0;
        self.dl.glow(
            WIDTH * 0.5,
            840.0,
            560.0,
            color::alpha(pal.accent, 0.05 * alpha),
            3.0,
        );
        // A single quiet mark instead of a heavy logo block.
        self.dl.rect(
            WIDTH * 0.5 - 42.0,
            620.0 + rise,
            84.0,
            84.0,
            color::alpha(pal.accent, 0.14 * alpha),
            22.0,
        );
        self.dl.rect(
            WIDTH * 0.5 - 42.0,
            620.0 + rise,
            84.0,
            3.0,
            color::alpha(pal.accent, 0.7 * alpha),
            1.5,
        );
        self.centered(
            "R",
            630.0 + rise,
            &TextStyle::new(FontId::Display, 56.0, pal.ink),
            alpha,
        );
        let title_h = self.centered(
            title,
            790.0 + rise,
            &TextStyle::new(FontId::Display, 76.0, pal.ink)
                .with_width(860.0)
                .with_line_height(1.12),
            alpha,
        );
        let rule_y = 790.0 + rise + title_h + 36.0;
        self.dl.rect(
            WIDTH * 0.5 - 50.0,
            rule_y,
            100.0,
            3.0,
            color::alpha(pal.accent, 0.55 * alpha),
            1.5,
        );
        let mut content_bottom = rule_y;
        if let Some(sub) = subtitle {
            let a = alpha * smoothstep((p - 0.15) * 3.0);
            let sub_h = self.centered(
                sub,
                rule_y + 60.0,
                &TextStyle::new(FontId::Regular, 32.0, pal.muted).with_width(760.0),
                a * 0.95,
            );
            content_bottom = rule_y + 60.0 + sub_h;
        }
        if !sources.is_empty() {
            let a = alpha * smoothstep((p - 0.3) * 2.5);
            let line = sources
                .iter()
                .take(3)
                .cloned()
                .collect::<Vec<_>>()
                .join("  ·  ");
            self.centered(
                &format!("SOURCES  {line}"),
                (content_bottom + 110.0).max(1250.0),
                &TextStyle::new(FontId::Mono, 22.0, pal.muted).with_width(860.0),
                a * 0.8,
            );
        }
    }
}

pub struct Painter;

impl Painter {
    pub fn paint(
        text_engine: &mut TextEngine,
        queue: &wgpu::Queue,
        sb: &Storyboard,
        t: f64,
    ) -> Frame {
        let tf = t as f32;
        let palette = Palette::for_style(&sb.style);
        let pulse = beat_pulse(&sb.beats, tf);
        let mut ctx = Ctx {
            text: text_engine,
            queue,
            dl: DrawList::new(),
            camera: Camera::default(),
            vp: Camera::default().view_proj(WIDTH / HEIGHT),
            palette,
            pulse,
        };

        ctx.particles(tf, palette.accent, 46);
        ctx.particles(tf + 9.0, palette.accent2, 26);
        // the frame breathes with the music
        ctx.dl.glow(
            WIDTH * 0.5,
            HEIGHT * 0.98,
            HEIGHT * 0.42,
            color::alpha(palette.accent, 0.025 + pulse * 0.035),
            2.2,
        );

        for scene in &sb.scenes {
            let base = scene.base();
            let (start, end) = (base.start as f32, base.end as f32);
            let dur = (end - start).max(0.001);
            let fade_in = 0.35_f32.min(dur * 0.4);
            let fade_out = 0.30_f32.min(dur * 0.4);
            if tf < start - fade_in || tf > end + fade_out {
                continue;
            }
            let alpha = scene_alpha(base, t);
            let p = base.progress(t) as f32;
            let shape_mark = ctx.dl.shapes.len();
            let text_mark = ctx.dl.text.len();
            match scene {
                Scene::Hook { kicker, title, .. } => ctx.hook(kicker, title, p, alpha),
                Scene::Bars3d {
                    title,
                    values,
                    labels,
                    unit,
                    ..
                } => ctx.bars3d(title, values, labels, unit, p, alpha),
                Scene::Chart {
                    title,
                    series,
                    baseline,
                    annotations,
                    markers,
                    ..
                } => ctx.chart(
                    title,
                    series,
                    *baseline,
                    annotations,
                    markers,
                    p,
                    alpha,
                ),
                Scene::Stats { title, items, .. } => ctx.stats(title, items, p, alpha),
                Scene::Cards { title, cards, .. } => ctx.cards(title, cards, p, alpha),
                Scene::Globe { title, points, .. } => ctx.globe(title, points, p, alpha),
                Scene::Quote { text, source, .. } => ctx.quote(text, source, p, alpha),
                Scene::Outro {
                    title, subtitle, ..
                } => ctx.outro(title, subtitle, &sb.sources, p, alpha),
            }

            // slide_up: shift only this scene's fresh vertices, after it drew.
            if base.transition_in == "slide_up" {
                let k = 1.0 - ease_out_cubic(((tf - start) / 0.42).clamp(0.0, 1.0));
                let offset = k * 64.0;
                for v in &mut ctx.dl.text[text_mark..] {
                    v.pos[1] += offset;
                }
                for v in &mut ctx.dl.shapes[shape_mark..] {
                    v.rect[1] += offset;
                }
            }
        }

        captions(ctx.text, queue, &mut ctx.dl, sb, tf, palette);

        // Progress hairline: where we are in the short, at a glance.
        let progress = ((t / sb.duration.max(0.001)) as f32).clamp(0.0, 1.0);
        ctx.dl
            .rect(0.0, 0.0, WIDTH, 2.0, color::alpha(palette.ink, 0.06), 0.0);
        ctx.dl.rect(
            0.0,
            0.0,
            WIDTH * progress,
            2.0,
            color::alpha(palette.accent, 0.75),
            0.0,
        );

        Frame {
            draw: ctx.dl,
            view_proj: ctx.vp,
            camera_eye: ctx.camera.eye,
        }
    }
}

/// Word-by-word karaoke captions.
fn captions(
    text: &mut TextEngine,
    queue: &wgpu::Queue,
    dl: &mut DrawList,
    sb: &Storyboard,
    t: f32,
    palette: Palette,
) {
    let line: Option<&CaptionLine> = sb
        .captions
        .iter()
        .find(|c| t as f64 >= c.start && (t as f64) <= c.end);
    let Some(line) = line else { return };

    let max_w = WIDTH - 2.0 * MARGIN - 20.0;
    let bottom = HEIGHT - SAFE_BOTTOM - 40.0;

    // No word timings: show the plain text so captions never silently vanish.
    if line.words.is_empty() {
        let mut st = TextStyle::new(FontId::Bold, font::CAPTION, palette.ink);
        st.align = Align::Center;
        st.max_width = Some(max_w);
        text.push_text(
            queue,
            &mut dl.text,
            &line.text,
            WIDTH * 0.5,
            bottom - font::CAPTION * 1.2,
            &st,
        );
        return;
    }

    let space = text.measure(" ", FontId::Bold, font::CAPTION);

    // wrap words into lines
    let mut lines: Vec<Vec<usize>> = vec![Vec::new()];
    let mut line_w = 0.0;
    for (i, w) in line.words.iter().enumerate() {
        let ww = text.measure(&w.text, FontId::Bold, font::CAPTION);
        let extra = if lines.last().unwrap().is_empty() {
            ww
        } else {
            ww + space
        };
        if line_w + extra > max_w && !lines.last().unwrap().is_empty() {
            lines.push(Vec::new());
            line_w = 0.0;
        }
        line_w += if lines.last().unwrap().is_empty() {
            ww
        } else {
            ww + space
        };
        lines.last_mut().unwrap().push(i);
    }
    let lines = &lines[lines.len().saturating_sub(2)..];

    let active = line
        .words
        .iter()
        .rposition(|w| t >= w.start as f32)
        .unwrap_or(usize::MAX);
    let lh = font::CAPTION * 1.16;
    let total_h = lines.len() as f32 * lh;
    let mut y = bottom - total_h;

    for words in lines {
        let mut size = font::CAPTION;
        let mut widths: Vec<f32> = words
            .iter()
            .map(|&i| text.measure(&line.words[i].text, FontId::Bold, size))
            .collect();
        let mut sp = space;
        let mut total: f32 =
            widths.iter().sum::<f32>() + sp * (words.len().saturating_sub(1)) as f32;
        // A single over-wide word must not run off the safe area: shrink the line.
        if total > max_w {
            size = (size * max_w / total).max(26.0);
            sp = text.measure(" ", FontId::Bold, size);
            widths = words
                .iter()
                .map(|&i| text.measure(&line.words[i].text, FontId::Bold, size))
                .collect();
            total = widths.iter().sum::<f32>() + sp * (words.len().saturating_sub(1)) as f32;
        }
        let mut x = WIDTH * 0.5 - total * 0.5;
        for (k, &i) in words.iter().enumerate() {
            let word = &line.words[i];
            let is_active = i == active;
            let ww = widths[k];
            // Small eased lift keeps the active word alive without bouncing.
            let lift = if is_active {
                ease_out_cubic(((t - word.start as f32) / 0.16).clamp(0.0, 1.0)) * 6.0
            } else {
                0.0
            };

            if is_active {
                // grow the highlight around the word instead of snapping it
                let grow = smoothstep(((t - word.start as f32) / 0.12).clamp(0.0, 1.0));
                let full = ww + 20.0;
                let highlight = full * grow;
                dl.rect(
                    x + ww * 0.5 - highlight * 0.5,
                    y - 8.0 - lift,
                    highlight,
                    size + 18.0,
                    color::alpha(palette.accent, 0.16),
                    14.0,
                );
            }
            // shadow for legibility over any background
            let shadow = TextStyle::new(FontId::Bold, size, [0.0, 0.0, 0.0, 0.55]);
            text.push_text(
                queue,
                &mut dl.text,
                &word.text,
                x + 2.0,
                y + 4.0 - lift,
                &shadow,
            );

            let col = if is_active { palette.accent } else { palette.ink };
            let st = TextStyle::new(FontId::Bold, size, col);
            text.push_text(queue, &mut dl.text, &word.text, x, y - lift, &st);
            x += ww + sp;
        }
        y += lh;
    }
}
