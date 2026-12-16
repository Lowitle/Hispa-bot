# -*- coding: utf-8 -*-
"""Prueba del modelo de releases y de la entrega a los *arr.

Ficheros -> releases (`hispashare.releases`), el aviso del reenvio al arrancar
y los rechazos de Radarr/Sonarr: como se traducen y con que titulo se reintenta
el push cuando el *arr no sabe leer el nombre del fichero.
"""
import asyncio
import os
import sys
import tempfile
import types

# la raiz del proyecto es la carpeta de arriba: asi el script vale desde
# cualquier directorio y en cualquier maquina
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# una base de usar y tirar: estas pruebas no deben tocar la del bot
RUTA_BD = os.path.join(tempfile.gettempdir(), "hispabot_prueba_entregas.db")
os.environ["BASE_DATOS"] = RUTA_BD

import almacen                                                          # noqa: E402
import bot
import arr
import formato
import hispashare
import novedades

almacen.iniciar()

fallos = []


def revisar(condicion, texto):
    print(("  OK   " if condicion else "  FALLO") + "  " + texto)
    if not condicion:
        fallos.append(texto)


def fichero(numero, temporada, episodio, info="WEB-DL 1080p", video="x265",
            audio="EAC3", ripper="LWTL", fecha="2026-01-05T16:49:45.000Z",
            tamano=1_000_000_000, idiomas=("Castellano", "Inglés"),
            repack=False):
    """Un fichero como los de la ficha de los anillos, sin llamar a la API."""
    nombre = (f"El.señor.de.los.anillos.Los.anillos.de.poder.{temporada:02d}x"
              f"{episodio:02d}.Capitulo{episodio}"
              + (".REPACK" if repack else "")
              + f".WEB-DL.{info.split()[-1]}.by.{ripper}.(hispashare.org).mkv")
    hash_fichero = f"{numero:032x}"
    return hispashare.Fichero(
        hash=hash_fichero, fichero=nombre, tamano=tamano,
        elink=f"ed2k://|file|{nombre}|{tamano}|{hash_fichero}|/",
        info=info, formato="mkv", video=video, audio=audio,
        idiomas=tuple(idiomas), fecha=hispashare._fecha(fecha),
        temporada=temporada, episodios=(episodio,),
        resolucion=hispashare.resolucion(info),
        fuente=info.split()[0], ripper=ripper)


def serie_de_prueba() -> hispashare.Titulo:
    """4 versiones de una serie: T1, T2 y T3 de LWTL x265 y T3 de Bryan x264."""
    ficheros = []
    numero = 1
    for temporada in (1, 2, 3):
        for episodio in range(1, 9):
            ficheros.append(fichero(numero, temporada, episodio))
            numero += 1
    for episodio in range(1, 9):
        ficheros.append(fichero(numero, 3, episodio, video="x264",
                                ripper="Bryan_122", tamano=5_000_000_000))
        numero += 1
    # un REPACK del 3x01 de LWTL, que llega despues: sustituye al original
    ficheros.append(fichero(999, 3, 1, repack=True,
                            fecha="2026-11-26T12:40:11.000Z"))
    return hispashare.Titulo(
        id=37777, imdb_id="tt7631058", nota=6.9,
        nombre="El señor de los anillos: Los anillos de poder (Temporadas 1-2-3)",
        original="The Lord of the Rings: The Rings of Power", sinopsis="Una serie.",
        directores=("J. A. Bayona",), generos=("Fantasía",), anyo=2022,
        tipo="series", cover="", actualizado=hispashare._fecha("2026-11-26T12:40:11Z"),
        ficheros=tuple(ficheros))

print("1) Agrupacion de la ficha de los anillos (33 ficheros, 4 releases)")
serie = serie_de_prueba()
releases = hispashare.releases(serie.ficheros)
revisar(len(serie.ficheros) == 33, f"{len(serie.ficheros)} ficheros de partida")
revisar(len(releases) == 4, f"{len(releases)} releases: "
        f"{[(v.temporada, v.video, v.ripper, v.total) for v in releases]}")
revisar(sum(v.total for v in releases) == 32,
        "el REPACK sustituye al original (32 ficheros, sin duplicar el 3x01)")

