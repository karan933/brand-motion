#!/usr/bin/env python3
"""
saas-motion: clean "product demo" motion graphics in code, in the look of modern
SaaS launch videos. A white page, bold headlines whose key phrase sits on a tinted
highlight, words that blur in one by one, interface pieces drawn crisply (search
and URL bars that type, handwritten "+ word" inserts, keycaps, a cursor that
clicks, video cards, transcripts, tab bars, dropdown menus, toasts, file icons,
chat bubbles, browser windows, checklists, counters, an end logo card), a scene
camera that pushes in and pans across the UI with everything redrawn sharp at
every zoom, and blur-zoom / zoom-out / slide / blur transitions, with automatic
UI sound effects and an optional built-in music bed. Built on the paper-motion
engine (motion.py): its layers and transitions also work here.

    python saasmotion.py spec.json -o out.mp4        # full render
    python saasmotion.py spec.json --preview -o p.mp4
    python saasmotion.py spec.json --stills 1.2,4.5  # PNG stills
    python saasmotion.py spec.json --sheet           # contact sheet
    python saasmotion.py --doctor

See ../reference/SPEC.md for the format.
"""
import math
import os
import random
import re
import sys
import wave

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import motion as M  # noqa: E402
from motion import RS, clamp, lerp, e_out, e_in, e_io, e_back  # noqa: E402

# ------------------------------------------------------------- palette ---
M.PALETTE.update({
    "s_bg": "#ffffff", "s_ink": "#111111", "s_grey": "#6b7280", "s_mute": "#9ca3af", "s_line": "#e5e7eb",
    "s_soft": "#f3f4f6", "blue": "#1a73e8", "green": "#188038", "amber": "#e37400", "red2": "#d93025",
    "purple": "#7c3aed", "orange": "#ff5a00", "pink": "#e8467c", "teal": "#0f9d8a", "yt_red": "#ff0033",
})
# highlight colour name -> (text colour, tint)
HL = {"blue": ("#1a73e8", "#e3edfd"), "green": ("#188038", "#e3f4e8"), "red": ("#d93025", "#fde7e5"),
      "amber": ("#c25e00", "#fef1d8"), "purple": ("#7c3aed", "#efe8fe"), "orange": ("#f05a00", "#ffeedf"),
      "pink": ("#d6336c", "#fde6ef"), "teal": ("#0b8a78", "#dcf5f1"), "ink": ("#111111", "#eeeeee")}
M.THEMES["saas"] = {"bg": "s_bg", "ink": "s_ink", "tape": "blue", "accent": "blue", "mark": "s_ink", "label": "white"}
M.FONT_FILES.update({
    "ui": ["segoeuib.ttf", "inter-bold.ttf", "sf-pro-display-bold.otf", "helveticaneue-bold.ttf",
           "arialbd.ttf", "dejavusans-bold.ttf", "liberationsans-bold.ttf"],
    "ui_semibold": ["seguisb.ttf", "inter-semibold.ttf", "sf-pro-display-semibold.otf", "segoeuib.ttf",
                    "arialbd.ttf", "dejavusans-bold.ttf"],
    "ui_regular": ["segoeui.ttf", "inter-regular.ttf", "sf-pro-display-regular.otf", "helveticaneue.ttf",
                   "arial.ttf", "dejavusans.ttf", "liberationsans-regular.ttf"],
    "ui_black": ["seguibl.ttf", "inter-black.ttf", "ariblk.ttf", "segoeuib.ttf", "arialbd.ttf", "dejavusans-bold.ttf"],
    "hand": ["inkfree.ttf", "caveat-bold.ttf", "patrickhand-regular.ttf", "segoepr.ttf", "comic.ttf", "dejavusans.ttf"],
    "code": ["consola.ttf", "jetbrainsmono-regular.ttf", "menlo.ttc", "dejavusansmono.ttf", "cour.ttf"],
})

SAFE = {"cache_max": 500}
SC = {}  # sprite cache (bounded)


def cache_get(key, fn):
    if key in SC:
        return SC[key]
    if len(SC) > SAFE["cache_max"]:
        SC.clear()
    v = fn()
    SC[key] = v
    return v


# ------------------------------------------------------------- helpers ---
def kf(v, t, default=0.0):
    """number, or keyframes [[t, value], [t, value, ease], ...] in scene seconds."""
    if v is None:
        return default
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, list) and v and isinstance(v[0], (list, tuple)):
        pts = sorted(v, key=lambda q: q[0])
        if t <= pts[0][0]:
            return float(pts[0][1])
        for a, b in zip(pts, pts[1:]):
            if t <= b[0]:
                q = (t - a[0]) / max(1e-6, b[0] - a[0])
                ease = b[2] if len(b) > 2 else "io"
                q = EASE.get(ease, lambda x: x)(q)
                return lerp(a[1], b[1], q)
        return float(pts[-1][1])
    return default


def e_smooth(t):
    t = clamp(t)
    return t * t * t * (t * (t * 6 - 15) + 10)


EASE = {"io": e_io, "out": e_out, "in": e_in, "back": e_back, "linear": lambda x: x, "smooth": e_smooth}


def step_at(v, t, default=None):
    """[[t, value], ...] -> the value of the last key at or before t (no interpolation)."""
    if not isinstance(v, list):
        return v if v is not None else default
    cur = default
    for row in sorted(v, key=lambda q: q[0]):
        if t >= row[0]:
            cur = row[1]
    return cur


def col(c, a=255):
    r = M.rgba(c, "s_ink")
    return (r[0], r[1], r[2], a if len(r) < 4 or r[3] == 255 else r[3])


def hl_pair(name):
    if name in HL:
        return HL[name]
    c = col(name)
    tint = tuple(int(lerp(255, v, 0.13)) for v in c[:3])
    return ("#%02x%02x%02x" % c[:3], "#%02x%02x%02x" % tint)


def font(kind, px):
    return M.get_font(kind, max(6, int(round(px))))


def tw(f, s):
    return f.getlength(s) if s else 0.0


