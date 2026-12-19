# Brand Motion: agency-poster reels for Claude Code

Brand Motion lets Claude make **bold creative-studio campaign videos** in code, in the look of modern agency posters:
- near-black and off-white posters that alternate
- huge condensed uppercase headlines rising out of their line masks, with one word in neon lime
- a small brand mark, short copy and round arrow buttons
- a hero object on every poster, rendered as a real 3D mesh that turns, tilts and catches the light: a chess king, a megaphone, puzzle pieces that snap together, a laptop whose lid opens onto a live dashboard, a phone with a counting chart
- depth everywhere: layers at different depths with camera parallax and soft focus, extruded 3D headlines that flip up, and cube and card-turn transitions
- glowing ribbons and rings that draw themselves on, accent wipes, iris and split transitions
- a finale where the camera pulls back from the last poster to reveal the whole campaign as a 3×3 poster wall

It renders straight to MP4 with sound effects and a music bed.

https://github.com/karan933/brand-motion/raw/main/demo/showcase.mp4

> `demo/showcase.mp4` is a 36.8 s, 1080×1920 reel for a made-up studio ("VOLTA"), rendered from [`examples/showcase.json`](plugin/skills/brand-motion/examples/showcase.json).

## What's inside

| | |
|---|---|
| **Type** | condensed extra-bold titles (bundled Archivo, OFL) with `[accent]` words or an accent box; mask-rise, slam, slide and type reveals; body copy, kickers, a brand mark (or your PNG logo), arrow / outline / pill buttons |
| **3D objects** | real meshes from a built-in numpy rasteriser (no GPU or Blender): chess king, pawn and rook, trophy, megaphone, snapping puzzle pieces, thick beveled icon tiles (heart, bars, send, bell, chat…), lightning bolts, a stone plinth, plus a giant extruded letter; each can turn in, spin, wobble and tilt, with key, fill and rim lights, gloss, reflections and contact shadows |
| **Devices** | a 3D laptop whose lid swings open on its hinge onto a hero page or dashboard; a 3D phone with a counting number and chart |
| **Depth** | layer `z` depths with camera sway and parallax, depth-of-field softening, extruded 3D titles and flip-up line reveals |
| **Graphics** | glowing ribbons and brush strokes that draw on, glowing rings, area and bar charts, count-up stats, sparkles, panels, dot grids, light shafts and accent glows |
| **Camera** | keyframed settle-ins, push-ins and punches, with everything redrawn sharp |
| **Transitions** | 3D cube and card turn, accent wipe, stripes, iris, split, blur-zoom, zoom-out, slide, plus the paper-motion set |
| **Finale** | a 3×3 wall of the film's own posters, which the camera pulls back to reveal |
| **Sound** | automatic swishes, thuds, pops, clicks, ticks and whooshes, plus a synthesised minor-key music bed |

## Install in Claude Code

```
/plugin marketplace add karan933/brand-motion
/plugin install brand-motion@brand-motion
```
Then ask Claude, for example: *"Use brand-motion to make a 30 second reel for my agency with six posters (web design, ads, SEO, branding, social, contact) and end on the poster grid"*.

## Requirements

- Python 3.9+ with `pip install -r plugin/skills/brand-motion/engine/requirements.txt` (Pillow, numpy, imageio-ffmpeg)

Run `python plugin/skills/brand-motion/engine/brandmotion.py --doctor` to check your setup.

## Use it without Claude

```bash
cd plugin/skills/brand-motion
python engine/brandmotion.py examples/showcase.json --stills 2.8,6.2 --scale 0.4   # quick stills
python engine/brandmotion.py examples/showcase.json -o out.mp4                       # full render
```
The spec format is documented in [`reference/SPEC.md`](plugin/skills/brand-motion/reference/SPEC.md).

## Credits

- Archivo by Omnibus-Type, SIL Open Font License 1.1 (`engine/fonts/OFL-Archivo.txt`).
- Built on [saas-motion](https://github.com/karan933/saas-motion) and [paper-motion](https://github.com/karan933/paper-motion).