lwtl3 = next(v for v in releases if v.temporada == 3 and v.video == "x265")
revisar(lwtl3.total == 8, f"T3 de LWTL con {lwtl3.total} capitulos")
revisar([f.episodios for f in lwtl3.ficheros] == [(n,) for n in range(1, 9)],
        "un fichero por capitulo, ordenados")
revisar(any(f.hash == f"{999:032x}" for f in lwtl3.ficheros),
        "el 3x01 que queda es el REPACK")
revisar(lwtl3.tamano == sum(f.tamano for f in lwtl3.ficheros),
        f"tamaño de la release = suma de sus ficheros ({lwtl3.tamano})")
revisar(lwtl3.idiomas == ("Castellano", "Inglés"), f"idiomas: {lwtl3.idiomas}")
revisar(formato.episodios(lwtl3.capitulos) == "T03E01-E08",
        f"capitulos comprimidos: {formato.episodios(lwtl3.capitulos)}")

print("\n2) Orden de la ficha y textos")
ordenadas = novedades.orden_ficha(releases)
revisar([(v.temporada, v.video) for v in ordenadas]
        == [(3, "x265"), (3, "x264"), (2, "x265"), (1, "x265")],
        f"orden: {[(v.temporada, v.video, v.ripper) for v in ordenadas]}")
paginas = formato.ficha_completa(serie, ordenadas, "", limite=formato.LIMITE_TEXTO)
texto = "\n".join(t for t, _ in paginas)
revisar("4 releases" in texto, "el contador dice 4 releases, no 33 ficheros")
revisar("8 ficheros" in texto, "cada release dice cuantos ficheros la forman")
revisar("T03E01-E08" in texto, "los capitulos van en tramos")
revisar(all(len(t) <= formato.LIMITE_TEXTO for t, _ in paginas),
        f"{len(paginas)} pagina(s) dentro del limite")

print("\n3) Botones: uno por release, con la release entera detras")
kb = bot._teclado_ficha(serie, ordenadas, 0, len(paginas))
filas = [[b.text for b in fila] for fila in kb.inline_keyboard]
print("     " + "\n     ".join(str(fila) for fila in filas))
anadir = [b for fila in kb.inline_keyboard for b in fila
          if (b.callback_data or "").startswith("sg:")]
revisar(len(anadir) == 4, f"{len(anadir)} botones de release (no 32)")
revisar(all(len(b.callback_data.encode()) <= 64 for b in anadir),
        f"callbacks <= 64 bytes: {[b.callback_data for b in anadir]}")
revisar(anadir[0].text.startswith("➕ WEB-DL 1080p · x265 / EAC3 · by LWTL"),
        f"texto del boton, la cabecera de la release: {anadir[0].text!r}")
revisar(anadir[0].text != anadir[1].text,
        "las dos releases de T3 no se llaman igual "
        f"({anadir[0].text!r} vs {anadir[1].text!r})")
revisar(kb.inline_keyboard[-1][0].url == serie.enlace, "la web sigue al final")

print("\n3b) Un rango partido no se mete en el boton: se queda la temporada")
partida = hispashare.releases([fichero(1, 7, 1), fichero(2, 7, 3),
                               fichero(3, 7, 4)])[0]
texto_partido = bot._texto_quiero(serie, partida, varias=True)
revisar(formato.episodios(partida.capitulos) == "T07E01, T07E03-E04",
        f"tramos reales: {formato.episodios(partida.capitulos)}")
revisar(texto_partido == "🔥 ¡Lo quiero! · Sonarr · T07 · WEB-DL 1080p x265 · LWTL",
        f"boton corto: {texto_partido!r}")

print("\n4) _teclado agrupa por release; el aviso le pasa solo la del texto")
anunciadas = [f for f in serie.ficheros if f.temporada == 3 and f.video == "x265"][:3]
aviso = bot._teclado(serie, anunciadas, len(ordenadas))
textos = [b.text for fila in aviso.inline_keyboard for b in fila]
quiere = [t for t in textos if t.startswith("🔥")]
grupos = {release.hash if release else fichero.hash
          for fichero, release in bot._anunciados(serie, anunciadas)}
revisar(len(quiere) == len(grupos),
        f"un boton por release ({len(quiere)} botones para {len(anunciadas)} "
        f"episodios): {textos}")
revisar(len(quiere) < len(anunciadas),
        f"los capitulos de la misma release comparten boton: {quiere}")
