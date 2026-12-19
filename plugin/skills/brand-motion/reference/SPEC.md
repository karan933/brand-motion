# brand-motion spec format

A spec is a JSON object.

```json
{
  "fps": 30,
  "width": 1080, "height": 1920,
  "accent": "lime",
  "accent_on_light": null,
  "font": null,
  "grain": 0.035,
  "vignette": 0.12,
  "audio": {"sfx": true, "music": "auto", "voice": "vo.wav", "voice_at": 0.3, "music_db": -14},
  "scenes": [ { "dur": 3.4, "transition": "wipe", "bg": {}, "cam": [], "layers": [] } ]
}
```

| Key | Meaning |
|---|---|
| `fps` | frames per second |
| `width`, `height` | omit both for 1080×1920 |
| `accent` | the one neon accent: any colour name or hex |
| `accent_on_light` | `null` deepens the accent automatically on light scenes; `"same"` keeps it as is; or give a colour |
| `font` | `null` uses the bundled Archivo, condensed; or a path to another font |
| `grain`, `vignette` | film grain and edge darkening |
| `title_extrude` | default 3D depth (px) for every `title` (0 = flat); the showcase uses 8 |
| `sway` | slow camera drift in design px (10); with layer `z` depths this gives parallax |
| `bloom` | glow around bright accent colours (0.45; about a third of that on light scenes; 0 = off) |
| `depth_persp`, `dof` | perspective strength for layer depth (1500) and blur per unit of depth (0.012) |
| `audio` | see "Audio" below |

Colours can be any hex or a name:

| Group | Names |
|---|---|
| Neutrals | `bm_dark`, `bm_dark2`, `bm_dark3`, `bm_paper`, `bm_paper2`, `bm_ink`, `bm_grey`, `bm_white` |
| Accents | `lime`, `acid`, `volt`, `cyan`, `coral`, `violet`, `amber2`, `magenta` |

## Scene

| Key | Meaning |
|---|---|
| `dur` | seconds |
| `transition` | into this scene: a name or `{"type": …, "dur": …, other options}` |
| `bg` | `{"kind": "dark"}` or `{"kind": "light"}`, with the options below |
| `cam` | `[[t, x, y, zoom(, ease)], …]` or `{"x": kf, "y": kf, "zoom": kf, "punch": [[t, amount]], "push": 0.035}` |

Easing names: `io`, `out`, `in`, `back`, `linear`, `smooth`.

The scene slowly pushes in by `push` (default 3.5 %) on top of any `cam` zoom. Set `"push": 0` to switch it off.

**Background options:**

| Key | Meaning |
|---|---|
| `color`, `edge` | centre and edge colours |
| `cx`, `cy` | centre of the gradient, as a fraction of the frame |
| `beam` | the diagonal light shaft (true/false), with `beam_at` and `beam_strength` |
| `glow` | `[{"x", "y", "r", "color", "strength"}]` |
| `dots` | spacing in px for a dot grid, with `dot_alpha` and `dot_region` `[x0, y0, x1, y1]` |

## Layers

Every layer accepts the following:

| Key | Meaning |
|---|---|
| `x`, `y` | design px; numbers or keyframes `[[t, v], …]` |
| `at` | seconds into the scene |
| `anim` | entrance |
| `adur` | entrance duration |
| `out`, `out_anim` | exit time and exit animation: `fade`, `blur`, `shrink`, `zoom_out`, `slide_*` |
| `scale`, `opacity`, `rot` | numbers or keyframes |
| `z` | depth in design px: negative = nearer the camera (bigger, drifts more), positive = further (smaller, softer); numbers or keyframes |
| `float` | gentle bob |
| `sfx` | `false` mutes this layer's automatic sounds |

Generic entrances: `blur`, `rise`, `pop`, `fade`, `zoom`, `drop`, `slide_left/right/up/down`, `scale_x`, `none`.

### `title`

Big condensed headline. Example text: `"Play the\n[long]\ngame."`.

| Key | Default |
|---|---|
| `size` | 150 |
| `wght` | 820 (100–900) |
| `wdth` | 64 (62 = most condensed, 100 = normal) |
| `case` | `"upper"`, or `null` for mixed case |
| `lh` | 0.9 |
| `track` | 0 |
| `color` | white on dark, ink on light |
| `accent` | the spec accent |

- `[word]` is drawn in the accent; `[word|#ff5a4e]` in another colour.
- `accent_style`: `"color"` (default) or `"box"` (accent block behind dark text; set the text colour with `box_text`).
- `anim`: `mask` (default; each line rises out of its own mask), `flip` (each line swings up in 3D from lying flat), `slam`, `slide`, `type`, `lines`, `none`.
- `extrude`: 3D depth in px (overrides `title_extrude`); `side_color` sets the side colour (default: a darker face, grey for black text).
- `stagger` is the delay between lines (0.09). `from: "bottom"` reveals bottom-up.
- `align`: `left`, `center` or `right`; `x` is then the left edge, centre or right edge.
- `underline: true` draws a short accent bar under the block.

