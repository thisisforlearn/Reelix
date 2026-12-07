struct Globals {
    resolution: vec2<f32>,
    time: f32,
    _pad: f32,
};

@group(0) @binding(0) var<uniform> g: Globals;

struct VIn {
    @location(0) rect: vec4<f32>,
    @location(1) color: vec4<f32>,
    @location(2) params: vec4<f32>,
};

struct VOut {
    @builtin(position) clip: vec4<f32>,
    @location(0) local: vec2<f32>,
    @location(1) color: vec4<f32>,
    @location(2) params: vec4<f32>,
    @location(3) half: vec2<f32>,
};

@vertex
fn vs(in: VIn, @builtin(vertex_index) vi: u32) -> VOut {
    var corners = array<vec2<f32>, 6>(
        vec2<f32>(0.0, 0.0), vec2<f32>(1.0, 0.0), vec2<f32>(0.0, 1.0),
        vec2<f32>(0.0, 1.0), vec2<f32>(1.0, 0.0), vec2<f32>(1.0, 1.0),
    );
    let c = corners[vi];
    let px = in.rect.xy + c * in.rect.zw;
    let ndc = vec2<f32>(px.x / g.resolution.x * 2.0 - 1.0, 1.0 - px.y / g.resolution.y * 2.0);
    var o: VOut;
    o.clip = vec4<f32>(ndc, 0.0, 1.0);
    o.local = (c - 0.5) * in.rect.zw;
    o.half = in.rect.zw * 0.5;
    o.color = in.color;
    o.params = in.params;
    return o;
}

@fragment
fn fs(in: VOut) -> @location(0) vec4<f32> {
    let kind = in.params.y;
    let half = max(in.half, vec2<f32>(0.001));

    if (kind > 1.5) {
        // soft radial glow
        let d = length(in.local) / max(half.x, 1.0);
        let a = exp(-d * d * in.params.w) * (1.0 - smoothstep(0.85, 1.0, d));
        return vec4<f32>(in.color.rgb, in.color.a * a);
    }

    var dist: f32;
    if (kind < 0.5) {
        let r = min(in.params.x, min(half.x, half.y));
        let q = abs(in.local) - (half - vec2<f32>(r));
        dist = length(max(q, vec2<f32>(0.0))) - r;
    } else {
        dist = (length(in.local / half) - 1.0) * min(half.x, half.y);
    }
    let alpha = 1.0 - smoothstep(-1.0, 1.0, dist);
    return vec4<f32>(in.color.rgb, in.color.a * alpha);
}
