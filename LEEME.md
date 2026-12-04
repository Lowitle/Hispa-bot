# Hispa-bot

Bot de Telegram que vigila **hispashare.org** y avisa, solo de lo nuevo, con una
ficha lista para leer: portada, título y año, director, tipo con la nota de
IMDb, géneros y cada release (fuente + resolución, códecs, idiomas, ripper y
tamaño). Debajo de la portada, un botón para **pedir la novedad** a Radarr o a
Sonarr —con su menú de descargas al lado— y, más abajo, la ficha completa.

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
   con **un único botón `🔥 ¡Lo quiero!`**: el de la release que cuenta el texto
   (la que hace saltar el aviso), aunque el lote traiga dos calidades del mismo
   día. Las demás releases del lote se piden desde **🔵 Ver ficha completa**. En
   una película el botón encarga ya la release entera y al lado va **⚙️ Otras
   opciones**, el mismo menú. El histórico y la sinopsis se abren con **🔵 Ver
   ficha completa**, que reescribe el mismo mensaje: Telegram no sabe saltar a un
   mensaje, pero así tampoco hace falta (ver *Navegar por las fichas*). **↩️
   Volver** devuelve el aviso tal y como llegó.

**Primera vez.** Con la base vacía no tiene sentido escupir medio catálogo: se
siembra en silencio y solo se avisan los `SEMILLA_NOTIFICAR` títulos más nuevos
(3 por defecto, `0` = nada).

**El marcador nunca retrocede.** Si la API reordena o borra fichas, el
`updated_at` guardado no se rebobina, para no repetir avisos ya enviados. Si
borras la base, la siguiente pasada vuelve a sembrar en silencio.

**La base se pone al día sola.** Si ya tenías una base de antes, al arrancar su
tabla de ficheros se renombra al nombre actual (`ficheros`), con índices y datos:
el catálogo ya visto se conserva y no se repiten avisos.

**Reiniciar también sirve para ver los cambios.** El último aviso enviado se
apunta en la base (`ultimo_aviso`) y, al arrancar, se reenvía a los chats con
avisos precedido de un «🔁 Bot reiniciado»: los textos y botones nuevos se ven
sin esperar a la siguiente novedad. `AVISO_REINICIO=0` lo desactiva y
`AVISO_REINICIO_MIN` (10 por defecto) evita repetirlo si el bot se reinicia en
bucle. La ficha se pide a la API (una petición) solo si no está en la caché de
la memoria, que tras un reinicio siempre está vacía.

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
| `AVISO_REINICIO` | `1` = al arrancar reenvía el último aviso, para ver los botones nuevos. |
| `AVISO_REINICIO_MIN` | Minutos mínimos entre reenvíos de arranque (10; `0` = siempre). |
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
| `/buscar` | Abre la ventanita para escribir el título (con `ForceReply`) y busca al enviarlo. |
| `/buscar <texto>` | Busca directamente, sin pasar por la ventanita. |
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

### Buscar sin teclear el comando

El botón **Buscar** del menú lateral manda `/buscar` a secas, y el bot contesta
con una **ventanita** (`ForceReply`): el campo de escribir queda enfocado y con
la pista «Título, saga, actor…», así que se escribe el título y se envía, sin
`/buscar` delante ni nada más. Además, **cualquier mensaje de texto sin comando
se trata como búsqueda** en privado; en un grupo solo si responde a un mensaje
del bot (el «¿Qué quieres buscar?» o una ficha), para no contestar a la charla.
Los resultados llevan **🔎 Buscar otra** al final del teclado, que vuelve a abrir
la ventanita sin subir al menú. El truco es que `ForceReply` cita el mensaje del
bot, de ahí que baste con escribir.

### Cuando el título no se escribe igual

`q` de la API compara **literalmente**: las mayúsculas dan igual, pero las comas
y las tildes no. Buscar `come reza ama` no encuentra `Come, reza, ama` (la ficha
está guardada con las comas pegadas a la palabra). Para que eso no acabe en
«Sin resultados», el bot prueba por este orden y se queda con lo primero que
suene:

1. la consulta **tal cual** —si acierta, una sola petición, como siempre—;
2. la misma con la **puntuación arreglada** (`come,reza,ladra` →
   `come, reza, ladra`);
