"""Genera las tomas de los videos: planos únicos y continuos de 10 s del caballero y/o el mago con sus gatos.

Dos pasos, gratis, en Spaces públicos de Hugging Face (ZeroGPU):
    1. FLUX.3 klein  -> fotograma inicial de 1088x1920 a partir del texto de la escena (src/scenes.py)
    2. LTX-2.5       -> lo anima entero de una vez, a 24 fps: sin cortes, sin trozos unidos y sin interpolar

Cada toma nueva se revisa sola (duración, cortes, imagen congelada, cámara que se acerca, personajes que tapan la frase)
y se deja en output/nuevas/ con su fotograma; el workflow `clips.yml` las sube a la biblioteca (publicación `tomas`).

Sin nombres, genera justo lo que falta para los próximos borradores (ver src/plan.py); si ya está todo, no gasta nada.
Hugging Face regala unos 3 usos y 180 s de GPU al día sin cuenta: da para una toma de 832x1472. La cuota va por dirección
de internet y la de los servidores de GitHub se comparte: a veces ya está gastada y toca esperar a la siguiente ejecución.
Con una cuenta gratuita (secreto HF_TOKEN) son 300 s propios: dos tomas al día como esa mientras se crea la reserva
(RESERVE) y, a partir de ahí, una de mayor resolución.

Uso:
    pip install gradio_client
    python tools/make_clips.py                          # la siguiente toma que falte
    python tools/make_clips.py --upload                 # y la sube a la biblioteca (lo que hace clips.yml)
    python tools/make_clips.py --plan                   # solo muestra qué falta
    python tools/make_clips.py --stills mago-fogata-1   # solo el fotograma, para revisarlo
    python tools/make_clips.py mago-fogata-1            # esa toma (si ya hay fotograma, parte de él)
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from src import plan, state as st  # noqa: E402
from src.library import NEW_DIR as OUT_DIR, RELEASE, Library  # noqa: E402
from src.media import check_take, ffmpeg_exe, probe, subject_tops  # noqa: E402
from src.quotes import load_quotes  # noqa: E402
from src.scenes import motion_prompt, parse, seed, still_prompt  # noqa: E402

BAD = "descartada-"  # prefijo de las tomas que no pasan el control: se guardan para poder revisarlas
TOKEN = os.environ.get("HF_TOKEN", "").strip() or None
QUOTA = 300 if TOKEN else 180  # segundos de GPU al día: con cuenta gratuita / sin cuenta
AHEAD = 7  # borradores que se preparan por adelantado
RESERVE = 3  # con cuenta: tomas de reserva que hay que tener antes de pedirlas más grandes (gastan el doble)
PER_DAY = 2  # tomas al día como mucho (cuentan las descartadas): lo justo para crear reserva sin abusar de lo gratuito
FPS, SECONDS, MIN_SECONDS = 24, 10.0, 8.0
MIN_TOP = 0.24  # si los personajes del fotograma empiezan más arriba, se intenta otro: la frase necesita sitio

# Fotogramas: Space, función y parámetros propios (todos con licencia que permite este uso)
STILL_SIZE = (1088, 1920)
STILL_SPACES = [
    ("black-forest-labs/flux-3-image-klein", "/generate",
     {"mode_choice": "Distilled (16 steps)", "num_inference_steps": 16}),
    ("black-forest-labs/FLUX.2-klein-4B", "/infer",  # este llega como mucho a 1024 px por lado
     {"mode_choice": "Distilled (4 steps)", "num_inference_steps": 4, "width": 576, "height": 1024}),
    ("mrfakename/Z-Image-Turbo", "/generate_image", {"num_inference_steps": 9}),
]
NO_BRANDS = "black-forest-labs/"  # no admiten marcas registradas: las tomas con la lata de Monster ni se les piden

# LTX-2.5: Space, función y segundos que reserva según los píxeles totales (ancho x alto x fotogramas); cuentan doble
VIDEO_SPACES = [
    ("Karaikalv/ltx-2-5-demo", "/generate_video", lambda px: int(max(30, 18 + px / 6e6))),
    ("munavirkk/ltx-2-5-video-studio", "/generate_i2v", lambda px: int(max(30, 16 + px / 5e6))),
    ("AlexCdDg/ltx-2-5-opti", "/generate_video", lambda px: int(max(16, 12 + px / 4e6))),
    ("ukrulesok/LTX-2.5-Distilled", "/generate_video", lambda px: int(max(16, 12 + px / 4e6))),
]
VIDEO_SIZES = [(1088, 1920), (960, 1728), (896, 1600), (832, 1472), (768, 1344), (704, 1280), (640, 1152)]  # x64
USUAL = (832, 1472)  # la habitual; las mayores solo caben en la cuota de una cuenta


def real_seconds(px: float) -> float:
    """Lo que tarda de verdad una toma (medido: 53 s con 249 M de píxeles y 66 s con 295 M; más allá, un 10 % de margen).
    Si el Space reserva menos, la corta a medias y se pierde la cuota del día."""
    return 66 * (px / 295e6) ** 1.28 * (1.1 if px > 296e6 else 1)


class QuotaError(RuntimeError):
    """No queda cuota gratuita de GPU para lo que se ha pedido. `left`: segundos que quedan, según Hugging Face."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        m = re.search(r"(-?\d+)s left", message)
        self.left = max(0, int(m[1])) if m else 0


