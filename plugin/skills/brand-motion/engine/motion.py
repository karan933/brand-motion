#!/usr/bin/env python3
"""
paper-motion: a paper-collage motion-graphics engine.

Renders a JSON scene spec into an MP4: torn-paper labels, highlighter tape,
slam-in type, zoom-through / tear / punch-hole / whip / shatter transitions,
marker strokes, stamps, count-ups, charts, flying paper scraps, camera push and
shake, film grain, and synthesized sound effects.

    python motion.py spec.json -o out.mp4            # full render
    python motion.py spec.json --preview -o p.mp4    # half resolution, fast
    python motion.py spec.json --stills 1.2,4.5      # PNG stills to check
    python motion.py spec.json --sheet               # contact sheet (every 0.5 s)
    python motion.py --doctor                        # check fonts / ffmpeg

Requires: Python 3.9+, Pillow, numpy, and ffmpeg (on PATH, $FFMPEG, or the
imageio-ffmpeg package). See ../reference/SPEC.md for the full spec format.
"""
import argparse
import json
import math
import os
import random
import shutil
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

RS = Image.Resampling
ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))

# ----------------------------------------------------------------- palette ---
PALETTE = {
    "ink": "#141414", "black": "#0d0d0d", "white": "#ffffff",
    "paper": "#eeebe4", "newsprint": "#e6e2d8", "cream": "#f1e6cc",
    "kraft": "#c9a877", "ledger": "#e3cfa3", "charcoal": "#1d1d1f",
    "lime": "#d9f03a", "yellow": "#f3c623", "red": "#d3261d",
    "orange": "#f07c1b", "blue": "#2f5fd0", "green": "#2f9e44",
    "grey": "#8a8780", "teal": "#1f9e95", "pink": "#ff5fa2",
}
THEMES = {
    # ref 2: off-white paper, neon lime tape, black condensed type
    "lime": {"bg": "paper", "ink": "ink", "tape": "lime", "accent": "lime",
             "mark": "ink", "label": "white"},
    # ref 1: vintage kraft / ledger collage, cream torn labels, red marker
    "kraft": {"bg": "ledger", "ink": "ink", "tape": "cream", "accent": "red",
              "mark": "red", "label": "cream"},
    "dark": {"bg": "charcoal", "ink": "white", "tape": "lime", "accent": "lime",
             "mark": "lime", "label": "white"},
}


def rgba(c, default="ink", alpha=255):
    if c is None:
        c = default
    if isinstance(c, (list, tuple)):
        return tuple(c) + ((alpha,) if len(c) == 3 else ())
    c = THEME.get(c, c) if c in ("ink", "tape", "accent", "mark", "label") else c
    c = PALETTE.get(c, c)
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    a = int(c[6:8], 16) if len(c) == 8 else alpha
    return (r, g, b, a)


# ------------------------------------------------------------------ easing ---
def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x


def lerp(a, b, t):
    return a + (b - a) * t


def e_out(t):
    t = clamp(t); return 1 - (1 - t) ** 3


def e_in(t):
    t = clamp(t); return t ** 3


def e_io(t):
    t = clamp(t)
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def e_back(t, s=1.9):
    t = clamp(t); c3 = s + 1
    return 1 + c3 * (t - 1) ** 3 + s * (t - 1) ** 2


def e_in_expo(t):
    t = clamp(t); return 0.0 if t == 0 else 2 ** (10 * t - 10)


# ------------------------------------------------------------ global state ---
SPEC = {}
THEME = dict(THEMES["lime"])
W = H = 0
DW, DH = 1080, 1920
S = 1.0          # pixel scale: output px per design px (design width 1080)
FPS = 30
SPEC_DIR = "."
CACHE = {}
# extension hooks (used by map-motion and other add-ons)
LAYER_TYPES = {}     # type -> fn(canvas, L, ctx)
LAYER_ANIM = {}      # type -> default entrance anim
LAYER_SFX = {}       # type -> (kind, length or None for anim dur, gain)
BG_RENDERERS = {}    # bg {"kind": k} -> fn(scene_index, t, bgspec) -> RGB image, drawn every frame
FRAME = {}           # per-frame context set by a BG renderer, e.g. {"proj": fn(lon, lat, alt=0)->(x, y, visible)}
SCENES = []
STARTS = []
TOTAL = 0.0


def sd(v):
    """design px -> output px"""
    return v * S


def load_spec(path, scale=None):
    global SPEC, THEME, W, H, S, FPS, SPEC_DIR, SCENES, STARTS, TOTAL, DW, DH
    with open(path, encoding="utf-8") as f:
        SPEC = json.load(f)
    SPEC_DIR = os.path.dirname(os.path.abspath(path))
    THEME = dict(THEMES.get(SPEC.get("theme", "lime"), THEMES["lime"]))
    THEME.update(SPEC.get("theme_overrides", {}))
    dw, dh = SPEC.get("width", 1080), SPEC.get("height", 1920)
    k = scale or 1.0
    W, H = int(round(dw * k / 2) * 2), int(round(dh * k / 2) * 2)
    DW, DH = dw, dh
    S = W / float(dw)
    FPS = SPEC.get("fps", 30)
    SCENES = SPEC["scenes"]
    STARTS, t = [], 0.0
    for sc in SCENES:
        STARTS.append(t)
        t += float(sc.get("dur", 2.5))
    TOTAL = t
    CACHE.clear()


# -------------------------------------------------------------------- fonts ---
FONT_FILES = {
    "display": ["anton-regular.ttf", "bebasneue-regular.ttf", "oswald-bold.ttf",
                "leaguegothic-regular.ttf", "impact.ttf", "dejavusans-bold.ttf",
                "liberationsans-bold.ttf", "arialbd.ttf"],
    "heavy": ["ariblk.ttf", "arial black.ttf", "seguibl.ttf", "archivoblack-regular.ttf",
              "dejavusans-bold.ttf", "arialbd.ttf"],
    "serif": ["georgiab.ttf", "georgia bold.ttf", "playfairdisplay-bold.ttf",
              "timesbd.ttf", "dejavuserif-bold.ttf", "liberationserif-bold.ttf"],
    "serif_italic": ["georgiaz.ttf", "georgiai.ttf", "timesbi.ttf", "dejavuserif-boldoblique.ttf"],
    "mono": ["courbd.ttf", "courier new bold.ttf", "specialelite-regular.ttf",
             "dejavusansmono-bold.ttf", "liberationmono-bold.ttf"],
    "sans": ["arialbd.ttf", "arial bold.ttf", "helveticaneue-bold.ttf",
             "dejavusans-bold.ttf", "liberationsans-bold.ttf"],
}
_FONT_INDEX = None


def font_index():
    global _FONT_INDEX
    if _FONT_INDEX is not None:
        return _FONT_INDEX
    dirs = [os.path.join(ENGINE_DIR, "fonts"), os.path.join(SPEC_DIR, "fonts")]
    win = os.environ.get("WINDIR", "C:/Windows")
    dirs += [os.path.join(win, "Fonts"),
             os.path.expanduser("~/AppData/Local/Microsoft/Windows/Fonts"),
             "/System/Library/Fonts", "/System/Library/Fonts/Supplemental",
             "/Library/Fonts", os.path.expanduser("~/Library/Fonts"),
             "/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts"),
             os.path.expanduser("~/.local/share/fonts")]
    idx = {}
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for root, _, files in os.walk(d):
            for fn in files:
                if fn.lower().endswith((".ttf", ".otf", ".ttc")):
                    idx.setdefault(fn.lower(), os.path.join(root, fn))
            if root.count(os.sep) - d.count(os.sep) > 3:
                break
    _FONT_INDEX = idx
    return idx


def font_path(kind):
    if kind and (os.path.isfile(kind) or os.path.isfile(os.path.join(SPEC_DIR, kind))):
        return kind if os.path.isfile(kind) else os.path.join(SPEC_DIR, kind)
    idx = font_index()
    for name in FONT_FILES.get(kind, FONT_FILES["display"]):
        if name in idx:
            return idx[name]
    for name in FONT_FILES["sans"] + FONT_FILES["display"]:
        if name in idx:
            return idx[name]
    return None


def get_font(kind, px):
    key = ("font", kind, int(px))
    if key not in CACHE:
        p = font_path(kind)
        CACHE[key] = ImageFont.truetype(p, max(6, int(px))) if p else ImageFont.load_default()
    return CACHE[key]


