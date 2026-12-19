"""
r3d: a small vectorised software rasteriser (numpy only) for brand-motion's 3D objects.

Meshes are built in pixel units (x right, y down, z away from the camera), rotated,
projected with a pinhole camera, z-buffered and shaded per pixel (key, fill and rim
lights, Blinn specular, a studio-softbox reflection and fresnel), with optional
textures on planar faces (screens, keyboards, icon faces, stone). Output is an RGBA
sprite plus the screen position of the model origin.
"""
import math

import numpy as np
from PIL import Image


# ------------------------------------------------------------------ meshes ---
class Mesh:
    def __init__(self, V, F, N=None, C=(200, 200, 200), UV=None, tex=-1, gloss=0.5, texs=None, double=False):
        self.V = np.asarray(V, np.float32).reshape(-1, 3)
        self.F = np.asarray(F, np.int32).reshape(-1, 3)
        n, m = len(self.V), len(self.F)
        self.N = np.asarray(N, np.float32).reshape(-1, 3) if N is not None else vertex_normals(self.V, self.F)
        C = np.asarray(C, np.float32)
        self.C = np.broadcast_to(C if C.ndim == 2 else C[:3], (n, 3)).astype(np.float32).copy()
        self.UV = np.asarray(UV, np.float32).reshape(-1, 2) if UV is not None else np.zeros((n, 2), np.float32)
        self.T = np.full(m, tex, np.int32) if np.isscalar(tex) else np.asarray(tex, np.int32)
        self.G = np.full(n, float(gloss), np.float32)
        self.texs = list(texs or [])
        self.DS = np.full(m, bool(double))
        self.IC = self.C * 0.42

    def copy(self):
        m = Mesh.__new__(Mesh)
        for k in ("V", "F", "N", "C", "UV", "T", "G", "DS", "IC"):
            setattr(m, k, getattr(self, k).copy())
        m.texs = list(self.texs)
        return m

    def transform(self, R=None, t=(0, 0, 0)):
        m = self.copy()
        if R is not None:
            R = np.asarray(R, np.float32)
            m.V = m.V @ R.T
            m.N = m.N @ R.T
        m.V = m.V + np.asarray(t, np.float32)
        return m


def merge(meshes):
    out = Mesh.__new__(Mesh)
    V, F, N, C, UV, T, G, texs, DS, IC = [], [], [], [], [], [], [], [], [], []
    off = 0
    for m in meshes:
        V.append(m.V); N.append(m.N); C.append(m.C); UV.append(m.UV); G.append(m.G); DS.append(m.DS); IC.append(m.IC)
        F.append(m.F + off)
        T.append(np.where(m.T >= 0, m.T + len(texs), -1))
        texs += m.texs
        off += len(m.V)
    out.V, out.F, out.N = np.concatenate(V), np.concatenate(F), np.concatenate(N)
    out.C, out.UV, out.T, out.G = np.concatenate(C), np.concatenate(UV), np.concatenate(T), np.concatenate(G)
    out.texs = texs
    out.DS = np.concatenate(DS)
    out.IC = np.concatenate(IC)
    return out


def vertex_normals(V, F):
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    N = np.zeros_like(V)
    for i in range(3):
        np.add.at(N, F[:, i], fn)
    return N / (np.linalg.norm(N, axis=1, keepdims=True) + 1e-9)


def rot(yaw=0.0, pitch=0.0, roll=0.0):
    """yaw about the vertical axis, pitch tips the top toward the camera, roll spins in the picture plane."""
    y, p, r = map(math.radians, (yaw, pitch, roll))
    cy, sy, cp, sp, cr, sr = math.cos(y), math.sin(y), math.cos(p), math.sin(p), math.cos(r), math.sin(r)
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], np.float32)
    Rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]], np.float32)
    Rz = np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1]], np.float32)
    return Rz @ Rx @ Ry


