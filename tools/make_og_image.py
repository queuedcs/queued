#!/usr/bin/env python3
"""Generate the simple Queued share cards (1200x630) for Discord/X/Open Graph previews.

Uses the real site logo asset (static/assets/icon-512.png), the site's dark
palette and a compact centred lockup (logo + QUEUED + one subtle tagline) that
sits inside the centre square so any platform crop or resize keeps it intact.
Writes static/assets/og-card-v2.jpg (referenced by meta tags) and the legacy
static/assets/og-card.jpg alias. Run on a host with Pillow.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "static" / "assets"
ICON = ASSETS / "icon-512.png"
OUTS = [ASSETS / "og-card-v2.jpg", ASSETS / "og-card.jpg"]
W, H = 1200, 630

BG = (16, 23, 34)          # site --bg (dark)
TEXT = (230, 237, 247)     # site --text
MUTED = (130, 149, 173)    # site --muted
ACCENT = (127, 182, 240)   # site --accent (subtle grid)
FONT_CANDIDATES = {
    "display": [
        "/usr/share/fonts/truetype/rajdhani/Rajdhani-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
    "body": [
        "/usr/share/fonts/truetype/inter/Inter-Regular.ttf",
        "/usr/share/fonts/truetype/inter/Inter-Medium.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
}


def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES[kind]:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def main() -> None:
    img = Image.new("RGB", (W, H), BG)
    # Subtle 48px grid like the site body.
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    for x in range(0, W, 48):
        gd.line([(x, 0), (x, H)], fill=ACCENT + (9,))
    for y in range(0, H, 48):
        gd.line([(0, y), (W, y)], fill=ACCENT + (9,))
    img = Image.alpha_composite(img.convert("RGBA"), grid).convert("RGB")
    d = ImageDraw.Draw(img)

    mark = Image.open(ICON).convert("RGBA")
    mark = mark.resize((92, 92), Image.Resampling.LANCZOS)

    f_name = font("display", 78)
    name = "QUEUED"
    tracking = 8
    widths = [d.textlength(ch, font=f_name) for ch in name]
    name_w = sum(widths) + tracking * (len(name) - 1)
    gap = 20
    total_w = mark.width + gap + name_w
    brand_top = 240
    x = int((W - total_w) / 2)
    img.paste(mark, (x, brand_top), mark)

    nb = d.textbbox((0, 0), name, font=f_name)
    name_h = nb[3] - nb[1]
    tx = x + mark.width + gap
    ty = brand_top + (mark.height - name_h) / 2 - nb[1]
    for ch, cw in zip(name, widths):
        d.text((tx, ty), ch, font=f_name, fill=TEXT)
        tx += cw + tracking

    tagline = "Solo queue ranked matchmaking system"
    f_tag = font("body", 24)
    tw = d.textlength(tagline, font=f_tag)
    tb = d.textbbox((0, 0), tagline, font=f_tag)
    d.text(((W - tw) / 2, brand_top + mark.height + 28 - tb[1]), tagline, font=f_tag, fill=MUTED)

    OUTS[0].parent.mkdir(parents=True, exist_ok=True)
    for out in OUTS:
        img.save(out, "JPEG", quality=86, optimize=True, progressive=True, subsampling=1)
        print("wrote", out, out.stat().st_size, "bytes", img.size)


if __name__ == "__main__":
    main()
