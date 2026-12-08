struct Globals {
    resolution: vec2<f32>,
    time: f32,
    _pad: f32,
};

@group(0) @binding(0) var<uniform> g: Globals;
@group(0) @binding(1) var scene_tex: texture_2d<f32>;
@group(0) @binding(2) var scene_smp: sampler;

struct VOut {
    @builtin(position) pos: vec4<f32>,
    @location(0) uv: vec2<f32>,
};

@vertex
fn vs(@builtin(vertex_index) i: u32) -> VOut {
    var p = array<vec2<f32>, 6>(
        vec2<f32>(-1.0, -1.0), vec2<f32>(1.0, -1.0), vec2<f32>(-1.0, 1.0),
        vec2<f32>(-1.0, 1.0), vec2<f32>(1.0, -1.0), vec2<f32>(1.0, 1.0),
    );
    var o: VOut;
    o.pos = vec4<f32>(p[i], 0.0, 1.0);
    // NDC +y is the top of the framebuffer, which is texture row 0 (uv.y = 0).
    o.uv = vec2<f32>(p[i].x * 0.5 + 0.5, 0.5 - p[i].y * 0.5);
    return o;
}

fn hash21(p: vec2<f32>) -> f32 {
    var q = fract(p * vec2<f32>(123.34, 456.21));
    q += dot(q, q + 45.32);
    return fract(q.x * q.y);
}

fn luminance(c: vec3<f32>) -> f32 {
    return dot(c, vec3<f32>(0.2126, 0.7152, 0.0722));
}

// 15 scene taps total: 3 for chromatic aberration, 12 for bloom.
@fragment
fn fs(in: VOut) -> @location(0) vec4<f32> {
    let uv = in.uv;
    let px = 1.0 / g.resolution;
    let centered = uv - vec2<f32>(0.5);
    // 0 at the centre, 1 at the corners.
    let edge = dot(centered, centered) * 2.0;

    // Chromatic aberration: radial, grows toward the edges, <= ~1.4 px at the corners.
    let ca = centered * edge * 2.0 * px;
    let base = textureSampleLevel(scene_tex, scene_smp, uv, 0.0);
    let outward = textureSampleLevel(scene_tex, scene_smp, uv + ca, 0.0);
    let inward = textureSampleLevel(scene_tex, scene_smp, uv - ca, 0.0);
    var col = vec3<f32>(outward.r, base.g, inward.b);

    // Cheap bloom: 12 taps on a golden-angle spiral, 2-6 px radius, bright
    // areas only with a soft knee around 0.6, added back at 0.35.
    var bloom = vec3<f32>(0.0);
    let golden = 2.39996323;
    for (var i: i32 = 0; i < 12; i = i + 1) {
        let fi = f32(i);
        let ang = fi * golden;
        let radius = mix(2.0, 6.0, sqrt((fi + 0.5) / 12.0));
        let s = textureSampleLevel(
            scene_tex,
            scene_smp,
            uv + vec2<f32>(cos(ang), sin(ang)) * radius * px,
            0.0,
        ).rgb;
        let bright = smoothstep(0.6, 0.9, max(s.r, max(s.g, s.b)));
        bloom += s * bright;
    }
    col += bloom * (0.35 / 12.0);

    // Vignette.
    let vig = 1.0 - smoothstep(0.3, 0.95, length(centered));
    col *= mix(0.78, 1.0, vig);

    // Gentle contrast + saturation lift.
    let luma = luminance(col);
    col = mix(vec3<f32>(luma), col, 1.06);
    col = (col - vec3<f32>(0.5)) * 1.05 + vec3<f32>(0.5);

    // Fine animated grain, same hash style as bg.wgsl.
    let grain = (hash21(uv * g.resolution + g.time) - 0.5) * 0.025;
    col += grain;

    return vec4<f32>(clamp(col, vec3<f32>(0.0), vec3<f32>(1.0)), 1.0);
}
