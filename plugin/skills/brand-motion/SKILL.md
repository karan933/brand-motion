---
name: brand-motion
description: Make bold "agency poster" motion graphics in code, in the look of modern creative-studio campaigns. Near-black and off-white poster scenes alternate. Huge condensed uppercase headlines rise out of line masks, with one word in a neon accent (lime by default) or on an accent box. Each poster has a brand mark top-left, short copy, round arrow and "Let's talk" pill buttons, and one hero object drawn as a shaded 3D-look solid (chess king, pawns and rooks, a megaphone, puzzle pieces that snap together, a laptop whose lid opens onto a live dashboard, a phone with a counting chart, beveled icon tiles, lightning bolts, a stone plinth, a giant letter, a trophy). Glowing ribbons, brush strokes and rings draw themselves on; bar and area charts, count-up stats and sparkles animate; and the camera pushes and punches in. Transitions are an accent wipe, stripes, iris, split, blur-zoom and slide. A finale pulls back from the last poster to reveal every poster as a 3×3 grid. Use when the user asks for an agency or studio promo, brand campaign reel, marketing-services ad, social-media poster animation, "dark and neon / lime poster" style, Instagram carousel brought to motion, or names this skill. Not for trimming or converting existing video files.
---

# Brand Motion

A JSON scene spec goes in and an MP4 comes out. Objects and devices are real 3D meshes rendered in software (no GPU or Blender needed). The default is 9:16 at 1080×1920; set `width`/`height` for 4:5 or 16:9.

The engine is `engine/brandmotion.py`. It builds on the bundled saas-motion (`engine/saasmotion.py`) and paper-motion (`engine/motion.py`) engines, so their layers and transitions also work here: `headline`, `searchbar`, `cursor`, `toast`, `image`, `zoom_through`, `whip` and the rest.

In the commands below, `$SKILL` is this skill's base directory. Use `python`, or `py` on Windows.

## 0. Setup (once per machine)

```
python "$SKILL/engine/brandmotion.py" --doctor
```
If anything is missing, run `pip install -r "$SKILL/engine/requirements.txt"` (Pillow, numpy, imageio-ffmpeg). The display face is Archivo, a variable font bundled in `engine/fonts/` under the SIL Open Font License; it is used condensed and extra-bold. Set `"font": "path/to/font.ttf"` in the spec to use another font.

## 1. Direct before you build

Ask at most one round of questions:
- the brand name and logo (a PNG works: `"image"` on the `logo` layer)
- the accent colour
- the services or messages, one per poster
- the length and aspect ratio
- the call to action and contact line

Never put a real company's name, logo or product on screen unless the user owns it or asks for it. Every number on screen (stats, dashboard figures) must come from the user or be clearly illustrative.

Write a beat list: one poster per message, 3–3.6 s each, with the transition into it. For a finale, add a grid scene (about 6 s) that reveals all the posters. Show the list to the user when the video runs longer than about 30 s.

## 2. Style rules (from the reference posters)

- **Alternate dark and light.** Dark scenes use `bg: {"kind": "dark"}`: charcoal with a soft light shaft, grain, an optional accent `glow` and a `dots` grid. Light scenes use `{"kind": "light"}`: off-white paper. On light scenes the accent text is deepened automatically so it stays readable.
- **One poster, one message.**
  - A `title` of 2–3 short lines, uppercase and condensed, with exactly one `[accent]` word.
  - A `copy` block of 2–3 short lines.
  - The `logo` top-left at (70, 92).
  - Optionally a small `copy` aligned right in the top-right corner.
  - A `button` low down: an arrow circle on most posters, a `pill` ("Let's talk") on the last one.
- **One hero object per poster**, in the bottom half, partly off-frame or on a `plinth`. Supporting objects (pawns, tiles, bolts) are smaller and darker. Keep the accent on the hero.
- **Layout grid** (design px, 1080 wide):
  - left margin 70
  - title at y≈230, at 130–160 px
  - copy at title bottom + 60
  - buttons at y≈1790
  - nothing important within 60 px of an edge (camera moves crop the edges)
- **Make it 3D.** The objects and devices are real 3D meshes (`engine/r3d.py`, a numpy rasteriser):
  - give heroes a `turn` entrance (e.g. -180) or a slow `spin`, and tilt them with `yaw`/`pitch`
  - keep icons (tiles, bolts) still once they land: a `turn` entrance only, no `wobble`, `float` or `spin`
  - put layers at depths with `z` (heroes -60 to -120, floating tiles and bolts -200 to -260, panels about -30); the camera `sway` then gives parallax and far layers soften
  - set `"title_extrude": 8` for 3D headlines, and use `flip` reveals on some titles
  - use `cube` and `turn` transitions between a few posters
- **Motion:**
  - Titles use `mask` (lines rise out of their own mask), `flip`, or `slam` for one giant word.
  - Objects and devices use `rise`; buttons use `pop`.
  - Scenes either settle from a slight zoom-in (`cam` 1.1 → 1.0) or push in slowly. The default push (3.5 %) adds to any `cam` zoom, so keep extra zoom ≤ 1.03 on scenes whose text sits near the edges.
- **Transitions:** vary them and never use the same one twice in a row. `cube` and `turn` give 3D moves; `wipe` (accent band) and `iris` suit reveals; `stripes` and `split` add energy; `blur_zoom`, `zoom_out` and `slide` work in between. Use `cut` into the grid finale.

## 3. Write the spec

Make a project folder with `spec.json` (plus `images/` and audio if used). Read `$SKILL/reference/SPEC.md` before writing the first spec. `$SKILL/examples/showcase.json` is a complete 36.8 s example with nine posters and a grid finale.

The minimal shape:

```json
{ "fps": 30, "accent": "lime", "audio": {"sfx": true, "music": "auto"},
  "scenes": [
    { "dur": 3.4, "bg": {"kind": "dark", "glow": [{"x": 770, "y": 1380, "r": 680, "strength": 0.16}]},
      "cam": [[0, 540, 960, 1.12], [1.6, 540, 960, 1.0, "smooth"]],
      "layers": [
        {"type": "logo", "text": "VOLTA", "x": 70, "y": 92},
        {"type": "title", "text": "Play the\n[long]\ngame.", "x": 70, "y": 230, "at": 0.15},
        {"type": "copy", "text": "Smart strategy.\nReal results.", "x": 70, "y": 690, "at": 0.6},
        {"type": "object", "object": "king", "size": 820, "x": 775, "y": 1700, "at": 0.25, "anim": "rise"},
        {"type": "button", "x": 70, "y": 1792, "at": 0.9} ] } ] }
```

`x`/`y` are design pixels and `at` is seconds into the scene. An `object` is anchored at its base (where it stands); a `device` at its centre; `title`/`copy` at the top-left of the block (or the top centre / top right with `align`).

## 4. Check, then render

1. Run `python "$SKILL/engine/brandmotion.py" spec.json --stills 2.8,6.2 --scale 0.4` to write PNG stills. Take one per poster, just before its transition. Check that titles and logos are not cropped by the camera, that objects don't cover text, and that the accent word reads.
2. Run `--sheet` for a contact sheet every 0.5 s.
3. For the final render, run `python "$SKILL/engine/brandmotion.py" spec.json -o final.mp4`. It takes about 10–20 s of render time per second of video at 1080×1920 with several turning 3D objects. Run it in the background.
4. Pull 2–3 frames from the **final MP4** with ffmpeg and look at them before you report.

Report the path, the length and the poster list, then offer one round of changes.
