"""Export Archivah logo files (direction 1: alef + check).

Wordmarks are converted to outlines, so the SVG files need no fonts.
Run: python3 -I export_brand.py <fonts_dir> <out_dir>
"""
import io, json, sys, os
from fontTools.ttLib import TTFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.boundsPen import BoundsPen
import uharfbuzz as hb
import cairosvg
from PIL import Image

FONTS, OUT = sys.argv[1], sys.argv[2]
KUFI700 = FONTS + "/noto-kufi-arabic/files/noto-kufi-arabic-arabic-700-normal.woff2"
KUFI500 = FONTS + "/noto-kufi-arabic/files/noto-kufi-arabic-arabic-500-normal.woff2"
PLEX500 = FONTS + "/ibm-plex-sans/files/ibm-plex-sans-latin-500-normal.woff2"

BRAND, NIGHT, MINT, PAPER, INK = "#0B5C55", "#0F2B2D", "#7FD6C7", "#F3F5F4", "#14211F"
MUTED, NAV_MUTED, ON_NAV, WHITE = "#55635F", "#9DB5B2", "#D7E3E1", "#FFFFFF"


class Face:
    def __init__(self, path):
        tt = TTFont(path)
        tt.flavor = None
        buf = io.BytesIO()
        tt.save(buf)
        self.tt = TTFont(io.BytesIO(buf.getvalue()))
        self.gs = self.tt.getGlyphSet()
        self.order = self.tt.getGlyphOrder()
        self.upem = self.tt["head"].unitsPerEm
        self.hb = hb.Font(hb.Face(buf.getvalue()))

    def shape(self, text, rtl, tracking_em=0.0):
        b = hb.Buffer()
        b.add_str(text)
        if rtl:
            b.direction, b.script, b.language = "rtl", "Arab", "ar"
        else:
            b.direction, b.script, b.language = "ltr", "Latn", "en"
        hb.shape(self.hb, b)
        out, x = [], 0.0
        n = len(b.glyph_infos)
        for i, (info, pos) in enumerate(zip(b.glyph_infos, b.glyph_positions)):
            out.append((self.order[info.codepoint], x + pos.x_offset, pos.y_offset))
            x += pos.x_advance
            if i < n - 1:
                x += tracking_em * self.upem
        return out

    def draw(self, text, size, rtl=False, tracking_em=0.0, dx=0.0, dy=0.0):
        """Return (path d, bbox) with y pointing down, baseline at dy."""
        s = size / self.upem
        glyphs = self.shape(text, rtl, tracking_em)
        sp, bp = SVGPathPen(self.gs, ntos=lambda v: ("%.2f" % v).rstrip("0").rstrip(".")), BoundsPen(self.gs)
        for name, gx, gy in glyphs:
            t = (s, 0, 0, -s, dx + gx * s, dy - gy * s)
            self.gs[name].draw(TransformPen(sp, t))
            self.gs[name].draw(TransformPen(bp, t))
        return sp.getCommands(), bp.bounds


def placed(face, text, size, right, top, rtl=False, tracking_em=0.0, center=None):
    """Draw text so its ink box has the given right edge (or center x) and top."""
    _, (x0, y0, x1, y1) = face.draw(text, size, rtl, tracking_em)
    dx = (center - (x0 + x1) / 2) if center is not None else (right - x1)
    d, box = face.draw(text, size, rtl, tracking_em, dx=dx, dy=top - y0)
    return d, box


def mark(variant, x=0.0, y=0.0, scale=1.0, tile=True, radius=14):
    c = {
        "primary": (BRAND, WHITE, MINT),
        "reversed": (PAPER, NIGHT, BRAND),
        "mono-black": (INK, WHITE, WHITE),
        "mono-white": (WHITE, INK, INK),
    }[variant]
    parts = []
    if tile:
        parts.append('<rect width="64" height="64" rx="%s" fill="%s"/>' % (radius, c[0]))
    parts.append('<rect x="28" y="29" width="8" height="26" rx="2" fill="%s"/>' % c[1])
    parts.append('<path d="M21 16 L28.5 22.5 L43 9.5" fill="none" stroke="%s" stroke-width="5.5" stroke-linecap="round" stroke-linejoin="round"/>' % c[2])
    body = "".join(parts)
    if x or y or scale != 1.0:
        return '<g transform="translate(%.2f %.2f) scale(%.4f)">%s</g>' % (x, y, scale, body)
    return body