# ---------------------------------------------------------------- textures ---
def smooth_noise(w, h, cell, rng):
    gw, gh = max(2, w // cell + 2), max(2, h // cell + 2)
    small = (rng.random((gh, gw)) * 255).astype(np.uint8)
    return np.asarray(Image.fromarray(small).resize((w, h), RS.BICUBIC), np.float32) / 255.0


def paper_texture(w, h, base, seed=1, strength=1.0, fibers=True):
    rng = np.random.default_rng(seed)
    base = np.array(base[:3], np.float32)
    blot = smooth_noise(w, h, max(8, int(sd(220))), rng) - 0.5
    mid = smooth_noise(w, h, max(4, int(sd(40))), rng) - 0.5
    fine = rng.normal(0, 1, (h, w)).astype(np.float32)
    lum = blot * 16 * strength + mid * 7 * strength + fine * 3.2 * strength
    arr = np.clip(base[None, None, :] + lum[..., None], 0, 255).astype(np.uint8)
    img = Image.fromarray(arr, "RGB")
    if fibers:
        d = ImageDraw.Draw(img, "RGBA")
        r = random.Random(seed)
        n = int(w * h / 9000 * strength)
        for _ in range(n):
            x, y = r.uniform(0, w), r.uniform(0, h)
            a, L = r.uniform(0, math.pi), r.uniform(sd(6), sd(26))
            shade = r.choice([(255, 255, 255, 40), (0, 0, 0, 18)])
            d.line([(x, y), (x + math.cos(a) * L, y + math.sin(a) * L)], fill=shade, width=1)
    return img


def make_background(spec, seed):
    """spec: name string | hex colour | {"image": path, ...} | {"color": ...}"""
    if isinstance(spec, dict) and "image" in spec:
        im = load_image(spec["image"])
        im = ImageOps.fit(im.convert("RGB"), (W, H), RS.LANCZOS)
        if spec.get("bw"):
            im = ImageOps.autocontrast(ImageOps.grayscale(im), cutoff=1).convert("RGB")
        if spec.get("blur"):
            im = im.filter(ImageFilter.GaussianBlur(sd(spec["blur"])))
        if spec.get("dim"):
            im = Image.blend(im, Image.new("RGB", (W, H), (0, 0, 0)), spec["dim"])
        return im
    name = spec.get("color") if isinstance(spec, dict) else spec
    name = name or THEME["bg"]
    if name == "paper":
        return paper_texture(W, H, rgba("paper"), seed)
    if name == "kraft":
        return paper_texture(W, H, rgba("kraft"), seed, 1.4)
    if name == "charcoal" or name == "dark":
        img = paper_texture(W, H, rgba("charcoal"), seed, 0.8, fibers=False)
        return img
    if name == "newsprint":
        img = paper_texture(W, H, rgba("newsprint"), seed)
        newsprint_overlay(img, seed, 0.55)
        return img
    if name == "ledger":
        img = paper_texture(W, H, rgba("ledger"), seed, 1.3)
        d = ImageDraw.Draw(img, "RGBA")
        step = sd(38)
        y = sd(160)
        while y < H:
            d.line([(0, y), (W, y)], fill=(70, 110, 150, 55), width=max(1, int(sd(2))))
            y += step
        for x in (sd(120), sd(128)):
            d.line([(x, 0), (x, H)], fill=(190, 50, 40, 90), width=max(1, int(sd(2))))
        for x in (sd(620), sd(780), sd(940)):
            d.line([(x, sd(120)), (x, H)], fill=(70, 110, 150, 45), width=max(1, int(sd(2))))
        d.line([(0, sd(120)), (W, sd(120))], fill=(70, 110, 150, 90), width=max(1, int(sd(3))))
        return img
    if name == "grid":
        img = paper_texture(W, H, rgba("paper"), seed)
        d = ImageDraw.Draw(img, "RGBA")
        step = sd(54)
        for i in range(int(W / step) + 2):
            d.line([(i * step, 0), (i * step, H)], fill=(60, 120, 110, 38 if i % 5 else 70), width=1)
        for j in range(int(H / step) + 2):
            d.line([(0, j * step), (W, j * step)], fill=(60, 120, 110, 38 if j % 5 else 70), width=1)
        return img
    if name in PALETTE or str(name).startswith("#"):
        return paper_texture(W, H, rgba(name), seed, 0.7)
    return paper_texture(W, H, rgba("paper"), seed)


def newsprint_overlay(img, seed, alpha=1.0, box=None):
    """Fake newspaper columns: grey text lines, headline bars, photo blocks."""
    r = random.Random(seed)
    d = ImageDraw.Draw(img, "RGBA")
    x0, y0, x1, y1 = box or (0, 0, img.width, img.height)
    a = lambda v: int(v * alpha)
    cols = 3
    gap = sd(26)
    cw = (x1 - x0 - gap * (cols + 1)) / cols
    lh = max(3, sd(13))
    for c in range(cols):
        cx = x0 + gap + c * (cw + gap)
        y = y0 + sd(r.uniform(20, 90))
        while y < y1 - sd(20):
            roll = r.random()
            if roll < 0.06:
                hh = sd(r.uniform(34, 60))
                d.rectangle([cx, y, cx + cw * r.uniform(0.6, 1), y + hh], fill=(30, 30, 30, a(150)))
                y += hh + sd(16)
            elif roll < 0.11:
                hh = sd(r.uniform(120, 260))
                g = r.randint(90, 170)
                d.rectangle([cx, y, cx + cw, y + hh], fill=(g, g, g, a(120)))
                y += hh + sd(16)
            else:
                ln = cw * (r.uniform(0.35, 0.9) if r.random() < 0.12 else r.uniform(0.92, 1))
                d.rectangle([cx, y, cx + ln, y + lh * 0.45], fill=(60, 60, 60, a(70)))
                y += lh


# ------------------------------------------------------------- torn paper ---
def torn_polygon(w, h, rough, rng, ox=0, oy=0):
    pts = []
    step = max(3.0, sd(7))

    def edge(p0, p1, normal):
        L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        n = max(2, int(L / step))
        v = 0.0
        for i in range(n):
            t = i / n
            v = clamp(v + rng.uniform(-1, 1) * rough * 0.55, -rough, rough)
            j = v + rng.uniform(-0.3, 0.3) * rough
            pts.append((p0[0] + (p1[0] - p0[0]) * t + normal[0] * j,
                        p0[1] + (p1[1] - p0[1]) * t + normal[1] * j))

    edge((ox, oy), (ox + w, oy), (0, 1))
    edge((ox + w, oy), (ox + w, oy + h), (-1, 0))
    edge((ox + w, oy + h), (ox, oy + h), (0, -1))
    edge((ox, oy + h), (ox, oy), (1, 0))
    return pts


def torn_sheet(w, h, color, seed=0, rough=None, rim=True, shadow=True, texture=True,
               clean_edges=""):
    """A torn paper rectangle with a white fibrous rim and a soft drop shadow."""
    rough = sd(5) if rough is None else rough
    rng = random.Random(seed)
    m = int(rough * 2 + sd(30))
    tw, th = int(w + 2 * m), int(h + 2 * m)
    mask = Image.new("L", (tw, th), 0)
    ImageDraw.Draw(mask).polygon(torn_polygon(w, h, rough, rng, m, m), fill=255)
    out = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    if shadow:
        sh = mask.filter(ImageFilter.GaussianBlur(sd(7)))
        sh_layer = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        sh_layer.putalpha(sh.point(lambda v: int(v * 0.42)))
        out.alpha_composite(sh_layer, (int(sd(4)), int(sd(9))))
    col = rgba(color)
    if rim:
        rim_mask = mask
        inner = mask.filter(ImageFilter.MinFilter(max(3, int(sd(5)) | 1)))
        noise = Image.effect_noise((tw, th), 90).point(lambda v: 255 if v > 118 else 0)
        inner = Image.composite(inner, mask.filter(ImageFilter.MinFilter(3)), noise)
        white = Image.new("RGBA", (tw, th), (250, 248, 242, 255))
        white.putalpha(rim_mask)
        out.alpha_composite(white)
        mask = inner
    if texture:
        face = paper_texture(tw, th, col, seed=seed + 7, strength=0.55, fibers=False).convert("RGBA")
    else:
        face = Image.new("RGBA", (tw, th), col)
    face.putalpha(mask)
    out.alpha_composite(face)
    return out, m


# ---------------------------------------------------------------- images ---
def load_image(path):
    p = path if os.path.isabs(path) else os.path.join(SPEC_DIR, path)
    key = ("img", p)
    if key not in CACHE:
        if os.path.isfile(p):
            CACHE[key] = Image.open(p).convert("RGBA")
        else:
            ph = Image.new("RGBA", (800, 600), (150, 148, 142, 255))
            d = ImageDraw.Draw(ph)
            d.line([(0, 0), (800, 600)], fill=(120, 118, 112), width=6)
            d.line([(0, 600), (800, 0)], fill=(120, 118, 112), width=6)
            f = ImageFont.truetype(font_path("mono"), 34) if font_path("mono") else None
            d.text((400, 300), os.path.basename(path)[:28], fill=(30, 30, 30), font=f, anchor="mm")
            CACHE[key] = ph
            print(f"[paper-motion] missing image, using placeholder: {p}", file=sys.stderr)
    return CACHE[key]


def image_sprite(L, seed):
    im = load_image(L["src"])
    w = sd(L.get("w", 600))
    h = w * im.height / im.width
    if "h" in L:
        h = sd(L["h"])
        im = ImageOps.fit(im, (int(w), int(h)), RS.LANCZOS)
    else:
        im = im.resize((max(1, int(w)), max(1, int(h))), RS.LANCZOS)
    if L.get("bw"):
        a = im.getchannel("A")
        im = ImageOps.autocontrast(ImageOps.grayscale(im.convert("RGB")), cutoff=1).convert("RGBA")
        im.putalpha(a)
    if L.get("tint"):
        tint = Image.new("RGBA", im.size, rgba(L["tint"]))
        a = im.getchannel("A")
        im = Image.blend(im, tint, 0.35)
        im.putalpha(a)
    style = L.get("style", "card")
    if style == "cutout":            # PNG with alpha: add a white sticker edge + shadow
        a = im.getchannel("A")
        pad = int(sd(30))
        big = Image.new("L", (im.width + 2 * pad, im.height + 2 * pad), 0)
        big.paste(a, (pad, pad))
        edge = big.filter(ImageFilter.MaxFilter(max(3, int(sd(9)) | 1)))
        out = Image.new("RGBA", big.size, (0, 0, 0, 0))
        sh = Image.new("RGBA", big.size, (0, 0, 0, 0))
        sh.putalpha(edge.filter(ImageFilter.GaussianBlur(sd(8))).point(lambda v: int(v * .4)))
        out.alpha_composite(sh, (int(sd(4)), int(sd(10))))
        wl = Image.new("RGBA", big.size, (252, 252, 248, 255)); wl.putalpha(edge)
        out.alpha_composite(wl)
        out.alpha_composite(im, (pad, pad))
        return out
    if style == "torn":
        sheet, m = torn_sheet(im.width, im.height, "white", seed, rough=sd(7), texture=False)
        mask = Image.new("L", sheet.size, 0)
        ImageDraw.Draw(mask).polygon(
            torn_polygon(im.width - sd(10), im.height - sd(10), sd(6), random.Random(seed + 3),
                         m + sd(5), m + sd(5)), fill=255)
        layer = Image.new("RGBA", sheet.size, (0, 0, 0, 0))
        layer.paste(im, (m, m))
        layer.putalpha(Image.composite(layer.getchannel("A"), Image.new("L", sheet.size, 0), mask))
        sheet.alpha_composite(layer)
        return sheet
    if style in ("card", "polaroid"):
        b = int(sd(L.get("border", 14)))
        bottom = int(sd(70)) if style == "polaroid" else b
        cw, ch = im.width + 2 * b, im.height + b + bottom
        pad = int(sd(30))
        out = Image.new("RGBA", (cw + 2 * pad, ch + 2 * pad), (0, 0, 0, 0))
        sh = Image.new("L", out.size, 0)
        ImageDraw.Draw(sh).rectangle([pad, pad, pad + cw, pad + ch], fill=120)
        shl = Image.new("RGBA", out.size, (0, 0, 0, 0))
        shl.putalpha(sh.filter(ImageFilter.GaussianBlur(sd(9))))
        out.alpha_composite(shl, (int(sd(5)), int(sd(11))))
        card = paper_texture(cw, ch, (248, 246, 240), seed, 0.4, fibers=False).convert("RGBA")
        out.alpha_composite(card, (pad, pad))
        out.alpha_composite(im, (pad + b, pad + b))
        if style == "polaroid" and L.get("caption"):
            d = ImageDraw.Draw(out)
            f = get_font(L.get("caption_font", "mono"), sd(30))
            d.text((pad + cw / 2, pad + im.height + b + bottom / 2), L["caption"],
                   fill=rgba("ink"), font=f, anchor="mm")
        return out
    return im  # plain


# ------------------------------------------------------------------ text ---
def text_layout(L):
    key = ("tlayout", id(L), L.get("_text_override"))
    if key in CACHE:
        return CACHE[key]
    raw = L.get("_text_override", L.get("text", ""))
    kind = L.get("font", "display")
    if L.get("upper", kind in ("display", "heavy", "mono")):
        raw = raw.upper()
    size = sd(L.get("size", 140))
    f = get_font(kind, size)
    lines = raw.split("\n")
    lead = size * L.get("leading", 1.0)
    tape = L.get("tape")
    tape_mode = L.get("tape_mode", "line")
    pad_x = size * L.get("pad_x", 0.16 if tape else 0.0)
    pad_y = size * L.get("pad_y", 0.10 if tape else 0.0)
    align = L.get("align", "center")
    metrics = []
    for ln in lines:
        bb = f.getbbox(ln or " ", anchor="ls")
        metrics.append((ln, bb[0], bb[1], bb[2], bb[3], f.getlength(ln)))
    maxw = max(m[5] for m in metrics)
    asc = -min(m[2] for m in metrics)
    rows = []
    y = pad_y + asc
    for i, (ln, x0, y0, x1, y1, lw) in enumerate(metrics):
        x = pad_x + {"left": 0, "right": maxw - lw}.get(align, (maxw - lw) / 2)
        rows.append((ln, x, y, lw, y0, y1))
        if i < len(metrics) - 1:
            y += lead
    total_h = y + max(m[4] for m in metrics) + pad_y
    total_w = maxw + 2 * pad_x
    rng_seed = L.get("seed", hash(raw) & 0xffff)
    tapes = []
    if tape:
        if tape_mode == "block":
            sh, m = torn_sheet(total_w, total_h, tape, rng_seed, rough=sd(L.get("rough", 5)))
            tapes.append((sh, -m, -m))
        else:
            for i, (ln, x, yb, lw, y0, y1) in enumerate(rows):
                if not ln.strip():
                    continue
                tcol = tape[i % len(tape)] if isinstance(tape, list) else tape
                tw, th = lw + 2 * pad_x, (y1 - y0) + 2 * pad_y
                sh, m = torn_sheet(tw, th, tcol, rng_seed + i, rough=sd(L.get("rough", 4)))
                tapes.append((sh, x - pad_x - m, yb + y0 - pad_y - m))
    margin = int(sd(70))
    lay = dict(w=int(total_w + 2 * margin), h=int(total_h + 2 * margin), m=margin, rows=rows,
               font=f, tapes=tapes, color=rgba(L.get("color", "ink")),
               stroke=int(sd(L.get("stroke", 0))), stroke_color=rgba(L.get("stroke_color", "white")))
    CACHE[key] = lay
    return lay


def text_sprite(L, nchars=None, letter_fx=None):
    lay = text_layout(L)
    key = ("tsprite", id(L), L.get("_text_override"), nchars)
    if letter_fx is None and key in CACHE:
        return CACHE[key]
    img = Image.new("RGBA", (lay["w"], lay["h"]), (0, 0, 0, 0))
    m = lay["m"]
    for sh, x, y in lay["tapes"]:
        comp(img, sh, int(x + m), int(y + m))
    d = ImageDraw.Draw(img)
    f = lay["font"]
    left = nchars if nchars is not None else 10 ** 9
    shadow = L.get("shadow", not L.get("tape"))
    for ln, x, yb, lw, y0, y1 in lay["rows"]:
        if left <= 0:
            break
        part = ln[:left]
        left -= len(ln)
        if letter_fx is None:
            if shadow:
                d.text((x + m + sd(4), yb + m + sd(7)), part, font=f, fill=(0, 0, 0, 70), anchor="ls")
            d.text((x + m, yb + m), part, font=f, fill=lay["color"], anchor="ls",
                   stroke_width=lay["stroke"], stroke_fill=lay["stroke_color"])
        else:
            for ci, ch in enumerate(part):
                if not ch.strip():
                    continue
                cx = x + m + f.getlength(ln[:ci])
                dy, rot, alpha = letter_fx(ci, ln)
                if alpha <= 0:
                    continue
                bb = f.getbbox(ch, anchor="ls")
                cw, chh = int(bb[2] - bb[0] + sd(20)), int(bb[3] - bb[1] + sd(20))
                cimg = Image.new("RGBA", (cw, chh), (0, 0, 0, 0))
                ImageDraw.Draw(cimg).text((sd(10) - bb[0], sd(10) - bb[1]), ch, font=f,
                                          fill=lay["color"], anchor="ls")
                if rot:
                    cimg = cimg.rotate(rot, RS.BICUBIC, expand=True)
                if alpha < 1:
                    cimg.putalpha(cimg.getchannel("A").point(lambda v: int(v * alpha)))
                px = int(cx + bb[0] - sd(10) - (cimg.width - cw) / 2)
                py = int(yb + m + bb[1] - sd(10) + dy - (cimg.height - chh) / 2)
                img.paste(cimg, (px, py), cimg)
    if letter_fx is None:
        CACHE[key] = img
    return img


def stamp_sprite(L, seed):
    f = get_font(L.get("font", "display"), sd(L.get("size", 80)))
    txt = L.get("text", "STAMP").upper()
    col = rgba(L.get("color", "ink"))
    tw = f.getlength(txt)
    bb = f.getbbox(txt, anchor="ls")
    th = bb[3] - bb[1]
    bw = int(sd(L.get("border", 8)))
    padx, pady = sd(32), sd(22)
    w, h = int(tw + 2 * padx + 2 * bw), int(th + 2 * pady + 2 * bw)
    img = Image.new("RGBA", (w + 20, h + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if L.get("fill"):
        d.rectangle([10, 10, 10 + w, 10 + h], fill=rgba(L["fill"]))
    d.rectangle([10, 10, 10 + w, 10 + h], outline=col, width=bw)
    d.text((10 + w / 2 - tw / 2, 10 + bw + pady - bb[1]), txt, font=f, fill=col, anchor="ls")
    # grunge: knock holes into the ink
    noise = Image.effect_noise(img.size, 120).filter(ImageFilter.GaussianBlur(1.2))
    holes = noise.point(lambda v: 0 if v > 168 else 255)
    a = Image.composite(img.getchannel("A"), Image.new("L", img.size, 0), holes)
    img.putalpha(a)
    return img


# ------------------------------------------------------------- placement ---
def comp(dst, src, x, y):
    """alpha-composite src onto RGBA dst at (x, y), clipping at the edges."""
    sx, sy = max(0, -x), max(0, -y)
    if sx >= src.width or sy >= src.height:
        return
    if sx or sy:
        src = src.crop((sx, sy, src.width, src.height))
    dst.alpha_composite(src, (max(0, x), max(0, y)))


def place(canvas, spr, x, y, scale=1.0, rot=0.0, alpha=1.0, blur=0.0, reveal=None, reveal_dir="lr"):
    if spr is None or alpha <= 0.003 or scale <= 0.01:
        return
    if reveal is not None:
        if reveal <= 0:
            return
        if reveal < 1:
            spr = spr.copy()
            if reveal_dir == "lr":
                cut = int(spr.width * reveal)
                ImageDraw.Draw(spr).rectangle([cut, 0, spr.width, spr.height], fill=(0, 0, 0, 0))
            else:
                cut = int(spr.height * reveal)
                ImageDraw.Draw(spr).rectangle([0, cut, spr.width, spr.height], fill=(0, 0, 0, 0))
    if abs(scale - 1) > 0.002:
        spr = spr.resize((max(1, int(spr.width * scale)), max(1, int(spr.height * scale))), RS.BILINEAR)
    if abs(rot) > 0.05:
        spr = spr.rotate(rot, RS.BICUBIC, expand=True)
    if blur > 0.6:
        spr = spr.filter(ImageFilter.GaussianBlur(blur))
    if alpha < 0.997:
        spr = spr.copy()  # never fade a cached sprite in place
        spr.putalpha(spr.getchannel("A").point(lambda v: int(v * alpha)))
    canvas.paste(spr, (int(round(x - spr.width / 2)), int(round(y - spr.height / 2))), spr)


# ------------------------------------------------------------- animation ---
ENTER_DUR = {"pop": 0.35, "slam": 0.24, "drop": 0.55, "slide_left": 0.45, "slide_right": 0.45,
             "slide_up": 0.45, "slide_down": 0.45, "wipe": 0.45, "wipe_down": 0.45, "fade": 0.3,
             "zoom": 0.45, "rise": 0.45, "spin": 0.5, "type": None, "letters": 0.7,
             "assemble": 0.95, "none": 0.0, "draw": 0.6, "flip": 0.4}


def anim_state(name, lt, d, L, seed):
    st = dict(dx=0.0, dy=0.0, scale=1.0, rot=0.0, alpha=1.0, blur=0.0, reveal=None)
    if d <= 0 or name in ("none", None):
        return st
    p = clamp(lt / d)
    r = random.Random(seed)
    if name == "pop":
        st["scale"] = max(0.0, e_back(p))
        st["alpha"] = clamp(p * 4)
    elif name == "slam":
        q = e_in(p) if p < 1 else 1
        st["scale"] = lerp(L.get("slam_from", 2.6), 1.0, q)
        st["alpha"] = clamp(p * 3)
        st["blur"] = (1 - p) * sd(10)
        if lt > d:
            k = lt - d
            st["scale"] = 1 + 0.035 * math.sin(k * 38) * math.exp(-k * 14)
    elif name == "drop":
        st["dy"] = -(H * 0.75) * (1 - e_back(p, 1.1))
        st["rot"] = r.uniform(-22, 22) * (1 - e_out(p))
        st["blur"] = (1 - e_out(p)) * sd(6)
        st["alpha"] = clamp(p * 6)
    elif name in ("slide_left", "slide_right", "slide_up", "slide_down"):
        q = 1 - e_out(p)
        dist = {"slide_left": (-W, 0), "slide_right": (W, 0), "slide_up": (0, H * 0.7),
                "slide_down": (0, -H * 0.7)}[name]
        st["dx"], st["dy"] = dist[0] * q, dist[1] * q
        st["blur"] = q * sd(8)
        st["rot"] = r.uniform(-6, 6) * q
    elif name == "wipe":
        st["reveal"] = e_out(p)
    elif name == "wipe_down":
        st["reveal"] = e_out(p); st["reveal_dir"] = "tb"
    elif name == "fade":
        st["alpha"] = p
    elif name == "zoom":
        st["scale"] = lerp(0.3, 1, e_out(p)); st["alpha"] = clamp(p * 2.5)
        st["blur"] = (1 - p) * sd(6)
    elif name == "rise":
        st["dy"] = sd(90) * (1 - e_out(p)); st["alpha"] = e_out(p)
    elif name == "spin":
        st["rot"] = -180 * (1 - e_out(p)); st["scale"] = e_back(p); st["alpha"] = clamp(p * 3)
    elif name == "flip":
        st["scale"] = 1.0; st["sx"] = max(0.02, e_out(p)); st["alpha"] = clamp(p * 4)
    return st


def exit_state(name, lt, d):
    st = dict(dx=0.0, dy=0.0, scale=1.0, rot=0.0, alpha=1.0, blur=0.0)
    p = e_in(clamp(lt / d)) if d > 0 else 1.0
    if name == "fade":
        st["alpha"] = 1 - p
    elif name == "shrink":
        st["scale"] = 1 - p
    elif name in ("slide_left", "slide_right", "slide_up", "slide_down"):
        st["dx"], st["dy"] = {"slide_left": (-W * p, 0), "slide_right": (W * p, 0),
                              "slide_up": (0, -H * p), "slide_down": (0, H * p)}[name]
        st["blur"] = math.sin(p * math.pi) * sd(10)
    elif name == "drop":
        st["dy"] = H * p; st["rot"] = 25 * p
    elif name == "blow":
        st["scale"] = 1 + 2.5 * p; st["alpha"] = 1 - p; st["blur"] = p * sd(14)
    else:
        st["alpha"] = 1 - p
    return st


def layer_times(L):
    at = float(L.get("at", 0))
    name = L.get("anim", default_anim(L))
    d = L.get("adur", ENTER_DUR.get(name, 0.4))
    if name == "type" and d is None:
        n = len(L.get("text", ""))
        d = n / float(L.get("cps", 22))
    return at, name, d or 0.0


def default_anim(L):
    return {"text": "pop", "label": "drop", "image": "drop", "stamp": "slam", "arrow": "draw",
            "mark": "draw", "counter": "pop", "sheet": "fade", "scraps": "none", "bars": "draw",
            "newspaper": "drop", "icon": "pop"}.get(L.get("type"), LAYER_ANIM.get(L.get("type"), "pop"))


# ---------------------------------------------------------------- strokes ---
def polyline_partial(pts, prog):
    if prog >= 1:
        return pts
    segs = [math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1)]
    total = sum(segs) * clamp(prog)
    out = [pts[0]]
    for i, s in enumerate(segs):
        if total >= s:
            out.append(pts[i + 1]); total -= s
        else:
            t = total / s if s else 0
            out.append((lerp(pts[i][0], pts[i + 1][0], t), lerp(pts[i][1], pts[i + 1][1], t)))
            break
    return out


def bezier(p0, c, p1, n=40):
    return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * c[0] + t * t * p1[0],
             (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * c[1] + t * t * p1[1])
            for t in (i / (n - 1) for i in range(n))]


def arrow_head(draw, tip, prev, size, fill):
    ang = math.atan2(tip[1] - prev[1], tip[0] - prev[0])
    a1, a2 = ang + math.pi * 0.82, ang - math.pi * 0.82
    draw.polygon([tip, (tip[0] + math.cos(a1) * size, tip[1] + math.sin(a1) * size),
                  (tip[0] + math.cos(a2) * size, tip[1] + math.sin(a2) * size)], fill=fill)


def brush_stroke(draw, pts, width, fill, seed, brush=True):
    if len(pts) < 2:
        return
    if not brush:
        draw.line(pts, fill=fill, width=int(width), joint="curve")
        r = width / 2
        for p in (pts[0], pts[-1]):
            draw.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=fill)
        return
    r = random.Random(seed)
    for k in range(4):
        off = r.uniform(-0.22, 0.22) * width
        wk = width * r.uniform(0.45, 0.75)
        a = int(fill[3] * r.uniform(0.75, 1.0))
        q = []
        for i, (x, y) in enumerate(pts):
            if i < len(pts) - 1:
                nx, ny = pts[i + 1][1] - y, -(pts[i + 1][0] - x)
            else:
                nx, ny = y - pts[i - 1][1], -(x - pts[i - 1][0])
            nl = math.hypot(nx, ny) or 1
            q.append((x + nx / nl * off, y + ny / nl * off))
        draw.line(q, fill=fill[:3] + (a,), width=max(1, int(wk)), joint="curve")