def _call(space: str, api: str, values: dict, timeout: float) -> Path:
    """Llama a un Space pasando solo los parámetros que conoce (cada copia les pone un nombre algo distinto)."""
    from gradio_client import Client
    client = Client(space, token=TOKEN, verbose=False)
    info = client.view_api(return_format="dict", print_info=False)["named_endpoints"][api]
    names = [p["parameter_name"] for p in info["parameters"]]
    try:
        result = client.submit(api_name=api, **{n: values[n] for n in names if n in values}).result(timeout=timeout)
    except Exception as e:
        if re.search(r"quota|runs limit", str(e), re.I):
            raise QuotaError(str(e).splitlines()[0][:160]) from None
        raise
    out = result[0] if isinstance(result, (list, tuple)) else result
    if isinstance(out, dict):
        out = out.get("video") or out.get("path")
    return Path(out)


def _seed(name: str) -> int:
    """Cambia cada hora: si una toma sale mal, el siguiente intento es distinto."""
    return seed(f"{name}-{datetime.now(timezone.utc):%Y%m%d%H}")


def _fail(what: str, error: Exception) -> None:
    print(f"  {what}: {type(error).__name__} {(str(error).splitlines() or [''])[0][:200]}", flush=True)


def make_still(name: str) -> Path:
    """Fotograma inicial. Si los personajes salen demasiado altos, prueba una vez más y se queda con el mejor."""
    from PIL import Image
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out, best, quota = OUT_DIR / f"{name}.jpg", -1.0, None
    w, h = STILL_SIZE
    for attempt in range(2):
        values = {"prompt": still_prompt(name), "input_images": [], "seed": _seed(name) + attempt, "width": w,
                  "height": h, "randomize_seed": False, "guidance_scale": 1.0, "prompt_upsampling": False}
        for space, api, own in STILL_SPACES:
            if parse(name).monster and space.startswith(NO_BRANDS):
                continue
            try:
                image = Image.open(_call(space, api, values | own, 300)).convert("RGB")
            except QuotaError as e:
                quota = e
                _fail(f"fotograma {name}: {space}", e)
                continue
            except Exception as e:  # Space dormido, saturado o roto: pasa al siguiente
                _fail(f"fotograma {name}: {space}", e)
                continue
            draft = OUT_DIR / f"_{name}.jpg"
            image.save(draft, quality=95, subsampling=0)
            top = min(subject_tops(draft))
            print(f"  fotograma {name}: {space} {image.width}x{image.height}, personajes desde el {top:.0%}", flush=True)
            if top > best:
                best = top
                draft.replace(out)
            draft.unlink(missing_ok=True)
            break
        if best >= MIN_TOP or (best >= 0 and quota):
            break
    if best < 0:
        raise quota or RuntimeError(f"ningún proveedor pudo generar el fotograma de {name}")
    return out


