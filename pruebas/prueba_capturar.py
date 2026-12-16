# -*- coding: utf-8 -*-
"""Prueba del menu de descargas de una release: ultimos, elegir capitulo y solo alta.

Comprueba los caminos que abre el boton `🔥 ¡Lo quiero!` sin tocar la API ni el
*arr: las fichas se construyen a mano y `anadir_serie`, `anadir_pelicula` y
`ya_tengo` se sustituyen por dobles que apuntan lo que reciben.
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
RUTA_BD = os.path.join(tempfile.gettempdir(), "hispabot_prueba_capturar.db")
os.environ["BASE_DATOS"] = RUTA_BD

import almacen                                                          # noqa: E402
import bot
import formato
import hispashare

almacen.iniciar()

fallos = []


def revisar(condicion, texto):
    print(("  OK   " if condicion else "  FALLO") + "  " + texto)
    if not condicion:
        fallos.append(texto)


def fichero(numero, temporada, episodio, info="WEB-DL 1080p", video="x265",
            ripper="LWTL", fecha="2026-01-05T16:49:45.000Z",
            tamano=1_000_000_000, titulo="Serie.de.prueba"):
    """Un fichero como los de la web, sin llamar a la API."""
    if temporada:
        nombre = (f"{titulo}.{temporada:02d}x{episodio:02d}.Capitulo{episodio}"
                  f".WEB-DL.1080p.by.{ripper}.(hispashare.org).mkv")
    else:
        nombre = f"{titulo}.1080p.by.{ripper}.(hispashare.org).mkv"
    hash_fichero = f"{numero:032x}"
    return hispashare.Fichero(
        hash=hash_fichero, fichero=nombre, tamano=tamano,
        elink=f"ed2k://|file|{nombre}|{tamano}|{hash_fichero}|/",
        info=info, formato="mkv", video=video, audio="EAC3",
        idiomas=("Castellano",), fecha=hispashare._fecha(fecha),
        temporada=temporada, episodios=(episodio,) if temporada else (),
        resolucion=hispashare.resolucion(info),
        fuente=info.split()[0], ripper=ripper)


def ficha(temporadas=3, por_temporada=8, title_id=900, tipo="series",
          nombre="Serie de prueba (Temporadas 1-3)", anyo=2022,
          imdb_id="tt1111111"):
    """Una ficha con `temporadas` temporadas de `por_temporada` capitulos."""
    ficheros = []
    numero = 1
    for temporada in range(1, temporadas + 1):
        for episodio in range(1, por_temporada + 1):
            fecha = (f"2026-{temporada:02d}-{min(episodio, 28):02d}"
                     "T16:49:45.000Z")
            ficheros.append(fichero(numero, temporada, episodio, fecha=fecha))
            numero += 1
    return hispashare.Titulo(
        id=title_id, imdb_id=imdb_id, nota=7.1, nombre=nombre,
        original="Test Show", sinopsis="Una serie de prueba.",
        directores=("Alguien",), generos=("Drama",), anyo=anyo, tipo=tipo,
        cover="", actualizado=hispashare._fecha("2026-11-26T12:40:11Z"),
        ficheros=tuple(ficheros))


def pelicula():
    """Una pelicula con una sola release y un solo fichero."""
    datos = fichero(1, None, 0, info="BDRip 1080p", ripper="Gambor",
                    titulo="Pelicula.de.prueba.2024")
    return hispashare.Titulo(
        id=901, imdb_id="tt2222222", nota=7.5, nombre="Película de prueba (2024)",
        original="Test Movie", sinopsis="Una pelicula.", directores=("Otra",),
        generos=("Acción",), anyo=2024, tipo="movie", cover="",
        actualizado=hispashare._fecha("2026-11-20T10:00:00Z"),
        ficheros=(datos,))


def pelicula_doble():
    """Una pelicula cuya release trae dos ficheros (dos elinks)."""
    uno = fichero(11, None, 0, info="BDRip 1080p", ripper="Gambor",
                  titulo="Pelicula.doble.2023.part1")
    dos = fichero(12, None, 0, info="BDRip 1080p", ripper="Gambor",
                  titulo="Pelicula.doble.2023.part2")
    return hispashare.Titulo(
        id=904, imdb_id="tt3333333", nota=6.9, nombre="Película doble (2023)",
        original="Test Double", sinopsis="Una pelicula en dos ficheros.",
        directores=("Otra",), generos=("Drama",), anyo=2023, tipo="movie",
        cover="", actualizado=hispashare._fecha("2026-11-22T10:00:00Z"),
        ficheros=(uno, dos))


def release_de(titulo, temporada):
    """La release agrupada de esa temporada (la primera que salga)."""
    return next(v for v in bot._releases_de_la_ficha(titulo)
                if v.temporada == temporada)


def botones(teclado):
    """[(texto, callback)] de un teclado, en orden y por filas."""
    return [(b.text, b.callback_data or b.url or "")
            for fila in teclado.inline_keyboard for b in fila]


def callback_de(teclado, empieza):
    """El callback del primer boton cuyo texto empieza por ahi (o '')."""
    for texto, datos in botones(teclado):
        if texto.startswith(empieza):
            return datos
    return ""


class FalsoMensaje:
    def __init__(self, texto="", chat=1, mensaje=10, foto=True):
        self.text = texto
        self.caption = texto
        self.photo = ["foto"] if foto else None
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
        self.editado = None
        self.teclado = None

    async def answer(self, texto=None, **kwargs):
        self.avisos.append(texto)

    async def edit_message_caption(self, caption=None, **kwargs):
        self.editado = ("pie", caption)
        self.teclado = kwargs.get("reply_markup")

    async def edit_message_text(self, text=None, **kwargs):
        self.editado = ("texto", text)
        self.teclado = kwargs.get("reply_markup")


class FalsoUpdate:
    def __init__(self, consulta):
        self.callback_query = consulta
        self.effective_message = consulta.message


serie = ficha()
r3 = release_de(serie, 3)
print(f"1) Submenu de la T3 ({r3.total} ficheros) de {serie.nombre_base}")
bot._recordar(serie, "🎞️ Nuevos episodios: T03E01")
teclado = bot._teclado_detalle(serie, r3, 0)
textos = [texto for texto, _ in botones(teclado)]
print(f"   orden de la release T3: {[f.episodios for f in r3.ficheros]}")
for esperado in ("🎯 Capturar la release (8 ficheros)", "🆕 Últimos 3 capítulos",
                 "📺 Elegir capítulo",
                 "📺 Monitorizar T03 con Sonarr",
                 "📺 Monitorizar la serie completa con Sonarr",
                 "‹ Volver a la ficha", "🔗 Ver en Hispashare"):
    revisar(esperado in textos, f"esta '{esperado}'")
revisar(callback_de(teclado, "🎯").startswith("q:"),
        f"capturar 8 ficheros pregunta antes: {callback_de(teclado, '🎯')}")
revisar(callback_de(teclado, "🆕") == f"su:{serie.id}:{r3.hash}:3",
        f"ultimos = 'su:' con la temporada: {callback_de(teclado, '🆕')}")
revisar(callback_de(teclado, "📺 Elegir capítulo")
        == f"p:{serie.id}:{r3.hash}:0:0",
        f"elegir capitulo = 'p:' con la pagina de la ficha: "
        f"{callback_de(teclado, '📺 Elegir capítulo')}")
revisar(callback_de(teclado, "📺 Monitorizar T03")
        == f"sa:{serie.id}:{r3.hash}:3",
        f"la temporada en seguimiento = 'sa:': "
        f"{callback_de(teclado, '📺 Monitorizar T03')}")
revisar(callback_de(teclado, "📺 Monitorizar la serie")
        == f"st:{serie.id}:{r3.hash}:3",
        f"3 temporadas es poco: 'st:' directo: "
        f"{callback_de(teclado, '📺 Monitorizar la serie')}")
revisar(all(len(datos) <= 64 for _, datos in botones(teclado) if ":" in datos),
        "todos los callbacks caben en 64 bytes")

print("\n2) Una serie larga pregunta antes de seguirla entera")
larga = ficha(temporadas=5, por_temporada=8, title_id=902,
              nombre="Serie larga (Temporadas 1-5)")
bot._recordar(larga, "🎞️ Nuevos episodios: T05E01")
teclado_larga = bot._teclado_detalle(larga, release_de(larga, 5), 0)
revisar(callback_de(teclado_larga,
                    "📺 Monitorizar la serie").startswith("qt:"),
        "5 temporadas: pregunta antes "
        f"({callback_de(teclado_larga, '📺 Monitorizar la serie')})")

print("\n3) Una pelicula: capturarla o dejarla en seguimiento, sin capitulos")
peli = pelicula()
bot._recordar(peli, "🎬 Película de prueba (2024)")
r_peli = bot._releases_de_la_ficha(peli)[0]
teclado_peli = bot._teclado_detalle(peli, r_peli, 0)
textos_peli = [texto for texto, _ in botones(teclado_peli)]
revisar("🎯 Capturar la release" in textos_peli, f"capturar: {textos_peli}")
revisar(callback_de(teclado_peli, "🎯") == f"rg:{peli.id}:{r_peli.hash}",
        f"un solo fichero: encarga directo: {callback_de(teclado_peli, '🎯')}")
revisar("🎬 Monitorizar con Radarr" in textos_peli,
        "el alta en Radarr sin descargar")
revisar(callback_de(teclado_peli, "🎬") == f"rt:{peli.id}:{r_peli.hash}",
        f"alta = 'rt:': {callback_de(teclado_peli, '🎬')}")
revisar(not any(texto.startswith(("🆕", "📺")) for texto in textos_peli),
        "nada de ultimos ni de elegir capitulo en una pelicula")

print("\n3b) En una pelicula el 🔥 del aviso captura la release; en una serie, abre el menu")
aviso_peli = bot._teclado(peli, list(peli.ficheros))
datos_peli = [datos for texto, datos in botones(aviso_peli)
              if texto.startswith("🔥")]
revisar(datos_peli and all(d.startswith("rg:") for d in datos_peli),
        f"el 🔥 de Radarr pide la release entera: {datos_peli}")
aviso_serie = bot._teclado(serie, [r3.ficheros[0]],
                           len(bot._releases_de_la_ficha(serie)))
datos_serie = [datos for texto, datos in botones(aviso_serie)
               if texto.startswith("🔥")]
revisar(datos_serie == [f"d:{serie.id}:{r3.ficheros[0].hash}"],
        f"el 🔥 de Sonarr abre el submenu: {datos_serie}")
doble_aviso = pelicula_doble()
aviso_doble = bot._teclado(doble_aviso, list(doble_aviso.ficheros))
filas_doble = [b for fila in aviso_doble.inline_keyboard for b in fila
               if b.text.startswith("🔥")]
revisar(len(filas_doble) == 1,
        f"dos ficheros de la misma release: un solo 🔥 "
        f"({[b.text for b in filas_doble]})")

print("\n3c) Con 'rg:' en una pelicula se encargan los dos ficheros de la release")
doble = pelicula_doble()
bot._recordar(doble, "🎬 Película doble (2024)")
r_doble = bot._releases_de_la_ficha(doble)[0]
llamadas = {}
original_peli = bot.arr.anadir_pelicula
original_anotar = bot.almacen.anotar_anadido

def falsa_pelicula(imdb_id, hash_fichero="", elink="", cazar=None, extras=None,
                   solo_alta=False):
    llamadas.update(imdb_id=imdb_id, hash=hash_fichero, elink=elink,
                    extras=extras, solo_alta=solo_alta)
    return "🎯 2 ficheros en cola"

bot.arr.anadir_pelicula = falsa_pelicula
bot.almacen.anotar_anadido = lambda clave, chat=None: None

async def probar_rg():
    consulta_d = FalsaConsulta(f"rg:{doble.id}:{r_doble.hash}",
                               FalsoMensaje("ficha"))
    await bot.cb_anadir(FalsoUpdate(consulta_d), None)

try:
    asyncio.run(probar_rg())
    revisar(llamadas.get("hash") == r_doble.ficheros[0].hash,
            f"el principal es el primero: {llamadas.get('hash')}")
    revisar(llamadas.get("extras") == [(r_doble.ficheros[1].hash,
                                        r_doble.ficheros[1].elink)],
            f"y el otro va de propina: {llamadas.get('extras')}")
    revisar(llamadas.get("solo_alta") is False, "no es un alta: se encarga")
finally:
    bot.arr.anadir_pelicula = original_peli
    bot.almacen.anotar_anadido = original_anotar

print("\n4) El selector de capitulos pagina de doce en doce")
ancha = ficha(temporadas=1, por_temporada=20, title_id=903,
              nombre="Serie de veinte (Temporada 1)")
bot._recordar(ancha, "🎞️ Nuevos episodios: T01E01-E20")
r_ancha = release_de(ancha, 1)
pagina0 = bot._teclado_capitulos(ancha, r_ancha, 0, 0)
datos0 = [datos for _, datos in botones(pagina0) if datos.startswith("s")]
capitulos = sorted(r_ancha.ficheros, key=lambda f: f.episodios[0])
revisar(len(datos0) == bot.CAPITULOS_PAGINA,
        f"{len(datos0)} capitulos en la primera pagina")
revisar("1/2" in [texto for texto, _ in botones(pagina0)], "dice 1/2")
revisar(callback_de(pagina0, "1/2") == f"p:{ancha.id}:{r_ancha.hash}:0:0",
        "el contador no navega a ningun sitio")
revisar(datos0[0] == f"s:{ancha.id}:{capitulos[0].hash}:1",
        f"el primer boton es el T01E01: {datos0[0]}")
pagina1 = bot._teclado_capitulos(ancha, r_ancha, 0, 1)
datos1 = [datos for _, datos in botones(pagina1) if datos.startswith("s")]
revisar(len(datos1) == 8, f"{len(datos1)} capitulos en la segunda pagina")
revisar("2/2" in [texto for texto, _ in botones(pagina1)], "dice 2/2")
revisar(datos1[0] == f"s:{ancha.id}:{capitulos[12].hash}:1",
        f"la segunda pagina empieza en el T01E13: {datos1[0]}")
revisar(all(len(datos) <= 64 for _, datos in botones(pagina1) if ":" in datos),
        "los callbacks del selector caben en 64 bytes")


async def pruebas_de_manos():
    print("\n5) cb_detalle abre el submenu sin mandar mensajes nuevos")
    consulta = FalsaConsulta(f"d:{serie.id}:{r3.hash}", FalsoMensaje("ficha"))
    await bot.cb_detalle(FalsoUpdate(consulta), None)
    tipo, texto = consulta.editado or ("", "")
    revisar(tipo == "pie", f"reescribe el mismo mensaje ({tipo})")
    revisar("Serie de prueba (2022)" in texto, "la cabecera lleva el nombre")
    textos_sub = [t for t, _ in botones(consulta.teclado)]
    revisar("🎯 Capturar la release (8 ficheros)" in textos_sub,
            f"el submenu sale con sus caminos: {textos_sub[:3]}")
    revisar(not consulta.message.respuestas, "no ha mandado ningun mensaje suelto")

    print("\n5b) cb_detalle con un hash que ya no esta en la ficha")
    consulta_mala = FalsaConsulta(f"d:{serie.id}:{'0' * 32}",
                                  FalsoMensaje("ficha"))
    await bot.cb_detalle(FalsoUpdate(consulta_mala), None)
    revisar(consulta_mala.editado is None and consulta_mala.avisos,
            f"avisa sin tocar el mensaje: {consulta_mala.avisos}")

    print("\n6) cb_capitulos pagina la rejilla")
    consulta_p = FalsaConsulta(f"p:{ancha.id}:{r_ancha.hash}:0:1",
                               FalsoMensaje("ficha"))
    await bot.cb_capitulos(FalsoUpdate(consulta_p), None)
    tipo_p, texto_p = consulta_p.editado or ("", "")
    revisar(tipo_p == "pie" and "(2/2)" in texto_p,
            f"la segunda pagina dice (2/2): {texto_p!r}")
    revisar(len([d for _, d in botones(consulta_p.teclado)
                 if d.startswith("s")]) == 8,
            "y trae los ocho capitulos que faltan")

    print("\n7) cb_confirmar pregunta antes de encargar la release entera")
    consulta_q = FalsaConsulta(f"q:{serie.id}:{r3.hash}:0", FalsoMensaje("ficha"))
    await bot.cb_confirmar(FalsoUpdate(consulta_q), None)
    _, texto_q = consulta_q.editado or ("", "")
    revisar("¿Encargar los 8 ficheros" in texto_q, f"pregunta: {texto_q[:60]!r}")
    revisar(callback_de(consulta_q.teclado, "🎯") == f"sg:{serie.id}:{r3.hash}:3",
            f"el si repite 'sg:': {callback_de(consulta_q.teclado, '🎯')}")
    revisar(callback_de(consulta_q.teclado, "‹ No") == f"d:{serie.id}:{r3.hash}:0",
            "y el no vuelve al submenu")

    print("\n7b) cb_confirmar del alta de la serie completa")
    r_larga = release_de(larga, 5)
    consulta_qt = FalsaConsulta(f"qt:{larga.id}:{r_larga.hash}:0",
                                FalsoMensaje("ficha"))
    await bot.cb_confirmar(FalsoUpdate(consulta_qt), None)
    _, texto_qt = consulta_qt.editado or ("", "")
    revisar("¿Poner las 5 temporadas" in texto_qt, f"pregunta: {texto_qt[:60]!r}")
    revisar(callback_de(consulta_qt.teclado, "👁️") == f"st:{larga.id}:{r_larga.hash}:5",
            f"el si repite 'st:': {callback_de(consulta_qt.teclado, '👁️')}")

    print("\n8) cb_anadir con 'su:' se queda con los ultimos y salta los que ya estan")
    llamadas = {}
    original_serie = bot.arr.anadir_serie
    original_ya = bot.arr.ya_tengo
    original_anotar = bot.almacen.anotar_anadido

    def falsa_serie(imdb_id, hash_fichero="", temporada=None, elink="",
                    cazar=None, extras=None, solo_alta=False, completa=False):
        llamadas.update(imdb_id=imdb_id, hash=hash_fichero, temporada=temporada,
                        elink=elink, extras=extras or [], solo_alta=solo_alta,
                        completa=completa)
        return "🎯 2 de 2 ficheros en cola."

    e06, e07, e08 = [next(f for f in r3.ficheros if f.episodios == (n,))
                     for n in (6, 7, 8)]
    bot.arr.ya_tengo = lambda imdb_id, ficheros: {e08.hash}
    bot.arr.anadir_serie = falsa_serie
    bot.almacen.anotar_anadido = lambda clave, chat=None: None
    try:
        consulta_u = FalsaConsulta(f"su:{serie.id}:{r3.hash}:3",
                                   FalsoMensaje("ficha"))
        await bot.cb_anadir(FalsoUpdate(consulta_u), None)
        revisar(llamadas.get("hash") == e07.hash,
                f"empieza por el mas nuevo que falta: {llamadas.get('hash')}")
        revisar([h for h, _ in llamadas.get("extras") or []] == [e06.hash],
                f"de propina solo el siguiente: {llamadas.get('extras')}")
        revisar(e08.hash not in ({llamadas.get("hash")}
                                 | {h for h, _ in llamadas.get("extras") or []}),
                "el que ya estaba no se encarga")
        revisar(llamadas.get("solo_alta") is False, "es una descarga, no un alta")
        revisar(consulta_u.message.respuestas
                and "1 de los 3" in consulta_u.message.respuestas[-1],
                f"lo cuenta: {consulta_u.message.respuestas}")
    finally:
        bot.arr.anadir_serie = original_serie
        bot.arr.ya_tengo = original_ya

    print("\n8b) cb_anadir con 'su:' cuando ya esta todo")
    bot.arr.ya_tengo = lambda imdb_id, ficheros: {f.hash for f in ficheros}
    bot.arr.anadir_serie = falsa_serie
    try:
        llamadas.clear()
        consulta_v = FalsaConsulta(f"su:{serie.id}:{r3.hash}:3",
                                   FalsoMensaje("ficha"))
        await bot.cb_anadir(FalsoUpdate(consulta_v), None)
        revisar(not llamadas, "no se encarga nada")
        revisar(consulta_v.message.respuestas
                and "ya tiene esos capítulos" in consulta_v.message.respuestas[-1],
                f"y lo dice: {consulta_v.message.respuestas}")
    finally:
        bot.arr.anadir_serie = original_serie
        bot.arr.ya_tengo = original_ya

    print("\n8c) cb_anadir con 'su:' y una release que ya no esta")
    bot.arr.anadir_serie = falsa_serie
    try:
        llamadas.clear()
        perdido = "f" * 32
        consulta_w = FalsaConsulta(f"su:{serie.id}:{perdido}:3",
                                   FalsoMensaje("ficha"))
        await bot.cb_anadir(FalsoUpdate(consulta_w), None)
        revisar(not llamadas, "no se encarga nada")
        revisar(consulta_w.message.respuestas
                and "ya no está en la ficha" in consulta_w.message.respuestas[-1],
                f"lo dice claro: {consulta_w.message.respuestas}")
    finally:
        bot.arr.anadir_serie = original_serie

    print("\n9) cb_anadir con 'sa:' da de alta la temporada sin descargar")
    bot.arr.anadir_serie = falsa_serie
    try:
        llamadas.clear()
        consulta_a = FalsaConsulta(f"sa:{serie.id}:{r3.hash}:3",
                                   FalsoMensaje("ficha"))
        await bot.cb_anadir(FalsoUpdate(consulta_a), None)
        revisar(llamadas.get("solo_alta") is True, "solo_alta=True")
        revisar(llamadas.get("completa") is False, "no es la serie completa")
        revisar(llamadas.get("temporada") == 3,
                f"temporada {llamadas.get('temporada')}")
        revisar(not llamadas.get("extras"), "no manda ficheros que encargar")
        revisar("Añadiendo a Sonarr…" in [a for a in consulta_a.avisos if a],
                f"lo avisa mientras trabaja: {consulta_a.avisos}")
    finally:
        bot.arr.anadir_serie = original_serie
        bot.almacen.anotar_anadido = original_anotar

    print("\n10) cb_anadir con 'st:' da de alta la serie completa")
    bot.arr.anadir_serie = falsa_serie
    try:
        llamadas.clear()
        consulta_t = FalsaConsulta(f"st:{serie.id}:{r3.hash}:3",
                                   FalsoMensaje("ficha"))
        await bot.cb_anadir(FalsoUpdate(consulta_t), None)
        revisar(llamadas.get("solo_alta") is True
                and llamadas.get("completa") is True,
                "solo_alta=True y completa=True")
    finally:
        bot.arr.anadir_serie = original_serie
        bot.almacen.anotar_anadido = original_anotar

    print("\n11) _ultimos no repite capitulo cuando hay REPACK")
    original = fichero(500, 3, 1, ripper="LWTL")
    repack = fichero(501, 3, 1, ripper="LWTL", fecha="2026-11-26T12:40:11.000Z")
    elegidos = bot._ultimos([original, repack, e07])
    revisar(len(elegidos) == 2, f"{len(elegidos)} capitulos (uno por capitulo)")
    revisar(elegidos[0].hash == e07.hash, "el capitulo mas alto va primero")
    del_tres_uno = [f for f in elegidos if f.episodios == (1,)]
    revisar(len(del_tres_uno) == 1 and del_tres_uno[0].hash == repack.hash,
            "del 3x01 se queda el REPACK, no el original")


    print("\n12) La ayuda cuenta los botones nuevos y cabe en un mensaje")
    ayuda = bot.formato.ayuda()
    for esperado in ("🔥 ¡Lo quiero!", "⚙️ Otras opciones", "El menú de descargas",
                     "🎯 Capturar la release", "🔵 Ver ficha completa",
                     "↩️ Volver a la notificación"):
        revisar(esperado in ayuda, f"la ayuda menciona '{esperado}'")
    revisar("⋯" not in ayuda, "y ya no habla del boton ⋯")
    revisar("⋯" not in bot.formato.plano(ayuda), "ni al leerla sin HTML")
    revisar(len(ayuda) <= bot.formato.LIMITE_TEXTO,
            f"cabe en un mensaje: {len(ayuda)} caracteres")


asyncio.run(pruebas_de_manos())
if os.path.exists(RUTA_BD):
    os.remove(RUTA_BD)
print()
if fallos:
    print(f"FALLOS ({len(fallos)})")
    sys.exit(1)
print("Todo OK")



