"""Qué se ve en los videos: personajes, escenas y lugares, con los textos que los generan.

Una "toma" es un plano único y continuo de ~10 s, llamado <personaje>-<escena>-<n>: `caballero-fogata-1`,
`caballero-fogata-2`… (cada número cambia de lugar y de semilla; se puede seguir contando sin límite). Las que llevan
una lata de Monster se llaman <personaje>-<escena>-monster-<n> (ver MONSTER).

Cada toma sale de dos textos en inglés (los modelos lo entienden mejor):
    still_prompt(nombre)   el fotograma inicial: quién, dónde, luz y encuadre
    motion_prompt(nombre)  qué se mueve durante la toma y qué hace la cámara

Reglas que cumplen todas las escenas (si añades una, respétalas):
  - Los personajes van en la mitad inferior y la mitad superior queda oscura y despejada: ahí va la frase.
  - No se acercan a cámara: si crecen, tapan el texto.
  - El gato es el aliado del héroe: siempre a su lado, y el enemigo siempre delante de los dos y lejos.
  - Cámara fija (si se le pide "un acercamiento lento", LTX hace un zoom enorme) y un solo gesto, lento y con peso, que
    vuelve a su pose inicial. La vida la dan la capa, el humo, las brasas y el fuego.
  - El gato sentado "remains sitting": con "sits upright" se pone de pie sobre las patas traseras.
"""
from __future__ import annotations

import re
import zlib
from typing import NamedTuple

PERSONAJES = ("caballero", "mago", "ambos")
ESCENAS = ("combate", "demonios", "asedio", "fogata", "heridos", "camino", "vigilia")
# escenas parecidas, por si no queda ninguna toma sin usar de la escena de la frase
AFINES = {
    "combate": ("asedio", "demonios", "heridos"),
    "demonios": ("combate", "asedio", "vigilia"),
    "asedio": ("combate", "demonios", "camino"),
    "fogata": ("vigilia", "camino", "heridos"),
    "heridos": ("fogata", "camino", "vigilia"),
    "camino": ("vigilia", "fogata", "asedio"),
    "vigilia": ("camino", "fogata", "heridos"),
}

# ------------------------------------------------------------------ personajes

ARMOR = ("jet-black full plate armor, every plate matte black steel the colour of charcoal and obsidian, scratched "
         "and battle-worn, edged only by thin rim light")
K = f"a tall knight in {ARMOR}, with a closed black helmet and a long tattered black cape"
K_FACE = (f"a weary knight in {ARMOR}, with a long tattered black cape, his black helmet resting on the ground beside "
          "him, long dark hair and a scarred bearded face half in shadow")
KC = ("his battle companion, a real black cat with natural feline anatomy, glossy black fur, its face and bright amber "
      "eyes clearly visible, "
      "wearing a finely made miniature suit of the same jet-black plate armor on its back and chest and a small black "
      "steel helmet that leaves its face and both ears free")
W = ("an old wizard in a long black hooded robe of heavy worn wool, with a long grey beard and a weathered face half "
     "hidden by the hood, holding a tall gnarled wooden staff crowned with a crystal that glows with cold blue light")
WC = "his companion, a sleek real black cat with natural feline anatomy, glossy black fur and glowing golden eyes"
CATS = ("exactly two real black cats with natural feline anatomy: one wearing a miniature suit of jet-black plate armor "
        "with a small open-faced helmet, the other without armor, sleek, with glowing golden eyes")
CAN_BLACK = "a tall black can of Monster Energy Zero Sugar with the bright green clawed M logo"

# ------------------------------------------------------------------ estilo y cámara

LOOK = ("Photorealistic vertical film still from a dark medieval fantasy epic, shot on ARRI Alexa 65 with a 50mm "
        "anamorphic lens, shallow depth of field, volumetric fog, deep rich blacks, fine natural texture, subtle film "
        "grain, muted desaturated palette, cold moonlight against warm firelight.")
FRAMING = ("Vertical 9:16 extreme wide shot with immense negative space above. The characters are seen from a distance, "
           "low and fairly small in the picture: their full bodies, from head to feet, fit inside the lower half of the "
           "frame, sharp and richly detailed, and the top of the tallest head, weapon or staff stays just below the "
           "middle of the picture. The entire upper half of the picture is only {sky}: dark, soft and empty.")
SHOT = ("One single continuous shot with no cuts. {camera} The characters keep the same size and the same place in the lower "
        "half of the frame, and the dark upper half stays empty. Subtle, realistic, weighty motion, stable anatomy, "
        "natural feline movement with the cat always on its four paws, rich film contrast.")