### `copy` and `kicker`

The same as `title`, with body defaults:
- `copy`: size 34, wght 480, wdth 100, mixed case, line spacing 1.32, anim `lines`.
- `kicker`: size 26, uppercase, tracked.

Use a right-aligned `copy` in the top-right corner for taglines.

### `logo`

Brand mark plus name.

| Key | Default / options |
|---|---|
| `text` | the name |
| `size` | 30 |
| `color` | `bm_white` |
| `accent` | the spec accent |
| `mark` | `loop` (default), `dot`, `square`, `none` |
| `image` | a PNG logo, used instead of the mark; scale it with `image_scale` |
| `track` | 2.5 |
| `weight` | 800 |
| `width` | 100 |
| `align` | `left` |

Logos make no sound unless `sfx: true`.

### `button`

| Key | Default / options |
|---|---|
| `style` | `arrow` (accent circle), `outline`, `pill` |
| `text` | pill label |
| `size` | 84 (the height) |
| `color` | accent |
| `text_color` | `bm_ink` |
| `pulse` | `true` adds a ring that pulses every 1.6 s |
| `align` | `left`, `center`, `right` |

### `object`

A real 3D mesh, rendered in software with key, fill and rim lights, gloss and reflections. It can turn, tilt and spin. Chess pieces and the trophy are anchored at their base (where they stand); the plinth at the centre of its top face; everything else at its centre.

| `object` | What it is |
|---|---|
| `king`, `pawn`, `rook`, `trophy` | turned solids; the king has a 3D cross |
| `megaphone` | accent horn (open mouth, dark inside), dark handle and cap; `aim` sets the in-picture direction (-125 = mouth up-right) |
| `puzzle` | an accent piece flies in, tilts and snaps into a dark piece at `snap` (scene seconds); `dark` sets that piece's colour |
| `tile` | a thick beveled rounded square with a glyph on its face: `icon`, `icon_color` |
| `bolt` | a thick lightning bolt (white by default) |
| `plinth` | a rough stone block with a textured face: `size` is its width, `height` its height |
| `letter` | a giant character (2.5D): `text`, `width` (wdth), `depth` (extrusion px), `side_color` |

Glyphs for `icon`: `heart`, `bars`, `send`, `bell`, `chat`, `eye`, `target`, `rocket`, plus the saas-motion icons: `star`, `play`, `check`, `search`, `lock`, `globe`, `bolt`, `share`, `doc`, `pin`, `download`, `link`.

| Key | Meaning |
|---|---|
| `size` | height in design px (width for tiles and the plinth) |
| `color` | defaults to the accent (tiles: dark grey; bolt: white; plinth: stone) |
| `gloss` | 0–1 |
| `yaw` | turn about the vertical axis, degrees (number or keyframes) |
| `pitch` | tip the top toward the camera, degrees (positive = seen from above) |
| `roll` | spin in the picture plane, degrees (`angle` is an alias) |
| `spin` | continuous turn, degrees per second |
| `turn` | entrance turn: starts this many degrees off and eases to rest over `turn_dur` (1.0 s) |
| `wobble` | gentle sway, degrees (off by default; icons stay still after their entrance) |
| `persp` | camera distance factor (3.2; lower = stronger perspective) |
| `shadow` | contact shadow under standing pieces and the puzzle; set its strength with `shadow_alpha` |
| `reflect` | mirror reflection under standing pieces (0.2 on dark scenes, 0 on light) |

### `device`

A 3D laptop or phone with a live screen, anchored at its centre.

| Key | Meaning |
|---|---|
| `device` | `laptop` (the lid opens on its hinge) or `phone` |
| `w` | width, design px |
| `screen` | `dashboard`, `hero` or `phone` |
| `screen_text` | hero lines: a list of strings |
| `screen_label` | the label above the number |
| `count` | counts up to this number; or `number` for fixed text |
| `prefix`, `suffix`, `decimals` | formatting for the number |
| `delta` | the change badge (e.g. "+24.8%") |
| `values` | the chart series |
| `accent` | screen accent colour |
| `open_delay`, `open_dur` | lid timing (laptop only) |
| `chart_delay`, `chart_dur` | chart and count timing |
| `yaw`, `pitch`, `roll`, `spin`, `turn`, `wobble`, `persp` | as for `object` (laptop default yaw -24, pitch 20; phone yaw 20, pitch 6, roll -5; no wobble unless set) |
| `frame` | body colour |

### `chart`

Top-left anchor.