revisar("🔵 Ver ficha completa · 4 releases" in textos, "y el de la ficha completa")



class FalsoMensaje:
    def __init__(self, texto="", chat=1, mensaje=10):
        self.text = texto
        self.caption = texto
        self.photo = ["foto"]
        self.chat_id = chat
        self.message_id = mensaje
        self.respuestas = []

    async def reply_text(self, texto, **kwargs):
        self.respuestas.append(texto)


class FalsaConsulta:
    def __init__(self, datos, mensaje):
        self.data = datos
        self.message = mensaje
        self.from_user = types.SimpleNamespace(id=1)
        self.avisos = []

    async def answer(self, texto=None, **kwargs):
        self.avisos.append(texto)


class FalsoUpdate:
    def __init__(self, consulta):
        self.callback_query = consulta
        self.effective_message = consulta.message


class FalsaApp:
    """Application de mentira: el bot apunta lo que manda, con su teclado."""

    def __init__(self):
        self.bot = self
        self.enviados = []

    async def send_message(self, chat_id, text, reply_markup=None, **kwargs):
        self.enviados.append((chat_id, text, reply_markup))
        return types.SimpleNamespace(message_id=len(self.enviados))

    async def send_photo(self, chat_id, photo, caption=None,
                         reply_markup=None, **kwargs):
        self.enviados.append((chat_id, caption, reply_markup))
        return types.SimpleNamespace(message_id=len(self.enviados))


async def quinta_prueba():
    print("\n5) cb_anadir con 'sg:' encarga los 8 capitulos de una vez")
    llamadas = {}
    original_serie = bot.arr.anadir_serie
    original_anotar = bot.almacen.anotar_anadido

    def falsa_serie(imdb_id, hash_fichero="", temporada=None, elink="",
                    cazar=None, extras=None, solo_alta=False, completa=False):
        llamadas.update(imdb_id=imdb_id, hash=hash_fichero, temporada=temporada,
                        elink=elink, extras=extras or [], solo_alta=solo_alta,
                        completa=completa)
        return "🎯 8 de 8 ficheros de la release en cola."

    bot.arr.anadir_serie = falsa_serie
    bot.almacen.anotar_anadido = lambda clave, chat=None: None
    bot._recordar(serie, "🎞️ Nuevos episodios: T03E01")
    try:
        callback = f"sg:{serie.id}:{lwtl3.hash}:3"
        mensaje = FalsoMensaje("ficha")
        await bot.cb_anadir(FalsoUpdate(FalsaConsulta(callback, mensaje)), None)
        revisar(llamadas.get("hash") == lwtl3.hash, "empieza por el fichero pulsado")
        revisar(llamadas.get("temporada") == 3, f"temporada {llamadas.get('temporada')}")
        revisar(llamadas.get("imdb_id") == serie.imdb_id, "imdb de la memoria")
        revisar(len(llamadas.get("extras") or []) == 7,
                f"{len(llamadas.get('extras') or [])} ficheros de propina")
        enviados = {llamadas.get("hash")} | {h for h, _ in llamadas.get("extras") or []}
        revisar(enviados == {f.hash for f in lwtl3.ficheros},
                "entre los dos van los 8 capitulos de la release")
        revisar(bool(mensaje.respuestas), f"contesta: {mensaje.respuestas}")
    finally:
        bot.arr.anadir_serie = original_serie
        bot.almacen.anotar_anadido = original_anotar


