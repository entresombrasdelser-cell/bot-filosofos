"""La frase en pantalla: composición tipográfica y animación.

Cada palabra emerge desenfocada y se asienta en su sitio, una tras otra; luego se abre el filete y aparecen el autor,
la fuente y la cuenta. Todo va en un único bloque centrado, dentro de la zona que Instagram no tapa con sus botones.

Fuentes (licencia SIL Open Font, incluidas en fonts/): Cormorant Garamond para la frase, Cinzel para el autor y
EB Garamond cursiva para la obra (sus cifras se leen mejor).
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = Path(__file__).resolve().parent.parent / "fonts"
HANDLE = "@entresombrasdelser"  # marca de agua

W = 1080
PAD = 70  # margen alrededor de cada pieza, para que quepan la sombra y el desenfoque
MAX_WIDTH = 850  # ancho máximo de la frase
PALETTES = {
    "reflexion": {"text": (250, 242, 226), "muted": (212, 194, 160), "accent": (226, 172, 86)},
    "espiritual": {"text": (240, 245, 255), "muted": (176, 192, 226), "accent": (140, 200, 250)},
}

WORD_GAP, WORD_TIME = 0.17, 0.85  # ritmo: una palabra cada tantos segundos y lo que tarda en asentarse
REVEAL = 3.4  # la frase completa tarda como mucho esto en aparecer


@lru_cache(maxsize=64)
def _font(name: str, weight: int, size: int) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(FONTS / f"{name}.ttf"), size)
    font.set_variation_by_axes([weight])
    return font


def _quote_font(size: int) -> ImageFont.FreeTypeFont:
    return _font("CormorantGaramond", 650, size)


def ease(x: float) -> float:
    """0 -> 1 con salida rápida y llegada muy suave."""
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def _balanced(words: list[str], font, max_w: float) -> list[list[str]]:
    """Reparte las palabras en el mínimo de líneas posible y, con ese número, lo más parejas que se pueda."""
    def wrap(limit: float) -> list[list[str]]:
        lines: list[list[str]] = [[]]
        for word in words:
            if lines[-1] and font.getlength(" ".join([*lines[-1], word])) > limit:
                lines.append([])
            lines[-1].append(word)
        return lines

    best = wrap(max_w)
    lo, hi = max(font.getlength(w) for w in words), max_w
    while hi - lo > 4:
        mid = (lo + hi) / 2
        lines = wrap(mid)
        if len(lines) <= len(best):
            best, hi = lines, mid
        else:
            lo = mid
    return best


def _piece(text: str, font, fill: tuple[int, int, int], track: float = 0, alpha: int = 255) -> Image.Image:
    """Texto con sombra difusa sobre transparente; la línea base queda en y = PAD + ascendente de la fuente."""
    asc, desc = font.getmetrics()
    width = font.getlength(text) + track * max(len(text) - 1, 0)
    mask = Image.new("L", (round(width) + 2 * PAD, asc + desc + 2 * PAD), 0)
    d = ImageDraw.Draw(mask)
    if track:
        x = float(PAD)
        for ch in text:
            d.text((x, PAD + asc), ch, font=font, fill=255, anchor="ls")
            x += font.getlength(ch) + track
    else:
        d.text((PAD, PAD + asc), text, font=font, fill=255, anchor="ls")
    wide = mask.filter(ImageFilter.GaussianBlur(20)).point(lambda v: min(int(v * 1.5), 190))
    tight = mask.filter(ImageFilter.GaussianBlur(3)).point(lambda v: int(v * 0.7))
    out = Image.new("RGBA", mask.size, (0, 0, 0, 0))
    out.putalpha(wide)
    shade = Image.new("RGBA", mask.size, (0, 0, 0, 0))
    shade.putalpha(tight)
    out.alpha_composite(shade)
    ink = Image.new("RGBA", mask.size, fill + (0,))
    ink.putalpha(mask)
    out.alpha_composite(ink)
    if alpha < 255:
        out.putalpha(out.getchannel("A").point(lambda v: v * alpha // 255))
    return out


def _rule(color: tuple[int, int, int], width: int = 260) -> Image.Image:
    """Filete que se afina hacia los extremos, con un rombo en el centro."""
    s, h = 4, 28
    im = Image.new("L", (width * s, h * s), 0)
    d = ImageDraw.Draw(im)
    cx, cy, gap = width * s // 2, h * s // 2, 15 * s
    d.polygon([(0, cy), (cx - gap, cy - 1.3 * s), (cx - gap, cy + 1.3 * s)], fill=255)
    d.polygon([(width * s, cy), (cx + gap, cy - 1.3 * s), (cx + gap, cy + 1.3 * s)], fill=255)
    r = 6 * s
    d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=255)
    out = Image.new("RGBA", (width, h), color + (0,))
    out.putalpha(im.resize((width, h), Image.LANCZOS))
    return out


@dataclass
class _Item:
    image: Image.Image
    x: int
    y: int
    start: float  # segundo en que empieza a aparecer
    time: float  # segundos que tarda
    kind: str = "word"  # word: emerge del desenfoque; fade: aparece; rule: se abre desde el centro


class TextBlock:
    """La frase compuesta y su animación. `height` es lo que ocupa el texto; el lienzo añade PAD por cada lado."""

    def __init__(self, frase: str, autor: str, fuente: str, theme: str, max_height: int, start: float = 0.5) -> None:
        pal = PALETTES[theme]
        words = frase.split()
        author = self._fitted(autor.upper(), lambda n: _font("Cinzel", 560, n), 36, 5) if autor else None
        source = self._fitted(fuente, lambda n: _font("EBGaramond-Italic", 500, n), 31, 0.5) if fuente else None
        foot = 60 + (round(author[1] * 1.5) if author else 0) + (round(source[1] * 1.45) if source else 0) + 50
        for size in range(112, 47, -2):
            font = _quote_font(size)
            lines = _balanced(words, font, MAX_WIDTH)
            lh = round(size * 1.08)
            wide = max(font.getlength(" ".join(line)) for line in lines) > MAX_WIDTH
            if not wide and len(lines) * lh + foot <= max_height and len(lines) <= 3 + len(frase) // 45:
                break
        self.size = size
        gap = min(WORD_GAP, (REVEAL - WORD_TIME) / max(len(words) - 1, 1))
        self.items: list[_Item] = []
        y, k = -(font.getmetrics()[0] - round(size * 0.74)), 0  # sin el hueco que la fuente deja sobre las mayúsculas
        for line in lines:
            x0 = (W - font.getlength(" ".join(line))) / 2
            for i, word in enumerate(line):
                x = x0 + (font.getlength(" ".join(line[:i]) + " ") if i else 0)
                self.items.append(_Item(_piece(word, font, pal["text"]), round(x) - PAD, y, start + k * gap, WORD_TIME))
                k += 1
            y += lh
        y += round(size * 0.05) + 24
        after = start + (k - 1) * gap + WORD_TIME * 0.6
        rule = _rule(pal["accent"])
        self.items.append(_Item(rule, (W - rule.width) // 2, y + PAD - rule.height // 2, after, 0.9, "rule"))
        y += 32
        if author:
            self._centered(*author, pal["text"], y, after + 0.2)
            y += round(author[1] * 1.5)
        if source:
            self._centered(*source, pal["muted"], y, after + 0.45)
            y += round(source[1] * 1.45)
        handle = self._fitted(HANDLE, lambda n: _font("CormorantGaramond", 600, n), 29, 3)
        self._centered(*handle, pal["text"], y + 12, after + 0.7, alpha=165)
        self.height = y + 48
        self.done = max(i.start + i.time for i in self.items)  # a partir de aquí ya no se mueve nada

    @staticmethod
    def _fitted(text: str, make_font, size: int, track: float) -> tuple:
        while size > 20 and make_font(size).getlength(text) + track * (len(text) - 1) > MAX_WIDTH + 40:
            size -= 1
        return text, size, make_font(size), track

    def _centered(self, text: str, size: int, font, track: float, fill, y: int, at: float, alpha: int = 255) -> None:
        piece = _piece(text, font, fill, track, alpha)
        self.items.append(_Item(piece, (W - piece.width) // 2, y, at, 0.9, "fade"))

    @property
    def canvas(self) -> tuple[int, int]:
        h = self.height + 2 * PAD
        return W, h + h % 2

    def frames(self, count: int, fps: float) -> Iterator[bytes]:
        """Los fotogramas RGBA (alfa directo) de la animación."""
        base = Image.new("RGBA", self.canvas, (0, 0, 0, 0))  # lo que ya está quieto
        moving = list(self.items)
        still: bytes | None = None
        blurred: dict[tuple[int, int], Image.Image] = {}
        for n in range(count):
            if still is None:
                t = n / fps
                for it in [i for i in moving if t >= i.start + i.time]:
                    base.alpha_composite(it.image, (it.x, it.y))
                    moving.remove(it)
                frame = base.copy()
                for it in moving:
                    p = (t - it.start) / it.time
                    if p > 0:
                        self._draw(frame, it, p, blurred)
                data = frame.tobytes()
                if not moving:
                    still = data
            yield still if still is not None else data

    @staticmethod
    def _draw(frame: Image.Image, it: _Item, p: float, blurred: dict) -> None:
        e = ease(p)
        im, dy = it.image, 0
        if it.kind == "word":
            step = round((1 - e) * 12)  # 12 niveles de desenfoque, de 14 px a 0
            if step:
                key = (id(it), step)
                if key not in blurred:  # RGBa = alfa premultiplicado: así el desenfoque no ensucia los bordes
                    blurred[key] = im.convert("RGBa").filter(ImageFilter.GaussianBlur(step * 14 / 12)).convert("RGBA")
                im = blurred[key]
            dy = round((1 - e) * 16)
        if it.kind == "rule":
            half = max(round(im.width / 2 * e), 1)
            box = (im.width // 2 - half, 0, im.width // 2 + half, im.height)
            frame.alpha_composite(im.crop(box), (it.x + box[0], it.y))
            return
        a = min(1.0, p * 1.6) if it.kind == "word" else e
        if a < 1:
            im = im.copy()
            im.putalpha(im.getchannel("A").point(lambda v: int(v * a)))
        frame.alpha_composite(im, (max(it.x, 0), it.y + dy))
