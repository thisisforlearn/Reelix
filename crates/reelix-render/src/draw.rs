//! CPU-side draw lists: 2D SDF shapes, glyph quads and 3D bar instances.

use crate::text::TextVertex;
use glam::{Mat4, Vec3};

#[repr(C)]
#[derive(Clone, Copy, bytemuck::Pod, bytemuck::Zeroable)]
pub struct ShapeVertex {
    pub rect: [f32; 4],
    pub color: [f32; 4],
    /// [radius, kind(0 rect, 1 ellipse, 2 glow), unused, softness]
    pub params: [f32; 4],
}

#[repr(C)]
#[derive(Clone, Copy, bytemuck::Pod, bytemuck::Zeroable)]
pub struct BarInstance {
    pub model: [[f32; 4]; 4],
    /// Per-instance view-projection: overlapping scenes must not share a camera.
    pub vp: [[f32; 4]; 4],
    pub color: [f32; 4],
}

#[derive(Default)]
pub struct DrawList {
    pub shapes: Vec<ShapeVertex>,
    pub text: Vec<TextVertex>,
    pub bars: Vec<BarInstance>,
}

impl DrawList {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn rect(&mut self, x: f32, y: f32, w: f32, h: f32, color: [f32; 4], radius: f32) {
        self.shapes.push(ShapeVertex {
            rect: [x, y, w, h],
            color,
            params: [radius, 0.0, 0.0, 1.0],
        });
    }

    pub fn ellipse(&mut self, cx: f32, cy: f32, rx: f32, ry: f32, color: [f32; 4]) {
        self.shapes.push(ShapeVertex {
            rect: [cx - rx, cy - ry, rx * 2.0, ry * 2.0],
            color,
            params: [0.0, 1.0, 0.0, 1.0],
        });
    }

    pub fn circle(&mut self, cx: f32, cy: f32, r: f32, color: [f32; 4]) {
        self.ellipse(cx, cy, r, r, color);
    }

    /// Soft radial glow. `softness` ~ 2..6.
    pub fn glow(&mut self, cx: f32, cy: f32, r: f32, color: [f32; 4], softness: f32) {
        self.shapes.push(ShapeVertex {
            rect: [cx - r, cy - r, r * 2.0, r * 2.0],
            color,
            params: [0.0, 2.0, 0.0, softness],
        });
    }

    /// A glowing polyline made of overlapping dots (no rotation needed).
    pub fn glow_line(&mut self, points: &[(f32, f32)], width: f32, color: [f32; 4], step: f32) {
        for pair in points.windows(2) {
            let (x0, y0) = pair[0];
            let (x1, y1) = pair[1];
            let dx = x1 - x0;
            let dy = y1 - y0;
            let len = (dx * dx + dy * dy).sqrt().max(0.001);
            let n = (len / step).ceil().max(1.0) as usize;
            for i in 0..=n {
                let t = i as f32 / n as f32;
                self.glow(x0 + dx * t, y0 + dy * t, width, color, 3.5);
            }
        }
    }

    pub fn solid_line(&mut self, points: &[(f32, f32)], width: f32, color: [f32; 4]) {
        for pair in points.windows(2) {
            let (x0, y0) = pair[0];
            let (x1, y1) = pair[1];
            let dx = x1 - x0;
            let dy = y1 - y0;
            let len = (dx * dx + dy * dy).sqrt().max(0.001);
            let n = (len / (width * 0.6).max(1.0)).ceil().max(1.0) as usize;
            for i in 0..=n {
                let t = i as f32 / n as f32;
                self.circle(x0 + dx * t, y0 + dy * t, width * 0.5, color);
            }
        }
    }

    /// Dashed horizontal rule. `dash_gap` is (dash length, gap length).
    pub fn dashed_h(
        &mut self,
        x: f32,
        y: f32,
        w: f32,
        dash_gap: (f32, f32),
        color: [f32; 4],
        thick: f32,
    ) {
        let (dash, gap) = dash_gap;
        let mut cursor = x;
        while cursor < x + w {
            let seg = dash.min(x + w - cursor);
            self.rect(cursor, y, seg, thick, color, thick * 0.5);
            cursor += dash + gap;
        }
    }

    pub fn bar(&mut self, vp: Mat4, center: Vec3, size: Vec3, color: [f32; 4]) {
        // the cube spans -1..1, so half of the wanted extent
        let model = Mat4::from_scale_rotation_translation(size * 0.5, glam::Quat::IDENTITY, center);
        self.bars.push(BarInstance {
            model: model.to_cols_array_2d(),
            vp: vp.to_cols_array_2d(),
            color,
        });
    }
}

/// Unit cube: 36 vertices, position + normal, centered at the origin.
pub const CUBE: [[f32; 6]; 36] = cube();

const fn cube() -> [[f32; 6]; 36] {
    // 12 triangles (two per face), each with position + face normal
    let tris: [[[f32; 3]; 3]; 12] = [
        [[1.0, -1.0, -1.0], [1.0, 1.0, -1.0], [1.0, 1.0, 1.0]],
        [[1.0, -1.0, -1.0], [1.0, 1.0, 1.0], [1.0, -1.0, 1.0]],
        [[-1.0, -1.0, 1.0], [-1.0, 1.0, 1.0], [-1.0, 1.0, -1.0]],
        [[-1.0, -1.0, 1.0], [-1.0, 1.0, -1.0], [-1.0, -1.0, -1.0]],
        [[-1.0, 1.0, -1.0], [-1.0, 1.0, 1.0], [1.0, 1.0, 1.0]],
        [[-1.0, 1.0, -1.0], [1.0, 1.0, 1.0], [1.0, 1.0, -1.0]],
        [[-1.0, -1.0, 1.0], [1.0, -1.0, 1.0], [1.0, -1.0, -1.0]],
        [[-1.0, -1.0, 1.0], [1.0, -1.0, -1.0], [-1.0, -1.0, -1.0]],
        [[-1.0, -1.0, 1.0], [-1.0, 1.0, 1.0], [1.0, 1.0, 1.0]],
        [[-1.0, -1.0, 1.0], [1.0, 1.0, 1.0], [1.0, -1.0, 1.0]],
        [[1.0, -1.0, -1.0], [1.0, 1.0, -1.0], [-1.0, 1.0, -1.0]],
        [[1.0, -1.0, -1.0], [-1.0, 1.0, -1.0], [-1.0, -1.0, -1.0]],
    ];
    let normals = [
        [1.0, 0.0, 0.0],
        [-1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
        [0.0, -1.0, 0.0],
        [0.0, 0.0, 1.0],
        [0.0, 0.0, -1.0],
    ];
    let mut out = [[0.0; 6]; 36];
    let mut k = 0;
    let mut tri = 0;
    while tri < 12 {
        let n = normals[tri / 2];
        let mut v = 0;
        while v < 3 {
            let p = tris[tri][v];
            out[k] = [p[0], p[1], p[2], n[0], n[1], n[2]];
            k += 1;
            v += 1;
        }
        tri += 1;
    }
    out
}
