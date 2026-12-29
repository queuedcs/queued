#!/usr/bin/env python3
"""Generate static/assets/og-card.jpg (1200x630) for Discord/X/Open Graph previews.

Uses the existing real map backdrop and Queued's brand colors. Run on the Linux
host (Pillow + DejaVu fonts) or any machine with Pillow and the repo checkout.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
BACKDROP = ROOT / "static" / "assets" / "backdrops" / "mirage-street.jpg"
OUT = ROOT / "static" / "assets" / "og-card.jpg"
W, H = 1200, 630

BG = (16, 23, 34)          # #101722
PANEL = (23, 33, 47)       # #17212f
ACCENT = (127, 182, 240)   # #7fb6f0
TEXT = (246, 242, 233)     # #f6f2e9
MUTED = (176, 196, 219)
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def cover(img: Image.Image, w: int, h: int) -> Image.Image:
    src_ratio = img.width / img.height
    dst_ratio = w / h
    if src_ratio > dst_ratio:
        new_w = int(img.height * dst_ratio)
        left = (img.width - new_w) // 2
        img = img.crop((left, 0, left + new_w, img.height))
    else:
        new_h = int(img.width / dst_ratio)
        top = (img.height - new_h) // 2
        img = img.crop((0, top, img.width, top + new_h))
    return img.resize((w, h), Image.Resampling.LANCZOS)


def main() -> None:
    if BACKDROP.is_file():
        base = cover(Image.open(BACKDROP).convert("RGB"), W, H)
    else:
        base = Image.new("RGB", (W, H), BG)
    # Dark tactical overlay with a subtle left-to-right gradient so text stays readable.
    overlay = Image.new("RGBA", (W, H), BG + (205,))
    grad = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for x in range(W):
        alpha = int(70 + 90 * (x / W))
        gd.line([(x, 0), (x, H)], fill=BG + (alpha,))
    base = Image.alpha_composite(Image.alpha_composite(base.convert("RGBA"), overlay), grad).convert("RGB")
    d = ImageDraw.Draw(base)
    # Accent edge bars
    d.rectangle([0, 0, 14, H], fill=ACCENT)
    d.rectangle([0, H - 10, W, H], fill=ACCENT)
    # Q emblem
    bx, by, bs = 84, 118, 152
    d.rounded_rectangle([bx, by, bx + bs, by + bs], radius=30, fill=ACCENT)
    f_q = font(FONT_BOLD, 112)
    qbox = d.textbbox((0, 0), "Q", font=f_q)
    d.text((bx + (bs - (qbox[2] - qbox[0])) / 2 - qbox[0],
            by + (bs - (qbox[3] - qbox[1])) / 2 - qbox[1]), "Q", font=f_q, fill=BG)
    # Brand + tagline
    d.text((276, 112), "QUEUED", font=font(FONT_BOLD, 104), fill=TEXT)
    d.text((282, 244), "Invite-only CS2 solo queue rankings", font=font(FONT_REG, 38), fill=TEXT)
    d.text((282, 302), "Verified Steam  ·  Real matches  ·  Real ELO", font=font(FONT_BOLD, 27), fill=ACCENT)
    # Feature chips
    chips = ["5v5 SOLO QUEUE", "CAPTAIN MAP VETO", "CS2 LEADERBOARD"]
    x = 282
    f_chip = font(FONT_BOLD, 22)
    for chip in chips:
        tw = d.textlength(chip, font=f_chip)
        d.rounded_rectangle([x, 372, x + tw + 34, 420], radius=12, fill=PANEL, outline=(54, 82, 116), width=2)
        d.text((x + 17, 382), chip, font=f_chip, fill=TEXT)
        x += tw + 48
    # Bottom URL / strapline
    d.text((84, 528), "queuedcs.com", font=font(FONT_BOLD, 34), fill=TEXT)
    d.text((520, 534), "Solo queue. Earn your rank.", font=font(FONT_REG, 26), fill=MUTED)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    base.save(OUT, "JPEG", quality=90, optimize=True, progressive=True)
    print("wrote", OUT, OUT.stat().st_size, "bytes", base.size)


if __name__ == "__main__":
    main()