# --------------------------------------------------------------- layers ---
def scaled_pts(pts):
    return [(sd(x), sd(y)) for x, y in pts]


def draw_layer(canvas, L, t, si, li, shakes):
    at, name, d = layer_times(L)
    lt = t - at
    if lt < 0:
        return
    out_at = L.get("out")
    if out_at is not None and t >= out_at + L.get("out_dur", 0.35):
        return
    seed = L.get("seed", si * 1000 + li * 17 + 3)
    typ = L.get("type", "text")
    x, y = sd(L.get("x", DW / 2)), sd(L.get("y", DH / 2))
    if "lon" in L and FRAME.get("proj"):
        px, py, vis = FRAME["proj"](L["lon"], L["lat"])
        if not vis:
            return
        x, y = px + sd(L.get("dx", 0)), py + sd(L.get("dy", 0))
    if typ in LAYER_TYPES:
        oa = 1.0
        if out_at is not None and t > out_at:
            oa = 1 - clamp((t - out_at) / L.get("out_dur", 0.35))
        LAYER_TYPES[typ](canvas, L, dict(t=t, lt=lt, d=d, anim=name, seed=seed, x=x, y=y,
                                         shakes=shakes, out_alpha=oa, si=si))
        return

    if typ == "scraps":
        draw_scraps(canvas, L, lt, seed)
        return
    if typ in ("arrow", "mark", "bars"):
        prog = clamp(lt / d) if d else 1.0
        prog = e_io(prog) if typ != "bars" else e_out(prog)
        alpha = 1.0
        if out_at is not None and t > out_at:
            alpha = 1 - clamp((t - out_at) / L.get("out_dur", 0.35))
        {"arrow": draw_arrow, "mark": draw_mark, "bars": draw_bars}[typ](canvas, L, prog, alpha, seed, lt)
        return

    st = anim_state(name, lt, d, L, seed)
    if name == "slam" and lt >= d and L.get("shake", 1):
        shakes.append((at + d, L.get("shake", 1)))
    if out_at is not None and t >= out_at:
        ex = exit_state(L.get("out_anim", "fade"), t - out_at, L.get("out_dur", 0.35))
        for k in ("dx", "dy", "rot", "blur"):
            st[k] += ex[k]
        st["scale"] *= ex["scale"]; st["alpha"] *= ex["alpha"]

    fl = L.get("float", 0.35 if typ in ("image", "label", "newspaper") else 0.0)
    if fl:
        ph = (seed % 100) / 100 * 6.28
        st["dy"] += math.sin(t * 1.7 + ph) * sd(5) * fl
        st["rot"] += math.sin(t * 1.1 + ph) * 0.7 * fl
    drift = L.get("drift")
    if drift:
        st["dx"] += sd(drift[0]) * lt; st["dy"] += sd(drift[1]) * lt
    grow = L.get("grow")  # slow scale over time
    if grow:
        st["scale"] *= 1 + grow * lt

    spr = None
    if typ in ("text", "label"):
        LL = L
        if typ == "label":
            LL = L.setdefault("_label", dict(L, tape=L.get("tape", "label"), tape_mode="block",
                                             font=L.get("font", "display"),
                                             pad_x=L.get("pad_x", 0.28), pad_y=L.get("pad_y", 0.22)))
        if name == "type":
            n = int(len(L.get("text", "")) * clamp(lt / d)) if d else None
            spr = text_sprite(LL, nchars=n)
        elif name == "letters" and lt < d + 0.05:
            stagger = L.get("stagger", 0.035)
            r = random.Random(seed)
            offs = {}

            def fx(ci, ln, _lt=lt):
                k = (ln, ci)
                if k not in offs:
                    offs[k] = r.uniform(-25, 25)
                lp = clamp((_lt - ci * stagger) / max(0.05, d - 0.25))
                return -sd(260) * (1 - e_back(lp, 1.4)), offs[k] * (1 - e_out(lp)), clamp(lp * 5)
            spr = text_sprite(LL, letter_fx=fx)
            st["scale"] = 1.0; st["alpha"] = 1.0; st["blur"] = 0
        elif name == "assemble":
            q = clamp(lt / d)
            draw_assemble(canvas, L, q, seed, x, y)
            if q < 0.7:
                return
            st["alpha"] = clamp((q - 0.7) / 0.3); st["scale"] = lerp(1.08, 1, e_out((q - 0.7) / 0.3))
            spr = text_sprite(LL)
        else:
            spr = text_sprite(LL)
    elif typ == "counter":
        c = L.get("count", {})
        cd = c.get("dur", 1.2)
        q = e_out(clamp((lt - c.get("delay", 0)) / cd))
        v = lerp(c.get("from", 0), c.get("to", 100), q)
        dec = c.get("dec", 0)
        s = f"{v:,.{dec}f}" if c.get("commas", True) else f"{v:.{dec}f}"
        L["_text_override"] = c.get("prefix", "") + s + c.get("suffix", "")
        spr = text_sprite(L)
    elif typ == "image":
        key = ("spr", id(L))
        if key not in CACHE:
            CACHE[key] = image_sprite(L, seed)
        spr = CACHE[key]
    elif typ == "stamp":
        key = ("spr", id(L))
        if key not in CACHE:
            CACHE[key] = stamp_sprite(L, seed)
        spr = CACHE[key]
    elif typ == "sheet":
        key = ("spr", id(L))
        if key not in CACHE:
            sh, _ = torn_sheet(sd(L.get("w", 400)), sd(L.get("h", 300)), L.get("color", "tape"),
                               seed, rough=sd(L.get("rough", 6)), shadow=L.get("shadow", True))
            CACHE[key] = sh
        spr = CACHE[key]
    elif typ == "newspaper":
        key = ("spr", id(L))
        if key not in CACHE:
            CACHE[key] = newspaper_sprite(L, seed)
        spr = CACHE[key]
    elif typ == "icon":
        key = ("spr", id(L))
        if key not in CACHE:
            CACHE[key] = icon_sprite(L, seed)
        spr = CACHE[key]
    if spr is None:
        return
    if st.get("sx") is not None and st["sx"] < 1:
        spr = spr.resize((max(1, int(spr.width * st["sx"])), spr.height), RS.BILINEAR)
    place(canvas, spr, x + st["dx"], y + st["dy"], st["scale"] * L.get("scale", 1.0),
          st["rot"] + L.get("rot", 0), st["alpha"] * L.get("opacity", 1.0), st["blur"],
          st.get("reveal"), st.get("reveal_dir", "lr"))