def lathe(profile, height, color, seg=64, gloss=0.5, cap_top=True, cap_bottom=True, double=False):
    """solid of revolution, base at y = 0, top at y = -height. profile: [(y 0..1 top->bottom, r / height)]."""
    pts = np.array(profile, np.float64)
    P = np.vstack([pts[:1], pts, pts[-1:]])
    dense = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for t in np.linspace(0, 1, 7, endpoint=False):
            t2, t3 = t * t, t * t * t
            dense.append(0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    dense.append(P[-2])
    dense = np.array(dense)
    dense[:, 1] = np.maximum(dense[:, 1], 0)
    ys = dense[:, 0]
    r = dense[:, 1] * height
    yy = (ys - 1.0) * height
    # normals from the profile tangent (works for vertical steps too)
    ty = np.gradient(yy)
    tr = np.gradient(r)
    tl = np.hypot(ty, tr) + 1e-9
    ny_ = -tr / tl
    nr_ = ty / tl
    th = np.linspace(0, 2 * math.pi, seg, endpoint=False)
    c, s = np.cos(th), np.sin(th)
    K = len(ys)
    V = np.stack([r[:, None] * c[None, :], np.repeat(yy[:, None], seg, 1), r[:, None] * s[None, :]], -1).reshape(-1, 3)
    N = np.stack([nr_[:, None] * c[None, :], np.repeat(ny_[:, None], seg, 1), nr_[:, None] * s[None, :]], -1)
    N = (N / (np.linalg.norm(N, axis=-1, keepdims=True) + 1e-9)).reshape(-1, 3)
    i = np.arange(K - 1)[:, None]
    j = np.arange(seg)[None, :]
    a = i * seg + j
    b = (i + 1) * seg + j
    b2 = (i + 1) * seg + (j + 1) % seg
    a2 = i * seg + (j + 1) % seg
    F = np.concatenate([np.stack([a, b, b2], -1).reshape(-1, 3), np.stack([a, b2, a2], -1).reshape(-1, 3)])
    parts = [Mesh(V, F, N, color, gloss=gloss, double=double)]
    for end, ny, use in ((0, -1.0, cap_top), (K - 1, 1.0, cap_bottom)):
        if use and r[end] > 1e-3:
            ring = np.stack([r[end] * c, np.full(seg, yy[end]), r[end] * s], -1)
            cv = np.vstack([[0, yy[end], 0], ring])
            cf = np.array([[0, 1 + q, 1 + (q + 1) % seg] for q in range(seg)])
            parts.append(Mesh(cv, cf, np.tile([0, ny, 0], (seg + 1, 1)), color, gloss=gloss))
    return merge(parts)


def poly_area(P):
    x, y = P[:, 0], P[:, 1]
    return 0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)


def earclip(P):
    n = len(P)
    idx = list(range(n))
    tris = []

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    guard = 0
    while len(idx) > 3 and guard < 4 * n * n:
        guard += 1
        found = False
        L = len(idx)
        for k in range(L):
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % L]
            a, b, c = P[i0], P[i1], P[i2]
            if cross(a, b, c) <= 1e-9:
                continue
            ok = True
            for j in idx:
                if j in (i0, i1, i2):
                    continue
                p = P[j]
                if cross(a, b, p) >= 0 and cross(b, c, p) >= 0 and cross(c, a, p) >= 0:
                    ok = False
                    break
            if ok:
                tris.append((i0, i1, i2))
                idx.pop(k)
                found = True
                break
        if not found:
            break
    if len(idx) == 3:
        tris.append(tuple(idx))
    return tris


