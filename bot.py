#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bot.py - avisos de novedades de hispashare.org en Telegram.

Flujo, en una frase: cada POLL_MINUTOS se pide la primera pagina de /titles
ordenada por updated_at, se compara con lo que hay en SQLite y solo se avisa de
los ficheros nuevos (por hash eD2K), en forma de ficha con portada y con un
boton para mandarla al *arr que toque.

Decisiones que conviene saber antes de tocar nada:

* **Solo novedades.** No hay catalogo: lo que no se ha visto en una pasada no se
  recupera nunca. El marcador (`updated_at` del ultimo titulo procesado) hace
  que una pasada normal cueste una sola peticion, y el hash eD2K evita repetir
  el aviso cuando la web solo reordena releases.
* **Un aviso por novedad**, no por ficha: si una serie publica T03E01..E05 de
  golpe, el aviso habla solo de lo ultimo (el resto, en «Ver ficha completa»);
  si una pelicula antigua reaparece con ocho releases, el aviso enseña la de
  hoy y no la 2160p de hace meses; si ya se aviso, no.
* **La base manda.** La primera vez se siembra en silencio (o se avisan los
  SEMILLA_NOTIFICAR titulos mas nuevos) para no escupir medio catalogo.
* **Cazar es opcional.** Con CAZAR_RELEASE=1, al pulsar el boton se busca en el
  *arr la release cuyo guid lleva el hash eD2K avisado y se descarga esa; si no
  aparece, se fabrica el magnet de mularr con el elink y se empuja con
  /release/push. Si ni asi, se lanza una busqueda normal.
* **Reiniciar sirve para ver los cambios.** El ultimo aviso enviado se apunta en
  la base (`ultimo_aviso`) y, al arrancar, se reenvia a los chats activos con un
  "🔁 Bot reiniciado" delante: los textos y botones nuevos se ven sin esperar a
  la siguiente novedad. `AVISO_REINICIO=0` lo desactiva y `AVISO_REINICIO_MIN`
  (10 por defecto) evita repetir la misma ficha si el bot se reinicia en bucle.
* **Se navega sin salir del mensaje.** El aviso lleva solo el boton de lo
  anunciado —un unico «¡Lo quiero!», el de la release que cuenta el texto, aunque
  el lote traiga dos calidades—; el resto de la ficha (sinopsis y todas las
  releases, con un boton por release) se abre con «🔵 Ver ficha completa», que
  **reescribe el propio
  mensaje** en vez de mandar uno nuevo. Telegram no tiene forma de saltar a un
  mensaje, pero asi no hace falta: la conversacion no se mueve y se puede seguir
  bajando por los avisos pendientes sin perder el punto.
* **Una release es un bloque, no un fichero.** Misma release, mismos codecs,
  mismo ripper y misma temporada (`hispashare.releases`): los anillos de poder
  son 88 ficheros y 7 releases; sensacion de vivir, 208 ficheros y 7. El boton
  de una release encarga todos sus ficheros de una vez, y por eso el aviso (que
  cuenta un episodio suelto) lleva un boton por episodio nuevo y la ficha lleva
  uno por release.

Uso:
    python bot.py                  # el bot (long polling)
    python bot.py --preview        # pinta los 5 avisos mas recientes y sale
    python bot.py --preview 10 --plano
    python bot.py --ficha          # la ficha del ultimo titulo, por paginas
    python bot.py --ficha 3460     # la ficha de un title_id concreto
    python bot.py --sembrar        # apunta lo que hay ahora sin avisar
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import logging
import os
import re
import sys
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv

load_dotenv()                   # antes de importar los modulos que leen .env

from telegram import (BotCommand, ForceReply, InlineKeyboardButton,                  # noqa: E402
                      InlineKeyboardMarkup, Update)
from telegram.constants import ParseMode                                             # noqa: E402
from telegram.error import BadRequest, Forbidden, TelegramError                      # noqa: E402
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,          # noqa: E402
                          ContextTypes, MessageHandler, filters)

import almacen                                                          # noqa: E402
import arr                                                              # noqa: E402
import comentarios                                                      # noqa: E402
import formato                                                          # noqa: E402
import hispashare                                                       # noqa: E402
import novedades                                                        # noqa: E402

# La API manda `imdb_score` roto en algunas fichas (236585, 22042...: votos, no
# notas), asi que hispashare pregunta la nota buena por este gancho: la lee de
# la ficha de la web con la misma sesion que ya se usa para los comentarios.
hispashare.NOTA_WEB = comentarios.nota

LOG = logging.getLogger("hispabot")
VERSION = "1.8"      # 1.8: comentarios seguidos a mano (con login para responder)
                     # y la nota de la web si la API la manda rota (236585...)


def _entero(nombre: str, defecto: int) -> int:
    try:
        return int(os.getenv(nombre) or defecto)
    except ValueError:
        return defecto


def _si(nombre: str, por_defecto: bool = True) -> bool:
    valor = (os.getenv(nombre) or "").strip().lower()
    if not valor:
        return por_defecto
    return valor not in ("0", "no", "false", "off")


TOKEN = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
POLL_MINUTOS = max(1, _entero("POLL_MINUTOS", 15))
PAGINAS = max(1, _entero("PAGINAS", 2))
SEMILLA = max(0, _entero("SEMILLA_NOTIFICAR", 3))
ESPERA_ENVIO = max(0.0, float(os.getenv("ESPERA_ENVIO") or 1.2))
#: Segundos que se espera a Telegram por peticion. La libreria trae 5, y mandar
#: una ficha con la portada por URL (Telegram se baja el la imagen) puede tardar
#: mas: si se corta, el aviso se pierde (los ficheros ya quedaron apuntados).
TELEGRAM_TIMEOUT = max(5, _entero("TELEGRAM_TIMEOUT", 30))
#: Al arrancar, reenviar el ultimo aviso: asi se ven los botones nuevos sin
#: esperar a la siguiente novedad (0 = no reenviar nada).
AVISO_REINICIO = _si("AVISO_REINICIO", True)
#: Minutos minimos entre dos reenvios de arranque, para que un reinicio doble
#: (o una caida en bucle) no repita la misma ficha.
REINICIO_ESPERA = max(0, _entero("AVISO_REINICIO_MIN", 10))
#: Cada cuantos minutos se mira una tanda de fichas seguidas (0 = no mirar).
#: Es la web, no la API: no gasta cupo, solo cortesia.
COMENTARIOS_MINUTOS = max(0, _entero("COMENTARIOS_MINUTOS", 10))
#: Cuantas fichas se miran por tanda: cada una es una peticion a la web.
COMENTARIOS_TANDA = max(1, _entero("COMENTARIOS_POR_TANDA", 4))
#: Tope de fichas seguidas: la rotacion se hace mas lenta con cada una.
COMENTARIOS_MAX = max(1, _entero("COMENTARIOS_MAX", 40))
#: Comentarios que enseña un aviso (el resto, en la ficha).
COMENTARIOS_AVISO = max(1, _entero("COMENTARIOS_POR_AVISO", 3))


# --- deteccion (sin Telegram, para poder probarla desde consola) ------------
def detectar() -> tuple[list[dict], dict]:
    """Una pasada por la API: apunta lo nuevo y devuelve los lotes a avisar.

    Cada lote es {"titulo", "ficheros", "etiqueta", "detalle"}. El segundo
    valor es el resumen de la pasada (semilla, titulos leidos, ficheros
    nuevos...), que /sondear y el log aprovechan.
    """
    anterior_marca = almacen.marcador()
    semilla = anterior_marca is None
    titulos = hispashare.recientes(PAGINAS, None if semilla else anterior_marca)

    lotes: list[dict] = []
    ficheros_nuevos = 0
    for posicion, titulo in enumerate(titulos):
        previo = almacen.previo(titulo.id)
        conocidas = almacen.conocidas(titulo.id)
        nuevas = [fichero for fichero in titulo.ficheros
                  if fichero.hash not in conocidas]
        almacen.apuntar_titulo(titulo)
        if nuevas:
            ficheros_nuevos += almacen.apuntar_ficheros(titulo.id, nuevas)
        if not nuevas:
            continue
        if semilla and posicion >= SEMILLA:
            continue
        # de una ficha solo interesa lo ultimo publicado: el aviso cuenta la
        # novedad, no repasa el historico (las otras calidades van en botones).
        # Vale igual para una serie (manda el capitulo) que para una pelicula
        # antigua que aparece con ocho releases de golpe (manda la fecha).
        recientes = novedades.ultima(nuevas)
        etiqueta, detalle = novedades.clasificar(titulo, recientes, previo)
        lotes.append({"titulo": titulo, "ficheros": recientes,
                      "etiqueta": etiqueta, "detalle": detalle})

    # El marcador solo avanza: si la API reordena o borra fichas, no se vuelve
    # atras (volver atras repetiria avisos ya enviados).
    marcas = [titulo.actualizado for titulo in titulos if titulo.actualizado]
    if marcas:
        ultima = max(marcas)
        if anterior_marca is None or ultima > anterior_marca:
            almacen.fijar_estado("marcador", ultima.isoformat())

    resumen = {
        "semilla": semilla,
        "titulos": len(titulos),
        "ficheros": ficheros_nuevos,
        "lotes": len(lotes),
    }
    almacen.fijar_estado("ultima_pasada", almacen.ahora())
    return lotes, resumen


# --- memoria de la sesion: fichas ya vistas ---------------------------------
#: Ultimas fichas usadas (aviso enviado o ficha abierta), por title_id: sirven
#: para paginar sin gastar cupo y para no depender de la base al pulsar
#: "Anadir" en una ficha que llego por /novedades o /buscar.
_FICHAS: dict[int, object] = {}
_FICHAS_MAX = 120
#: La linea de novedad de cada ficha ("♻️ Nueva release: …"), para su ficha.
_CABECERAS: dict[int, str] = {}
#: Listas de /novedades y /buscar por mensaje: permiten volver a la lista desde
#: una ficha reescribiendo el mismo mensaje (ni peticion nueva ni salto abajo).
_LISTAS: dict[tuple[int, int], tuple[list, str]] = {}
_LISTAS_MAX = 30
#: Adonde vuelve el boton "‹ Volver" de cada mensaje: ("aviso", title_id,
#: hashes) cuando el mensaje era la notificacion de una novedad —se repinta tal
#: y como llego, con su "¡Lo quiero!"— o ("lista",) cuando era /novedades o
#: /buscar. Abrir la ficha, el submenu o la rejilla de capitulos no lo borra:
#: es el camino de vuelta del mensaje.
_VOLVER: dict[tuple[int, int], tuple] = {}
_VOLVER_MAX = 60


def _clave_mensaje(consulta) -> tuple[int, int]:
    """(chat, mensaje) del boton: identifica el mensaje que se va a reescribir."""
    mensaje = getattr(consulta, "message", None)
    return (int(getattr(mensaje, "chat_id", 0) or 0),
            int(getattr(mensaje, "message_id", 0) or 0))


def _recordar_vuelta(chat_id: int, mensaje_id: int, vuelta) -> None:
    """Guarda de donde salio el mensaje, para que "‹ Volver" sepa adonde ir."""
    clave = (int(chat_id or 0), int(mensaje_id or 0))
    _VOLVER.pop(clave, None)
    if vuelta:
        _VOLVER[clave] = vuelta
    while len(_VOLVER) > _VOLVER_MAX:
        _VOLVER.pop(next(iter(_VOLVER)), None)


def _vuelta_de(consulta) -> str:
    """'aviso', 'lista' o '': lo que ocupaba el mensaje antes de navegar."""
    guardada = _VOLVER.get(_clave_mensaje(consulta))
    return guardada[0] if guardada else ""


def _recordar_lista(chat_id: int, mensaje_id: int, titulos: list,
                    cabecera: str) -> None:
    """Guarda la lista para poder volver a ella desde una ficha."""
    clave = (int(chat_id or 0), int(mensaje_id or 0))
    _LISTAS.pop(clave, None)
    _LISTAS[clave] = (list(titulos), cabecera)
    while len(_LISTAS) > _LISTAS_MAX:
        _LISTAS.pop(next(iter(_LISTAS)), None)
    _recordar_vuelta(clave[0], clave[1], ("lista",))



def _recordar(titulo, cabecera: str = "") -> None:
    """Deja la ficha en memoria (y tira la mas vieja si hay demasiadas)."""
    _FICHAS.pop(titulo.id, None)        # reinsertar la deja la ultima
    _FICHAS[titulo.id] = titulo
    while len(_FICHAS) > _FICHAS_MAX:
        _FICHAS.pop(next(iter(_FICHAS)), None)
    if cabecera:
        _CABECERAS.pop(titulo.id, None)
        _CABECERAS[titulo.id] = cabecera
        while len(_CABECERAS) > _FICHAS_MAX:
            _CABECERAS.pop(next(iter(_CABECERAS)), None)


