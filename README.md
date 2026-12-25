# Bot de frases de filósofos para Instagram (Reels)

Prepara **cada día a las 22:00** un **Reel de 20 s** (1080×1920) con una frase de `frases.csv` y te lo manda
**como borrador a Telegram**, con la descripción lista para copiar. Tú lo compartes a Instagram, eliges la música
y publicas. Todo gratis: GitHub Actions (repo público = minutos ilimitados), Hugging Face y un bot de Telegram.

> Instagram no permite que una app deje borradores dentro de la cuenta (su API solo publica al instante y no
> puede añadir música de su biblioteca); por eso el borrador llega a Telegram.

- **Escenas de cine medieval y nocturnas**: el **caballero** de armadura negra y espada con su gato negro acorazado, el
  **mago** de túnica negra y báculo con su gato negro, o los dos juntos (al azar: más el mago con frases espirituales,
  más el caballero con el resto, juntos 1 de cada 5).
- **La escena se adapta a la frase** (columna `escena`): combate, demonios, asedio a un castillo, fogata, heridos tras la
  batalla, camino o vigilia/ritual. **Cada video es una sola toma continua**, generada entera de una vez: sin cortes, sin
  trozos pegados y sin fotogramas inventados.
- **Con una lata de Monster** (la negra sin azúcar: su logo verde se reconoce mejor), que bebe el caballero o su gato: sale en las escenas de descanso
  —hoguera, tras la batalla y mirando el asedio—, en 1 de cada 5 videos más o menos y nunca dos días seguidos. Se cambia
  en `MONSTER` (`src/scenes.py`).
- La frase emerge palabra a palabra en el cielo libre sobre los personajes: el montaje mide dónde empiezan y ajusta la
  letra para no taparlos nunca. Debajo van el autor, la obra y la marca de agua **@entresombrasdelser** (`HANDLE` en
  `src/text.py`).
- **Sin audio**: la música se añade al subirlo en Instagram. El color depende del `tema` de la frase (`reflexion` →
  cálido, `espiritual` → frío).

**En el móvil:** abre el video en Telegram → Compartir → Instagram (Reels) → añade la música → activa **Etiqueta de IA**
(Instagram la pide para videos realistas hechos con IA) → pega la descripción.

## Cómo funciona
1. **A las 22:00 en punto.** GitHub arranca las tareas programadas con horas de retraso, así que no se usa su reloj: cada
   envío deja armado el del día siguiente con un temporizador (los entornos `espera-1h`…`espera-23h`, en *Settings →
   Environments*). El cron de `daily.yml` es solo una red de seguridad: si no hay ninguno armado, arma uno.
2. `src/plan.py` decide la frase y el personaje. Depende de cuántos borradores se han mandado, no de la fecha: si un día
   falla, no se salta ninguna.
3. `src/library.py` elige la toma de la biblioteca que mejor encaja y no ha salido hace poco; `src/video.py` monta el
   video (~1 min) y `src/telegram.py` lo manda, con la descripción aparte en un bloque que se copia con un toque.
4. Se registra en `published.json` (frase y toma) y se lanza `clips.yml`, que prepara las tomas de los próximos días.

Si algo falla, el bot avisa por Telegram y lo reintenta.

## Biblioteca de tomas
`tools/make_clips.py` crea cada toma gratis en Spaces públicos de Hugging Face: **FLUX.3 klein** dibuja el fotograma
inicial (**Z-Image** en las de la lata de Monster, porque los programas de FLUX no admiten marcas registradas) y
**LTX-2.5** lo anima 10 s a 24 fps. Antes de guardarla comprueba que dure lo debido, que no tenga cortes, que la
cámara no se acerque y que los personajes dejen sitio a la frase.

Generar 20 s de una vez no cabe en el cupo diario gratuito, así que `src/loop.py` alarga cada toma al montarla. Si acaba
casi como empieza, la repite y funde el final con el principio siguiendo el movimiento; si los personajes han cambiado de
sitio, la recorre de vuelta. En los dos casos sin ningún salto. Antes, `src/sharp.py` limpia y amplía la toma combinando
cada fotograma con sus vecinos, para que se vea más nítida.

Las tomas se llaman `<personaje>-<escena>-<n>` (con la lata, `<personaje>-<escena>-monster-<n>`) y están en la publicación
(*Releases*) **`tomas`**; las revisadas a mano, en `assets/tomas/`. Un `.jpg` sin `.mp4` es un fotograma que aún falta
animar. Para no usar más una toma, bórrala de ahí.