3. la misma con la **coma de las listas** puesta a mano (`come reza ama` →
   `come, reza, ama`), salvo que lleve artículos o preposiciones, que entonces
   nunca va así;
4. cada **palabra clave**, de la más larga a la más corta (`ladra` antes que
   `come`, que aparece hasta en las sinopsis), quedándose solo con las fichas que
   tienen todas las palabras, sin importar el orden, las mayúsculas ni las tildes
   (`anillos del senor` → *El señor de los anillos*).

Y nada de rellenar con lo que no encaja: si al final sobra alguna palabra (un
actor que no está en el título), se dice «Sin resultados» y se sugiere probar con
menos palabras. Antes se devolvían las fichas de la última prueba y salían
títulos que no tenían nada que ver.

El coste máximo es de **cuatro peticiones** de cupo, y solo cuando las anteriores
no han dado nada; si se escribe el título tal cual, sigue costando una. Los
botones, la ficha y el resto del bot no cambian.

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
- **Aviso.** Trae **un único botón `🔥 ¡Lo quiero!`**, el de la release que
  cuenta el texto (la que hace saltar el aviso), aunque el lote traiga dos
  calidades del mismo día: la otra se pide desde **🔵 Ver ficha completa**. En
  una serie abre su menú de descargas; en una película encarga la release entera
  (si trae varios ficheros lo dice el menú) y al lado lleva **⚙️ Otras
  opciones**. Después, el de **🔵 Ver ficha completa · N releases** y, siempre el
  último, **🔗 Ver en Hispashare**.
- **🔵 Ver ficha completa.** Datos de la ficha, sinopsis recortada y **todas** las
  releases, cada una en un bloque esquemático: la cabecera en negrita (release,
  resolución, códecs y ripper) y, debajo, una línea con los capítulos en tramos
  (`T03E01-E08`), los ficheros y el tamaño, otra con los audios y otra con los
  subtítulos —cada idioma con su bandera, sin quitar el texto— y la fecha de
  publicación. Se pagina con `‹ 1/2 ›` respetando el límite de Telegram (1024
  en el pie de una foto, 4096 en un mensaje de texto). Su botón encarga **la
  release entera** y se llama como esa cabecera en negrita.
- **`/novedades` y `/buscar`.** Cada resultado lleva su botón (`1 · El
  apartamento`) que abre la ficha del bot, y desde la ficha **‹ Volver a la
  lista** repinta el índice en el mismo mensaje, sin volver a pedir nada. En
  `/buscar` el último botón es **🔎 Buscar otra**, que vuelve a abrir la
  ventanita (ver *Buscar sin teclear el comando*).

El orden es el de la publicación: el capítulo más nuevo (o la release más
reciente) primero, así que la release del aviso es el primer botón de la ficha.
El botón de la ficha lleva la cabecera de su release —calidad, códecs y ripper
(`WEB-DL 1080p · x264 / EAC3 · by Bryan_122`)— porque una ficha puede tener dos
releases con la misma calidad; si aun así coincidieran, el botón añade el
tamaño. En el aviso el botón es **`🔥 ¡Lo quiero!`** y solo dice el servicio y
los capítulos cuando el lote anuncia varias releases y hay que distinguirlas
(`🔥 ¡Lo quiero! · Sonarr · T03 · …`).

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
3. Si no aparece (indexer lento, release retirada) o viene rechazada, lo dice.
   Si mularr aún no la anuncia, fabrica el magnet con el elink y lo empuja con
   `/release/push`. Y si el \*arr **no sabe leer el nombre** —`Unable to parse`,
   `Unknown Quality`, `Unknown Movie. Unable to match`—, si **lo lee en otro
   idioma** (`Spanish is wanted, but found English`) o si **no llega al mínimo
   de formatos** del perfil —lo normal con los nombres de hispashare (tildes,
   sin año, `HD720`, `Micro4K`…)—, repite el push con el título limpio y, por
   último, con el de la ficha: `Título Año` delante y, detrás, **lo que ya traía
   el nombre** (`Ahora.y.siempre.1934.(Spanish.English.Subs).BDRip.1080p.
   x264-AC3`). La cola no es adorno: Radarr y Sonarr sacan del propio nombre el
   idioma —si no lo dice dan por hecho **inglés**, y un perfil en castellano
   tira la release con `Spanish is wanted, but found English`— y los tokens de
   los formatos personalizados (`Spanish.Subs`, `x264`), que el perfil exige con
   una puntuación mínima: un nombre inventado de cero saca 0 y no vale
   (`Custom Formats have score 0 below ... minimum 4`). El principio («Título
   Año») se compone con **todos** los nombres con los que el \*arr conoce la
   ficha —el principal, el original y los alternativos—, porque Radarr y Sonarr
   casan la release empujada con la biblioteca por ahí: el de `/movie/lookup`
   puede venir en otro idioma que el que tiene la ficha dada de alta y entonces
   no casa nunca. Un `400 Unable to parse` de un título no corta la cascada (ese
   nombre no hay quien lo lea; el siguiente puede valer). Solo cambia el nombre
   que se le manda: el magnet sigue llevando el elink de verdad, así que se
   descarga el fichero avisado. Si el perfil de calidad rechaza esa calidad (por
   ejemplo un perfil de 1080p con una release `WEBDL-2160p`), el mensaje dice
   cuál es y no se insiste; y si lo que dice es `Existing file meets cutoff`, el
   mensaje lo cuenta así («ya lo tienes a esa calidad») en vez de hablar de
   nombres: los rechazos se ordenan por importancia antes de recortarlos, que si
   no el idioma o los formatos tapaban el motivo bueno. Y si al final no entra
   nada, cae a `MoviesSearch` / `SeasonSearch` / `SeriesSearch`. En series, si
   esa temporada ya está completa, no busca nada.