def extrude(poly, depth, color, bevel=0.0, front_tex=None, gloss=0.5, side_color=None, sharp=40.0):
    """prism from a 2D outline (px, y down) in the picture plane; the front cap faces the camera (-z)."""
    P = np.asarray(poly, np.float64)
    if np.allclose(P[0], P[-1]):
        P = P[:-1]
    if poly_area(P) < 0:
        P = P[::-1]
    n = len(P)
    tris = np.array(earclip(P), np.int32)
    E = np.roll(P, -1, 0) - P
    En = np.stack([E[:, 1], -E[:, 0]], 1)
    En /= np.linalg.norm(En, axis=1, keepdims=True) + 1e-9
    Vn = En + np.roll(En, 1, 0)
    Vn /= np.linalg.norm(Vn, axis=1, keepdims=True) + 1e-9
    cosang = np.sum(En * np.roll(En, 1, 0), 1)
    smooth = cosang > math.cos(math.radians(sharp))
    b = float(bevel)
    miter = Vn / np.clip(np.sum(Vn * En, 1, keepdims=True), 0.5, 1.0)
    Pin = P - miter * b
    d2 = depth / 2.0
    sc = np.asarray(side_color if side_color is not None else color, np.float32)
    parts = []
    lo, hi = Pin.min(0), Pin.max(0)
    uv = (Pin - lo) / np.maximum(hi - lo, 1e-6)
    zf, zb = -d2, d2
    # caps
    front = Mesh(np.column_stack([Pin, np.full(n, zf)]), tris,
                 np.tile([0, 0, -1.0], (n, 1)), color, UV=uv, tex=0 if front_tex is not None else -1, gloss=gloss,
                 texs=[front_tex] if front_tex is not None else [])
    back = Mesh(np.column_stack([Pin, np.full(n, zb)]), tris, np.tile([0, 0, 1.0], (n, 1)), sc, gloss=gloss)
    parts += [front, back]

    def band(Pa, za, Pb, zb_, na, nb):
        """quads along every edge between outline Pa at za and Pb at zb_; normals per edge endpoint."""
        V, N, F = [], [], []
        for i in range(n):
            j = (i + 1) % n
            ni = Vn[i] if smooth[i] else En[i]
            nj = Vn[j] if smooth[j] else En[i]
            base = len(V)
            for (pp, zz, w) in ((Pa, za, na), (Pb, zb_, nb)):
                for q, nn in ((i, ni), (j, nj)):
                    V.append((pp[q][0], pp[q][1], zz))
                    v = np.array([nn[0] * w[0], nn[1] * w[0], w[1]])
                    N.append(v / (np.linalg.norm(v) + 1e-9))
            F += [(base, base + 2, base + 3), (base, base + 3, base + 1)]
        return Mesh(V, F, N, sc, gloss=gloss)
    if b > 0:
        parts.append(band(Pin, zf, P, zf + b, (0.55, -0.83), (1.0, 0.0)))
        parts.append(band(P, zf + b, P, zb - b, (1.0, 0.0), (1.0, 0.0)))
        parts.append(band(P, zb - b, Pin, zb, (1.0, 0.0), (0.55, 0.83)))
    else:
        parts.append(band(P, zf, P, zb, (1.0, 0.0), (1.0, 0.0)))
    return merge(parts)


def rrect(w, h, r, seg=8, cx=0.0, cy=0.0):
    r = min(r, w / 2 - 1e-3, h / 2 - 1e-3)
    pts = []
    for (ox, oy, a0) in ((w / 2 - r, -h / 2 + r, -90), (w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90),
                         (-w / 2 + r, -h / 2 + r, 180)):
        for i in range(seg + 1):
            a = math.radians(a0 + 90 * i / seg)
            pts.append((cx + ox + r * math.cos(a), cy + oy + r * math.sin(a)))
    return pts


# --------------------------------------------------------------- render ---
KEY = np.array([-0.55, -0.72, -0.45]); KEY /= np.linalg.norm(KEY)
FILL = np.array([0.85, -0.15, -0.5]); FILL /= np.linalg.norm(FILL)
RIM = np.array([0.55, -0.45, 0.7]); RIM /= np.linalg.norm(RIM)


def _sample(tex, uv):
    h, w = tex.shape[:2]
    x = np.clip(uv[:, 0] * (w - 1), 0, w - 1.001)
    y = np.clip(uv[:, 1] * (h - 1), 0, h - 1.001)
    x0, y0 = x.astype(np.int32), y.astype(np.int32)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    a = tex[y0, x0] * (1 - fx) + tex[y0, x0 + 1] * fx
    b = tex[y0 + 1, x0] * (1 - fx) + tex[y0 + 1, x0 + 1] * fx
    return a * (1 - fy) + b * fy


