//! Text: font loading, glyph rasterization into an R8 atlas, and layout.

use ab_glyph::{Font, FontVec, PxScale, ScaleFont};
use anyhow::{Context, Result};
use std::cell::RefCell;
use std::collections::HashMap;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum FontId {
    Display = 0,
    Bold = 1,
    Regular = 2,
    Mono = 3,
}

impl FontId {
    fn index(self) -> u8 {
        self as u8
    }
}

pub struct Fonts {
    display: FontVec,
    bold: FontVec,
    regular: FontVec,
    mono: FontVec,
}

impl Fonts {
    /// Loads the given files; missing entries fall back to the regular font.
    pub fn load(
        display_p: &std::path::Path,
        bold_p: &std::path::Path,
        regular_p: &std::path::Path,
        mono_p: &std::path::Path,
    ) -> Result<Self> {
        let read = |p: &std::path::Path| -> Result<FontVec> {
            let bytes =
                std::fs::read(p).with_context(|| format!("reading font {}", p.display()))?;
            FontVec::try_from_vec(bytes).with_context(|| format!("parsing font {}", p.display()))
        };
        let regular = read(regular_p)?;
        let display = read(display_p).or_else(|_| read(regular_p))?;
        let bold = read(bold_p).or_else(|_| read(regular_p))?;
        let mono = read(mono_p).or_else(|_| read(regular_p))?;
        Ok(Self {
            display,
            bold,
            regular,
            mono,
        })
    }