async def sexta_prueba():
    print("\n6) Último aviso: se apunta al enviarlo y se reenvía al arrancar")
    estado = {}
    originales = (bot.almacen.activos, bot.almacen.guardar,
                  bot.almacen.leer_estado, bot.almacen.fijar_estado,
                  bot._ficha_de, bot.ESPERA_ENVIO, bot.AVISO_REINICIO)
    bot.almacen.activos = lambda: [{"chat_id": 5, "nombre": "yo",
                                    "tipos": "movie,series,documentary",
                                    "resolucion_min": "", "max_gb": 0,
                                    "audio_es": 0, "activo": 1}]
    bot.almacen.guardar = lambda chat_id, **campos: {}
    bot.almacen.leer_estado = lambda clave, defecto=None: estado.get(clave, defecto)
    bot.almacen.fijar_estado = (lambda clave, valor:
                                estado.__setitem__(clave, str(valor)))
    bot.ESPERA_ENVIO = 0.0
    try:
        anunciado = lwtl3.ficheros[0]
        lote = {"titulo": serie, "etiqueta": "episodio", "detalle": "T03E01",
                "ficheros": [anunciado]}
        enviados = await bot._enviar_lote(FalsaApp(), lote)
        revisar(enviados == 1, f"el aviso normal sale ({enviados} envío(s))")
        guardado = bot._ultimo_aviso()
        revisar(guardado is not None and guardado["titulo"] == serie.id,
                f"queda apuntada la ficha: {guardado}")
        revisar(guardado is not None
                and guardado["ficheros"] == [anunciado.hash],
                "solo los ficheros del lote, no la ficha entera")
        revisar(guardado is not None and "T03E01" in guardado["cabecera"],
                f"con la línea de la novedad: {guardado['cabecera']!r}")

        async def ficha_de(title_id):
            return serie, ""

        bot._ficha_de = ficha_de
        app = FalsaApp()
        reenviado = await bot._saludo_arranque(app, "2 chat(s) con avisos.")
        revisar(reenviado, "al arrancar reenvía la última ficha")
        revisar(len(app.enviados) == 2,
                f"dos mensajes: el aviso y la ficha ({len(app.enviados)})")
        if len(app.enviados) == 2:
            (_, previo, _), (_, texto, teclado) = app.enviados
            revisar("Bot reiniciado" in previo and "2 chat(s)" in previo,
                    f"el primero avisa del reinicio: {previo!r}")
            revisar("Nuevos episodios" in texto,
                    "el segundo es la ficha reenviada, con su novedad")
            botones = [b.text for fila in teclado.inline_keyboard for b in fila]
            revisar(any(t.startswith("🔵 Ver ficha completa") for t in botones),
                    f"y lleva los botones nuevos: {botones}")
        revisar(bool(estado.get("ultimo_reenvio")),
                f"apunta la hora del reenvío: {estado.get('ultimo_reenvio')}")

        # un lote con dos calidades del mismo día: el aviso ofrece un solo
        # "¡Lo quiero!", el de la release que cuenta el texto; la otra se pide
        # desde "🔵 Ver ficha completa"
        releases = bot._releases_de_la_ficha(serie)
        primera, segunda = releases[0], releases[1]
        lote_doble = [primera.ficheros[0], segunda.ficheros[0]]
        app_doble = FalsaApp()
        enviados = await bot._avisar(app_doble, serie, lote_doble,
                                     "♻️ Nueva release")
        revisar(enviados == 1, f"el aviso de dos calidades sale ({enviados})")
        _, _, teclado_doble = app_doble.enviados[-1]
        fuegos = [b for fila in teclado_doble.inline_keyboard for b in fila
                  if b.text.startswith("🔥")]
        revisar(len(fuegos) == 1,
                f"un solo 🔥 en el aviso, no uno por calidad: "
                f"{[b.text for b in fuegos]}")
        revisar(fuegos and
                fuegos[0].callback_data.rsplit(":", 1)[-1] == lote_doble[0].hash,
                f"y es el de la release del texto: {fuegos[0].callback_data!r}")
        revisar(any(t.startswith("🔵 Ver ficha completa") for t in
                    [b.text for fila in teclado_doble.inline_keyboard
                     for b in fila]),
                "la otra calidad queda en Ver ficha completa")

        otra = FalsaApp()
        repetido = await bot._saludo_arranque(otra)
        revisar(not repetido and not otra.enviados,
                "un segundo arranque seguido no repite la ficha")

        bot.AVISO_REINICIO = False
        estado.pop("ultimo_reenvio", None)
        tercera = FalsaApp()
        revisar(not await bot._saludo_arranque(tercera) and not tercera.enviados,
                "con AVISO_REINICIO=0 no reenvía nada")
    finally:
        (bot.almacen.activos, bot.almacen.guardar,
         bot.almacen.leer_estado,
         bot.almacen.fijar_estado) = originales[:4]
        bot._ficha_de, bot.ESPERA_ENVIO, bot.AVISO_REINICIO = originales[4:]