def video_options(left: float, big: bool = False) -> list[tuple[str, str, int, int, int]]:
    """(Space, función, ancho, alto, fotogramas) que caben en `left` segundos, de mejor a peor, con lo mejor de cada Space.
    Normal: la resolución habitual o, si no cabe, algo más corta o más pequeña. `big` (ya hay reserva, no hay prisa): de
    la habitual para arriba y con los 10 s enteros; si no cabe, se deja para otro día."""
    full = int(SECONDS * FPS) // 8 * 8 + 1  # LTX trabaja con 8k+1 fotogramas
    if big:
        shapes = [(w, h, full) for w, h in VIDEO_SIZES if (w, h) >= USUAL]
    else:
        shapes = [(w, h, n) for w, h in VIDEO_SIZES if (w, h) <= USUAL
                  for n in range(full, int(MIN_SECONDS * FPS), -8)]
    options = []
    for space, api, reserve in VIDEO_SPACES:
        fits = (s for s in shapes if real_seconds(s[0] * s[1] * s[2]) <= reserve(s[0] * s[1] * s[2]) <= left / 2)
        shape = next(fits, None)
        if shape:
            options.append((space, api, *shape))
    return sorted(options, key=lambda o: (-o[2] * o[3], -o[4]))


def make_take(name: str, still: Path, left: float, big: bool = False) -> Path:
    from gradio_client import handle_file
    tried, down = set(), set()
    while True:
        option = next((o for o in video_options(left, big) if o not in tried and o[0] not in down), None)
        if option is None:
            raise QuotaError(f"no hay forma de generar {name}: quedan unos {left:.0f}s left")
        tried.add(option)
        space, api, w, h, frames = option
        secs, what, t = (frames - 1) / FPS, f"toma {name}: {space} {w}x{h}, {(frames - 1) / FPS:.1f} s", time.time()
        try:
            raw = _call(space, api, {
                "prompt": motion_prompt(name), "image_path": handle_file(str(still)), "width": w, "height": h,
                "duration_seconds": secs, "duration_s": secs, "auto_length": False, "auto_len": False,
                "seed": _seed(name), "randomize_seed": False, "decoder": "conv", "do_enhance": False}, 480)
        except QuotaError as e:  # rechazar no gasta nada; con lo que diga que queda, se elige un tamaño menor
            left = min(left - 1, e.left)
            _fail(what, e)
            continue
        except Exception as e:
            down.add(space)
            _fail(what, e)
            continue
        problem = check_take(raw, MIN_SECONDS, still_camera=parse(name).escena != "camino")
        print(f"  {what} (en {time.time() - t:.0f} s): {problem or 'correcta'}", flush=True)
        left -= 2 * (time.time() - t)
        out = OUT_DIR / f"{BAD if problem else ''}{name}.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(raw), "-an", "-c:v", "copy",
                        "-movflags", "+faststart", str(out)], check=True)
        if not problem:
            return out


