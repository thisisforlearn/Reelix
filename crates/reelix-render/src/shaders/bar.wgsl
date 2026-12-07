struct Globals {
    resolution: vec2<f32>,
    time: f32,
    _pad: f32,
    view_proj: mat4x4<f32>,
    camera: vec3<f32>,
    _pad2: f32,
};

@group(0) @binding(0) var<uniform> g: Globals;

struct VIn {
    @location(0) pos: vec3<f32>,
    @location(1) normal: vec3<f32>,
    @location(2) m0: vec4<f32>,
    @location(3) m1: vec4<f32>,
    @location(4) m2: vec4<f32>,
    @location(5) m3: vec4<f32>,
    @location(6) v0: vec4<f32>,
    @location(7) v1: vec4<f32>,
    @location(8) v2: vec4<f32>,
    @location(9) v3: vec4<f32>,
    @location(10) color: vec4<f32>,
};

struct VOut {
    @builtin(position) clip: vec4<f32>,
    @location(0) world: vec3<f32>,
    @location(1) normal: vec3<f32>,
    @location(2) color: vec4<f32>,
};

@vertex
fn vs(in: VIn) -> VOut {
    let model = mat4x4<f32>(in.m0, in.m1, in.m2, in.m3);
    let vp = mat4x4<f32>(in.v0, in.v1, in.v2, in.v3);
    let world = model * vec4<f32>(in.pos, 1.0);
    var o: VOut;
    o.clip = vp * world;
    o.world = world.xyz;
    o.normal = normalize((model * vec4<f32>(in.normal, 0.0)).xyz);
    o.color = in.color;
    return o;
}

@fragment
fn fs(in: VOut) -> @location(0) vec4<f32> {
    let n = normalize(in.normal);
    let view = normalize(g.camera - in.world);
    let key = normalize(vec3<f32>(-0.4, 0.8, 0.6));
    let fill = normalize(vec3<f32>(0.7, 0.2, 0.4));

    let ndl = max(dot(n, key), 0.0);
    let fill_d = max(dot(n, fill), 0.0);
    let rim = pow(1.0 - max(dot(n, view), 0.0), 2.5);
    let top = smoothstep(0.3, 1.0, n.y);

    var col = in.color.rgb * (0.22 + 0.78 * ndl);
    col += in.color.rgb * fill_d * 0.16;
    col += in.color.rgb * rim * 0.85;
    col += in.color.rgb * top * 0.35;
    col += vec3<f32>(0.02, 0.03, 0.05);

    return vec4<f32>(col, in.color.a);
}