def septima_prueba():
    print("\n7) Cuando el *arr no lee el nombre: motivo claro y título de rescate")
    # 1. el rechazo por perfil dice qué calidad sobra (el caso del aviso 4K
    # con un perfil de 1080p: "WEBDL-2160p is not wanted in profile")
    for rechazo, esperado in (
            ("WEBDL-2160p is not wanted in profile", "no admite WEBDL-2160p"),
            ("Unable to parse release", "no sabe leer el nombre"),
            ("Unknown Movie. Unable to match to correct movie", "no lo reconoce"),
            ("Unknown Quality", "no reconoce la calidad"),
            # el *arr saca el idioma del nombre y sin el da por hecho ingles
            ("Spanish is wanted, but found English",
             "el perfil pide castellano y la release viene en inglés"),
            ("Custom Formats  have score 0 below Movie's profile minimum 4",
             "mínimo de formatos del perfil")):
        motivo = arr._motivos({"rejections": [rechazo]})
        revisar(esperado in motivo, f"{rechazo!r} -> {motivo!r}")

    # con varios rechazos manda el que de verdad impide la descarga: el idioma y
    # los formatos solo dicen como ha leido el nombre, y tapaban lo importante
    varios = arr._motivos({"rejections": [
        "Custom Formats  have score 0 below Movie's profile minimum 4",
        "Spanish is wanted, but found English",
        "Existing file meets cutoff: WEB 1080p (WEBDL-1080p)"]})
    revisar(varios.startswith("ya lo tienes a esa calidad"),
            f"primero el motivo de verdad: {varios!r}")

    # 2. el titulo de rescate: sin tildes, con año y con la calidad del fichero
    elink = ("ed2k://|file|Terminator.Génesis.(Spanish.English.Subs).HD720."
             "x264-AC3.by.KaNyO.mkv|1000|" + "b" * 32 + "|/")
    rescate = arr.titulo_rescate("Terminator Génesis", 2015, elink)
    revisar(rescate == "Terminator.Genesis.2015.720p",
            f"título de rescate: {rescate!r}")
    revisar(arr._episodio_del_nombre(
        "ed2k://|file|Serie.(2019).(T03E07).HDTV.1080p.mkv|1|" + "c" * 32 + "|/")
        == "S03E07", "el S03E07 sale también de los nombres con T03E07")
    # la fuente se copia del nombre: sin ella el *arr da por hecho HDTV, y con
    # la cola se copian tambien los idiomas y los tokens de los formatos
    bdrip = arr.titulo_rescate(
        "Terminator Génesis", 2015,
        "ed2k://|file|Terminator.Genesis.(2015).BDrip.1080p.x264.mkv|1|"
        + "d" * 32 + "|/")
    revisar(bdrip == "Terminator.Genesis.2015.BDrip.1080p.x264",
            f"con BDrip la calidad no se pierde: {bdrip!r}")
    # el nombre que Radarr no casaba: "(Henry.Hathaway,1934)" mete el director
    # con el año, y asi contesta "Unknown Movie". Delante la ficha y su año,
    # detras lo que traia el nombre: idiomas y calidad, que es de donde saca el
    # idioma (sin el, da por hecho ingles) y los formatos del perfil
    ahora = arr.titulo_rescate(
        "Ahora y siempre", 1934,
        "ed2k://|file|Ahora.y.siempre.(Henry.Hathaway,1934).(Spanish.English."
        "Subs).BDRip.1080p.x264-AC3.by.Marc27.(hispashare.com).mkv|1|"
        + "f" * 32 + "|/")
    revisar(ahora == ("Ahora.y.siempre.1934.Spanish.English.Subs.BDRip.1080p."
                      "x264-AC3"),
            f"ficha y año delante, idiomas y calidad detras: {ahora!r}")
    web = arr.titulo_rescate(
        "Serie X", 2019,
        "ed2k://|file|Serie.X.(2019).3x12.WEB-DL.1080p.mkv|1|" + "e" * 32 + "|/",
        arr._episodio_del_nombre(
            "ed2k://|file|Serie.X.(2019).3x12.WEB-DL.1080p.mkv|1|"
            + "e" * 32 + "|/"))
    revisar(web == "Serie.X.2019.S03E12.WEB-DL.1080p",
            f"y con WEB-DL y episodio: {web!r}")

    # 3. el push prueba títulos hasta que el *arr lo entiende (sin red: un
    # doble que apunta los títulos y contesta lo que se le diga)
    class ArFalso(arr.Servicio):
        nombre = "radarr"

        def __init__(self, respuestas):
            super().__init__()
            self.titulos = []
            self.respuestas = list(respuestas)

        def indexer_torznab(self):
            return None

        def _push(self, cuerpo):
            self.titulos.append(cuerpo["title"])
            respuesta = self.respuestas.pop(0)
            if isinstance(respuesta, Exception):
                raise respuesta        # el 400 de "Unable to parse"
            return respuesta

    falso = ArFalso([{"rejections": ["Unable to parse release"]},
                     {"approved": True, "title": "rescate"}])
    decision = falso.empujar("b" * 32, elink, rescates=[rescate])
    revisar(decision.get("approved"), "la cascada acaba encargando la release")
    revisar(len(falso.titulos) == 2,
            f"dos intentos: el del fichero y su versión limpia ({falso.titulos})")
    revisar(falso.titulos[0] != falso.titulos[1],
            "el segundo título no repite el primero")

    falso = ArFalso([{"rejections": ["Unable to parse release"]},
                     {"rejections": ["Unknown Quality"]},
                     {"approved": True}])
    falso.empujar("b" * 32, elink, rescates=[rescate])
    revisar(falso.titulos[-1] == rescate,
            f"y si tampoco, prueba el de la ficha: {falso.titulos}")

    falso = ArFalso([{"rejections": ["WEBDL-2160p is not wanted in profile"]}])
    falso.empujar("b" * 32, elink, rescates=[rescate])
    revisar(len(falso.titulos) == 1,
            "si el perfil la rechaza no se insiste con más nombres")

    # un 400 ("Unable to parse") no corta la cascada: ese nombre no hay quien
    # lo lea, pero el de la ficha sí
    falso = ArFalso([arr.ErrorArr("Radarr: Unable to parse"),
                     {"approved": True, "title": "Hellboy 2024"}])
    decision = falso.empujar("b" * 32, elink, rescates=["Hellboy.2024.720p"])
    revisar(decision.get("approved") and len(falso.titulos) == 2,
            f"tras un 400 se sigue probando: {falso.titulos}")

    # y lo mismo con el idioma y los formatos, que tambien se leen del nombre:
    # el nombre sin idiomas es "English" para Radarr y el rescate, que los trae,
    # pasa el perfil
    falso = ArFalso([
        {"rejections": ["Spanish is wanted, but found English"]},
        {"rejections": ["Custom Formats  have score 0 below Movie's profile "
                        "minimum 4"]},
        {"approved": True}])
    decision = falso.empujar("b" * 32, elink, rescates=[rescate])
    revisar(decision.get("approved") and falso.titulos[-1] == rescate,
            f"idioma y formatos se reintentan con el rescate: {falso.titulos}")

    # y si no hay ningún título que valga, el mensaje es el del *arr
    class ArQueFalla(arr.Servicio):
        nombre = "radarr"

        def indexer_torznab(self):
            return None

        def _push(self, cuerpo):
            raise arr.ErrorArr("Radarr: Unable to parse")

    try:
        ArQueFalla().empujar("b" * 32, elink, rescates=[])
        revisar(False, "sin ningún título que valga tenía que fallar")
    except arr.ErrorArr as error:
        revisar("Unable to parse" in str(error),
                f"se cuenta el 400 tal cual: {error}")
    revisar(arr._motivo_de_error(arr.ErrorArr("Radarr: Unable to parse"))
            == "no sabe leer el nombre del fichero",
            "y ese 400 se le cuenta al usuario en castellano")

    # 4. _en_cola: una release que el *arr tiene en el índice pero no sabe
    # leer no se coge (daría el mismo rechazo): se empuja con el rescate
    class ColaFalsa:
        titulo = "Radarr"

        def __init__(self):
            self.cogidas = []
            self.empujes = []

        def coger(self, release):
            self.cogidas.append(release.get("title"))

        def empujar(self, hash_fichero, elink, fecha=None, titulo="",
                    rescates=()):
            self.empujes.append(list(rescates))
            return {"approved": True, "title": list(rescates)[-1]}

    ilegible = [{"guid": "b" * 32, "title": "Terminator.Génesis.(Spanish)",
                 "rejected": True, "rejections": ["Unable to parse release"]}]
    cola = ColaFalsa()
    lineas = arr._en_cola(cola, ilegible, [("b" * 32, elink)],
                          rescates=[rescate])
    revisar(not cola.cogidas and cola.empujes == [[rescate]],
            f"no se coge la ilegible y se empuja el rescate: {cola.empujes}")
    revisar(any(linea.startswith("🎯") for linea in lineas),
            f"y el mensaje dice que la está bajando: {lineas}")

    # con el perfil en contra no hay nada que empujar: se cuenta el motivo
    perfil = [{"guid": "b" * 32, "title": "Terminator.5.Genesis.Micro4K",
               "rejected": True,
               "rejections": ["WEBDL-2160p is not wanted in profile"]}]
    cola = ColaFalsa()
    lineas = arr._en_cola(cola, perfil, [("b" * 32, elink)],
                          rescates=[rescate])
    revisar(not cola.cogidas and not cola.empujes,
            "el rechazo del perfil no se reintenta a lo tonto")
    revisar(any("WEBDL-2160p" in linea for linea in lineas),
            f"y el mensaje nombra la calidad: {lineas}")

    # una release que sí se puede coger no se empuja
    buena = [{"guid": "b" * 32, "title": "Terminator.5.Genesis.BDrip.1080p",
              "rejected": False, "rejections": []}]
    cola = ColaFalsa()
    lineas = arr._en_cola(cola, buena, [("b" * 32, elink)], rescates=[rescate])
    revisar(cola.cogidas == [buena[0]["title"]] and not cola.empujes,
            f"la que el *arr ve bien se coge tal cual: {cola.cogidas}")
    revisar(any("BDrip" in linea for linea in lineas),
            f"con su nombre en el mensaje: {lineas}")

    # 5. el rescate se compone con TODOS los títulos con los que el *arr ve la
    # ficha (el principal, el original y los alternativos), no con el del
    # lookup: si se da de alta en un idioma y luego cambia, el push no casa y
    # contesta "Unknown Movie. Unable to match to existing movie in Library"
    elink_bdrip = ("ed2k://|file|Hellboy.El.hombre.retorcido.(2024)."
                   "(Spanish.English.Subs).BDRip.1080p.x264-EAC3.by.xusman."
                   "(nocturniap2p).mkv|2433248067|" + "1" * 32 + "|/")
    rescates = arr._rescates_de_ficha(
        ({"title": "Hellboy: El hombre retorcido",
          "originalTitle": "Hellboy: The Crooked Man",
          "alternativeTitles": [{"title": "Hellboy: El hombre retorcido"},
                                {"title": "Hellboy y el hombre torcido"}]},
         {"title": "Hellboy: The Crooked Man"}),
        2024, elink_bdrip)
    revisar(rescates[0].startswith("Hellboy.El.hombre.retorcido.2024."),
            f"primero el título de la ficha: {rescates}")
    revisar("Spanish.English.Subs.BDRip.1080p.x264-EAC3" in rescates[0],
            f"con los idiomas y la calidad del fichero detrás: {rescates[0]}")
    revisar(any(r.startswith("Hellboy.The.Crooked.Man.2024.") for r in rescates),
            f"también el original, que es por donde busca Radarr: {rescates}")
    revisar(any(r.startswith("Hellboy.y.el.hombre.torcido.2024.") for r in rescates),
            f"y los alternativos: {rescates}")
    revisar(len(rescates) == len(set(rescates)),
            f"sin repetir ninguno: {rescates}")
    revisar(arr._rescates_de_ficha(
        ({"title": "Serie X", "originalTitle": "Series X"},), 2019,
        "ed2k://|file|Serie.X.(2019).3x12.WEB-DL.1080p.mkv|1|" + "e" * 32 + "|/",
        "S03E12") == ["Serie.X.2019.S03E12.WEB-DL.1080p",
                      "Series.X.2019.S03E12.WEB-DL.1080p"],
        "en series el episodio va en cada título de rescate")
    revisar(arr._rescates_de_ficha((None, {}, {"title": ""}), 2024,
                                   elink_bdrip) == [],
            "sin ficha ni títulos no se inventa nada")


asyncio.run(quinta_prueba())
asyncio.run(sexta_prueba())
septima_prueba()
if os.path.exists(RUTA_BD):
    os.remove(RUTA_BD)
print()
if fallos:
    print(f"FALLOS ({len(fallos)}):")
    for fallo in fallos:
        print(" -", fallo)
    sys.exit(1)
print("Todo OK")
