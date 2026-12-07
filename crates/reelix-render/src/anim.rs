//! Motion: easings and small animation helpers. Everything is deterministic.

pub fn clamp01(x: f32) -> f32 {
    x.clamp(0.0, 1.0)
}

pub fn smoothstep(x: f32) -> f32 {
    let t = clamp01(x);
    t * t * (3.0 - 2.0 * t)
}

pub fn ease_out_cubic(x: f32) -> f32 {
    let t = clamp01(x);
    1.0 - (1.0 - t).powi(3)
}

pub fn ease_in_out_cubic(x: f32) -> f32 {
    let t = clamp01(x);
    if t < 0.5 {
        4.0 * t * t * t
    } else {
        1.0 - (-2.0 * t + 2.0).powi(3) / 2.0
    }
}

pub fn ease_out_back(x: f32) -> f32 {
    let t = clamp01(x);
    let c1 = 1.70158;
    let c3 = c1 + 1.0;
    1.0 + c3 * (t - 1.0).powi(3) + c1 * (t - 1.0).powi(2)
}

/// Fade in over `in_d`, hold, fade out over `out_d`.
pub fn envelope(t: f32, start: f32, end: f32, in_d: f32, out_d: f32) -> f32 {
    let a = ((t - start) / in_d.max(0.001)).clamp(0.0, 1.0);
    let b = ((end - t) / out_d.max(0.001)).clamp(0.0, 1.0);
    a.min(b)
}

/// A staggered reveal: element i appears after i * stagger.
pub fn stagger(t: f32, i: usize, stagger: f32, dur: f32) -> f32 {
    ease_out_cubic(((t - i as f32 * stagger) / dur.max(0.001)).clamp(0.0, 1.0))
}

/// Small deterministic pseudo-random in [0,1) from an integer seed.
pub fn hash(seed: u32) -> f32 {
    let mut x = seed.wrapping_mul(747_796_405).wrapping_add(2_891_336_453);
    x ^= x >> 16;
    x = x.wrapping_mul(2_246_822_519);
    x ^= x >> 13;
    x = x.wrapping_mul(3_266_489_917);
    x ^= x >> 16;
    (x & 0xffffff) as f32 / 0x1000000 as f32
}