STILL_CAM = "Static locked-off shot: the camera is fixed on a tripod and the framing never changes."
FOLLOW_CAM = "The camera glides behind them at exactly their pace, so they always stay the same size in the frame."

NIGHT = "open night sky with slow dark clouds"

# escena -> personaje -> (fotograma, movimiento); "lugares": (dónde, qué más se mueve ahí)
SCENES = {
    "combate": {
        "sky": "black smoke and night sky",
        "camera": STILL_CAM,
        "caballero": (
            f"Seen from behind at a low angle, {K} stands his ground gripping a longsword, facing a dark line of enemy "
            f"soldiers with torches and spears that emerges from the smoke far ahead. Right beside his left leg, also "
            f"facing the enemy and ready to fight, stands {KC}.",
            "The black-armored knight holds his ground, breathing heavily; he slowly raises his longsword into guard, "
            "holds it, and lowers it again, his black cape whipping in the wind. The armored black cat stays right beside "
            "his leg, low and tense, ears forward, tail lashing. Far ahead the enemy soldiers move in the smoke, their "
            "torches flickering."),
        "mago": (
            f"Seen from behind at a low angle, {W}, stands with the staff raised, its crystal blazing with blue-white "
            f"light, facing a dark line of enemy soldiers with torches and spears far ahead in the smoke. Right beside "
            f"him, back arched and facing the enemy, stands {WC}.",
            "The crystal of the staff flares and thin blue lightning crawls away from the old wizard along the ground "
            "toward the distant enemy line, then fades. Pulses of cold light wash over his black robe as it whips in the "
            "wind. His black cat stays at his side, fur bristling, tail lashing. Far ahead the torches flicker in the "
            "smoke."),
        "ambos": (
            f"Seen from behind at a low angle, two allies stand side by side: on the left {K}, gripping a longsword, and "
            f"on the right {W}. At their feet, {CATS}. All of them face a dark line of enemy soldiers with torches and "
            "spears far ahead in the smoke.",
            "The knight and the wizard hold their ground side by side, breathing heavily, the knight tightening his grip on "
            "the longsword, the blue light of the staff pulsing over both of them, cape and robe whipping in the wind. The "
            "two black cats hold their place at their feet, tails lashing. Far ahead the enemy soldiers move in the smoke, "
            "torches flickering."),
        "lugares": [
            ("on a muddy battlefield with scattered small fires, broken spears and torn banners",
             "smoke rolls over the mud, small fires flicker, embers drift past the camera"),
            ("at the end of an old stone bridge in heavy rain, wet stones shining",
             "heavy rain falls and splashes on the stones, mist rolls under the bridge, torches flicker in the wind"),
            ("in the main street of a burning medieval village at night",
             "the houses burn on both sides, sparks and ash fall slowly like snow, smoke drifts across the street"),
        ],
    },
    "demonios": {
        "sky": "black smoke and darkness",
        "camera": STILL_CAM,
        "caballero": (
            f"Seen from behind at a low angle, {K} stands with his longsword drawn, facing a colossal horned demon made "
            "of black smoke and embers that rises far away beyond the ruins, its eyes and chest glowing like molten "
            f"iron, its horns no higher than the middle of the picture. Right beside his left leg, facing the demon "
            f"without fear, stands {KC}.",
            "The colossal demon breathes slowly in the distance, the fire glowing brighter and dimmer inside its chest "
            "and eyes, black smoke pouring from its shoulders. The knight stands firm, breathing heavily, tightening his "
            "grip on the longsword, his cape blown back by the heat. The armored black cat stands firm beside his leg, "
            "back arched, tail raised."),
        "mago": (
            f"Seen from behind at a low angle, {W}, holds the staff upright with both hands inside a translucent dome of "
            "blue light, facing a colossal horned demon of black smoke and fire that rises far away, its eyes and chest "
            "glowing like molten iron, its horns no higher than the middle of the picture. Inside the dome, right beside "
            f"him, stands {WC}.",
            "The dome of blue light ripples and pulses as slow waves of fire and smoke break against it. The old wizard "
            "holds the staff firm with both hands, his black robe blown back. In the distance the colossal demon "
            "breathes, its chest glowing brighter and dimmer. The black cat stands firm beside him, tail lashing."),
        "ambos": (
            f"Seen from behind at a low angle, two allies stand side by side: on the left {K}, with his longsword drawn, "
            f"and on the right {W}. At their feet, {CATS}. All of them face a colossal horned demon of black smoke and "
            "fire that rises far away, its eyes and chest glowing like molten iron, its horns no higher than the middle "
            "of the picture.",
            "In the distance the colossal demon breathes slowly, its chest glowing brighter and dimmer, black smoke "
            "pouring from its shoulders. The knight and the wizard stand firm side by side, the blue light of the staff "
            "pulsing over both of them, cape and robe blown back by the heat. The two black cats hold their place at "
            "their feet, tails lashing."),
        "lugares": [
            ("in the ruins of a burned gothic cathedral open to the night",
             "embers stream slowly past the camera and small flames lick the broken arches"),
            ("in a dead forest under a dim blood-red moon",
             "red fog crawls between the bare trees and embers float in the air"),
            ("on black volcanic rock crossed by thin glowing cracks of lava",
             "the cracks of lava pulse, heat shimmers and ash falls slowly"),
        ],
    },
    "asedio": {
        "sky": NIGHT,
        "camera": STILL_CAM,
        "caballero": (
            f"Seen from behind at a low angle, {K} stands on a rocky hill with a longsword in his hand, looking at a "
            "huge black medieval castle under siege far away in the valley: fires on its walls, siege towers and "
            f"hundreds of tiny torches of an advancing army. Right beside him, looking at the castle too, sits {KC}.",
            "Far away burning arrows fly in slow arcs over the castle walls, fires flare up and columns of smoke rise, "
            "and the torches of the army advance like a river of light. The knight stands firm, his cape billowing in "
            "the wind, breathing slowly, tightening his grip on the longsword. The armored black cat remains sitting beside "
            "him, turning its ears and moving the tip of its tail."),
        "mago": (
            f"Seen from behind at a low angle, {W}, stands on a rocky hill, looking at a huge black medieval castle under "
            "siege far away in the valley: fires on its walls, siege towers and hundreds of tiny torches of an advancing "
            f"army. Right beside him, looking at the castle too, sits {WC}.",
            "Far away burning arrows fly in slow arcs over the castle walls, fires flare up, smoke rises and the torches of "
            "the army advance like a river of light. The old wizard stands still, leaning on his staff, its crystal slowly "
            "growing brighter and dimmer over his robe as it billows in the wind. The black cat remains sitting beside him, "
            "turning its ears and moving the tip of its tail."),
        "ambos": (
            f"Seen from behind at a low angle, two allies stand side by side on a rocky hill: on the left {K}, with a "
            f"longsword in his hand, and on the right {W}. Beside them sit {CATS}. They look at a huge black medieval "
            "castle under siege far away in the valley: fires on its walls and hundreds of tiny torches of an advancing "
            "army.",
            "Far away burning arrows fly in slow arcs over the castle walls, fires flare up, columns of smoke rise and "
            "the torches of the army advance like a river of light. Cape and robe billow in the wind, the crystal of the "
            "staff pulses softly, the knight tightens his grip on the sword. The two black cats watch, tails moving."),
        "lugares": [
            ("under a stormy night sky, distant lightning behind the clouds",
             "distant lightning glows silently inside the clouds"),
            ("on a freezing night, snow on the rocks",
             "light snow falls slowly and drifts in the wind"),
            ("at the hour before dawn, a thin line of cold blue light on the horizon",
             "low mist flows through the valley"),
        ],
    },
    "fogata": {
        "sky": NIGHT,
        "camera": STILL_CAM,
        "caballero": (
            f"{K_FACE[0].upper()}{K_FACE[1:]}, sits by a small campfire looking into the flames, his longsword resting "
            f"beside him. Curled up close to him, warm firelight on its fur and armor, lies {KC}.",
            "The campfire crackles and warm light dances over the black armor and the knight's face. He breathes slowly, "
            "looks down for a moment at the cat beside him and back into the flames. The armored black cat remains lying "
            "down, breathing calmly, flicks an ear and slowly blinks. Sparks rise from the fire and fade in the dark."),
        "mago": (
            f"{W[0].upper()}{W[1:]}, sits by a small campfire smoking a long wooden pipe, looking into the flames. Curled "
            f"up close to him, warm firelight on its fur, lies {WC}.",
            "The campfire crackles and warm light dances over the old wizard's face and beard. He draws on his pipe and "
            "slowly breathes out a long ribbon of smoke that curls in the firelight. The black cat breathes calmly, "
            "remains lying down, flicks an ear and slowly blinks. Sparks rise from the fire and fade in the dark."),
        "ambos": (
            f"Two old friends rest by a small campfire, one on each side: on the left {K_FACE}, and on the right {W}. "
            f"Beside the fire lie {CATS}.",
            "The campfire crackles and warm light dances over the black armor and the wizard's beard. The knight looks "
            "into the flames, breathing slowly; the wizard turns his head toward him for a moment and back to the fire, the "
            "crystal of the staff glowing softly. The two black cats remain lying down, breathing calmly and flicking their "
            "ears. Sparks rise and fade in the dark."),
        "lugares": [
            ("in a dark ancient forest", "thin mist moves between the trunks behind them"),
            ("among the old stones of a ruined watchtower in the mountains, under faint stars",
             "a light wind moves the dry grass between the stones"),
            ("at the mouth of a cave during a cold rainy night",
             "rain falls behind them like a curtain and shines in the firelight"),
        ],
    },
    "heridos": {
        "sky": "drifting smoke and night sky",
        "camera": STILL_CAM,
        "caballero": (
            f"After the battle, {K} kneels on one knee, exhausted, both hands on the grip of his longsword planted in the "
            "ground, his head bowed, the black armor dented and cracked with dark dried blood on one shoulder. Leaning "
            f"against his leg and looking up at him, sits {KC}, its small cloak torn.",
            "The wounded knight stays on one knee, breathing heavily, his shoulders rising and falling, his breath turning "
            "to vapour in the cold air; he lifts his head a little and lowers it again. The armored black cat remains "
            "sitting against his leg, looks up at him and slowly blinks. His torn cape moves in the wind."),
        "mago": (
            f"After the battle, {W}, kneels on one knee, exhausted, leaning on the staff with both hands, his robe torn "
            "and dusty, a cut on his brow, the light of the crystal weak. Leaning against him and looking up at him, sits "
            f"{WC}.",
            "The wounded old wizard stays on one knee, breathing heavily, his breath turning to vapour in the cold air; the "
            "weak light of the crystal flickers, grows and dims again. The black cat remains sitting against him, looks up "
            "at him and slowly blinks. His torn robe moves in the wind."),
        "ambos": (
            f"After the battle, {K}, wounded, sits on the ground leaning against a broken cart, and {W}, kneels beside "
            f"him holding one hand with a soft golden healing light over his shoulder. Close to them sit {CATS}.",
            "The golden healing light pulses softly under the wizard's hand and warms the black armor. The wounded knight "
            "breathes heavily, his head resting back. The two black cats remain sitting close to them, ears and tails "
            "moving slightly."),
        "lugares": [
            ("on a smoking battlefield under a cold moon, with torn banners and broken spears stuck in the mud",
             "smoke drifts low over the ground, the torn banners sway, ash falls slowly"),
            ("in the rain, on a muddy battlefield with fallen shields",
             "rain falls steadily and runs down the metal, puddles ripple"),
            ("in the snow, among the ruins of a burned chapel",
             "snow falls slowly and thin smoke rises from the ruins"),
        ],
    },
    "camino": {
        "sky": NIGHT,
        "camera": FOLLOW_CAM,
        "caballero": (
            f"Seen from behind, {K} walks away from the camera, a longsword resting in his hand. Walking in step right "
            f"beside him is {KC}.",
            "The black-armored knight walks away from the camera at a calm, heavy, steady pace, his cape swaying with "
            "every step. The armored black cat trots calmly at his side, keeping pace with him, tail raised; it looks up "
            "at him for a moment and then ahead."),
        "mago": (
            f"Seen from behind, {W}, walks away from the camera, the glowing crystal lighting the way. Walking in step "
            f"right beside him is {WC}.",
            "The old wizard walks away from the camera at a calm, steady pace, leaning on his staff at every step, the "
            "crystal throwing moving blue light over the ground and the mist. The black cat trots calmly at his side, "
            "tail raised; it looks up at him for a moment and then ahead."),
        "ambos": (
            f"Seen from behind, two friends walk side by side away from the camera: on the left {K}, and on the right "
            f"{W}. Walking with them are {CATS}.",
            "The black-armored knight and the old wizard walk side by side away from the camera at a calm, steady pace, "
            "cape and robe swaying, the crystal of the staff throwing moving blue light over the ground. The two black "
            "cats trot calmly beside them, tails raised."),
        "lugares": [
            ("along a wet path through a misty forest of bare trees, a pale full moon ahead",
             "fog drifts slowly between the trees and moonlight glints on the wet ground"),
            ("up a snowy mountain path toward a distant castle with a few lit windows",
             "light snow falls and the wind lifts powder from the ground"),
            ("through the silent ruins of an abandoned gothic city",
             "mist flows between the broken arches and a few crows cross the distant sky"),
        ],
    },
    "vigilia": {
        "sky": "darkness and dim open space",
        "camera": STILL_CAM,
        "caballero": (
            f"{K[0].upper()}{K[1:]} kneels on one knee in silent prayer, both hands on the grip of a longsword planted "
            f"before him, his head bowed. Sitting upright and still beside him, like a guardian, is {KC}.",
            "The knight stays kneeling in prayer, breathing slowly, his shoulders barely rising; he lifts his head a little "
            "toward the light and bows it again. The armored black cat remains sitting on the ground beside him, slowly "
            "blinks, turns its ears and moves the tip of its tail. The cape stirs softly."),
        "mago": (
            f"{W[0].upper()}{W[1:]}, stands performing a silent ritual, one hand open, faint glowing blue runes floating "
            f"in the air around him. Sitting upright at his feet, watching the runes, is {WC}.",
            "The glowing runes turn slowly in the air around the old wizard, pulsing with cold light that moves over his "
            "face, beard and robe while his open hand moves gently beneath them. The black cat remains sitting at his feet "
            "and follows the runes with its golden eyes, moving the tip of its tail."),
        "ambos": (
            f"{W[0].upper()}{W[1:]}, stands performing a silent ritual with faint glowing blue runes floating in the air, "
            f"while beside him {K} kneels on one knee with his longsword planted before him. At their feet sit {CATS}.",
            "The glowing runes turn slowly in the air, pulsing with cold light that moves over the wizard's face and the "
            "black armor. The wizard moves his open hand gently beneath them; the kneeling knight breathes slowly. The two "
            "black cats remain sitting and follow the runes with their eyes, tails moving slightly."),
        "lugares": [
            ("inside a ruined gothic chapel lit by dozens of candles",
             "the candle flames flicker and dust floats in a pale shaft of moonlight"),
            ("in a circle of ancient standing stones under faint stars",
             "low mist flows between the stones and the grass moves in the wind"),
            ("on a bare mountain top under a huge pale full moon",
             "thin clouds pass slowly in front of the moon and the wind moves the fabric"),
        ],
    },
}