    fn get(&self, id: FontId) -> &FontVec {
        match id {
            FontId::Display => &self.display,
            FontId::Bold => &self.bold,
            FontId::Regular => &self.regular,
            FontId::Mono => &self.mono,
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Glyph {
    pub uv: [f32; 4],
    pub offset: [f32; 2],
    pub size: [f32; 2],
    pub advance: f32,
}

#[repr(C)]
#[derive(Clone, Copy, bytemuck::Pod, bytemuck::Zeroable)]
pub struct TextVertex {
    /// Top-left of the glyph quad in pixels.
    pub pos: [f32; 2],
    pub size: [f32; 2],
    pub uv: [f32; 4],
    pub color: [f32; 4],
}

#[derive(Clone, Copy)]
pub struct TextStyle {
    pub font: FontId,
    pub size: f32,
    pub color: [f32; 4],
    pub line_height: f32,
    pub max_width: Option<f32>,
    pub align: Align,
    /// Extra advance added after every glyph, in pixels.
    pub letter_spacing: f32,
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Align {
    Left,
    Center,
    Right,
}

impl TextStyle {
    pub fn new(font: FontId, size: f32, color: [f32; 4]) -> Self {
        Self {
            font,
            size,
            color,
            line_height: 1.18,
            max_width: None,
            align: Align::Left,
            letter_spacing: 0.0,
        }
    }
    pub fn with_width(mut self, w: f32) -> Self {
        self.max_width = Some(w);
        self
    }
    pub fn centered(mut self) -> Self {
        self.align = Align::Center;
        self
    }
    pub fn with_line_height(mut self, h: f32) -> Self {
        self.line_height = h;
        self
    }
    pub fn with_align_right(mut self) -> Self {
        self.align = Align::Right;
        self
    }
    pub fn with_letter_spacing(mut self, spacing: f32) -> Self {
        self.letter_spacing = spacing;
        self
    }
}

/// Cap on cached measurements. When the cache fills it is cleared wholesale,
/// so memory stays bounded no matter how much text a project renders.
const WIDTH_CACHE_CAP: usize = 4096;

/// Bounded memo of advance widths, keyed by (font, rounded size, text hash).
/// The text itself is kept alongside the width so a hash collision can never
/// return the wrong measurement.
#[derive(Default)]
struct WidthCache {
    entries: HashMap<(u8, u16, u64), (Box<str>, f32)>,
}

impl WidthCache {
    fn get(&self, font: FontId, size_px: u16, text: &str) -> Option<f32> {
        let key = (font.index(), size_px, hash_text(text));
        self.entries
            .get(&key)
            .and_then(|(cached, width)| (&**cached == text).then_some(*width))
    }

    fn insert(&mut self, font: FontId, size_px: u16, text: &str, width: f32) {
        if self.entries.len() >= WIDTH_CACHE_CAP {
            self.entries.clear();
        }
        self.entries.insert(
            (font.index(), size_px, hash_text(text)),
            (Box::from(text), width),
        );
    }
}

/// FNV-1a: cheap, deterministic, and allocation free.
fn hash_text(text: &str) -> u64 {
    let mut h: u64 = 0xcbf2_9ce4_8422_2325;
    for b in text.bytes() {
        h ^= b as u64;
        h = h.wrapping_mul(0x0000_0100_0000_01b3);
    }
    h
}

/// Pixel size shared by measurement, wrapping, and glyph rasterization.
fn round_size(size: f32) -> u16 {
    size.round().clamp(1.0, 512.0) as u16
}

/// Kerned advance width at a rounded pixel size, without letter spacing.
fn measure_raw(fonts: &Fonts, text: &str, font: FontId, size_px: u16) -> f32 {
    let f = fonts.get(font);
    let scaled = f.as_scaled(PxScale::from(size_px as f32));
    let mut width = 0.0;
    let mut prev = None;
    for ch in text.chars() {
        let gid = scaled.glyph_id(ch);
        if let Some(p) = prev {
            width += scaled.kern(p, gid);
        }
        width += scaled.h_advance(gid);
        prev = Some(gid);
    }
    width
}

/// Cached base width plus the (linear) letter-spacing contribution. Caching
/// only the base keeps the key independent of spacing: one shaping pass serves
/// every spacing a caller might ask for.
fn measure_cached(
    fonts: &Fonts,
    cache: &RefCell<WidthCache>,
    text: &str,
    font: FontId,
    size: f32,
    letter_spacing: f32,
) -> f32 {
    let size_px = round_size(size);
    // Scope the borrow: the Ref must be gone before the miss path borrows mut.
    let cached = { cache.borrow().get(font, size_px, text) };
    let base = match cached {
        Some(w) => w,
        None => {
            let w = measure_raw(fonts, text, font, size_px);
            cache.borrow_mut().insert(font, size_px, text, w);
            w
        }
    };
    if letter_spacing == 0.0 {
        return base;
    }
    base + letter_spacing * text.chars().count() as f32
}

pub struct TextEngine {
    fonts: Fonts,
    atlas_px: u32,
    pen_x: u32,
    pen_y: u32,
    row_h: u32,
    cache: HashMap<(u8, char, u16), Option<Glyph>>,
    width_cache: RefCell<WidthCache>,
    pub atlas: wgpu::Texture,
    pub view: wgpu::TextureView,
    pub sampler: wgpu::Sampler,
}

impl TextEngine {
    pub fn new(device: &wgpu::Device, fonts: Fonts) -> Self {
        // 4096^2 R8 = 16 MB: enough for a long video with many sizes. If it ever
        // fills, text is dropped with a loud warning rather than corrupting frames.
        let atlas_px = device.limits().max_texture_dimension_2d.min(4096);
        let atlas = device.create_texture(&wgpu::TextureDescriptor {
            label: Some("glyph atlas"),
            size: wgpu::Extent3d {
                width: atlas_px,
                height: atlas_px,
                depth_or_array_layers: 1,
            },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: wgpu::TextureFormat::R8Unorm,
            usage: wgpu::TextureUsages::TEXTURE_BINDING
                | wgpu::TextureUsages::COPY_DST
                | wgpu::TextureUsages::COPY_SRC,
            view_formats: &[],
        });
        let view = atlas.create_view(&wgpu::TextureViewDescriptor::default());
        let sampler = device.create_sampler(&wgpu::SamplerDescriptor {
            label: Some("glyph sampler"),
            mag_filter: wgpu::FilterMode::Linear,
            min_filter: wgpu::FilterMode::Linear,
            ..Default::default()
        });
        Self {
            fonts,
            atlas_px,
            pen_x: 0,
            pen_y: 0,
            row_h: 0,
            cache: HashMap::new(),
            width_cache: RefCell::new(WidthCache::default()),
            atlas,
            view,
            sampler,
        }
    }

    /// Debug helper: count non-zero bytes in the glyph atlas.
    pub fn debug_atlas_nonzero(&self, device: &wgpu::Device, queue: &wgpu::Queue) -> u64 {
        let bytes_per_row = self.atlas_px;
        let size = (bytes_per_row * self.atlas_px) as u64;
        let buf = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("atlas debug"),
            size,
            usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
            mapped_at_creation: false,
        });
        let mut enc = device.create_command_encoder(&wgpu::CommandEncoderDescriptor::default());
        enc.copy_texture_to_buffer(
            wgpu::ImageCopyTexture {
                texture: &self.atlas,
                mip_level: 0,
                origin: wgpu::Origin3d::ZERO,
                aspect: wgpu::TextureAspect::All,
            },
            wgpu::ImageCopyBuffer {
                buffer: &buf,
                layout: wgpu::ImageDataLayout {
                    offset: 0,
                    bytes_per_row: Some(bytes_per_row),
                    rows_per_image: Some(self.atlas_px),
                },
            },
            wgpu::Extent3d {
                width: self.atlas_px,
                height: self.atlas_px,
                depth_or_array_layers: 1,
            },
        );
        queue.submit([enc.finish()]);
        let slice = buf.slice(..);
        let (tx, rx) = std::sync::mpsc::channel();
        slice.map_async(wgpu::MapMode::Read, move |r| {
            let _ = tx.send(r);
        });
        device.poll(wgpu::Maintain::Wait);
        let _ = rx.recv();
        let data = slice.get_mapped_range();
        let nz = data.iter().filter(|&&b| b != 0).count() as u64;
        drop(data);
        buf.unmap();
        nz
    }

    pub fn measure(&self, text: &str, font: FontId, size: f32) -> f32 {
        measure_cached(&self.fonts, &self.width_cache, text, font, size, 0.0)
    }

    /// Like [`Self::measure`], but accounts for letter spacing (an extra
    /// advance after every glyph).
    pub fn measure_with_spacing(
        &self,
        text: &str,
        font: FontId,
        size: f32,
        letter_spacing: f32,
    ) -> f32 {
        measure_cached(
            &self.fonts,
            &self.width_cache,
            text,
            font,
            size,
            letter_spacing,
        )
    }

    fn glyph(&mut self, queue: &wgpu::Queue, font: FontId, ch: char, size: f32) -> Option<Glyph> {
        let size_px = size.round().clamp(1.0, 512.0) as u16;
        let key = (font.index(), ch, size_px);
        if let Some(cached) = self.cache.get(&key) {
            return *cached;
        }

        let f = self.fonts.get(font);
        let scale = PxScale::from(size_px as f32);
        let scaled = f.as_scaled(scale);
        let gid = scaled.glyph_id(ch);
        let advance = scaled.h_advance(gid);
        let glyph = gid.with_scale_and_position(scale, ab_glyph::point(0.0, 0.0));
        let Some(outlined) = f.outline_glyph(glyph) else {
            let g = Glyph {
                uv: [0.0; 4],
                offset: [0.0; 2],
                size: [0.0; 2],
                advance,
            };
            self.cache.insert(key, Some(g));
            return Some(g);
        };

        let bounds = outlined.px_bounds();
        let gw = bounds.width().ceil() as u32;
        let gh = bounds.height().ceil() as u32;
        if gw == 0 || gh == 0 {
            let g = Glyph {
                uv: [0.0; 4],
                offset: [0.0; 2],
                size: [0.0; 2],
                advance,
            };
            self.cache.insert(key, Some(g));
            return Some(g);
        }

        let pad = 1u32;
        let cw = gw + pad * 2;
        let chh = gh + pad * 2;
        if self.pen_x + cw > self.atlas_px {
            self.pen_x = 0;
            self.pen_y += self.row_h + 1;
            self.row_h = 0;
        }
        if self.pen_y + chh > self.atlas_px {
            eprintln!("[reelix] glyph atlas full, text may be missing");
            self.cache.insert(key, None);
            return None;
        }

        let mut bitmap = vec![0u8; (cw * chh) as usize];
        outlined.draw(|x, y, coverage| {
            let px = x + pad;
            let py = y + pad;
            let idx = (py * cw + px) as usize;
            bitmap[idx] = (coverage.clamp(0.0, 1.0) * 255.0) as u8;
        });

        queue.write_texture(
            wgpu::ImageCopyTexture {
                texture: &self.atlas,
                mip_level: 0,
                origin: wgpu::Origin3d {
                    x: self.pen_x,
                    y: self.pen_y,
                    z: 0,
                },
                aspect: wgpu::TextureAspect::All,
            },
            &bitmap,
            wgpu::ImageDataLayout {
                offset: 0,
                bytes_per_row: Some(cw),
                rows_per_image: Some(chh),
            },
            wgpu::Extent3d {
                width: cw,
                height: chh,
                depth_or_array_layers: 1,
            },
        );

        let uv = [
            (self.pen_x + pad) as f32 / self.atlas_px as f32,
            (self.pen_y + pad) as f32 / self.atlas_px as f32,
            (self.pen_x + pad + gw) as f32 / self.atlas_px as f32,
            (self.pen_y + pad + gh) as f32 / self.atlas_px as f32,
        ];
        let g = Glyph {
            uv,
            offset: [bounds.min.x, bounds.min.y],
            size: [gw as f32, gh as f32],
            advance,
        };

        self.pen_x += cw + 1;
        self.row_h = self.row_h.max(chh);
        self.cache.insert(key, Some(g));
        Some(g)
    }

    fn wrap(&self, text: &str, style: &TextStyle) -> Vec<String> {
        let max = style.max_width.unwrap_or(f32::INFINITY);
        wrap_lines(text, max, |s| {
            self.measure_with_spacing(s, style.font, style.size, style.letter_spacing)
        })
    }

    /// Push text quads. (x, y) is the top-left of the text block.
    /// Returns the total height used.
    pub fn push_text(
        &mut self,
        queue: &wgpu::Queue,
        out: &mut Vec<TextVertex>,
        text: &str,
        x: f32,
        y: f32,
        style: &TextStyle,
    ) -> f32 {
        let lines = self.wrap(text, style);
        let line_h = style.size * style.line_height;
        let ascent = self
            .fonts
            .get(style.font)
            .as_scaled(PxScale::from(style.size))
            .ascent();

        for (i, line) in lines.iter().enumerate() {
            let width =
                self.measure_with_spacing(line, style.font, style.size, style.letter_spacing);
            let line_x = match style.align {
                Align::Left => x,
                Align::Center => x - width * 0.5,
                Align::Right => x - width,
            };
            let baseline = y + ascent + i as f32 * line_h;
            let mut pen = line_x;

            // Kerning must be computed before drawing: holding the scaled font
            // borrow across `self.glyph` (which needs &mut self) is impossible.
            let kerns: Vec<f32> = {
                let f = self.fonts.get(style.font);
                let scaled = f.as_scaled(PxScale::from(style.size.round()));
                let mut prev = None;
                line.chars()
                    .map(|ch| {
                        let gid = scaled.glyph_id(ch);
                        let k = prev.map(|p| scaled.kern(p, gid)).unwrap_or(0.0);
                        prev = Some(gid);
                        k
                    })
                    .collect()
            };

            for (ci, ch) in line.chars().enumerate() {
                pen += kerns[ci];
                if let Some(g) = self.glyph(queue, style.font, ch, style.size) {
                    if g.size[0] > 0.0 {
                        let gx = pen + g.offset[0];
                        let gy = baseline + g.offset[1];
                        out.push(TextVertex {
                            pos: [gx, gy],
                            size: [g.size[0], g.size[1]],
                            uv: [g.uv[0], g.uv[1], g.uv[2], g.uv[3]],
                            color: style.color,
                        });
                    }
                    pen += g.advance;
                }
                // Tracked after every glyph (including the last) so wrapping,
                // measurement, and alignment all agree on the line width.
                pen += style.letter_spacing;
            }
        }
        lines.len() as f32 * line_h
    }
}

/// Greedy word wrapping with a light balance pass: the last line of each
/// paragraph never keeps a lone orphan word when one can be moved down.
fn wrap_lines(text: &str, max: f32, mut measure: impl FnMut(&str) -> f32) -> Vec<String> {
    let mut lines = Vec::new();
    for raw_line in text.split('\n') {
        if raw_line.trim().is_empty() {
            lines.push(String::new());
            continue;
        }
        let start = lines.len();
        wrap_paragraph(raw_line, max, &mut measure, &mut lines);
        balance_last_line(&mut lines[start..], max, &mut measure);
    }
    lines
}

fn wrap_paragraph(
    raw: &str,
    max: f32,
    measure: &mut impl FnMut(&str) -> f32,
    lines: &mut Vec<String>,
) {
    let mut current = String::new();
    for word in raw.split_whitespace() {
        if current.is_empty() {
            current.push_str(word);
            continue;
        }
        let mut candidate = String::with_capacity(current.len() + 1 + word.len());
        candidate.push_str(&current);
        candidate.push(' ');
        candidate.push_str(word);
        if measure(&candidate) <= max {
            current = candidate;
        } else {
            lines.push(std::mem::take(&mut current));
            current.push_str(word);
        }
    }
    if !current.is_empty() {
        lines.push(current);
    }
}

/// If the final line holds a single word, pull the last word of the previous
/// line down so the paragraph ends on a fuller line. Only applied when the
/// result still fits `max`; an over-wide word is left alone.
fn balance_last_line(lines: &mut [String], max: f32, measure: &mut impl FnMut(&str) -> f32) {
    if lines.len() < 2 {
        return;
    }
    let last = lines.len() - 1;
    if lines[last].split_whitespace().count() != 1 {
        return;
    }
    let prev_words: Vec<String> = lines[last - 1]
        .split_whitespace()
        .map(str::to_owned)
        .collect();
    if prev_words.len() < 2 {
        return;
    }
    let moved = &prev_words[prev_words.len() - 1];
    let mut candidate = String::with_capacity(moved.len() + 1 + lines[last].len());
    candidate.push_str(moved);
    candidate.push(' ');
    candidate.push_str(&lines[last]);
    if measure(&candidate) > max {
        return;
    }
    lines[last - 1] = prev_words[..prev_words.len() - 1].join(" ");
    lines[last] = candidate;
}

#[cfg(test)]
mod tests {
    use super::*;

    fn test_fonts() -> Fonts {
        let dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../assets/fonts");
        Fonts::load(
            &dir.join("display.ttf"),
            &dir.join("bold.ttf"),
            &dir.join("regular.ttf"),
            &dir.join("mono.ttf"),
        )
        .expect("bundled fonts should load")
    }

    /// Deterministic stand-in for shaping: one fixed advance per character.
    fn fake_measure(s: &str) -> f32 {
        s.chars().count() as f32 * 10.0
    }

    #[test]
    fn measure_is_additive() {
        let fonts = test_fonts();
        let cache = RefCell::new(WidthCache::default());
        let base = measure_cached(&fonts, &cache, "Reelix", FontId::Regular, 32.0, 0.0);
        let half = measure_cached(&fonts, &cache, "Reelix", FontId::Regular, 32.0, 1.5);
        let full = measure_cached(&fonts, &cache, "Reelix", FontId::Regular, 32.0, 3.0);
        let step = 1.5 * "Reelix".chars().count() as f32;
        assert!((half - base - step).abs() < 1e-3);
        assert!((full - half - step).abs() < 1e-3);
    }

    #[test]
    fn letter_spacing_increases_width() {
        let fonts = test_fonts();
        let cache = RefCell::new(WidthCache::default());
        let plain = measure_cached(&fonts, &cache, "spacing", FontId::Mono, 28.0, 0.0);
        let spaced = measure_cached(&fonts, &cache, "spacing", FontId::Mono, 28.0, 2.5);
        assert!(spaced > plain);
        assert!((spaced - plain - 2.5 * 7.0).abs() < 1e-3);
    }

    #[test]
    fn wrap_respects_max_width() {
        let max = 55.0;
        let lines = wrap_lines("aa bb cc dd ee ff gg", max, fake_measure);
        assert!(lines.len() > 1);
        for line in &lines {
            let single_word = line.split_whitespace().count() <= 1;
            assert!(
                fake_measure(line) <= max || single_word,
                "over-wide line: {line:?}"
            );
        }
        assert!(
            lines.last().unwrap().split_whitespace().count() > 1,
            "last line should not be an orphan: {lines:?}"
        );
    }

    #[test]
    fn long_single_word_stays_on_its_own_line() {
        let word = "supercalifragilisticexpialidocious";
        let lines = wrap_lines(&format!("aa {word} bb"), 40.0, fake_measure);
        assert!(
            lines.iter().any(|l| l.as_str() == word),
            "word was split: {lines:?}"
        );
        for line in &lines {
            let words = line.split_whitespace().count();
            assert!(
                words <= 1 || fake_measure(line) <= 40.0,
                "over-wide line: {line:?}"
            );
        }
    }

    #[test]
    fn empty_string() {
        let fonts = test_fonts();
        let cache = RefCell::new(WidthCache::default());
        assert_eq!(
            measure_cached(&fonts, &cache, "", FontId::Regular, 32.0, 4.0),
            0.0
        );
        assert_eq!(wrap_lines("", 100.0, fake_measure), vec![String::new()]);
    }

    #[test]
    fn width_cache_returns_same_value() {
        let fonts = test_fonts();
        let cache = RefCell::new(WidthCache::default());
        let first = measure_cached(&fonts, &cache, "cache me", FontId::Display, 48.0, 1.0);
        let second = measure_cached(&fonts, &cache, "cache me", FontId::Display, 48.0, 1.0);
        assert_eq!(first, second);
        assert_eq!(cache.borrow().entries.len(), 1);
    }

    #[test]
    fn width_cache_is_bounded() {
        let mut cache = WidthCache::default();
        for i in 0..=WIDTH_CACHE_CAP {
            cache.insert(FontId::Regular, 16, &format!("entry {i}"), i as f32);
        }
        assert!(cache.entries.len() <= WIDTH_CACHE_CAP);
    }
}
