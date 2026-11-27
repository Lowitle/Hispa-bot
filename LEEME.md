# Hispa-bot

Bot de Telegram que vigila **hispashare.org** y avisa, solo de lo nuevo, con una
ficha lista para leer: portada, título y año, director, tipo con la nota de
IMDb, géneros y cada release (fuente + resolución, códecs, idiomas, ripper y
tamaño). Debajo de la portada, un botón para **añadir a Radarr** o **a Sonarr**.

Está pensado para convivir con `mularr` y su indexer usando **el mismo token**
de la API de Hispashare, así que el consumo de cupo está ajustado al mínimo: una
pasada normal cuesta **una sola petición**.

---

## Cómo funciona

1. Cada `POLL_MINUTOS` se pide `/titles` ordenado por `updated_at`, con `corte =
   marcador` guardado en SQLite. Normalmente basta la primera página.
2. De cada ficha se comparan los **hashes eD2K** de sus ficheros con los que ya
   hay en la base. Lo nuevo es lo que no estaba: un fichero nuevo, no una ficha
   nueva. Por eso reordenar releases en la web no genera avisos repetidos.
3. `novedades.clasificar()` decide la etiqueta, una de tres: `🆕 Novedad` (la
   ficha no tiene ninguna otra release), `🎞️ Nuevos episodios` (trae capítulos
   que no estaban) o `♻️ Nueva release` (otra calidad de algo ya publicado).
   `novedades.ultima()` se queda antes con lo último del lote —el capítulo más
   avanzado en series, la fecha de publicación en películas— para que una ficha
   antigua que reaparece con ocho releases de golpe no enseñe la de hace meses.
4. Cada chat aplica sus filtros (`/filtrar`): tipos, resolución mínima, tamaño
   máximo por fichero y audio en castellano/latino.
5. El aviso se manda como `send_photo` con el pie recortado a 1024 caracteres y
   con **un botón por fichero anunciado** (si salen tres episodios de golpe, los
   tres), cada uno con un `⋯` al lado que abre el submenú de su release (ver
   *El submenú `⋯`*). En una película el botón `➕` encarga ya la release entera.
   El histórico y la sinopsis se abren con el botón **📖 Ficha completa**, que
   reescribe el mismo mensaje: Telegram no sabe saltar a un mensaje, pero así
   tampoco hace falta (ver *Navegar por las fichas*).

**Primera vez.** Con la base vacía no tiene sentido escupir medio catálogo: se
siembra en silencio y solo se avisan los `SEMILLA_NOTIFICAR` títulos más nuevos
(3 por defecto, `0` = nada).

**El marcador nunca retrocede.** Si la API reordena o borra fichas, el
`updated_at` guardado no se rebobina, para no repetir avisos ya enviados. Si
borras la base, la siguiente pasada vuelve a sembrar en silencio.

**La base se pone al día sola.** Si ya tenías una base de antes, al arrancar su
tabla de ficheros se renombra al nombre actual (`ficheros`), con índices y datos:
el catálogo ya visto se conserva y no se repiten avisos.

---

## Instalación

Requisitos: Python 3.11 o superior (probado con 3.12) y Windows, Linux o el
NAS donde vayas a dejarlo.

```powershell
pip install -r requirements.txt
copy .env.example .env        # y rellena los tokens
python comprobar.py           # diagnóstico: dice qué falta
python bot.py --preview 3     # ver cómo queda el aviso, sin Telegram
python bot.py                 # arrancar el bot
```

En Windows, `arrancar.bat` hace lo mismo: usa `.venv` si existe, pasa el
diagnóstico y arranca el bot.

---

## Configuración (`.env`)