def missing(lib: Library, ahead: int = AHEAD) -> list[str]:
    """Tomas que faltan para los próximos borradores, por orden de urgencia. Si ya hay un fotograma sin animar de esa
    combinación (personaje, escena, con o sin lata de Monster), se aprovecha."""
    state = st.load_state(ROOT / "published.json")
    used = set(plan.used_takes(state))
    takes, stills = lib.takes(), lib.stills()
    free = sorted(takes - used)
    half = sorted(stills - takes - used, key=lambda n: -parse(n).n)  # antes los últimos: llevan los textos actuales
    known = takes | stills | used
    out = []
    for item in plan.upcoming(load_quotes(ROOT / "frases.csv"), state, ahead):
        combo = (item.personaje, item.quote.escena, item.monster)
        ready = next((n for n in free if parse(n)[:3] == combo), None)
        if ready:
            free.remove(ready)
            continue
        name = next((n for n in half if parse(n)[:3] == combo), None)
        if name:
            half.remove(name)
        else:
            n = 1 + max((parse(k).n for k in known if parse(k)[:3] == combo), default=0)
            name = f"{item.personaje}-{item.quote.escena}{'-monster' if item.monster else ''}-{n}"
            known.add(name)
        out.append(name)
    return out


def upload() -> None:
    """Sube lo generado a la biblioteca: la publicación `tomas` de GitHub."""
    files = [str(f) for f in OUT_DIR.glob("*") if not f.name.startswith("_")]
    if not files:
        return
    if subprocess.run(["gh", "release", "view", RELEASE], capture_output=True).returncode:
        subprocess.run(["gh", "release", "create", RELEASE, "--latest=false", "--title", "Biblioteca de tomas", "--notes",
                        "Tomas generadas para los videos: las usa el bot. Un .jpg sin .mp4 es un fotograma aún sin animar; "
                        f"«{BAD}…» son las que no pasaron el control de calidad."], check=True)
    subprocess.run(["gh", "release", "upload", RELEASE, *files, "--clobber"], check=True)
    print("En la biblioteca: " + ", ".join(Path(f).name for f in files))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*", help="tomas concretas (mago-fogata-1); por defecto, la siguiente que falte")
    ap.add_argument("--stills", action="store_true", help="solo los fotogramas iniciales")
    ap.add_argument("--plan", action="store_true", help="solo muestra qué tomas faltan para los próximos borradores")
    ap.add_argument("--ahead", type=int, default=AHEAD, help="borradores que se preparan por adelantado")
    ap.add_argument("--upload", action="store_true", help="sube lo generado a la biblioteca de GitHub")
    ap.add_argument("--big", action="store_true", help="a la mayor resolución que quepa (necesita HF_TOKEN)")
    args = ap.parse_args()

    bad = [n for n in args.names if not parse(n)]
    if bad:
        print(f"Nombres no válidos: {', '.join(bad)} (ejemplo: caballero-combate-1)")
        return 1
    lib = Library()
    takes, stills = lib.takes(), lib.stills()
    print(f"Biblioteca: {len(takes)} tomas y {len(stills - takes)} fotogramas sin animar.")
    todo = args.names or missing(lib, args.ahead)
    if not todo:
        print(f"Los próximos {args.ahead} borradores ya tienen su toma: nada que generar.")
        return 0
    print("Faltan: " + ", ".join(n + (" (con fotograma)" if n in stills else "") for n in todo), flush=True)
    if args.plan:
        return 0
    if not args.names and lib.made_since(22) >= PER_DAY:
        print(f"Hoy ya se generaron {PER_DAY} tomas: sigo mañana.")
        return 0
    big = bool(TOKEN) and (args.big or (not args.names and args.ahead - len(todo) >= RESERVE))
    try:
        for name in todo if args.names else todo[:1]:  # una por ejecución
            left = QUOTA
            if name in stills and not args.stills:
                still = lib.fetch(f"{name}.jpg")
            else:
                still = make_still(name)
                left -= 15
            if not args.stills:
                out = make_take(name, still, left, big)
                print(f"  -> {out.relative_to(ROOT)}: {probe(out)}", flush=True)
    except QuotaError as e:
        print(f"Cuota gratuita agotada por ahora ({e}). Sigue en la próxima ejecución.")
    if args.upload:
        upload()
    return 0


if __name__ == "__main__":
    sys.exit(main())
