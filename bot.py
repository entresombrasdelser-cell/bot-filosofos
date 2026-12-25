"""Bot de frases de filósofos para Instagram: cada día a las 22:00 prepara un Reel (una toma de cine del caballero y/o
el mago + la frase) y lo manda como borrador a Telegram, para subirlo a mano y elegir la música en Instagram.

Uso:
    python bot.py --dry-run                    # genera output/*.mp4 sin enviar ni registrar nada
    python bot.py --dry-run --escena combate --personaje mago   # una frase y una toma de ese tipo
    python bot.py --dry-run --toma mago-fogata-1                # con esa toma (o la ruta de un .mp4)
    python bot.py --dry-run --format image     # solo la imagen 1080x1350
    python bot.py                              # borrador a Telegram, si toca (espera a las 22:00 si falta poco)
    python bot.py --force                      # borrador a Telegram ahora mismo (cuenta como el de hoy)
    python bot.py --adelantar 3                # manda ya el tercero de los próximos, además del de hoy
    python bot.py --repetir mago-fogata-1      # vuelve a mandar el que salió con esa toma (no cuenta como uno más)
    python bot.py --publish                    # publica directamente en Instagram, con música propia
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
import unicodedata
from datetime import date
from pathlib import Path

from src import plan, publish, schedule, state as st, telegram
from src.library import Library, choose
from src.quotes import load_quotes, pick_quote
from src.render import STYLES, render_image
from src.scenes import ESCENAS, PERSONAJES
from src.video import render_video

ROOT = Path(__file__).resolve().parent
CSV_PATH = ROOT / "frases.csv"
STATE_PATH = ROOT / "published.json"
MAX_WAIT = 80 * 60  # lo que el bot espera por sí mismo; para esperas más largas está el temporizador del workflow


def _hashtag(name: str) -> str:
    """"Fiódor Dostoyevski" -> "#dostoyevski"."""
    last = unicodedata.normalize("NFKD", name.split()[-1]) if name else ""
    return "#" + re.sub(r"[^a-z0-9]", "", last.encode("ascii", "ignore").decode().lower())


def build_caption(q) -> str:
    tags = ["#filosofía", "#frases", "#reflexión", "#reels"]
    if len(_hashtag(q.autor)) > 1:
        tags.insert(0, _hashtag(q.autor))
    parts = [f"“{q.frase}”", f"— {q.autor}" + (f", {q.fuente}" if q.fuente else ""), " ".join(tags)]
    return "\n\n".join(parts)


def pick_item(args, quotes, state) -> plan.Item:
    """Lo siguiente del plan o, en las pruebas, una frase que cumpla los filtros."""
    if args.repetir:
        return plan.resend(quotes, state, args.repetir)
    if not (args.theme or args.escena or args.date):
        item = plan.upcoming(quotes, state, args.adelantar or 1)[-1]
    else:
        pool = [q for q in quotes if (not args.theme or q.tema == args.theme)
                and (not args.escena or q.escena == args.escena)]
        used = [p["id"] for p in st.entries(state)]
        seed = date.fromisoformat(args.date).toordinal() if args.date else len(used)
        quote = pick_quote(pool, used, seed)
        item = plan.Item(quote, plan.pick_personaje(quote.tema, seed), seed)
    return plan.Item(item.quote, args.personaje, item.seed, item.monster) if args.personaje else item


def pick_take(args, item: plan.Item, state) -> Path:
    if args.toma and args.toma.endswith(".mp4"):
        return Path(args.toma)
    lib = Library()
    name = args.toma or args.repetir or choose(lib.takes(), plan.used_takes(state), item.personaje, item.quote.escena, item.monster)
    if not name:
        raise RuntimeError("La biblioteca no tiene ninguna toma: genera una con tools/make_clips.py.")
    return lib.fetch(f"{name}.mp4")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="solo genera el archivo en output/")
    ap.add_argument("--force", action="store_true", help="manda el borrador ahora, aunque no sea la hora o ya se mandó")
    ap.add_argument("--adelantar", type=int, metavar="N", help="manda ahora el borrador nº N de los próximos (1 = el "
                    "siguiente), como extra: el de las 22:00 sale igual y este ya no se repite")
    ap.add_argument("--repetir", metavar="TOMA", help="vuelve a mandar ahora el borrador que salió con esa toma, montado "
                    "de nuevo (p. ej. tras retocarla); no cuenta como uno más")
    ap.add_argument("--publish", action="store_true",
                    help="publica directamente en Instagram (con música propia) en vez de mandar el borrador")
    ap.add_argument("--preflight", action="store_true",
                    help="renderiza, aloja y deja que Instagram procese el video, pero NO publica")
    ap.add_argument("--format", choices=["video", "image"], default="video")
    ap.add_argument("--theme", choices=["reflexion", "espiritual"], help="fuerza el tema de la frase")
    ap.add_argument("--escena", choices=ESCENAS, help="fuerza una frase de esa escena")
    ap.add_argument("--personaje", choices=PERSONAJES, help="fuerza quién aparece en el video")
    ap.add_argument("--toma", help="fuerza la toma de fondo: su nombre en la biblioteca o la ruta de un .mp4")
    ap.add_argument("--style", type=int, help="fuerza el estilo de imagen (0-%d)" % (len(STYLES) - 1))
    ap.add_argument("--date", help="fecha AAAA-MM-DD que decide la frase, para pruebas (por defecto, la siguiente)")
    args = ap.parse_args()

    to_instagram = args.publish or args.preflight
    if args.adelantar is not None and (args.adelantar < 1 or to_instagram or args.theme or args.escena or args.date):
        ap.error("--adelantar va de 1 en adelante, solo para Telegram y sin elegir otra frase")
    if args.repetir and (args.adelantar or to_instagram or args.theme or args.escena or args.date):
        ap.error("--repetir va solo, y únicamente para Telegram")
    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not args.dry_run and not to_instagram:
        if not tg_token or not chat_id:
            print("Faltan los secretos TELEGRAM_BOT_TOKEN y/o TELEGRAM_CHAT_ID.", file=sys.stderr)
            return 1
        if args.format != "video":
            print("El borrador de Telegram solo admite video.", file=sys.stderr)
            return 1

    quotes = load_quotes(CSV_PATH)
    state = st.load_state(STATE_PATH)
    day, send_at = schedule.local_now().date(), 0.0
    if not (args.dry_run or args.force or args.preflight or args.adelantar or args.repetir):
        turn = schedule.next_turn(schedule.local_now(), st.last_published_date(state))
        if turn.wait > MAX_WAIT:
            print(f"Nada que mandar ahora: el próximo borrador es el del {turn.day:%d/%m} a las 22:00.")
            return 0
        day, send_at = turn.day, time.time() + turn.wait

    item = pick_item(args, quotes, state)
    quote = item.quote
    folder = "media" if to_instagram and not args.dry_run else "output"
    ext = "mp4" if args.format == "video" else "jpg"
    out = Path(folder) / f"{day.isoformat()}.{ext}"
    toma = ""
    if args.format == "video":
        take = pick_take(args, item, state)
        toma = take.stem
        print(f"Montando el video: {quote.autor} ({quote.escena}, {quote.tema}) con la toma {toma}…", flush=True)
        # el borrador va sin música: se elige al subirlo en Instagram
        duration = render_video(quote.frase, quote.autor, quote.fuente, quote.tema, take, ROOT / out,
                                seed=item.seed, music=to_instagram)
        print(f"Video listo: {out} ({duration:.1f} s, {(ROOT / out).stat().st_size / 1e6:.0f} MB)", flush=True)
    else:
        style_idx = args.style if args.style is not None else item.seed % len(STYLES)
        render_image(quote.frase, quote.autor, quote.fuente, style_idx, item.seed, ROOT / out)
        print(f"Imagen generada: {out} (estilo {style_idx}) — {quote.autor}")

    if args.dry_run:
        print("Modo prueba: no se envía, publica ni registra nada.")
        return 0

    if send_at > time.time():
        print(f"Espero {(send_at - time.time()) / 60:.0f} min para mandarlo a las 22:00.", flush=True)
        time.sleep(send_at - time.time())

    if not to_instagram:
        which = ("Versión corregida" if args.repetir else "Borrador extra" if args.adelantar
                 else f"Borrador del {day:%d/%m}")
        title = (f"{which} — {quote.autor}\n"
                 "Al subirlo: añade la música, activa «Etiqueta de IA» y pega la descripción:")
        night = schedule.local_now().hour < 8  # de madrugada, sin sonido
        number = telegram.send_draft(tg_token, chat_id, ROOT / out, title, build_caption(quote), round(duration),
                                     silent=night)
        if not args.repetir:
            st.record(STATE_PATH, state, quote.id, quote.autor, day, "borrador", toma, item.seed,
                      ahead=bool(args.adelantar))
        print(f"Borrador enviado a Telegram (mensaje {number}).")
        return 0

    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    if not token:
        print("Falta el secreto IG_ACCESS_TOKEN.", file=sys.stderr)
        return 1

    info = publish.account_info(token)
    print(f"Cuenta de Instagram: @{info.get('username')} (tipo {info.get('account_type', '?')})")
    user_id = publish.resolve_user_id(token)
    url = publish.host_file(out)
    meta = publish.wait_until_public(url)
    print(f"Archivo público: {meta['bytes'] / 1e6:.1f} MB, Content-Type: {meta['content_type']}")

    if args.preflight:  # todo menos publicar: Instagram procesa el video como borrador
        container = publish.create_container(token, user_id, publish.reel_fields(url, build_caption(quote)))
        print(f"Contenedor creado ({container}); esperando a que Instagram procese el video…")
        publish.wait_container(token, container, tries=90)
        print("PREFLIGHT OK: Instagram aceptó y procesó el video. No se ha publicado nada.")
        return 0

    publish.refresh_token(token)
    if args.format == "video":
        media_id = publish.publish_reel(token, user_id, url, build_caption(quote))
    else:
        media_id = publish.publish_image(token, user_id, url, build_caption(quote))
    st.record(STATE_PATH, state, quote.id, quote.autor, day, media_id, toma, item.seed)
    print(f"Publicado en Instagram (media {media_id}).")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (publish.PublishError, telegram.TelegramError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
