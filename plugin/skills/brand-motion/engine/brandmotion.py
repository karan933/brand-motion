#!/usr/bin/env python3
"""
brand-motion: bold "agency poster" motion graphics in code, in the look of modern
creative-studio campaigns. Near-black and off-white poster scenes alternate; huge
condensed uppercase headlines rise out of line masks with one word in a neon accent
(lime by default); a small brand mark sits top-left, a short line of copy and a round
arrow button sit low; and a hero object anchors each poster, drawn as shaded solids
in code: chess pieces, a megaphone, puzzle pieces that snap together, a laptop whose
lid opens onto a live dashboard, a phone, beveled icon tiles, lightning bolts, a stone
plinth, a giant letter. Glowing ribbons and rings draw themselves on, charts and
numbers count up, and the camera pushes and punches in. Transitions: an accent wipe,
stripes, an iris, a split, plus the saas-motion and paper-motion set. The finale can
pull back from the last poster to reveal every poster of the film as a 3x3 grid.

    python brandmotion.py spec.json -o out.mp4        # full render
    python brandmotion.py spec.json --preview -o p.mp4
    python brandmotion.py spec.json --stills 1.2,4.5  # PNG stills
    python brandmotion.py spec.json --sheet           # contact sheet
    python brandmotion.py --doctor

Built on saas-motion (saasmotion.py) and paper-motion (motion.py): their layers and
transitions also work here. See ../reference/SPEC.md for the format.
"""
import math
import os
import re
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import saasmotion as S  # noqa: E402
from saasmotion import M, kf, col, cache_get, put, simple, native, NATIVE, to_screen, camera  # noqa: E402
from motion import RS, clamp, lerp, e_out, e_in, e_io, e_back  # noqa: E402

# ------------------------------------------------------------- palette ---
M.PALETTE.update({
    "bm_dark": "#0c0d0d", "bm_dark2": "#17191a", "bm_dark3": "#24272a", "bm_paper": "#efefea",
    "bm_paper2": "#e2e2dc", "bm_ink": "#0b0c0c", "bm_grey": "#8b9094", "bm_white": "#f5f5f0",
    "lime": "#c6f03a", "acid": "#d8ff3d", "volt": "#b7ff00", "cyan": "#38e1ff", "coral": "#ff5a4e",
    "violet": "#8b5cff", "amber2": "#ffb020", "magenta": "#ff3d9a",
})
M.THEMES["brand"] = {"bg": "bm_dark", "ink": "bm_white", "tape": "lime", "accent": "lime", "mark": "lime",
                     "label": "bm_ink"}


def accent():
    return M.SPEC.get("accent", "lime")


def dark_scene(si):
    bg = M.SCENES[si].get("bg", {})
    return not (isinstance(bg, dict) and bg.get("kind") == "light")


def acc_for(si, name=None):
    """the accent as text colour: a little deeper on light scenes so it still reads."""
    c = col(name or accent())
    if dark_scene(si) or M.SPEC.get("accent_on_light") == "same":
        return c
    if M.SPEC.get("accent_on_light"):
        return col(M.SPEC["accent_on_light"])
    return (int(c[0] * 0.78), int(c[1] * 0.84), int(c[2] * 0.6), 255)


def ink_for(si):
    return "bm_white" if dark_scene(si) else "bm_ink"


# --------------------------------------------------------------- fonts ---
_VF = {}


def vfont(px, wght=800, wdth=66):
    """condensed display face: Archivo (bundled, variable) -> Bahnschrift -> Impact -> UI black."""
    px = max(6, int(round(px)))
    key = (px, int(wght), int(wdth))
    if key in _VF:
        return _VF[key]
    if len(_VF) > 400:
        _VF.clear()
    idx = M.font_index()
    f = None
    custom = M.SPEC.get("font")
    if custom:
        p = M.font_path(custom)
        if p:
            f = ImageFont.truetype(p, px)
            try:
                f.set_variation_by_axes([wght, wdth])
            except Exception:
                pass
    if f is None and "archivo.ttf" in idx:
        f = ImageFont.truetype(idx["archivo.ttf"], px)
        try:
            f.set_variation_by_axes([wght, wdth])
        except Exception:
            pass
    if f is None and "bahnschrift.ttf" in idx:
        f = ImageFont.truetype(idx["bahnschrift.ttf"], px)
        try:
            f.set_variation_by_axes([min(700, wght), max(75, min(100, wdth))])
        except Exception:
            pass
    if f is None:
        for name in (["impact.ttf", "anton-regular.ttf", "oswald-bold.ttf"] if wdth < 90 else []):
            if name in idx:
                f = ImageFont.truetype(idx[name], px)
                break
    if f is None:
        f = M.get_font("ui_black" if wght >= 700 else "ui_regular", px)
    _VF[key] = f
    return f


def tlen(f, s, track=0.0):
    if not s:
        return 0.0
    return f.getlength(s) + track * max(0, len(s) - 1)


def dtext(d, xy, s, f, fill, track=0.0):
    if not track:
        d.text(xy, s, font=f, fill=fill)
        return
    x, y = xy
    for ch in s:
        d.text((x, y), ch, font=f, fill=fill)
        x += f.getlength(ch) + track


# ------------------------------------------------------------ shading ---
LIGHT = np.array([-0.55, -0.62, 0.56], np.float32)
LIGHT /= np.linalg.norm(LIGHT)
HALF = LIGHT + np.array([0, 0, 1], np.float32)
HALF /= np.linalg.norm(HALF)


def shade(nx, ny, nz, base, gloss=0.5, amb=0.22, shin=28, rim=0.18, face=None):
    """normals (arrays) -> RGB float array."""
    ln = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
    nx, ny, nz = nx / ln, ny / ln, nz / ln
    diff = np.clip(nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2], 0, 1)
    spec = np.clip(nx * HALF[0] + ny * HALF[1] + nz * HALF[2], 0, 1) ** shin
    rimv = np.clip(1 - nz, 0, 1) ** 3 * np.clip(nx * 0.7 + 0.3, 0, 1)
    b = np.array(col(base)[:3], np.float32)
    lum = amb + (1 - amb) * diff
    if face:   # a face pointing at the camera comes out at this brightness
        lum = lum / (amb + (1 - amb) * LIGHT[2]) * face
    out = b[None, None, :] * lum[..., None] + (255 * gloss * spec)[..., None] + (255 * rim * rimv)[..., None]
    return np.clip(out, 0, 255)