def _recordar_ultimo(titulo, ficheros, cabecera: str) -> None:
    """Apunta el ultimo aviso mandado: es lo que se reenvia al reiniciar.

    Se guarda la ficha y los hashes del lote (no el texto: los filtros de cada
    chat pueden cambiar el pie), asi que al arrancar se vuelve a pintar igual
    que lo haria `_enviar_lote`.
    """
    almacen.fijar_estado("ultimo_aviso", json.dumps({
        "titulo": int(titulo.id),
        "ficheros": [fichero.hash for fichero in ficheros],
        "cabecera": cabecera,
        "cuando": almacen.ahora(),
    }))


def _ultimo_aviso() -> dict | None:
    """El aviso apuntado por `_recordar_ultimo`, o None si no hay o esta roto."""
    guardado = almacen.leer_estado("ultimo_aviso")
    if not guardado:
        return None
    try:
        datos = json.loads(guardado)
    except (TypeError, ValueError):
        LOG.warning("el ultimo aviso guardado no es JSON valido: %r", guardado)
        return None
    if not isinstance(datos, dict) or not datos.get("titulo"):
        return None
    return datos


def _releases_de_la_ficha(titulo) -> list:
    """Las releases de la ficha, agrupadas: una por bloque de la web.

    Se quitan las BSO sueltas que arrastra la ficha (un disco de musica no es
    una release de la pelicula), salvo en las fichas de musica, y se agrupan
    los ficheros por calidad, codecs, ripper y temporada: un boton por release,
    no por capitulo.
    """
    ficheros = formato.distintas(titulo.ficheros)
    if titulo.tipo != "music":
        ficheros = [fichero for fichero in ficheros if not fichero.es_musica]
    return hispashare.releases(ficheros)


# --- teclado y envio --------------------------------------------------------
#: Tope de botones de "añadir" en un aviso: un lote de diez episodios se pide
#: desde la ficha, que es donde la release entera tiene su boton.
MAX_BOTONES_AVISO = 6
#: Cuantos capitulos encarga el boton "ultimos" (ULTIMOS_CAPITULOS en .env).
ULTIMOS = max(1, _entero("ULTIMOS_CAPITULOS", 3))
#: Capitulos por pagina del selector. Telegram corta en 100 botones y una ficha
#: real llega a tener 700 ficheros: ni se leen ni se pulsan de una vez.
CAPITULOS_PAGINA = 12
#: A partir de aqui se pregunta antes de encargar o de seguir una serie entera:
#: un boton no deberia meter trescientos capitulos en seguimiento sin avisar.
AVISO_FICHEROS = 4
AVISO_TEMPORADAS = 3
AVISO_GB = 10
#: GB decimales, como los tamanos de la web (`novedades.GB`).
GB = novedades.GB
#: Icono de "Ver ficha completa": el logo de Telegram no existe como emoji —solo
#: como sticker o emoji personalizado— y el texto de un boton no admite emojis
#: personalizados, asi que se queda el circulo azul del logo.
ICONO_FICHA = "🔵"


def _temporada_de_boton(titulo, release) -> int | None:
    """Temporada que se pone en seguimiento al pulsar el boton de Sonarr.

    Vale para una release entera (la ficha) y para un fichero suelto (el
    aviso): los dos dicen su temporada.
    """
    if release.temporada is not None:
        return int(release.temporada)
    anunciadas = titulo.temporadas
    return anunciadas[0] if len(anunciadas) == 1 else None


def _etiqueta_boton(release) -> str:
    """'WEB-DL 1080p x265 · LWTL': la release con lo que la distingue.

    La release sola no basta: una ficha puede tener dos bloques "WEB-DL 1080p"
    que solo cambian en el codec o el ripper, y sus botones se llamarian igual
    (se pediria a ciegas). Con el codec y el ripper delante, cada boton se
    distingue solo, sin tener que recurrir al tamaño.
    """
    partes = [release.etiqueta]
    if release.video and release.video.lower() not in release.etiqueta.lower():
        partes.append(release.video)
    texto = " ".join(partes)
    if release.ripper:
        texto += f" · {release.ripper}"
    return texto


def _servicio(titulo):
    """El *arr que gestiona esta ficha: Sonarr si es serie, Radarr si no.

    Todo lo que decide entre Radarr y Sonarr pasa por aqui —el texto del
    boton, su `callback_data`, que botones salen y a quien se le pide el
    alta—: si cada sitio mirase el tipo por su cuenta, un dia el boton diria
    una cosa y el alta haria otra. La regla vive en `Titulo.es_serie`.
    """
    return arr.SONARR if titulo.es_serie else arr.RADARR


def _texto_quiero(titulo, release, varias: bool = False) -> str:
    """'🔥 ¡Lo quiero!': el boton de la notificacion, sin mas.

    Es el unico camino de la notificacion hacia la descarga: en una pelicula
    captura la release entera y en una serie abre su submenu, asi que el texto
    no tiene que explicar nada. Solo cuando el aviso trae varias releases —dos
    ripeos anunciados el mismo dia— el boton dice cual pide: el servicio, los
    capitulos y lo que distingue a esa release. Igual que antes, si ni asi cabe
    en los 64 caracteres de un boton, se queda con la temporada y, si tampoco,
    con la etiqueta sola.
    """
    if not varias:
        return "🔥 ¡Lo quiero!"
    etiqueta = _etiqueta_boton(release)
    servicio = _servicio(titulo)
    if not titulo.es_serie:
        texto = f"🔥 ¡Lo quiero! · {servicio.titulo} · {etiqueta}"
        total = int(getattr(release, "total", 1) or 1)
        if total > 1:
            texto += f" · {total} ficheros"
        return texto[:64]

    temporada = _temporada_de_boton(titulo, release)
    candidatos: list[str] = []
    rango = formato.episodios(release.capitulos) if release.capitulos else ""
    # un rango partido ("T07E01, T07E03-E31") ocupa media pantalla en el boton:
    # ahi se queda la temporada, que el detalle ya esta en el texto del aviso
    if rango and "," not in rango:
        candidatos.append(
            f"🔥 ¡Lo quiero! · {servicio.titulo} · {rango} · {etiqueta}")
    if temporada is not None:
        candidatos.append(
            f"🔥 ¡Lo quiero! · {servicio.titulo} · T{int(temporada):02d} · "
            f"{etiqueta}")
    candidatos.append(f"🔥 ¡Lo quiero! · {servicio.titulo} · {etiqueta}")
    return next((texto for texto in candidatos if len(texto) <= 64),
                candidatos[-1][:64])



def _datos_boton(titulo, release, grupo: bool = False, modo: str = "") -> str:
    """`callback_data` del boton: 'r:123:hash', 'sg:123:hash:2' o 'sa:…'.

    La letra distingue lo que se puede pedir: sin letra, **ese fichero** (lo
    que anuncia el aviso de una serie); `g`, **la release entera** que lo
    contiene (en una pelicula es lo que pide ya el boton del aviso, porque lo
    anunciado es la pelicula); `a`, el **alta sin descargar** con la temporada
    del aviso en seguimiento; y `t`, el alta de la **serie completa**. Las
    cuatro caben en los 64 bytes de Telegram. `grupo` sigue valiendo para los
    botones que ya estan mandados.
    """
    marca = modo or ("g" if grupo else "")
    if titulo.es_serie:
        temporada = _temporada_de_boton(titulo, release) or 0
        return f"s{marca}:{titulo.id}:{release.hash}:{temporada}"
    return f"r{marca}:{titulo.id}:{release.hash}"


def _datos_volver(titulo, release, pagina: int, volver: str = "") -> str:
    """`callback_data` de "‹ Volver": el submenu de esa release, en su pagina.

    La vuelta solo se pega cuando hay de donde volver —"aviso" si el submenu
    salio de una notificacion—, para que el callback no acabe en ":" y siga
    midiendo lo mismo de siempre.
    """
    datos = f"d:{titulo.id}:{release.hash}:{int(pagina or 0)}"
    return f"{datos}:{volver}" if volver else datos


def _anunciados(titulo, ficheros) -> list[tuple]:
    """[(fichero, release)] de lo anunciado, una entrada por release.

    Lo anunciado en un lote son ficheros sueltos —un capitulo nuevo, o los tres
    de la semana— y la descarga se decide por release: en una serie, los tres
    capitulos son el mismo boton (su submenu trae "ultimos" y "elegir
    capitulo"); en una pelicula, dos ficheros de la misma release serian dos
    botones para lo mismo. Los dos ripeos de una pelicula anunciados a la vez
    siguen cada uno con el suyo, que no son la misma release.
    """
    por_hash: dict = {}
    for release in _releases_de_la_ficha(titulo):
        por_hash[release.hash] = release
        for fichero in release.ficheros:
            por_hash[fichero.hash] = release
    anunciados: list[tuple] = []
    vistas: set = set()
    for fichero in ficheros:
        release = por_hash.get(fichero.hash)
        clave = release.hash if release is not None else fichero.hash
        if clave in vistas:
            continue
        vistas.add(clave)
        anunciados.append((fichero, release))
    return anunciados


def _texto_seguir(title_id: int) -> str:
    """La etiqueta del botón de comentarios, según si la ficha se sigue.

    El seguimiento es global (no por chat): el bot mira la ficha una vez y el
    aviso va a todos los chats con avisos. Un chat que no quiera comentarios
    tiene /baja; lo que no tendría sentido es mirar la misma ficha dos veces
    porque la sigan dos chats.
    """
    return ("🔕 Dejar de seguir los comentarios" if almacen.sigue(title_id)
            else "👀 Seguir comentarios")


def _boton_seguir(title_id: int, pagina: int = -1) -> InlineKeyboardButton:
    """El botón de seguir/dejar de seguir, con la página de la ficha a cuestas.

    `pagina` es la de la ficha que se está viendo (para repintarla en el sitio
    al pulsar) o -1 cuando el botón va en el aviso de comentarios, que no es
    una ficha y solo cambia su teclado.
    """
    accion = "off" if almacen.sigue(title_id) else "on"
    datos = f"c:{accion}:{int(title_id)}:{int(pagina)}"
    return InlineKeyboardButton(_texto_seguir(title_id)[:64],
                                callback_data=datos)


def _teclado(titulo, ficheros, total: int = 0) -> InlineKeyboardMarkup:
    """La notificacion de una novedad: pedirla, ver la ficha y abrir la web.

    Un "🔥 ¡Lo quiero!" por release de la lista: el aviso le pasa solo la del
    texto (si el lote trae dos calidades, la otra esta en "Ver ficha completa").
    En una pelicula encarga la release entera —lo anunciado es la pelicula— y en
    una serie abre su submenu de descargas, que es donde estan la release, los
    ultimos capitulos y el alta en el *arr. En una pelicula, al lado va "⚙️
    Otras opciones", que es ese mismo submenu (dejarla en Radarr sin bajar
    nada). El texto solo dice cual se pide cuando la lista trae varias releases.
    """
    filas = []
    servicio = _servicio(titulo)
    if servicio.configurado:
        anunciados = _anunciados(titulo, ficheros)
        varias = len(anunciados) > 1
        for fichero, release in anunciados[:MAX_BOTONES_AVISO]:
            submenu = f"d:{titulo.id}:{fichero.hash}"
            # el "¡Lo quiero!" de una serie no encarga a ciegas: abre el
            # submenu, que ya ofrece la release, los ultimos y el capitulo
            datos = (submenu if titulo.es_serie
                     else _datos_boton(titulo, fichero, modo="g"))
            quiere = InlineKeyboardButton(
                _texto_quiero(titulo, release or fichero, varias),
                callback_data=datos)
            if titulo.es_serie:
                filas.append([quiere])
            else:
                filas.append([quiere,
                              InlineKeyboardButton("⚙️ Otras opciones",
                                                   callback_data=submenu)])

    if total == 1:
        etiqueta = f"{ICONO_FICHA} Ver ficha completa · 1 release"
    elif total > 1:
        etiqueta = f"{ICONO_FICHA} Ver ficha completa · {total} releases"
    else:
        etiqueta = f"{ICONO_FICHA} Ver ficha completa"
    filas.append([InlineKeyboardButton(etiqueta[:64],
                                       callback_data=f"f:{titulo.id}")])
    filas.append([_boton_seguir(titulo.id)])
    filas.append([InlineKeyboardButton("🔗 Ver en Hispashare", url=titulo.enlace)])
    return InlineKeyboardMarkup(filas)


def _distintivo(release, hueco: int) -> str:
    """El dato que separa dos botones con la misma cabecera, si cabe.

    Dos temporadas de la misma calidad y el mismo ripper se llaman igual en la
    ficha: el tamaño no dice cual es cual, pero el capitulo si. Se prueba el
    tramo ("T02E01-E09"), luego la temporada y, si no cabe (o no hay
    temporada), el tamaño.
    """
    candidatos: list[str] = []
    rango = formato.episodios(release.capitulos) if release.capitulos else ""
    if rango and "," not in rango:
        candidatos.append(rango)
    if release.temporada is not None:
        candidatos.append(f"T{int(release.temporada):02d}")
    candidatos.append(formato.tamano(release.tamano))
    return next((texto for texto in candidatos if len(texto) <= hueco),
                candidatos[-1][:max(hueco, 0)])