# ------------------------------------------------------------------ con una lata de Monster
# (personaje, escena) -> versiones (fotograma, movimiento), que se van turnando. Solo en escenas de descanso: en las de
# oración y combate no pega. Cuándo toca una de estas lo decide src/plan.py. El encuadre es más cercano que en el resto:
# si la lata se ve pequeña, al animarla el logo se queda en tres rayas. Siempre la negra sin azúcar: en movimiento su
# garra verde se reconoce hasta en miniatura, y el logo gris de la blanca no.

NEAR = ("Vertical 9:16 medium shot with immense negative space above. The characters are close to the camera, large, sharp "
        "and richly detailed, but low in the picture: they fill the lower half of the frame, and the top of the tallest head "
        "stays just below the middle of the picture. The entire upper half of the picture is only {sky}: dark, soft and "
        "empty.")
HOLD = "in his gauntleted hand in front of his chest, the can large in the picture and its logo facing the camera"
LICK = ("In the foreground, close to the camera, on a low flat stone, stands {can}, large in the picture, its logo facing the "
        "camera. Next to it, crouched on its four paws on the stone and leaning its head over the can with its muzzle at the "
        "rim to drink from it, is {cat}.")
FIRE_BEHIND = "sits by a small campfire of burning logs, smaller in the picture, watching the cat"
KEEP = ("The can is rigid metal, and the logo printed on it, three jagged claw marks like a letter M, stays sharp and "
        "unchanged.")
