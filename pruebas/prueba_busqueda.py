# -*- coding: utf-8 -*-
"""Prueba de la busqueda sin teclear el comando: /buscar, texto suelto y "otra".

No toca la red: `hispashare.buscar` y `hispashare._peticion` se cambian por
dobles, asi que tambien vale con la API caida o sin cupo.
"""
import asyncio
import os
import sys
import types
from datetime import datetime, timezone

# la raiz del proyecto es la carpeta de arriba: asi el script vale desde
# cualquier directorio y en cualquier maquina
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from telegram import ForceReply

import bot
import hispashare

#: La de verdad, que las pruebas de arriba cambian por una de mentira.
BUSCAR_REAL = hispashare.buscar

fallos = []


def revisar(condicion, texto):
    print(("  OK   " if condicion else "  FALLO") + "  " + texto)
    if not condicion:
        fallos.append(texto)


class FalsoMensaje:
    """Lo justo de un Message: reply_text y el aviso que luego se reescribe."""

    def __init__(self, texto="", tipo="private", mensaje=10, respuesta=None):
        self.text = texto
        self.chat = types.SimpleNamespace(id=1, type=tipo)
        self.chat_id = 1
        self.message_id = mensaje
        self.reply_to_message = respuesta
        self.respuestas = []            # lo que el bot manda nuevo
        self.editado = None             # el aviso de "Buscando…" ya reescrito

    async def reply_text(self, texto, **kwargs):
        self.respuestas.append((texto, kwargs))
        return self

    async def edit_text(self, texto, **kwargs):
        self.editado = (texto, kwargs)
        return self


class FalsaConsulta:
    def __init__(self, datos, mensaje):
        self.data = datos
        self.message = mensaje
        self.contestada = False

    async def answer(self, texto=None, **kwargs):
        self.contestada = True


def falso_update(mensaje, consulta=None):
    return types.SimpleNamespace(effective_message=mensaje,
                                 effective_chat=mensaje.chat,
                                 callback_query=consulta)


def falso_contexto(argumentos=None, bot_id=999):
    return types.SimpleNamespace(args=argumentos or [],
                                 bot=types.SimpleNamespace(id=bot_id))


FICHA = hispashare.Titulo(
    id=4242, imdb_id="tt0078748", nota=8.5, nombre="Alien, el octavo pasajero",
    original="Alien", sinopsis="", directores=("Ridley Scott",),
    generos=("Ciencia ficción",), anyo=1979, tipo="movie", cover="",
    actualizado=datetime(2026, 12, 1, tzinfo=timezone.utc),
    ficheros=(hispashare.Fichero(
        hash="a" * 32, fichero="Alien.mkv", tamano=8 * 1024 ** 3,
        elink="ed2k://|file|Alien.mkv|1|" + "a" * 32 + "|/", info="BDRip 1080p",
        formato="mkv", video="x264", audio="AC3", idiomas=("Español",),
        fecha=None, temporada=None, episodios=(), resolucion="1080p",
        fuente="BDRip", ripper="Marc27"),))


def falsa_busqueda(resultados):
    """Cambia hispashare.buscar por una lista fija y apunta la consulta."""
    vistas = []

    def buscar(consulta, *args, **kwargs):
        vistas.append(consulta)
        return resultados

    hispashare.buscar = buscar
    return vistas


#: Lo que tiene la web de mentira. `q` compara literalmente (mayusculas aparte)
#: y con tildes, igual que la de verdad: "come reza ama" no encuentra "Come,
#: reza, ama".
CATALOGO = (
    {"id": 1, "title": "Come, reza, ama", "original_title": "Eat Pray Love",
     "production_year": 2010, "type": "movie"},
    {"id": 2, "title": "Come, reza, ladra", "original_title": "Eat Pray Kill",
     "production_year": 2026, "type": "movie"},
    {"id": 3, "title": "Alien, el octavo pasajero", "original_title": "Alien",
     "production_year": 1979, "type": "movie"},
    {"id": 4, "title": "El señor de los anillos: Las dos torres",
     "original_title": "The Lord of the Rings: The Two Towers",
     "production_year": 2002, "type": "movie"},
    {"id": 5, "title": "We Come in Peace (Temporada 1)",
     "original_title": "We Come in Peace", "production_year": 2025,
     "type": "series"},
)