def svg(w, h, body, label):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %.2f %.2f" width="%.0f" height="%.0f" role="img" aria-label="%s">'
            '<title>%s</title>%s</svg>\n') % (w, h, w * 4, h * 4, label, label, body)


kufi, kufi500, plex = Face(KUFI700), Face(KUFI500), Face(PLEX500)
AR, LA = "أرشيفه", "ARCHIVAH"
CLEAR = 16.0  # a quarter of the mark's side


def horizontal(variant, ar_fill, la_fill):
    a_size, l_size, gap, g = 34.5, 8.6, 14.8, 5.5
    _, a = kufi.draw(AR, a_size, rtl=True)
    _, l = plex.draw(LA, l_size, tracking_em=0.32)
    aw, ah, lw, lh = a[2] - a[0], a[3] - a[1], l[2] - l[0], l[3] - l[1]
    W = max(aw, lw)
    top = CLEAR + (64 - (ah + g + lh)) / 2
    right = CLEAR + W
    ad, _ = placed(kufi, AR, a_size, right, top, rtl=True)
    ld, _ = placed(plex, LA, l_size, right, top + ah + g, tracking_em=0.32)
    body = ('<path d="%s" fill="%s"/><path d="%s" fill="%s"/>' % (ad, ar_fill, ld, la_fill)
            + mark(variant, right + gap, CLEAR))
    return svg(right + gap + 64 + CLEAR, 64 + 2 * CLEAR, body, "أرشيفه Archivah")


def stacked(variant, ar_fill, la_fill):
    a_size, l_size, g1, g2 = 26.7, 9.8, 9.0, 5.0
    _, a = kufi.draw(AR, a_size, rtl=True)
    _, l = plex.draw(LA, l_size, tracking_em=0.32)
    aw, ah, lw, lh = a[2] - a[0], a[3] - a[1], l[2] - l[0], l[3] - l[1]
    W = max(64, aw, lw)
    cx = CLEAR + W / 2
    y = CLEAR + 64 + g1
    ad, _ = placed(kufi, AR, a_size, None, y, rtl=True, center=cx)
    ld, _ = placed(plex, LA, l_size, None, y + ah + g2, tracking_em=0.32, center=cx)
    body = (mark(variant, cx - 32, CLEAR)
            + '<path d="%s" fill="%s"/><path d="%s" fill="%s"/>' % (ad, ar_fill, ld, la_fill))
    return svg(W + 2 * CLEAR, y + ah + g2 + lh + CLEAR, body, "أرشيفه Archivah")


def square_icon(px, maskable):
    """Opaque square icon: full-bleed brand colour, glyph inside the safe zone."""
    k = 0.72 if maskable else 0.92
    inner = mark("primary", 32 - 32 * k, 32 - 32 * k, k, tile=False)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="%d" height="%d">'
            '<rect width="64" height="64" fill="%s"/>%s</svg>') % (px, px, BRAND, inner)


def og_image():
    W, H = 1200.0, 630.0
    k = 3.4  # mark scale: 64 -> 217.6 px
    side = 64 * k
    a_size, t_size, gap, g = 124.0, 34.0, 52.0, 30.0
    _, a = kufi.draw(AR, a_size, rtl=True)
    _, t = kufi500.draw("مطابقة المدفوعات ومعالجة المستندات", t_size, rtl=True)
    aw, ah, tw, th = a[2] - a[0], a[3] - a[1], t[2] - t[0], t[3] - t[1]
    tb_w = max(aw, tw)
    total = tb_w + gap + side
    left = (W - total) / 2
    right = left + tb_w
    top = (H - (ah + g + th)) / 2
    ad, _ = placed(kufi, AR, a_size, right, top, rtl=True)
    td, _ = placed(kufi500, "مطابقة المدفوعات ومعالجة المستندات", t_size, right, top + ah + g, rtl=True)
    body = ('<rect width="1200" height="630" fill="%s"/>' % NIGHT
            + '<path d="%s" fill="%s"/><path d="%s" fill="%s"/>' % (ad, WHITE, td, ON_NAV)
            + mark("reversed", right + gap, (H - side) / 2, k))
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 630" width="1200" height="630">%s</svg>') % body