SIP = ("The knight slowly lifts the {can} can to his lips, takes one long calm sip and lowers it again in front of his chest, "
       f"breathing out. {KEEP}")
LAP = ("laps the drink from the top of the {can} can with small quick licks of its pink tongue, pauses to lick its nose, and "
       f"goes back to lapping. It stays crouched on its four paws and the can stands still on the stone. {KEEP}")
MONSTER = {
    ("caballero", "asedio"): [(
        f"Seen from the side and from the waist up, {K_FACE}, sits on a hilltop, holding {CAN_BLACK} {HOLD}. Close beside "
        f"him, on a rock, looking the same way, sits {KC}. They calmly watch a huge black medieval castle under siege far "
        "away in the valley: fires on its walls, siege towers and hundreds of tiny torches of an advancing army.",
        f"{SIP.format(can='black')} His hair and cape move in the wind. The armored black cat remains sitting beside him, "
        "turning its ears and moving the tip of its tail. Far away burning arrows fly in slow arcs over the castle walls, "
        "fires flare up and the torches of the army advance like a river of light."),
    ],
    ("caballero", "fogata"): [(
        f"{LICK.format(can=CAN_BLACK, cat=KC)} A few steps behind them, {K_FACE}, {FIRE_BEHIND} with quiet affection.",
        f"The armored black cat {LAP.format(can='black')} Behind it, the knight watches it, breathing slowly, with a faint "
        "smile. The campfire crackles and warm light dances over the black armor. Sparks rise from the fire and fade in the "
        "dark."),
        (
        f"A small campfire of burning logs glows on the ground. Beside it, seen from the waist up, sits {K_FACE}, holding "
        f"{CAN_BLACK} {HOLD}. Curled up against him, warm firelight on its fur and armor, lies {KC}.",
        f"{SIP.format(can='black')} He looks into the flames. The armored black cat remains lying down, breathing calmly, "
        "flicks an ear and slowly blinks. The campfire crackles, warm light dances over the black armor, sparks rise and "
        "fade in the dark."),
    ],
    ("caballero", "heridos"): [(
        f"After the battle, seen from the waist up, {K_FACE}, sits leaning back against a broken cart, exhausted, the black "
        f"armor dented and cracked with dark dried blood on one shoulder, holding {CAN_BLACK} {HOLD}. Leaning against his "
        f"side and looking up at him, sits {KC}, its small cloak torn.",
        f"{SIP.format(can='black')} He breathes heavily, his breath turning to vapour in the cold air. The armored black cat "
        "remains sitting against his side, looks up at him and slowly blinks. His torn cape moves in the wind."),
    ],
    ("mago", "fogata"): [(
        f"{LICK.format(can=CAN_BLACK, cat=WC)} A few steps behind them, {W}, {FIRE_BEHIND} with amusement.",
        f"The black cat {LAP.format(can='black')} Behind it, the old wizard watches it, breathing slowly, and strokes his "
        "beard. The campfire crackles and warm light dances over his face. Sparks rise from the fire and fade in the dark."),
    ],
}

