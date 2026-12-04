# -*- coding: utf-8 -*-
"""Prueba de la busqueda sin teclear el comando: /buscar, texto suelto y "otra".

No toca la red: `hispashare.buscar` se cambia por una funcion de mentira, asi
que tambien vale con la API caida o sin cupo.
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


asyncio.run(probar())
print()
if fallos:
    print(f"FALLOS ({len(fallos)}):")
    for fallo in fallos:
        print(" -", fallo)
    sys.exit(1)
print("Todo OK")