def draw_arrow(canvas, L, prog, alpha, seed, lt):
    pts = scaled_pts(L["points"])
    if L.get("curve") and len(pts) == 3:
        pts = bezier(pts[0], pts[1], pts[2])
    col = rgba(L.get("color", "ink"))
    col = col[:3] + (int(col[3] * alpha),)
    w = sd(L.get("width", 26))
    part = polyline_partial(pts, prog)
    d = ImageDraw.Draw(canvas, "RGBA")
    if L.get("shadow", True):
        sp = [(px + sd(6), py + sd(12)) for px, py in part]
        brush_stroke(d, sp, w, (0, 0, 0, int(55 * alpha)), seed, brush=False)
    brush_stroke(d, part, w, col, seed, brush=L.get("brush", False))
    if L.get("head", True) and len(part) >= 2:
        hs = sd(L.get("head_size", L.get("width", 26) * 3.0)) * clamp((prog - 0.7) / 0.3 + 0.35)
        tip = part[-1]
        prev = part[-2] if math.hypot(part[-1][0] - part[-2][0], part[-1][1] - part[-2][1]) > 1 else part[0]
        if L.get("shadow", True):
            arrow_head(d, (tip[0] + sd(6), tip[1] + sd(12)), (prev[0] + sd(6), prev[1] + sd(12)), hs, (0, 0, 0, int(55 * alpha)))
        arrow_head(d, tip, prev, hs, col)


