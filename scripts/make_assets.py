#!/usr/bin/env python3
"""Generates the logo assets in assets/ from one source.

    assets/logo.svg             square icon (rounded corners)
    assets/logo-round.svg       the same, cropped to a circle
    assets/banner.svg           README banner, text converted to outlines
    assets/logo.png             512 px icon
    assets/telegram-avatar.png  640 px, full bleed, for the bot's profile picture
                                (Telegram crops it to a circle itself)

Needs JetBrains Mono (for the outlines), fontTools and cairosvg. Easiest in a
throwaway container, run from the project root:

    docker run --rm -e PYTHONDONTWRITEBYTECODE=1 -e HOST_UID=$(id -u) -e HOST_GID=$(id -g) \\
      -v "$PWD":/w -w /w python:3.12-slim sh -c '
        apt-get update -qq && apt-get install -y -qq fonts-jetbrains-mono libcairo2 &&
        pip install -q fonttools cairosvg && python scripts/make_assets.py &&
        chown -R $HOST_UID:$HOST_GID assets'
"""

from __future__ import annotations

import os
import sys

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "assets")
FONT_DIR = "/usr/share/fonts/truetype/jetbrains-mono"

NAVY = "#0B1220"
BLUE = "#0B3D91"
GRID = "#2A63B8"
AMBER = "#FFB000"
DIM = "#7DD3FC"
WHITE = "#FFFFFF"
SLATE = "#94A3B8"

PULSE = "M44 112 H92 L106 82 L126 142 L144 100 L154 112 H212"


def background(radius: int, size: int = 256) -> str:
    """Blueprint sheet: blue square (or circle) with a faint grid."""
    return (
        '<defs><pattern id="bpgrid" width="16" height="16" patternUnits="userSpaceOnUse">'
        f'<path d="M16 0H0V16" fill="none" stroke="{GRID}" stroke-width="1" opacity="0.55"/></pattern></defs>'
        f'<rect width="{size}" height="{size}" rx="{radius}" fill="{BLUE}"/>'
        f'<rect width="{size}" height="{size}" rx="{radius}" fill="url(#bpgrid)"/>'
    )


def drawing() -> str:
    """The container drawing: centerline, container, fittings, pulse, dimension line."""
    ribs = "".join(
        f'<line x1="{44 + 168 / 9 * i:.1f}" y1="76" x2="{44 + 168 / 9 * i:.1f}" y2="148"/>' for i in range(1, 9)
    )
    return (
        f'<line x1="128" y1="40" x2="128" y2="216" stroke="{WHITE}" stroke-width="2" '
        'stroke-dasharray="10 4 2 4" opacity="0.7"/>'
        f'<rect x="44" y="64" width="168" height="96" fill="none" stroke="{WHITE}" stroke-width="5"/>'
        f'<g stroke="{WHITE}" stroke-width="3" opacity="0.35">{ribs}</g>'
        f'<g fill="{BLUE}" stroke="{WHITE}" stroke-width="4">'
        '<rect x="36" y="56" width="16" height="16" rx="3"/><rect x="204" y="56" width="16" height="16" rx="3"/>'
        '<rect x="36" y="152" width="16" height="16" rx="3"/><rect x="204" y="152" width="16" height="16" rx="3"/></g>'
        f'<path d="{PULSE}" fill="none" stroke="{AMBER}" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<circle cx="212" cy="112" r="8" fill="{AMBER}"/>'
        f'<g stroke="{DIM}" stroke-width="3" fill="{DIM}">'
        '<line x1="44" y1="192" x2="212" y2="192"/><line x1="44" y1="180" x2="44" y2="204"/>'
        '<line x1="212" y1="180" x2="212" y2="204"/>'
        '<polygon points="44,192 58,186 58,198" stroke="none"/><polygon points="212,192 198,186 198,198" stroke="none"/></g>'
    )


def scaled(inner: str, factor: float) -> str:
    """Shrink the drawing around the center, to keep it inside a circle."""
    return f'<g transform="translate(128 128) scale({factor}) translate(-128 -128)">{inner}</g>'


TITLE = "containeer"


def icon_svg(radius: int, drawing_scale: float = 1.0) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256" role="img" '
        f'aria-label="{TITLE}"><title>{TITLE}</title>'
        + background(radius)
        + (scaled(drawing(), drawing_scale) if drawing_scale != 1.0 else drawing())
        + "</svg>"
    )


# --- text as outlines --------------------------------------------------------