NAME = re.compile(rf"({'|'.join(PERSONAJES)})-({'|'.join(ESCENAS)})(-monster)?-(\d+)")


class Toma(NamedTuple):
    personaje: str
    escena: str
    monster: bool
    n: int


def parse(name: str) -> Toma | None:
    """"mago-fogata-2" -> ("mago", "fogata", False, 2); None si no es el nombre de una toma."""
    m = NAME.fullmatch(name)
    toma = Toma(m[1], m[2], bool(m[3]), int(m[4])) if m else None
    return None if toma and toma.monster and toma[:2] not in MONSTER else toma


def one_way(name: str) -> bool:
    """Si la toma no se puede pasar al revés (src/loop.py): quien camina andaría de espaldas y el humo de la pipa del mago
    le volvería a la boca."""
    toma = parse(name)
    return bool(toma) and (toma.escena == "camino" or toma[:2] == ("mago", "fogata"))


def seed(name: str) -> int:
    return zlib.crc32(name.encode()) % 2_000_000_000


def _texts(name: str) -> tuple[dict, tuple[str, str], tuple[str, str]]:
    """De una toma: su escena, los textos (fotograma, movimiento) de sus personajes y los del lugar."""
    toma = parse(name)
    sc = SCENES[toma.escena]
    versions = MONSTER[toma[:2]] if toma.monster else [sc[toma.personaje]]
    return sc, versions[(toma.n - 1) % len(versions)], sc["lugares"][(toma.n - 1) % len(sc["lugares"])]


def still_prompt(name: str) -> str:
    sc, who, where = _texts(name)
    framing = NEAR if parse(name).monster else FRAMING
    return f"{framing.format(sky=sc['sky'])} {who[0]} The scene takes place at night {where[0]}. {LOOK}"


def motion_prompt(name: str) -> str:
    sc, who, where = _texts(name)
    return (f"Cinematic live-action, dark medieval fantasy at night. {who[1]} {where[1][0].upper()}{where[1][1:]}. "
            f"{SHOT.format(camera=sc['camera'])}")
