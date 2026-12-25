"""Qué toca en cada borrador: frase, personaje y escena de los próximos envíos.

El orden depende de cuántos borradores se han mandado ya, no de la fecha: así, si un día falla el envío, la frase
(y la toma que se generó para ella) sigue siendo la siguiente."""
from __future__ import annotations

import random
from dataclasses import dataclass

from . import state as st
from .quotes import Quote, pick_quote
from .scenes import PERSONAJES, parse


@dataclass(frozen=True)
class Item:
    quote: Quote
    personaje: str
    seed: int


def pick_personaje(tema: str, seed: int) -> str:
    """Quién sale en el video, al azar (fijo por semilla): el mago es más probable con frases espirituales, el
    caballero con el resto, y juntos aparecen 1 de cada 5 veces."""
    weights = (0.3, 0.5, 0.2) if tema == "espiritual" else (0.5, 0.3, 0.2)
    return random.Random(seed * 7 + 1).choices(PERSONAJES, weights)[0]


def upcoming(quotes: list[Quote], state: dict, count: int = 1) -> list[Item]:
    """Los próximos `count` borradores, en orden y sin los que ya se adelantaron."""
    used = [p["id"] for p in st.entries(state)]
    early = {p["id"] for p in st.early(state)}
    items = []
    while len(items) < count:
        seed = len(used)
        quote = pick_quote(quotes, used, seed)
        used.append(quote.id)
        if quote.id not in early:
            items.append(Item(quote, pick_personaje(quote.tema, seed), seed))
    return items


def resend(quotes: list[Quote], state: dict, toma: str) -> Item:
    """El último borrador que salió con esa toma, para volver a mandarlo."""
    sent = next((p for p in reversed([*st.entries(state), *st.early(state)]) if p.get("toma") == toma), None)
    quote = next((q for q in quotes if sent and q.id == sent["id"]), None)
    take = parse(toma)
    if not quote or not take:
        raise RuntimeError(f"No consta ningún borrador enviado con la toma «{toma}».")
    return Item(quote, take.personaje, 0)


def used_takes(state: dict) -> list[str]:
    """Tomas ya enviadas, de la más antigua a la más reciente."""
    return [p["toma"] for p in [*st.entries(state), *st.early(state)] if p.get("toma")]