El mensaje de respuesta siempre cuenta qué ha pasado: añadida, ya estaba,
temporada puesta en seguimiento, release rechazada con el motivo…

---

## El menú de descargas

El botón `🔥 ¡Lo quiero!` de una serie y `⚙️ Otras opciones` de una película
abren **el mismo menú**, el de su release, que es lo que de verdad se decide:
una temporada son ocho capítulos, no uno.

- **🎯 Capturar la release.** En una serie dice cuántos ficheros trae (`N
  ficheros`). Encarga todos los ficheros de la release con una sola alta y una
  sola consulta de releases. En una película es lo mismo que hace el `🔥` del
  aviso, y sirve para pulsarlo desde la ficha. Si trae más de cuatro ficheros o
  pasa de 10 GB pregunta antes.
- **🆕 Últimos N capítulos.** Los `ULTIMOS_CAPITULOS` más recientes (temporada y
  capítulo más altos primero), uno por capítulo: si la release trae el REPACK y
  el original del mismo episodio, se queda el que va delante. Los que Sonarr ya
  tiene en disco se saltan y el mensaje lo dice.
- **📺 Elegir capítulo.** Rejilla de dos botones por fila, doce por página, con
  `‹ n/m ›` para moverse; cada botón encarga ese fichero y nada más. Los
  capítulos van por temporada y número, no por fecha de publicación.
- **📺 Monitorizar T03 con Sonarr** (en una película, **🎬 Monitorizar con
  Radarr**). Da de alta la temporada y sus capítulos sin encargar nada: irá
  bajando lo que se anuncie.
- **📺 Monitorizar la serie completa con Sonarr.** Igual, pero todas las
  temporadas. Si la ficha trae más de tres, pregunta antes: un botón no debería
  meter cientos de capítulos en seguimiento sin decirlo.

**↩️ Volver a la notificación** (o **‹ Volver a la ficha** si el menú se abrió
desde la ficha) repinta lo anterior en el mismo mensaje, sin pedir nada a la
API. Los callbacks llevan `r|s` (Radarr/Sonarr), una letra de modo —`g` release
entera, `u` últimos, `a` temporada, `t` serie completa— y el hash del fichero;
los botones que ya están mandados (`r:`, `rg:`, `s:`) se siguen entendiendo
igual.

---

## Los comentarios de la web (no se leen)

La API del token **no expone los comentarios**. Su `/openapi.json` —público,
200 sin credenciales— declara solo tres rutas: `/health`, `/titles` y
`/titles/imdb/{imdb_id}`. Los dos esquemas de respuesta, `TitleSummary` y
`Release`, no traen ningún campo de comentarios, y `/comments`,
`/titles/{id}/comments` y compañía responden 404. Tampoco hay un
`include=comments`: `/titles` solo acepta `q`, `sort_by`, `sort_order` y
`cursor`.