def draw_mark(canvas, L, prog, alpha, seed, lt):
    shape = L.get("shape", "x")
    col = rgba(L.get("color", "mark"))
    col = col[:3] + (int(col[3] * alpha),)
    w = sd(L.get("width", 30))
    x, y = sd(L.get("x", DW / 2)), sd(L.get("y", DH / 2))
    sw, sh = sd(L.get("w", 400)), sd(L.get("h", L.get("w", 400)))
    d = ImageDraw.Draw(canvas, "RGBA")
    r = random.Random(seed)
    if shape == "x":
        a = [(x - sw / 2, y - sh / 2), (x + sw / 2 + sd(15), y + sh / 2 + sd(10))]
        b = [(x + sw / 2, y - sh / 2 - sd(10)), (x - sw / 2 - sd(10), y + sh / 2 + sd(5))]
        brush_stroke(d, polyline_partial(bezier(a[0], ((a[0][0] + a[1][0]) / 2 + sd(20), (a[0][1] + a[1][1]) / 2), a[1]), clamp(prog * 2)), w, col, seed)
        if prog > 0.5:
            brush_stroke(d, polyline_partial(bezier(b[0], ((b[0][0] + b[1][0]) / 2 - sd(15), (b[0][1] + b[1][1]) / 2), b[1]), clamp(prog * 2 - 1)), w, col, seed + 1)
    elif shape == "circle":
        pts = []
        turns = 1.12
        for i in range(90):
            a = -math.pi * 0.6 + i / 89 * turns * 2 * math.pi
            rr = 1 + 0.05 * math.sin(i * 0.21 + seed) + i / 89 * 0.06
            pts.append((x + math.cos(a) * sw / 2 * rr, y + math.sin(a) * sh / 2 * rr))
        brush_stroke(d, polyline_partial(pts, prog), w, col, seed)
    elif shape == "underline":
        pts = bezier((x - sw / 2, y + sd(6)), (x, y - sd(14)), (x + sw / 2, y + sd(4)))
        brush_stroke(d, polyline_partial(pts, prog), w, col, seed)
    elif shape == "check":
        pts = [(x - sw / 2, y), (x - sw / 8, y + sh / 2), (x + sw / 2, y - sh / 2)]
        brush_stroke(d, polyline_partial(pts, prog), w, col, seed)
    elif shape == "strike":
        pts = [(x - sw / 2, y + sd(r.uniform(-6, 6))), (x + sw / 2, y - sd(8))]
        brush_stroke(d, polyline_partial(pts, prog), w, col, seed)
    elif shape == "bar":   # solid highlighter / red underline bar
        part = clamp(prog)
        d.rectangle([x - sw / 2, y - sh / 2, x - sw / 2 + sw * part, y + sh / 2], fill=col)


def draw_bars(canvas, L, prog, alpha, seed, lt):
    vals = L.get("values", [3, 5, 8])
    labels = L.get("labels", [])
    cols = L.get("colors", ["ink"])
    x, y = sd(L.get("x", DW / 2)), sd(L.get("y", DH * 0.68))       # baseline centre
    bw, bh = sd(L.get("w", 760)), sd(L.get("h", 600))
    n = len(vals)
    gap = bw / n * 0.28
    barw = (bw - gap * (n - 1)) / n
    mx = max(vals) or 1
    d = ImageDraw.Draw(canvas, "RGBA")
    d.line([(x - bw / 2 - sd(20), y), (x + bw / 2 + sd(20), y)], fill=rgba("ink"), width=int(sd(6)))
    fv = get_font(L.get("font", "display"), sd(L.get("value_size", 64)))
    fl = get_font(L.get("label_font", "mono"), sd(L.get("label_size", 34)))
    for i, v in enumerate(vals):
        bp = e_back(clamp(prog * 1.4 - i * 0.18), 1.2)
        if bp <= 0:
            continue
        h = bh * v / mx * bp
        x0 = x - bw / 2 + i * (barw + gap)
        c = rgba(cols[i % len(cols)])
        d.rectangle([x0 + sd(8), y - h + sd(12), x0 + barw + sd(8), y], fill=(0, 0, 0, 50))
        d.rectangle([x0, y - h, x0 + barw, y], fill=c[:3] + (int(255 * alpha),))
        if L.get("show_values", True) and bp > 0.6:
            txt = L.get("format", "{}").format(v)
            d.text((x0 + barw / 2, y - h - sd(14)), txt, font=fv, fill=rgba("ink"), anchor="ms")
        if i < len(labels):
            d.text((x0 + barw / 2, y + sd(50)), labels[i].upper(), font=fl, fill=rgba("ink"), anchor="ms")


SCRAP_COLS = ["paper", "newsprint", "lime", "ink", "cream", "white", "grey"]


def scrap_sprites(seed, cols=None):
    key = ("scraps", seed, tuple(cols or []))
    if key not in CACHE:
        r = random.Random(seed)
        out = []
        for i in range(14):
            w, h = sd(r.uniform(28, 90)), sd(r.uniform(20, 60))
            c = r.choice(cols or SCRAP_COLS)
            sh, _ = torn_sheet(w, h, c, seed + i, rough=sd(3), shadow=False, texture=False)
            if c in ("newsprint", "paper", "white") and r.random() < 0.6:
                dd = ImageDraw.Draw(sh)
                for k in range(int(h / sd(8))):
                    yy = sd(30) + k * sd(8) + sd(4)
                    dd.line([(sd(32), yy), (sd(30) + w * r.uniform(0.5, 0.95), yy)], fill=(80, 80, 80, 140), width=max(1, int(sd(2))))
            out.append(sh)
        CACHE[key] = out
    return CACHE[key]


def draw_scraps(canvas, L, lt, seed):
    dur = L.get("dur", 1.8)
    if lt > dur:
        return
    sprites = scrap_sprites(seed, L.get("colors"))
    r = random.Random(seed)
    x, y = sd(L.get("x", DW / 2)), sd(L.get("y", DH / 2))
    n = L.get("count", 36)
    spread = sd(L.get("spread", 900))
    mode = L.get("mode", "burst")    # burst | rain
    for i in range(n):
        spr = sprites[i % len(sprites)]
        delay = r.uniform(0, 0.25)
        tt = lt - delay
        if tt < 0:
            continue
        if mode == "rain":
            px = r.uniform(0, W); vy = sd(r.uniform(500, 900))
            py = -sd(100) + vy * tt
            px += math.sin(tt * r.uniform(2, 4) + i) * sd(40)
        else:
            a = r.uniform(0, 2 * math.pi)
            sp = spread * r.uniform(0.5, 1.4)
            px = x + math.cos(a) * sp * (1 - math.exp(-tt * 4)) * 0.8
            py = y + math.sin(a) * sp * (1 - math.exp(-tt * 4)) * 0.8 + sd(500) * tt * tt
        rot = r.uniform(-1, 1) * 400 * tt
        sc = r.uniform(0.6, 1.5) * (1 + (0.6 * tt if mode == "burst" else 0))
        alpha = clamp((dur - lt) / 0.4)
        place(canvas, spr, px, py, sc, rot, alpha, blur=sd(1.5))


def draw_assemble(canvas, L, q, seed, x, y):
    """paper scraps fly in from off-screen and converge onto the word."""
    lay = text_layout(L)
    sprites = scrap_sprites(seed, L.get("colors", ["lime", "lime", "ink", "paper", "newsprint"]))
    r = random.Random(seed)
    n = L.get("count", 46)
    for i in range(n):
        spr = sprites[i % len(sprites)]
        a = r.uniform(0, 2 * math.pi)
        sx, sy = x + math.cos(a) * W * 0.9, y + math.sin(a) * H * 0.6
        tx = x + r.uniform(-0.45, 0.45) * lay["w"]
        ty = y + r.uniform(-0.35, 0.35) * lay["h"]
        k = e_out(clamp(q / 0.75 - r.uniform(0, 0.2)))
        px, py = lerp(sx, tx, k), lerp(sy, ty, k)
        rot = r.uniform(-1, 1) * 540 * (1 - k)
        alpha = 1 - clamp((q - 0.72) / 0.28)
        place(canvas, spr, px, py, r.uniform(0.7, 1.3), rot, alpha)


def newspaper_sprite(L, seed):
    w, h = sd(L.get("w", 620)), sd(L.get("h", 820))
    sh, m = torn_sheet(w, h, "newsprint", seed, rough=sd(4))
    d = ImageDraw.Draw(sh)
    f = get_font("serif", sd(L.get("masthead_size", 60)))
    d.text((m + w / 2, m + sd(80)), L.get("masthead", "The Daily Paper"), font=f, fill=rgba("ink"), anchor="ms")
    d.line([(m + sd(20), m + sd(100)), (m + w - sd(20), m + sd(100))], fill=rgba("ink"), width=int(sd(3)))
    hf = get_font("heavy", sd(L.get("headline_size", 58)))
    yy = m + sd(170)
    for ln in L.get("headline", "BIG NEWS TODAY").upper().split("\n"):
        d.text((m + sd(30), yy), ln, font=hf, fill=rgba("ink"), anchor="ls")
        yy += sd(L.get("headline_size", 58)) * 1.05
    newsprint_overlay(sh, seed, 1.0, (m + sd(4), yy, m + w - sd(4), m + h - sd(10)))
    return sh