| Key | Meaning |
|---|---|
| `style` | `area` (default) or `bars` |
| `w`, `h` | size |
| `values` | the series |
| `color` | line / accent bar colour |
| `bar_color` | the other bars |
| `all_accent` | every bar in the accent |
| `line`, `fill` | area-chart line width and fill opacity |
| `grid`, `grid_color`, `grid_alpha` | background grid lines |
| `delay`, `dur` | when and how fast it draws on |

### `stat`

A big number that counts up.

| Key | Meaning |
|---|---|
| `value` | target number |
| `prefix`, `suffix`, `decimals` | formatting |
| `size` | 220 |
| `color` | accent |
| `width` | wdth (64) |
| `align` | `left`, `center`, `right` |
| `delay`, `dur` | count timing |

### `panel`

A rounded card or overlay, centred on `x`, `y`.

| Key | Default |
|---|---|
| `w`, `h` | size |
| `radius` | 36 |
| `color` | `bm_white` |
| `opacity` | 1 |
| `border` | none (give a colour) |
| `shadow` | false; set its strength with `shadow_alpha` |

### `ribbon`

A swoosh through `points` (design px) that draws itself on.

| Key | Meaning |
|---|---|
| `style` | `glow` (neon ribbon, default) or `brush` (rough paint stroke; set `opacity`, `rough`) |
| `width` | 60 |
| `dur` | draw-on time |
| `travel` | seconds after which the tail follows, so the ribbon flies through |
| `taper` | end taper |
| `glow` | glow strength |
| `highlight` | highlight strength |
| `color` | stroke colour |

### `ring`

A glowing arc around centre `x`, `y`.

| Key | Meaning |
|---|---|
| `r` | radius |
| `width` | line width |
| `start` | start angle, degrees |
| `sweep` | arc length, degrees |
| `spin` | degrees per second |
| `dur` | sweep-on time |
| `glow` | glow strength |
| `color` | arc colour |

### `sparkles`

`points: [[x, y, size], …]`: four-point stars that twinkle, in `color`.

### `grid`

The finale: other scenes' posters as a wall.

```json
{"type": "grid", "gap": 12, "radius": 10, "cols": 3,
 "tiles": [[0, 3.3], [1, 3.3], [2, 3.3], [3, 3.3], [8, 3.566], [5, 3.3], [6, 3.3], [7, 3.3], [4, 3.3]]}
```

- Each tile is `[scene index, time in that scene]`, in reading order.
- A 3×3 grid of 9:16 tiles exactly fills a 9:16 frame.
- To pull back from the previous poster seamlessly:
  1. Put that scene in the centre slot, at its last frame (`dur - 1/fps`).
  2. Cut into the grid scene with `"transition": "cut"`.
  3. Start its camera at `zoom = 1080 / tile width` (3.068 for gap 12), then ease to 1.0. Use `"push": 0`.
- `stagger` (seconds per step from the `first` tile) makes the tiles pop in one by one.

During a `cube` or `turn` transition the incoming scene is shown from its first frame, so give its background pieces (plinth, giant letter, panels, logo) `"at": 0, "anim": "none"`, or the arriving face looks empty.

### Inherited layers

From saas-motion: `headline`, `searchbar`, `cursor`, `key`, `chip`, `note`, `card`, `image` (photos and cut-outs: `src`, `w`, `h`, `radius`), `video`, `toast`, `bubble`, `window`, `checklist`, `number`.

From paper-motion: `text`, `label`, `stamp`, `arrow`, `scrap` and more.

## Transitions

| Name | Options | What it does |
|---|---|---|
| `cube` | `dir` (`left`/`right`), `persp`, `pull` | the two scenes are faces of a cube that turns in 3D |
| `turn` | `persp`, `pull` | a card turn: the frame swings away on its vertical axis and the next one swings in |
| `wipe` | `angle`, `color` | an accent band sweeps across |
| `stripes` | `n`, `dir`, `color` | stripes rise, then fall away |
| `iris` | `x`, `y`, `color` | an accent disc from a point, then the next scene opens inside it |
| `split` | `dir` `"h"` or `"v"` | the frame splits and flies apart |
| `blur_zoom` | `x`, `y`, `zoom` | |
| `zoom_out` | | |
| `slide` | `dir` | with motion blur |
| `blur` | | |
| `cover` | | |
| `cut` | | |

The paper-motion set also works: `zoom_through`, `whip`, `push`, `flash`, `flip`, `spin`, `dip`.

## Audio

Sound effects are automatic:
- swishes on title reveals
- thuds on slams
- pops on objects and tiles
- a click on buttons and the laptop lid
- a click and thud when the puzzle snaps
- ticks while numbers count
- whooshes on ribbons, transitions and the grid

`"music": "auto"` synthesises a minor-key bed at 112 bpm. You can also pass a dict of `bpm`, `root`, `progression` and `bass`, or an audio file path. With `voice`, the music ducks under it.