La web sí los tiene, pero por un AJAX suyo, encontrado en `inc/hs.js`
(`CommentsShow`):

```text
GET https://www.hispashare.org/ajax/comments_show.php?title_id=483&all=1
```

- **Sin sesión.** Responde 200 con la misma sesión `curl_cffi` del bot, sin
  cookies ni credenciales.
- **Sin cupo.** No lleva `Authorization` ni devuelve `ratelimit-*`, así que no
  gasta las 250 peticiones/hora del token: es tráfico a la web.
- **Todo de golpe.** `all=1` devuelve todos los comentarios en un HTML (Pulp
  Fiction: 14 en 22 KB); `all=0`, solo el primero y el botón «Mostrar todos».
  No pagina.
- `title_id` es el `id` de `/titles`. Vienen por fecha descendente, con autor
  (y su gravatar), fecha `(dd/mm/aaaa)`, votos `+N` y el texto con `<br />`,
  `<b>` y `<a>`. Son planos: no hay respuestas anidadas.
- Una ficha sin comentarios dice «No hay comentarios» y trae un comentario
  plantilla del *Administrador* con `COMMENT_-1`, que no es de nadie.

**El bot no los lee, y no es un olvido:** es HTML de una maquetación que no
está documentada ni prometida —si cambia, deja de funcionar sin avisar—; y el
texto es de usuarios, así que habría que limpiarlo y escaparlo antes de
mandarlo a Telegram. Si algún día se integra, el sitio natural es un botón de
la ficha; y como en el pie de una foto solo caben 1024 caracteres, iría en un
mensaje aparte, paginado y con los comentarios recortados.

---

## Pruebas

Los scripts de `pruebas\` comprueban los callbacks, los teclados y el modelo de
releases **sin hablar con Telegram, con la API ni con el \*arr**: las fichas se
construyen a mano y `anadir_serie`, `anadir_pelicula`, `_en_cola` y `ya_tengo`
se sustituyen por dobles que apuntan lo que reciben. No hacen falta tokens ni
conexión.

```bat
python pruebas\prueba_callbacks.py
python pruebas\prueba_entregas.py
python pruebas\prueba_serie.py
python pruebas\prueba_capturar.py
python pruebas\prueba_busqueda.py
```

Cada comprobación imprime una línea (`OK` / `FALLO`) y el script termina con
`Todo OK` y código de salida 0, o con la lista de fallos y código 1 (así que
vale tal cual en un `if errorlevel 1`). Se pueden lanzar desde cualquier
directorio: cada uno calcula la raíz del proyecto desde su propia ruta.

| Script | Qué cubre |
| --- | --- |
| `prueba_callbacks.py` | `cb_ficha` y `cb_anadir`, paginación de la ficha y que todo `callback_data` cabe en 64 bytes. |
| `prueba_entregas.py` | Agrupación de ficheros en releases, el texto de la ficha, el reenvío del último aviso al arrancar y los rechazos del \*arr (motivo traducido y ordenado por importancia —idioma y formatos incluidos— y títulos de rescate que conservan la cola del nombre, con los nombres de la ficha y sin que un `400` corte la cascada). |
| `prueba_serie.py` | `Titulo.es_serie`: Radarr o Sonarr, temporada del alta y anotación del añadido. |
| `prueba_capturar.py` | El menú de descargas: release entera, últimos N, elegir capítulo, solo alta, el `🔥` del aviso y la ayuda. |
| `prueba_busqueda.py` | La búsqueda sin comando: `/buscar` a secas abre la ventanita (`ForceReply`), el texto suelto busca (y en un grupo solo si responde al bot), los resultados llevan «Buscar otra» y la ayuda lo cuenta. Además, la búsqueda tolerante con una API de mentira: sin comas, con la coma pegada, con la coma de la lista puesta a mano, sin tildes y con el orden cambiado; que no devuelva fichas que no encajan y que no gaste más de cuatro peticiones. Sin red: `hispashare.buscar` y `hispashare._peticion` se sustituyen por dobles. |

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
| `pruebas/` | Los cinco scripts de prueba (ver *Pruebas*). |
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