def icon_sprite(L, seed):
    """simple flat props: coin, pin, burst, question, dot"""
    kind = L.get("icon", "burst")
    s = int(sd(L.get("size", 220)))
    img = Image.new("RGBA", (s + 40, s + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = rgba(L.get("color", "accent"))
    cx = cy = (s + 40) / 2
    if kind == "burst":
        pts = []
        for i in range(32):
            rr = s / 2 * (1 if i % 2 == 0 else 0.72)
            a = i / 32 * 2 * math.pi
            pts.append((cx + math.cos(a) * rr, cy + math.sin(a) * rr))
        d.polygon(pts, fill=c)
    elif kind == "coin":
        d.ellipse([20, 20, 20 + s, 20 + s], fill=c, outline=rgba("ink"), width=int(sd(6)))
        f = get_font("heavy", s * 0.55)
        d.text((cx, cy), L.get("text", "$"), font=f, fill=rgba("ink"), anchor="mm")
    elif kind == "pin":
        d.ellipse([cx - s * .3, 20, cx + s * .3, 20 + s * .6], fill=c)
        d.polygon([(cx - s * .22, 20 + s * .45), (cx + s * .22, 20 + s * .45), (cx, 20 + s)], fill=c)
        d.ellipse([cx - s * .1, 20 + s * .2, cx + s * .1, 20 + s * .4], fill=(255, 255, 255, 255))
    elif kind == "question":
        f = get_font("heavy", s)
        d.text((cx, cy), "?", font=f, fill=c, anchor="mm")
    else:
        d.ellipse([20, 20, 20 + s, 20 + s], fill=c)
    if L.get("text") and kind in ("burst", "dot"):
        f = get_font("display", s * 0.28)
        d.text((cx, cy), L["text"].upper(), font=f, fill=rgba(L.get("text_color", "ink")), anchor="mm")
    return img


# --------------------------------------------------------------- camera ---
def affine_zoom(img, z, fx, fy, ox=0.0, oy=0.0, rot=0.0, fill=(0, 0, 0)):
    if abs(z - 1) < 1e-4 and abs(ox) < 0.3 and abs(oy) < 0.3 and abs(rot) < 0.01:
        return img
    r = math.radians(rot)
    c, s = math.cos(r), math.sin(r)
    a, b = c / z, s / z
    dd, e = -s / z, c / z
    cpx, cpy = fx + ox, fy + oy
    cc = fx - (cpx * c + cpy * s) / z
    ff = fy + (cpx * s - cpy * c) / z
    return img.transform(img.size, Image.Transform.AFFINE, (a, b, cc, dd, e, ff), RS.BICUBIC,
                         fillcolor=fill)


def scene_bg(si):
    key = ("bg", si)
    if key not in CACHE:
        sc = SCENES[si]
        CACHE[key] = make_background(sc.get("bg", THEME["bg"]), sc.get("seed", si * 7 + 11))
    return CACHE[key]


def render_scene(si, t):
    sc = SCENES[si]
    bgspec = sc.get("bg", THEME["bg"])
    kind = bgspec.get("kind") if isinstance(bgspec, dict) else None
    FRAME.clear()
    if kind in BG_RENDERERS:
        canvas = BG_RENDERERS[kind](si, t, bgspec)
    else:
        canvas = scene_bg(si).copy()
    shakes = []
    for li, L in enumerate(sc.get("layers", [])):
        draw_layer(canvas, L, t, si, li, shakes)
    cam = sc.get("camera", {})
    dur = float(sc.get("dur", 2.5))
    push = cam.get("push", 0.0 if kind in BG_RENDERERS else SPEC.get("camera_push", 0.05))
    z = 1 + push * e_io(clamp(t / max(dur, 0.01))) if cam.get("ease", True) else 1 + push * t / dur
    for kz in cam.get("punch", []):          # [time, amount]: quick zoom punch
        k = t - kz[0]
        if k >= 0:
            z += kz[1] * e_out(clamp(k / 0.25))
    fx, fy = sd(cam.get("x", DW / 2)), sd(cam.get("y", DH / 2))
    ox = sd(cam.get("pan", [0, 0])[0]) * t / dur
    oy = sd(cam.get("pan", [0, 0])[1]) * t / dur
    rot = cam.get("rot", 0) * e_io(clamp(t / dur))
    for ts, amp in shakes:
        k = t - ts
        if 0 <= k < 0.45:
            m = sd(16) * amp * math.exp(-k * 11)
            ox += math.sin(k * 71) * m
            oy += math.cos(k * 53) * m * 0.8
            z += 0.012 * amp * math.exp(-k * 11)
    fill = canvas.getpixel((W // 2, 2))
    return affine_zoom(canvas, z, fx, fy, ox, oy, rot, fill)


# ----------------------------------------------------------- transitions ---
def np_img(img):
    return np.asarray(img, np.float32)


def to_img(arr):
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def motion_blur(img, k, axis):
    k = int(k)
    if k < 2:
        return img
    a = np_img(img)
    ax = 1 if axis == "x" else 0
    pad = [(0, 0)] * 3
    pad[ax] = (k // 2 + 1, k - k // 2)
    p = np.pad(a, pad, mode="edge")
    cs = np.cumsum(p, axis=ax, dtype=np.float32)
    if ax == 1:
        out = (cs[:, k:k + a.shape[1]] - cs[:, :a.shape[1]]) / k
    else:
        out = (cs[k:k + a.shape[0]] - cs[:a.shape[0]]) / k
    return to_img(out)


def radial_zoom(img, z, fx, fy, strength):
    if strength < 0.05:
        return affine_zoom(img, z, fx, fy)
    n = 4
    acc = None
    for j in range(n):
        zz = z * (1 + 0.045 * strength * j)
        a = np_img(affine_zoom(img, zz, fx, fy))
        acc = a if acc is None else acc + a
    return to_img(acc / n)


def ragged_circle(cx, cy, r, seed, n=110, rough=0.07):
    rr = random.Random(seed)
    v = 0
    pts = []
    for i in range(n):
        v = clamp(v + rr.uniform(-1, 1) * 0.5, -1, 1)
        k = 1 + v * rough + rr.uniform(-0.25, 0.25) * rough
        a = i / n * 2 * math.pi
        pts.append((cx + math.cos(a) * r * k, cy + math.sin(a) * r * k))
    return pts


def tr_zoom_through(A, B, p, P):
    fx, fy = sd(P.get("x", DW / 2)), sd(P.get("y", DH / 2))
    zmax = P.get("zoom", 6)
    cut = 0.55
    if p < cut:
        q = p / cut
        z = 1 + (zmax - 1) * q ** 2.6
        out = radial_zoom(A, z, fx, fy, q)
    else:
        q = (p - cut) / (1 - cut)
        z = lerp(P.get("land", 1.7), 1, e_out(q))
        out = radial_zoom(B, z, W / 2, H / 2, 1 - q)
    fl = 1 - abs(p - cut) / 0.12
    if fl > 0 and P.get("flash", True):
        out = Image.blend(out, Image.new("RGB", (W, H), (255, 255, 255)), fl * 0.55)
    return out


def tr_whip(A, B, p, P):
    dirn = P.get("dir", "left")
    q = e_io(p)
    horiz = dirn in ("left", "right")
    sign = -1 if dirn in ("left", "up") else 1
    size = W if horiz else H
    off = q * size
    canvas = Image.new("RGB", (W, H))
    if horiz:
        canvas.paste(A, (int(sign * off), 0))
        canvas.paste(B, (int(sign * off - sign * size), 0))
    else:
        canvas.paste(A, (0, int(sign * off)))
        canvas.paste(B, (0, int(sign * off - sign * size)))
    k = math.sin(p * math.pi) ** 1.5 * size * 0.22
    return motion_blur(canvas, k, "x" if horiz else "y")


def tr_push(A, B, p, P):
    """B slides in pushing A away, with a shadow seam (no blur)."""
    dirn = P.get("dir", "left")
    q = e_out(p) if P.get("ease", "out") == "out" else e_io(p)
    horiz = dirn in ("left", "right")
    sign = -1 if dirn in ("left", "up") else 1
    size = W if horiz else H
    off = q * size
    canvas = Image.new("RGB", (W, H))
    da = A.point(lambda v: int(v * (1 - 0.35 * q)))
    if horiz:
        canvas.paste(da, (int(sign * off * 0.35), 0))
        bx = int(sign * off - sign * size)
        shadow = Image.new("L", (W, H), 0)
        sd_ = ImageDraw.Draw(shadow)
        edge = bx + (W if sign < 0 else 0)
        sd_.rectangle([edge - sd(40), 0, edge + sd(40), H], fill=150)
        canvas.paste((0, 0, 0), (0, 0), shadow.filter(ImageFilter.GaussianBlur(sd(30))))
        canvas.paste(B, (bx, 0))
    else:
        canvas.paste(da, (0, int(sign * off * 0.35)))
        canvas.paste(B, (0, int(sign * off - sign * size)))
    return canvas


def tr_tear(A, B, p, P):
    key = ("tear_mask", P.get("seed", 5), W, H, P.get("dir", "vertical"))
    vertical = P.get("dir", "vertical") == "vertical"
    if key not in CACHE:
        r = random.Random(P.get("seed", 5))
        pts, v = [], 0.0
        n = 60
        for i in range(n + 1):
            v = clamp(v + r.uniform(-1, 1) * 0.5, -1, 1)
            j = v * sd(60) + r.uniform(-1, 1) * sd(14)
            if vertical:
                pts.append((W / 2 + j, H * i / n))
            else:
                pts.append((W * i / n, H / 2 + j))
        poly = ([(0, 0)] + pts + [(0, H)]) if vertical else ([(0, 0)] + pts + [(W, 0)])
        m1 = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m1).polygon(poly, fill=255)
        m2 = Image.eval(m1, lambda v: 255 - v)
        k = max(3, int(sd(13)) | 1)
        rim1 = m1.filter(ImageFilter.MaxFilter(k))
        rim2 = m2.filter(ImageFilter.MaxFilter(k))
        CACHE[key] = (m1, m2, rim1, rim2)
    m1, m2, rim1, rim2 = CACHE[key]
    q = e_in(p) if P.get("ease", "in") == "in" else e_io(p)
    base = affine_zoom(B, lerp(1.12, 1, e_out(p)), W / 2, H / 2)
    out = base.copy()
    white = Image.new("RGB", (W, H), (248, 246, 240))
    for side, (m, rim) in enumerate(((m1, rim1), (m2, rim2))):
        piece = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        piece.paste(white, (0, 0), rim)
        piece.paste(A, (0, 0), m)
        sgn = -1 if side == 0 else 1
        ang = sgn * 9 * q
        dx = sgn * q * W * 0.75 if vertical else 0
        dy = 0 if vertical else sgn * q * H * 0.6
        if vertical:
            dy = q * sd(120)
        piece = piece.rotate(-ang, RS.BICUBIC, center=(W / 2, H if vertical else H / 2))
        shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        shadow.putalpha(piece.getchannel("A").filter(ImageFilter.GaussianBlur(sd(14))).point(lambda v: int(v * 0.5)))
        out.paste(shadow, (int(dx + sd(10)), int(dy + sd(18))), shadow)
        out.paste(piece, (int(dx), int(dy)), piece)
    return out


def tr_punch(A, B, p, P):
    fx, fy = sd(P.get("x", DW / 2)), sd(P.get("y", DH / 2))
    q = e_in(p) if p < 0.4 else lerp(e_in(0.4), 1, e_io((p - 0.4) / 0.6))
    rmax = math.hypot(max(fx, W - fx), max(fy, H - fy)) * 1.25
    r = q * rmax
    a = affine_zoom(A, 1 + 0.18 * p, fx, fy)
    if r < 2:
        return a
    b = affine_zoom(B, lerp(1.35, 1, e_out(p)), fx, fy)
    hole = Image.new("L", (W, H), 0)
    ImageDraw.Draw(hole).polygon(ragged_circle(fx, fy, r, P.get("seed", 9)), fill=255)
    rim = Image.new("L", (W, H), 0)
    ImageDraw.Draw(rim).polygon(ragged_circle(fx, fy, r + sd(18) + r * 0.04, P.get("seed", 9) + 1, rough=0.09), fill=255)
    # inner shadow on B near the edge
    inner = hole.filter(ImageFilter.GaussianBlur(sd(22)))
    shadow_amt = Image.eval(inner, lambda v: int((255 - v) * 0.65))
    b = Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), b, Image.composite(shadow_amt, Image.new("L", (W, H), 0), hole))
    out = a.copy()
    out.paste((247, 245, 238), (0, 0), rim)
    out.paste(b, (0, 0), hole)
    return out


def tr_paper_slide(A, B, p, P):
    dirn = P.get("dir", "up")
    q = e_out(p)
    out = Image.blend(A, Image.new("RGB", (W, H), (0, 0, 0)), 0.35 * q)
    rot = (1 - q) * P.get("rot", -7)
    dx, dy = {"up": (0, H * 1.05), "down": (0, -H * 1.05), "left": (W * 1.05, 0), "right": (-W * 1.05, 0)}[dirn]
    sheet = B.convert("RGBA")
    if abs(rot) > 0.05:
        sheet = sheet.rotate(rot, RS.BICUBIC, expand=True)
    px = int((1 - q) * dx - (sheet.width - W) / 2)
    py = int((1 - q) * dy - (sheet.height - H) / 2)
    shadow = Image.new("RGBA", sheet.size, (0, 0, 0, 0))
    shadow.putalpha(sheet.getchannel("A").filter(ImageFilter.GaussianBlur(sd(20))).point(lambda v: int(v * 0.55)))
    out.paste(shadow, (px + int(sd(10)), py + int(sd(24))), shadow)
    out.paste(sheet, (px, py), sheet)
    return out


def tr_dip(A, B, p, P):
    col = rgba(P.get("color", "charcoal"))[:3]
    solid = Image.new("RGB", (W, H), col)
    if p < 0.5:
        return Image.blend(A, solid, e_in(p * 2))
    return Image.blend(solid, affine_zoom(B, lerp(1.08, 1, e_out((p - .5) * 2)), W / 2, H / 2), e_out((p - 0.5) * 2))


def tr_flash(A, B, p, P):
    white = Image.new("RGB", (W, H), rgba(P.get("color", "white"))[:3])
    if p < 0.5:
        return Image.blend(A, white, e_in(p * 2))
    return Image.blend(white, B, e_out((p - 0.5) * 2))


def tr_shatter(A, B, p, P):
    cols, rows = P.get("cols", 5), P.get("rows", 8)
    out = affine_zoom(B, lerp(1.18, 1, e_out(p)), W / 2, H / 2)
    r = random.Random(P.get("seed", 3))
    tw, th = W / cols, H / rows
    q = e_in(p)
    for j in range(rows):
        for i in range(cols):
            x0, y0 = int(i * tw), int(j * th)
            tile = A.crop((x0, y0, int(x0 + tw) + 1, int(y0 + th) + 1)).convert("RGBA")
            cx, cy = x0 + tw / 2, y0 + th / 2
            vx, vy = (cx - W / 2) / W, (cy - H / 2) / H
            delay = r.uniform(0, 0.25)
            k = clamp((q - delay) / (1 - delay)) if q > delay else 0
            if k <= 0:
                out.paste(tile, (x0, y0), tile)
                continue
            sc = 1 + k * r.uniform(1.5, 3.2)
            ang = r.uniform(-1, 1) * 140 * k
            px = cx + vx * k * W * r.uniform(1.5, 2.5)
            py = cy + vy * k * H * r.uniform(1.5, 2.5) + k * k * sd(400)
            place(out, tile, px, py, sc, ang, clamp(1 - k * 0.6), blur=k * sd(6))
    return out


def tr_flip(A, B, p, P):
    """page turn: A folds away around its left edge, revealing B."""
    q = e_io(p)
    out = affine_zoom(B, lerp(1.06, 1, e_out(p)), W / 2, H / 2)
    w = int(W * math.cos(q * math.pi / 2))
    if w < 2:
        return out
    page = A.resize((w, H), RS.BILINEAR)
    shade = np.linspace(1.0, 1.0 - 0.6 * q, w, dtype=np.float32)[None, :, None]
    page = to_img(np_img(page) * shade)
    sh = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh).rectangle([0, 0, w + sd(30) * q, H], fill=int(140 * q))
    out.paste((0, 0, 0), (0, 0), sh.filter(ImageFilter.GaussianBlur(sd(25))))
    out.paste(page, (0, 0))
    return out


def tr_spin(A, B, p, P):
    ang = P.get("angle", 25)
    if p < 0.5:
        q = e_in(p * 2)
        return radial_zoom(affine_zoom(A, 1, W / 2, H / 2, rot=ang * q), 1 + 1.5 * q, W / 2, H / 2, q)
    q = e_out((p - 0.5) * 2)
    return radial_zoom(affine_zoom(B, 1, W / 2, H / 2, rot=-ang * (1 - q)), lerp(1.8, 1, q), W / 2, H / 2, 1 - q)


TRANSITIONS = {"zoom_through": tr_zoom_through, "whip": tr_whip, "push": tr_push, "tear": tr_tear,
               "punch_hole": tr_punch, "paper_slide": tr_paper_slide, "dip": tr_dip,
               "flash": tr_flash, "shatter": tr_shatter, "flip": tr_flip, "spin": tr_spin}
TR_DUR = {"zoom_through": 0.55, "whip": 0.4, "push": 0.5, "tear": 0.7, "punch_hole": 0.7,
          "paper_slide": 0.55, "dip": 0.6, "flash": 0.3, "shatter": 0.8, "flip": 0.6, "spin": 0.5, "cut": 0}


def transition_of(si):
    tr = SCENES[si].get("transition", {"type": "cut"} if si == 0 else {"type": "whip"})
    if isinstance(tr, str):
        tr = {"type": tr}
    d = tr.get("dur", TR_DUR.get(tr.get("type", "cut"), 0.5))
    return tr, d


# ------------------------------------------------------------- post / grain ---
def post_fx(img, frame_idx):
    grain = SPEC.get("grain", 0.06)
    vig = SPEC.get("vignette", 0.22)
    if grain <= 0 and vig <= 0:
        return img
    key = ("post", W, H)
    if key not in CACHE:
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        dd = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / 1.414
        v = (1 - vig * np.clip(dd, 0, 1) ** 2.2)[..., None]
        rng = np.random.default_rng(4)
        gr = [(rng.normal(0, 255 * grain * 0.5, (H // 2, W // 2))).astype(np.float32) for _ in range(6)]
        gr = [np.asarray(Image.fromarray(g).resize((W, H), RS.NEAREST))[..., None] for g in gr]
        CACHE[key] = (v, gr)
    v, gr = CACHE[key]
    a = np_img(img) * v + gr[frame_idx % len(gr)]
    return to_img(a)


# ------------------------------------------------------------- timeline ---
def scene_at(g):
    i = 0
    for k, s in enumerate(STARTS):
        if g >= s:
            i = k
    return i


def frame_image(fi):
    g = fi / FPS
    i = scene_at(g)
    # transition into the next scene?
    if i + 1 < len(SCENES):
        tr, d = transition_of(i + 1)
        if d > 0 and g >= STARTS[i + 1] - d / 2:
            return post_fx(do_transition(i, i + 1, g, tr, d), fi)
    if i > 0:
        tr, d = transition_of(i)
        if d > 0 and g < STARTS[i] + d / 2:
            return post_fx(do_transition(i - 1, i, g, tr, d), fi)
    return post_fx(render_scene(i, g - STARTS[i]), fi)


def do_transition(a, b, g, tr, d):
    p = clamp((g - (STARTS[b] - d / 2)) / d)
    fn = TRANSITIONS.get(tr.get("type"))
    A = render_scene(a, g - STARTS[a])
    B = render_scene(b, max(0.0, g - STARTS[b]))
    if fn is None:
        return B if p >= 0.5 else A
    return fn(A, B, p, tr)


# ---------------------------------------------------------------- audio ---
SR = 44100


def _bandnoise(n, lo, hi, rng):
    x = rng.normal(0, 1, n)
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    X[(f < lo) | (f > hi)] = 0
    y = np.fft.irfft(X, n)
    return y / (np.abs(y).max() + 1e-9)


def sfx(kind, length, rng):
    n = int(SR * length)
    t = np.arange(n) / SR
    if kind == "whoosh":
        env = np.sin(np.pi * np.clip(t / length, 0, 1)) ** 2
        lo = _bandnoise(n, 200, 900, rng); hi = _bandnoise(n, 1200, 5000, rng)
        mix = np.clip(t / length, 0, 1)
        return (lo * (1 - mix) + hi * mix) * env * 0.55
    if kind == "boom":
        f = 70 * np.exp(-t * 3) + 38
        ph = 2 * np.pi * np.cumsum(f) / SR
        return (np.sin(ph) * np.exp(-t * 4.5) + _bandnoise(n, 30, 300, rng) * np.exp(-t * 12) * 0.5) * 0.9
    if kind == "thud":
        f = 110 * np.exp(-t * 18) + 55
        ph = 2 * np.pi * np.cumsum(f) / SR
        click = _bandnoise(n, 1500, 7000, rng) * np.exp(-t * 90) * 0.35
        return (np.sin(ph) * np.exp(-t * 14) + click) * 0.85
    if kind == "pop":
        f = 520 + 600 * np.clip(t / 0.05, 0, 1)
        ph = 2 * np.pi * np.cumsum(f) / SR
        return np.sin(ph) * np.exp(-t * 45) * 0.35
    if kind == "tick":
        return _bandnoise(n, 2500, 9000, rng) * np.exp(-t * 300) * 0.18
    if kind == "paper":
        crinkle = (rng.random(n) < 0.004).astype(float)
        crinkle = np.convolve(crinkle, np.exp(-np.arange(200) / 30), "same")
        return _bandnoise(n, 1800, 8000, rng) * (0.25 + crinkle) * np.sin(np.pi * np.clip(t / length, 0, 1)) * 0.45
    if kind == "rip":
        am = np.abs(np.sin(2 * np.pi * (40 + 30 * rng.random()) * t)) ** 3
        return _bandnoise(n, 900, 6000, rng) * (0.4 + am) * np.sin(np.pi * np.clip(t / length, 0, 1)) ** 0.5 * 0.5
    if kind == "marker":
        return _bandnoise(n, 2500, 7000, rng) * (0.6 + 0.4 * np.sin(2 * np.pi * 9 * t)) * np.sin(np.pi * np.clip(t / length, 0, 1)) * 0.16
    return np.zeros(n)


def sfx_events():
    ev = []
    for si, sc in enumerate(SCENES):
        if si > 0:
            tr, d = transition_of(si)
            typ = tr.get("type", "cut")
            t0 = STARTS[si] - d / 2
            if typ in ("zoom_through", "spin"):
                ev += [(t0, "whoosh", d * 0.6, 0.9), (STARTS[si] + d * 0.05, "boom", 1.2, 0.8)]
            elif typ in ("whip", "push", "paper_slide", "flash", "flip"):
                ev.append((t0, "whoosh", max(0.3, d), 0.8))
                if typ in ("paper_slide", "flip"):
                    ev.append((t0, "paper", d, 0.6))
            elif typ == "tear":
                ev.append((t0, "rip", d, 1.0))
            elif typ == "punch_hole":
                ev += [(t0, "thud", 0.4, 0.9), (t0 + 0.05, "rip", d * 0.8, 0.7)]
            elif typ == "shatter":
                ev += [(t0, "boom", 1.0, 0.6), (t0, "paper", d + 0.4, 1.0)]
            elif typ == "dip":
                ev.append((STARTS[si], "boom", 1.4, 0.5))
        for L in sc.get("layers", []):
            at, name, d = layer_times(L)
            T = STARTS[si] + at
            typ = L.get("type", "text")
            if L.get("sfx") is False:
                continue
            if name == "slam" or typ == "stamp":
                ev.append((T + d, "thud", 0.35, 1.0))
            elif name == "drop":
                ev += [(T, "whoosh", 0.3, 0.35), (T + d * 0.7, "paper", 0.25, 0.7)]
            elif name in ("pop", "zoom", "spin"):
                ev.append((T, "pop", 0.12, 0.8))
            elif name.startswith("slide"):
                ev.append((T, "whoosh", 0.35, 0.5))
            elif name == "type":
                n = len(L.get("text", ""))
                for k in range(n):
                    ev.append((T + d * k / max(1, n), "tick", 0.03, 1.0))
            elif name == "letters":
                ev.append((T + 0.2, "paper", 0.4, 0.7))
            elif name == "assemble":
                ev += [(T, "paper", d, 0.9), (T + d * 0.7, "thud", 0.3, 0.6)]
            if typ in ("mark", "arrow"):
                ev.append((T, "marker", d, 1.0))
            if typ == "scraps":
                ev.append((T, "paper", L.get("dur", 1.8) * 0.7, 1.0))
            if typ in LAYER_SFX:
                kind, ln, gain = LAYER_SFX[typ]
                ev.append((T, kind, ln or max(0.1, d), gain))
            if typ == "counter":
                c = L.get("count", {})
                cd = c.get("dur", 1.2)
                for k in range(int(cd * 14)):
                    ev.append((T + c.get("delay", 0) + cd * (1 - (1 - k / (cd * 14)) ** 0.5), "tick", 0.03, 0.7))
        for e in sc.get("sfx", []):     # manual: {"at":1.2,"kind":"boom","len":1,"gain":1}
            ev.append((STARTS[si] + e["at"], e["kind"], e.get("len", 0.6), e.get("gain", 1.0)))
    return ev


def decode_audio(path, ff):
    p = path if os.path.isabs(path) else os.path.join(SPEC_DIR, path)
    raw = subprocess.run([ff, "-v", "error", "-i", p, "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).astype(np.float64)


def build_audio(path_wav, ff):
    au = SPEC.get("audio", {})
    n = int(TOTAL * SR) + SR
    mix = np.zeros((n, 2))
    if au.get("sfx", True):
        rng = np.random.default_rng(7)
        bus = np.zeros(n)
        for t0, kind, length, gain in sfx_events():
            s = sfx(kind, length, rng) * gain
            i0 = int(max(0, t0) * SR)
            i1 = min(n, i0 + len(s))
            bus[i0:i1] += s[:i1 - i0]
        mix += bus[:, None] * au.get("sfx_gain", 0.55)
    voice = None
    if au.get("voice"):
        voice = decode_audio(au["voice"], ff)
        off = int(au.get("voice_at", 0) * SR)
        m = min(n - off, len(voice))
        mix[off:off + m] += voice[:m] * au.get("voice_gain", 1.0)
        if len(voice) + off > n:
            print(f"[paper-motion] voice is longer than the video ({(len(voice) + off) / SR:.1f}s vs {TOTAL:.1f}s): add scene time", file=sys.stderr)
    if au.get("music"):
        mus = decode_audio(au["music"], ff)
        if len(mus) < n:
            mus = np.tile(mus, (n // len(mus) + 1, 1))
        mus = mus[:n] * au.get("music_gain", 0.35 if voice is not None else 0.8)
        fade = int(SR * 1.5)
        mus[-fade:] *= np.linspace(1, 0, fade)[:, None]
        mix += mus
    pk = np.abs(mix).max()
    if pk > 0:
        mix *= 0.89 / pk
    mix = mix[:int(TOTAL * SR)]
    with wave.open(path_wav, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((mix * 32767).astype(np.int16).tobytes())


# ------------------------------------------------------------------ main ---
def find_ffmpeg():
    for c in (os.environ.get("FFMPEG"), shutil.which("ffmpeg")):
        if c and os.path.exists(c):
            return c
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


_W_ARGS = None


def _winit(spec_path, scale):
    load_spec(spec_path, scale)


def _wframe(fi):
    return frame_image(fi).tobytes()


def doctor():
    import PIL
    from PIL import features
    print("python   ", sys.version.split()[0])
    print("pillow   ", PIL.__version__, "(raqm/complex scripts: %s)" % features.check("raqm"))
    print("numpy    ", np.__version__)
    print("ffmpeg   ", find_ffmpeg() or "MISSING - install ffmpeg or `pip install imageio-ffmpeg`")
    global SPEC_DIR
    for k in FONT_FILES:
        print(f"font {k:13s}", font_path(k) or "MISSING")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec", nargs="?")
    ap.add_argument("-o", "--out")
    ap.add_argument("--preview", action="store_true", help="half resolution")
    ap.add_argument("--scale", type=float)
    ap.add_argument("--stills", help="comma-separated times (s) to export as PNG")
    ap.add_argument("--sheet", action="store_true", help="contact sheet every --step seconds")
    ap.add_argument("--step", type=float, default=0.5)
    ap.add_argument("--start", type=float, default=0)
    ap.add_argument("--end", type=float)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--crf", type=int, default=19)
    ap.add_argument("--maxrate", default="14M", help="bitrate cap (grain is costly to encode)")
    ap.add_argument("--doctor", action="store_true")
    a = ap.parse_args()
    if a.doctor:
        doctor(); return
    if not a.spec:
        ap.error("spec required")
    scale = a.scale or (0.5 if a.preview else None)
    if a.sheet and not a.scale:
        scale = 0.25
    load_spec(a.spec, scale)
    base = os.path.splitext(os.path.abspath(a.spec))[0]

    if a.stills:
        outdir = a.out or base + "_stills"
        os.makedirs(outdir, exist_ok=True)
        for ts in a.stills.split(","):
            fi = int(round(float(ts) * FPS))
            p = os.path.join(outdir, f"still_{float(ts):06.2f}.png")
            frame_image(fi).save(p)
            print(p)
        return
    if a.sheet:
        times = np.arange(a.start, a.end or TOTAL, a.step)
        frames = [frame_image(int(round(t * FPS))) for t in times]
        cols = 10
        rows = math.ceil(len(frames) / cols)
        sheet = Image.new("RGB", (cols * W, rows * H), (0, 0, 0))
        dr = ImageDraw.Draw(sheet)
        ft = get_font("mono", max(12, W // 12))
        for k, (fr, t) in enumerate(zip(frames, times)):
            x, y = (k % cols) * W, (k // cols) * H
            sheet.paste(fr, (x, y))
            dr.rectangle([x, y, x + W // 2.2, y + W // 9], fill=(0, 0, 0))
            dr.text((x + 4, y + 2), f"{t:.1f}s", fill=(255, 230, 0), font=ft)
        p = a.out or base + "_sheet.jpg"
        sheet.save(p, quality=88)
        print(p)
        return

    ff = find_ffmpeg()
    if not ff:
        sys.exit("ffmpeg not found: install it, set $FFMPEG, or `pip install imageio-ffmpeg`")
    out = a.out or base + ".mp4"
    f0 = int(a.start * FPS)
    f1 = int((a.end if a.end is not None else TOTAL) * FPS)
    wav = None
    if not a.no_audio:
        wav = base + "_audio.wav"
        build_audio(wav, ff)
    cmd = [ff, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-"]
    if wav:
        cmd += ["-ss", str(a.start), "-i", wav]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(a.crf), "-maxrate", a.maxrate,
            "-bufsize", "2M" if a.maxrate.endswith("k") else str(int(a.maxrate.rstrip("M")) * 2) + "M",
            "-pix_fmt", "yuv420p"]
    if wav:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd += ["-movflags", "+faststart", out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = f1 - f0
    print(f"[paper-motion] {W}x{H} {FPS}fps  {n} frames  {TOTAL:.1f}s  workers={a.workers}")
    import time
    t0 = time.time()
    if a.workers > 1:
        import multiprocessing as mp
        ctx = mp.get_context("spawn")
        with ctx.Pool(a.workers, initializer=_winit, initargs=(os.path.abspath(a.spec), scale)) as pool:
            for k, buf in enumerate(pool.imap(_wframe, range(f0, f1), chunksize=2)):
                proc.stdin.write(buf)
                if k % (FPS * 2) == 0:
                    print(f"  {k}/{n}  {time.time() - t0:.0f}s", flush=True)
    else:
        for k, fi in enumerate(range(f0, f1)):
            proc.stdin.write(frame_image(fi).tobytes())
            if k % (FPS * 2) == 0:
                print(f"  {k}/{n}  {time.time() - t0:.0f}s", flush=True)
    proc.stdin.close()
    proc.wait()
    if wav and os.path.exists(wav) and not SPEC.get("keep_audio"):
        os.remove(wav)
    print(f"[paper-motion] done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