| Variable | Para qué |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Token de @BotFather. Obligatorio. |
| `TELEGRAM_CHAT_ID` | Chat donde mandar el aviso "bot conectado". Opcional. |
| `HISPASHARE_API_TOKEN` | El mismo que usa mularr (250 peticiones/hora **compartidas**). |
| `HISPASHARE_API_URL` | Por defecto `https://api.hispashare.org`. |
| `POLL_MINUTOS` | Cada cuánto se mira la API (15 → 96 peticiones/día). |
| `PAGINAS` | Páginas de 20 títulos por pasada (2 por defecto). |
| `SEMILLA_NOTIFICAR` | Avisos de muestra en el primer arranque. |
| `HISPASHARE_ESPERA` | Segundos mínimos entre peticiones seguidas a la API. |
| `HISPASHARE_CACHE_MIN` | Minutos que se recuerda una ficha abierta (10; `0` = sin caché). |
| `RADARR_URL` / `RADARR_API_KEY` | Sin clave, el botón de Radarr no sale. |
| `RADARR_PERFIL` / `RADARR_ROOT` | Perfil de calidad y carpeta raíz del alta. |
| `SONARR_URL` / `SONARR_API_KEY` | Igual para series. |
| `SONARR_PERFIL` / `SONARR_ROOT` | Perfil y carpeta raíz de Sonarr. |
| `CAZAR_RELEASE` | `1` = intentar bajar la release avisada; `0` = búsqueda normal. |
| `ULTIMOS_CAPITULOS` | Cuántos capítulos encarga el botón «los últimos N» (3 por defecto). |
| `ZONA_HORARIA` | Fechas del mensaje y del log (`Europe/Madrid`). |
| `LOG_NIVEL` | `INFO` o `DEBUG`. |
| `ESPERA_ENVIO` | Pausa entre avisos seguidos (1,2 s por defecto). |

La API corta con **403** a cualquier cliente que no parezca un navegador: por eso
todo pasa por `curl_cffi` con huella de Chrome. `urllib` y `requests` no valen.

---

## Comandos

| Comando | Qué hace |
| --- | --- |
| `/start`, `/ayuda` | Alta del chat y chuleta de uso. |
| `/novedades [n]` | Las últimas fichas tal y como están ahora (1 petición). |
| `/buscar <texto>` | Busca una ficha en Hispashare. |
| `/filtrar` | Muestra los filtros de este chat. |
| `/filtrar tipo pelis,series` | Tipos que llegan (pelis, series, docus, música). |
| `/filtrar min 1080p` | Resolución mínima (2160p, 1080p, 720p… u `off`). |
| `/filtrar max 8` | Tamaño máximo por fichero en GB, u `off`. |
| `/filtrar audio es` | Solo ficheros con castellano o latino. |
| `/filtrar off` | Quitar todos los filtros. |
| `/suscribir` / `/baja` | Activar o desactivar los avisos en el chat. |
| `/estado` | Cupo de la API, marcador, base de datos y estado de los *arr. |
| `/sondear` | Pasar ahora mismo y mandar lo que haya. |

Los filtros son **por chat**: en un grupo puedes pedir solo series en 1080p y en
privado todo lo demás.

---

## Navegar por las fichas (sin perder el punto)

Telegram no tiene forma de saltar a un mensaje ni de "subir" la vista, así que
el bot **no manda mensajes nuevos al navegar**: reescribe el que ya tienes
delante (`edit_message_caption` / `edit_message_text`). La conversación no se
mueve y se puede seguir bajando por los avisos pendientes sin buscar dónde se
estaba.

- **Qué es una release.** Un bloque de hispashare: misma release, mismos codecs,
  mismo ripper y misma temporada. «Los anillos de poder» tiene 88 ficheros y 7
  releases; «Sensación de vivir», 208 ficheros y 7 releases (una por
  temporada). Pues bien: **un botón por release, no por fichero**.
- **Radarr o Sonarr.** Una sola regla (`Titulo.es_serie`) decide el texto del
  botón, su callback y a quién se le pide el alta: `movie` va a Radarr y
  `series` a Sonarr; un `documentary` va a Sonarr solo si sus ficheros traen
  temporada (`T01`, `T02`…), que es lo que distingue una docuserie —«Maraton
  Man»— de un documental de una sola entrega. Radarr no conoce las series: si
  se equivoca el destino, el alta falla en el *arr aunque el botón parezca bueno.
- **Aviso.** Trae un botón por fichero anunciado (`➕ Radarr` /
  `➕ Sonarr · T03E02 · …`): si salen tres episodios de golpe, se pueden pedir
  los tres. En una serie el `➕` pide ese capítulo; en una película pide la
  release entera, que es lo que se anuncia (si trae varios ficheros lo dice en
  el botón, y se anuncia con uno solo). Cada uno lleva al lado un **`⋯`**
  que abre el submenú de su release (ver *El submenú `⋯`*). Después, el de
  **📖 Ficha completa · N releases** y, siempre el último, **🔗 Ficha en
  Hispashare**.