def _teclado_ficha(titulo, releases, pagina: int, paginas: int,
                   volver: str = "") -> InlineKeyboardMarkup:
    """Un boton por release de la pagina, la navegacion y el enlace a la web.

    `releases` son releases agrupadas: cada boton encarga la release entera
    (sus ocho capitulos, no uno). El boton se llama como la cabecera en
    negrita de la release —calidad, codecs y ripper—, que es la que se acaba de
    leer encima: no repite capitulos ni servicio, que ya estan en el texto. Si
    dos releases de la pagina se llaman igual (dos temporadas de la misma
    calidad, o una ficha vieja con cuatro "HDrip" del mismo ripper), el boton
    añade lo que las separa —el tramo de capitulos o la temporada y, si no
    cabe, el tamaño—: si no, se pide a ciegas y acaba bajando el fichero de
    127 KB. Con `volver`, la ficha devuelve el mensaje a lo que habia antes:
    la notificacion de la novedad ("aviso") o la lista de /novedades o
    /buscar ("lista").
    """
    filas = []
    servicio = _servicio(titulo)
    if servicio.configurado:
        textos = [f"➕ {formato.titular(release)}" for release in releases]
        repetidos = {texto for texto in textos if textos.count(texto) > 1}
        for release, texto in zip(releases, textos):
            if texto in repetidos:
                if 61 - len(texto) < 3:
                    # la cabecera no deja ni para " · T02": se acorta a la
                    # release sola, que es lo que de verdad la distingue
                    texto = f"➕ {release.etiqueta}"
                hueco = 61 - len(texto)          # 64 menos " · " y el texto
                texto = f"{texto} · {_distintivo(release, max(hueco, 0))}"
            filas.append([InlineKeyboardButton(
                texto[:64],
                callback_data=_datos_boton(titulo, release, grupo=True))])
    if paginas > 1:
        nav = []
        if pagina > 0:
            nav.append(InlineKeyboardButton(
                "‹ Anterior", callback_data=f"f:{titulo.id}:{pagina - 1}"))
        nav.append(InlineKeyboardButton(
            f"{pagina + 1}/{paginas}", callback_data=f"f:{titulo.id}:{pagina}"))
        if pagina < paginas - 1:
            nav.append(InlineKeyboardButton(
                "Siguiente ›", callback_data=f"f:{titulo.id}:{pagina + 1}"))
        filas.append(nav)
    if volver:
        texto = ("‹ Volver a la notificación" if volver == "aviso"
                 else "‹ Volver a la lista")
        filas.append([InlineKeyboardButton(texto, callback_data="v")])
    filas.append([_boton_seguir(titulo.id, pagina)])
    filas.append([InlineKeyboardButton("🔗 Ver en Hispashare", url=titulo.enlace)])
    return InlineKeyboardMarkup(filas)



def _release_con(titulo, hash_fichero: str):
    """La release de la ficha que contiene ese fichero (o None).

    El menu se abre desde un aviso (que anuncia un fichero suelto) y desde la
    ficha (que ya pide la release entera): buscando por el hash del fichero
    valen las dos, y luego todo el submenu razona sobre la release. El hash de
    una release es el de su primer fichero (`Release.hash`), asi que tambien
    vale el que llevan los botones de la ficha.
    """
    for release in _releases_de_la_ficha(titulo):
        if release.hash == hash_fichero:
            return release
        if any(fichero.hash == hash_fichero for fichero in release.ficheros):
            return release
    return None


def _capitulos_de(release) -> list:
    """Los ficheros de una release en orden de capitulo, no de publicacion."""
    return sorted(release.ficheros,
                  key=lambda fichero: (int(fichero.temporada or 0),
                                       (fichero.episodios or (0,))[0],
                                       fichero.hash))


def _ultimos(ficheros, cuantos: int = ULTIMOS) -> list:
    """Los `cuantos` capitulos mas recientes, uno por capitulo.

    Va en el orden de la ficha (temporada y capitulo mas altos primero) y no
    repite capitulo: si la release trae el REPACK y el original del mismo
    episodio, se queda el que va delante, que es el que conviene encargar.
    """
    elegidos: list = []
    vistos: set[tuple[int, int]] = set()
    for fichero in novedades.orden_ficha(ficheros):
        clave = (int(fichero.temporada or 0), max(fichero.episodios or (0,)))
        if clave in vistos:
            continue
        vistos.add(clave)
        elegidos.append(fichero)
        if len(elegidos) >= cuantos:
            break
    return elegidos


def _nombre_con_anyo(titulo) -> str:
    """'South Park (1997)': la ficha en una linea, para cabeceras cortas."""
    nombre = formato.esc(titulo.nombre_base)
    return f"{nombre} ({titulo.anyo})" if titulo.anyo else nombre


def _texto_detalle(titulo, release) -> str:
    """La ficha y la release elegida, para escoger que se hace con ella."""
    texto = (f"<b>{_nombre_con_anyo(titulo)}</b>\n\n"
             f"{formato.linea_release(release)}\n\n")
    if titulo.es_serie and len(release.ficheros) > 1:
        return texto + ("<i>Encárgala entera, quédate con unos capítulos o "
                        "déjala en Sonarr sin bajar nada.</i>")
    return texto + ("<i>Encárgala ahora o déjala en el *arr sin bajar "
                    "nada.</i>")


def _teclado_detalle(titulo, release, pagina: int = 0,
                     volver: str = "ficha") -> InlineKeyboardMarkup:
    """El submenu de descargas de una release.

    Lo abre el "¡Lo quiero!" de una serie —y "⚙️ Otras opciones" en una
    pelicula— y ofrece todo lo que se puede hacer con esa release: capturarla
    entera, quedarse con los ultimos capitulos, elegir uno concreto, darla de
    alta en su *arr sin bajar nada (esa temporada o la serie completa), abrir
    la ficha completa o la web. La captura entera y el alta de la serie
    completa preguntan antes cuando son grandes (`q:` y `qt:`): un boton no
    deberia poner trescientos capitulos en cola sin decir cuanto va a caer. Si
    la ficha no dice temporada (un documental de una entrega, una pelicula),
    los dos altas serian lo mismo y sale una sola.

    `volver` dice adonde lleva el ultimo boton: "aviso", a la notificacion que
    abrio el submenu (se repinta en el mismo mensaje), y "ficha", a la ficha
    (para los botones mandados antes de este menu).
    """
    filas = []
    total = len(release.ficheros)
    servicio = _servicio(titulo)
    icono = "📺" if titulo.es_serie else "🎬"
    if servicio.configurado:
        if not titulo.es_serie:
            etiqueta = "🎯 Capturar la release"
        elif total > 1:
            etiqueta = f"🎯 Capturar la release ({total} ficheros)"
        else:
            etiqueta = "🎯 Capturar la release (1 fichero)"
        if total > AVISO_FICHEROS or int(release.tamano or 0) > AVISO_GB * GB:
            filas.append([InlineKeyboardButton(
                etiqueta[:64],
                callback_data=f"q:{titulo.id}:{release.hash}:{pagina}")])
        else:
            filas.append([InlineKeyboardButton(
                etiqueta[:64],
                callback_data=_datos_boton(titulo, release, modo="g"))])
        if titulo.es_serie and total > 1:
            filas.append([
                InlineKeyboardButton(
                    f"🆕 Últimos {min(ULTIMOS, total)} capítulos"[:64],
                    callback_data=_datos_boton(titulo, release, modo="u")),
                InlineKeyboardButton(
                    "📺 Elegir capítulo",
                    callback_data=f"p:{titulo.id}:{release.hash}:{pagina}:0"),
            ])
        temporada = _temporada_de_boton(titulo, release)
        if titulo.es_serie and temporada is not None:
            filas.append([InlineKeyboardButton(
                f"{icono} Monitorizar T{int(temporada):02d} con "
                f"{servicio.titulo}"[:64],
                callback_data=_datos_boton(titulo, release, modo="a"))])
            completa = (f"{icono} Monitorizar la serie completa con "
                        f"{servicio.titulo}")
            if len(titulo.temporadas) > AVISO_TEMPORADAS:
                filas.append([InlineKeyboardButton(
                    completa[:64],
                    callback_data=f"qt:{titulo.id}:{release.hash}:{pagina}")])
            else:
                filas.append([InlineKeyboardButton(
                    completa[:64],
                    callback_data=_datos_boton(titulo, release, modo="t"))])
        else:
            filas.append([InlineKeyboardButton(
                f"{icono} Monitorizar con {servicio.titulo}"[:64],
                callback_data=_datos_boton(titulo, release, modo="t"))])
    filas.append([InlineKeyboardButton(f"{ICONO_FICHA} Ver ficha completa",
                                       callback_data=f"f:{titulo.id}:{pagina}")])
    filas.append([InlineKeyboardButton("🔗 Ver en Hispashare", url=titulo.enlace)])
    if volver == "aviso":
        filas.append([InlineKeyboardButton("↩️ Volver a la notificación",
                                           callback_data="v")])
    else:
        filas.append([InlineKeyboardButton(
            "‹ Volver a la ficha", callback_data=f"f:{titulo.id}:{pagina}")])
    return InlineKeyboardMarkup(filas)



def _texto_capitulos(titulo, release, pagina: int, paginas: int) -> str:
    """La ficha y el bloque, con la rejilla de capitulos debajo."""
    texto = (f"<b>{_nombre_con_anyo(titulo)}</b>\n\n"
             f"<i>{formato.esc(formato.titular(release))}</i>\n\n"
             "Elige el capítulo: se encarga ese fichero solo.")
    if paginas > 1:
        texto += f" ({pagina + 1}/{paginas})"
    return texto


