//! Storyboard -> per-frame draw data.
//!
//! This is where the Reelix look lives: layout grid, typography, motion and
//! the 3D/2D layering. Every scene is deterministic given the time.

use crate::anim::*;
use crate::draw::DrawList;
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
    TextStyle {
        font: style.font,
        size: style.size,
        color: [
            style.color[0],
            style.color[1],
            style.color[2],
            style.color[3] * a,
        ],
        line_height: style.line_height,
        max_width: style.max_width,
        align: style.align,
    }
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

fn tone_color(tone: &Option<String>) -> [f32; 4] {
    match tone.as_deref() {
        Some("good") => color::GREEN,
        Some("bad") => color::RED,
        Some("warn") => color::AMBER,
        Some("accent") => color::VIOLET,
        _ => color::CYAN,
    }
}

fn accent_color(name: &Option<String>) -> [f32; 4] {
    match name.as_deref() {
        Some("amber") => color::AMBER,
        Some("violet") => color::VIOLET,
        Some("green") => color::GREEN,
        Some("red") => color::RED,
        _ => color::CYAN,
    }
}

struct Ctx<'a> {
    text: &'a mut TextEngine,
    queue: &'a wgpu::Queue,
    dl: DrawList,
    camera: Camera,
    vp: Mat4,
    /// Primary color of the active style pack.
    accent: [f32; 4],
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
        let Some(t) = title else { return };
        self.dl.rect(
            MARGIN,
            SAFE_TOP + 26.0,
            8.0,
            46.0,
            color::alpha(color::CYAN, alpha),
            4.0,
        );
        self.string(
            t,
            MARGIN + 26.0,
            SAFE_TOP + 18.0,
            &TextStyle::new(FontId::Bold, 46.0, color::INK),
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
        let rise = (1.0 - ease_out_cubic((p * 2.2).clamp(0.0, 1.0))) * 50.0;
        self.dl.glow(
            WIDTH * 0.5,
            820.0,
            620.0 * (1.0 + self.pulse * 0.18),
            color::alpha(color::CYAN, (0.05 + self.pulse * 0.03) * alpha),
            3.0,
        );
        if !kicker.is_empty() {
            self.centered(
                &kicker.to_uppercase(),
                400.0 + rise,
                &TextStyle::new(FontId::Mono, 30.0, color::CYAN),
                alpha * smoothstep(p * 4.0),
            );
        }
        let ty = self.centered(
            title,
            470.0 + rise,
            &TextStyle::new(FontId::Display, font::HOOK, color::INK)
                .with_width(900.0)
                .with_line_height(1.06),
            alpha,
        );
        let line_a = smoothstep((p - 0.15) * 3.0);
        let bar_w = 180.0 * line_a;
        self.dl.rect(
            WIDTH * 0.5 - bar_w * 0.5,
            470.0 + rise + ty + 26.0,
            bar_w,
            6.0,
            color::alpha(color::CYAN, alpha * line_a),
            3.0,
        );
        let _ = HEIGHT;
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

        let max = values.iter().fold(0.0f32, |a, &b| a.max(b.abs())).max(1e-6);
        let gap = 2.6;
        let n = values.len();
        for (i, &v) in values.iter().enumerate() {
            let reveal = stagger(p, i, 0.10, 0.55);
            let h = (v.abs() / max) * 3.4 * ease_out_back(reveal);
            let x = (i as f32 - (n as f32 - 1.0) * 0.5) * gap;
            let tone = if v < 0.0 { color::RED } else { color::CYAN };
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
                            &TextStyle::new(FontId::Regular, 26.0, color::MUTED),
                            a,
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
        p: f32,
        alpha: f32,
    ) {
        self.section_title(title, alpha);
        if series.len() < 2 {
            return;
        }
        let x0 = MARGIN;
        let x1 = WIDTH - MARGIN;
        let y0 = 540.0;
        let y1 = 1250.0;
        self.dl.rect(
            x0 - 28.0,
            y0 - 28.0,
            (x1 - x0) + 56.0,
            (y1 - y0) + 56.0,
            color::alpha(color::INK, 0.03 * alpha),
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

        if let Some(b) = baseline {
            self.dl.dashed_h(
                x0,
                map_y(b),
                x1 - x0,
                (14.0, 12.0),
                color::alpha(color::FAINT, 0.8 * alpha),
                2.0,
            );
        }

        let eased = ease_in_out_cubic(p);
        let drawn = ((series.len() - 1) as f32 * eased) as usize;
        let pts: Vec<(f32, f32)> = series[..=drawn.max(1)]
            .iter()
            .enumerate()
            .map(|(i, &v)| {
                let x = x0 + (i as f32 / (series.len() - 1) as f32) * (x1 - x0);
                (x, map_y(v))
            })
            .collect();

        // area fill
        let floor = baseline.map(map_y).unwrap_or(y1);
        for pair in pts.windows(2) {
            let (xa, ya) = pair[0];
            let (_, yb) = pair[1];
            let top = ya.min(yb);
            let h = (floor - top).max(0.0);
            self.dl.rect(
                xa,
                top,
                (x1 - x0) / series.len() as f32 + 2.0,
                h,
                color::alpha(color::CYAN, 0.045 * alpha),
                0.0,
            );
        }

        self.dl
            .glow_line(&pts, 30.0, color::alpha(color::CYAN, 0.20 * alpha), 7.0);
        self.dl
            .solid_line(&pts, 6.0, color::alpha(color::CYAN, 0.95 * alpha));
        if let Some(&(ex, ey)) = pts.last() {
            let pulse = 1.0 + 0.12 * (p * 18.0).sin();
            self.dl.glow(
                ex,
                ey,
                42.0 * pulse,
                color::alpha(color::CYAN, 0.35 * alpha),
                3.0,
            );
            self.dl.circle(ex, ey, 9.0, color::alpha(color::INK, alpha));
        }

        let change = (series[series.len() - 1] / series[0] - 1.0) * 100.0;
        let tone = if change >= 0.0 {
            color::GREEN
        } else {
            color::RED
        };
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
            &TextStyle::new(FontId::Mono, 28.0, color::MUTED),
            alpha * 0.9,
        );
        self.string(
            &format!("{:.2}", series[series.len() - 1]),
            x1 - 8.0,
            y1 + 18.0,
            &TextStyle::new(FontId::Mono, 28.0, color::MUTED).with_align_right(),
            alpha * 0.9,
        );
    }

    fn stats(&mut self, title: &Option<String>, items: &[StatItem], p: f32, alpha: f32) {
        self.section_title(title, alpha);
        let gap = 24.0;
        let cw = (WIDTH - 2.0 * MARGIN - gap) / 2.0;
        let ch = 236.0;
        for (i, item) in items.iter().take(6).enumerate() {
            let col = (i % 2) as f32;
            let row = (i / 2) as f32;
            let x = MARGIN + col * (cw + gap);
            let y = 560.0 + row * (ch + gap);
            let a = stagger(p, i, 0.10, 0.5) * alpha;
            let yy = y + (1.0 - a / alpha.max(0.001)) * 40.0;
            let tone = tone_color(&item.tone);
            self.dl
                .rect(x, yy, cw, ch, color::alpha(color::INK, 0.035 * a), 26.0);
            self.dl.rect(
                x + 26.0,
                yy + 26.0,
                cw - 52.0,
                2.0,
                color::alpha(color::INK, 0.07 * a),
                1.0,
            );
            self.dl
                .rect(x, yy, 4.0, ch, color::alpha(tone, 0.65 * a), 2.0);
            self.string(
                &item.value,
                x + 28.0,
                yy + 56.0,
                &TextStyle::new(FontId::Display, 78.0, tone),
                a,
            );
            self.string(
                &item.label.to_uppercase(),
                x + 30.0,
                yy + 168.0,
                &TextStyle::new(FontId::Mono, 27.0, color::MUTED),
                a * 0.95,
            );
        }
    }

    fn cards(&mut self, title: &Option<String>, cards: &[reelix_core::Card], p: f32, alpha: f32) {
        self.section_title(title, alpha);
        let w = WIDTH - 2.0 * MARGIN;
        let h = 210.0;
        for (i, card) in cards.iter().take(4).enumerate() {
            let a = stagger(p, i, 0.14, 0.5) * alpha;
            let y = 560.0 + i as f32 * (h + 22.0) + (1.0 - a / alpha.max(0.001)) * 44.0;
            let accent = accent_color(&card.accent);
            self.dl
                .rect(MARGIN, y, w, h, color::alpha(color::INK, 0.035 * a), 24.0);
            self.dl
                .rect(MARGIN, y, 5.0, h, color::alpha(accent, 0.7 * a), 2.0);
            self.string(
                &card.title,
                MARGIN + 34.0,
                y + 30.0,
                &TextStyle::new(FontId::Bold, 46.0, accent),
                a,
            );
            self.string(
                &card.body,
                MARGIN + 34.0,
                y + 96.0,
                &TextStyle::new(FontId::Regular, 36.0, color::MUTED).with_width(w - 68.0),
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
        let rise = (1.0 - ease_out_cubic(p)) * 30.0;
        self.dl.glow(
            WIDTH * 0.5,
            900.0,
            500.0,
            color::alpha(color::VIOLET, 0.045 * alpha),
            3.0,
        );
        self.centered(
            "“",
            560.0 + rise,
            &TextStyle::new(FontId::Display, 200.0, color::alpha(color::VIOLET, 0.35)),
            alpha,
        );
        self.centered(
            text,
            820.0 + rise,
            &TextStyle::new(FontId::Regular, 58.0, color::INK)
                .with_width(860.0)
                .with_line_height(1.22),
            alpha,
        );
        if let Some(src) = source {
            self.centered(
                src,
                1220.0,
                &TextStyle::new(FontId::Mono, 26.0, color::MUTED),
                alpha * 0.9,
            );
        }
    }

    fn outro(&mut self, title: &str, subtitle: &Option<String>, p: f32, alpha: f32) {
        let rise = (1.0 - ease_out_cubic(p)) * 40.0;
        self.dl.glow(
            WIDTH * 0.5,
            860.0,
            560.0,
            color::alpha(color::CYAN, 0.06 * alpha),
            3.0,
        );
        self.dl.rect(
            WIDTH * 0.5 - 48.0,
            640.0 + rise,
            96.0,
            96.0,
            color::alpha(color::CYAN, 0.12 * alpha),
            24.0,
        );
        self.dl.rect(
            WIDTH * 0.5 - 48.0,
            640.0 + rise,
            96.0,
            96.0,
            color::alpha(color::CYAN, 0.5 * alpha),
            24.0,
        );
        self.centered(
            "R",
            648.0 + rise,
            &TextStyle::new(FontId::Display, 62.0, color::INK),
            alpha,
        );
        self.centered(
            title,
            800.0 + rise,
            &TextStyle::new(FontId::Display, 84.0, color::INK)
                .with_width(860.0)
                .with_line_height(1.1),
            alpha,
        );
        if let Some(sub) = subtitle {
            self.centered(
                sub,
                1140.0,
                &TextStyle::new(FontId::Regular, 34.0, color::MUTED).with_width(760.0),
                alpha * 0.95,
            );
        }
        self.dl.rect(
            WIDTH * 0.5 - 60.0,
            1030.0,
            120.0,
            4.0,
            color::alpha(color::CYAN, 0.6 * alpha),
            2.0,
        );
        let _ = SAFE_BOTTOM;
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
        let accent = match sb.style.as_str() {
            "tech" => color::GREEN,
            "documentary" => color::AMBER,
            "cinematic" => [1.0, 0.88, 0.75, 1.0],
            _ => color::CYAN,
        };
        let pulse = beat_pulse(&sb.beats, tf);
        let mut ctx = Ctx {
            text: text_engine,
            queue,
            dl: DrawList::new(),
            camera: Camera::default(),
            vp: Camera::default().view_proj(WIDTH / HEIGHT),
            accent,
            pulse,
        };

        ctx.particles(tf, color::CYAN, 46);
        ctx.particles(tf + 9.0, color::VIOLET, 26);
        // the frame breathes with the music
        let accent = ctx.accent;
        let pulse = ctx.pulse;
        ctx.dl.glow(
            WIDTH * 0.5,
            HEIGHT * 0.98,
            HEIGHT * 0.42,
            color::alpha(accent, 0.025 + pulse * 0.035),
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
                    ..
                } => ctx.chart(title, series, *baseline, p, alpha),
                Scene::Stats { title, items, .. } => ctx.stats(title, items, p, alpha),
                Scene::Cards { title, cards, .. } => ctx.cards(title, cards, p, alpha),
                Scene::Globe { title, points, .. } => ctx.globe(title, points, p, alpha),
                Scene::Quote { text, source, .. } => ctx.quote(text, source, p, alpha),
                Scene::Outro {
                    title, subtitle, ..
                } => ctx.outro(title, subtitle, p, alpha),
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

        captions(ctx.text, queue, &mut ctx.dl, sb, tf);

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
        let mut st = TextStyle::new(FontId::Bold, font::CAPTION, color::INK);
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
            let pop = if is_active { 1.0 } else { 0.0 };
            let ww = widths[k];

            if is_active {
                // grow the highlight around the word instead of snapping it
                let grow = smoothstep(((t - word.start as f32) / 0.12).clamp(0.0, 1.0));
                let full = ww + 20.0;
                let highlight = full * grow;
                dl.rect(
                    x + ww * 0.5 - highlight * 0.5,
                    y - 8.0 - pop * 2.0,
                    highlight,
                    size + 18.0,
                    color::alpha(color::CYAN, 0.16),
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
                y + 4.0 - pop * 2.0,
                &shadow,
            );

            let col = if is_active { color::CYAN } else { color::INK };
            let st = TextStyle::new(FontId::Bold, size, col);
            text.push_text(queue, &mut dl.text, &word.text, x, y - pop * 2.0, &st);
            x += ww + sp;
        }
        y += lh;
    }
}