def lathe(profile, height, base, gloss=0.5, ss=2, amb=0.22, shin=28):
    """solid of revolution. profile: [(y 0..1, r as a fraction of height)], top to bottom."""
    H = max(4, int(height * ss))
    ys = np.linspace(0, 1, H)
    r = np.interp(ys, [p[0] for p in profile], [p[1] for p in profile]) * height * ss
    Wd = int(2 * r.max()) + 6
    cx = Wd / 2
    dr = np.gradient(r)
    xx = np.arange(Wd, dtype=np.float32)[None, :] - cx + 0.5
    R = np.maximum(r[:, None], 1e-3)
    u = np.clip(xx / R, -1, 1)
    s = np.sqrt(np.clip(1 - u * u, 0, 1))
    rgb = shade(u, -np.repeat(dr[:, None], Wd, 1), s, base, gloss, amb, shin, face=0.9)
    a = np.clip(r[:, None] - np.abs(xx) + 0.5, 0, 1) * 255
    img = Image.fromarray(np.dstack([rgb, a]).astype(np.uint8), "RGBA")
    return img.resize((max(1, Wd // ss), max(1, H // ss)), RS.LANCZOS)


def solid(mask, base, depth=10, gloss=0.45, amb=0.24, shin=30, flat=0.0):
    """beveled solid from an L mask (any size)."""
    m = np.asarray(mask, np.float32) / 255
    h = np.asarray(mask.filter(ImageFilter.GaussianBlur(max(1, depth))), np.float32) / 255
    if flat:
        h = np.minimum(h, 1 - flat) / (1 - flat)
    gy, gx = np.gradient(h)
    k = depth * 2.2
    rgb = shade(-gx * k, -gy * k, np.ones_like(h), base, gloss, amb, shin, rim=0.08, face=0.94)
    return Image.fromarray(np.dstack([rgb, m * 255]).astype(np.uint8), "RGBA")


def ground_shadow(w, h, alpha=0.55, blur=None):
    blur = blur or max(2, h * 0.35)
    pad = int(blur * 2.5)
    im = Image.new("L", (int(w) + 2 * pad, int(h) + 2 * pad), 0)
    ImageDraw.Draw(im).ellipse([pad, pad, pad + w, pad + h], fill=int(255 * alpha))
    im = im.filter(ImageFilter.GaussianBlur(blur))
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.putalpha(im)
    return out


def supersample(w, h, ss=3):
    im = Image.new("L", (max(1, int(w * ss)), max(1, int(h * ss))), 0)
    return im, ImageDraw.Draw(im)


def down(im, w, h):
    return im.resize((max(1, int(round(w))), max(1, int(round(h)))), RS.LANCZOS)


# --------------------------------------------------- headline text block ---
MARK = re.compile(r"\[([^\]|]+)(?:\|([^\]]+))?\]")
STYLES = {
    "title": dict(size=150, wght=820, wdth=64, case="upper", lh=0.9, track=0, anim="mask", stagger=0.09, adur=0.55),
    "copy": dict(size=34, wght=480, wdth=100, case=None, lh=1.32, track=0, anim="lines", stagger=0.07, adur=0.5),
    "kicker": dict(size=26, wght=700, wdth=100, case="upper", lh=1.3, track=3, anim="lines", stagger=0.06,
                   adur=0.45),
}


def parse_line(line):
    out, pos = [], 0
    for m in MARK.finditer(line):
        if m.start() > pos:
            out.append((line[pos:m.start()], None))
        out.append((m.group(1), m.group(2) or "@"))
        pos = m.end()
    if pos < len(line):
        out.append((line[pos:], None))
    return out


def tb_opts(L):
    o = dict(STYLES[L.get("type", "title")])
    for k in ("size", "wght", "wdth", "case", "lh", "track", "stagger", "adur"):
        if k in L:
            o[k] = L[k]
    if "weight" in L:
        o["wght"] = L["weight"]
    if "width" in L and L.get("type") in ("title", "copy", "kicker"):
        o["wdth"] = L["width"]
    return o


def tb_lines(L):
    o = tb_opts(L)
    lines = [parse_line(x) for x in str(L.get("text", "")).split("\n")]
    if o["case"] == "upper":
        lines = [[(t.upper(), a) for t, a in ln] for ln in lines]
    return lines, o


def tb_line_sprite(L, i, k, si):
    lines, o = tb_lines(L)
    segs = lines[i]
    f = vfont(o["size"] * k, o["wght"], o["wdth"])
    track = o["track"] * k
    base_c = col(L.get("color", ink_for(si)))
    acc_name = L.get("accent", accent())
    style = L.get("accent_style", "color")
    w = sum(tlen(f, s, track) for s, _ in segs) + track * max(0, len(segs) - 1)
    asc, dsc = f.getmetrics()
    lh = o["size"] * o["lh"] * k
    h = int(max(lh, asc + dsc * 0.4)) + 4
    pad = int(o["size"] * 0.12 * k) if style == "box" else 2
    im = Image.new("RGBA", (int(w) + 2 * pad + 4, h + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x = pad
    top = pad + (h - (asc + dsc * 0.25)) / 2 - dsc * 0.1
    for s, a in segs:
        sw = tlen(f, s, track)
        c = base_c
        if a:
            ac = acc_for(si, acc_name) if a == "@" else col(a)
            if style == "box":
                ac = col(acc_name) if a == "@" else ac
                bx0 = x - pad * 0.5
                d.rectangle([bx0, pad * 0.3, x + sw + pad * 0.5, h + pad * 1.6], fill=ac)
                c = col(L.get("box_text", "bm_ink"))
            else:
                c = ac
        dtext(d, (x, top), s, f, c, track)
        x += sw + track
    return im, lh


def tb_layout(L, k, si):
    lines, o = tb_lines(L)
    sprites = [tb_line_sprite(L, i, k, si) for i in range(len(lines))]
    return sprites, o


@native("title", anim="mask")
def draw_textblock(canvas, L, st, key):
    si = key[0]
    kq = S.kq_of(st["k"])
    sprites, o = cache_get((key, kq, "tb"), lambda: tb_layout(L, kq, si))
    s = st["k"] / kq * st["scale"]
    t = st["t"] - st["at"]
    anim = L.get("anim", o["anim"])
    al = L.get("align", "left")
    order = list(range(len(sprites)))
    if L.get("from") == "bottom":
        order = order[::-1]
    y = st["y"]
    maxw = max(sp.width for sp, _ in sprites) if sprites else 0
    for i, (sp, lh) in enumerate(sprites):
        rank = order.index(i)
        p = clamp((t - rank * o["stagger"]) / max(0.01, o["adur"]))
        if anim == "none":
            p = 1.0
        if p <= 0:
            y += lh * s
            continue
        if al == "center":
            x = st["x"] - sp.width * s / 2
        elif al == "right":
            x = st["x"] - sp.width * s
        else:
            x = st["x"]
        q = 1 - (1 - p) ** 4
        a = st["alpha"]
        if anim == "mask":
            hh = sp.height
            shift = (1 - q) * hh * 1.05
            vis = int(hh - shift)
            if vis > 0:
                spr = sp.crop((0, 0, sp.width, vis))
                put(canvas, spr, 0, 0, x, y + shift * s, s, a, st["blur"], 0, 1.0, st["sx"])
        elif anim == "slam":
            sc = lerp(1.6, 1.0, e_out(p))
            put(canvas, sp, sp.width / 2, sp.height / 2, x + sp.width * s / 2, y + sp.height * s / 2,
                s * sc, a * clamp(p * 3), st["blur"] + (1 - p) * 14 * st["k"], 0)
        elif anim == "slide":
            put(canvas, sp, 0, 0, x - (1 - q) * 160 * st["k"], y, s, a * clamp(p * 2), st["blur"] + (1 - q) * 8 * st["k"], 0)
        elif anim == "type":
            put(canvas, sp, 0, 0, x, y, s, a, st["blur"], 0, max(0.001, p), st["sx"])
        else:  # "lines": soft rise + fade
            put(canvas, sp, 0, 0, x, y + (1 - q) * 28 * st["k"], s, a * clamp(p * 1.8),
                st["blur"] + (1 - q) * 5 * st["k"], 0)
        y += lh * s
    if L.get("underline") and sprites:
        p = clamp((t - len(sprites) * o["stagger"] - 0.1) / 0.4)
        if p > 0:
            d = ImageDraw.Draw(canvas)
            yy = y + 10 * s
            d.rectangle([st["x"], yy, st["x"] + maxw * s * e_io(p) * 0.35, yy + 8 * s], fill=col(accent()))


NATIVE["copy"] = dict(draw=draw_textblock, anim="lines")
NATIVE["kicker"] = dict(draw=draw_textblock, anim="lines")


# ------------------------------------------------------------- logo ---
def mark_sprite(kind, d, c_acc, c_ink):
    ss = 4
    im = Image.new("RGBA", (int(d * ss), int(d * ss)), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    D = d * ss
    if kind == "dot":
        dr.ellipse([0, 0, D - 1, D - 1], fill=c_acc)
    elif kind == "square":
        dr.rounded_rectangle([0, 0, D - 1, D - 1], radius=D * 0.22, fill=c_acc)
    else:  # "loop": two interlocked rounded links, like a chain / infinity mark
        w = D * 0.2
        dr.rounded_rectangle([0, D * 0.12, D * 0.62, D * 0.88], radius=D * 0.3, outline=c_acc, width=int(w))
        dr.rounded_rectangle([D * 0.38, D * 0.12, D - 1, D * 0.88], radius=D * 0.3, outline=c_acc, width=int(w))
        dr.rectangle([D * 0.44, D * 0.12, D * 0.56, D * 0.12 + w], fill=(0, 0, 0, 0))
    return im.resize((max(1, int(d)), max(1, int(d))), RS.LANCZOS)


@simple("logo", anim="fade")
def build_logo(L, k, s):
    si = L.get("_si", 0)
    name = str(L.get("text", "STUDIO"))
    size = float(L.get("size", 30)) * k
    c_ink = col(L.get("color", "bm_white"))
    c_acc = col(L.get("accent", accent()))
    f = vfont(size, int(L.get("weight", 800)), int(L.get("width", 100)))
    track = float(L.get("track", 2.5)) * k
    if L.get("image"):
        lg = S.load_img(L["image"]).convert("RGBA")
        hh = size * float(L.get("image_scale", 1.6))
        mk = lg.resize((max(1, int(lg.width * hh / lg.height)), max(1, int(hh))), RS.LANCZOS)
    elif L.get("mark", "loop") != "none":
        mk = mark_sprite(L.get("mark", "loop"), size * 1.15, c_acc, c_ink)
    else:
        mk = None
    tw_ = tlen(f, name, track) if name else 0
    gap = size * 0.45 if mk and name else 0
    mw = mk.width if mk else 0
    H = int(max(size * 1.4, mk.height if mk else 0)) + 4
    im = Image.new("RGBA", (int(mw + gap + tw_) + 6, H), (0, 0, 0, 0))
    if mk:
        im.paste(mk, (0, (H - mk.height) // 2), mk)
    if name:
        d = ImageDraw.Draw(im)
        asc, dsc = f.getmetrics()
        dtext(d, (mw + gap, (H - asc - dsc * 0.3) / 2), name, f, c_ink, track)
    al = L.get("align", "left")
    ax = 0 if al == "left" else (im.width / 2 if al == "center" else im.width)
    return im, ax, H / 2


# ------------------------------------------------------------- button ---
def arrow_poly(d, cx, cy, s, c, w):
    d.line([cx - s * 0.5, cy, cx + s * 0.42, cy], fill=c, width=int(w))
    d.line([cx + s * 0.05, cy - s * 0.42, cx + s * 0.5, cy, cx + s * 0.05, cy + s * 0.42], fill=c, width=int(w),
           joint="curve")


def btn_dyn(L, t):
    if not L.get("pulse"):
        return None
    return round(((t - float(L.get("at", 0))) % 1.6) / 1.6 * 16) / 16


@simple("button", anim="pop", dyn=btn_dyn)
def build_button(L, k, s):
    ss = 3
    kind = L.get("style", "arrow")
    c_acc = col(L.get("color", accent()))
    c_txt = col(L.get("text_color", "bm_ink"))
    size = float(L.get("size", 84)) * k
    txt = str(L.get("text", "LET'S TALK")).upper() if kind == "pill" else ""
    f = vfont(size * 0.36 * ss, 750, 100)
    tw_ = tlen(f, txt, 1.5 * k * ss)
    W = size * ss if kind != "pill" else tw_ + size * ss * 1.35
    H = size * ss
    pad = int(size * ss * 0.4)
    im = Image.new("RGBA", (int(W) + 2 * pad, int(H) + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if s is not None and s > 0:
        rr = s
        g = int(pad * rr)
        d.rounded_rectangle([pad - g, pad - g, pad + W + g, pad + H + g], radius=H / 2 + g, outline=c_acc[:3] + (
            int(200 * (1 - rr)),), width=max(1, int(3 * k * ss)))
    if kind == "outline":
        d.ellipse([pad, pad, pad + W, pad + H], outline=c_acc, width=int(3.5 * k * ss))
        arrow_poly(d, pad + W / 2, pad + H / 2, H * 0.36, c_acc, 4.2 * k * ss)
    else:
        d.rounded_rectangle([pad, pad, pad + W, pad + H], radius=H / 2, fill=c_acc)
        if kind == "pill":
            asc, dsc = f.getmetrics()
            dtext(d, (pad + H * 0.45, pad + (H - asc - dsc * 0.2) / 2), txt, f, c_txt, 1.5 * k * ss)
            arrow_poly(d, pad + W - H * 0.5, pad + H / 2, H * 0.34, c_txt, 4 * k * ss)
        else:
            arrow_poly(d, pad + W / 2, pad + H / 2, H * 0.36, c_txt, 4.2 * k * ss)
    im = im.resize((max(1, im.width // ss), max(1, im.height // ss)), RS.LANCZOS)
    al = L.get("align", "left")
    ax = pad / ss if al == "left" else (im.width / 2 if al == "center" else im.width - pad / ss)
    return im, ax, im.height / 2


# ---------------------------------------------------------- 3D objects ---
def sphere_prof(y0, y1, n=18):
    c, r = (y0 + y1) / 2, (y1 - y0) / 2
    return [(c + r * math.cos(math.pi - math.pi * i / n), r * math.sin(math.pi * i / n)) for i in range(n + 1)]


PROFILES = {
    "pawn": sphere_prof(0.0, 0.3)[:-3] + [(0.3, 0.08), (0.31, 0.135), (0.345, 0.14), (0.36, 0.085), (0.55, 0.1),
                                          (0.68, 0.15), (0.72, 0.2), (0.76, 0.2), (0.79, 0.17), (0.84, 0.24),
                                          (0.94, 0.27), (1.0, 0.255)],
    "king": [(0.15, 0.0), (0.152, 0.05), (0.17, 0.09), (0.2, 0.1), (0.22, 0.088), (0.235, 0.11), (0.255, 0.118),
             (0.275, 0.1), (0.29, 0.074), (0.45, 0.082), (0.6, 0.1), (0.7, 0.13), (0.72, 0.165), (0.745, 0.17),
             (0.765, 0.15), (0.785, 0.175), (0.84, 0.2), (0.89, 0.22), (0.95, 0.225), (1.0, 0.205)],
    "rook": [(0.0, 0.0), (0.005, 0.16), (0.16, 0.16), (0.17, 0.14), (0.2, 0.125), (0.55, 0.13), (0.7, 0.16),
             (0.72, 0.2), (0.76, 0.2), (0.79, 0.175), (0.84, 0.23), (0.94, 0.26), (1.0, 0.245)],
    "trophy": [(0.0, 0.0), (0.005, 0.27), (0.04, 0.28), (0.2, 0.26), (0.36, 0.2), (0.46, 0.1), (0.5, 0.045),
               (0.62, 0.04), (0.68, 0.07), (0.72, 0.075), (0.75, 0.13), (0.79, 0.2), (0.86, 0.22), (1.0, 0.22)],
    "horn": [(0.0, 0.0), (0.004, 0.1), (0.06, 0.105), (0.12, 0.1), (0.13, 0.115), (0.16, 0.115), (0.17, 0.1),
             (0.5, 0.2), (0.8, 0.36), (0.93, 0.47), (0.96, 0.49), (1.0, 0.49)],
}


def obj_king(h, base, gloss):
    body = lathe(PROFILES["king"], h, base, gloss)
    W = body.width
    im = Image.new("RGBA", (W, body.height), (0, 0, 0, 0))
    im.paste(body, (0, 0), body)
    # the cross on top: a beveled solid
    cw, ch = h * 0.17, h * 0.17
    ss = 3
    mk, d = supersample(cw, ch, ss)
    bw = cw * 0.32 * ss
    d.rounded_rectangle([cw * ss / 2 - bw / 2, 0, cw * ss / 2 + bw / 2, ch * ss], radius=bw * 0.2, fill=255)
    d.rounded_rectangle([0, ch * ss * 0.28, cw * ss, ch * ss * 0.28 + bw], radius=bw * 0.2, fill=255)
    cr = solid(down(mk, cw, ch), base, depth=max(2, h * 0.012), gloss=gloss)
    im.paste(cr, (int(W / 2 - cw / 2), int(h * 0.0)), cr)
    return im


def obj_megaphone(h, base, gloss, dark="bm_dark3"):
    horn = lathe(PROFILES["horn"], h, base, gloss, amb=0.3)
    W, H = horn.width, horn.height
    pad = int(h * 0.35)
    im = Image.new("RGBA", (W + 2 * pad, H + 2 * pad), (0, 0, 0, 0))
    # handle + trigger (dark), on the left side of the horn
    ss = 3
    hw, hh = h * 0.16, h * 0.34
    mk, d = supersample(hw, hh, ss)
    d.rounded_rectangle([0, 0, hw * ss, hh * ss], radius=hw * ss * 0.35, fill=255)
    hd = solid(down(mk, hw, hh), dark, depth=max(2, h * 0.02), gloss=0.35)
    im.paste(hd, (int(pad + W / 2 - h * 0.13 - hw * 0.8), int(pad + h * 0.3)), hd)
    im.paste(horn, (pad, pad), horn)
    # back cap
    cap = lathe([(0, 0), (0.02, 0.5), (0.9, 0.5), (1, 0.0)], h * 0.2, dark, 0.35)
    im.paste(cap, (int(pad + W / 2 - cap.width / 2), int(pad - h * 0.07)), cap)
    # mouth: we see a little of it (the horn tilts toward us)
    rx = h * 0.49
    ry = rx * 0.3
    cy = pad + H - ry * 0.9
    m2, d2 = supersample(2 * rx + 4, 2 * ry + 4, ss)
    d2.ellipse([2, 2, (2 * rx) * ss, (2 * ry) * ss], fill=255)
    rim = solid(down(m2, 2 * rx + 4, 2 * ry + 4), base, depth=max(2, h * 0.02), gloss=gloss, flat=0.3)
    im.paste(rim, (int(pad + W / 2 - rx), int(cy - ry)), rim)
    inner = Image.new("L", (int(2 * rx * 0.86 * ss), int(2 * ry * 0.78 * ss)), 0)
    ImageDraw.Draw(inner).ellipse([0, 0, inner.width - 1, inner.height - 1], fill=255)
    inner = down(inner, 2 * rx * 0.86, 2 * ry * 0.78)
    g = np.linspace(0, 1, inner.height)[:, None].repeat(inner.width, 1)
    dc = np.array(col("bm_dark")[:3], np.float32)
    rgb = dc[None, None, :] * (0.6 + 0.9 * g[..., None])
    ii = Image.fromarray(np.dstack([np.clip(rgb, 0, 255), np.asarray(inner)]).astype(np.uint8), "RGBA")
    im.paste(ii, (int(pad + W / 2 - inner.width / 2), int(cy - inner.height / 2)), ii)
    return im


def puzzle_mask(w, ss=3, tab=None, blank=None):
    """square piece; tab: side with a round knob sticking out, blank: side with a round socket cut in."""
    S_ = w * ss
    r = S_ * 0.17
    pad = r * 1.6
    im = Image.new("L", (int(S_ + 2 * pad), int(S_ + 2 * pad)), 0)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([pad, pad, pad + S_, pad + S_], radius=S_ * 0.05, fill=255)
    out = {"right": (1, 0), "left": (-1, 0), "top": (0, -1), "bottom": (0, 1)}
    mid = lambda nx, ny: (pad + S_ / 2 + nx * S_ / 2, pad + S_ / 2 + ny * S_ / 2)
    for side in ([tab] if isinstance(tab, str) else (tab or [])):
        nx, ny = out[side]
        ex, ey = mid(nx, ny)
        cx, cy = ex + nx * r * 0.75, ey + ny * r * 0.75
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
        hw = r * 0.5
        d.rectangle([min(ex, cx) - (hw if ny else 0), min(ey, cy) - (hw if nx else 0),
                     max(ex, cx) + (hw if ny else 0), max(ey, cy) + (hw if nx else 0)], fill=255)
    for side in ([blank] if isinstance(blank, str) else (blank or [])):
        nx, ny = out[side]
        ex, ey = mid(nx, ny)
        cx, cy = ex - nx * r * 0.75, ey - ny * r * 0.75
        rr = r * 1.04
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=0)
        hw = r * 0.54
        d.rectangle([min(ex, cx) - (hw if ny else 0), min(ey, cy) - (hw if nx else 0),
                     max(ex, cx) + (hw if ny else 0), max(ey, cy) + (hw if nx else 0)], fill=0)
    return im, pad / ss


def obj_piece(w, base, gloss, tab="right", blank=None):
    mk, pad = puzzle_mask(w, 3, tab, blank)
    m = down(mk, mk.width / 3, mk.height / 3)
    return solid(m, base, depth=max(3, w * 0.05), gloss=gloss, flat=0.35), pad


# ---- icon glyphs for tiles
def glyph(d, name, cx, cy, s, c, w):
    if name == "heart":
        pts = []
        for i in range(60):
            a = 2 * math.pi * i / 60
            x = 16 * math.sin(a) ** 3
            y = -(13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a))
            pts.append((cx + x * s / 34, cy + y * s / 34 + s * 0.04))
        d.polygon(pts, fill=c)
    elif name == "bars":
        bw = s * 0.17
        for i, hh in enumerate((0.45, 0.7, 1.0)):
            x = cx - s * 0.36 + i * s * 0.29
            d.rounded_rectangle([x, cy + s * 0.42 - s * 0.84 * hh, x + bw, cy + s * 0.42], radius=bw * 0.25, fill=c)
    elif name == "send":
        d.polygon([(cx - s * 0.45, cy - s * 0.05), (cx + s * 0.45, cy - s * 0.42), (cx + s * 0.1, cy + s * 0.45),
                   (cx - s * 0.02, cy + s * 0.08)], fill=c)
        d.line([cx - s * 0.02, cy + s * 0.08, cx + s * 0.45, cy - s * 0.42], fill=(0, 0, 0, 90), width=max(1, int(w * 0.5)))
    elif name == "bell":
        d.chord([cx - s * 0.36, cy - s * 0.42, cx + s * 0.36, cy + s * 0.4], 180, 360, fill=c)
        d.rectangle([cx - s * 0.36, cy - s * 0.02, cx + s * 0.36, cy + s * 0.25], fill=c)
        d.rounded_rectangle([cx - s * 0.46, cy + s * 0.22, cx + s * 0.46, cy + s * 0.32], radius=s * 0.05, fill=c)
        d.ellipse([cx - s * 0.09, cy + s * 0.33, cx + s * 0.09, cy + s * 0.48], fill=c)
    elif name == "chat":
        d.rounded_rectangle([cx - s * 0.45, cy - s * 0.38, cx + s * 0.45, cy + s * 0.25], radius=s * 0.16, fill=c)
        d.polygon([(cx - s * 0.2, cy + s * 0.2), (cx - s * 0.3, cy + s * 0.45), (cx + s * 0.02, cy + s * 0.22)], fill=c)
    elif name == "eye":
        d.ellipse([cx - s * 0.48, cy - s * 0.28, cx + s * 0.48, cy + s * 0.28], fill=c)
        d.ellipse([cx - s * 0.16, cy - s * 0.16, cx + s * 0.16, cy + s * 0.16], fill=(20, 22, 23, 255))
    elif name == "target":
        for rr, cc in ((0.46, c), (0.32, (20, 22, 23, 255)), (0.2, c), (0.08, (20, 22, 23, 255))):
            d.ellipse([cx - s * rr, cy - s * rr, cx + s * rr, cy + s * rr], fill=cc)
    elif name == "rocket":
        d.ellipse([cx - s * 0.16, cy - s * 0.48, cx + s * 0.16, cy + s * 0.3], fill=c)
        d.polygon([(cx - s * 0.16, cy + s * 0.05), (cx - s * 0.36, cy + s * 0.38), (cx - s * 0.1, cy + s * 0.28)], fill=c)
        d.polygon([(cx + s * 0.16, cy + s * 0.05), (cx + s * 0.36, cy + s * 0.38), (cx + s * 0.1, cy + s * 0.28)], fill=c)
        d.ellipse([cx - s * 0.07, cy - s * 0.22, cx + s * 0.07, cy - s * 0.08], fill=(20, 22, 23, 255))
    else:
        S.icon(d, name, cx, cy, s * 0.9, c, w)


def obj_tile(size, base, glyph_name, glyph_color, gloss):
    ss = 3
    mk, d = supersample(size, size, ss)
    d.rounded_rectangle([0, 0, size * ss - 1, size * ss - 1], radius=size * ss * 0.24, fill=255)
    m = down(mk, size, size)
    im = solid(m, base, depth=max(3, size * 0.07), gloss=gloss, flat=0.45)
    gi = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    glyph(ImageDraw.Draw(gi), glyph_name, size * ss / 2, size * ss / 2, size * ss * 0.46, col(glyph_color),
          max(2, size * ss * 0.06))
    gi = gi.resize((size, size), RS.LANCZOS)
    im.alpha_composite(gi)
    return im


def obj_bolt(h, base, gloss):
    ss = 3
    w = h * 0.62
    mk, d = supersample(w, h, ss)
    P = [(0.62, 0.0), (0.05, 0.56), (0.42, 0.56), (0.28, 1.0), (0.95, 0.38), (0.55, 0.38), (0.78, 0.0)]
    d.polygon([(x * w * ss, y * h * ss) for x, y in P], fill=255)
    return solid(down(mk, w, h), base, depth=max(2, h * 0.035), gloss=gloss, flat=0.2)


def obj_letter(ch, h, base, gloss, wdth=64):
    f = vfont(h * 1.3, 900, wdth)
    box = f.getbbox(ch)
    w = box[2] - box[0] + 8
    hh = box[3] - box[1] + 8
    mk = Image.new("L", (int(w), int(hh)), 0)
    ImageDraw.Draw(mk).text((4 - box[0], 4 - box[1]), ch, font=f, fill=255)
    return solid(mk, base, depth=max(3, h * 0.02), gloss=gloss, flat=0.5)


def obj_plinth(w, h, base):
    """a rough stone block seen from slightly above: lighter top face, dark textured front."""
    ss = 2
    W, H = int(w * ss), int(h * ss)
    rng = np.random.default_rng(int(w * 7 + h))
    top = H * 0.24

    def rough(p0, p1, n, amp):
        out = []
        for i in range(n):
            q = i / n
            x = lerp(p0[0], p1[0], q); y = lerp(p0[1], p1[1], q)
            out.append((x + rng.uniform(-amp, amp), y + rng.uniform(-amp, amp)))
        return out
    a_ = W * 0.012
    tl, tr, br, bl = (W * 0.08, 0), (W * 0.96, top * 0.15), (W, top), (0, top * 0.92)
    topf = rough(tl, tr, 14, a_) + rough(tr, br, 5, a_) + rough(br, bl, 16, a_ * 1.4) + rough(bl, tl, 5, a_)
    front = rough(bl, br, 16, a_ * 1.4) + rough(br, (W * 0.985, H), 10, a_ * 2) + rough((W * 0.985, H), (W * 0.02, H), 12, a_) + \
        rough((W * 0.02, H), bl, 10, a_ * 2)
    mt = Image.new("L", (W, H), 0); ImageDraw.Draw(mt).polygon(topf, fill=255)
    mf = Image.new("L", (W, H), 0); ImageDraw.Draw(mf).polygon(front, fill=255)
    n1 = M.smooth_noise(W, H, max(3, int(W / 30)), rng)
    n2 = M.smooth_noise(W, H, max(2, int(W / 140)), rng)
    tex = 0.7 + 0.45 * n1 + 0.35 * n2
    b = np.array(col(base)[:3], np.float32)
    yy = np.linspace(0, 1, H)[:, None]
    xx = np.linspace(0, 1, W)[None, :]
    fr = b[None, None, :] * (tex * (1.05 - 0.45 * yy + 0.1 * xx))[..., None]
    tp = b[None, None, :] * (tex * (1.75 + 0.25 * xx))[..., None]
    at = np.asarray(mt, np.float32)[..., None] / 255
    af = np.asarray(mf, np.float32)[..., None] / 255
    rgb = tp * at + fr * (1 - at)
    alpha = np.clip(at + af, 0, 1) * 255
    # a pale edge where top meets front
    im = Image.fromarray(np.dstack([np.clip(rgb, 0, 255), alpha]).astype(np.uint8), "RGBA")
    ImageDraw.Draw(im).line(rough(bl, br, 16, a_ * 1.2), fill=tuple(int(min(255, v * 2.4)) for v in col(base)[:3]) + (160,),
                            width=max(1, int(ss * 1.5)))
    return im.resize((int(w), int(h)), RS.LANCZOS)


def obj_dyn(L, t):
    if L.get("object") == "puzzle":
        sn = float(L.get("snap", float(L.get("at", 0)) + 0.6))
        return round(clamp((t - float(L.get("at", 0))) / max(0.05, sn - float(L.get("at", 0)))) * 30) / 30
    return None


@simple("object", anim="pop", dyn=obj_dyn)
def build_object(L, k, s):
    kind = L.get("object", "king")
    size = float(L.get("size", 400)) * k
    base = L.get("color", accent())
    gloss = float(L.get("gloss", 0.55))
    if kind in ("king",):
        im = obj_king(size, base, gloss)
    elif kind in PROFILES:
        im = lathe(PROFILES[kind], size, base, gloss)
    elif kind == "megaphone":
        im = obj_megaphone(size, base, gloss, L.get("dark", "bm_dark3"))
    elif kind == "tile":
        im = obj_tile(int(size), L.get("color", "bm_dark3"), L.get("icon", "heart"), L.get("icon_color", "bm_white"),
                      float(L.get("gloss", 0.3)))
    elif kind == "bolt":
        im = obj_bolt(size, L.get("color", "bm_white"), gloss)
    elif kind == "letter":
        im = obj_letter(str(L.get("text", "A"))[:2], size, L.get("color", "bm_dark2"), float(L.get("gloss", 0.25)),
                        int(L.get("width", 64)))
    elif kind == "plinth":
        im = obj_plinth(size, float(L.get("height", size * 0.45 / k)) * k, L.get("color", "#2a2c2e"))
    elif kind == "puzzle":
        # two pieces: an accent piece slides in from the left and snaps into a dark one
        pw = size * 0.5
        a_piece, pad = obj_piece(pw, L.get("color", accent()), gloss, tab="right")
        b_piece, _ = obj_piece(pw, L.get("dark", "bm_dark2"), 0.35, tab="top", blank="left")
        q = s if s is not None else 1.0
        e = 1 - (1 - q) ** 3
        W = int(a_piece.width + b_piece.width + pw * 1.1)
        H = int(b_piece.height + pw * 0.5)
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bx, by = W - b_piece.width, int(pw * 0.4)
        im.alpha_composite(b_piece, (bx, by))
        tx = int(bx - pw - (1 - e) * pw * 1.0)
        ty = int(by + (1 - e) * pw * 0.4)
        im.alpha_composite(a_piece, (max(0, tx), min(H - a_piece.height, ty)))
    else:
        im = lathe(PROFILES["pawn"], size, base, gloss)
    if L.get("flip"):
        im = im.transpose(Image.FLIP_LEFT_RIGHT)
    if L.get("angle"):
        im = im.rotate(float(L["angle"]), RS.BICUBIC, expand=True)
    if L.get("shadow", True) and kind not in ("plinth", "letter"):
        sh = ground_shadow(im.width * 0.85, max(4, im.width * 0.12), float(L.get("shadow_alpha", 0.5)))
        out = Image.new("RGBA", (max(im.width, sh.width), im.height + sh.height // 2), (0, 0, 0, 0))
        out.alpha_composite(sh, ((out.width - sh.width) // 2, out.height - sh.height))
        out.alpha_composite(im, ((out.width - im.width) // 2, 0))
        im = out
        return im, im.width / 2, im.height - sh.height / 2
    return im, im.width / 2, im.height


# ------------------------------------------------------ device screens ---
def find_coeffs(dst, src):
    A, B = [], []
    for (x, y), (X, Y) in zip(dst, src):
        A.append([x, y, 1, 0, 0, 0, -X * x, -X * y]); B.append(X)
        A.append([0, 0, 0, x, y, 1, -Y * x, -Y * y]); B.append(Y)
    return np.linalg.solve(np.array(A, float), np.array(B, float)).tolist()


def warp_to(img, quad, size):
    w, h = img.size
    c = find_coeffs(quad, [(0, 0), (w, 0), (w, h), (0, h)])
    return img.transform(size, Image.Transform.PERSPECTIVE, c, RS.BICUBIC)


def smooth_series(vals, n=120):
    v = np.array(vals, float)
    xs = np.linspace(0, len(v) - 1, n)
    out = []
    for x in xs:
        i = int(min(len(v) - 2, math.floor(x)))
        f = x - i
        p0, p1, p2, p3 = v[max(0, i - 1)], v[i], v[i + 1], v[min(len(v) - 1, i + 2)]
        out.append(0.5 * ((2 * p1) + (-p0 + p2) * f + (2 * p0 - 5 * p1 + 4 * p2 - p3) * f * f +
                          (-p0 + 3 * p1 - 3 * p2 + p3) * f ** 3))
    return np.array(out)


def area_chart(im, box, vals, prog, color, line_w, fill_a=0.55, dot=True):
    x0, y0, x1, y1 = box
    sv = smooth_series(vals, 160)
    lo, hi = min(sv.min(), 0), sv.max() * 1.08
    xs = np.linspace(x0, x1, len(sv))
    ys = y1 - (sv - lo) / (hi - lo + 1e-9) * (y1 - y0)
    n = max(2, int(len(sv) * clamp(prog)))
    c = col(color)
    if fill_a > 0:
        mk = Image.new("L", im.size, 0)
        ImageDraw.Draw(mk).polygon([(xs[0], y1)] + list(zip(xs[:n], ys[:n])) + [(xs[n - 1], y1)], fill=255)
        gy = np.linspace(0, 1, im.height)[:, None]
        grad = np.clip(1 - (gy - y0 / im.height) / max(1e-3, (y1 - y0) / im.height), 0, 1) * fill_a
        a = (np.asarray(mk, np.float32) * grad).astype(np.uint8)
        layer = Image.new("RGBA", im.size, c[:3] + (0,))
        layer.putalpha(Image.fromarray(a))
        im.alpha_composite(layer)
    d = ImageDraw.Draw(im)
    d.line(list(zip(xs[:n], ys[:n])), fill=c, width=max(1, int(line_w)), joint="curve")
    if dot and prog > 0.02:
        r = line_w * 1.9
        d.ellipse([xs[n - 1] - r, ys[n - 1] - r, xs[n - 1] + r, ys[n - 1] + r], fill=c)
    return xs[n - 1], ys[n - 1]


def fmt_num(v, dec=0, sep=True):
    s = f"{v:,.{dec}f}" if sep else f"{v:.{dec}f}"
    return s


def screen_art(L, w, h, prog, count):
    """the picture shown on a laptop / phone screen (w x h px)."""
    kind = L.get("screen", "dashboard")
    acc = col(L.get("accent", accent()))
    im = Image.new("RGBA", (int(w), int(h)), col("#0e1011"))
    gy = np.linspace(0, 1, int(h))[:, None, None]
    base = np.array(col("#15181a")[:3], np.float32)[None, None, :] * (1.15 - 0.4 * gy)
    im = Image.fromarray(np.dstack([np.repeat(base, int(w), 1), np.full((int(h), int(w), 1), 255)]).astype(np.uint8),
                         "RGBA")
    d = ImageDraw.Draw(im)
    u = w / 100.0
    white = col("bm_white")
    grey = col("#6d7377")
    vals = L.get("values", [3, 4, 3.6, 5, 4.6, 6.4, 5.8, 7.6, 7.1, 9.2, 8.8, 11])
    if kind == "hero":
        f = vfont(u * 7.6, 760, 92)
        lines = L.get("screen_text", ["Elevate", "Your Brand", "Online."])
        for i, ln in enumerate(lines):
            d.text((u * 7, h * 0.2 + i * u * 8.4), ln, font=f, fill=white)
        d.rounded_rectangle([u * 7, h * 0.2 + len(lines) * u * 8.4 + u * 3, u * 22, h * 0.2 + len(lines) * u * 8.4 + u * 7],
                            radius=u * 2, fill=acc)
        for i in range(4):
            d.rounded_rectangle([u * (60 + i * 9), u * 4, u * (66 + i * 9), u * 5.2], radius=u, fill=grey)
        d.ellipse([u * 5, u * 3.4, u * 7.4, u * 5.8], fill=acc)
        area_chart(im, (w * 0.5, h * 0.42, w * 0.95, h * 0.86), vals, prog, acc, u * 0.7)
        # a few bars
        for i in range(10):
            bh = (0.2 + 0.6 * ((i * 37) % 10) / 10) * h * 0.16 * clamp(prog * 1.5)
            d.rectangle([w * 0.52 + i * u * 4.2, h * 0.93 - bh, w * 0.52 + i * u * 4.2 + u * 2.4, h * 0.93],
                        fill=(acc[0], acc[1], acc[2], 120))
    elif kind == "phone":
        f = vfont(u * 6, 600, 100)
        fb = vfont(u * 15, 820, 80)
        d.text((u * 8, h * 0.07), L.get("screen_label", "Revenue"), font=f, fill=grey)
        d.text((u * 8, h * 0.11), L.get("prefix", "") + count + L.get("suffix", ""), font=fb, fill=white)
        d.rounded_rectangle([u * 8, h * 0.21, u * 40, h * 0.235], radius=u * 2, fill=(acc[0], acc[1], acc[2], 60))
        d.text((u * 11, h * 0.212), L.get("delta", "+24.8%"), font=vfont(u * 5.4, 700, 100), fill=acc)
        area_chart(im, (u * 4, h * 0.32, w - u * 4, h * 0.58), vals, prog, acc, u * 1.1)
        for i in range(3):
            y = h * (0.66 + i * 0.1)
            d.rounded_rectangle([u * 8, y, w - u * 8, y + h * 0.075], radius=u * 4, fill=col("#202427"))
            d.ellipse([u * 12, y + h * 0.018, u * 22, y + h * 0.057], fill=acc if i == 0 else grey)
            d.rounded_rectangle([u * 28, y + h * 0.025, u * (60 - i * 8), y + h * 0.035], radius=u, fill=grey)
    else:  # dashboard
        d.rectangle([0, 0, u * 15, h], fill=col("#111315"))
        for i in range(6):
            d.rounded_rectangle([u * 3.5, h * 0.18 + i * u * 6, u * 11.5, h * 0.18 + i * u * 6 + u * 1.6], radius=u,
                                fill=acc if i == 1 else grey)
        d.ellipse([u * 4, u * 4, u * 8, u * 8], fill=acc)
        f = vfont(u * 3.2, 600, 100)
        fb = vfont(u * 9.5, 820, 80)
        d.text((u * 20, h * 0.1), L.get("screen_label", "Total growth"), font=f, fill=grey)
        d.text((u * 20, h * 0.16), L.get("prefix", "") + count + L.get("suffix", ""), font=fb, fill=white)
        d.text((u * 20 + fb.getlength(L.get("prefix", "") + count + L.get("suffix", "")) + u * 2, h * 0.24),
               L.get("delta", "+24.8%"), font=vfont(u * 3.4, 700, 100), fill=acc)
        area_chart(im, (u * 20, h * 0.44, w - u * 5, h * 0.9), vals, prog, acc, u * 0.55)
        for i in range(3):
            x = u * (62 + i * 12)
            d.rounded_rectangle([x, h * 0.1, x + u * 10, h * 0.3], radius=u * 1.5, fill=col("#1d2124"))
            d.rounded_rectangle([x + u * 2, h * 0.24, x + u * 2 + u * 6 * clamp(prog * 1.3 - i * 0.1), h * 0.26],
                                radius=u * 0.5, fill=acc)
            d.rounded_rectangle([x + u * 2, h * 0.14, x + u * 7, h * 0.16], radius=u * 0.5, fill=grey)
    return im


def device_dyn(L, t):
    at = float(L.get("at", 0))
    op = clamp((t - at - float(L.get("open_delay", 0.0))) / float(L.get("open_dur", 0.7))) if L.get("device", "laptop") == "laptop" else 1.0
    pr = clamp((t - at - float(L.get("chart_delay", 0.5))) / float(L.get("chart_dur", 1.6)))
    return (round(e_out(op) * 24) / 24, round(e_io(pr) * 48) / 48)


@simple("device", anim="rise", dyn=device_dyn)
def build_device(L, k, s):
    op, pr = s if s else (1.0, 1.0)
    kind = L.get("device", "laptop")
    cnt = L.get("count")
    if cnt is not None:
        count = fmt_num(float(cnt) * (1 - (1 - pr) ** 2), int(L.get("decimals", 0)))
    else:
        count = str(L.get("number", "12,540"))
    if kind == "phone":
        w = float(L.get("w", 330)) * k
        h = w * 2.05
        pad = int(w * 0.18)
        art = screen_art(dict(L, screen=L.get("screen", "phone")), w * 0.9, h * 0.94, pr, count)
        body = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
        ss = 3
        mk, d = supersample(w, h, ss)
        d.rounded_rectangle([0, 0, w * ss - 1, h * ss - 1], radius=w * ss * 0.16, fill=255)
        frame = solid(down(mk, w, h), L.get("frame", "#2b2f33"), depth=max(2, w * 0.025), gloss=0.6, flat=0.6)
        body.alpha_composite(frame)
        sm = Image.new("L", art.size, 0)
        ImageDraw.Draw(sm).rounded_rectangle([0, 0, art.width - 1, art.height - 1], radius=w * 0.12, fill=255)
        art.putalpha(sm)
        body.alpha_composite(art, (int((w - art.width) / 2), int((h - art.height) / 2)))
        ImageDraw.Draw(body).rounded_rectangle([w * 0.38, h * 0.035, w * 0.62, h * 0.05], radius=w, fill=(0, 0, 0, 255))
        tilt = float(L.get("tilt", 0.08))
        W2, H2 = int(w + 2 * pad), int(h + 2 * pad)
        quad = [(pad + w * tilt * 0.4, pad + h * tilt * 0.2), (pad + w, pad), (pad + w, pad + h),
                (pad + w * tilt * 0.4, pad + h - h * tilt * 0.25)]
        im = warp_to(body, quad, (W2, H2))
        if L.get("shadow", True):
            sh = ground_shadow(w * 0.9, w * 0.14, 0.5)
            out = Image.new("RGBA", (W2, H2 + sh.height // 2), (0, 0, 0, 0))
            out.alpha_composite(sh, ((W2 - sh.width) // 2, out.height - sh.height))
            out.alpha_composite(im)
            im = out
        return im, im.width / 2, im.height / 2
    # laptop, three-quarter view
    w = float(L.get("w", 720)) * k
    h = w * 0.82
    im = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
    P = lambda x, y: (x * w, y * h)
    hingeL, hingeR = (0.13, 0.64), (0.93, 0.665)
    topL, topR = (0.12, 0.02), (0.94, 0.0)
    e = op
    tl = (lerp(hingeL[0], topL[0], e), lerp(hingeL[1], topL[1], e))
    tr = (lerp(hingeR[0], topR[0], e), lerp(hingeR[1], topR[1], e))
    # deck
    deck = [P(*hingeL), P(*hingeR), P(1.0, 0.9), P(0.0, 0.84)]
    d = ImageDraw.Draw(im)
    lip = h * 0.022
    d.polygon([P(0.0, 0.84), P(1.0, 0.9), (w, 0.9 * h + lip), (0, 0.84 * h + lip)], fill=col("#6f7479"))
    dk = Image.new("L", im.size, 0)
    ImageDraw.Draw(dk).polygon(deck, fill=255)
    gx = np.linspace(0, 1, int(w))[None, :]
    gy2 = np.linspace(0, 1, int(h))[:, None]
    metal = np.array(col(L.get("frame", "#b9bec3"))[:3], np.float32)
    shadef = (0.78 + 0.28 * gx - 0.12 * gy2)[..., None]
    rgb = np.clip(metal[None, None, :] * shadef, 0, 255)
    deck_img = Image.fromarray(np.dstack([rgb, np.asarray(dk)]).astype(np.uint8), "RGBA")
    im.alpha_composite(deck_img)
    kb = [P(0.2, 0.675), P(0.88, 0.7), P(0.86, 0.79), P(0.16, 0.755)]
    d.polygon(kb, fill=col("#2a2d30"))
    for r_ in range(1, 4):
        q = r_ / 4
        a = (lerp(kb[0][0], kb[3][0], q), lerp(kb[0][1], kb[3][1], q))
        b = (lerp(kb[1][0], kb[2][0], q), lerp(kb[1][1], kb[2][1], q))
        d.line([a, b], fill=col("#45494d"), width=max(1, int(w * 0.002)))
    d.polygon([P(0.42, 0.795), P(0.66, 0.805), P(0.65, 0.86), P(0.4, 0.85)], fill=col("#a5aaaf"))
    # lid (screen)
    if e > 0.02:
        lid = [P(*tl), P(*tr), P(*hingeR), P(*hingeL)]
        sw, sh_ = int(w * 0.8), int(w * 0.8 * 0.62)
        bez = Image.new("RGBA", (sw, sh_), col("#0a0b0c"))
        art = screen_art(L, sw * 0.94, sh_ * 0.9, pr, count)
        bez.alpha_composite(art, (int(sw * 0.03), int(sh_ * 0.05)))
        if e < 0.999:
            dim = Image.new("RGBA", bez.size, (0, 0, 0, int(200 * (1 - e) ** 1.5)))
            bez.alpha_composite(dim)
        lw = warp_to(bez, lid, im.size)
        # rounded lid edge (just a thin outline)
        im.alpha_composite(lw)
        d.line(lid + [lid[0]], fill=col("#3b3f43"), width=max(1, int(w * 0.004)), joint="curve")
    if L.get("shadow", True):
        sh = ground_shadow(w * 1.0, w * 0.12, 0.55)
        out = Image.new("RGBA", (max(im.width, sh.width), im.height + sh.height // 3), (0, 0, 0, 0))
        out.alpha_composite(sh, ((out.width - sh.width) // 2, out.height - sh.height))
        out.alpha_composite(im, ((out.width - im.width) // 2, 0))
        im = out
    return im, im.width / 2, im.height / 2


# --------------------------------------------------------- chart / stat ---
def chart_dyn(L, t):
    return round(e_io(clamp((t - float(L.get("at", 0)) - float(L.get("delay", 0.2))) / float(L.get("dur", 1.4)))) * 60) / 60


@simple("chart", anim="fade", dyn=chart_dyn)
def build_chart(L, k, s):
    w, h = float(L.get("w", 700)) * k, float(L.get("h", 380)) * k
    im = Image.new("RGBA", (int(w) + 40, int(h) + 40), (0, 0, 0, 0))
    if L.get("grid", True):
        d = ImageDraw.Draw(im)
        gc = col(L.get("grid_color", "#ffffff"))[:3] + (int(255 * float(L.get("grid_alpha", 0.08))),)
        for i in range(5):
            y = 20 + h * i / 4
            d.line([20, y, 20 + w, y], fill=gc, width=max(1, int(k * 1.5)))
    vals = L.get("values", [2, 3, 2.6, 4, 3.6, 5.2, 4.8, 6.6, 6.1, 8.4, 8, 10.5])
    if L.get("style") == "bars":
        d = ImageDraw.Draw(im)
        n = len(vals)
        bw = w / n * 0.62
        mx = max(vals)
        c = col(L.get("color", accent()))
        for i, v in enumerate(vals):
            q = clamp((s or 1) * 1.6 - i / n * 0.6)
            bh = h * v / mx * e_out(q)
            x = 20 + i * w / n + (w / n - bw) / 2
            cc = c if i == n - 1 or L.get("all_accent") else col(L.get("bar_color", "#3a3e42"))
            if bh > 1:
                d.rounded_rectangle([x, 20 + h - bh, x + bw, 20 + h], radius=min(bw * 0.18, bh / 2), fill=cc)
    else:
        area_chart(im, (20, 20, 20 + w, 20 + h), vals, s if s is not None else 1, L.get("color", accent()),
                   float(L.get("line", 6)) * k, float(L.get("fill", 0.45)))
    return im, 20, 20


def stat_dyn(L, t):
    at = float(L.get("at", 0))
    p = clamp((t - at - float(L.get("delay", 0.1))) / float(L.get("dur", 1.2)))
    return round((1 - (1 - p) ** 3) * 400) / 400


@simple("stat", anim="rise", dyn=stat_dyn)
def build_stat(L, k, s):
    v = float(L.get("value", 100)) * (s if s is not None else 1)
    txt = L.get("prefix", "") + fmt_num(v, int(L.get("decimals", 0))) + L.get("suffix", "")
    f = vfont(float(L.get("size", 220)) * k, int(L.get("weight", 820)), int(L.get("width", 64)))
    bb = f.getbbox(txt)
    im = Image.new("RGBA", (int(bb[2] + 10), int(bb[3] + 10)), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((4, 4), txt, font=f, fill=col(L.get("color", accent())))
    al = L.get("align", "left")
    ax = 4 if al == "left" else (im.width / 2 if al == "center" else im.width - 6)
    return im, ax, 4 + bb[1]


@simple("panel", anim="zoom")
def build_panel(L, k, s):
    """a rounded card / overlay (x, y = centre)."""
    w, h = float(L.get("w", 800)) * k, float(L.get("h", 500)) * k
    r = float(L.get("radius", 36)) * k
    c = col(L.get("color", "bm_white"))
    a = int(255 * float(L.get("opacity", 1.0)))
    mk = S.rr_mask(w, h, r)
    im = Image.new("RGBA", mk.size, c[:3] + (a,))
    im.putalpha(mk.point(lambda v: v * a // 255))
    if L.get("border"):
        ImageDraw.Draw(im).rounded_rectangle([1, 1, int(w) - 2, int(h) - 2], radius=r,
                                             outline=col(L["border"]), width=max(1, int(2.5 * k)))
    if L.get("shadow"):
        im = S.shadowed(im, k, alpha=float(L.get("shadow_alpha", 0.25)))[0]
    return im, im.width / 2, im.height / 2


# --------------------------------------------- ribbons, brush, ring, sparkles ---
def catmull(pts, n=24):
    P = [tuple(p[:2]) for p in pts]
    if len(P) < 2:
        return P
    P = [P[0]] + P + [P[-1]]
    out = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for j in range(n):
            t = j / n
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * ((2 * p1[c]) + (-p0[c] + p2[c]) * t + (2 * p0[c] - 5 * p1[c] + 4 * p2[c] - p3[c]) * t2 +
                                    (-p0[c] + 3 * p1[c] - 3 * p2[c] + p3[c]) * t3) for c in range(2)))
    out.append(P[-2])
    return out


def _arclen(pts):
    d = [0.0]
    for a, b in zip(pts, pts[1:]):
        d.append(d[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    return d


def stroke_overlay(canvas, spts, widths, color, alpha=1.0, glow=0.0, glow_color=None, highlight=0.0, rough=0.0,
                   seed=1):
    """draw a variable-width stroke (screen coords) onto canvas, with an optional soft glow."""
    if len(spts) < 2:
        return
    xs = [p[0] for p in spts]; ys = [p[1] for p in spts]
    mw = max(widths) if widths else 1
    g = glow * mw * 3
    m = mw + g * 2.5 + 4
    x0, y0 = max(0, int(min(xs) - m)), max(0, int(min(ys) - m))
    x1, y1 = min(canvas.width, int(max(xs) + m)), min(canvas.height, int(max(ys) + m))
    if x1 <= x0 or y1 <= y0:
        return
    ss = 2
    mk = Image.new("L", ((x1 - x0) * ss, (y1 - y0) * ss), 0)
    d = ImageDraw.Draw(mk)
    rng = np.random.default_rng(seed)
    prev = None
    for (x, y), w in zip(spts, widths):
        r = max(0.4, w / 2) * ss
        if rough:
            r *= 1 + rough * (rng.random() - 0.5)
        cx, cy = (x - x0) * ss, (y - y0) * ss
        if prev is not None:
            d.line([prev[0], prev[1], cx, cy], fill=255, width=int(max(1, 2 * r)))
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
        prev = (cx, cy)
    mk = mk.resize((x1 - x0, y1 - y0), RS.LANCZOS)
    region = canvas.crop((x0, y0, x1, y1)).convert("RGBA")
    c = col(color)
    if glow > 0:
        q = 4
        sm = mk.resize((max(1, mk.width // q), max(1, mk.height // q)), RS.BILINEAR).filter(
            ImageFilter.GaussianBlur(max(1, g / q)))
        ga = sm.resize(mk.size, RS.BILINEAR).point(lambda v: int(min(255, v * 1.6 * glow * alpha)))
        gl = Image.new("RGBA", mk.size, col(glow_color or color)[:3] + (0,))
        gl.putalpha(ga)
        region.alpha_composite(gl)
    layer = Image.new("RGBA", mk.size, c[:3] + (0,))
    layer.putalpha(mk.point(lambda v: int(v * alpha)) if alpha < 1 else mk)
    region.alpha_composite(layer)
    if highlight > 0:
        hm = mk.filter(ImageFilter.MinFilter(3)).point(lambda v: int(v * highlight))
        off = Image.new("L", mk.size, 0)
        off.paste(hm, (0, -max(1, int(mw * 0.18))))
        hl = Image.new("RGBA", mk.size, (255, 255, 255, 0))
        hl.putalpha(ImageChopsMul(off, mk))
        region.alpha_composite(hl)
    canvas.paste(region.convert(canvas.mode), (x0, y0))


def ImageChopsMul(a, b):
    from PIL import ImageChops
    return ImageChops.multiply(a, b)


@native("ribbon", anim="none")
def draw_ribbon(canvas, L, st, key):
    """a swoosh (points in design px) that draws itself on; style 'glow' (neon ribbon) or 'brush'."""
    pts = cache_get((key, "path"), lambda: catmull(L.get("points", [[100, 1500], [540, 1200], [980, 1400]]),
                                                   int(L.get("smooth", 26))))
    al = cache_get((key, "len"), lambda: _arclen(pts))
    total = al[-1] or 1
    t = st["t"] - st["at"]
    dur = float(L.get("dur", 0.9))
    head = e_io(clamp(t / dur)) if dur > 0 else 1.0
    tail = 0.0
    if L.get("travel"):
        tail = e_io(clamp((t - float(L.get("travel"))) / dur))
    if head <= 0.002 or tail >= 0.998:
        return
    w = float(L.get("width", 60))
    taper = float(L.get("taper", 1.0))
    cam = st["cam"]
    sp, ws = [], []
    for (x, y), a in zip(pts, al):
        u = a / total
        if u < tail or u > head:
            continue
        tp = math.sin(math.pi * clamp(u)) ** (0.6 * taper) if taper else 1.0
        sx, sy = to_screen(x + kf(L.get("dx"), st["t"], 0), y + kf(L.get("dy"), st["t"], 0), cam)
        sp.append((sx, sy))
        ws.append(max(1.0, w * M.S * cam[2] * (0.25 + 0.75 * tp)))
    style = L.get("style", "glow")
    if style == "brush":
        stroke_overlay(canvas, sp, ws, L.get("color", accent()), float(L.get("opacity", 0.9)) * st["alpha"],
                       rough=float(L.get("rough", 0.25)), seed=key[1])
    else:
        stroke_overlay(canvas, sp, ws, L.get("color", accent()), st["alpha"], glow=float(L.get("glow", 0.55)),
                       highlight=float(L.get("highlight", 0.35)), seed=key[1])


@native("ring", anim="none")
def draw_ring(canvas, L, st, key):
    """a glowing arc (centre x, y, radius r in design px) that sweeps on and slowly turns."""
    t = st["t"] - st["at"]
    cam = st["cam"]
    p = e_io(clamp(t / float(L.get("dur", 1.2))))
    if p <= 0:
        return
    a0 = float(L.get("start", 200)) + float(L.get("spin", 6)) * t
    sweep = float(L.get("sweep", 150)) * p
    r = float(L.get("r", 600))
    cx, cy = float(L.get("x", 1080)), float(L.get("y", 1300))
    n = max(12, int(sweep / 1.5))
    pts, ws = [], []
    w = float(L.get("width", 10))
    for i in range(n + 1):
        a = math.radians(a0 + sweep * i / n)
        pts.append(to_screen(cx + r * math.cos(a), cy + r * math.sin(a), cam))
        u = i / n
        ws.append(max(1.0, w * M.S * cam[2] * (0.35 + 0.65 * math.sin(math.pi * u) ** 0.5)))
    stroke_overlay(canvas, pts, ws, L.get("color", accent()), st["alpha"], glow=float(L.get("glow", 0.9)))


@native("sparkles", anim="none")
def draw_sparkles(canvas, L, st, key):
    t = st["t"] - st["at"]
    if t < 0:
        return
    cam = st["cam"]
    d = ImageDraw.Draw(canvas)
    c = col(L.get("color", accent()))
    for i, pt in enumerate(L.get("points", [[200, 300, 18], [880, 520, 12], [760, 1500, 16]])):
        x, y = pt[0], pt[1]
        s = pt[2] if len(pt) > 2 else 14
        tw_ = 0.55 + 0.45 * math.sin(t * 3.2 + i * 1.9)
        q = clamp((t - i * 0.12) / 0.35)
        sz = s * M.S * cam[2] * tw_ * e_back(q, 1.4)
        if sz < 0.5:
            continue
        sx, sy = to_screen(x, y, cam)
        k = 0.22
        d.polygon([(sx, sy - sz), (sx + sz * k, sy - sz * k), (sx + sz, sy), (sx + sz * k, sy + sz * k), (sx, sy + sz),
                   (sx - sz * k, sy + sz * k), (sx - sz, sy), (sx - sz * k, sy - sz * k)], fill=c)


# ------------------------------------------------------------ grid finale ---
_TILES = {}


def tile_image(si, t):
    key = (si, round(float(t), 3), M.W, M.H)
    if key not in _TILES:
        im = M.render_scene(si, float(t)).convert("RGB")
        _TILES[key] = im.convert("RGBA")
    return _TILES[key]


@native("grid", anim="none")
def draw_grid(canvas, L, st, key):
    """a 3x3 (cols x rows) wall of the film's posters: tiles = [[scene, time], ...] in reading order."""
    cols = int(L.get("cols", 3))
    tiles = L.get("tiles", [])
    rows = int(L.get("rows", math.ceil(len(tiles) / cols)))
    gap = float(L.get("gap", 10))
    t = st["t"] - st["at"]
    cam = st["cam"]
    tw_ = (M.DW - gap * (cols - 1)) / cols
    th = (M.DH - gap * (rows - 1)) / rows
    stg = float(L.get("stagger", 0.0))
    center = L.get("first", len(tiles) // 2)
    r_ = float(L.get("radius", 0))
    for i, tl in enumerate(tiles):
        if tl is None:
            continue
        si_, ts = int(tl[0]), float(tl[1])
        if si_ == key[0]:
            continue
        cx = (i % cols) * (tw_ + gap) + tw_ / 2
        cy = (i // cols) * (th + gap) + th / 2
        dist = abs(i % cols - center % cols) + abs(i // cols - center // cols)
        p = clamp((t - dist * stg) / 0.45) if stg else 1.0
        if p <= 0:
            continue
        img = tile_image(si_, ts)
        sx, sy = to_screen(cx, cy, cam)
        sc = st["k"] / M.S * tw_ / M.DW
        if r_ > 0:
            img = cache_get(("grid_r", si_, ts, M.W), lambda: _round_tile(img, r_ * M.S * M.DW / tw_))
        put(canvas, img, img.width / 2, img.height / 2, sx, sy, sc * lerp(0.86, 1.0, e_out(p)), st["alpha"] * clamp(p * 2.5))


def _round_tile(img, r):
    out = img.copy()
    mk = S.rr_mask(img.width, img.height, r)
    if mk.size != out.size:
        mk = mk.resize(out.size)
    out.putalpha(mk)
    return out


# ----------------------------------------------------------- backgrounds ---
def _noise_layer(w, h, seed, amp):
    rng = np.random.default_rng(seed)
    n = rng.normal(0, amp, (h // 2 + 1, w // 2 + 1)).astype(np.float32)
    return np.asarray(Image.fromarray(n).resize((w, h), RS.BILINEAR))[..., None]


def poster_bg(si, t, bg):
    kind = bg.get("kind", "dark")
    sc = M.SCENES[si]
    cam = camera(sc, t)
    key = ("bmbg", si, M.W, M.H)

    def make():
        if kind == "light":
            c0 = np.array(col(bg.get("color", "bm_paper"))[:3], np.float32)
            c1 = np.array(col(bg.get("edge", "bm_paper2"))[:3], np.float32)
        else:
            c0 = np.array(col(bg.get("color", "#1b1d1e"))[:3], np.float32)
            c1 = np.array(col(bg.get("edge", "#060707"))[:3], np.float32)
        yy, xx = np.mgrid[0:M.H, 0:M.W].astype(np.float32)
        fx, fy = float(bg.get("cx", 0.5)), float(bg.get("cy", 0.42))
        dd = np.sqrt(((xx / M.W - fx) / 0.75) ** 2 + ((yy / M.H - fy) / 0.62) ** 2)
        q = np.clip(dd, 0, 1)[..., None] ** 1.6
        a = c0 * (1 - q) + c1 * q
        if bg.get("beam", kind != "light"):
            # a soft diagonal shaft of light from the top-left
            u = (xx / M.W * 0.8 + yy / M.H * 0.35)
            beam = np.exp(-((u - float(bg.get("beam_at", 0.55))) / 0.12) ** 2) * (1 - yy / M.H) * 10
            a = a + beam[..., None] * float(bg.get("beam_strength", 1.0))
        a = a + _noise_layer(M.W, M.H, 11 + si, 3.2 if kind != "light" else 2.4)
        return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))

    img = cache_get(key, make).copy()
    for g in bg.get("glow", []):
        sx, sy = to_screen(g.get("x", M.DW / 2), g.get("y", M.DH / 2), cam)
        r = g.get("r", 500) * M.S * cam[2]
        gk = ("bmglow", str(g.get("color")), int(r), float(g.get("strength", 0.35)))

        def mk():
            n = max(8, int(r * 2 / 4))
            yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
            dd = np.sqrt((xx - n / 2) ** 2 + (yy - n / 2) ** 2) / (n / 2)
            a = (np.clip(1 - dd, 0, 1) ** 2.2 * 255 * g.get("strength", 0.35)).astype(np.uint8)
            im = Image.new("RGBA", (n, n), col(g.get("color", accent()))[:3] + (0,))
            im.putalpha(Image.fromarray(a))
            return im.resize((int(r * 2), int(r * 2)), RS.BILINEAR)
        gi = cache_get(gk, mk)
        img.paste(gi, (int(sx - r), int(sy - r)), gi)
    if bg.get("dots"):
        step = float(bg["dots"]) * M.S * cam[2]
        if step > 6:
            d = ImageDraw.Draw(img)
            c = col(bg.get("dot_color", "#ffffff" if kind != "light" else "#000000"))
            c = c[:3]
            alpha = float(bg.get("dot_alpha", 0.09))
            base = np.array(col(bg.get("color", "#1b1d1e" if kind != "light" else "bm_paper"))[:3])
            cc = tuple(int(lerp(base[i], c[i], alpha)) for i in range(3))
            ox = (M.W / 2 - cam[0] * M.S * cam[2]) % step
            oy = (M.H / 2 - cam[1] * M.S * cam[2]) % step
            r = max(1.0, 1.7 * M.S * cam[2])
            region = bg.get("dot_region")  # [x0, y0, x1, y1] design px
            y = oy
            while y < M.H:
                x = ox
                while x < M.W:
                    if region:
                        X0, Y0 = to_screen(region[0], region[1], cam)
                        X1, Y1 = to_screen(region[2], region[3], cam)
                        if not (X0 <= x <= X1 and Y0 <= y <= Y1):
                            x += step
                            continue
                    d.ellipse([x - r, y - r, x + r, y + r], fill=cc)
                    x += step
                y += step
    return img


M.BG_RENDERERS["dark"] = poster_bg
M.BG_RENDERERS["light"] = poster_bg


# ----------------------------------------------------------- transitions ---
def _coord_field(angle):
    key = ("field", M.W, M.H, angle)
    if key not in S.SC:
        a = math.radians(angle)
        yy, xx = np.mgrid[0:M.H, 0:M.W].astype(np.float32)
        u = xx * math.cos(a) + yy * math.sin(a)
        u = (u - u.min()) / (u.max() - u.min())
        S.SC[key] = u
    return S.SC[key]


def tr_wipe(A, B, p, P):
    """an accent band sweeps across: covers A, then uncovers B."""
    u = _coord_field(float(P.get("angle", 20)))
    lead = e_io(clamp(p / 0.62)) * 1.25 - 0.1
    trail = e_io(clamp((p - 0.38) / 0.62)) * 1.25 - 0.1
    a = np.asarray(M.affine_zoom(A, 1 + 0.05 * e_in(p), M.W / 2, M.H / 2), np.float32)
    b = np.asarray(M.affine_zoom(B, 1.08 - 0.08 * e_out(p), M.W / 2, M.H / 2), np.float32)
    c = np.array(col(P.get("color", accent()))[:3], np.float32)
    edge = 0.006
    mA = np.clip((u - lead) / edge, 0, 1)[..., None]           # 1 where A still shows
    mB = np.clip((trail - u) / edge, 0, 1)[..., None]          # 1 where B shows
    out = a * mA + c * (1 - mA)
    out = out * (1 - mB) + b * mB
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def tr_stripes(A, B, p, P):
    """vertical stripes (accent, then dark) rise one after another, then fall away to B."""
    n = int(P.get("n", 5))
    key = ("stripes", M.W, M.H, n)
    if key not in S.SC:
        xx = np.arange(M.W)[None, :]
        S.SC[key] = np.minimum(n - 1, (xx * n // M.W))
    idx = S.SC[key]
    yy = np.arange(M.H, dtype=np.float32)[:, None] / M.H
    out = np.asarray(A, np.float32).copy()
    b = np.asarray(B, np.float32)
    c = np.array(col(P.get("color", accent()))[:3], np.float32)
    dly = idx / max(1, n - 1) * 0.3
    ease = lambda x: x * x * (3 - 2 * x)
    pin = ease(np.clip((p - dly) / 0.42, 0, 1))
    pout = ease(np.clip((p - 0.42 - dly) / 0.42, 0, 1))
    cover = (yy > 1 - pin)
    show_b = (yy < pout) if P.get("dir", "down") == "down" else (yy > 1 - pout)
    out = np.where(cover[..., None], c, out)
    out = np.where(show_b[..., None], b, out)
    return Image.fromarray(out.astype(np.uint8))


def tr_iris(A, B, p, P):
    """an accent disc grows from a point, then B opens inside it."""
    fx, fy = M.sd(P.get("x", M.DW / 2)), M.sd(P.get("y", M.DH / 2))
    key = ("dist", M.W, M.H, int(fx), int(fy))
    if key not in S.SC:
        yy, xx = np.mgrid[0:M.H, 0:M.W].astype(np.float32)
        S.SC[key] = np.sqrt((xx - fx) ** 2 + (yy - fy) ** 2)
    dist = S.SC[key]
    R = math.hypot(max(fx, M.W - fx), max(fy, M.H - fy)) + 4
    r1 = R * e_in(clamp(p / 0.55)) ** 0.9
    r2 = R * e_out(clamp((p - 0.4) / 0.6))
    a = np.asarray(A, np.float32)
    b = np.asarray(M.affine_zoom(B, 1.12 - 0.12 * e_out(clamp((p - 0.4) / 0.6)), fx, fy), np.float32)
    c = np.array(col(P.get("color", accent()))[:3], np.float32)
    ed = max(1.5, M.S * 2)
    m1 = np.clip((r1 - dist) / ed, 0, 1)[..., None]
    m2 = np.clip((r2 - dist) / ed, 0, 1)[..., None]
    out = a * (1 - m1) + c * m1
    out = out * (1 - m2) + b * m2
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def tr_split(A, B, p, P):
    """A splits in two (top/bottom or left/right) and the halves fly apart over B, which pushes in."""
    q = e_in(clamp(p / 0.8))
    out = M.affine_zoom(B, lerp(1.25, 1.0, e_out(p)), M.W / 2, M.H / 2).copy()
    c = col(P.get("color", accent()))
    if P.get("dir", "h") == "v":
        h2 = M.W // 2
        off = int(q * M.W * 0.55)
        out.paste(A.crop((0, 0, h2, M.H)), (-off, 0))
        out.paste(A.crop((h2, 0, M.W, M.H)), (h2 + off, 0))
        if 0 < q < 1:
            ImageDraw.Draw(out).rectangle([h2 - off - 3, 0, h2 - off, M.H], fill=c)
    else:
        h2 = M.H // 2
        off = int(q * M.H * 0.55)
        out.paste(A.crop((0, 0, M.W, h2)), (0, -off))
        out.paste(A.crop((0, h2, M.W, M.H)), (0, h2 + off))
        if 0 < q < 1:
            d = ImageDraw.Draw(out)
            lw = max(2, int(M.S * 6))
            d.rectangle([0, h2 - off - lw, M.W, h2 - off], fill=c)
            d.rectangle([0, h2 + off, M.W, h2 + off + lw], fill=c)
    return out


M.TRANSITIONS.update({"wipe": tr_wipe, "stripes": tr_stripes, "iris": tr_iris, "split": tr_split})
M.TR_DUR.update({"wipe": 0.7, "stripes": 0.8, "iris": 0.7, "split": 0.6})


# ---------------------------------------------------------------- sound ---
_ev_orig = S.sfx_events


def sfx_events():
    ev = _ev_orig()
    for si, sc in enumerate(M.SCENES):
        T0 = M.STARTS[si]
        for L in sc.get("layers", []):
            if L.get("sfx") is False:
                continue
            typ = L.get("type")
            T = T0 + float(L.get("at", 0))
            if typ == "title":
                lines, o = tb_lines(L)
                an = L.get("anim", o["anim"])
                if an == "slam":
                    for i in range(len(lines)):
                        ev.append((T + i * o["stagger"] + 0.1, "thud", 0.35, 0.8))
                else:
                    ev.append((T, "swish", 0.3 + 0.08 * len(lines), 0.8))
            elif typ == "button":
                ev.append((T + 0.05, "click", 0.12, 0.8))
            elif typ == "ribbon":
                ev.append((T, "whoosh", float(L.get("dur", 0.9)) * 1.1, 0.45))
            elif typ == "ring":
                ev.append((T, "swish", float(L.get("dur", 1.2)), 0.5))
            elif typ == "object" and L.get("object") == "puzzle":
                sn = float(L.get("snap", float(L.get("at", 0)) + 0.6))
                ev += [(T0 + sn - 0.02, "click", 0.12, 1.2), (T0 + sn, "thud", 0.3, 0.7)]
            elif typ == "device":
                if L.get("device", "laptop") == "laptop":
                    ev.append((T + float(L.get("open_delay", 0)) + 0.35, "click", 0.12, 0.7))
                if L.get("count") is not None:
                    cd = float(L.get("chart_dur", 1.6))
                    st0 = T + float(L.get("chart_delay", 0.5))
                    for kk in range(int(cd * 10)):
                        ev.append((st0 + cd * (1 - (1 - kk / (cd * 10)) ** 0.5), "tick", 0.03, 0.5))
            elif typ == "stat":
                cd = float(L.get("dur", 1.2))
                for kk in range(int(cd * 14)):
                    ev.append((T + float(L.get("delay", 0.1)) + cd * (1 - (1 - kk / (cd * 14)) ** 0.5), "tick", 0.03, 0.7))
            elif typ == "grid":
                ev.append((T, "whoosh", 1.2, 0.7))
    return ev


S.sfx_events = sfx_events
M.sfx_events = sfx_events


# ----------------------------------------------------------------- spec ---
_load_prev = M.load_spec


def load_spec(path, scale=None):
    had_size = None
    import json
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        had_size = "width" in raw or "height" in raw
    except Exception:
        raw = {}
    _load_prev(path, scale)
    if not had_size:      # this plugin defaults to 9:16 portrait
        k = scale or 1.0
        M.DW, M.DH = 1080, 1920
        M.W, M.H = int(round(1080 * k / 2) * 2), int(round(1920 * k / 2) * 2)
        M.S = M.W / 1080.0
    if "theme" not in raw:
        M.THEME = dict(M.THEMES["brand"])
    M.SPEC.setdefault("grain", 0.035)
    M.SPEC.setdefault("vignette", 0.12)
    au = M.SPEC.get("audio", {})
    if au.get("music") == "auto":
        au["music"] = {"bpm": 112, "root": 45, "progression": [[0, 3, 7], [8, 12, 15], [3, 7, 10], [10, 14, 17]],
                       "bass": [0, 8, 3, 10]}
    for si, sc in enumerate(M.SCENES):
        for L in sc.get("layers", []):
            L["_si"] = si
            if L.get("type") == "logo":
                L.setdefault("sfx", False)
    _TILES.clear()
    S.SC.clear()


M.load_spec = load_spec
S.load_spec = load_spec

if __name__ == "__main__":
    M.main()