def _teclado_capitulos(titulo, release, pagina_ficha: int,
                       pagina: int, volver: str = "") -> InlineKeyboardMarkup:
    """Rejilla de capitulos (dos por fila, doce por pagina) y su navegacion.

    Un boton por fichero, con el capitulo y su tamaño: pedir uno solo es la
    forma de no bajarse ocho capitulos para ver el primero. Con cientos de
    ficheros (una ficha real llega a 700) hay que paginar: Telegram corta en
    100 botones y la lista deja de leerse mucho antes. "‹ Volver" devuelve al
    submenu de descargas y, si `volver` viene de un aviso ("aviso"), el
    submenu que se repinta ofrece la vuelta a la notificacion.
    """
    ficheros = _capitulos_de(release)
    paginas = max(1, -(-len(ficheros) // CAPITULOS_PAGINA))
    pagina = max(0, min(pagina, paginas - 1))
    desde = pagina * CAPITULOS_PAGINA
    botones = []
    for fichero in ficheros[desde:desde + CAPITULOS_PAGINA]:
        texto = (formato.episodios(fichero.capitulos)
                 if fichero.capitulos else "Fichero")
        if fichero.tamano:
            texto += f" · {formato.tamano(fichero.tamano)}"
        botones.append(InlineKeyboardButton(
            texto[:64], callback_data=_datos_boton(titulo, fichero)))
    filas = [botones[inicio:inicio + 2]
             for inicio in range(0, len(botones), 2)]
    if paginas > 1:
        filas.append([
            InlineKeyboardButton(
                "‹", callback_data=f"p:{titulo.id}:{release.hash}:"
                                   f"{pagina_ficha}:{max(0, pagina - 1)}"),
            InlineKeyboardButton(
                f"{pagina + 1}/{paginas}",
                callback_data=f"p:{titulo.id}:{release.hash}:"
                              f"{pagina_ficha}:{pagina}"),
            InlineKeyboardButton(
                "›", callback_data=f"p:{titulo.id}:{release.hash}:"
                                   f"{pagina_ficha}:{min(paginas - 1, pagina + 1)}"),
        ])
    filas.append([InlineKeyboardButton(
        "‹ Volver al submenú de descargas",
        callback_data=_datos_volver(titulo, release, pagina_ficha, volver))])
    return InlineKeyboardMarkup(filas)



def _texto_confirmar(titulo, release, serie_completa: bool) -> str:
    """La pregunta de antes de encargar mucho o de seguir una serie entera."""
    if serie_completa:
        cuantas = len(titulo.temporadas)
        texto = (f"<b>¿Poner las {cuantas} temporadas de "
                 f"{_nombre_con_anyo(titulo)} en seguimiento?</b>\n\n")
        texto += ("Se marcan todas las temporadas y sus capítulos. No se "
                  "descarga nada ahora: irá entrando lo que se anuncie.\n\n")
    else:
        texto = (f"<b>¿Encargar los {len(release.ficheros)} ficheros de esta "
                 "release?</b>\n\n")
        texto += ("Van todos de golpe a la cola del cliente: si la conexión es "
                  "justa, la cola se atasca.\n\n")
    return texto + f"<i>{formato.linea_release(release)}</i>"


def _teclado_confirmar(titulo, release, pagina: int, serie_completa: bool,
                       volver: str = "") -> InlineKeyboardMarkup:
    """Sí (repetido tal cual) o no (vuelta al submenu, sin cambiar nada)."""
    if serie_completa:
        si = InlineKeyboardButton(
            "👁️ Sí, la serie completa",
            callback_data=_datos_boton(titulo, release, modo="t"))
    else:
        si = InlineKeyboardButton(
            "🎯 Sí, encargarlos todos",
            callback_data=_datos_boton(titulo, release, modo="g"))
    no = InlineKeyboardButton(
        "‹ No", callback_data=_datos_volver(titulo, release, pagina, volver))
    return InlineKeyboardMarkup([[si], [no]])



def _teclado_lista(titulos, maximo: int = 8,
                   buscar: bool = False) -> InlineKeyboardMarkup | None:
    """Un boton por ficha de /novedades o /buscar: abre su ficha en el bot.

    Con `buscar` se anade al final "🔎 Buscar otra", que vuelve a pedir el
    texto: asi se busca sin salir de la conversacion ni subir a por el menu.
    """
    filas = []
    for numero, titulo in enumerate(titulos[:maximo], 1):
        nombre = titulo.nombre_base
        if titulo.anyo:
            nombre += f" ({titulo.anyo})"
        filas.append([InlineKeyboardButton(
            f"{numero} · {nombre}"[:64], callback_data=f"f:{titulo.id}")])
    if buscar:
        filas.append([InlineKeyboardButton("🔎 Buscar otra", callback_data="b")])
    return InlineKeyboardMarkup(filas) if filas else None


async def _mandar(app, chat_id: int, titulo, texto: str, teclado):
    """Manda la ficha como foto; si la portada falla, cae a mensaje de texto.

    Devuelve el mensaje mandado: su id es lo que engancha el "‹ Volver" de la
    ficha y del submenu con el aviso del que salieron.
    """
    if titulo.cover:
        try:
            return await app.bot.send_photo(chat_id=chat_id, photo=titulo.cover,
                                            caption=texto,
                                            parse_mode=ParseMode.HTML,
                                            reply_markup=teclado)
        except BadRequest as error:
            LOG.debug("Telegram no pudo bajar la portada de %s: %s",
                      titulo.id, error)

        datos = await asyncio.to_thread(hispashare.portada, titulo.cover)
        if datos:
            flujo = io.BytesIO(datos)
            flujo.name = "cover.jpg"
            return await app.bot.send_photo(chat_id=chat_id, photo=flujo,
                                            caption=texto,
                                            parse_mode=ParseMode.HTML,
                                            reply_markup=teclado)

    return await app.bot.send_message(chat_id=chat_id, text=texto,
                                      parse_mode=ParseMode.HTML,
                                      reply_markup=teclado,
                                      disable_web_page_preview=True)



async def _avisar(app, titulo, ficheros: list, cabecera: str,
                  previo: str = "") -> int:
    """Manda el aviso de una ficha a cada chat suscrito, con sus filtros.

    `ficheros` son los del lote (lo que acaba de publicarse); `cabecera`, la
    linea de la novedad; y `previo`, si viene, un mensaje corto delante de la
    ficha (lo usa el reenvio del arranque).
    """
    # lo que abrirá el botón "🔵 Ver ficha completa": las releases de la ficha tal
    # cual, sin los filtros de cada chat (los filtros deciden si hay aviso, no
    # qué se puede elegir dentro de la ficha), ya agrupadas por bloque
    todas = _releases_de_la_ficha(titulo)
    _recordar(titulo, cabecera)
    enviados = 0
    for chat in almacen.activos():
        # el texto cuenta la novedad del lote; el aviso se manda al chat solo
        # si algo de la ficha encaja con sus filtros
        anunciadas = novedades.filtrar(titulo, ficheros, chat)
        aceptados = novedades.filtrar(titulo, titulo.ficheros, chat)
        if not aceptados:
            continue
        aceptadas = {fichero.hash for fichero in aceptados}
        destacada = next((fichero for fichero in anunciadas
                          if fichero.hash in aceptadas), None)
        if destacada is None:
            # la novedad no encaja en los filtros del chat: se enseña la mejor
            # release que sí encaje, como se hacia antes de separar las dos
            destacada = aceptados[0]
        # el aviso lleva un solo "🔥 ¡Lo quiero!": el de la release que cuenta el
        # texto. Las otras calidades del lote (y el resto de la ficha) se piden
        # desde "🔵 Ver ficha completa", que es donde estan todas
        botones = [destacada]
        if previo:
            try:
                await app.bot.send_message(chat_id=int(chat["chat_id"]),
                                           text=previo,
                                           parse_mode=ParseMode.HTML,
                                           disable_web_page_preview=True)
            except Forbidden:
                almacen.guardar(chat["chat_id"], activo=0)
                LOG.warning("el chat %s ha bloqueado el bot: avisos "
                            "desactivados", chat["chat_id"])
                continue
            except TelegramError as error:
                LOG.warning("no pude avisar al chat %s del reinicio: %s",
                            chat["chat_id"], error)
        texto, _ = formato.ficha(titulo, [destacada], cabecera, total=len(todas))
        teclado = _teclado(titulo, botones, len(todas))
        try:
            mensaje = await _mandar(app, int(chat["chat_id"]), titulo, texto,
                                    teclado)
        except Forbidden:
            almacen.guardar(chat["chat_id"], activo=0)
            LOG.warning("el chat %s ha bloqueado el bot: avisos desactivados",
                        chat["chat_id"])
            continue
        except TelegramError as error:
            LOG.warning("no pude avisar al chat %s: %s", chat["chat_id"], error)
            continue
        # el mensaje recuerda de que ficha era: es lo que repinta su "‹ Volver"
        # (tambien en la ficha reenviada al arrancar)
        _recordar_vuelta(chat["chat_id"], getattr(mensaje, "message_id", 0),
                         ("aviso", titulo.id,
                          tuple(fichero.hash for fichero in botones)))
        enviados += 1

        await asyncio.sleep(ESPERA_ENVIO)
    return enviados


async def _enviar_lote(app, lote: dict) -> int:
    """Manda un aviso y, si salio, lo apunta como el ultimo (para el reinicio)."""
    titulo = lote["titulo"]
    cabecera = formato.etiqueta(lote["etiqueta"], lote["detalle"])
    enviados = await _avisar(app, titulo, lote["ficheros"], cabecera)
    if enviados:
        _recordar_ultimo(titulo, lote["ficheros"], cabecera)
    return enviados


async def _pasada(app=None, avisar: bool = True) -> dict:
    """Detecta novedades y, si hay app de Telegram, las manda."""
    lotes, resumen = await asyncio.to_thread(detectar)
    enviados = 0
    if avisar and app is not None:
        for lote in lotes:
            enviados += await _enviar_lote(app, lote)
    resumen["enviados"] = enviados
    return resumen


async def _sonda(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Trabajo periodico: una pasada y a callar."""
    try:
        resumen = await _pasada(context.application)
        if resumen["lotes"] or resumen["semilla"]:
            LOG.info("pasada: %s ficha(s), %s fichero(s) nuevo(s), %s aviso(s)",
                     resumen["titulos"], resumen["ficheros"], resumen["lotes"])
    except hispashare.SinCuota as error:
        LOG.warning("pasada aplazada: %s", error)
    except hispashare.ErrorHispashare as error:
        LOG.error("la API de Hispashare fallo: %s", error)
    except Exception:                               # noqa: BLE001
        LOG.exception("la pasada fallo de forma inesperada")


# --- comentarios: mirar las fichas seguidas y avisar de lo nuevo -------------
def _teclado_comentarios(title_id: int) -> InlineKeyboardMarkup:
    """Los botones del aviso de comentarios: la ficha, la web y seguir o no."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{ICONO_FICHA} Ver ficha completa",
                              callback_data=f"f:{int(title_id)}")],
        [InlineKeyboardButton("💬 Ver en Hispashare",
                              url=formato.enlace_ficha(title_id))],
        [_boton_seguir(title_id, -1)],
    ])


def _con_anyo(nombre: str, anyo) -> str:
    """'Black Clover (2017)': el nombre con el año, pero sin repetirlo.

    La API a veces ya bautiza la ficha con el año dentro (`Scrubs (2026)
    (Temporadas 1-2)`) y `seguidas.nombre` se guarda ya compuesto, asi que el
    año se pega solo si no aparece como numero suelto: si no, el aviso diria
    `Black Clover (2017) (2017)`.
    """
    nombre = str(nombre or "").strip()
    if not nombre or not anyo:
        return nombre
    if re.search(rf"(?<!\d){int(anyo)}(?!\d)", nombre):
        return nombre
    return f"{nombre} ({anyo})"


def _nombre_de_ficha(title_id: int) -> str:
    """'Pulp Fiction (1994)': el nombre que se guarda al seguir una ficha.

    Sale de la memoria (la ficha que se acaba de abrir) o de la base; si no
    hay ni una cosa ni otra, vacio: el aviso dice "comentarios nuevos" y
    punto, y el nombre se rellena en la siguiente pasada.
    """
    titulo = _FICHAS.get(int(title_id))
    if titulo is not None:
        return _con_anyo(titulo.nombre_base, titulo.anyo)
    guardada = almacen.ficha(int(title_id)) or {}
    return _con_anyo(guardada.get("nombre") or "", guardada.get("anyo"))


def _ficha_del_aviso(fila: dict) -> str:
    """El nombre de la ficha de un comentario guardado (con el año, si lo hay).

    `ficha` es el nombre de `seguidas` (ya compuesto: `Black Clover (2017)`) o,
    si a esa ficha no se le apunto nombre, el de `titulos`, que a veces no lleva
    año: por eso se pasa por `_con_anyo()`.
    """
    return _con_anyo(fila.get("ficha") or "", fila.get("anyo"))


async def _avisar_comentarios(app) -> int:
    """Un aviso por ficha con los comentarios pendientes, a cada chat activo.

    Se agrupa por ficha: si alguien comenta cinco veces entre dos tandas, llega
    un mensaje con los cinco, no cinco mensajes. Los que no llegan a ningun
    chat se quedan pendientes y se reintentan en la siguiente tanda.
    """
    pendientes = await asyncio.to_thread(almacen.comentarios_pendientes)
    if not pendientes:
        return 0
    por_ficha: dict[int, list[dict]] = {}
    for fila in pendientes:
        por_ficha.setdefault(int(fila["title_id"]), []).append(fila)
    enviados = 0
    for title_id, filas in por_ficha.items():
        filas.sort(key=lambda fila: int(fila["comment_id"]))
        texto = formato.comentarios_nuevos(_ficha_del_aviso(filas[0]), filas,
                                           COMENTARIOS_AVISO)
        teclado = _teclado_comentarios(title_id)
        mandados = 0
        for chat in almacen.activos():
            try:
                await app.bot.send_message(
                    chat_id=int(chat["chat_id"]), text=texto,
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True, reply_markup=teclado)
            except Forbidden:
                almacen.guardar(chat["chat_id"], activo=0)
                LOG.warning("el chat %s ha bloqueado el bot: avisos "
                            "desactivados", chat["chat_id"])
                continue
            except TelegramError as error:
                LOG.warning("no pude avisar al chat %s de los comentarios: %s",
                            chat["chat_id"], error)
                continue
            mandados += 1
            await asyncio.sleep(ESPERA_ENVIO)
        if mandados:
            await asyncio.to_thread(
                almacen.marcar_avisados,
                [int(fila["comment_id"]) for fila in filas])
            enviados += mandados
    return enviados


async def _sondear_comentarios(app=None, avisar: bool = True) -> dict:
    """Mira los comentarios de la tanda de fichas seguidas que toca.

    `almacen.seguidas()` pone delante las que hace mas tiempo que no se miran,
    asi que con mas fichas que hueco en una tanda la rotacion va pasando por
    todas. La primera vuelta de una ficha recien seguida apunta el historico en
    silencio: avisar de los catorce comentarios viejos de una pelicula de 1994
    al pulsar el boton no es un aviso, es una inundacion.
    """
    fichas = (await asyncio.to_thread(almacen.seguidas))[:COMENTARIOS_TANDA]
    resumen = {"fichas": len(fichas), "nuevos": 0, "avisos": 0, "errores": 0}
    for fila in fichas:
        title_id = int(fila["title_id"])
        primera = int(fila.get("comentario") or -1) < 0
        try:
            lista = await asyncio.to_thread(comentarios.pedir, title_id)
        except comentarios.ErrorComentarios as error:
            # la linea base se queda como estaba (no hay nada que apuntar) y la
            # ficha pasa al final de la rotacion, para no atascar la tanda
            resumen["errores"] += 1
            LOG.warning("comentarios de la ficha %s: %s", title_id, error)
            await asyncio.to_thread(almacen.marcar_chequeo, title_id, False)
            continue
        nuevos = await asyncio.to_thread(almacen.apuntar_comentarios, lista,
                                         avisados=primera)
        if not lista:
            # sin comentarios no hay historico que apuntar (la funcion no toca
            # la ficha): la rotacion avanza a mano y, en la primera vuelta, se
            # fija la linea base
            await asyncio.to_thread(almacen.marcar_chequeo, title_id, primera)
        resumen["nuevos"] += len(nuevos)
    if fichas:
        almacen.fijar_estado("ultima_tanda", almacen.ahora())
    if avisar and app is not None:
        resumen["avisos"] = await _avisar_comentarios(app)
    return resumen