class Font:
    def __init__(self, filename: str):
        self.font = TTFont(os.path.join(FONT_DIR, filename))
        self.glyphs = self.font.getGlyphSet()
        self.cmap = self.font.getBestCmap()
        self.upm = self.font["head"].unitsPerEm

    def advance(self, text: str, size: float) -> float:
        return sum(self.glyphs[self.cmap[ord(c)]].width for c in text) * size / self.upm

    def path(self, text: str, size: float, x: float, y: float) -> str:
        """SVG path data for `text` with its baseline at y, starting at x."""
        scale = size / self.upm
        pen = SVGPathPen(self.glyphs, ntos=lambda v: f"{v:.2f}".rstrip("0").rstrip("."))
        cursor = x
        for char in text:
            glyph = self.glyphs[self.cmap[ord(char)]]
            glyph.draw(TransformPen(pen, (scale, 0, 0, -scale, cursor, y)))
            cursor += glyph.width * scale
        return pen.getCommands()


def banner_svg() -> str:
    bold = Font("JetBrainsMono-Bold.ttf")
    regular = Font("JetBrainsMono-Regular.ttf")
    width, height = 1280, 320
    text_x = 320
    name, tagline = "containeer", "Your containers, on watch."

    name_size, tag_size = 88, 32
    name_y, tag_y, dim_y = 152, 204, 246
    cursor_x = text_x + bold.advance(name, name_size)
    dim_end = cursor_x + bold.advance("_", name_size)  # the dimension line is as wide as the wordmark
    tag_end = text_x + regular.advance(tagline, tag_size)
    if tag_end > width - 48:
        sys.exit(f"tagline too long: ends at {tag_end:.0f}px")

    grid = (
        '<pattern id="dkgrid" width="32" height="32" patternUnits="userSpaceOnUse">'
        '<path d="M32 0H0V32" fill="none" stroke="#16233A" stroke-width="1"/></pattern>'
    )
    dim = (
        f'<g stroke="{DIM}" stroke-width="2.5" fill="{DIM}" opacity="0.6">'
        f'<line x1="{text_x}" y1="{dim_y}" x2="{dim_end:.1f}" y2="{dim_y}"/>'
        f'<line x1="{text_x}" y1="{dim_y - 9}" x2="{text_x}" y2="{dim_y + 9}"/>'
        f'<line x1="{dim_end:.1f}" y1="{dim_y - 9}" x2="{dim_end:.1f}" y2="{dim_y + 9}"/>'
        f'<polygon points="{text_x},{dim_y} {text_x + 11},{dim_y - 5} {text_x + 11},{dim_y + 5}" stroke="none"/>'
        f'<polygon points="{dim_end:.1f},{dim_y} {dim_end - 11:.1f},{dim_y - 5} {dim_end - 11:.1f},{dim_y + 5}" stroke="none"/></g>'
    )
    icon = (
        '<g transform="translate(48 48) scale(0.875)">'
        '<clipPath id="iconclip"><rect width="256" height="256" rx="56"/></clipPath>'
        f'<g clip-path="url(#iconclip)">{background(56)}{drawing()}</g></g>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{TITLE}: {tagline}"><title>{TITLE}</title>'
        f'<defs>{grid}</defs>'
        f'<rect width="{width}" height="{height}" rx="28" fill="{NAVY}"/>'
        f'<rect width="{width}" height="{height}" rx="28" fill="url(#dkgrid)"/>'
        + icon
        + f'<path d="{bold.path(name, name_size, text_x, name_y)}" fill="#F8FAFC"/>'
        + f'<path d="{bold.path("_", name_size, cursor_x, name_y)}" fill="{AMBER}"/>'
        + f'<path d="{regular.path(tagline, tag_size, text_x + 2, tag_y)}" fill="{SLATE}"/>'
        + dim
        + "</svg>"
    )


def main() -> None:
    import cairosvg

    os.makedirs(OUT, exist_ok=True)
    files = {
        "logo.svg": icon_svg(56),
        "logo-round.svg": icon_svg(128, 0.86),
        "banner.svg": banner_svg(),
    }
    for name, svg in files.items():
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as handle:
            handle.write(svg + "\n")

    cairosvg.svg2png(bytestring=files["logo.svg"].encode(), write_to=os.path.join(OUT, "logo.png"),
                     output_width=512, output_height=512)
    # Full bleed (no rounded corners) with the drawing pulled in: Telegram crops
    # the picture to a circle, so nothing important may sit in the corners.
    avatar = icon_svg(0, 0.86)
    cairosvg.svg2png(bytestring=avatar.encode(), write_to=os.path.join(OUT, "telegram-avatar.png"),
                     output_width=640, output_height=640)
    print("written to", OUT, "->", ", ".join(sorted(os.listdir(OUT))))


if __name__ == "__main__":
    main()