- **Ficha completa.** Datos de la ficha, sinopsis recortada y **todas** las
  releases, cada una en un bloque esquemático: la cabecera en negrita (release,
  resolución, códecs y ripper) y, debajo, una línea con los capítulos en tramos
  (`T03E01-E08`), los ficheros y el tamaño, otra con los audios y otra con los
  subtítulos —cada idioma con su bandera, sin quitar el texto— y la fecha de
  publicación. Se pagina con `‹ 1/2 ›` respetando el límite de Telegram (1024
  en el pie de una foto, 4096 en un mensaje de texto). Su botón encarga **la
  release entera** y se llama como esa cabecera en negrita.
- **`/novedades` y `/buscar`.** Cada resultado lleva su botón (`1 · El
  apartamento`) que abre la ficha del bot, y desde la ficha **‹ Volver a la
  lista** repinta el índice en el mismo mensaje, sin volver a pedir nada.

El orden es el de la publicación: el capítulo más nuevo (o la release más
reciente) primero, así que la release del aviso es el primer botón de la ficha.
El botón de la ficha lleva la cabecera de su release —calidad, códecs y ripper
(`WEB-DL 1080p · x264 / EAC3 · by Bryan_122`)— porque una ficha puede tener dos
releases con la misma calidad; si aun así coincidieran, el botón añade el
tamaño. En el aviso el botón sí dice el servicio y los capítulos
(`➕ Sonarr · T03E02 · …`), que es lo que se anuncia allí.

La API **no tiene `/titles/{id}`** (responde 404) y los parámetros que no conoce
los ignora devolviendo la última página: la ficha suelta se pide por
`/titles/imdb/{id}` o por `q=` y se cachea `HISPASHARE_CACHE_MIN` minutos. Si el
aviso acaba de salir no se gasta ni una petición, porque la ficha ya está en
memoria.

---

## Los botones y la "caza"

El feed Torznab de `mularr` publica como `guid` el **hash eD2K** del fichero, que
es el mismo hash que lleva el elink de hispashare. Con `CAZAR_RELEASE=1`, al
pulsar el botón el bot:

1. Busca la ficha por IMDb en Radarr/Sonarr y la da de alta con su perfil y su
   carpeta (sin buscar todavía, para no disparar descargas a lo tonto). En
   series, solo la temporada del aviso queda en seguimiento.
2. Pide `GET /api/v3/release` y busca la release cuyo `guid` contiene ese hash.
   Si aparece, la descarga con `POST /api/v3/release {guid, indexerId}`: baja
   **esa** release y no otra. Cuando el botón pide una release entera (la
   ficha), hace lo mismo con cada uno de sus ficheros —los ocho capítulos— con
   una sola alta y una sola consulta de releases.
3. Si no aparece (indexer lento, release retirada) o viene rechazada por el
   perfil, lo dice; si mularr aún no la anuncia, fabrica el magnet con el elink
   y lo empuja con `/release/push`. Y si ni así, cae a `MoviesSearch` /
   `SeasonSearch` / `SeriesSearch`. En series, si esa temporada ya está
   completa, no busca nada.

El mensaje de respuesta siempre cuenta qué ha pasado: añadida, ya estaba,
temporada puesta en seguimiento, release rechazada con el motivo…

---

## El submenú `⋯`

En una serie el botón `➕` pide el capítulo que anuncia el aviso; en una película
pide ya la release entera. El `⋯` de al lado abre el submenú de **su release**,
que es lo que de verdad se decide: una temporada son ocho capítulos, no uno.

- **🎯 Capturar la release (N ficheros)** / **🎯 Capturar la película.** Encarga
  todos los ficheros de la release con una sola alta y una sola consulta de
  releases. Es lo mismo que hace el `➕` de un aviso de película, y sirve para
  pulsarlo desde la ficha. Si trae más de cuatro ficheros o pasa de 10 GB
  pregunta antes.
- **🆕 Últimos N capítulos.** Los `ULTIMOS_CAPITULOS` más recientes (temporada y
  capítulo más altos primero), uno por capítulo: si la release trae el REPACK y
  el original del mismo episodio, se queda el que va delante. Los que Sonarr ya
  tiene en disco se saltan y el mensaje lo dice.
- **📺 Elegir capítulo.** Rejilla de dos botones por fila, doce por página, con
  `‹ n/m ›` para moverse; cada botón encarga ese fichero y nada más. Los
  capítulos van por temporada y número, no por fecha de publicación.
- **➕ Añadir a Sonarr · T03 en seguimiento.** Da de alta la temporada y sus
  capítulos sin encargar nada: irá bajando lo que se anuncie.
