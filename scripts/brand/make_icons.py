# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Flowpay
"""Generate PayNet's launcher icon and loading (presplash) screen.

The mark is the "P" from the PayNet wordmark (docs/paynet-wordmark.png) in
white on the app's violet header gradient, with two signal arcs: payments
that travel over the phone network, even offline.

    python scripts/brand/make_icons.py

Writes into app/assets/: icon.png (legacy 512 px launcher icon),
icon_fg.png + icon_bg.png (Android adaptive icon layers) and presplash.png.
"""

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
WORDMARK = ROOT / "docs" / "paynet-wordmark.png"
OUT = ROOT / "app" / "assets"

# paynet/theme.py: header_gradient_start / ACCENT_VIOLET / BLACK.
GRADIENT_TOP = (0x8B, 0x7C, 0xFF)
GRADIENT_BOTTOM = (0x6A, 0x4F, 0xF0)
WORDMARK_VIOLET = (0x80, 0x60, 0xFF)
SPLASH_BG = (0x08, 0x07, 0x0C)
TAGLINE = (0x8E, 0x8A, 0xA3)

SS = 4  # supersampling factor for smooth edges


def _letter_p(wordmark):
    """The first glyph of the wordmark, as an alpha mask."""
    alpha = wordmark.getchannel("A")
    width, height = alpha.size
    columns = [any(alpha.getpixel((x, y)) > 0 for y in range(0, height, 2))
               for x in range(width)]
    start = columns.index(True)
    end = start
    while end < width and columns[end]:
        end += 1
    return alpha.crop((start, 0, end, height)).crop(
        alpha.crop((start, 0, end, height)).getbbox())


def _gradient(size):
    w, h = size
    top, bottom = GRADIENT_TOP, GRADIENT_BOTTOM
    grad = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / max(1, h - 1)
        grad.putpixel((0, y), tuple(round(top[i] + (bottom[i] - top[i]) * t)
                                    for i in range(3)))
    return grad.resize((w, h))


def _mark(size, scale=1.0, color=(255, 255, 255)):
    """The white P + signal arcs on a transparent square canvas."""
    s = size * SS
    canvas = Image.new("L", (s, s), 0)
    p = _letter_p(Image.open(WORDMARK).convert("RGBA"))
    target_h = int(s * 0.50 * scale)
    p = p.resize((int(p.width * target_h / p.height), target_h),
                 Image.LANCZOS)
    # Optical centring: the arcs sit up-right of the P's bowl.
    px = int(s / 2 - p.width * 0.70)
    py = int(s / 2 - p.height * 0.44)
    canvas.paste(p, (px, py), p)

    draw = ImageDraw.Draw(canvas)
    # Arcs centred on the bowl's upper-right shoulder.
    cx = px + p.width * 0.86
    cy = py + p.height * 0.16
    stroke = int(p.width * 0.115)
    for radius in (p.width * 0.46, p.width * 0.76):
        box = (cx - radius, cy - radius, cx + radius, cy + radius)
        draw.arc(box, start=-80, end=-10, fill=255, width=stroke)
        # Round caps on each arc end.
        import math
        for deg in (-80, -10):
            r_mid = radius - stroke / 2
            ex = cx + r_mid * math.cos(math.radians(deg))
            ey = cy + r_mid * math.sin(math.radians(deg))
            draw.ellipse((ex - stroke / 2, ey - stroke / 2,
                          ex + stroke / 2, ey + stroke / 2), fill=255)

    mask = canvas.resize((size, size), Image.LANCZOS)
    out = Image.new("RGBA", (size, size), color + (0,))
    out.putalpha(mask)
    return out


def _rounded_mask(size, radius_frac):
    s = size * SS
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, s - 1, s - 1), radius=int(s * radius_frac), fill=255)
    return mask.resize((size, size), Image.LANCZOS)


def make_icon(size=512):
    bg = _gradient((size, size)).convert("RGBA")
    bg.alpha_composite(_mark(size))
    icon = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    icon.paste(bg, (0, 0), _rounded_mask(size, 0.23))
    return icon


def make_adaptive(size=432):
    # Adaptive icons crop to the centre 66%: keep the mark inside it.
    return _mark(size, scale=0.72), _gradient((size, size)).convert("RGBA")


def make_presplash(width=1080, height=1920):
    splash = Image.new("RGBA", (width, height), SPLASH_BG + (255,))
    icon_size = 300
    icon = make_icon(icon_size)
    top = int(height * 0.36)
    splash.alpha_composite(icon, ((width - icon_size) // 2, top))

    wordmark = Image.open(WORDMARK).convert("RGBA")
    word_w = 460
    word_h = int(wordmark.height * word_w / wordmark.width)
    wordmark = wordmark.resize((word_w, word_h), Image.LANCZOS)
    tinted = Image.new("RGBA", wordmark.size, (255, 255, 255, 0))
    tinted.putalpha(ImageChops.multiply(
        wordmark.getchannel("A"), Image.new("L", wordmark.size, 255)))
    word_top = top + icon_size + 70
    splash.alpha_composite(tinted, ((width - word_w) // 2, word_top))

    draw = ImageDraw.Draw(splash)
    try:
        font = ImageFont.truetype("arial.ttf", 40)
    except OSError:
        font = ImageFont.load_default()
    text = "UPI payments, even offline"
    tw = draw.textlength(text, font=font)
    draw.text(((width - tw) / 2, word_top + word_h + 40), text,
              font=font, fill=TAGLINE)
    return splash.convert("RGB")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    make_icon().save(OUT / "icon.png")
    fg, bg = make_adaptive()
    fg.save(OUT / "icon_fg.png")
    bg.save(OUT / "icon_bg.png")
    make_presplash().save(OUT / "presplash.png")
    print("wrote", ", ".join(p.name for p in sorted(OUT.glob("*.png"))))


if __name__ == "__main__":
    main()
