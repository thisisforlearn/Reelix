# Visual system

The look is rule-based on purpose. "Super good" is mostly consistency, hierarchy and
timing - not more effects.

## Canvas and safe area

- 1080 x 1920 (9:16), 30 fps default (60 supported).
- Side margin 96 px, top safe area 160 px, bottom safe area 340 px.
- YouTube Shorts overlays UI on the right rail and the bottom ~300 px: captions and any
  legal text stay above y = 1580.

## Grid and spacing

- 8 px base unit; spacing steps 8 / 16 / 24 / 32 / 48 / 64.
- 12-column mental grid; panels are full width (888 px) or half width (432 px).
- One idea per scene. If a scene needs two ideas, it is two scenes.

## Type scale

| Role | Font | Size |
|---|---|---|
| Hook headline | Display (black) | 108 |
| Big number | Display | 84 / 78 |
| Section title | Bold | 46 |
| Card title | Bold | 46 |
| Body | Regular | 40 / 36 |
| Caption | Bold | 62 |
| Kicker / label | Mono | 30 / 27 |
| Legal | Mono | 24 |

Two families max per frame: a display/bold sans and a mono for labels. Fonts are loaded
from `assets/fonts` when present (`display.ttf`, `bold.ttf`, `regular.ttf`, `mono.ttf`),
otherwise the system Segoe UI / Consolas family is used.

## Palette

```
background   #030817 -> #061a2b   vertical navy gradient + soft glow
ink          #EDF5FF              primary text
muted        #8B9EB8              secondary text
cyan         #33D9F2              primary accent (data, captions, bars)
amber        #FFB840              secondary accent (warnings, out-of-sample)
green        #4DEB8C              good numbers
red          #FF6166              bad numbers / drawdown
violet       #9E7AFF              atmosphere only
```

One accent leads a scene. Gradients are allowed only in the background and glow layers -
never on text.

## Motion

- Entrances: `ease_out_cubic`, 0.35-0.55 s, 30-50 px rise + fade.
- Stagger: 0.08-0.14 s between sibling elements.
- Pops (bars, badges): `ease_out_back`.
- Camera: continuous slow orbit, ~0.5 rad over a scene; never snaps.
- Exit: 0.30 s fade.
- Nothing bounces twice. Nothing spins without purpose.

## Scene recipes

| Scene | Composition |
|---|---|
| `hook` | Kicker (mono, cyan) above a 2-3 line headline, thin accent rule, one soft glow |
| `bars3d` | Section title, 3D bars on a camera orbit, projected value labels, staggered grow |
| `chart` | Glass panel, animated equity line (neon), area fill, dashed baseline, delta badge |
| `stats` | 2x2 stat cards with a tone edge, big value, mono label |
| `cards` | Stacked panels with an accent edge, title + body, staggered slide |
| `globe` | Dotted sphere, rotating, glowing city/country markers with labels |
| `quote` | Oversized quotation mark, large calm text, source in mono |
| `outro` | Logo mark, payoff line, disclaimer, accent rule |
| `captions` | Word-by-word karaoke, active word in cyan with a pill, max 2 lines |

## Sound and sync

- The music bed is procedural at 88 BPM; every beat time is written into the storyboard
  (`beats`), so audio and visuals share one clock.
- The renderer pulses its glows with the most recent beat (about 150 ms decay): the frame
  breathes with the track instead of animating on an unrelated timer.
- Sound effects are generated in numpy (no assets): a low impact on the first frame, a
  whoosh at every scene start, a soft tick every fourth beat. They sit under the voice.
- Captions are word-level aligned to the actual synthesized voice, so caption, narration
  and scene timing all derive from the same audio.
- Scene entries use `fade` or `slide_up` (64 px rise over 0.42 s). There are no hard cuts.

## Anti-slop rules

1. No default font stacks in the final look; typography is chosen, not inherited.
2. No stock "AI" imagery as a substitute for data.
3. Numbers on screen come from the backtest JSON, never from the model.
4. One accent per scene; the palette is a system, not a rainbow.
5. Every element sits on the grid; no accidental 7 px gaps.
6. Motion is eased and staggered; nothing appears instantly except a hard cut.
7. Captions are always legible over the busiest frame (shadow + pill).
8. If an effect does not add information or hierarchy, it is removed.

## Style packs

`reelix.toml` carries a `style` name (`finance`, `tech`, `cinematic`, `documentary`).
v1 renders one unified look; the style packs are a preset layer for palette, pacing and
scene selection, documented here as they are implemented - not claimed before they exist.