- **➕ Añadir a Sonarr · serie completa.** Igual, pero todas las temporadas. Si
  la ficha trae más de tres, pregunta antes: un botón no debería meter cientos
  de capítulos en seguimiento sin decirlo.

`‹ Volver a la ficha` repinta la ficha en el mismo mensaje, sin pedir nada a la
API. Los callbacks llevan `r|s` (Radarr/Sonarr), una letra de modo —`g` release
entera, `u` últimos, `a` temporada, `t` serie completa— y el hash del fichero;
los botones que ya están mandados (`r:`, `rg:`) se siguen entendiendo igual.

---

## Pruebas

Los scripts de `pruebas\` comprueban los callbacks, los teclados y el modelo de
releases **sin hablar con Telegram, con la API ni con el \*arr**: las fichas se
construyen a mano y `anadir_serie`, `anadir_pelicula` y `ya_tengo` se sustituyen
por dobles que apuntan lo que reciben. No hacen falta tokens ni conexión.

```bat
python pruebas\prueba_callbacks.py
python pruebas\prueba_entregas.py
python pruebas\prueba_serie.py
python pruebas\prueba_capturar.py
```

Cada comprobación imprime una línea (`OK` / `FALLO`) y el script termina con
`Todo OK` y código de salida 0, o con la lista de fallos y código 1 (así que
vale tal cual en un `if errorlevel 1`). Se pueden lanzar desde cualquier
directorio: cada uno calcula la raíz del proyecto desde su propia ruta.

| Script | Qué cubre |
| --- | --- |
| `prueba_callbacks.py` | `cb_ficha` y `cb_anadir`, paginación de la ficha y que todo `callback_data` cabe en 64 bytes. |
| `prueba_entregas.py` | Agrupación de ficheros en releases y el texto de la ficha. |
| `prueba_serie.py` | `Titulo.es_serie`: Radarr o Sonarr, temporada del alta y anotación del añadido. |
| `prueba_capturar.py` | El submenú `⋯`: release entera, últimos N, elegir capítulo, solo alta, el `➕` de película y la ayuda. |

---

## Ficheros

| Fichero | Contenido |
| --- | --- |
| `hispashare.py` | Cliente de la API: sesión Chrome, cupo, dataclasses y normalización de fichas. |
| `almacen.py` | SQLite: chats, fichas y ficheros vistos, marcador, añadidos. |
| `novedades.py` | Qué es nuevo y a qué chat le interesa. |
| `formato.py` | HTML de los avisos y de la ficha paginada, con los límites de Telegram. |
| `arr.py` | Radarr y Sonarr: alta, perfiles, biblioteca y la caza por hash. |
| `bot.py` | Handlers, teclados, sondeo y `--preview` / `--ficha` / `--sembrar`. |
| `comprobar.py` | Diagnóstico de tokens, API, base y *arr. |
| `arrancar.bat` | Diagnóstico + arranque en Windows. |
| `pruebas/` | Los cuatro scripts de prueba (ver *Pruebas*). |
| `datos/hispabot.db` | La base (se crea sola; no se sube al repositorio). |

---

## Problemas típicos

- **`No JobQueue set up` / `falta el extra job-queue`** → se instaló
  `python-telegram-bot` sin el extra: `pip install "python-telegram-bot[job-queue]"`
  (mete APScheduler). `comprobar.py` ya lo detecta en el bloque 1.
- **`401` en Radarr/Sonarr** → la API key del `.env` no es la de ese *arr*.
- **`403` en la API de Hispashare** → falta el token, es incorrecto o se
  regeneró (entonces hay que cambiarlo también en mularr y en el indexer).
- **`429` / sin cupo** → 250 peticiones/hora compartidas: baja `POLL_MINUTOS`,
  sube `PAGINAS` para leer más de golpe o espera; el bot no reintenta en bucle.
- **Los botones no salen** → falta `RADARR_API_KEY` o `SONARR_API_KEY`; sin
  ellos la ficha se manda igual, solo que sin botón.
- **No llega nada** → mira `/estado`: si el marcador no avanza, la API no está
  devolviendo fichas nuevas; si el chat no está activo, `/suscribir`.
- **Se ha perdido un aviso** → este bot no guarda catálogo: lo que no se vio en
  una pasada no se recupera. `/novedades` sirve de red de seguridad.
- **El indexer `hispa-indexer` de Sonarr está roto** → es ajeno al bot, pero
  mientras devuelva error la caza por hash fallará y se caerá a la búsqueda
  normal. Revísalo en Sonarr → Settings → Indexers.

