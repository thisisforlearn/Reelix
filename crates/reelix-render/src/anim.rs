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

/// Linear interpolation. `t` is deliberately not clamped so callers can
/// extrapolate; ease functions clamp when they need to.
pub fn lerp(a: f32, b: f32, t: f32) -> f32 {
    a + (b - a) * t
}

pub fn ease_out_expo(x: f32) -> f32 {
    let t = clamp01(x);
    if t >= 1.0 {
        1.0
    } else {
        1.0 - (-10.0 * t).exp2()
    }
}

pub fn ease_in_out_quint(x: f32) -> f32 {
    let t = clamp01(x);
    if t < 0.5 {
        16.0 * t * t * t * t * t
    } else {
        1.0 - (-2.0 * t + 2.0).powi(5) / 2.0
    }
}

/// Damped spring settling at 1: starts at 0, overshoots once, then settles.
/// Deterministic (no state, no time) and clamped at the endpoints.
pub fn spring(x: f32) -> f32 {
    let t = clamp01(x);
    if t >= 1.0 {
        return 1.0;
    }
    // Underdamped step response of a unit spring: zeta < 1 gives the overshoot.
    const ZETA: f32 = 0.45;
    const OMEGA: f32 = 9.0;
    let root = (1.0 - ZETA * ZETA).sqrt();
    let omega_d = OMEGA * root;
    let decay = (-ZETA * OMEGA * t).exp();
    1.0 - decay * ((omega_d * t).cos() + (ZETA / root) * (omega_d * t).sin())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn new_easings_hit_their_endpoints() {
        let easings: [fn(f32) -> f32; 3] = [ease_out_expo, ease_in_out_quint, spring];
        for f in easings {
            assert!((f(0.0) - 0.0).abs() < 1e-6, "f(0) should be 0");
            assert!((f(1.0) - 1.0).abs() < 1e-6, "f(1) should be 1");
        }
    }

    #[test]
    fn spring_overshoots_then_settles() {
        let peak = (0..100)
            .map(|i| spring(i as f32 / 100.0))
            .fold(0.0_f32, f32::max);
        assert!(peak > 1.0, "spring should overshoot, peak was {peak}");
        assert_eq!(spring(2.0), 1.0, "clamped past the end");
    }

    #[test]
    fn lerp_hits_both_ends_and_midpoint() {
        assert_eq!(lerp(2.0, 5.0, 0.0), 2.0);
        assert_eq!(lerp(2.0, 5.0, 1.0), 5.0);
        assert_eq!(lerp(2.0, 5.0, 0.5), 3.5);
    }
}