def render(mesh, R, ss=2, persp=3.2, light=1.0, amb=0.26, shin=40.0, rim=0.4, env=0.45, max_frag=3_000_000):
    """-> (RGBA image, origin x, origin y) in output pixels."""
    V = mesh.V @ R.T
    N = mesh.N @ R.T
    ext = float(np.max(np.linalg.norm(mesh.V, axis=1))) + 1.0
    D = persp * ext * 2.0
    Z = V[:, 2] + D
    sx = V[:, 0] * D / Z * ss
    sy = V[:, 1] * D / Z * ss
    pad = 3 * ss
    # keep the model origin on a whole output pixel, so re-renders at new angles don't jitter
    x0 = math.floor(sx.min() / ss) * ss - pad
    y0 = math.floor(sy.min() / ss) * ss - pad
    W = int(math.ceil(sx.max()) - x0 + pad)
    H = int(math.ceil(sy.max()) - y0 + pad)
    sx = (sx - x0).astype(np.float32)
    sy = (sy - y0).astype(np.float32)
    F = mesh.F
    # cull faces whose vertex normals all point away (closed solids); open shells keep inner faces
    view = -np.stack([V[:, 0], V[:, 1], Z], 1)
    facing = np.sum(N * view, 1) > 0
    keep = facing[F].any(1) | mesh.DS
    Fk = F[keep]
    fids = np.nonzero(keep)[0]
    zbuf = np.full(W * H, np.inf, np.float32)
    fbuf = np.full(W * H, -1, np.int32)
    b0 = np.zeros(W * H, np.float32)
    b1 = np.zeros(W * H, np.float32)
    X, Y, ZZ = sx[Fk], sy[Fk], Z[Fk].astype(np.float32)
    bx0 = np.clip(np.floor(X.min(1)), 0, W - 1).astype(np.int64)
    bx1 = np.clip(np.ceil(X.max(1)), 0, W - 1).astype(np.int64)
    by0 = np.clip(np.floor(Y.min(1)), 0, H - 1).astype(np.int64)
    by1 = np.clip(np.ceil(Y.max(1)), 0, H - 1).astype(np.int64)
    bw, bh = bx1 - bx0 + 1, by1 - by0 + 1
    area = bw * bh
    den = (Y[:, 1] - Y[:, 2]) * (X[:, 0] - X[:, 2]) + (X[:, 2] - X[:, 1]) * (Y[:, 0] - Y[:, 2])
    ok = np.abs(den) > 1e-7
    area = np.where(ok, area, 0)
    cum = np.cumsum(area)
    starts = [0]
    while starts[-1] < len(area):
        base = cum[starts[-1] - 1] if starts[-1] > 0 else 0
        e = int(np.searchsorted(cum, base + max_frag, side="right"))
        starts.append(max(e, starts[-1] + 1))
    for c0, c1 in zip(starts, starts[1:]):
        a = area[c0:c1]
        tot = int(a.sum())
        if tot == 0:
            continue
        fi = np.repeat(np.arange(c0, c1), a)
        st = np.repeat(np.cumsum(a) - a, a)
        li = np.arange(tot, dtype=np.int64) - st
        w_ = bw[fi]
        px = bx0[fi] + li % w_
        py = by0[fi] + li // w_
        cx, cy = px.astype(np.float32) + 0.5, py.astype(np.float32) + 0.5
        Xf, Yf, d = X[fi], Y[fi], den[fi]
        l0 = ((Yf[:, 1] - Yf[:, 2]) * (cx - Xf[:, 2]) + (Xf[:, 2] - Xf[:, 1]) * (cy - Yf[:, 2])) / d
        l1 = ((Yf[:, 2] - Yf[:, 0]) * (cx - Xf[:, 2]) + (Xf[:, 0] - Xf[:, 2]) * (cy - Yf[:, 2])) / d
        l2 = 1 - l0 - l1
        ins = (l0 >= -1e-4) & (l1 >= -1e-4) & (l2 >= -1e-4)
        if not ins.any():
            continue
        fi, l0, l1, l2, px, py = fi[ins], l0[ins], l1[ins], l2[ins], px[ins], py[ins]
        zf = ZZ[fi]
        zz = l0 * zf[:, 0] + l1 * zf[:, 1] + l2 * zf[:, 2]
        idx = py * W + px
        order = np.lexsort((zz, idx))
        ids = idx[order]
        first = np.ones(len(ids), bool)
        first[1:] = ids[1:] != ids[:-1]
        sel = order[first]
        better = zz[sel] < zbuf[idx[sel]]
        sel = sel[better]
        q = idx[sel]
        zbuf[q] = zz[sel]
        fbuf[q] = fids[fi[sel]]
        b0[q] = l0[sel]
        b1[q] = l1[sel]
    pix = np.nonzero(fbuf >= 0)[0]
    out = np.zeros((H * W, 4), np.float32)
    if len(pix):
        f = fbuf[pix]
        l0, l1 = b0[pix][:, None], b1[pix][:, None]
        l2 = 1 - l0 - l1
        tri = F[f]
        nn = N[tri[:, 0]] * l0 + N[tri[:, 1]] * l1 + N[tri[:, 2]] * l2
        nn /= np.linalg.norm(nn, axis=1, keepdims=True) + 1e-9
        P = (V[tri[:, 0]] * l0 + V[tri[:, 1]] * l1 + V[tri[:, 2]] * l2)
        P[:, 2] += D
        vv = -P / (np.linalg.norm(P, axis=1, keepdims=True) + 1e-9)
        col = mesh.C[tri[:, 0]] * l0 + mesh.C[tri[:, 1]] * l1 + mesh.C[tri[:, 2]] * l2
        g = mesh.G[tri[:, 0]] * l0[:, 0] + mesh.G[tri[:, 1]] * l1[:, 0] + mesh.G[tri[:, 2]] * l2[:, 0]
        uv = mesh.UV[tri[:, 0]] * l0 + mesh.UV[tri[:, 1]] * l1 + mesh.UV[tri[:, 2]] * l2
        tid = mesh.T[f]
        emis = np.zeros(len(pix), np.float32)
        for t_i, tex in enumerate(mesh.texs):
            m = tid == t_i
            if m.any() and tex is not None:
                arr = tex if isinstance(tex, np.ndarray) else np.asarray(tex.convert("RGB"), np.float32)
                col[m] = _sample(arr, uv[m])[:, :3]
                emis[m] = 1.0 if getattr(tex, "info", {}).get("emissive") or (isinstance(tex, Image.Image) and tex.info.get("emissive")) else 0.0
        ndv = np.sum(nn * vv, 1)
        back = ndv < 0
        nn[back] *= -1
        ndv = np.abs(ndv)
        if back.any():
            tb = tri[back]
            lb0, lb1 = l0[back], l1[back]
            col[back] = mesh.IC[tb[:, 0]] * lb0 + mesh.IC[tb[:, 1]] * lb1 + mesh.IC[tb[:, 2]] * (1 - lb0 - lb1)
        dk = np.clip(nn @ KEY, 0, 1)
        df = np.clip(nn @ FILL, 0, 1)
        dr = np.clip(nn @ RIM, 0, 1)
        h1 = KEY[None, :] + vv
        h1 /= np.linalg.norm(h1, axis=1, keepdims=True)
        h2 = FILL[None, :] + vv
        h2 /= np.linalg.norm(h2, axis=1, keepdims=True)
        spec = np.clip(np.sum(nn * h1, 1), 0, 1) ** shin * 1.3 + np.clip(np.sum(nn * h1, 1), 0, 1) ** (shin / 6) * 0.12 + np.clip(np.sum(nn * h2, 1), 0, 1) ** shin * 0.35
        rr = 2 * ndv[:, None] * nn - vv
        envv = np.clip(-rr[:, 1] * 0.7 + 0.25, 0, 1) ** 1.5
        fres = (1 - ndv) ** 3
        lum = (amb + 0.95 * dk + 0.35 * df) * light
        lit = col * lum[:, None] + 255 * (g * spec + rim * dr ** 2 * (1 - ndv) * 0.9 + env * g * fres * envv)[:, None]
        e = emis[:, None]
        shaded = lit * (1 - e) + (col * 0.92 + 255 * (g * spec * 0.3)[:, None]) * e
        out[pix, :3] = np.clip(shaded, 0, 255)
        out[pix, 3] = 255
    img = Image.fromarray(out.reshape(H, W, 4).astype(np.uint8), "RGBA")
    if ss > 1:
        img = img.convert("RGBa").resize((max(1, W // ss), max(1, H // ss)), Image.LANCZOS).convert("RGBA")
    return img, -x0 / ss, -y0 / ss
