struct Uniforms {
    time: f32,
    progress: f32,
    pad: vec2<f32>,
};

@group(0) @binding(0) var<uniform> u: Uniforms;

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
    o.uv = p[i] * 0.5 + 0.5;
    return o;
}

fn hash21(p: vec2<f32>) -> f32 {
    var q = fract(p * vec2<f32>(123.34, 456.21));
    q += dot(q, q + 45.32);
    return fract(q.x * q.y);
}

@fragment
fn fs(in: VOut) -> @location(0) vec4<f32> {
    let uv = in.uv;
    // deep navy vertical gradient
    let top = vec3<f32>(0.012, 0.016, 0.035);
    let bottom = vec3<f32>(0.025, 0.055, 0.095);
    var col = mix(top, bottom, smoothstep(0.0, 1.0, uv.y));

    // soft glow behind the subject area
    let d = distance(uv, vec2<f32>(0.5, 0.42));
    let glow = smoothstep(0.55, 0.0, d);
    col += glow * vec3<f32>(0.02, 0.07, 0.10);

    // slow sweep of light
    let sweep = smoothstep(0.25, 0.0, abs(uv.x - fract(u.time * 0.05) * 1.4 + 0.2));
    col += sweep * vec3<f32>(0.01, 0.03, 0.05);

    // film grain
    let grain = (hash21(uv * vec2<f32>(1920.0, 1080.0) + u.time) - 0.5) * 0.025;
    col += grain;

    // vignette
    let vig = smoothstep(0.95, 0.25, distance(uv, vec2<f32>(0.5)));
    col *= mix(0.65, 1.0, vig);

    return vec4<f32>(col, 1.0);
}
