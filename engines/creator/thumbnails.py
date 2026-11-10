"""Thumbnail composer (Pillow). Local only — never uploads anything."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

SIZE = (1280, 720)
_FONTS = ("arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf")


def _font(size: int):
    for name in _FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= max_width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    return lines + ([line] if line else [])


def _gradient(size, top, bottom) -> Image.Image:
    img = Image.new("RGB", size, top)
    px = ImageDraw.Draw(img)
    for y in range(size[1]):
        t = y / max(1, size[1] - 1)
        px.line([(0, y), (size[0], y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    return img


def make_thumbnail(title: str, out: str | Path, *, background: str | Path | None = None,
                   accent: tuple[int, int, int] = (255, 196, 0), size=SIZE) -> Path:
    title = (title or "").strip().upper()
    if not title:
        raise ValueError("Başlık boş.")
    if background:
        base = Image.open(background).convert("RGB")
        scale = max(size[0] / base.width, size[1] / base.height)
        base = base.resize((int(base.width * scale) + 1, int(base.height * scale) + 1))
        left, top = (base.width - size[0]) // 2, (base.height - size[1]) // 2
        base = base.crop((left, top, left + size[0], top + size[1]))
        base = Image.blend(base, base.filter(ImageFilter.GaussianBlur(2)), 0.3)
    else:
        base = _gradient(size, (12, 18, 40), (70, 20, 90))
    shade = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(shade).rectangle([0, int(size[1] * 0.45), size[0], size[1]], fill=(0, 0, 0, 150))
    img = Image.alpha_composite(base.convert("RGBA"), shade)
    draw = ImageDraw.Draw(img)
    font_size = 150
    while font_size > 48:
        font = _font(font_size)
        lines = _wrap(draw, title, font, size[0] - 120)
        if len(lines) <= 3 and all(draw.textlength(l, font=font) <= size[0] - 120 for l in lines):
            break
        font_size -= 8
    line_h = font_size + 10
    y = size[1] - 60 - line_h * len(lines)
    for line in lines:
        draw.text((60, y), line, font=font, fill=accent, stroke_width=6, stroke_fill=(0, 0, 0))
        y += line_h
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out, "PNG")
    return out