async def _tanda_comentarios(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Trabajo periodico: una tanda de comentarios y a callar."""
    try:
        resumen = await _sondear_comentarios(context.application)
        if resumen["nuevos"] or resumen["errores"]:
            LOG.info("comentarios: %s ficha(s) miradas, %s nuevo(s), %s "
                     "aviso(s), %s error(es)", resumen["fichas"],
                     resumen["nuevos"], resumen["avisos"], resumen["errores"])
    except Exception:                               # noqa: BLE001
        LOG.exception("la tanda de comentarios fallo de forma inesperada")


# --- comandos ---------------------------------------------------------------
def _nombre_chat(update: Update) -> str:
    chat = update.effective_chat
    if chat is None:
        return ""
    if getattr(chat, "title", None):
        return chat.title
    usuario = update.effective_user
    return (usuario.full_name if usuario else "") or (chat.username or "")


async def _responder(update: Update, texto: str, teclado=None) -> None:
    """Manda texto troceado (4096) y deja el teclado en el ultimo trozo."""
    mensaje = update.effective_message
    if mensaje is None:
        return
    trozos = formato.trocear(texto)
    for indice, trozo in enumerate(trozos):
        await mensaje.reply_text(
            trozo, parse_mode=ParseMode.HTML, disable_web_page_preview=True,
            reply_markup=teclado if indice == len(trozos) - 1 else None)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat is not None:
        almacen.asegurar(update.effective_chat.id, _nombre_chat(update))
    await _responder(update, formato.ayuda())


async def cmd_novedades(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    limite = 10
    if context.args:
        try:
            limite = max(1, min(30, int(context.args[0])))
        except ValueError:
            pass
    aviso = await update.effective_message.reply_text("🔎 Preguntando a la API…")
    try:
        titulos = await asyncio.to_thread(hispashare.recientes, 1)
    except hispashare.ErrorHispashare as error:
        await aviso.edit_text(f"⚠️ {error}")
        return
    if not titulos:
        await aviso.edit_text("La API no ha devuelto ninguna ficha.")
        return
    elegidos = titulos[:limite]
    for titulo in elegidos:
        _recordar(titulo)               # abrir su ficha no gastara cupo
    cabecera = f"🆕 <b>Últimas {min(limite, len(titulos))} novedades</b>"
    texto = formato.resumen(elegidos, cabecera)
    trozos = formato.trocear(texto)
    await aviso.edit_text(trozos[0], parse_mode=ParseMode.HTML,
                          disable_web_page_preview=True,
                          reply_markup=_teclado_lista(elegidos))
    _recordar_lista(update.effective_chat.id, aviso.message_id, elegidos, cabecera)
    for resto in trozos[1:]:
        await _responder(update, resto)


#: Lo que se contesta a /buscar sin texto. ForceReply abre el campo de escribir
#: ya enfocado (la "ventanita") y cita este mensaje, asi que lo que llegue
#: despues es la busqueda y no hace falta teclear "/buscar" delante.
TEXTO_PEDIR = ("🔎 <b>¿Qué quieres buscar?</b>\n"
               "Escribe el título y lo busco en Hispashare.")
#: Lo que Telegram pone dentro del campo mientras no se escribe nada.
PISTA_PEDIR = "Título, saga, actor…"


async def _pedir_busqueda(mensaje) -> None:
    """Pide el texto de la busqueda con la ventanita de Telegram (ForceReply)."""
    if mensaje is None:
        return
    try:
        await mensaje.reply_text(
            TEXTO_PEDIR, parse_mode=ParseMode.HTML,
            reply_markup=ForceReply(input_field_placeholder=PISTA_PEDIR))
    except TelegramError as error:      # cliente viejo sin la pista, por ejemplo
        LOG.warning("no pude pedir el texto de la busqueda: %s", error)


async def cmd_buscar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/buscar: con texto busca y sin texto abre la ventanita para escribirlo."""
    consulta = " ".join(context.args or []).strip()
    if not consulta:
        await _pedir_busqueda(update.effective_message)
        return
    await _buscar_en_hispashare(update, consulta)


async def _buscar_en_hispashare(update: Update, consulta: str) -> None:
    """/buscar <texto> y el texto suelto: pinta los resultados con sus botones."""
    aviso = await update.effective_message.reply_text("🔎 Buscando…")
    try:
        titulos = await asyncio.to_thread(hispashare.buscar, consulta)
    except hispashare.ErrorHispashare as error:
        await aviso.edit_text(f"⚠️ {error}")
        return
    if not titulos:
        await aviso.edit_text(
            f"Sin resultados para «{formato.esc(consulta)}».\n"
            "Prueba con menos palabras: con una o dos del título suele bastar.",
            parse_mode=ParseMode.HTML)
        return
    elegidos = titulos[:10]
    for titulo in elegidos:
        _recordar(titulo)
    cabecera = f"🔎 <b>Resultados para «{formato.esc(consulta)}»</b>"
    texto = formato.resumen(elegidos, cabecera)
    trozos = formato.trocear(texto)
    await aviso.edit_text(trozos[0], parse_mode=ParseMode.HTML,
                          disable_web_page_preview=True,
                          reply_markup=_teclado_lista(elegidos, buscar=True))
    _recordar_lista(update.effective_chat.id, aviso.message_id, elegidos, cabecera)
    for resto in trozos[1:]:
        await _responder(update, resto)


def _busqueda_suelta(mensaje, context) -> bool:
    """Si el texto suelto de un mensaje es una busqueda o es charla.

    En privado cualquier mensaje vale. En un grupo solo si responde a un
    mensaje del bot —el "¿Qué quieres buscar?" o una ficha—, porque si no el
    bot contestaria a todo lo que se habla en el grupo.
    """
    if getattr(getattr(mensaje, "chat", None), "type", "") == "private":
        return True
    respuesta = getattr(mensaje, "reply_to_message", None)
    autor = getattr(respuesta, "from_user", None)
    yoid = getattr(getattr(context, "bot", None), "id", None)
    return autor is not None and yoid is not None and autor.id == yoid


async def cmd_texto(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Un mensaje de texto sin comando busca: el titulo tal cual, sin /buscar."""
    mensaje = update.effective_message
    consulta = (getattr(mensaje, "text", "") or "").strip()
    if not consulta or not _busqueda_suelta(mensaje, context):
        return
    await _buscar_en_hispashare(update, consulta)


async def cb_buscar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """El boton "🔎 Buscar otra" de los resultados: vuelve a pedir el texto."""
    consulta = update.callback_query
    await consulta.answer()
    await _pedir_busqueda(getattr(consulta, "message", None))


def _texto_filtros(chat: dict) -> str:
    tipos = novedades.tipos_del_chat(chat)
    nombres = [formato.NOMBRES_TIPO.get(tipo, tipo) for tipo in sorted(tipos)]
    maximo = float(chat.get("max_gb") or 0)
    return "\n".join([
        "<b>Filtros de este chat</b>",
        f"Tipos: {', '.join(nombres) or '—'}",
        f"Resolución mínima: {chat.get('resolucion_min') or 'cualquiera'}",
        f"Tamaño máximo: {f'{maximo:g} GB' if maximo else 'sin límite'}",
        f"Audio en español: {'sí' if int(chat.get('audio_es') or 0) else 'da igual'}",
        "",
        "Cambiar: <code>/filtrar tipo pelis,series</code> · "
        "<code>/filtrar min 1080p</code> · <code>/filtrar max 8</code> · "
        "<code>/filtrar audio es</code> · <code>/filtrar off</code>",
    ])


async def cmd_filtrar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    chat = almacen.asegurar(chat_id, _nombre_chat(update))
    argumentos = [argumento.strip().lower() for argumento in context.args or []]
    if not argumentos or argumentos[0] in ("ver", "estado"):
        await _responder(update, _texto_filtros(chat))
        return

    campo = argumentos[0]
    valores = [valor for valor in argumentos[1:] if valor]

    if campo in ("off", "reset", "nada"):
        chat = almacen.guardar(chat_id, tipos=almacen.TIPOS_POR_DEFECTO,
                               resolucion_min="", max_gb=0, audio_es=0)
        await _responder(update, "🧹 Filtros borrados.\n\n" + _texto_filtros(chat))
        return

    if campo in ("tipo", "tipos"):
        elegidos = []
        for valor in " ".join(valores).replace(";", ",").split(","):
            tipo = novedades.TIPOS.get(valor.strip())
            if tipo and tipo not in elegidos:
                elegidos.append(tipo)
        if not elegidos:
            await _responder(update, "No reconozco esos tipos. Prueba con "
                             "<code>/filtrar tipo pelis,series,docus</code>")
            return
        chat = almacen.guardar(chat_id, tipos=",".join(elegidos))
        await _responder(update, "✅ Tipos actualizados.\n\n" + _texto_filtros(chat))
        return

    if campo in ("min", "minimo", "resolucion"):
        valor = (valores[0] if valores else "").replace("p", "").replace("i", "")
        if valor in ("off", "0", "cualquiera", "cualquier"):
            chat = almacen.guardar(chat_id, resolucion_min="")
        elif valor.isdigit() and f"{valor}p" in hispashare.ALTURAS:
            chat = almacen.guardar(chat_id, resolucion_min=f"{valor}p")
        elif "4k" in " ".join(valores):
            chat = almacen.guardar(chat_id, resolucion_min="2160p")
        else:
            await _responder(update, "Uso: <code>/filtrar min 1080p</code> "
                             "(2160p, 1080p, 720p, 480p u <code>off</code>)")
            return
        await _responder(update, "✅ Resolución actualizada.\n\n" + _texto_filtros(chat))
        return

    if campo in ("max", "maximo", "tamano", "tamaño"):
        texto = (valores[0] if valores else "").replace(",", ".").replace("gb", "")
        if texto in ("off", "0", "sin", "ninguno"):
            chat = almacen.guardar(chat_id, max_gb=0)
        else:
            try:
                maximo = float(texto)
            except ValueError:
                await _responder(update, "Uso: <code>/filtrar max 8</code> "
                                 "(GB por fichero, u <code>off</code>)")
                return
            if maximo <= 0:
                await _responder(update, "Ese tamaño no tiene sentido.")
                return
            chat = almacen.guardar(chat_id, max_gb=maximo)
        await _responder(update, "✅ Tamaño actualizado.\n\n" + _texto_filtros(chat))
        return

    if campo in ("audio", "idioma", "castellano"):
        valor = valores[0] if valores else "es"
        activo = 1 if valor in ("es", "esp", "si", "sí", "on", "castellano",
                                "latino", "1") else 0
        chat = almacen.guardar(chat_id, audio_es=activo)
        await _responder(update, "✅ Audio actualizado.\n\n" + _texto_filtros(chat))
        return

    await _responder(update, "No reconozco ese filtro. Mira <code>/ayuda</code>.")


async def cmd_suscribir(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    almacen.asegurar(update.effective_chat.id, _nombre_chat(update))
    chat = almacen.guardar(update.effective_chat.id, activo=1)
    await _responder(update, "🔔 <b>Avisos activados</b> en este chat.\n\n"
                     + _texto_filtros(chat))


async def cmd_baja(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    almacen.guardar(update.effective_chat.id, activo=0)
    await _responder(update, "🔕 Avisos desactivados. Con /suscribir vuelven.")


async def cmd_estado(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    aviso = await update.effective_message.reply_text("⚙️ Mirando…")
    cuentas = almacen.contar()
    chats, activos = almacen.total_chats()
    marcador = almacen.marcador()
    ultima = almacen.leer_estado("ultima_pasada")
    tanda = almacen.leer_estado("ultima_tanda")
    servicios = await asyncio.to_thread(arr.resumen)
    lineas = [
        f"<b>⚙️ Estado del bot v{VERSION}</b>",
        f"API Hispashare: {formato.esc(hispashare.cupo())}",
        f"Marcador: {formato.fecha_hora(marcador)} · última pasada: "
        f"{formato.fecha_hora(ultima)}",
        f"Base de datos: {cuentas.get('titulos', 0)} fichas · "
        f"{cuentas.get('ficheros', 0)} ficheros",
        f"Chats con avisos: {activos} de {chats}",
        f"Comentarios: {cuentas.get('seguidas', 0)} ficha(s) seguidas · "
        f"{cuentas.get('comentarios', 0)} comentario(s) guardados",
        f"Web: {formato.esc(comentarios.sesion_web())}",
        (f"Tanda de comentarios: {COMENTARIOS_TANDA} ficha(s) cada "
         f"{COMENTARIOS_MINUTOS} min · última: {formato.fecha_hora(tanda)}"
         if COMENTARIOS_MINUTOS else
         "Tanda de comentarios: apagada (<code>COMENTARIOS_MINUTOS=0</code>)"),
        f"Sondeo: cada {POLL_MINUTOS} min · {PAGINAS} página(s) · "
        f"semilla {SEMILLA}",
        "",
        "<b>Radarr / Sonarr</b>",
        *servicios,
    ]
    if not arr.RADARR.configurado or not arr.SONARR.configurado:
        lineas.append("")
        lineas.append("<i>Sin URL y API key en .env, los botones de ese *arr no "
                      "aparecen en los avisos.</i>")
    await aviso.edit_text("\n".join(lineas)[:formato.LIMITE_TEXTO],
                          parse_mode=ParseMode.HTML,
                          disable_web_page_preview=True)


async def cmd_sondear(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    aviso = await update.effective_message.reply_text("🛰️ Mirando novedades…")
    try:
        resumen = await _pasada(context.application)
    except hispashare.SinCuota as error:
        await aviso.edit_text(f"⏳ {error}")
        return
    except hispashare.ErrorHispashare as error:
        await aviso.edit_text(f"⚠️ {error}")
        return
    if resumen["semilla"]:
        nota = (f"He sembrado la base con {resumen['titulos']} ficha(s); a partir "
                f"de ahora solo llegan las novedades.")
    elif resumen["lotes"]:
        nota = (f"{resumen['lotes']} aviso(s) nuevos enviados a "
                f"{resumen['enviados']} chat(s).")
    else:
        nota = "No había nada nuevo desde la última pasada."
    await aviso.edit_text(f"🛰️ {nota}\n\n<i>{resumen['ficheros']} fichero(s) "
                          f"nuevo(s) en {resumen['titulos']} ficha(s).</i>",
                          parse_mode=ParseMode.HTML)


async def cmd_comentarios(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/comentarios: las fichas seguidas; `off ID` deja de seguir y `mirar` mira ya."""
    argumentos = [argumento.strip().lower() for argumento in context.args or []]
    if argumentos and argumentos[0] in ("off", "quitar", "dejar"):
        if len(argumentos) < 2 or not argumentos[1].isdigit():
            await _responder(update, "Uso: <code>/comentarios off ID</code> — el "
                             "ID sale en el enlace de la ficha "
                             "(<code>?view=title&amp;id=<b>483</b></code>).")
            return
        estaba = await asyncio.to_thread(almacen.dejar_de_seguir,
                                         int(argumentos[1]))
        await _responder(update, "🔕 Ya no sigo los comentarios de esa ficha."
                         if estaba else "Esa ficha no estaba en la lista.")
        return
    if argumentos and argumentos[0] in ("mirar", "ahora", "sondear"):
        aviso = await update.effective_message.reply_text(
            "💬 Mirando los comentarios de las fichas que sigues…")
        resumen = await _sondear_comentarios(context.application)
        if not resumen["fichas"]:
            await aviso.edit_text("👀 No sigues ninguna ficha todavía.")
            return
        nota = (f"💬 {resumen['fichas']} ficha(s) miradas · "
                f"{resumen['nuevos']} comentario(s) nuevo(s) · "
                f"{resumen['avisos']} aviso(s) enviado(s).")
        if resumen["errores"]:
            nota += f"\n⚠️ {resumen['errores']} ficha(s) no se pudieron leer."
        await aviso.edit_text(nota)
        return
    fichas = await asyncio.to_thread(almacen.seguidas)
    sesion = comentarios.sesion_web()
    await _responder(update, formato.seguidas(fichas, sesion))


# --- botones: añadir a Radarr / Sonarr y abrir la ficha ----------------------
def _leer_anadir(datos: str) -> tuple[str, int, str, int, str]:
    """'r:123:hash' / 'sg:123:hash:2' / 'sa:…' -> (…, modo).

    El modo dice que se pide: "" ese fichero (lo anunciado), "g" la release
    entera, "a" el alta con la temporada del aviso en seguimiento, "t" el alta
    de la serie completa y "u" los ultimos capitulos. Los botones que ya estan
    mandados siguen valiendo: `r:`/`s:` y `rg:`/`sg:` se leen igual que antes.
    """
    encontrado = re.fullmatch(
        r"(r|s)([gaut]?):(\d+):([0-9a-fA-F]{32})(?::(\d+))?",
        (datos or "").strip())
    if encontrado is None:
        raise ValueError(f"callback desconocido: {datos!r}")
    accion, modo, title_id, hash_fichero, temporada = encontrado.groups()
    return (accion, int(title_id), hash_fichero.lower(), int(temporada or 0),
            modo)


def _leer_ficha(datos: str) -> tuple[int, int]:
    """'f:123' / 'f:123:2' -> (title_id, pagina)."""
    partes = (datos or "").split(":")
    if len(partes) not in (2, 3) or partes[0] != "f":
        raise ValueError(f"callback desconocido: {datos!r}")
    pagina = int(partes[2]) if len(partes) == 3 and partes[2] else 0
    return int(partes[1]), max(0, pagina)


def _leer_detalle(datos: str) -> tuple[int, str, int, str]:
    """'d:123:hash[:2[:aviso]]' -> (title_id, hash, pagina de la ficha, vuelta).

    La pagina es la de la ficha desde la que se abrio el submenu, para volver
    justo donde se estaba (el "¡Lo quiero!" del aviso no la trae y es la
    primera). La vuelta llega desde la rejilla de capitulos, que tiene que
    devolver el submenu tal y como estaba: con su "↩️ Volver a la
    notificación" si el submenu salio de un aviso.
    """
    partes = (datos or "").split(":")
    if len(partes) not in (3, 4, 5) or partes[0] != "d":
        raise ValueError(f"callback desconocido: {datos!r}")
    pagina = int(partes[3]) if len(partes) > 3 and partes[3] else 0
    vuelta = partes[4] if len(partes) > 4 else ""
    return int(partes[1]), partes[2].lower(), max(0, pagina), vuelta



def _leer_capitulos(datos: str) -> tuple[int, str, int, int]:
    """'p:123:hash:0:2' -> (title_id, hash, pagina de la ficha, pagina)."""
    partes = (datos or "").split(":")
    if len(partes) != 5 or partes[0] != "p":
        raise ValueError(f"callback desconocido: {datos!r}")
    return (int(partes[1]), partes[2].lower(), max(0, int(partes[3] or 0)),
            max(0, int(partes[4] or 0)))


def _leer_confirmar(datos: str) -> tuple[str, int, str, int]:
    """'q:123:hash:2' / 'qt:123:hash:2' -> (tipo, title_id, hash, pagina)."""
    partes = (datos or "").split(":")
    if len(partes) not in (3, 4) or partes[0] not in ("q", "qt"):
        raise ValueError(f"callback desconocido: {datos!r}")
    pagina = int(partes[3]) if len(partes) == 4 and partes[3] else 0
    return partes[0], int(partes[1]), partes[2].lower(), max(0, pagina)


def _limite_de(mensaje) -> int:
    """Una foto recorta el pie en 1024; un mensaje de texto llega a 4096."""
    return (formato.LIMITE_PIE if getattr(mensaje, "photo", None)
            else formato.LIMITE_TEXTO)


async def _editar(consulta, texto: str, teclado=None) -> None:
    """Reescribe el mensaje del boton en su sitio, sin mandar nada nuevo.

    Es la clave para no perder el punto de lectura: abrir la ficha o cambiar de
    pagina no mueve la conversacion, asi que se puede seguir bajando por los
    avisos pendientes (y volviendo a subir) sin buscar donde se estaba.
    """
    try:
        if getattr(consulta.message, "photo", None):
            await consulta.edit_message_caption(caption=texto,
                                                parse_mode=ParseMode.HTML,
                                                reply_markup=teclado)
        else:
            await consulta.edit_message_text(text=texto,
                                             parse_mode=ParseMode.HTML,
                                             reply_markup=teclado,
                                             disable_web_page_preview=True)
    except BadRequest as error:
        if "not modified" not in str(error).lower():
            raise


async def _ficha_de(title_id: int):
    """La ficha que abren los botones: de memoria o, si no, de la API.

    Devuelve (titulo, error). Con la ficha en memoria no se gasta cupo; el
    camino de la API es el de los botones viejos (o el de despues de un
    reinicio) y su resultado se cachea unos minutos.
    """
    titulo = _FICHAS.get(title_id)
    if titulo is not None:
        return titulo, ""
    guardada = almacen.ficha(title_id) or {}
    try:
        titulo = await asyncio.to_thread(
            hispashare.por_id, title_id, guardada.get("nombre") or "",
            guardada.get("imdb_id") or "")
    except hispashare.SinCuota as error:
        return None, f"⏳ {error}"
    except hispashare.ErrorHispashare as error:
        return None, f"⚠️ {error}"
    if titulo is None:
        return None, "La API ya no encuentra esa ficha; prueba /buscar."
    _recordar(titulo)
    return titulo, ""


async def _pintar_ficha(consulta, title_id: int, pagina: int) -> None:
    """Pinta (o repinta) la ficha completa en el mensaje del botón.

    Lo usan «🔵 Ver ficha completa», el paso de página y el botón de
    comentarios: seguir o dejar de seguir una ficha cambia la etiqueta de su
    botón, así que la ficha se vuelve a pintar en su sitio, sin mandar nada.
    """
    titulo, error = await _ficha_de(title_id)
    if titulo is None:
        await consulta.answer(error or "No encuentro esa ficha.", show_alert=True)
        return
    releases = _releases_de_la_ficha(titulo)
    paginas = formato.ficha_completa(
        titulo, releases, _CABECERAS.get(title_id, ""),
        limite=_limite_de(getattr(consulta, "message", None)))
    pagina = max(0, min(pagina, len(paginas) - 1))
    texto, en_pagina = paginas[pagina]
    await _editar(consulta, texto,
                  _teclado_ficha(titulo, en_pagina, pagina, len(paginas),
                                 volver=_vuelta_de(consulta)))


async def cb_ficha(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Abre (o pasa de pagina) la ficha completa reescribiendo el mensaje."""
    consulta = update.callback_query
    if consulta is None:
        return
    try:
        title_id, pagina = _leer_ficha(consulta.data)
    except ValueError:
        await consulta.answer("Ese botón ya no vale; pide /novedades otra vez.",
                              show_alert=True)
        return
    await consulta.answer()
    await _pintar_ficha(consulta, title_id, pagina)


async def _repintar_teclado(consulta, title_id: int) -> None:
    """Cambia solo los botones de un aviso (no el texto) al seguir una ficha.

    En una notificación se reconstruye su teclado con los ficheros que anunció
    (`_VOLVER` los guardó) y en el aviso de comentarios se repinta el suyo, que
    es corto: así el botón dice lo que toca sin reenviar el mensaje.
    """
    vuelta = _VOLVER.get(_clave_mensaje(consulta))
    titulo = _FICHAS.get(title_id)
    if vuelta and vuelta[0] == "aviso" and titulo is not None:
        hashes = set(vuelta[2])
        ficheros = [fichero for fichero in titulo.ficheros
                    if fichero.hash in hashes]
        teclado = _teclado(titulo, ficheros or titulo.ficheros[:1],
                           len(_releases_de_la_ficha(titulo)))
    else:
        teclado = _teclado_comentarios(title_id)
    try:
        await consulta.edit_message_reply_markup(reply_markup=teclado)
    except BadRequest as error:
        if "not modified" not in str(error).lower():
            LOG.warning("no pude repintar los botones de la ficha %s: %s",
                        title_id, error)


async def cb_seguir(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """👀 Seguir / 🔕 Dejar de seguir los comentarios de una ficha.

    El botón va en la notificación, en la ficha y en el aviso de comentarios, y
    su callback lleva la página: en la ficha se repinta entera (el botón cambia
    de etiqueta y se queda donde estaba) y en un aviso solo cambian los
    botones. Seguir una ficha no mira nada todavía: la primera vuelta apunta lo
    que ya hay en silencio y a partir de ahí se avisa de lo nuevo.
    """
    consulta = update.callback_query
    if consulta is None:
        return
    try:
        _, accion, texto_id, texto_pagina = (consulta.data or "").split(":")
        title_id, pagina = int(texto_id), int(texto_pagina)
    except ValueError:
        await consulta.answer("Ese botón ya no vale; pide /novedades otra vez.",
                              show_alert=True)
        return
    if accion == "on":
        if (not almacen.sigue(title_id)
                and almacen.total_seguidas() >= COMENTARIOS_MAX):
            await consulta.answer(
                f"Ya sigues {COMENTARIOS_MAX} fichas, que es el tope: deja de "
                "seguir alguna con /comentarios.", show_alert=True)
            return
        nuevo = await asyncio.to_thread(almacen.seguir, title_id,
                                        _nombre_de_ficha(title_id))
        await consulta.answer("👀 Te aviso de los comentarios nuevos."
                              if nuevo else "Ya seguías esta ficha.")
    else:
        estaba = await asyncio.to_thread(almacen.dejar_de_seguir, title_id)
        await consulta.answer("🔕 Ya no sigo los comentarios de esta ficha."
                              if estaba else "Esta ficha no estaba seguida.")
    if pagina >= 0:
        await _pintar_ficha(consulta, title_id, pagina)
    else:
        await _repintar_teclado(consulta, title_id)


async def _volver_al_aviso(consulta, title_id: int, hashes) -> None:
    """Repinta la notificacion de la novedad en el mensaje del boton.

    El aviso se reconstruye con la ficha y con los ficheros que anuncio —el
    texto de `formato.ficha` y su "¡Lo quiero!"—, asi que volver de la ficha o
    del submenu de descargas devuelve el mensaje a como llego: sin mandar nada
    nuevo ni saltar al final de la conversacion.
    """
    titulo, error = await _ficha_de(title_id)
    if titulo is None:
        await consulta.answer(error or "No encuentro esa ficha.", show_alert=True)
        return
    anunciados = set(hashes or ())
    vistos: set = set()
    ficheros: list = []
    for fichero in titulo.ficheros:
        if fichero.hash in anunciados and fichero.hash not in vistos:
            vistos.add(fichero.hash)
            ficheros.append(fichero)
    if not ficheros:
        await consulta.answer(
            "La ficha ya no tiene esos ficheros; pide /novedades.",
            show_alert=True)
        return
    releases = _releases_de_la_ficha(titulo)
    texto, _ = formato.ficha(titulo, ficheros, _CABECERAS.get(title_id, ""),
                             total=len(releases))
    await consulta.answer()
    await _editar(consulta, texto, _teclado(titulo, ficheros, len(releases)))


async def cb_volver(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """El boton "‹ Volver": repinta lo que ocupaba el mensaje antes de navegar.

    Si el mensaje era una notificacion, vuelve el aviso tal y como llego; si
    era /novedades o /buscar, la lista. La vista guardada se anoto al mandar
    el mensaje, asi que se repinta donde estaba: sin pedir nada a la API y sin
    mandar el mensaje al final de la conversacion.
    """
    consulta = update.callback_query
    if consulta is None:
        return
    vuelta = _VOLVER.get(_clave_mensaje(consulta))
    if vuelta and vuelta[0] == "aviso":
        await _volver_al_aviso(consulta, vuelta[1], vuelta[2])
        return
    guardada = _LISTAS.get(_clave_mensaje(consulta))
    if guardada is None:
        await consulta.answer("Ese mensaje ya no tiene vuelta atrás; pide "
                              "/novedades.", show_alert=True)
        return
    titulos, cabecera = guardada
    trozos = formato.trocear(formato.resumen(titulos, cabecera))
    texto = trozos[0]
    if len(trozos) > 1:
        texto += f"\n\n<i>… ({len(trozos) - 1} mensaje(s) más abajo)</i>"
    await consulta.answer()
    await _editar(consulta, texto, _teclado_lista(titulos))



async def cb_detalle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """El submenu de descargas de una release.

    Lo abre el "¡Lo quiero!" de un aviso de serie y "⚙️ Otras opciones" en una
    pelicula, y reescribe el mismo mensaje: elegir no manda nada nuevo ni
    pierde el punto de lectura, y ↩️ Volver devuelve la notificacion.
    """
    consulta = update.callback_query
    if consulta is None:
        return
    try:
        title_id, hash_fichero, pagina, vuelta = _leer_detalle(consulta.data)
    except ValueError:
        await consulta.answer("Ese botón ya no vale; pide /novedades otra vez.",
                              show_alert=True)
        return
    titulo, error = await _ficha_de(title_id)
    if titulo is None:
        await consulta.answer(error or "No encuentro esa ficha.", show_alert=True)
        return
    release = _release_con(titulo, hash_fichero)
    if release is None:
        await consulta.answer("Esa release ya no está en la ficha.",
                              show_alert=True)
        return
    await consulta.answer()
    await _editar(consulta, _texto_detalle(titulo, release),
                  _teclado_detalle(titulo, release, pagina,
                                   volver=vuelta or _vuelta_de(consulta)
                                   or "ficha"))




async def cb_capitulos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """La rejilla de capitulos de una release, para encargar uno solo."""
    consulta = update.callback_query
    if consulta is None:
        return
    try:
        title_id, hash_fichero, pagina_ficha, pagina = _leer_capitulos(
            consulta.data)
    except ValueError:
        await consulta.answer("Ese botón ya no vale; pide /novedades otra vez.",
                              show_alert=True)
        return
    titulo, error = await _ficha_de(title_id)
    if titulo is None:
        await consulta.answer(error or "No encuentro esa ficha.", show_alert=True)
        return
    release = _release_con(titulo, hash_fichero)
    if release is None:
        await consulta.answer("Esa release ya no está en la ficha.",
                              show_alert=True)
        return
    paginas = max(1, -(-len(release.ficheros) // CAPITULOS_PAGINA))
    pagina = max(0, min(pagina, paginas - 1))
    await consulta.answer()
    await _editar(consulta, _texto_capitulos(titulo, release, pagina, paginas),
                  _teclado_capitulos(titulo, release, pagina_ficha, pagina,
                                     volver=_vuelta_de(consulta)))



async def cb_confirmar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Pregunta antes de encargar muchos ficheros o de seguir la serie entera."""
    consulta = update.callback_query
    if consulta is None:
        return
    try:
        tipo, title_id, hash_fichero, pagina = _leer_confirmar(consulta.data)
    except ValueError:
        await consulta.answer("Ese botón ya no vale; pide /novedades otra vez.",
                              show_alert=True)
        return
    titulo, error = await _ficha_de(title_id)
    if titulo is None:
        await consulta.answer(error or "No encuentro esa ficha.", show_alert=True)
        return
    release = _release_con(titulo, hash_fichero)
    if release is None:
        await consulta.answer("Esa release ya no está en la ficha.",
                              show_alert=True)
        return
    completa = tipo == "qt"             # serie entera, no la release
    await consulta.answer()
    await _editar(consulta, _texto_confirmar(titulo, release, completa),
                  _teclado_confirmar(titulo, release, pagina, completa,
                                     volver=_vuelta_de(consulta)))


async def cb_anadir(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Encarga lo pedido: un fichero, la release, los ultimos o solo el alta."""
    consulta = update.callback_query
    if consulta is None:
        return
    try:
        accion, title_id, hash_fichero, temporada, modo = _leer_anadir(
            consulta.data)
    except ValueError:
        await consulta.answer("Ese botón ya no vale; pide /novedades otra vez.",
                              show_alert=True)
        return

    # la ficha puede venir de la base (aviso) o de la memoria (ficha abierta
    # desde /novedades o /buscar, que no pasa por la base)
    guardada = almacen.ficha(title_id) or {}
    recordada = _FICHAS.get(title_id)
    imdb_id = str(guardada.get("imdb_id")
                  or getattr(recordada, "imdb_id", "") or "")
    servicio = "Sonarr" if accion == "s" else "Radarr"
    solo_alta = modo in ("a", "t")         # alta y seguimiento, sin descargar
    await consulta.answer(f"{'Añadiendo' if solo_alta else 'Enviando'} a "
                          f"{servicio}…")

    # con `g` se pide la release entera y con `u` sus ultimos capitulos: los
    # dos necesitan los ficheros del bloque
    ficheros: list = []
    if modo in ("g", "u"):
        titulo, error = await _ficha_de(title_id)
        if titulo is None and (solo_alta or modo == "u"):
            # el alta necesita la ficha y los ultimos, sus capitulos; con `g`
            # se sigue: el hash del boton basta para encargar la release, que
            # es lo que hacia el boton de siempre si la API no respondia
            await _responder(update, error or "No encuentro esa ficha.")
            return
        if titulo is not None:
            imdb_id = imdb_id or titulo.imdb_id
            release = _release_con(titulo, hash_fichero)
            if release is not None:
                ficheros = list(release.ficheros)
                temporada = temporada or (release.temporada or 0)

    saltados = 0
    if modo == "u":
        if not ficheros:                   # la ficha ya no trae esa release
            await _responder(update, "⚠️ Esa release ya no está en la ficha; "
                                     "prueba /buscar.")
            return
        # solo los ultimos y solo los que falten: si Sonarr ya tiene el
        # capitulo, encargarlo otra vez no aporta nada y gasta cola
        recientes = _ultimos(ficheros)
        ya = await asyncio.to_thread(arr.ya_tengo, imdb_id, recientes)
        ficheros = [fichero for fichero in recientes if fichero.hash not in ya]
        saltados = len(recientes) - len(ficheros)
        if not ficheros:
            await _responder(
                update, f"🎬 {servicio} ya tiene esos capítulos: no hay nada "
                        "que encargar.")
            return

    if not ficheros and not solo_alta:
        fichero = next((fichero for fichero in getattr(recordada, "ficheros", ())
                        if fichero.hash == hash_fichero), None)
        ficheros = [fichero] if fichero is not None else []

    principal = ficheros[0] if ficheros else None
    elink = str((principal.elink if principal else "")
                or (almacen.fichero(hash_fichero) or {}).get("elink") or "")
    extras = ([(fichero.hash, fichero.elink) for fichero in ficheros[1:]]
              or None)
    # el que manda es el que va primero: con `u` no es el del boton (se salta
    # los que ya estan) y con `g` puede haber pedido la release desde el menu
    # de un capitulo cualquiera, no el primero de la release
    primero = principal.hash if principal is not None else hash_fichero
    if accion == "s":
        texto = await asyncio.to_thread(
            arr.anadir_serie, imdb_id, primero, temporada or None, elink,
            extras=extras, solo_alta=solo_alta, completa=(modo == "t"))
    else:
        texto = await asyncio.to_thread(
            arr.anadir_pelicula, imdb_id, primero, elink, extras=extras,
            solo_alta=solo_alta)

    if saltados:
        texto += (f"\nℹ️ {saltados} de los {saltados + len(ficheros)} más "
                  f"recientes ya estaban en {servicio}.")
    usuario = consulta.from_user.id if consulta.from_user else None
    almacen.anotar_anadido(f"{servicio.lower()}:{title_id}", usuario)
    # el teclado se queda puesto: desde la ficha se puede pedir otra release
    await _responder(update, texto)


# --- consola: --preview, --sembrar y arranque -------------------------------
def _preview(cuantos: int = 5, sin_html: bool = False) -> int:
    """Pinta los avisos mas recientes sin Telegram, sin .env de Telegram."""
    try:
        titulos = hispashare.recientes(1)
    except hispashare.ErrorHispashare as error:
        print(f"No pude leer la API: {error}")
        print("Revisa HISPASHARE_API_TOKEN en .env (mira .env.example).")
        return 1
    if not titulos:
        print("La API no ha devuelto ninguna ficha.")
        return 1
    print(f"Cuota de la API: {hispashare.cupo()}\n")
    for titulo in titulos[:cuantos]:
        anunciadas = novedades.ultima(titulo.ficheros)
        if not anunciadas:
            print("=" * 72)
            print(f"Ficha #{titulo.id} · sin releases con elink válido")
            continue
        clave, detalle = novedades.clasificar(titulo, anunciadas,
                                              novedades.SIN_ANTECEDENTES)
        # igual que el aviso: un solo "¡Lo quiero!", el de la release del texto
        # (las otras calidades del lote se piden desde "Ver ficha completa")
        todas = _releases_de_la_ficha(titulo)
        texto, _ = formato.ficha(
            titulo, [anunciadas[0]], formato.etiqueta(clave, detalle),
            total=len(todas))
        print("=" * 72)
        print(f"Ficha #{titulo.id} · tipo {titulo.tipo} · IMDb {titulo.imdb_id or '—'}")
        print(f"Portada: {titulo.cover or '(sin portada)'}")
        print("-" * 72)
        print(formato.plano(texto) if sin_html else texto)
        print("-" * 72)
        teclado = _teclado(titulo, [anunciadas[0]], len(todas))
        for fila in teclado.inline_keyboard:
            print("   ".join(f"[{boton.text}]" for boton in fila))
        print()
    return 0


def _preview_ficha(title_id: int = 0) -> int:
    """Pinta la ficha completa —todas sus paginas— como la vera Telegram.

    Con `title_id` 0 se usa el primer titulo de /titles, que es el que se ve en
    `--preview`: asi se compara el aviso con su ficha sin buscar el id.
    """
    try:
        if title_id:
            almacen.iniciar()
            guardada = almacen.ficha(title_id) or {}
            titulo = hispashare.por_id(title_id, guardada.get("nombre") or "",
                                       guardada.get("imdb_id") or "")
        else:
            titulo = next(iter(hispashare.recientes(1)), None)
    except hispashare.ErrorHispashare as error:
        print(f"No pude leer la API: {error}")
        return 1
    if titulo is None:
        print(f"La API no encuentra la ficha {title_id or '(ninguna)'}.")
        return 1

    releases = _releases_de_la_ficha(titulo)
    paginas = formato.ficha_completa(titulo, releases, "",
                                     limite=formato.LIMITE_PIE)
    print(f"Ficha #{titulo.id} · {titulo.nombre} · {len(releases)} release(s) "
          f"· {len(titulo.ficheros)} fichero(s) · {len(paginas)} página(s) · "
          f"límite {formato.LIMITE_PIE} caracteres (el pie de una foto)\n")
    for numero, (texto, en_pagina) in enumerate(paginas, 1):
        print("=" * 72)
        print(f"Página {numero}/{len(paginas)} · {len(texto)} caracteres")
        print("-" * 72)
        print(formato.plano(texto))
        print("-" * 72)
        for fila in _teclado_ficha(titulo, en_pagina, numero - 1,
                                   len(paginas)).inline_keyboard:
            print("   ".join(f"[{boton.text}]" for boton in fila))
        print()
    return 0


def _sembrar() -> int:
    """Apuntar lo que hay ahora mismo para no avisar de golpe de todo."""
    lotes, resumen = detectar()
    print(f"Base sembrada: {resumen['titulos']} ficha(s) leidas, "
          f"{resumen['ficheros']} fichero(s) apuntados, "
          f"{len(lotes)} aviso(s) descartados a proposito.")
    return 0


def _rellenar() -> int:
    """Rellena el elink de los ficheros apuntados antes de guardarlo.

    Vuelve a leer las PAGINAS de la API sin marcador: los ficheros conocidos
    solo reciben su elink (no se avisa de nada, no se toca el marcador). Con
    ese elink, arr.py puede fabricar el magnet de mularr para los botones.
    """
    antes = almacen.sin_elink()
    titulos = hispashare.recientes(PAGINAS, None)
    if not titulos:
        print("La API no ha devuelto ninguna ficha.")
        return 1
    for titulo in titulos:
        almacen.apuntar_titulo(titulo)
        almacen.apuntar_ficheros(titulo.id, titulo.ficheros)
    despues = almacen.sin_elink()
    print(f"Leidas {len(titulos)} ficha(s): elink rellenado en "
          f"{antes - despues} fichero(s), quedan {despues} sin elink "
          f"(fuera de las {PAGINAS} página(s) leidas).")
    return 0


async def _saludo_arranque(app, resumen: str = "") -> bool:
    """Reenvia el ultimo aviso al arrancar: asi se ven los botones nuevos.

    Es lo que hace util reiniciar tras tocar los textos o los botones: no hay
    que esperar a la siguiente novedad. Devuelve True si mando algo; entonces
    no hace falta el aviso de "conectado" (seria un mensaje de mas en el mismo
    chat). Con AVISO_REINICIO=0, sin aviso apuntado o si la ficha ya cambio,
    no manda nada.
    """
    if not AVISO_REINICIO:
        return False
    datos = _ultimo_aviso()
    if not datos:
        LOG.info("sin ultimo aviso apuntado: no hay ficha que reenviar")
        return False
    anterior = almacen.leer_estado("ultimo_reenvio")
    if anterior and REINICIO_ESPERA:
        try:
            cuando = datetime.fromisoformat(anterior)
        except ValueError:
            cuando = None
        if cuando is not None and cuando.tzinfo is not None:
            if datetime.now(timezone.utc) - cuando < timedelta(
                    minutes=REINICIO_ESPERA):
                LOG.info("no reenvio la ultima ficha: ya se hizo el %s", anterior)
                return False
    titulo, error = await _ficha_de(int(datos["titulo"]))
    if titulo is None:
        LOG.warning("no pude reenviar la ultima ficha al arrancar: %s", error)
        return False
    hashes = set(datos.get("ficheros") or ())
    ficheros = [fichero for fichero in titulo.ficheros if fichero.hash in hashes]
    if not ficheros:
        # la web quito esos ficheros: reenviar la ficha entera fingiria una
        # novedad que ya no existe
        LOG.info("la ficha %s ya no tiene los ficheros del ultimo aviso",
                 titulo.id)
        return False
    previo = ("🔁 <b>Bot reiniciado</b> con los cambios aplicados.\n"
              "Te reenvío la última ficha para que veas los botones nuevos.")
    if resumen:
        previo += f"\n{resumen}"
    enviados = await _avisar(app, titulo, ficheros,
                             str(datos.get("cabecera") or ""), previo=previo)
    if enviados:
        almacen.fijar_estado("ultimo_reenvio", almacen.ahora())
        LOG.info("reenviada la ultima ficha (%s) al arrancar: %s aviso(s)",
                 titulo.id, enviados)
    return enviados > 0


async def _arranque(app: Application) -> None:
    """post_init: menu de comandos, resumen en el log y ultima ficha reenviada."""
    try:
        await app.bot.set_my_commands([
            BotCommand("novedades", "últimas novedades de Hispashare"),
            BotCommand("buscar", "buscar una ficha"),
            BotCommand("filtrar", "qué avisos llegan a este chat"),
            BotCommand("suscribir", "activar los avisos aquí"),
            BotCommand("baja", "dejar de recibir avisos"),
            BotCommand("estado", "cupo, base de datos y Radarr/Sonarr"),
            BotCommand("sondear", "mirar novedades ahora mismo"),
            BotCommand("comentarios", "fichas seguidas y sus comentarios"),
            BotCommand("ayuda", "qué hace el bot y cómo se usa"),
        ])
    except TelegramError as error:
        LOG.warning("no pude publicar el menu de comandos: %s", error)
    chats, activos = almacen.total_chats()
    LOG.info("bot arriba: %s chat(s), %s con avisos · sondeo cada %s min · "
             "%s página(s)", chats, activos, POLL_MINUTOS, PAGINAS)

    reenviado = False
    try:
        reenviado = await _saludo_arranque(
            app, f"{chats} chat(s) en la base, {activos} con avisos · "
                 f"sondeo cada {POLL_MINUTOS} min.")
    except Exception:                                   # noqa: BLE001
        LOG.exception("el reenvio de la ultima ficha fallo")

    aviso = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if aviso and not reenviado:
        try:
            await app.bot.send_message(
                chat_id=int(aviso),
                text=(f"🤖 <b>Hispa-bot conectado</b>\n{chats} chat(s) en la base, "
                      f"{activos} con avisos.\nSondeo cada {POLL_MINUTOS} min."),
                parse_mode=ParseMode.HTML, disable_web_page_preview=True)
        except (TelegramError, ValueError) as error:
            LOG.warning("no pude avisar a TELEGRAM_CHAT_ID=%s: %s", aviso, error)



# --- entrada ----------------------------------------------------------------
def _argumentos(argv=None) -> argparse.Namespace:
    analizador = argparse.ArgumentParser(
        prog="bot.py", description="Avisos de novedades de hispashare.org en Telegram")
    analizador.add_argument(
        "--preview", nargs="?", type=int, const=5, metavar="N",
        help="pinta los N avisos más recientes y sale (sin Telegram ni base de datos)")
    analizador.add_argument(
        "--plano", action="store_true",
        help="con --preview, sin etiquetas HTML")
    analizador.add_argument(
        "--ficha", nargs="?", type=int, const=0, metavar="ID",
        help="pinta la ficha completa por páginas y sale (0 o sin ID: el último título)")
    analizador.add_argument(
        "--sembrar", action="store_true",
        help="apunta lo que hay ahora sin avisar y sale")
    analizador.add_argument(
        "--rellenar", action="store_true",
        help="guarda el elink de los ficheros ya apuntados antes de que se guardara y sale")
    analizador.add_argument("--debug", action="store_true", help="log detallado")
    return analizador.parse_args(argv)


def _utf8() -> None:
    """La consola de Windows usa cp1252 y los emojis del preview la revientan."""
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _configurar_log(debug: bool = False) -> None:
    pedido = (os.getenv("LOG_NIVEL") or "INFO").strip().upper()
    if pedido == "DEBUG":
        debug = True
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%d/%m %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
    for ruidoso in ("httpx", "httpcore", "curl_cffi"):
        logging.getLogger(ruidoso).setLevel(logging.WARNING)


def main(argv=None) -> int:
    argumentos = _argumentos(argv)
    _utf8()
    _configurar_log(argumentos.debug)

    if argumentos.preview is not None:
        return _preview(argumentos.preview, argumentos.plano)
    if argumentos.ficha is not None:
        return _preview_ficha(argumentos.ficha)
    if argumentos.sembrar:
        almacen.iniciar()
        return _sembrar()
    if argumentos.rellenar:
        almacen.iniciar()
        return _rellenar()

    if not TOKEN:
        print("Falta TELEGRAM_BOT_TOKEN: copia .env.example a .env y rellénalo.")
        return 2
    if not hispashare.TOKEN:
        LOG.warning("sin HISPASHARE_API_TOKEN la API rechazará las peticiones")

    almacen.iniciar()
    aplicacion = (Application.builder().token(TOKEN)
                  .read_timeout(TELEGRAM_TIMEOUT)
                  .write_timeout(TELEGRAM_TIMEOUT)
                  .connect_timeout(TELEGRAM_TIMEOUT)
                  .post_init(_arranque).build())
    if aplicacion.job_queue is None:
        LOG.error("falta el extra job-queue: "
                  "pip install \"python-telegram-bot[job-queue]\"")
        return 3

    aplicacion.add_handler(CommandHandler(["start", "ayuda"], cmd_start))
    aplicacion.add_handler(CommandHandler("novedades", cmd_novedades))
    aplicacion.add_handler(CommandHandler("buscar", cmd_buscar))
    aplicacion.add_handler(CommandHandler("filtrar", cmd_filtrar))
    aplicacion.add_handler(CommandHandler("suscribir", cmd_suscribir))
    aplicacion.add_handler(CommandHandler("baja", cmd_baja))
    aplicacion.add_handler(CommandHandler("estado", cmd_estado))
    aplicacion.add_handler(CommandHandler("sondear", cmd_sondear))
    aplicacion.add_handler(CommandHandler("comentarios", cmd_comentarios))
    # un texto sin comando tambien busca: /buscar a secas abre la ventanita y
    # lo que se escriba despues llega por aqui, sin teclear el comando
    aplicacion.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND,
                                          cmd_texto))
    # primero los botones con pattern (ficha, volver, submenu, capitulos y
    # confirmaciones) y al final el de añadir, que recibe todo lo demas
    aplicacion.add_handler(CallbackQueryHandler(cb_ficha, pattern=r"^f:"))
    aplicacion.add_handler(CallbackQueryHandler(cb_volver, pattern=r"^v$"))
    aplicacion.add_handler(CallbackQueryHandler(cb_buscar, pattern=r"^b$"))
    aplicacion.add_handler(CallbackQueryHandler(cb_detalle, pattern=r"^d:"))
    aplicacion.add_handler(CallbackQueryHandler(cb_capitulos, pattern=r"^p:"))
    aplicacion.add_handler(CallbackQueryHandler(cb_confirmar, pattern=r"^(q|qt):"))
    aplicacion.add_handler(CallbackQueryHandler(cb_seguir, pattern=r"^c:"))
    aplicacion.add_handler(CallbackQueryHandler(cb_anadir))

    aplicacion.job_queue.run_repeating(_sonda, interval=POLL_MINUTOS * 60, first=15)
    LOG.info("sondeo cada %s min sobre %s página(s) · Ctrl+C para parar",
             POLL_MINUTOS, PAGINAS)
    if COMENTARIOS_MINUTOS and COMENTARIOS_TANDA:
        aplicacion.job_queue.run_repeating(
            _tanda_comentarios, interval=COMENTARIOS_MINUTOS * 60,
            first=COMENTARIOS_MINUTOS * 60 // 2)
        LOG.info("comentarios: %s ficha(s) cada %s min",
                 COMENTARIOS_TANDA, COMENTARIOS_MINUTOS)
    else:
        LOG.info("comentarios: sondeo apagado (COMENTARIOS_MINUTOS)")
    aplicacion.run_polling(drop_pending_updates=True,
                           allowed_updates=Update.ALL_TYPES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