def write(rel, text):
    p = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(text)
    return p


def png(rel, svg_text, width):
    p = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    cairosvg.svg2png(bytestring=svg_text.encode("utf-8"), write_to=p, output_width=width)
    return p


files = {}
for v in ("primary", "reversed", "mono-black", "mono-white"):
    name = "archivah-mark" + ("" if v == "primary" else "-" + v) + ".svg"
    files[name] = svg(64, 64, mark(v), "علامة أرشيفه")
    write("logo/" + name, files[name])
files["bare"] = svg(64, 64, '<rect x="28" y="29" width="8" height="26" rx="2" fill="%s"/><path d="M21 16 L28.5 22.5 L43 9.5" fill="none" stroke="%s" stroke-width="5.5" stroke-linecap="round" stroke-linejoin="round"/>' % (NIGHT, BRAND), "علامة أرشيفه")
write("logo/archivah-mark-no-tile.svg", files["bare"])

H = {
    "archivah-logo-horizontal.svg": horizontal("primary", NIGHT, MUTED),
    "archivah-logo-horizontal-reversed.svg": horizontal("reversed", WHITE, NAV_MUTED),
    "archivah-logo-horizontal-mono-black.svg": horizontal("mono-black", INK, INK),
    "archivah-logo-horizontal-mono-white.svg": horizontal("mono-white", WHITE, WHITE),
    "archivah-logo-stacked.svg": stacked("primary", NIGHT, MUTED),
    "archivah-logo-stacked-reversed.svg": stacked("reversed", WHITE, NAV_MUTED),
}
for name, text in H.items():
    write("logo/" + name, text)

png("png/archivah-logo-horizontal.png", H["archivah-logo-horizontal.svg"], 1600)
png("png/archivah-logo-horizontal-reversed.png", H["archivah-logo-horizontal-reversed.svg"], 1600)
png("png/archivah-logo-stacked.png", H["archivah-logo-stacked.svg"], 1000)
png("png/archivah-logo-stacked-reversed.png", H["archivah-logo-stacked-reversed.svg"], 1000)
png("png/archivah-mark-1024.png", files["archivah-mark.svg"], 1024)

write("app/favicon.svg", files["archivah-mark.svg"])
png("app/icon-192.png", files["archivah-mark.svg"], 192)
png("app/icon-512.png", files["archivah-mark.svg"], 512)
png("app/icon-maskable-192.png", square_icon(192, True), 192)
png("app/icon-maskable-512.png", square_icon(512, True), 512)
png("app/apple-touch-icon.png", square_icon(180, False), 180)
og = og_image()
png("app/og-image.png", og, 1200)
ico_src = png("app/_fav.png", files["archivah-mark.svg"], 256)
Image.open(ico_src).save(os.path.join(OUT, "app/favicon.ico"), sizes=[(16, 16), (32, 32), (48, 48)])
os.remove(ico_src)
write("app/manifest-icons.json", json.dumps({
    "name": "أرشيفه", "short_name": "أرشيفه", "lang": "ar", "dir": "rtl",
    "theme_color": NIGHT, "background_color": NIGHT,
    "icons": [
        {"src": "/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": "/icons/icon-maskable-192.png", "sizes": "192x192", "type": "image/png", "purpose": "maskable"},
        {"src": "/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ]}, ensure_ascii=False, indent=2) + "\n")

for root, _, names in os.walk(OUT):
    for n in sorted(names):
        p = os.path.join(root, n)
        print("%8d  %s" % (os.path.getsize(p), os.path.relpath(p, OUT)))
print("glyphs:", [g for g, _, _ in kufi.shape(AR, True)])