def rr_mask(w, h, r):
    """antialiased rounded-rectangle mask (drawn at 3x, reduced)."""
    w, h, r = max(1, int(round(w))), max(1, int(round(h))), max(0, int(round(r)))
    def make():
        k = 3
        m = Image.new("L", (w * k, h * k), 0)
        ImageDraw.Draw(m).rounded_rectangle([0, 0, w * k - 1, h * k - 1], radius=min(r * k, h * k // 2, w * k // 2), fill=255)
        return m.resize((w, h), RS.LANCZOS)
    if w * h > 4_000_000:
        m = Image.new("L", (w, h), 0)
        ImageDraw.Draw(m).rounded_rectangle([0, 0, w - 1, h - 1], radius=min(r, h // 2, w // 2), fill=255)
        return m
    return cache_get(("rr", w, h, r), make)


def circle_mask(d):
    return rr_mask(d, d, d / 2)


def panel(w, h, r, fill="#ffffff", border=None, bw=1.5):
    w, h = max(1, int(round(w))), max(1, int(round(h)))
    img = Image.new("RGBA", (w, h), col(fill))
    m = rr_mask(w, h, r)
    if border:
        b = Image.new("RGBA", (w, h), col(border))
        bwp = max(1, int(round(bw)))
        inner = rr_mask(w - 2 * bwp, h - 2 * bwp, max(0, r - bwp))
        im2 = Image.new("L", (w, h), 0)
        im2.paste(inner, (bwp, bwp))
        b.paste(img, (0, 0), im2)
        img = b
    img.putalpha(ImageChops.multiply(img.getchannel("A"), m))
    return img


def shadowed(img, k, blur=26, dy=12, alpha=0.13, spread=0):
    """put a soft drop shadow under an RGBA sprite; returns (new image, offset x, offset y)."""
    pad = int(blur * k * 2.2 + abs(dy * k)) + 2
    W2, H2 = img.width + pad * 2, img.height + pad * 2
    a = img.getchannel("A")
    q = 4
    sm = Image.new("L", (max(1, W2 // q), max(1, H2 // q)), 0)
    a_s = a.resize((max(1, img.width // q), max(1, img.height // q)), RS.BILINEAR)
    sm.paste(a_s, (pad // q, int((pad + dy * k) // q)))
    sm = sm.filter(ImageFilter.GaussianBlur(max(0.5, blur * k / q)))
    sm = sm.resize((W2, H2), RS.BILINEAR).point(lambda v: int(v * alpha))
    out = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    out.putalpha(sm)
    out.alpha_composite(img, (pad, pad))
    return out, pad, pad


def text_lines(text, f, maxw):
    out = []
    for para in str(text).split("\n"):
        words, cur = para.split(" "), ""
        for wd in words:
            t2 = (cur + " " + wd) if cur else wd
            if tw(f, t2) > maxw and cur:
                out.append(cur)
                cur = wd
            else:
                cur = t2
        out.append(cur)
    return out


def icon(d, name, cx, cy, s, c, wdt=None):
    """simple vector icons, s = size in px."""
    c = col(c)
    w = max(1, int(wdt or s * 0.11))
    h = s / 2
    if name == "globe":
        d.ellipse([cx - h, cy - h, cx + h, cy + h], outline=c, width=w)
        d.ellipse([cx - h * 0.42, cy - h, cx + h * 0.42, cy + h], outline=c, width=w)
        d.line([cx - h, cy, cx + h, cy], fill=c, width=w)
    elif name == "search":
        r = h * 0.62
        d.ellipse([cx - h * 0.9, cy - h * 0.9, cx - h * 0.9 + 2 * r, cy - h * 0.9 + 2 * r], outline=c, width=w + 1)
        d.line([cx + h * 0.25, cy + h * 0.25, cx + h * 0.9, cy + h * 0.9], fill=c, width=w + 2)
    elif name == "lock":
        d.rounded_rectangle([cx - h * 0.7, cy - h * 0.1, cx + h * 0.7, cy + h * 0.85], radius=int(h * 0.15), fill=c)
        d.arc([cx - h * 0.45, cy - h * 0.85, cx + h * 0.45, cy + h * 0.2], 180, 360, fill=c, width=w + 1)
    elif name == "check":
        d.line([(cx - h * 0.55, cy + h * 0.02), (cx - h * 0.15, cy + h * 0.42), (cx + h * 0.6, cy - h * 0.42)],
               fill=c, width=w + 2, joint="curve")
    elif name == "cross":
        d.line([cx - h * 0.42, cy - h * 0.42, cx + h * 0.42, cy + h * 0.42], fill=c, width=w + 2)
        d.line([cx - h * 0.42, cy + h * 0.42, cx + h * 0.42, cy - h * 0.42], fill=c, width=w + 2)
    elif name == "play":
        d.polygon([(cx - h * 0.4, cy - h * 0.55), (cx - h * 0.4, cy + h * 0.55), (cx + h * 0.6, cy)], fill=c)
    elif name == "link":
        for o in (-1, 1):
            d.rounded_rectangle([cx - h * 0.9 + o * h * 0.35, cy - h * 0.32, cx + h * 0.2 + o * h * 0.35, cy + h * 0.32],
                                radius=int(h * 0.32), outline=c, width=w)
    elif name == "download":
        d.line([cx, cy - h * 0.8, cx, cy + h * 0.3], fill=c, width=w + 1)
        d.line([(cx - h * 0.45, cy - h * 0.1), (cx, cy + h * 0.35), (cx + h * 0.45, cy - h * 0.1)], fill=c, width=w + 1)
        d.line([cx - h * 0.8, cy + h * 0.8, cx + h * 0.8, cy + h * 0.8], fill=c, width=w + 1)
    elif name == "star":
        pts = []
        for i in range(10):
            r = h if i % 2 == 0 else h * 0.45
            a = -math.pi / 2 + i * math.pi / 5
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        d.polygon(pts, fill=c)
    elif name == "spark":
        pts = []
        for i in range(8):
            r = h if i % 2 == 0 else h * 0.3
            a = -math.pi / 2 + i * math.pi / 4
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        d.polygon(pts, fill=c)
    elif name == "bolt":
        d.polygon([(cx + h * 0.1, cy - h), (cx - h * 0.6, cy + h * 0.15), (cx - h * 0.05, cy + h * 0.15),
                   (cx - h * 0.2, cy + h), (cx + h * 0.6, cy - h * 0.2), (cx + h * 0.02, cy - h * 0.2)], fill=c)
    elif name == "clap":
        d.rounded_rectangle([cx - h * 0.85, cy - h * 0.25, cx + h * 0.85, cy + h * 0.8], radius=int(h * 0.12), fill=c)
        d.polygon([(cx - h * 0.85, cy - h * 0.38), (cx + h * 0.8, cy - h * 0.8), (cx + h * 0.88, cy - h * 0.5),
                   (cx - h * 0.78, cy - h * 0.08)], fill=c)
    elif name == "dot":
        d.ellipse([cx - h * 0.7, cy - h * 0.7, cx + h * 0.7, cy + h * 0.7], fill=c)
    elif name == "enter":
        d.line([(cx + h * 0.6, cy - h * 0.6), (cx + h * 0.6, cy + h * 0.15), (cx - h * 0.55, cy + h * 0.15)], fill=c, width=w)
        d.line([(cx - h * 0.25, cy - h * 0.15), (cx - h * 0.6, cy + h * 0.15), (cx - h * 0.25, cy + h * 0.45)], fill=c, width=w)
    elif name == "arrow":
        d.line([cx - h * 0.7, cy, cx + h * 0.6, cy], fill=c, width=w + 1)
        d.line([(cx + h * 0.15, cy - h * 0.5), (cx + h * 0.7, cy), (cx + h * 0.15, cy + h * 0.5)], fill=c, width=w + 1)
    elif name == "doc":
        d.rounded_rectangle([cx - h * 0.6, cy - h * 0.8, cx + h * 0.6, cy + h * 0.8], radius=int(h * 0.12), outline=c, width=w)
        for j in range(3):
            d.line([cx - h * 0.35, cy - h * 0.35 + j * h * 0.35, cx + h * 0.35, cy - h * 0.35 + j * h * 0.35], fill=c, width=w)
    elif name == "share":
        d.line([cx, cy - h * 0.8, cx, cy + h * 0.2], fill=c, width=w + 1)
        d.line([(cx - h * 0.4, cy - h * 0.4), (cx, cy - h * 0.8), (cx + h * 0.4, cy - h * 0.4)], fill=c, width=w + 1)
        d.line([(cx - h * 0.7, cy - h * 0.1), (cx - h * 0.7, cy + h * 0.8), (cx + h * 0.7, cy + h * 0.8), (cx + h * 0.7, cy - h * 0.1)], fill=c, width=w)
    elif name == "pin":
        d.ellipse([cx - h * 0.6, cy - h * 0.95, cx + h * 0.6, cy + h * 0.25], fill=c)
        d.polygon([(cx - h * 0.5, cy - h * 0.15), (cx + h * 0.5, cy - h * 0.15), (cx, cy + h)], fill=c)
        d.ellipse([cx - h * 0.22, cy - h * 0.57, cx + h * 0.22, cy - h * 0.13], fill=(255, 255, 255, 255))


def load_img(src):
    p = src if os.path.isabs(src) else os.path.join(M.SPEC_DIR, src)
    return cache_get(("img", p), lambda: Image.open(p).convert("RGBA"))


def cover(img, w, h):
    w, h = max(1, int(w)), max(1, int(h))
    s = max(w / img.width, h / img.height)
    im = img.resize((max(1, int(img.width * s + 0.5)), max(1, int(img.height * s + 0.5))), RS.LANCZOS)
    x0, y0 = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x0, y0, x0 + w, y0 + h))


# --------------------------------------------------------------- camera ---
def camera(sc, t):
    c = sc.get("cam", {}) or {}
    dur = float(sc.get("dur", 2.5))
    if isinstance(c, list):        # [[t, x, y, zoom(, ease)], ...]
        c = {"x": [[r[0], r[1]] + list(r[4:5]) for r in c], "y": [[r[0], r[2]] + list(r[4:5]) for r in c],
             "zoom": [[r[0], r[3]] + list(r[4:5]) for r in c]}
    z = kf(c.get("zoom"), t, 1.0)
    push = c.get("push", M.SPEC.get("camera_push", 0.035))
    z *= 1 + push * e_io(clamp(t / max(dur, 0.01)))
    x = kf(c.get("x"), t, M.DW / 2)
    y = kf(c.get("y"), t, M.DH / 2)
    for p in c.get("punch", []):  # [t, amount]
        q = t - p[0]
        if q >= 0:
            z *= 1 + p[1] * math.sin(math.pi * clamp(q / 0.35)) * (1 if q < 0.35 else 0)
    return x, y, z


def to_screen(x, y, cam):
    cx, cy, z = cam
    return (x - cx) * z * M.S + M.W / 2, (y - cy) * z * M.S + M.H / 2


# ------------------------------------------------------- layer animation ---
ENTER = {"blur": 0.55, "rise": 0.5, "pop": 0.42, "fade": 0.35, "zoom": 0.5, "drop": 0.6, "write": 0.6,
         "slide_left": 0.5, "slide_right": 0.5, "slide_up": 0.5, "slide_down": 0.5, "scale_x": 0.45, "none": 0.0}
EXIT = {"fade": 0.3, "blur": 0.4, "shrink": 0.35, "slide_left": 0.4, "slide_right": 0.4, "slide_up": 0.4,
        "slide_down": 0.4, "zoom_out": 0.4}
SLIDE = {"slide_left": (-1, 0), "slide_right": (1, 0), "slide_up": (0, 1), "slide_down": (0, -1)}


def enter_state(name, p):
    st = dict(scale=1.0, sx=1.0, alpha=1.0, blur=0.0, dx=0.0, dy=0.0, rot=0.0, clip=1.0)
    q = e_out(p)
    if name == "blur":
        st.update(alpha=clamp(p * 1.7), blur=(1 - q) * 16, scale=1 + 0.06 * (1 - q))
    elif name == "rise":
        st.update(dy=46 * (1 - q), alpha=clamp(p * 1.6), blur=(1 - q) * 6)
    elif name == "pop":
        st.update(scale=max(0.0, e_back(p, 1.6)), alpha=clamp(p * 4))
    elif name == "fade":
        st.update(alpha=p)
    elif name == "zoom":
        st.update(scale=lerp(0.55, 1, q), alpha=clamp(p * 2), blur=(1 - q) * 10)
    elif name == "drop":
        st.update(dy=-300 * (1 - e_back(p, 1.3)), alpha=clamp(p * 5))
    elif name in SLIDE:
        dx, dy = SLIDE[name]
        st.update(dx=-dx * 420 * (1 - q), dy=dy * 420 * (1 - q), blur=(1 - q) * 12, alpha=clamp(p * 2.5))
    elif name == "write":
        st.update(clip=e_io(p))
    elif name == "scale_x":
        st.update(sx=max(0.01, e_out(p)), alpha=clamp(p * 3))
    return st


def exit_state(name, p):
    st = dict(scale=1.0, alpha=1.0, blur=0.0, dx=0.0, dy=0.0)
    q = e_in(p)
    if name == "blur":
        st.update(alpha=1 - q, blur=q * 16, scale=1 + 0.05 * q)
    elif name == "shrink":
        st.update(alpha=1 - q, scale=1 - 0.35 * q)
    elif name == "zoom_out":
        st.update(alpha=1 - q, scale=1 + 0.5 * q, blur=q * 10)
    elif name in SLIDE:
        dx, dy = SLIDE[name]
        st.update(dx=-dx * 420 * q, dy=dy * 420 * q, alpha=1 - q, blur=q * 10)
    else:
        st.update(alpha=1 - q)
    return st


def layer_state(L, t, cam, default_anim="blur"):
    at = float(L.get("at", 0))
    if t < at:
        return None
    name = L.get("anim", default_anim)
    d = float(L.get("adur", ENTER.get(name, 0.45)))
    st = enter_state(name, clamp((t - at) / d) if d > 0 else 1.0)
    out = L.get("out")
    if out is not None:
        oname = L.get("out_anim", "fade")
        od = float(L.get("out_dur", EXIT.get(oname, 0.35)))
        if t >= out + od:
            return None
        if t > out:
            ex = exit_state(oname, (t - out) / od)
            st["alpha"] *= ex["alpha"]; st["scale"] *= ex["scale"]; st["blur"] += ex["blur"]
            st["dx"] += ex["dx"]; st["dy"] += ex["dy"]
    x = kf(L.get("x"), t, M.DW / 2) + kf(L.get("dx"), t, 0) + st["dx"]
    y = kf(L.get("y"), t, M.DH / 2) + kf(L.get("dy"), t, 0) + st["dy"]
    fl = float(L.get("float", 0))
    if fl:
        ph = (sum(map(ord, str(L.get("x")) + str(L.get("y")))) % 100) / 100 * 6.28
        y += math.sin(t * 1.6 + ph) * 6 * fl
    sx, sy = to_screen(x, y, cam)
    z = cam[2]
    k = M.S * z * kf(L.get("scale"), t, 1.0)
    st.update(x=sx, y=sy, k=k, alpha=st["alpha"] * kf(L.get("opacity"), t, 1.0),
              blur=st["blur"] * M.S * z, rot=st["rot"] + kf(L.get("rot"), t, 0.0), t=t, at=at)
    return st


def kq_of(k):
    return 2 ** (round(math.log2(max(1e-3, k)) * 8) / 8)


def put(canvas, spr, ax, ay, x, y, scale=1.0, alpha=1.0, blur=0.0, rot=0.0, clip=1.0, sx=1.0):
    """paste sprite so that its anchor (ax, ay) lands on (x, y), scaled, rotated, blurred, faded."""
    if spr is None or alpha <= 0.004 or scale <= 0.01:
        return
    if clip < 0.999:
        if clip <= 0:
            return
        spr = spr.crop((0, 0, max(1, int(spr.width * clip)), spr.height))
    if abs(rot) > 0.05:
        cx0, cy0 = spr.width / 2, spr.height / 2
        vx, vy = ax - cx0, ay - cy0
        spr = spr.rotate(rot, RS.BICUBIC, expand=True)
        a = math.radians(rot)
        ax = spr.width / 2 + vx * math.cos(a) + vy * math.sin(a)
        ay = spr.height / 2 - vx * math.sin(a) + vy * math.cos(a)
    scx, scy = scale * sx, scale
    x0, y0 = x - ax * scx, y - ay * scy
    w, h = spr.width * scx, spr.height * scy
    W, H = canvas.size
    m = blur * 3 + 2
    if x0 > W + m or y0 > H + m or x0 + w < -m or y0 + h < -m:
        return
    # crop the source to the visible part before scaling (big zooms stay cheap)
    cx0 = max(0.0, (-x0 - m) / scx); cy0 = max(0.0, (-y0 - m) / scy)
    cx1 = min(float(spr.width), (W - x0 + m) / scx); cy1 = min(float(spr.height), (H - y0 + m) / scy)
    if cx1 - cx0 < 1 or cy1 - cy0 < 1:
        return
    ix0, iy0, ix1, iy1 = int(cx0), int(cy0), int(math.ceil(cx1)), int(math.ceil(cy1))
    if (ix0, iy0, ix1, iy1) != (0, 0, spr.width, spr.height):
        spr = spr.crop((ix0, iy0, ix1, iy1))
    nw, nh = max(1, int(round(spr.width * scx))), max(1, int(round(spr.height * scy))
                                                     )
    px, py = x0 + ix0 * scx, y0 + iy0 * scy
    if scx >= 0.7 and scy >= 0.7:
        # sub-pixel placement: resample with the fractional offset so slow moves don't step pixel by pixel
        ix, iy = math.floor(px), math.floor(py)
        fx, fy = px - ix, py - iy
        tw_ = int(math.ceil(spr.width * scx + fx)) + 1
        th_ = int(math.ceil(spr.height * scy + fy)) + 1
        spr = spr.convert("RGBa").transform((tw_, th_), Image.Transform.AFFINE,
                                            (1 / scx, 0, -fx / scx, 0, 1 / scy, -fy / scy), RS.BICUBIC).convert("RGBA")
        px, py = ix, iy
    elif (nw, nh) != spr.size:
        spr = spr.resize((nw, nh), RS.BILINEAR, reducing_gap=2.0 if scx < 0.7 else None)
    if blur > 0.6:
        b = int(blur * 2) + 2
        big = Image.new("RGBA", (spr.width + 2 * b, spr.height + 2 * b), (0, 0, 0, 0))
        big.paste(spr, (b, b))
        if blur > 6 and spr.width * spr.height > 250_000:
            q = 3
            sm = big.resize((max(1, big.width // q), max(1, big.height // q)), RS.BILINEAR)
            spr = sm.filter(ImageFilter.GaussianBlur(blur / q)).resize(big.size, RS.BILINEAR)
        else:
            spr = big.filter(ImageFilter.GaussianBlur(blur))
        px -= b; py -= b
    if alpha < 0.996:
        spr = spr.copy()
        spr.putalpha(spr.getchannel("A").point(lambda v: int(v * alpha)))
    canvas.paste(spr, (int(round(px)), int(round(py))), spr)


# -------------------------------------------------------------- layers ---
NATIVE = {}      # type -> dict(draw=fn(canvas, L, st, key), anim=default entrance)


def native(typ, anim="blur"):
    def deco(fn):
        NATIVE[typ] = dict(draw=fn, anim=anim)
        return fn
    return deco


def simple(typ, anim="blur", dyn=None):
    """layer whose sprite depends on (k, dyn(L, t)); cached."""
    def deco(build):
        def draw(canvas, L, st, key):
            kq = kq_of(st["k"])
            s = dyn(L, st["t"]) if dyn else None
            spr, ax, ay = cache_get((key, kq, s), lambda: build(L, kq, s))
            put(canvas, spr, ax, ay, st["x"], st["y"], st["k"] / kq * st["scale"], st["alpha"], st["blur"],
                st["rot"], st["clip"], st["sx"])
        NATIVE[typ] = dict(draw=draw, anim=anim)
        return build
    return deco


# ---- headline: bold words, [phrase|colour] highlights, word-by-word blur-in
MARK = re.compile(r"\[([^\]|]+)(?:\|([^\]]+))?\]")


def parse_headline(text, default_hl):
    """-> lines of [(word, hl or None, phrase id)]"""
    lines, pid = [], 0
    for para in str(text).split("\n"):
        toks, pos = [], 0
        for m in MARK.finditer(para):
            for wd in para[pos:m.start()].split():
                toks.append((wd, None, None))
            pid += 1
            for wd in m.group(1).split():
                toks.append((wd, m.group(2) or default_hl, pid))
            pos = m.end()
        for wd in para[pos:].split():
            toks.append((wd, None, None))
        lines.append(toks)
    return lines


def headline_layout(L, k):
    size = float(L.get("size", 84)) * k
    f = font(L.get("font", "ui"), size)
    lines = parse_headline(L.get("text", ""), L.get("hl", "blue"))
    sp = tw(f, " ")
    padx = size * 0.16
    lh = size * float(L.get("leading", 1.2))
    asc, desc = f.getmetrics()
    style = L.get("hl_style", "box")
    words, rows = [], []
    for li, toks in enumerate(lines):
        x, items = 0.0, []
        for i, (wd, h, pid) in enumerate(toks):
            prev = toks[i - 1][2] if i else None
            if i:
                x += sp
                if style in ("box", "marker") and pid != prev:
                    x += padx * 0.8
            w = tw(f, wd)
            items.append([wd, h, pid, x, w])
            x += w
        rows.append((items, x))
    maxw = max([r[1] for r in rows] + [1])
    align = L.get("align", "center")
    for li, (items, lw) in enumerate(rows):
        ox = (maxw - lw) / 2 if align == "center" else (maxw - lw if align == "right" else 0)
        for it in items:
            words.append(dict(text=it[0], hl=it[1], pid=it[2], x=it[3] + ox + padx * 1.5, w=it[4],
                              base=padx + li * lh + asc, line=li))
    boxes = {}
    for wd in words:
        if wd["pid"] is None:
            continue
        key = (wd["pid"], wd["line"])
        b = boxes.setdefault(key, dict(x0=1e9, x1=-1e9, base=wd["base"], hl=wd["hl"], pid=wd["pid"]))
        b["x0"] = min(b["x0"], wd["x"]); b["x1"] = max(b["x1"], wd["x"] + wd["w"])
    Wt = maxw + padx * 3
    Ht = padx * 2 + lh * (len(rows) - 1) + asc + desc
    return dict(f=f, words=words, boxes=list(boxes.values()), W=int(Wt) + 2, H=int(Ht) + 2, size=size,
                padx=padx, asc=asc, desc=desc)


def word_sprite(f, text, color):
    key = ("word", id(f), text, color)
    def make():
        w = int(tw(f, text)) + 4
        asc, desc = f.getmetrics()
        im = Image.new("RGBA", (w, asc + desc + 4), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((2, 2 + asc), text, font=f, fill=col(color), anchor="ls")
        return im
    return cache_get(key, make)


@native("headline", anim="none")
def draw_headline(canvas, L, st, key):
    kq = kq_of(st["k"])
    lay = cache_get((key, "lay", kq), lambda: headline_layout(L, kq))
    t = st["t"]
    at = st["at"]
    n = len(lay["words"])
    times = L.get("times")
    stagger = float(L.get("stagger", 0.09))
    wanim = L.get("word_anim", "blur")
    wd_d = float(L.get("word_dur", 0.45))
    style = L.get("hl_style", "box")
    ink = L.get("color", "s_ink")
    img = Image.new("RGBA", (lay["W"], lay["H"] + int(lay["size"] * 0.4)), (0, 0, 0, 0))
    size = lay["size"]
    phrase_t = {}
    wt = []
    for i, wd in enumerate(lay["words"]):
        ti = float(times[i]) if times and i < len(times) else at + i * stagger
        wt.append(ti)
        if wd["pid"] is not None:
            phrase_t.setdefault(wd["pid"], ti)
    # highlight boxes under the words
    for b in lay["boxes"]:
        t0 = phrase_t.get(b["pid"], at) + float(L.get("hl_delay", 0.12))
        p = clamp((t - t0) / 0.4)
        if p <= 0:
            continue
        tc, tint = hl_pair(b["hl"])
        x0 = b["x0"] - lay["padx"]; x1 = b["x1"] + lay["padx"]
        x1p = x0 + (x1 - x0) * e_out(p)
        top = b["base"] - lay["asc"] * 0.9; bot = b["base"] + lay["desc"] * 0.9
        if style == "box":
            bx = panel(max(2, x1p - x0), bot - top, size * 0.16, tint)
            img.alpha_composite(bx, (int(x0), int(top)))
        elif style == "marker":
            bx = panel(max(2, x1p - x0), (bot - top) * 0.55, size * 0.08, tint)
            img.alpha_composite(bx, (int(x0), int(bot - (bot - top) * 0.55)))
        elif style == "underline":
            bx = panel(max(2, x1p - x0 - lay["padx"]), size * 0.08, size * 0.04, tc)
            img.alpha_composite(bx, (int(x0 + lay["padx"] / 2), int(bot - size * 0.02)))
    for i, wd in enumerate(lay["words"]):
        p = (t - wt[i]) / wd_d if wd_d > 0 else 1.0
        if p <= 0:
            continue
        p = clamp(p)
        c = hl_pair(wd["hl"])[0] if wd["hl"] and style != "none" else ink
        spr = word_sprite(lay["f"], wd["text"], c)
        q = e_out(p)
        alpha, blur, dy, sc = 1.0, 0.0, 0.0, 1.0
        if wanim == "blur":
            alpha, blur, sc = clamp(p * 1.8), (1 - q) * size * 0.16, 1 + 0.05 * (1 - q)
        elif wanim == "rise":
            alpha, dy, blur = clamp(p * 1.6), (1 - q) * size * 0.45, (1 - q) * size * 0.05
        elif wanim == "pop":
            alpha, sc = clamp(p * 4), max(0.01, e_back(p, 1.6))
        elif wanim == "fade":
            alpha = p
        wx = wd["x"] + wd["w"] / 2
        wy = wd["base"] - lay["asc"] / 2 + dy
        put(img, spr, spr.width / 2, 2 + lay["asc"] / 2, wx, wy, sc, alpha, blur)
    ax, ay = lay["W"] / 2, lay["H"] / 2
    put(canvas, img, ax, ay, st["x"], st["y"], st["k"] / kq * st["scale"], st["alpha"], st["blur"], st["rot"],
        st["clip"], st["sx"])


# ---- searchbar / urlbar: typing, coloured inserts with handwritten notes, caret
def bar_text(L, t):
    """-> (list of (char, kind)), caret index, list of notes (text, start idx, end idx, p)"""
    base = L.get("prefix", "")
    chars = [[c, "base"] for c in base]
    typed = L.get("text", "")
    cps = float(L.get("cps", 18))
    t0 = float(L.get("type_at", float(L.get("at", 0)) + 0.25))
    n = int(clamp((t - t0) * cps / max(1, len(typed)), 0, 1) * len(typed)) if typed else 0
    chars += [[c, "base"] for c in typed[:n]]
    caret = len(chars)
    full = base + typed
    dim = L.get("dim_from")
    if dim and dim in full:
        di = full.index(dim)
        for i, ch in enumerate(chars):
            if i >= di:
                ch[1] = "dim"
    notes = []
    shift = {}
    for ins in L.get("inserts", []):
        ta = float(ins["at"])
        if t < ta:
            continue
        txt = ins["text"]
        m = int(clamp((t - ta) * float(ins.get("cps", 10)) / max(1, len(txt))) * len(txt))
        pos = int(ins.get("pos", 0))
        pos += sum(v for kk, v in shift.items() if kk <= pos)
        for j, c in enumerate(txt[:m]):
            chars.insert(pos + j, [c, "ins"])
        shift[pos] = len(txt)
        caret = pos + m
        if ins.get("note"):
            notes.append((ins["note"], pos, pos + len(txt), clamp((t - ta) / 0.55), ins.get("note_color")))
    if L.get("text_final") and t >= float(L.get("final_at", 1e9)):
        chars = [[c, "base"] for c in L["text_final"]]
    return chars, caret, notes


def bar_dyn(L, t):
    chars, caret, notes = bar_text(L, t)
    blink = int(t * 2.2) % 2 == 0
    c_until = float(L.get("caret_until", 1e9))
    show = L.get("caret", True) and t < c_until and (blink or t - float(L.get("at", 0)) < 0.2)
    return ("".join(c for c, _ in chars), "".join(kd[0] for _, kd in chars), caret, bool(show),
            tuple((n[0], n[1], n[2], round(n[3], 2), n[4]) for n in notes),
            round(clamp((t - float(L.get("focus_at", 1e9))) / 0.25), 2))


@simple("searchbar", anim="blur", dyn=bar_dyn)
def build_searchbar(L, k, s):
    text, kinds, caret, show, notes, focus = s
    w, h = float(L.get("w", 900)) * k, float(L.get("h", 92)) * k
    r = h / 2 if L.get("shape", "pill") == "pill" else 16 * k
    size = float(L.get("size", 34)) * k
    note_room = h * 1.05 if L.get("inserts") and any(i.get("note") for i in L.get("inserts")) else 0
    body = panel(w, h, r, L.get("color", "#ffffff"), L.get("border", "s_line"), 1.6 * k)
    if focus > 0:
        ring = panel(w + 8 * k, h + 8 * k, r + 4 * k, "#00000000", "#9ec2fa", 3 * k)
        ring.putalpha(ring.getchannel("A").point(lambda v: int(v * focus)))
    d = ImageDraw.Draw(body)
    ic = L.get("icon", "globe")
    x0 = h * 0.38
    if ic and ic != "none":
        icon(d, ic, x0 + size * 0.42, h / 2, size * 0.85, L.get("icon_color", "s_grey"), 2 * k)
        x0 += size * 1.25
    btn = L.get("button")
    x1 = w - h * 0.38
    if btn:
        bf = font("ui_semibold", size * 0.75)
        bw = tw(bf, btn) + size * 1.2
        bb = panel(bw, h * 0.68, h * 0.34, L.get("button_color", "s_ink"))
        ImageDraw.Draw(bb).text((bw / 2, h * 0.34), btn, font=bf, fill=(255, 255, 255, 255), anchor="mm")
        body.alpha_composite(bb, (int(w - bw - h * 0.16), int(h * 0.16)))
        x1 = w - bw - h * 0.3
    f = font(L.get("font", "ui_regular"), size)
    fb = font(L.get("insert_font", "ui_semibold"), size)
    xs, x = [], 0.0
    for c, kd in zip(text, kinds):
        xs.append(x)
        x += tw(fb if kd == "i" else f, c)
    xs.append(x)
    area = x1 - x0
    caret_x = xs[min(caret, len(xs) - 1)]
    off = 0.0
    if caret_x > area - size * 0.3:
        off = caret_x - (area - size * 0.3)
    tl = Image.new("RGBA", (int(area) + 2, int(h)), (0, 0, 0, 0))
    td = ImageDraw.Draw(tl)
    cmap = {"b": col(L.get("text_color", "s_ink")), "d": col(L.get("dim_color", "s_mute")),
            "i": col(L.get("insert_color", "green"))}
    base_y = h / 2 + size * 0.36
    for i, (c, kd) in enumerate(zip(text, kinds)):
        xx = xs[i] - off
        if xx > area + size or xx < -size * 2:
            continue
        td.text((xx, base_y), c, font=fb if kd == "i" else f, fill=cmap.get(kd, cmap["b"]), anchor="ls")
    if show:
        cx = caret_x - off + 1 * k
        td.line([cx, h / 2 - size * 0.62, cx, h / 2 + size * 0.55], fill=col(L.get("caret_color", "s_ink")), width=max(1, int(2.2 * k)))
    body.alpha_composite(tl, (int(x0), 0))
    spr, px, py = shadowed(body, k, 22, 8, 0.10)
    if focus > 0:
        spr.alpha_composite(ring, (int(px - 4 * k), int(py - 4 * k)))
    ax, ay = px + w / 2, py + h / 2
    if notes:
        top = int(note_room)
        out = Image.new("RGBA", (spr.width, spr.height + top), (0, 0, 0, 0))
        out.alpha_composite(spr, (0, top))
        nf = font(L.get("note_font", "hand"), size * 1.05)
        for txt, a, b, p, nc in notes:
            xa = xs[min(a, len(xs) - 1)] - off; xb = xs[min(b, len(xs) - 1)] - off
            cx = px + x0 + (xa + xb) / 2
            nw = int(tw(nf, txt)) + 8
            nim = Image.new("RGBA", (nw, int(size * 1.6)), (0, 0, 0, 0))
            ImageDraw.Draw(nim).text((4, size * 1.15), txt, font=nf, fill=col(nc or L.get("insert_color", "green")), anchor="ls")
            nim = nim.crop((0, 0, max(1, int(nw * e_io(p))), nim.height)).rotate(4, RS.BICUBIC, expand=True)
            out.alpha_composite(nim, (int(cx - nw / 2), int(top + py - size * 1.55)))
        return out, ax, ay + top
    return spr, ax, ay


# ---- cursor
@native("cursor", anim="fade")
def draw_cursor(canvas, L, st, key):
    t = st["t"]
    path = L.get("path")
    if path:
        x = kf([[p[0], p[1]] + list(p[3:4]) for p in path], t)
        y = kf([[p[0], p[2]] + list(p[3:4]) for p in path], t)
        cam = st["cam"]
        x += kf(L.get("dx"), t, 0); y += kf(L.get("dy"), t, 0)
        sx, sy = to_screen(x, y, cam)
    else:
        sx, sy = st["x"], st["y"]
    kq = kq_of(st["k"])
    size = float(L.get("size", 36))
    press = 1.0
    for c in L.get("clicks", []):
        q = t - float(c)
        if 0 <= q < 0.6:
            rp = q / 0.6
            rad = (10 + 34 * e_out(rp)) * st["k"]
            ring = Image.new("RGBA", (int(rad * 2 + 6), int(rad * 2 + 6)), (0, 0, 0, 0))
            rc = col(L.get("ripple", "blue"))
            ImageDraw.Draw(ring).ellipse([3, 3, rad * 2 + 3, rad * 2 + 3], fill=rc[:3] + (int(70 * (1 - rp)),),
                                         outline=rc[:3] + (int(170 * (1 - rp)),), width=max(1, int(2 * st["k"])))
            put(canvas, ring, ring.width / 2, ring.height / 2, sx, sy, 1, st["alpha"])
        if 0 <= q < 0.22:
            press = 1 - 0.16 * math.sin(math.pi * q / 0.22)
    def make():
        s = size * kq / 20
        pts = [(0, 0), (0, 17.5), (4.2, 13.6), (7.2, 20.2), (10.2, 19), (7.3, 12.6), (12.8, 12.6)]
        pad = int(6 * s)
        im = Image.new("RGBA", (int(14 * s) + pad * 2, int(22 * s) + pad * 2), (0, 0, 0, 0))
        big = 3
        hi = Image.new("RGBA", (im.width * big, im.height * big), (0, 0, 0, 0))
        dd = ImageDraw.Draw(hi)
        P = [((pad + x * s) * big, (pad + y * s) * big) for x, y in pts]
        dd.polygon(P, fill=col(L.get("color", "s_ink")))
        dd.line(P + [P[0]], fill=col(L.get("outline", "#ffffff")), width=int(1.6 * s * big), joint="curve")
        im = hi.resize(im.size, RS.LANCZOS)
        spr, px, py = shadowed(im, kq / 1.6, 6, 3, 0.25)
        return spr, px + pad, py + pad
    spr, ax, ay = cache_get((key, kq), make)
    put(canvas, spr, ax, ay, sx, sy, st["k"] / kq * press, st["alpha"], st["blur"])


# ---- keycap / chip that can be pressed
def press_dyn(L, t):
    for c in L.get("press", []):
        if 0 <= t - float(c) < 0.25:
            return round(math.sin(math.pi * (t - float(c)) / 0.25), 1)
    return 0.0


@simple("key", anim="pop", dyn=press_dyn)
def build_key(L, k, s):
    size = float(L.get("size", 26)) * k
    f = font("ui_semibold", size)
    txt = L.get("text", "Enter")
    ic = L.get("icon", "enter")
    w = tw(f, txt) + size * (2.2 if ic else 1.2)
    h = size * 2.0
    body = panel(w, h, size * 0.45, "#f3f4f6" if s else "#ffffff", "s_line", 1.5 * k)
    d = ImageDraw.Draw(body)
    d.text((size * 0.6, h / 2), txt, font=f, fill=col("s_ink"), anchor="lm")
    if ic:
        icon(d, ic, w - size * 0.9, h / 2, size * 0.8, "s_grey", 2 * k)
    spr, px, py = shadowed(body, k, 10 * (1 - 0.7 * s), 5 * (1 - s), 0.14)
    return spr, px + w / 2, py + h / 2 - 3 * k * s


@simple("chip", anim="pop")
def build_chip(L, k, s):
    size = float(L.get("size", 24)) * k
    f = font(L.get("font", "ui_semibold"), size)
    txt = L.get("text", "")
    ic = L.get("icon")
    w = tw(f, txt) + size * (1.4 + (1.3 if ic else 0))
    h = size * 1.9
    body = panel(w, h, h / 2 if L.get("round", True) else size * 0.35, L.get("color", "s_ink"), L.get("border"), 1.5 * k)
    d = ImageDraw.Draw(body)
    x = size * 0.7
    tc = L.get("text_color", "#ffffff")
    if ic:
        icon(d, ic, x + size * 0.45, h / 2, size * 0.85, L.get("icon_color", tc), 2 * k)
        x += size * 1.3
    d.text((x, h / 2), txt, font=f, fill=col(tc), anchor="lm")
    if L.get("shadow", True):
        spr, px, py = shadowed(body, k, 14, 6, 0.12)
        return spr, px + w / 2, py + h / 2
    return body, w / 2, h / 2


# ---- handwritten note
@simple("note", anim="write")
def build_note(L, k, s):
    size = float(L.get("size", 44)) * k
    f = font(L.get("font", "hand"), size)
    txt = L.get("text", "")
    lines = txt.split("\n")
    w = max(tw(f, ln) for ln in lines) + size * 0.4
    h = size * 1.25 * len(lines) + size * (0.5 if L.get("underline") else 0.2)
    im = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = col(L.get("color", "green"))
    for i, ln in enumerate(lines):
        d.text((size * 0.2, size * (1.0 + 1.25 * i)), ln, font=f, fill=c, anchor="ls")
    if L.get("underline"):
        yy = size * 1.25 * len(lines) + size * 0.05
        pts = [(size * 0.2 + i / 20 * (w - size * 0.4), yy + math.sin(i * 0.9) * size * 0.06) for i in range(21)]
        d.line(pts, fill=c, width=max(2, int(size * 0.07)), joint="curve")
    return im, w / 2, h / 2


# ---- generic white card, image card
@simple("card", anim="rise")
def build_card(L, k, s):
    w, h = float(L.get("w", 600)) * k, float(L.get("h", 380)) * k
    r = float(L.get("radius", 22)) * k
    body = panel(w, h, r, L.get("color", "#ffffff"), L.get("border", "s_line"), 1.5 * k)
    if L.get("src"):
        mh = float(L.get("media_h", L.get("h", 380))) * k
        im = cover(load_img(L["src"]), w, mh)
        m = rr_mask(w, h, r).crop((0, 0, int(w), int(mh)))
        body.paste(im, (0, 0), m)
    d = ImageDraw.Draw(body)
    pad = float(L.get("pad", 34)) * k
    y = float(L.get("media_h", 0)) * k + pad if L.get("src") else pad
    if L.get("title"):
        ts = float(L.get("title_size", 34)) * k
        f = font("ui", ts)
        for ln in text_lines(L["title"], f, w - 2 * pad):
            d.text((pad, y + ts), ln, font=f, fill=col(L.get("title_color", "s_ink")), anchor="ls")
            y += ts * 1.25
        y += ts * 0.2
    if L.get("body"):
        bs = float(L.get("body_size", 22)) * k
        f = font("ui_regular", bs)
        for ln in text_lines(L["body"], f, w - 2 * pad):
            d.text((pad, y + bs), ln, font=f, fill=col(L.get("body_color", "s_grey")), anchor="ls")
            y += bs * 1.45
    for i in range(int(L.get("skeleton", 0))):
        lw = (w - 2 * pad) * (0.92 - 0.27 * ((i * 37) % 5) / 5)
        d.rounded_rectangle([pad, y + 8 * k, pad + lw, y + 22 * k], radius=int(7 * k), fill=col("s_soft"))
        y += 30 * k
    if L.get("shadow", True):
        spr, px, py = shadowed(body, k, 30, 14, 0.12)
        return spr, px + w / 2, py + h / 2
    return body, w / 2, h / 2


@simple("image", anim="rise")
def build_image(L, k, s):
    src = load_img(L["src"])
    w = float(L.get("w", 600)) * k
    h = float(L.get("h", L.get("w", 600) * src.height / src.width)) * k
    r = float(L.get("radius", 18)) * k
    im = cover(src, w, h)
    m = rr_mask(w, h, r)
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.paste(im, (0, 0), m)
    if L.get("shadow", True):
        spr, px, py = shadowed(out, k, 30, 14, 0.14)
        return spr, px + w / 2, py + h / 2
    return out, w / 2, h / 2


# ---- video card: thumbnail with title, play button, progress, badge, captions
def video_dyn(L, t):
    prog = kf(L.get("progress"), t, 0.0)
    badge = None
    b = L.get("badge")
    if b and t >= float(b.get("at", 0)) and t < float(b.get("until", 1e9)):
        badge = (b.get("text", ""), round(clamp((t - float(b.get("at", 0))) / 0.3), 2))
    cap = step_at(L.get("captions"), t)
    return (round(prog, 3), badge, cap)


@simple("video", anim="rise", dyn=video_dyn)
def build_video(L, k, s):
    prog, badge, cap = s
    w = float(L.get("w", 720)) * k
    th = w * 9 / 16
    r = float(L.get("radius", 20)) * k
    thumb = cache_get(("thumb", id(L), round(k, 3)), lambda: make_thumb(L, w, th, r, k))
    th_im = thumb.copy()
    d = ImageDraw.Draw(th_im)
    # progress bar
    bh = 6 * k
    d.rectangle([0, th - bh, w, th], fill=(255, 255, 255, 90))
    if prog > 0:
        d.rectangle([0, th - bh, w * prog, th], fill=col("yt_red"))
        d.ellipse([w * prog - 8 * k, th - bh / 2 - 8 * k, w * prog + 8 * k, th - bh / 2 + 8 * k], fill=col("yt_red"))
    if cap:
        cf = font("ui_semibold", 22 * k)
        cw = tw(cf, cap) + 24 * k
        cb = panel(cw, 38 * k, 6 * k, "#000000b0")
        ImageDraw.Draw(cb).text((cw / 2, 19 * k), cap, font=cf, fill=(255, 255, 255, 255), anchor="mm")
        th_im.alpha_composite(cb, (int(w / 2 - cw / 2), int(th - 70 * k)))
    if badge:
        bf = font("ui_semibold", 21 * k)
        bw = tw(bf, badge[0]) + 30 * k
        bb = panel(bw, 40 * k, 9 * k, "blue")
        ImageDraw.Draw(bb).text((bw / 2, 20 * k), badge[0], font=bf, fill=(255, 255, 255, 255), anchor="mm")
        bb.putalpha(bb.getchannel("A").point(lambda v: int(v * badge[1])))
        th_im.alpha_composite(bb, (int(18 * k), int(18 * k)))
    th_im.putalpha(Image.fromarray(np.minimum(np.asarray(th_im.getchannel("A")), np.asarray(rr_mask(th_im.width, th_im.height, r)))))
    below = 0
    title, chan = L.get("caption"), L.get("channel")
    if title:
        below += 62 * k
    if chan:
        below += 46 * k
    img = Image.new("RGBA", (int(w), int(th + below + 4)), (0, 0, 0, 0))
    sh, px, py = shadowed(th_im, k, 26, 12, 0.16)
    out = Image.new("RGBA", (int(w + px * 2), int(th + below + py * 2)), (0, 0, 0, 0))
    out.alpha_composite(sh, (0, 0))
    d = ImageDraw.Draw(out)
    y = py + th + 18 * k
    if title:
        f = font("ui", 30 * k)
        d.text((px + 2 * k, y + 30 * k), title, font=f, fill=col("s_ink"), anchor="ls")
        y += 58 * k
    if chan:
        f = font("ui_semibold", 20 * k)
        d.text((px + 2 * k, y + 14 * k), chan, font=f, fill=col("s_ink"), anchor="ls")
        xx = px + tw(f, chan) + 14 * k
        if L.get("subs"):
            f2 = font("ui_regular", 17 * k)
            d.text((xx, y + 14 * k), L["subs"], font=f2, fill=col("s_grey"), anchor="ls")
            xx += tw(f2, L["subs"]) + 16 * k
        f3 = font("ui_semibold", 16 * k)
        sw = tw(f3, "Subscribe") + 24 * k
        sb = panel(sw, 32 * k, 16 * k, "s_ink")
        ImageDraw.Draw(sb).text((sw / 2, 16 * k), "Subscribe", font=f3, fill=(255, 255, 255, 255), anchor="mm")
        out.alpha_composite(sb, (int(xx), int(y - 8 * k)))
    del img
    return out, px + w / 2, py + th / 2


def make_thumb(L, w, h, r, k):
    tl = L.get("thumb", {})
    if tl.get("src"):
        im = cover(load_img(tl["src"]), w, h)
    else:
        c0, c1 = col(tl.get("colors", ["#ff9a3c", "#e2365e"])[0]), col(tl.get("colors", ["#ff9a3c", "#e2365e"])[1])
        yy, xx = np.mgrid[0:int(h), 0:int(w)].astype(np.float32)
        q = np.clip((xx / w * 0.6 + yy / h * 0.6), 0, 1)[..., None]
        a = np.array(c0[:3], np.float32) * (1 - q) + np.array(c1[:3], np.float32) * q
        orb = tl.get("orb", True)
        if orb:
            ox, oy, orr = w * 0.68, h * 0.42, h * 0.55
            dd = np.sqrt((xx - ox) ** 2 + (yy - oy) ** 2) / orr
            g = np.clip(1.15 - dd, 0, 1)[..., None] ** 1.5
            a = a * (1 - g * 0.6) + np.array([255, 214, 160], np.float32) * g * 0.6
        im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).convert("RGBA")
    d = ImageDraw.Draw(im)
    title = tl.get("title")
    if title:
        f = font("ui_black", float(tl.get("size", 54)) * k)
        lines = title.split("\n")
        y = h * 0.42 - (len(lines) - 1) * f.size * 0.55
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        sd_ = ImageDraw.Draw(sh)
        for i, ln in enumerate(lines):
            sd_.text((w * 0.06 + 3 * k, y + i * f.size * 1.02 + 4 * k), ln, font=f, fill=(0, 0, 0, 140), anchor="lm")
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(4 * k)))
        for i, ln in enumerate(lines):
            d.text((w * 0.06, y + i * f.size * 1.02), ln, font=f, fill=(255, 255, 255, 255), anchor="lm")
        if tl.get("play", True):
            px_ = w * 0.06 + tw(f, lines[0]) + 18 * k
            pw, ph = 64 * k, 46 * k
            d.rounded_rectangle([px_, y - ph / 2, px_ + pw, y + ph / 2], radius=int(13 * k), fill=col("yt_red"))
            icon(d, "play", px_ + pw / 2 + 2 * k, y, 30 * k, "#ffffff")
    elif tl.get("play", True):
        pw, ph = 96 * k, 68 * k
        d.rounded_rectangle([w / 2 - pw / 2, h / 2 - ph / 2, w / 2 + pw / 2, h / 2 + ph / 2], radius=int(18 * k), fill=col("yt_red"))
        icon(d, "play", w / 2 + 3 * k, h / 2, 44 * k, "#ffffff")
    return im


# ---- transcript / list with timestamps, streaming text, active row, scroll
def transcript_dyn(L, t):
    st = L.get("stream")
    nch = None
    if st:
        nch = int(max(0.0, t - float(st.get("at", 0))) * float(st.get("cps", 70)))
    act = step_at(L.get("active"), t, -1)
    ts = L.get("stamps_at")
    sp = 1.0 if ts is None else (0.0 if ts is False else round(clamp((t - float(ts)) / 0.4), 2))
    rev = L.get("reveal_at")
    nrows = 10 ** 6 if rev is None else int(max(0.0, (t - float(rev)) / float(L.get("stagger", 0.07))) + 1) if t >= float(rev) else 0
    return (nch, act, sp, nrows, round(kf(L.get("scroll"), t, 0.0), 2))


@simple("transcript", anim="rise", dyn=transcript_dyn)
def build_transcript(L, k, s):
    nch, act, sp, nrows, scroll = s
    w, h = float(L.get("w", 620)) * k, float(L.get("h", 420)) * k
    size = float(L.get("size", 21)) * k
    rh = float(L.get("row_h", 40)) * k
    pad = float(L.get("pad", 22)) * k
    framed = L.get("frame", True)
    body = panel(w, h, 20 * k, "#ffffff", "s_line" if framed else None, 1.5 * k) if framed else Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(body)
    y = pad
    if L.get("search", True):
        sf = font("ui_regular", size * 0.85)
        d.text((pad, y + size * 0.8), L.get("search_text", "Search transcript"), font=sf, fill=col("s_mute"), anchor="ls")
        d.line([pad, y + size * 1.5, w - pad, y + size * 1.5], fill=col("s_line"), width=max(1, int(1.2 * k)))
        y += size * 2.4
    rows = L.get("rows", [])
    f = font("ui_regular", size)
    fs = font("ui_semibold", size * 0.9)
    list_top = y
    clip = Image.new("RGBA", (int(w), int(h - list_top)), (0, 0, 0, 0))
    cd = ImageDraw.Draw(clip)
    stamp_w = (tw(fs, "00:00") + size * 0.9) * sp
    used = 0
    for i, row in enumerate(rows):
        if i >= nrows:
            break
        stamp, txt = (row[0], row[1]) if isinstance(row, (list, tuple)) else ("", row)
        yy = (i - scroll) * rh
        if yy > clip.height or yy < -rh:
            used += len(txt)
            continue
        if i == act:
            cd.rounded_rectangle([pad * 0.5, yy, w - pad * 0.5, yy + rh - 4 * k], radius=int(8 * k), fill=col("#e8f0fe"))
        base = yy + rh / 2 + size * 0.36
        if sp > 0 and stamp:
            cd.text((pad, base), stamp, font=fs, fill=col("blue", int(255 * sp)), anchor="ls")
        x = pad + stamp_w
        if nch is None:
            cd.text((x, base), txt, font=f, fill=col("s_ink" if i != act else "blue"), anchor="ls")
        else:
            m = max(0, min(len(txt), nch - used))
            if m:
                done = txt[:m]
                cd.text((x, base), done, font=f, fill=col("s_ink"), anchor="ls")
                tail = done[-8:] if m < len(txt) else ""
                if tail:
                    tx = x + tw(f, done[:-len(tail)])
                    cd.text((tx, base), tail, font=f, fill=col("s_mute"), anchor="ls")
        used += len(txt)
    # fade bottom edge
    fade = int(rh * 1.2)
    if fade > 0 and clip.height > fade:
        a = np.asarray(clip.getchannel("A")).astype(np.float32)
        a[-fade:] *= np.linspace(1, 0, fade)[:, None]
        clip.putalpha(Image.fromarray(a.astype(np.uint8)))
    body.alpha_composite(clip, (0, int(list_top)))
    if framed:
        spr, px, py = shadowed(body, k, 30, 14, 0.10)
        return spr, px + w / 2, py + h / 2
    return body, w / 2, h / 2


# ---- tab bar / toolbar buttons
def tabs_dyn(L, t):
    return (step_at(L.get("active"), t, L.get("start_active", -1)),)


@simple("tabs", anim="rise", dyn=tabs_dyn)
def build_tabs(L, k, s):
    act = s[0]
    size = float(L.get("size", 20)) * k
    f = font("ui_semibold", size)
    gap = size * 0.6
    items = L.get("items", [])
    ws = [tw(f, it) + size * 1.4 for it in items]
    h = size * 2.0
    W2 = sum(ws) + gap * (len(items) - 1)
    im = Image.new("RGBA", (int(W2 + 8 * k), int(h + 8 * k)), (0, 0, 0, 0))
    x = 4 * k
    ac = L.get("accent", "blue")
    tc, tint = hl_pair(ac)
    for i, it in enumerate(items):
        if i == act:
            p = panel(ws[i], h, size * 0.45, tint, tc, 2 * k)
            im.alpha_composite(p, (int(x), int(4 * k)))
        elif L.get("outline", False):
            p = panel(ws[i], h, size * 0.45, "#ffffff", "s_line", 1.4 * k)
            im.alpha_composite(p, (int(x), int(4 * k)))
        ImageDraw.Draw(im).text((x + ws[i] / 2, 4 * k + h / 2), it, font=f, fill=col(tc if i == act else "s_ink"), anchor="mm")
        x += ws[i] + gap
    return im, im.width / 2, im.height / 2


# ---- dropdown menu
def menu_dyn(L, t):
    at = float(L.get("at", 0))
    n = int(max(0.0, (t - at) / float(L.get("stagger", 0.05)))) + 1
    return (min(n, len(L.get("items", []))), step_at(L.get("hover"), t, -1))


@simple("menu", anim="fade", dyn=menu_dyn)
def build_menu(L, k, s):
    n, hov = s
    items = L.get("items", [])
    size = float(L.get("size", 21)) * k
    ih = float(L.get("item_h", 44)) * k
    f = font("ui_semibold", size)
    w = float(L.get("w", 0)) * k or max(tw(f, it) for it in items) + size * 3.2
    h = ih * len(items) + 14 * k
    body = panel(w, h, 14 * k, "#ffffff", "s_line", 1.4 * k)
    d = ImageDraw.Draw(body)
    for i, it in enumerate(items[:n]):
        y = 7 * k + i * ih
        if i == hov:
            d.rounded_rectangle([6 * k, y + 2 * k, w - 6 * k, y + ih - 2 * k], radius=int(8 * k), fill=col("s_soft"))
        d.text((size * 0.9, y + ih / 2), it, font=f, fill=col("s_ink"), anchor="lm")
    spr, px, py = shadowed(body, k, 26, 12, 0.14)
    return spr, px + w / 2, py + h / 2


# ---- toast / modal
def toast_dyn(L, t):
    return (press_dyn({"press": L.get("press", [])}, t),)


@simple("toast", anim="pop", dyn=toast_dyn)
def build_toast(L, k, s):
    pr = s[0]
    w = float(L.get("w", 560)) * k
    pad = 26 * k
    tsz = float(L.get("size", 26)) * k
    ft = font("ui", tsz)
    y = pad
    parts = []
    parts.append(("title", y)); y += tsz * 1.5
    if L.get("field"):
        parts.append(("field", y)); y += tsz * 2.1
    if L.get("text"):
        parts.append(("text", y)); y += tsz * 1.2
    if L.get("button"):
        y += tsz * 0.4
        parts.append(("button", y)); y += tsz * 1.9
    h = y + pad * 0.8
    body = panel(w, h, 18 * k, "#ffffff", "s_line", 1.4 * k)
    d = ImageDraw.Draw(body)
    for kind, yy in parts:
        if kind == "title":
            ic = L.get("icon", "check")
            x = pad
            if ic:
                cr = tsz * 0.95
                d.ellipse([x, yy + tsz * 0.55 - cr / 2, x + cr, yy + tsz * 0.55 + cr / 2], fill=col(L.get("icon_color", "green")))
                icon(d, ic, x + cr / 2, yy + tsz * 0.55, cr * 0.75, "#ffffff", 2 * k)
                x += cr + tsz * 0.5
            d.text((x, yy + tsz * 0.92), L.get("title", ""), font=ft, fill=col("s_ink"), anchor="ls")
        elif kind == "field":
            fb = panel(w - 2 * pad, tsz * 1.6, 10 * k, "#f7f7f8", "s_line", 1.2 * k)
            ff = font("ui_semibold", tsz * 0.72)
            ImageDraw.Draw(fb).text((tsz * 0.5, tsz * 0.8), L["field"], font=ff, fill=col(L.get("field_color", "green")), anchor="lm")
            body.alpha_composite(fb, (int(pad), int(yy)))
        elif kind == "text":
            fx = font("ui_regular", tsz * 0.6)
            d.text((pad, yy + tsz * 0.6), L["text"], font=fx, fill=col("s_grey"), anchor="ls")
        elif kind == "button":
            bb = panel(w - 2 * pad, tsz * 1.7, tsz * 0.4, "#333333" if pr > 0.3 else L.get("button_color", "s_ink"))
            fbt = font("ui_semibold", tsz * 0.7)
            ImageDraw.Draw(bb).text(((w - 2 * pad) / 2, tsz * 0.85), L["button"], font=fbt, fill=(255, 255, 255, 255), anchor="mm")
            if pr:
                bb = bb.resize((max(1, int(bb.width * (1 - 0.03 * pr))), max(1, int(bb.height * (1 - 0.06 * pr)))), RS.BILINEAR)
            body.alpha_composite(bb, (int(w / 2 - bb.width / 2), int(yy + tsz * 0.85 - bb.height / 2)))
    spr, px, py = shadowed(body, k, 34, 16, 0.16)
    return spr, px + w / 2, py + h / 2


# ---- file icons fanning out
EXT_COL = {".txt": "#6b7280", ".srt": "#1a73e8", ".vtt": "#7c3aed", ".md": "#111111", ".pdf": "#d93025",
           ".csv": "#188038", ".json": "#e37400", ".docx": "#2b579a", ".png": "#0f9d8a", ".mp4": "#e8467c"}


def file_icon(ext, k):
    def make():
        w, h = 120 * k, 150 * k
        im = panel(w, h, 12 * k, "#ffffff", "s_line", 1.6 * k)
        d = ImageDraw.Draw(im)
        fold = 30 * k
        d.polygon([(w - fold, 0), (w, fold), (w - fold, fold)], fill=col("s_soft"))
        d.line([(w - fold, 0), (w - fold, fold), (w, fold)], fill=col("s_line"), width=max(1, int(1.6 * k)))
        for j in range(4):
            d.rounded_rectangle([18 * k, 40 * k + j * 17 * k, w - (18 + 14 * (j % 2)) * k, 47 * k + j * 17 * k], radius=int(3 * k), fill=col("s_soft"))
        f = font("ui", 22 * k)
        c = EXT_COL.get(ext, "#111111")
        lw = tw(f, ext) + 16 * k
        lb = panel(lw, 32 * k, 8 * k, c)
        ImageDraw.Draw(lb).text((lw / 2, 16 * k), ext, font=f, fill=(255, 255, 255, 255), anchor="mm")
        im.alpha_composite(lb, (int(12 * k), int(h - 46 * k)))
        return shadowed(im, k, 18, 9, 0.16)
    return cache_get(("file", ext, round(k, 3)), make)


@native("files", anim="none")
def draw_files(canvas, L, st, key):
    t = st["t"]
    at = st["at"]
    exts = L.get("files", [".txt", ".srt", ".vtt", ".md"])
    n = len(exts)
    spread = float(L.get("spread", 120))
    kq = kq_of(st["k"])
    for i, e in enumerate(exts):
        ti = at + i * float(L.get("stagger", 0.1))
        p = clamp((t - ti) / 0.55)
        if p <= 0:
            continue
        c = i - (n - 1) / 2
        rot = -c * float(L.get("fan", 9)) * e_out(p)
        dx = c * spread * e_out(p)
        dy = 120 * (1 - e_back(p, 1.4)) + abs(c) * 14
        spr, px, py = file_icon(e, kq)
        sc = st["k"] / kq
        put(canvas, spr, px + 60 * kq, py + 75 * kq, st["x"] + dx * st["k"], st["y"] + dy * st["k"],
            sc * st["scale"], st["alpha"] * clamp(p * 3), st["blur"], rot)
    if L.get("label"):
        lp = clamp((t - at - n * 0.1) / 0.4)
        if lp > 0:
            spr, ax, ay = cache_get((key, "lab", kq), lambda: label_sprite(L, kq))
            put(canvas, spr, ax, ay, st["x"], st["y"] + 150 * st["k"], st["k"] / kq, st["alpha"] * lp, (1 - lp) * 8)


def label_sprite(L, k):
    f = font("ui_semibold", 24 * k)
    txt = L["label"]
    w = tw(f, txt) + 20
    badge = L.get("badge")
    h = 40 * k + (52 * k if badge else 0)
    im = Image.new("RGBA", (int(max(w, 300 * k)), int(h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.text((im.width / 2, 20 * k), txt, font=f, fill=col("s_ink"), anchor="mm")
    if badge:
        bf = font("ui_semibold", 18 * k)
        bw = tw(bf, badge) + 28 * k
        bb = panel(bw, 34 * k, 17 * k, "#e3f4e8")
        ImageDraw.Draw(bb).text((bw / 2, 17 * k), badge, font=bf, fill=col("green"), anchor="mm")
        im.alpha_composite(bb, (int(im.width / 2 - bw / 2), int(54 * k)))
    return im, im.width / 2, 20 * k


# ---- chat bubble
@simple("bubble", anim="pop")
def build_bubble(L, k, s):
    me = L.get("from", "me") == "me"
    size = float(L.get("size", 22)) * k
    f = font("ui_regular", size)
    lines = text_lines(L.get("text", ""), f, float(L.get("max_w", 440)) * k)
    w = max(tw(f, ln) for ln in lines) + size * 1.4
    h = size * 1.4 * len(lines) + size * 0.9
    bg = L.get("color", "#111111" if me else "#efeff1")
    tc = L.get("text_color", "#ffffff" if me else "s_ink")
    body = panel(w, h, min(h / 2, size * 1.1), bg)
    d = ImageDraw.Draw(body)
    for i, ln in enumerate(lines):
        d.text((size * 0.7, size * 0.45 + size * 1.4 * (i + 0.5) + size * 0.05), ln, font=f, fill=col(tc), anchor="lm")
    spr, px, py = shadowed(body, k, 14, 6, 0.10)
    return spr, px + w / 2, py + h / 2


# ---- browser window
def window_dyn(L, t):
    return (round(kf(L.get("scroll"), t, 0.0), 1),)


@simple("window", anim="rise", dyn=window_dyn)
def build_window(L, k, s):
    scroll = s[0] * k
    w, h = float(L.get("w", 1100)) * k, float(L.get("h", 680)) * k
    r = 16 * k
    body = panel(w, h, r, "#ffffff", "s_line", 1.5 * k)
    d = ImageDraw.Draw(body)
    bar = 56 * k
    d.rounded_rectangle([0, 0, w, bar + r], radius=int(r), fill=col("#f5f5f7"))
    d.rectangle([0, bar, w, bar + r], fill=col("#ffffff"))
    d.line([0, bar, w, bar], fill=col("s_line"), width=max(1, int(1.4 * k)))
    for i, c in enumerate(["#ff5f57", "#febc2e", "#28c840"]):
        d.ellipse([22 * k + i * 24 * k, bar / 2 - 7 * k, 36 * k + i * 24 * k, bar / 2 + 7 * k], fill=col(c))
    if L.get("url") is not None:
        uw = w * 0.5
        ub = panel(uw, 34 * k, 10 * k, "#ffffff", "s_line", 1.2 * k)
        ud = ImageDraw.Draw(ub)
        icon(ud, "lock", 20 * k, 17 * k, 14 * k, "s_mute")
        ud.text((36 * k, 17 * k), L["url"], font=font("ui_regular", 17 * k), fill=col("s_grey"), anchor="lm")
        body.alpha_composite(ub, (int(w / 2 - uw / 2), int(bar / 2 - 17 * k)))
    pad = float(L.get("pad", 56)) * k
    page = Image.new("RGBA", (int(w), int(h - bar - 2)), (0, 0, 0, 0))
    pd = ImageDraw.Draw(page)
    y = pad * 0.8 - scroll
    for b in L.get("badges", []):
        pass
    if L.get("badges"):
        x = pad
        bf = font("ui_semibold", 15 * k)
        for b in L["badges"]:
            bw = tw(bf, b) + 18 * k
            bb = panel(bw, 26 * k, 7 * k, "#f3f4f6")
            ImageDraw.Draw(bb).text((bw / 2, 13 * k), b, font=bf, fill=col("s_grey"), anchor="mm")
            page.alpha_composite(bb, (int(x), int(y)))
            x += bw + 8 * k
        y += 46 * k
    if L.get("heading"):
        hs = float(L.get("heading_size", 44)) * k
        f = font("ui", hs)
        for ln in text_lines(L["heading"], f, w - 2 * pad):
            pd.text((pad, y + hs), ln, font=f, fill=col("s_ink"), anchor="ls")
            lw = tw(f, ln)
            y += hs * 1.18
        if L.get("heading_dot"):
            pd.ellipse([pad + lw + 12 * k, y - hs * 0.95, pad + lw + 24 * k, y - hs * 0.95 + 12 * k], fill=col(L["heading_dot"]))
        y += hs * 0.3
    if L.get("text"):
        bs = float(L.get("text_size", 20)) * k
        f = font("ui_regular", bs)
        for ln in text_lines(L["text"], f, w - 2 * pad):
            pd.text((pad, y + bs), ln, font=f, fill=col("s_grey"), anchor="ls")
            y += bs * 1.55
        y += bs
    for i in range(int(L.get("skeleton", 0))):
        lw = (w - 2 * pad) * (0.95 - 0.3 * ((i * 37) % 5) / 5)
        pd.rounded_rectangle([pad, y, pad + lw, y + 14 * k], radius=int(7 * k), fill=col("s_soft"))
        y += 28 * k
    body.alpha_composite(page, (0, int(bar + 1)))
    spr, px, py = shadowed(body, k, 40, 18, 0.14)
    return spr, px + w / 2, py + h / 2


# ---- checklist
def check_dyn(L, t):
    at = float(L.get("at", 0))
    times = L.get("times") or [at + 0.3 + i * float(L.get("stagger", 0.5)) for i in range(len(L.get("items", [])))]
    return tuple(round(clamp((t - float(x)) / 0.35), 2) for x in times)


@simple("checklist", anim="rise", dyn=check_dyn)
def build_check(L, k, s):
    items = L.get("items", [])
    size = float(L.get("size", 30)) * k
    rh = size * 1.9
    f = font("ui_semibold", size)
    w = float(L.get("w", 0)) * k or max(tw(f, it) for it in items) + size * 2.6
    h = rh * len(items)
    im = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    ac = L.get("color", "green")
    for i, it in enumerate(items):
        p = s[i] if i < len(s) else 1.0
        cy = rh * (i + 0.5)
        r = size * 0.62
        d.ellipse([0, cy - r, 2 * r, cy + r], outline=col("s_line"), width=max(1, int(2.5 * k)))
        if p > 0:
            q = e_back(p, 1.5)
            rr = r * max(0.0, q)
            d.ellipse([r - rr, cy - rr, r + rr, cy + rr], fill=col(ac))
            if p > 0.5:
                icon(d, L.get("mark", "check"), r, cy, r * 1.3, "#ffffff", 2.2 * k)
        d.text((2 * r + size * 0.6, cy), it, font=f, fill=col("s_ink" if p > 0 else "s_mute"), anchor="lm")
    return im, w / 2, h / 2


# ---- number that counts up
def number_dyn(L, t):
    c = L.get("count", {})
    a = float(L.get("at", 0)) + float(c.get("delay", 0.1))
    p = e_out(clamp((t - a) / float(c.get("dur", 1.2))))
    v = lerp(float(c.get("from", 0)), float(c.get("to", 100)), p)
    return round(v, int(c.get("decimals", 0)))


@simple("number", anim="blur", dyn=number_dyn)
def build_number(L, k, s):
    c = L.get("count", {})
    dec = int(c.get("decimals", 0))
    txt = f"{L.get('prefix', '')}{s:,.{dec}f}{L.get('suffix', '')}"
    size = float(L.get("size", 140)) * k
    f = font(L.get("font", "ui_black"), size)
    w = tw(f, txt) + size * 0.2
    asc, desc = f.getmetrics()
    im = Image.new("RGBA", (int(w), asc + desc + 4), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((w / 2, 2 + asc), txt, font=f, fill=col(L.get("color", "s_ink")), anchor="ms")
    if L.get("label"):
        lf = font("ui_semibold", size * 0.2)
        lw = tw(lf, L["label"])
        out = Image.new("RGBA", (int(max(w, lw + 10)), int(im.height + size * 0.35)), (0, 0, 0, 0))
        out.alpha_composite(im, (int((out.width - im.width) / 2), 0))
        ImageDraw.Draw(out).text((out.width / 2, im.height + size * 0.12), L["label"], font=lf, fill=col("s_grey"), anchor="mm")
        return out, out.width / 2, im.height / 2
    return im, w / 2, im.height / 2


# ---- logo end card
@simple("logo", anim="blur")
def build_logo(L, k, s):
    size = float(L.get("size", 72)) * k
    f = font(L.get("font", "ui"), size)
    name = L.get("name", "")
    isz = size * 0.95
    gap = size * 0.3
    has_icon = bool(L.get("icon") or L.get("src"))
    nw = tw(f, name)
    w = nw + ((isz + gap) if has_icon else 0)
    lines = []
    if L.get("url"):
        lines.append(("url", size * 0.36))
    if L.get("pill"):
        lines.append(("pill", size * 0.5))
    h = size * 1.35 + sum(v * 1.9 for _, v in lines)
    W2 = max(w, size * 6)
    im = Image.new("RGBA", (int(W2 + size), int(h + size * 0.4)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x0 = (im.width - w) / 2
    cy = size * 0.7
    if L.get("src"):
        ic = load_img(L["src"])
        ih = isz
        iw = ic.width * ih / ic.height
        if not name:
            x0 = (im.width - iw) / 2
        icr = ic.resize((max(1, int(iw)), max(1, int(ih))), RS.LANCZOS)
        im.alpha_composite(icr, (int(x0), int(cy - ih / 2)))
        x0 += iw + gap
    elif L.get("icon"):
        icon(d, L["icon"], x0 + isz / 2, cy, isz, L.get("icon_color", "red2"), 3 * k)
        x0 += isz + gap
    if name:
        d.text((x0, cy), name, font=f, fill=col(L.get("color", "s_ink")), anchor="lm")
    y = size * 1.45
    for kind, sz in lines:
        if kind == "url":
            uf = font("ui_regular", sz)
            d.text((im.width / 2, y + sz * 0.5), L["url"], font=uf, fill=col("s_grey"), anchor="mm")
            y += sz * 1.9
        else:
            pf = font("ui_semibold", sz * 0.62)
            pw = tw(pf, L["pill"]) + sz * 1.2
            pb = panel(pw, sz * 1.2, sz * 0.6, L.get("pill_color", "s_ink"))
            ImageDraw.Draw(pb).text((pw / 2, sz * 0.6), L["pill"], font=pf, fill=(255, 255, 255, 255), anchor="mm")
            im.alpha_composite(pb, (int(im.width / 2 - pw / 2), int(y + sz * 0.1)))
            y += sz * 1.9
    return im, im.width / 2, h / 2


# ---- plain text (single style, wraps)
@simple("label", anim="blur")
def build_label(L, k, s):
    size = float(L.get("size", 28)) * k
    f = font(L.get("font", "ui_semibold"), size)
    lines = text_lines(L.get("text", ""), f, float(L.get("max_w", 1600)) * k)
    w = max(tw(f, ln) for ln in lines) + size * 0.4
    lh = size * float(L.get("leading", 1.3))
    h = lh * len(lines) + size * 0.4
    im = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    al = L.get("align", "center")
    for i, ln in enumerate(lines):
        x = w / 2 if al == "center" else (size * 0.2 if al == "left" else w - size * 0.2)
        d.text((x, size * 0.2 + lh * (i + 0.5)), ln, font=f, fill=col(L.get("color", "s_grey")),
               anchor={"center": "mm", "left": "lm", "right": "rm"}[al])
    return im, w / 2, h / 2


# ------------------------------------------------------------ background ---
def page_bg(si, t, bg, cam):
    bg = bg if isinstance(bg, dict) else {}
    key = ("pagebg", si, M.W, M.H)
    def make():
        c0 = np.array(col(bg.get("color", "#ffffff"))[:3], np.float32)
        c1 = np.array(col(bg.get("edge", bg.get("color", "#f4f5f7") if bg.get("color") else "#f4f5f7"))[:3], np.float32)
        yy, xx = np.mgrid[0:M.H, 0:M.W].astype(np.float32)
        dd = np.sqrt(((xx - M.W / 2) / (M.W / 2)) ** 2 + ((yy - M.H / 2) / (M.H / 2)) ** 2) / 1.414
        q = np.clip(dd, 0, 1)[..., None] ** 2.2 * float(bg.get("vignette", 1.0))
        return Image.fromarray(np.clip(c0 * (1 - q) + c1 * q, 0, 255).astype(np.uint8))
    img = cache_get(key, make).copy()
    d = ImageDraw.Draw(img)
    cx, cy, z = cam
    for g in bg.get("glow", []):
        sx, sy = to_screen(g.get("x", M.DW / 2), g.get("y", M.DH / 2), cam)
        r = g.get("r", 500) * M.S * z
        gk = ("glow", g.get("color"), int(r))
        def mk():
            n = max(8, int(r * 2 / 4))
            yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
            dd = np.sqrt((xx - n / 2) ** 2 + (yy - n / 2) ** 2) / (n / 2)
            a = (np.clip(1 - dd, 0, 1) ** 2 * 255 * g.get("strength", 0.55)).astype(np.uint8)
            im = Image.new("RGBA", (n, n), col(g.get("color", "#e3edfd"))[:3] + (0,))
            im.putalpha(Image.fromarray(a))
            return im.resize((int(r * 2), int(r * 2)), RS.BILINEAR)
        gi = cache_get(gk, mk)
        img.paste(gi, (int(sx - r), int(sy - r)), gi)
    sp = bg.get("dots") or bg.get("grid")
    if sp:
        step = sp * M.S * z
        if step > 6:
            ox = (M.W / 2 - cx * M.S * z) % step
            oy = (M.H / 2 - cy * M.S * z) % step
            c = col(bg.get("pattern_color", "#e6e7ea"))
            if bg.get("dots"):
                r = max(1.0, 1.6 * M.S * z)
                y = oy
                while y < M.H:
                    x = ox
                    while x < M.W:
                        d.ellipse([x - r, y - r, x + r, y + r], fill=c)
                        x += step
                    y += step
            else:
                lw = max(1, int(M.S * z))
                x = ox
                while x < M.W:
                    d.line([x, 0, x, M.H], fill=c, width=lw); x += step
                y = oy
                while y < M.H:
                    d.line([0, y, M.W, y], fill=c, width=lw); y += step
    return img


# ---------------------------------------------------------- scene render ---
def render_scene(si, t):
    sc = M.SCENES[si]
    cam = camera(sc, t)
    bg = sc.get("bg", {})
    if isinstance(bg, dict) and bg.get("kind") and bg.get("kind") in M.BG_RENDERERS:
        canvas = M.BG_RENDERERS[bg["kind"]](si, t, bg)
    elif isinstance(bg, dict) and (bg.get("kind") or bg.get("image")) and bg.get("kind") != "page":
        canvas = M.scene_bg(si).copy()
    else:
        canvas = page_bg(si, t, bg, cam)
    legacy = []
    shakes = []

    def flush():
        if not legacy:
            return
        ov = Image.new("RGBA", (M.W, M.H), (0, 0, 0, 0))
        for li, L in legacy:
            M.draw_layer(ov, L, t, si, li, shakes)
        cx, cy, z = cam
        a, e = 1 / z, 1 / z
        c0 = cx * M.S - (M.W / 2) / z
        f0 = cy * M.S - (M.H / 2) / z
        ov = ov.transform(ov.size, Image.Transform.AFFINE, (a, 0, c0, 0, e, f0), RS.BICUBIC, fillcolor=(0, 0, 0, 0))
        canvas.paste(ov, (0, 0), ov)
        legacy.clear()

    for li, L in enumerate(sc.get("layers", [])):
        typ = L.get("type", "text")
        if typ in NATIVE:
            flush()
            spec = NATIVE[typ]
            st = layer_state(L, t, cam, spec["anim"])
            if st is None:
                continue
            st["cam"] = cam
            spec["draw"](canvas, L, st, (si, li))
        else:
            legacy.append((li, L))
    flush()
    return canvas


M.render_scene = render_scene


# ----------------------------------------------------------- transitions ---
def _soft_blur(img, r):
    if r < 0.6:
        return img
    q = 4 if r > 8 else 2
    sm = img.resize((max(1, img.width // q), max(1, img.height // q)), RS.BILINEAR)
    return sm.filter(ImageFilter.GaussianBlur(r / q)).resize(img.size, RS.BILINEAR)


def _zoom(img, z, fx, fy):
    return M.affine_zoom(img, z, fx, fy, fill=img.getpixel((2, 2)))


def tr_blur_zoom(A, B, p, P):
    fx, fy = M.sd(P.get("x", M.DW / 2)), M.sd(P.get("y", M.DH / 2))
    zz = float(P.get("zoom", 1.7))
    s = e_smooth(clamp((p - 0.3) / 0.4))
    a = _soft_blur(_zoom(A, 1 + (zz - 1) * e_in(p), fx, fy), M.sd(28) * e_in(clamp(p * 1.4)))
    b = _soft_blur(_zoom(B, lerp(0.78, 1.0, e_out(p)), M.W / 2, M.H / 2), M.sd(22) * (1 - e_out(clamp((p - 0.3) / 0.7))))
    return Image.blend(a, b, s)


def tr_zoom_out(A, B, p, P):
    fx, fy = M.sd(P.get("x", M.DW / 2)), M.sd(P.get("y", M.DH / 2))
    s = e_smooth(clamp((p - 0.3) / 0.4))
    a = _soft_blur(_zoom(A, lerp(1.0, 0.72, e_in(p)), M.W / 2, M.H / 2), M.sd(24) * e_in(clamp(p * 1.4)))
    b = _soft_blur(_zoom(B, lerp(1.5, 1.0, e_out(p)), fx, fy), M.sd(22) * (1 - e_out(clamp((p - 0.3) / 0.7))))
    return Image.blend(a, b, s)


def tr_slide(A, B, p, P):
    d = P.get("dir", "left")
    q = e_io(p)
    sgn = -1 if d in ("left", "up") else 1
    out = Image.new("RGB", A.size, (255, 255, 255))
    if d in ("left", "right"):
        off = int(M.W * q) * sgn
        out.paste(A, (off, 0)); out.paste(B, (off - sgn * M.W, 0))
        return M.motion_blur(out, M.sd(70) * math.sin(math.pi * p), "x")
    off = int(M.H * q) * sgn
    out.paste(A, (0, off)); out.paste(B, (0, off - sgn * M.H))
    return M.motion_blur(out, M.sd(70) * math.sin(math.pi * p), "y")


def tr_blur(A, B, p, P):
    r = M.sd(26) * math.sin(math.pi * p)
    s = e_smooth(clamp((p - 0.25) / 0.5))
    return Image.blend(_soft_blur(A, r), _soft_blur(B, r), s)


def tr_cover(A, B, p, P):
    """B slides up over A, which dims a little; a soft shadow runs along B's top edge."""
    q = e_out(p)
    out = Image.blend(A, Image.new("RGB", A.size, (0, 0, 0)), 0.14 * q)
    y = int(M.H * (1 - q))
    sh = int(M.sd(50))
    if sh > 1 and y > 0:
        g = Image.fromarray(np.linspace(0, 70 * q, sh)[:, None].repeat(M.W, 1).astype(np.uint8))
        out.paste((0, 0, 0), (0, y - sh), g)
    if y < M.H:
        out.paste(B.crop((0, 0, M.W, M.H - y)), (0, y))
    return out


M.TRANSITIONS.update({"blur_zoom": tr_blur_zoom, "zoom_out": tr_zoom_out, "slide": tr_slide, "blur": tr_blur,
                      "cover": tr_cover})
M.TR_DUR.update({"blur_zoom": 0.6, "zoom_out": 0.6, "slide": 0.5, "blur": 0.45, "cover": 0.55})


# ---------------------------------------------------------------- sound ---
_sfx_orig = M.sfx


def sfx(kind, length, rng):
    SR = M.SR
    n = max(1, int(SR * length))
    t = np.arange(n) / SR
    if kind == "click":
        c = M._bandnoise(n, 2500, 9000, rng) * np.exp(-t * 420) * 0.55
        c2 = np.roll(M._bandnoise(n, 1800, 6000, rng) * np.exp(-t * 500) * 0.3, int(0.045 * SR))
        body = np.sin(2 * np.pi * 180 * t) * np.exp(-t * 90) * 0.25
        return c + c2 + body
    if kind == "key":
        f = 900 + rng.random() * 300
        return (M._bandnoise(n, 1500, 6500, rng) * np.exp(-t * 260) * 0.45 +
                np.sin(2 * np.pi * f * t) * np.exp(-t * 160) * 0.08)
    if kind == "chime":
        return sum(np.sin(2 * np.pi * f * t) * np.exp(-t * dcy) * g
                   for f, dcy, g in ((1318.5, 5, 0.22), (1975.5, 6.5, 0.14), (2637, 9, 0.06))) * np.minimum(1, t / 0.004)
    if kind == "swish":
        env = np.sin(np.pi * np.clip(t / length, 0, 1)) ** 2
        return M._bandnoise(n, 1500, 7000, rng) * env * 0.22
    if kind == "soft_pop":
        f = 380 + 500 * np.clip(t / 0.04, 0, 1)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 38) * 0.22
    return _sfx_orig(kind, length, rng)


M.sfx = sfx


def sfx_events():
    ev = []
    for si, sc in enumerate(M.SCENES):
        T0 = M.STARTS[si]
        if si > 0:
            tr, d = M.transition_of(si)
            typ = tr.get("type", "cut")
            ts = T0 - d / 2
            if typ in ("blur_zoom", "zoom_through", "zoom_out"):
                ev += [(ts, "whoosh", d * 1.1, 0.75), (T0 + d * 0.1, "boom", 0.9, 0.22)]
            elif typ != "cut":
                ev.append((ts, "whoosh", max(0.3, d), 0.6))
        for L in sc.get("layers", []):
            if L.get("sfx") is False:
                continue
            typ = L.get("type", "text")
            at = float(L.get("at", 0))
            T = T0 + at
            if typ == "headline":
                n = len(re.sub(MARK, lambda m: m.group(1), L.get("text", "")).split())
                ev.append((T, "swish", 0.35 + n * 0.05, 0.7))
            elif typ == "searchbar":
                typed = L.get("text", "")
                t0 = float(L.get("type_at", at + 0.25))
                cps = float(L.get("cps", 18))
                for i in range(len(typed)):
                    ev.append((T0 + t0 + i / cps, "key", 0.06, 0.8))
                for ins in L.get("inserts", []):
                    c2 = float(ins.get("cps", 10))
                    for i in range(len(ins["text"])):
                        ev.append((T0 + float(ins["at"]) + i / c2, "key", 0.06, 0.9))
                    if ins.get("note"):
                        ev.append((T0 + float(ins["at"]), "marker", 0.45, 0.8))
            elif typ == "cursor":
                for c in L.get("clicks", []):
                    ev.append((T0 + float(c), "click", 0.12, 1.0))
            elif typ == "key":
                ev.append((T, "soft_pop", 0.1, 0.8))
                for c in L.get("press", []):
                    ev.append((T0 + float(c), "key", 0.08, 1.2))
            elif typ == "toast":
                ev += [(T, "soft_pop", 0.12, 1.0), (T + 0.05, "chime", 0.9, 0.7)]
            elif typ == "files":
                for i in range(len(L.get("files", [".txt", ".srt", ".vtt", ".md"]))):
                    ev.append((T + i * float(L.get("stagger", 0.1)), "soft_pop", 0.1, 0.9))
                ev.append((T, "swish", 0.5, 0.6))
            elif typ == "menu":
                ev.append((T, "soft_pop", 0.1, 0.8))
            elif typ == "checklist":
                times = L.get("times") or [at + 0.3 + i * float(L.get("stagger", 0.5)) for i in range(len(L.get("items", [])))]
                for x in times:
                    ev.append((T0 + float(x), "soft_pop", 0.1, 0.9))
            elif typ == "number":
                c = L.get("count", {})
                cd = float(c.get("dur", 1.2))
                for kk in range(int(cd * 14)):
                    ev.append((T + float(c.get("delay", 0.1)) + cd * (1 - (1 - kk / (cd * 14)) ** 0.5), "tick", 0.03, 0.7))
            elif typ == "logo":
                ev += [(T, "swish", 0.5, 0.6), (T + 0.1, "chime", 1.2, 0.5)]
            elif typ in ("bubble",):
                ev.append((T, "soft_pop", 0.12, 1.0))
            elif typ in NATIVE:
                an = L.get("anim", NATIVE[typ]["anim"])
                if an in ("pop", "zoom", "drop"):
                    ev.append((T, "soft_pop", 0.1, 0.7))
                elif an in ("rise", "blur") or an in SLIDE:
                    ev.append((T, "swish", 0.35, 0.35))
            else:
                an = L.get("anim", M.default_anim(L))
                if an == "slam" or typ == "stamp":
                    ev.append((T + 0.24, "thud", 0.35, 1.0))
                elif an in ("pop", "zoom"):
                    ev.append((T, "pop", 0.12, 0.8))
                elif an == "drop" or an.startswith("slide"):
                    ev.append((T, "whoosh", 0.3, 0.4))
                elif an == "type":
                    nn = len(L.get("text", ""))
                    for kk in range(nn):
                        ev.append((T + kk / float(L.get("cps", 22)), "tick", 0.03, 1.0))
        for e in sc.get("sfx", []):
            ev.append((T0 + e["at"], e["kind"], e.get("len", 0.6), e.get("gain", 1.0)))
    return ev


M.sfx_events = sfx_events


# ---- built-in music bed ("music": "auto")
def _flt(x, lo=None, hi=None):
    SR = M.SR
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR) + 1e-6
    if hi:
        X *= 1 / (1 + (f / hi) ** 4)
    if lo:
        X *= (f / lo) ** 4 / (1 + (f / lo) ** 4)
    return np.fft.irfft(X, len(x))


def music_bed(total, opts, rng):
    SR = M.SR
    bpm = float(opts.get("bpm", 118))
    beat = 60 / bpm
    st = beat / 2  # eighth notes
    root = int(opts.get("root", 48))
    prog = opts.get("progression", [[0, 4, 7], [7, 11, 14], [9, 12, 16], [5, 9, 12]])
    roots = opts.get("bass", [0, 7, 9, 5])
    n = int(total * SR) + SR * 3
    mus = np.zeros((n, 2))
    mtof = lambda m: 440 * 2 ** ((m - 69) / 12)

    def tt(d):
        return np.arange(int(d * SR)) / SR

    def add(x, t0, g=1.0, pan=0.0):
        i0 = int(t0 * SR)
        if i0 >= n:
            return
        x = x[:n - i0]
        mus[i0:i0 + len(x), 0] += x * g * (1 - max(0, pan))
        mus[i0:i0 + len(x), 1] += x * g * (1 + min(0, pan))

    def kick():
        t = tt(0.32); f = 46 + 95 * np.exp(-t / 0.028)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.12)

    def clap():
        t = tt(0.22)
        return _flt(rng.standard_normal(len(t)), 900, 5000) * (np.exp(-t / 0.05) + 0.6 * np.exp(-np.maximum(0, t - 0.012) / 0.01)) * 0.35

    def hat():
        t = tt(0.06)
        return _flt(rng.standard_normal(len(t)), 7000) * np.exp(-t / 0.014) * 0.3

    def bass(m, d):
        t = tt(d); ph = 2 * np.pi * mtof(m) * t
        return _flt(np.tanh(1.5 * (np.sin(ph) + 0.3 * np.sin(2 * ph))), hi=650) * np.minimum(1, t / 0.004) * np.exp(-t / (d * 0.75)) * 0.5

    def pluck(m, d=0.45):
        t = tt(d); f = mtof(m)
        x = np.sign(np.sin(2 * np.pi * f * t)) * 0.25 + np.sin(2 * np.pi * f * t)
        return _flt(x, hi=2800) * np.exp(-t / 0.13) * np.minimum(1, t / 0.003) * 0.25

    def pad(ms, d):
        t = tt(d)
        x = sum(np.sin(2 * np.pi * mtof(m) * t + 0.6 * np.sin(2 * np.pi * 0.25 * t)) for m in ms) / len(ms)
        return _flt(x, hi=1500) * np.minimum(1, t / 0.35) * np.minimum(1, np.maximum(0, d - t) / 0.35) * 0.2

    end = max(st * 4, total - float(opts.get("tail", 1.5)))
    breaks = [tuple(b) for b in opts.get("breaks", [])]
    arp = [0, 1, 2, 1, 2, 0, 1, 2]
    intro = float(opts.get("intro", 2 * beat * 4 / 4))
    i = 0
    while i * st < end:
        t = i * st
        bar = int(t // (beat * 4)) % len(prog)
        step = i % 8
        on = step % 2 == 0
        drums = t >= intro and not any(a <= t < b for a, b in breaks)
        ch = [root + 12 + v for v in prog[bar]]
        if drums and on:
            add(kick(), t, 0.85)
        if drums and step in (2, 6):
            add(clap(), t, 0.55, 0.1)
        if drums and not on:
            add(hat(), t, 0.45, -0.2)
        if drums:
            add(bass(root - 12 + roots[bar] + (12 if step in (3, 7) else 0), st * 0.9), t, 0.75)
        add(pluck(ch[arp[step] % 3] + 12), t, 0.4 if drums else 0.3, (step - 3.5) / 8)
        if step == 0 and (i // 8) % 1 == 0 and t % (beat * 4) < st:
            add(pad(ch, beat * 4), t, 0.45)
        i += 1
    fin = [root + 12 + v for v in prog[0]]
    add(pad(fin + [fin[0] + 12], 2.0), end, 0.8)
    add(kick(), end, 0.9)
    add(pluck(fin[0] + 24, 1.2), end, 0.5)
    return mus[:int(total * SR)]


def build_audio(path_wav, ff):
    SR = M.SR
    au = M.SPEC.get("audio", {})
    n = int(M.TOTAL * SR)
    mix = np.zeros((n, 2))
    rng = np.random.default_rng(7)
    if au.get("sfx", True):
        bus = np.zeros(n)
        for t0, kind, length, gain in sfx_events():
            s = sfx(kind, length, rng) * gain
            i0 = int(max(0, t0) * SR)
            if i0 >= n:
                continue
            i1 = min(n, i0 + len(s))
            bus[i0:i1] += s[:i1 - i0]
        mix += bus[:, None] * au.get("sfx_gain", 0.5)
    voice = None
    if au.get("voice"):
        v = M.decode_audio(au["voice"], ff)
        off = int(au.get("voice_at", 0) * SR)
        voice = np.zeros((n, 2))
        m = max(0, min(n - off, len(v)))
        voice[off:off + m] = v[:m] * au.get("voice_gain", 1.0)
        if len(v) + off > n + SR * 0.1:
            print(f"[saas-motion] voice is longer than the video ({(len(v) + off) / SR:.1f}s vs {M.TOTAL:.1f}s)", file=sys.stderr)
        mix += voice
    mu = au.get("music")
    if mu:
        if mu == "auto" or isinstance(mu, dict):
            opts = mu if isinstance(mu, dict) else {}
            if "breaks" not in opts:
                br = []
                for si in range(1, len(M.SCENES)):
                    tr, d = M.transition_of(si)
                    if tr.get("type") in ("blur_zoom", "zoom_through"):
                        br.append((M.STARTS[si] - d / 2 - 0.5, M.STARTS[si] - d / 2))
                opts = dict(opts, breaks=br)
            mus = music_bed(M.TOTAL, opts, np.random.default_rng(3))
        else:
            mus = M.decode_audio(mu, ff)
            if len(mus) < n:
                mus = np.tile(mus, (n // len(mus) + 1, 1))
        mus = mus[:n]
        if len(mus) < n:
            mus = np.pad(mus, ((0, n - len(mus)), (0, 0)))
        rms = np.sqrt(np.mean(mus ** 2)) + 1e-9
        if voice is not None:
            vr = np.sqrt(np.mean(voice[np.abs(voice) > 1e-4] ** 2)) if np.any(np.abs(voice) > 1e-4) else 0.1
            mus *= vr / rms * 10 ** (float(au.get("music_db", -14)) / 20)
            k = int(0.25 * SR)
            c = np.concatenate([[0], np.cumsum(np.abs(voice[:, 0]))])
            i = np.arange(n)
            env = (c[np.minimum(n, i + k // 2)] - c[np.maximum(0, i - k // 2)]) / k
            env = np.clip(env / (env.max() * 0.25 + 1e-9), 0, 1)
            mus *= (1 - float(au.get("duck", 0.45)) * env)[:, None]
        else:
            mus *= 0.18 / rms * float(au.get("music_gain", 1.0))
        fade = int(SR * 1.2)
        mus[-fade:] *= np.linspace(1, 0, fade)[:, None] ** 0.5
        mix += mus
    pk = np.abs(mix).max()
    if pk > 0:
        mix *= 0.89 / pk
    with wave.open(path_wav, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((mix * 32767).astype(np.int16).tobytes())


M.build_audio = build_audio


# ----------------------------------------------------------------- spec ---
_load_orig = M.load_spec


def load_spec(path, scale=None):
    _load_orig(path, scale)
    if "width" not in M.SPEC and "height" not in M.SPEC:   # this plugin defaults to 16:9
        k = scale or 1.0
        M.DW, M.DH = 1920, 1080
        M.W, M.H = int(round(1920 * k / 2) * 2), int(round(1080 * k / 2) * 2)
        M.S = M.W / 1920.0
    M.SPEC.setdefault("grain", 0)
    M.SPEC.setdefault("vignette", 0)
    if "theme" not in M.SPEC:
        M.THEME = dict(M.THEMES["saas"])
    SC.clear()


M.load_spec = load_spec

if __name__ == "__main__":
    M.main()
