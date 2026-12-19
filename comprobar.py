#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""comprobar.py - diagnostico del bot sin arrancarlo.

Repasa, en este orden y sin tocar nada de lo que hay guardado:

1. Python, .env y las variables obligatorias.
2. El token de Telegram (getMe) y quien es el bot.
3. El token de la API de Hispashare y el cupo que queda.
4. La base de datos (la crea si no existe) y cuantos chats hay.
5. Radarr y Sonarr: perfil, carpeta raiz y biblioteca.

Uso:
    python comprobar.py                # todo
    python comprobar.py --sin-red      # solo ficheros, .env y base
    python comprobar.py --sin-arr      # sin Radarr/Sonarr

Sale con 1 si algo esta mal y con 0 si todo esta en orden (los avisos no
cuentan como fallo).
"""
from __future__ import annotations

import argparse
import os
import sys

from dotenv import load_dotenv

load_dotenv()

import almacen                                            # noqa: E402
import arr                                                # noqa: E402
import hispashare                                         # noqa: E402

RAIZ = os.path.dirname(os.path.abspath(__file__))
FALLOS: list[str] = []


def _utf8() -> None:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def bien(texto: str) -> None:
    print(f"  [ok]   {texto}")


def aviso(texto: str) -> None:
    print(f"  [ojo]  {texto}")


def mal(texto: str) -> None:
    print(f"  [mal]  {texto}")
    FALLOS.append(texto)


def _titulo(texto: str) -> None:
    print(f"\n{texto}")
    print("-" * len(texto))


def _variable(nombre: str) -> str:
    return (os.getenv(nombre) or "").strip()


# --- 1) entorno -------------------------------------------------------------
def entorno() -> None:
    _titulo("1. Entorno")
    bien(f"Python {sys.version.split()[0]} en {sys.executable}")
    if os.path.exists(os.path.join(RAIZ, ".env")):
        bien(".env encontrado")
    elif _variable("TELEGRAM_BOT_TOKEN") or _variable("HISPASHARE_API_TOKEN"):
        # en Docker no hay .env dentro de la imagen: lo pasa compose (env_file)
        bien("sin .env: las variables llegan del entorno (Docker)")
    else:
        aviso("no hay .env junto a los .py: copia .env.example y rellénalo")
    if not _variable("TELEGRAM_BOT_TOKEN"):
        mal("falta TELEGRAM_BOT_TOKEN")
    if not _variable("HISPASHARE_API_TOKEN"):
        mal("falta HISPASHARE_API_TOKEN")
    # la cuenta de la web es opcional, pero a medias no vale: sin las dos
    # variables no se puede entrar y las respuestas de los comentarios no llegan
    usuario = _variable("HISPASHARE_WEB_USUARIO")
    clave = _variable("HISPASHARE_WEB_CLAVE")
    if usuario and clave:
        bien(f"cuenta de la web: {usuario} (con respuestas en los comentarios)")
    elif usuario or clave:
        mal("HISPASHARE_WEB_USUARIO y HISPASHARE_WEB_CLAVE van juntas: "
            "pon las dos o ninguna")
    else:
        aviso("sin cuenta de la web: los comentarios se leen de invitado "
              "(sin las respuestas)")
    pistas = {
        "telegram": "pip install -r requirements.txt",
        "curl_cffi": "pip install -r requirements.txt",
        "dotenv": "pip install -r requirements.txt",
        "apscheduler": 'pip install "python-telegram-bot[job-queue]"',
    }
    for modulo, pista in pistas.items():
        try:
            __import__(modulo)
            bien(f"módulo {modulo} disponible")
        except ImportError:
            mal(f"falta el módulo {modulo}: {pista}")

    # Sin APScheduler, python-telegram-bot construye la Application pero deja
    # `job_queue` a None: el bot arrancaria sin sondeo. Mejor cazarlo aqui.
    try:
        from telegram.ext import Application

        if Application.builder().token("0:0").build().job_queue is None:
            mal("el planificador (JobQueue) no está activo: el bot arrancaría "
                'sin sondeo. Instala con: pip install '
                '"python-telegram-bot[job-queue]"')
        else:
            bien("planificador (JobQueue) disponible")
    except Exception as error:                          # noqa: BLE001
        aviso(f"no pude comprobar el planificador: {error}")



# --- 2) Telegram ------------------------------------------------------------
def telegram() -> None:
    _titulo("2. Telegram")
    token = _variable("TELEGRAM_BOT_TOKEN")
    if not token:
        aviso("sin token no se puede comprobar")
        return
    if ":" not in token:
        mal("el token no tiene el formato 123456:ABC...")
        return
    try:
        from curl_cffi import requests as curl_requests

        respuesta = curl_requests.get(f"https://api.telegram.org/bot{token}/getMe",
                                      timeout=20)
        datos = respuesta.json()
    except Exception as error:                          # noqa: BLE001
        mal(f"no pude hablar con Telegram: {error}")
        return
    if not datos.get("ok"):
        mal(f"Telegram rechaza el token: {datos.get('description')}")
        return
    bot = datos.get("result") or {}
    bien(f"bot @{bot.get('username')} ({bot.get('first_name')})")
    if bot.get("can_join_groups") is False:
        aviso("el bot no puede entrar en grupos (BotFather > Group Privacy)")


# --- 3) API de Hispashare ---------------------------------------------------
def api() -> None:
    _titulo("3. API de Hispashare")
    if not _variable("HISPASHARE_API_TOKEN"):
        aviso("sin token no se puede comprobar")
        return
    try:
        titulos = hispashare.recientes(1)
    except hispashare.SinCuota as error:
        aviso(f"sin cupo ahora mismo: {error}")
        return
    except hispashare.ErrorHispashare as error:
        mal(f"la API no responde bien: {error}")
        return
    bien(f"{len(titulos)} ficha(s) en la primera página · {hispashare.cupo()}")
    if titulos:
        primero = titulos[0]
        bien(f"última: «{primero.nombre}» ({len(primero.ficheros)} fichero(s))")
        if not primero.imdb_id:
            aviso("esa ficha no trae IMDb id: sus botones no podrían añadirla")


# --- 4) base de datos -------------------------------------------------------
def base() -> None:
    _titulo("4. Base de datos")
    try:
        almacen.iniciar()
    except Exception as error:                          # noqa: BLE001
        mal(f"no pude crear/abrir {almacen.RUTA_BD}: {error}")
        return
    bien(almacen.RUTA_BD)
    cuentas = almacen.contar()
    chats, activos = almacen.total_chats()
    bien(f"{cuentas.get('titulos', 0)} ficha(s) y "
         f"{cuentas.get('ficheros', 0)} fichero(s) vistos")
    bien(f"{chats} chat(s), {activos} con avisos")
    marcador = almacen.marcador()
    if marcador is None:
        aviso("sin marcador: la próxima pasada sembrará la base en silencio")
    else:
        bien(f"marcador: {marcador.isoformat(timespec='seconds')}")
    ultima = almacen.leer_estado("ultima_pasada")
    if ultima:
        bien(f"última pasada: {ultima}")


# --- 5) Radarr y Sonarr -----------------------------------------------------
def servicios() -> None:
    _titulo("5. Radarr y Sonarr")
    for servicio in (arr.RADARR, arr.SONARR):
        if not servicio.configurado:
            aviso(f"{servicio.titulo}: sin configurar (sus botones no saldrán)")
            continue
        try:
            perfil = servicio.perfil_valido()
            if perfil is None:
                mal(f"{servicio.titulo}: el perfil {servicio.perfil} no existe")
            else:
                bien(f"{servicio.titulo}: perfil «{perfil}» ({servicio.perfil}) "
                     f"y carpeta {servicio.raiz}")
            if not servicio.raiz_valida():
                mal(f"{servicio.titulo}: la carpeta raíz {servicio.raiz} no existe")
            bien(f"{servicio.titulo}: {len(servicio.biblioteca())} ficha(s) de alta")
        except arr.ErrorArr as error:
            mal(f"{servicio.titulo}: {error}")
    if arr.CAZAR:
        bien("cazar la release exacta: activado (CAZAR_RELEASE)")
    else:
        aviso("cazar la release exacta: desactivado (CAZAR_RELEASE=0)")


def main(argv=None) -> int:
    _utf8()
    analizador = argparse.ArgumentParser(
        prog="comprobar.py", description="Diagnóstico del bot de Hispashare")
    analizador.add_argument("--sin-red", action="store_true",
                            help="no llamar a Telegram ni a la API")
    analizador.add_argument("--sin-arr", action="store_true",
                            help="no consultar Radarr/Sonarr")
    argumentos = analizador.parse_args(argv)

    print("Diagnóstico de Hispa-bot")
    entorno()
    if not argumentos.sin_red:
        telegram()
        api()
    base()
    if not argumentos.sin_arr:
        servicios()

    print()
    if FALLOS:
        print(f"{len(FALLOS)} problema(s):")
        for fallo in FALLOS:
            print(f"  - {fallo}")
        return 1
    print("Todo en orden.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

