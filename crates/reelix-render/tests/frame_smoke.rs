//! GPU smoke test for the renderer.
//!
//! Skips itself on machines without a Vulkan adapter, so `cargo test` stays
//! green elsewhere. On the target laptop it proves three things: a frame comes
//! out at the right size, visible ink is actually drawn, and rendering is
//! deterministic (same storyboard + time => identical bytes).

use reelix_render::Renderer;

const FIXTURE: &str = r#"{
  "width": 1080,
  "height": 1920,
  "fps": 30,
  "duration": 4.0,
  "style": "finance",
  "title": "smoke",
  "scenes": [
    {"kind":"hook","start":0.0,"end":4.0,"transition_in":"fade","kicker":"SPY.US","title":"Test frame"}
  ],
  "captions": [
    {"start":0.0,"end":4.0,"text":"This is a test","words":[{"text":"This","start":0.0,"end":0.5},{"text":"is","start":0.5,"end":0.8},{"text":"a","start":0.8,"end":1.0},{"text":"test","start":1.0,"end":2.0}]}
  ],
  "beats": [0.0, 0.68, 1.36, 2.04]
}"#;

fn renderer() -> Option<Renderer> {
    // Only skip when there is genuinely no Vulkan adapter: a broken shader, a
    // bad font or an atlas failure must fail the test, not silently skip it.
    if reelix_render::probe_gpu().is_err() {
        eprintln!("no Vulkan adapter - skipping GPU test");
        return None;
    }
    let fonts = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../assets/fonts");
    Some(
        Renderer::new(1080, 1920, &fonts)
            .expect("renderer must initialize when a Vulkan adapter exists"),
    )
}

#[test]
fn renders_visible_deterministic_frames() {
    let Some(mut renderer) = renderer() else {
        return;
    };
    let sb: reelix_core::Storyboard = serde_json::from_str(FIXTURE).unwrap();

    let mut first = Vec::new();
    renderer.render_frame(&sb, 0.5, &mut first).unwrap();
    assert_eq!(first.len(), 1080 * 1920 * 4, "RGBA frame size");

    let (pixels, _) = first.as_chunks::<4>();
    let bright = pixels
        .iter()
        .filter(|p| p[0] > 200 && p[1] > 200 && p[2] > 200)
        .count();
    assert!(
        bright > 500,
        "expected visible text, found {bright} bright pixels"
    );

    let mut second = Vec::new();
    renderer.render_frame(&sb, 0.5, &mut second).unwrap();
    assert_eq!(first, second, "rendering must be deterministic");
}
