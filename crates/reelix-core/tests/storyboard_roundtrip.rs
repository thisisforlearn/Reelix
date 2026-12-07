//! The storyboard JSON is the contract with the Python brain: every scene
//! variant must round-trip through serde.

use reelix_core::{Project, ProjectKind, StageState, Storyboard};

const FIXTURE: &str = r#"{
  "width": 1080,
  "height": 1920,
  "fps": 30,
  "duration": 24.0,
  "style": "finance",
  "title": "demo",
  "audio": "assets/mix.wav",
  "scenes": [
    {"kind":"hook","start":0.0,"end":3.0,"transition_in":"fade","kicker":"SPY.US","title":"This one rule."},
    {"kind":"chart","start":3.0,"end":9.0,"transition_in":"fade","title":"Equity","series":[1.0,1.1,1.05],"baseline":1.0},
    {"kind":"stats","start":9.0,"end":14.0,"transition_in":"fade","title":"Numbers","items":[{"label":"Sharpe","value":"1.4","tone":"good"}]},
    {"kind":"bars3d","start":14.0,"end":19.0,"transition_in":"fade","title":"Return","values":[24.6,11.2],"labels":["A","B"],"unit":"%"},
    {"kind":"cards","start":19.0,"end":21.0,"transition_in":"fade","title":"Cards","cards":[{"title":"In","body":"8%","accent":"cyan"}]},
    {"kind":"globe","start":21.0,"end":22.0,"transition_in":"fade","title":"World","points":[{"lat":28.6,"lon":77.2,"label":"India","weight":1.0}]},
    {"kind":"quote","start":22.0,"end":23.0,"transition_in":"fade","text":"Past performance is not predictive.","source":"Reelix"},
    {"kind":"outro","start":23.0,"end":24.0,"transition_in":"fade","title":"Follow for honest backtests.","subtitle":"Not financial advice."}
  ],
  "captions": [
    {"start":0.3,"end":2.8,"text":"This one rule","words":[{"text":"This","start":0.3,"end":0.8},{"text":"one","start":0.8,"end":1.2},{"text":"rule","start":1.2,"end":2.8}]}
  ],
  "beats": [0.0, 0.68, 1.36]
}"#;

#[test]
fn storyboard_fixture_roundtrips() {
    let sb: Storyboard = serde_json::from_str(FIXTURE).expect("fixture must deserialize");
    assert_eq!(sb.scenes.len(), 8);
    assert_eq!(sb.fps, 30);
    assert_eq!(sb.captions.len(), 1);
    assert_eq!(sb.beats.len(), 3);
    let encoded = serde_json::to_string(&sb).expect("must serialize");
    let again: Storyboard = serde_json::from_str(&encoded).expect("must re-deserialize");
    assert_eq!(again.scenes.len(), 8);
    assert_eq!(again.duration, sb.duration);
}

#[test]
fn beats_default_when_absent() {
    // older storyboards have no "beats" field: it must default, not fail
    let sb: Storyboard = serde_json::from_str(r#"{"width":1080,"height":1920,"duration":1.0}"#)
        .expect("minimal storyboard must deserialize");
    assert!(sb.beats.is_empty());
    assert!(sb.scenes.is_empty());
}

#[test]
fn project_stage_state_roundtrips() {
    let mut project = Project::new("demo", ProjectKind::Finance, "SPY test");
    project.set_stage("script", StageState::Done);
    assert!(project.stage_done("script"));
    assert!(!project.stage_done("render"));
    let json = serde_json::to_string(&project).unwrap();
    let back: Project = serde_json::from_str(&json).unwrap();
    assert_eq!(back.kind, ProjectKind::Finance);
}