def falsa_api():
    """Cambia `hispashare._peticion` por la API de mentira y apunta las `q`."""
    pedidas = []

    def pedir(ruta, **parametros):
        termino = (parametros.get("q") or "").lower()
        pedidas.append(termino)
        datos = [ficha for ficha in CATALOGO
                 if termino in f"{ficha['title']} {ficha['original_title']}".lower()]
        return {"data": datos, "has_more": False}

    hispashare._peticion = pedir
    return pedidas


async def probar() -> None:
    print("1) /buscar sin texto: sale la ventanita en vez de \"Uso: /buscar…\"")
    mensaje = FalsoMensaje("/buscar")
    await bot.cmd_buscar(falso_update(mensaje), falso_contexto())
    revisar(len(mensaje.respuestas) == 1, "un solo mensaje")
    texto, opciones = mensaje.respuestas[0]
    teclado = opciones.get("reply_markup")
    revisar("¿Qué quieres buscar?" in texto, f"pide el titulo: {texto!r}")
    revisar(isinstance(teclado, ForceReply),
            f"con ForceReply, que abre el campo ({type(teclado).__name__})")
    revisar(teclado.input_field_placeholder == bot.PISTA_PEDIR,
            f"y la pista dentro del campo: {bot.PISTA_PEDIR!r}")
    revisar("Uso:" not in texto, "ya no contesta \"Uso: /buscar el nombre\"")

    print("\n2) /buscar alien: busca de verdad y ofrece \"Buscar otra\"")
    vistas = falsa_busqueda([FICHA])
    mensaje = FalsoMensaje("/buscar alien")
    await bot.cmd_buscar(falso_update(mensaje), falso_contexto(["alien"]))
    revisar(vistas == ["alien"], f"la consulta llega entera: {vistas}")
    revisar(mensaje.editado is not None, "reescribe el aviso de \"Buscando…\"")
    texto, opciones = mensaje.editado
    revisar("Resultados para «alien»" in texto, "la cabecera lleva la consulta")
    filas = opciones["reply_markup"].inline_keyboard
    revisar(filas[0][0].callback_data == f"f:{FICHA.id}",
            "el primer boton abre la ficha")
    revisar(filas[-1][0].callback_data == "b",
            f"el ultimo es \"Buscar otra\": {filas[-1][0].text!r}")

    print("\n3) texto suelto en privado: busca sin comando")
    vistas = falsa_busqueda([FICHA])
    mensaje = FalsoMensaje("alien el octavo pasajero")
    await bot.cmd_texto(falso_update(mensaje), falso_contexto())
    revisar(vistas == ["alien el octavo pasajero"],
            f"busca el texto tal cual: {vistas}")
    revisar(mensaje.editado is not None, "pinta los resultados")

    print("\n4) texto suelto en un grupo: solo si responde al bot")
    vistas = falsa_busqueda([FICHA])
    charla = FalsoMensaje("que alguien baje el pan", tipo="supergroup")
    await bot.cmd_texto(falso_update(charla), falso_contexto())
    revisar(not vistas and not charla.respuestas,
            "la charla del grupo no se busca")
    citado = FalsoMensaje("alien", tipo="supergroup",
                          respuesta=types.SimpleNamespace(
                              from_user=types.SimpleNamespace(id=999)))
    await bot.cmd_texto(falso_update(citado), falso_contexto(bot_id=999))
    revisar(vistas == ["alien"], "citando un mensaje del bot si busca")
    vistas = falsa_busqueda([FICHA])
    ajeno = FalsoMensaje("alien", tipo="supergroup",
                         respuesta=types.SimpleNamespace(
                             from_user=types.SimpleNamespace(id=7)))
    await bot.cmd_texto(falso_update(ajeno), falso_contexto(bot_id=999))
    revisar(not vistas, "citando a otra persona no")

    print("\n5) sin resultados y con la API caida")
    falsa_busqueda([])
    mensaje = FalsoMensaje("zzzz")
    await bot.cmd_texto(falso_update(mensaje), falso_contexto())
    revisar("Sin resultados" in mensaje.editado[0], "avisa de que no hay nada")

    def romper(*args, **kwargs):
        raise hispashare.ErrorHispashare("cupo agotado")

    hispashare.buscar = romper
    mensaje = FalsoMensaje("alien")
    await bot.cmd_texto(falso_update(mensaje), falso_contexto())
    revisar("cupo agotado" in mensaje.editado[0],
            f"el error de la API se cuenta: {mensaje.editado[0]!r}")

    print("\n6) el boton \"Buscar otra\": pide el texto otra vez")
    mensaje = FalsoMensaje("resultados", mensaje=55)
    consulta = FalsaConsulta("b", mensaje)
    await bot.cb_buscar(falso_update(mensaje, consulta), falso_contexto())
    revisar(consulta.contestada, "se contesta el callback (quita el reloj)")
    revisar(len(mensaje.respuestas) == 1
            and isinstance(mensaje.respuestas[0][1].get("reply_markup"),
                           ForceReply),
            "manda la ventanita otra vez")

    print("\n7) la ayuda lo cuenta")
    ayuda = bot.formato.ayuda()
    revisar("ventanita" in ayuda, "la chuleta menciona la ventanita")
    revisar("/buscar &lt;texto&gt;" not in ayuda,
            "y ya no pide escribir \"/buscar <texto>\"")

    print("\n8) busqueda tolerante (hispashare.buscar de verdad, API de mentira)")
    hispashare.buscar = BUSCAR_REAL
    pedidas = falsa_api()
    titulos = hispashare.buscar("come reza ladra")
    revisar([t.nombre for t in titulos] == ["Come, reza, ladra"],
            f"sin comas encuentra la ficha: {[t.nombre for t in titulos]}")
    revisar(pedidas == ["come reza ladra", "come, reza, ladra"],
            f"poniendo la coma de la lista: {pedidas}")

    pedidas = falsa_api()
    titulos = hispashare.buscar("come reza ama")
    revisar([t.nombre for t in titulos] == ["Come, reza, ama"],
            f"y no la vecina: {[t.nombre for t in titulos]}")
    revisar(pedidas == ["come reza ama", "come, reza, ama"],
            f"con dos peticiones: {pedidas}")

    pedidas = falsa_api()
    titulos = hispashare.buscar("come,reza,ladra")
    revisar([t.nombre for t in titulos] == ["Come, reza, ladra"]
            and pedidas[-1] == "come, reza, ladra",
            f"con la coma pegada se arregla la consulta: {pedidas}")

    pedidas = falsa_api()
    titulos = hispashare.buscar("Come, reza, ladra")
    revisar(len(titulos) == 1 and pedidas == ["come, reza, ladra"],
            f"bien escrita, una sola peticion: {pedidas}")

    pedidas = falsa_api()
    titulos = hispashare.buscar("anillos del senor")
    revisar([t.nombre for t in titulos] ==
            ["El señor de los anillos: Las dos torres"],
            f"el orden y la tilde dan igual: {[t.nombre for t in titulos]}")
    revisar(pedidas == ["anillos del senor", "anillos"],
            f"tira de la palabra mas larga: {pedidas}")

    pedidas = falsa_api()
    titulos = hispashare.buscar("come reza perro")
    revisar(titulos == [], f"si sobra una palabra, nada de relleno: "
                           f"{[t.nombre for t in titulos]}")
    revisar(len(pedidas) <= 4, f"sin pasarse del cupo: {len(pedidas)} peticiones")

    pedidas = falsa_api()
    revisar(hispashare.buscar("zzzz qqqq") == [], "sin nada que encontrar: vacio")
    revisar(len(pedidas) <= 4, f"cuatro peticiones como mucho: {len(pedidas)}")

    pedidas = falsa_api()
    hispashare.buscar("zzzz qqqq", maximo=1)
    revisar(len(pedidas) == 1, f"`maximo` corta los reintentos: {len(pedidas)}")


asyncio.run(probar())
print()
if fallos:
    print(f"FALLOS ({len(fallos)}):")
    for fallo in fallos:
        print(" -", fallo)
    sys.exit(1)
print("Todo OK")