`clips.yml` hace una toma por ejecución y dos al día como mucho, y para cuando los próximos 7 borradores ya tienen la suya.
Si la de hoy aún falta, el bot lo intenta una última vez antes de las 22:00; si no hay suerte, usa la más parecida que haya.
Desde *Actions → Generar tomas → Run workflow* se puede pedir una concreta (p. ej. `mago-fogata-2`). Las que no pasan el
control quedan como `descartada-…` para poder verlas.

```bash
pip install -r requirements.txt gradio_client
python tools/make_clips.py --plan                   # qué tomas faltan (no gasta nada)
python tools/make_clips.py                          # genera la siguiente
python tools/make_clips.py --stills mago-fogata-2   # solo el fotograma, para revisar el diseño
```

El aspecto de los personajes, los lugares y los movimientos se cambian en `src/scenes.py` (`K` y `KC` son el caballero y su
gato; `W` y `WC`, el mago y el suyo).

**Más fiable y con más resolución (opcional, gratis):** sin cuenta, Hugging Face da 2-3 minutos de GPU al día por
dirección de internet, y la de los servidores de GitHub es compartida: a veces ya está gastada. Con una cuenta gratuita
son 5 minutos propios: dos tomas al día de 832×1472 hasta tener 3 de reserva y, después, una al día de 960×1728. Para
activarlo: crea la cuenta, genera un token *Fine-grained* sin marcar ningún permiso en *Settings → Access Tokens*
(basta con que identifique la cuenta: los Spaces son de terceros) y guárdalo con `gh secret set HF_TOKEN`.

## Configuración de Telegram (una vez)
1. En Telegram, abre **@BotFather** → `/newbot` → elige nombre y usuario → copia el **token**.
2. Abre tu bot nuevo y pulsa **Iniciar** (sin esto el bot no puede escribirte).
3. Abre **@userinfobot** y copia tu **Id** (un número).
4. En GitHub (**Settings → Secrets and variables → Actions → New repository secret**):

| Nombre | Valor |
|---|---|
| `TELEGRAM_BOT_TOKEN` | el token de @BotFather |
| `TELEGRAM_CHAT_ID` | tu Id de @userinfobot |

Variable opcional `BOT_TZ` (por defecto `America/Santiago`).

Para recibir uno ahora mismo: **Actions → Borrador diario (Telegram) → Run workflow**, desmarcando *Solo generar el
video* y marcando *Enviar ahora mismo*. Cuenta como el borrador de hoy.

Para recibir uno de más sin tocar el de las 22:00, desmarca *Solo generar el video* y escribe en *Mandar ya, como extra*
qué número de los próximos quieres (1 = el siguiente). Cuando llegue su día ya no se repite.

Para que te vuelva a mandar uno ya enviado (por ejemplo, tras retocar su toma), escribe el nombre de la toma en *Volver a
mandar ya*. Tampoco toca el de las 22:00.

## Probar en local
```bash
python bot.py --dry-run                                     # output/AAAA-MM-DD.mp4, sin enviar ni registrar
python bot.py --dry-run --escena combate --personaje mago   # fuerza escena y personaje
python bot.py --dry-run --toma caballero-vigilia-1          # fuerza la toma (o la ruta de un .mp4)
python bot.py --dry-run --format image                      # solo una imagen 1080x1350
```

## Frases y temas
`frases.csv`: columnas `frase, autor, fuente, tema, escena`. Si añades frases, deja `tema` y `escena` vacíos y
ejecuta `python tools/tag_quotes.py`: los rellena por autor y palabras clave (p. ej. «sufrimiento» → `heridos`,
«abismo» → `demonios`). Puedes corregir cualquier fila a mano. Cuando salen todas, empieza otra vuelta.

## Publicación directa (opcional, no se usa a diario)
`python bot.py --publish` publica en Instagram con música original sintetizada (`src/music.py`), alojando el video en la
rama `media`. Necesita el secreto `IG_ACCESS_TOKEN` (app de Meta con `instagram_business_content_publish`). El workflow
*Preflight (no publica)* comprueba ese camino sin publicar nada.

## Licencias
Los modelos (FLUX.3 klein, Z-Image y LTX-2.5) permiten el uso comercial a personas y empresas pequeñas y no reclaman
derechos sobre los videos. Monster es una marca registrada ajena: sale como un objeto más, sin relación con la empresa. Las tipografías de `fonts/` (Cormorant Garamond, Cinzel y EB Garamond) son SIL Open Font.
