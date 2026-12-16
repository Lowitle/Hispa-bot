# -*- coding: utf-8 -*-
"""Que una ficha vaya a Sonarr o a Radarr: Titulo.es_serie y los botones."""
import asyncio
import dataclasses
import os
import sys
import tempfile
import types

# la raiz del proyecto es la carpeta de arriba: asi el script vale desde
# cualquier directorio y en cualquier maquina
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# una base de usar y tirar: estas pruebas no deben tocar la del bot
RUTA_BD = os.path.join(tempfile.gettempdir(), "hispabot_prueba_serie.db")
os.environ["BASE_DATOS"] = RUTA_BD

import almacen                                                          # noqa: E402
import bot
import hispashare as h

almacen.iniciar()

fallos = []


def revisar(condicion, texto):
    print(("  OK   " if condicion else "  FALLO") + "  " + texto)
    if not condicion:
        fallos.append(texto)


class FalsoMensaje:
    def __init__(self, texto=""):
        self.text = texto
        self.caption = texto
        self.photo = ["foto"]
        self.chat_id = 1
        self.message_id = 10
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


async def probar():
    titulos = await asyncio.to_thread(h.buscar, "Maraton Man")
    maraton = next(t for t in titulos if t.id == 51249)

    print(f"1) La ficha real: {maraton.nombre} · tipo {maraton.tipo}")
    revisar(maraton.tipo == "documentary", "la web la manda como 'documentary'")
    revisar(maraton.es_serie, "con T01/T02 en sus ficheros, es serie para los *arr")
    revisar(bot._servicio(maraton).titulo == "Sonarr",
            f"el servicio elegido es {bot._servicio(maraton).titulo}")

    print("\n2) La regla, con la misma ficha cambiando solo el tipo")
    for tipo, esperado in (("series", True), ("movie", False),
                           ("music", False), ("otro", True)):
        ficha = dataclasses.replace(maraton, tipo=tipo)
        revisar(ficha.es_serie is esperado,
                f"tipo {tipo:12} -> {'Sonarr' if esperado else 'Radarr'} "
                f"(es_serie={ficha.es_serie})")

    sin_temporada = dataclasses.replace(
        maraton, tipo="documentary",
        ficheros=tuple(dataclasses.replace(f, temporada=None, episodios=())
                       for f in maraton.ficheros))
    revisar(not sin_temporada.es_serie,
            "documental sin temporada (una sola entrega) -> Radarr")

    print("\n3) Botones de la ficha")
    releases = bot._releases_de_la_ficha(maraton)
    kb = bot._teclado_ficha(maraton, releases, 0, 1)
    filas = kb.inline_keyboard
    botones = [(b.text, b.callback_data) for fila in filas for b in fila
               if (b.callback_data or "").startswith(("r", "s"))]
    for texto, datos in botones:
        print(f"       {texto}   [{datos}]")
    revisar(bool(botones), f"{len(botones)} boton(es) de alta")
    cabeceras = [bot.formato.titular(release) for release in releases]
    revisar(all(t.startswith("➕ ") for t, _ in botones),
            "los botones son la cabecera de su release")
    revisar(all(any(t.startswith(f"➕ {cabecera}") for cabecera in cabeceras)
                for t, _ in botones),
            "cada boton empieza por la cabecera en negrita de su release")
    revisar(all(texto.startswith(f"➕ {cabecera}")
                and (not release.temporada
                     or f"T{int(release.temporada):02d}" in texto)
                for (texto, _), release, cabecera
                in zip(botones, releases, cabeceras)),
            "dos temporadas con la misma cabecera se separan por la temporada")

    print("\n3b) Cabecera larguisima que se repite: no se corta ni se confunde")
    anchas = [dataclasses.replace(
        release, ficheros=tuple(dataclasses.replace(
            fichero, info="WEB-DL 2160p HDR DV", video="x265",
            audio="EAC3 EAC3 Atmos Atmos", ripper="Bryan_122_LWTLExtra")
            for fichero in release.ficheros[:1]))
        for release in releases]
    kb2 = bot._teclado_ficha(maraton, anchas, 0, 1)
    textos2 = [b.text for fila in kb2.inline_keyboard for b in fila
               if (b.callback_data or "").startswith("sg:")]
    for texto in textos2:
        print(f"       {len(texto):2}  {texto}")
    revisar(all(len(texto) <= 64 for texto in textos2),
            "los dos caben en los 64 caracteres de Telegram")
    revisar(len(set(textos2)) == len(textos2),
            "y no se llaman igual: el tramo de capitulos los separa")
    revisar(all(d.startswith("sg:") for _, d in botones),
            "todos piden la release entera con 'sg:'")
    revisar(all(d.split(":")[1] == str(maraton.id) for _, d in botones),
            "el id del callback es el de la ficha")

    print("\n4) Botones del aviso (un fichero suelto)")
    aviso = bot._teclado(maraton, maraton.ficheros[:1], total=len(releases))
    textos = [b.text for filas_ in aviso.inline_keyboard for b in filas_]
    revisar(textos[0] == "🔥 ¡Lo quiero!", f"el primero es ¡Lo quiero!: {textos[0]}")
    revisar("ficheros" not in textos[0], "ya no cuenta ficheros: es una serie")

    print("\n5) El alta va a arr.anadir_serie con su temporada")
    llamadas = {}
    original_serie = bot.arr.anadir_serie
    original_peli = bot.arr.anadir_pelicula
    original_anotar = bot.almacen.anotar_anadido

    def falsa_serie(imdb_id, hash_fichero="", temporada=None, elink="",
                    extras=None, solo_alta=False, completa=False):
        llamadas.update(imdb=imdb_id, hash=hash_fichero, temporada=temporada,
                        extras=extras, solo_alta=solo_alta, completa=completa)
        return "✅ Añadida a Sonarr"

    bot.arr.anadir_serie = falsa_serie
    bot.arr.anadir_pelicula = lambda *a, **k: "❌ no deberia llamarse"
    bot.almacen.anotar_anadido = lambda clave, chat=None: llamadas.update(clave=clave)
    try:
        bot._recordar(maraton, "🎞️ Nuevos episodios: T02E09")
        fichero = maraton.ficheros[0]
        datos = bot._datos_boton(maraton, fichero)
        print(f"       callback del aviso: {datos}")
        consulta = FalsaConsulta(datos, FalsoMensaje("ficha"))
        await bot.cb_anadir(FalsoUpdate(consulta), None)
        revisar(llamadas.get("imdb") == maraton.imdb_id,
                f"imdb {llamadas.get('imdb')}")
        revisar(llamadas.get("temporada") == fichero.temporada,
                f"temporada {llamadas.get('temporada')} "
                f"(la del fichero: {fichero.temporada})")
        revisar(llamadas.get("clave") == f"sonarr:{maraton.id}",
                f"se anota en la base como {llamadas.get('clave')}")
        revisar(consulta.avisos and "Sonarr" in str(consulta.avisos[0]),
                f"avisa del servicio: {consulta.avisos}")
    finally:
        bot.arr.anadir_serie = original_serie
        bot.arr.anadir_pelicula = original_peli
        bot.almacen.anotar_anadido = original_anotar


asyncio.run(probar())
if os.path.exists(RUTA_BD):
    os.remove(RUTA_BD)
print()
if fallos:
    print(f"FALLOS ({len(fallos)})")
    sys.exit(1)
print("Todo OK")
