#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""comentarios.py - los comentarios de una ficha, leidos de la web.

La API de Hispashare **no** expone los comentarios (`/comments` y
`/titles/{id}/comments` responden 404) y la web tampoco tiene un feed global:
ni `/ajax/comments_last.php`, ni `/ajax/comments.php`, ni `/rss.php`, ni
`comments_show.php` sin `title_id` devuelven una lista (el ultimo devuelve la
plantilla vacia). El unico camino es **ficha a ficha**, con el mismo AJAX que
usa la web al abrir una ficha:

    GET /ajax/comments_show.php?title_id=<id>&all=1

Trampas de ese endpoint, comprobadas una a una:

* **`all=1` es obligatorio.** Con `all=0` la web devuelve *el mejor valorado*
  (en Pulp Fiction, el comentario de 2010 con +14), no el ultimo, asi que no
  sirve para saber si hay algo nuevo. Con `all=1` llegan todos, del mas nuevo
  al mas viejo, y el mas nuevo es el de `id` mayor.
* **Los ids son globales y crecientes** (5492, 12195, 149502...), asi que
  ordenan y deduplican sin ambiguedad: un comentario editado conserva su id.
* **La fecha viene sin hora** (`dd/mm/aaaa`, dentro de un `<small>`). Una ficha
  sin comentarios no trae ni un `COMMENT_<id>`: devuelve una tabla de una linea
  que dice literalmente *"No hay comentarios"* (comprobado en la web), y eso es
  lo unico que `pedir()` traduce a lista vacia.
* **Las respuestas piden sesion.** Cada comentario trae su hueco de respuestas
  (`<div id="CCLIST<id>">`), vacio para un invitado: la web entera esta detras
  de un login (una ficha sin sesion es solo el formulario) y
  `ajax/comment_comment.php`, que es quien las sirve, contesta *"ERROR: no has
  iniciado sesión"*. El contador de la web tambien cuenta solo las cabeceras
  (en Black Clover pone `Comentarios (3)`: la de Falkenberg y dos mas, aunque
  debajo de esa haya catorce respuestas). Por eso se puede entrar de forma
  opcional con `HISPASHARE_WEB_USUARIO` / `HISPASHARE_WEB_CLAVE` (`_entrar()`):
  con sesion abierta las respuestas llegan dentro del hueco de su comentario y
  `_leer()` las saca como un comentario mas (`_respuestas()`), pero **no traen
  id propio** -- solo un `CCDEL<id>` en las que uno mismo puede borrar --, asi
  que se les fabrica uno estable a partir del padre (`padre * 1000 + n`). Si
  borran una respuesta, las de detras cambian de numero y pueden repetirse una
  vez en el aviso. Sin cuenta, el bot cuadra con el contador de la web y se
  pierde las respuestas.
* **No gasta cupo de la API** (es la web, no `api.hispashare.org`) ni lleva
  `ratelimit-*`: solo cuesta cortesia, de ahi `ESPERA` entre peticiones.
* El HTML no esta documentado: si la web lo cambia, `_leer()` se queda sin
  marcas y `pedir()` lo detecta y lanza error en vez de devolver "sin
  comentarios" (que borraria la linea base y repetiria avisos viejos).

Y de propina, con la misma sesion se lee la **nota de la ficha** (`nota()`): la
API manda `imdb_score` roto en algunas fichas (236585, 22042...: votos) y la
nota buena solo esta en la ficha de la web, en el bloque de "Puntuación IMDB".
"""
from __future__ import annotations

import html
import os
import random
import re
import threading
import time
from dataclasses import dataclass
from datetime import date

from dotenv import load_dotenv

load_dotenv()                  # .env junto al bot antes de leer variables

import hispashare                                                       # noqa: E402
# La sesion de curl_cffi (huella de Chrome) es la misma que la de la API: la
# web esta detras de Cloudflare y una sesion normal se queda en la puerta.

WEB_URL = (os.getenv("HISPASHARE_WEB_URL") or "https://www.hispashare.org")
WEB_URL = WEB_URL.rstrip("/")
TIMEOUT = hispashare.TIMEOUT
#: Segundos de cortesia entre dos peticiones seguidas a la web.
ESPERA = hispashare.ESPERA
#: Cuenta de la web (opcional). Sin ella se lee lo que ve un invitado.
WEB_USUARIO = (os.getenv("HISPASHARE_WEB_USUARIO") or "").strip()
WEB_CLAVE = (os.getenv("HISPASHARE_WEB_CLAVE") or "").strip()

#: El bloque de cada comentario empieza aqui; el id es global y creciente.
_MARCAS = re.compile(r'<div id="COMMENT_(\d+)"')
#: El texto del comentario, en su celda (la fecha va dentro, en un `<small>`).
_CONTENIDO = '<td id="COMMENT_{id}_CONTENT"[^>]*>(.*?)</td>'
#: Los votos (+14, -2) del comentario.
_VOTOS = 'id="COMMENT_SCORE_{id}".*?<span[^>]*>\\s*([+-]?\\d+)\\s*</span>'
#: El autor, en la columna de al lado (el avatar tambien usa `SEPC`).
_AUTOR = re.compile(r'<div class="SEPC">([^<]+)</div>')
#: La fecha: `(12/05/2026)`, sin hora.
_FECHA = re.compile(r"\((\d{2})/(\d{2})/(\d{4})\)")
#: Marca de que la sesion esta ABIERTA: con sesion, la web cambia el boton de
#: ese mismo formulario por "Cerrar sesion" (`close_session`). Cuidado con
#: `form_login`, que no vale de nada: la pagina con sesion tambien lo lleva
#: (es el bloque del avatar).
_DENTRO = 'name="close_session"'
#: Marca de que la web nos pide entrar (login a la vista, sesion caducada).
_FUERA = 'name="login"'
#: Lo que contesta el AJAX de la web cuando la sesion no esta abierta.
_SIN_ENTRAR = "no has iniciado"
#: El hueco de respuestas de un comentario (vacio si se lee de invitado).
_RESPUESTAS = '<div id="CCLIST{id}"'
#: Cada respuesta del hueco: un `div` con su estilo y el autor en un `<b>`.
_RESPUESTA = re.compile(r'<div style="font-size:12px;[^"]*">(.*?)</div>',
                        re.DOTALL)
#: El autor de una respuesta (`<b style="color:#555;">nombre</b>: texto`).
_RESPUESTA_AUTOR = re.compile(r'<b style="color:#555;">([^<]*)</b>')
#: Las respuestas no traen id propio, asi que se les fabrica `padre*1000+n`:
#: unico y estable, y los ids de verdad (por 150.000, de uno en uno) no llegan
#: nunca ahi.
_REPLY_BASE = 1000

_ultima = 0.0
#: Si la sesion de la web esta abierta (True), cerrada (False) o ni se intenta
#: (None cuando no hay credenciales en el .env).
_dentro: bool | None = None
_cerrojo = threading.Lock()


class ErrorComentarios(RuntimeError):
    """Fallo al leer los comentarios de la web (red, HTTP o HTML nuevo)."""


@dataclass(slots=True)
class Comentario:
    """Un comentario de una ficha, ya normalizado.

    `id` es el id global de la web (no el de la ficha): sirve de clave para no
    repetir avisos. `fecha` viene solo con dia, mes y año (la web no publica
    la hora), asi que puede ser `None` si el HTML no la trae. En las
    respuestas (`responde_a`), el `id` va fabricado a partir del comentario
    padre, que es el que se guarda en `responde_a`.
    """

    id: int
    title_id: int
    autor: str
    fecha: date | None
    votos: int
    texto: str
    #: Autor del comentario al que contesta (vacio si es un comentario suelto).
    responde_a: str = ""

    @property
    def fecha_texto(self) -> str:
        """'12/05/2026' (o '' si la web no la dio)."""
        return self.fecha.strftime("%d/%m/%Y") if self.fecha else ""


def _cortesia() -> None:
    """Deja pasar ESPERA segundos entre dos peticiones seguidas a la web."""
    global _ultima

    if ESPERA <= 0:
        return
    hueco = time.monotonic() - _ultima
    if 0 < hueco < ESPERA:
        time.sleep(ESPERA - hueco)
    _ultima = time.monotonic()

# --- sesion ----------------------------------------------------------------
def _hay_cuenta() -> bool:
    """True si el `.env` trae usuario y clave de la web."""
    return bool(WEB_USUARIO and WEB_CLAVE)


def _entrar(sesion) -> None:
    """Abre sesion en la web con la cuenta del `.env`, una vez por proceso.

    Hace falta para ver las **respuestas** de los comentarios: la web entera
    esta detras de un login y `ajax/comment_comment.php` contesta *"ERROR: no
    has iniciado sesión"* a un invitado. Sin credenciales no hace nada y se
    sigue leyendo lo que ve un invitado (las cabeceras).

    La web no usa el codigo de estado: si el usuario o la clave fallan vuelve a
    pintar el mismo formulario con su aviso, asi que se mira la marca del boton
    en vez de un 401. Y no vale `form_login`, que sale en las dos versiones: se
    mira a ver si la pagina trae el "Cerrar sesion" (`_DENTRO`).
    """
    global _dentro

    if _dentro or not _hay_cuenta():
        return
    with _cerrojo:
        if _dentro:
            return
        _cortesia()
        try:
            respuesta = sesion.post(
                f"{WEB_URL}/",
                data={"username": WEB_USUARIO, "password": WEB_CLAVE,
                      "login": "Iniciar"},
                timeout=TIMEOUT)
        except Exception as error:                  # noqa: BLE001
            raise ErrorComentarios(
                f"no se pudo entrar en la web: {error}") from error
        texto = respuesta.text or ""
        if _DENTRO in texto:
            _dentro = True
            return
        if _FUERA in texto:
            raise ErrorComentarios(
                "la web no acepta HISPASHARE_WEB_USUARIO / "
                "HISPASHARE_WEB_CLAVE (usuario o clave invalidos)")
        raise ErrorComentarios(
            "la web no dijo si la sesion se abrio (HTML nuevo): "
            "no se toca la linea base de los comentarios")


def _olvidar() -> None:
    """Da la sesion por caducada para volver a entrar en la proxima peticion."""
    global _dentro

    with _cerrojo:
        _dentro = False


def _sesion():
    """La sesion compartida, con la web ya abierta si hay cuenta en el `.env`."""
    sesion = hispashare._pedir_sesion()
    _entrar(sesion)
    return sesion


def sesion_web() -> str:
    """Como esta la sesion de la web, en corto (lo pinta `/comentarios`)."""
    if not _hay_cuenta():
        return "invitado (solo cabeceras, sin respuestas)"
    if _dentro:
        return f"sesion de {WEB_USUARIO}"
    return f"cuenta {WEB_USUARIO} sin abrir"


# --- lectura ----------------------------------------------------------------
def _texto(crudo: str) -> str:
    """El HTML de un comentario -> texto llano (sin la fecha del final)."""
    crudo = re.split(r"<small", crudo, maxsplit=1)[0]      # ahi empieza la fecha
    crudo = re.sub(r"<br\s*/?>", "\n", crudo, flags=re.IGNORECASE)
    crudo = re.sub(r"</(?:div|p)>", "\n", crudo, flags=re.IGNORECASE)
    crudo = re.sub(r"<[^>]+>", "", crudo)
    crudo = html.unescape(crudo).replace("\xa0", " ")
    lineas = [re.sub(r"[ \t]+", " ", linea).strip()
              for linea in crudo.splitlines()]
    return "\n".join(linea for linea in lineas if linea).strip()


def _fecha(crudo: str) -> date | None:
    """'(12/05/2026)' -> date(2026, 5, 12); None si no hay fecha valida."""
    encontrada = _FECHA.search(crudo)
    if encontrada is None:
        return None
    dia, mes, anyo = (int(parte) for parte in encontrada.groups())
    try:
        return date(anyo, mes, dia)
    except ValueError:
        return None


def _leer(pagina: str, title_id: int) -> list[Comentario]:
    """Parte el HTML de `comments_show.php` en comentarios (del nuevo al viejo).

    Cada comentario es un bloque `<div id="COMMENT_<id>" class="GLOBE2">` con
    su texto en la celda `COMMENT_<id>_CONTENT` y su autor en la columna de la
    izquierda (justo antes de la marca), asi que se corta por marcas y cada
    trozo se queda con lo suyo. Los ids <= 0 se tiran por si la web vuelve a
    numerar asi la plantilla del *Administrador*: hoy una ficha sin comentarios
    llega sin marcas y `pedir()` la reconoce por su "No hay comentarios". Cada
    comentario se lleva detras sus respuestas (`_respuestas()`), que con sesion
    abierta vienen en su hueco.
    """
    marcas = list(_MARCAS.finditer(pagina))
    comentarios: list[Comentario] = []
    for posicion, marca in enumerate(marcas):
        ident = int(marca.group(1))
        if ident <= 0:
            continue
        final = (marcas[posicion + 1].start() if posicion + 1 < len(marcas)
                 else len(pagina))
        bloque = pagina[marca.start():final]
        contenido = re.search(_CONTENIDO.format(id=ident), bloque, re.DOTALL)
        crudo = contenido.group(1) if contenido else ""
        # el autor va en la columna de la izquierda, justo antes de la marca:
        # se busca en el hueco desde el comentario anterior, para no leer el
        # nombre del de arriba
        desde = marcas[posicion - 1].start() if posicion else 0
        autores = _AUTOR.findall(pagina[desde:marca.start()])
        votos = re.search(_VOTOS.format(id=ident), bloque, re.DOTALL)
        autor = autores[-1].strip() if autores else ""
        comentarios.append(Comentario(
            id=ident,
            title_id=int(title_id),
            autor=autor,
            fecha=_fecha(crudo) or _fecha(bloque),
            votos=int(votos.group(1)) if votos else 0,
            texto=_texto(crudo),
        ))
        comentarios.extend(_respuestas(bloque, ident, int(title_id), autor))
    return comentarios


def _respuestas(bloque: str, ident: int, title_id: int,
                autor: str) -> list[Comentario]:
    """Las respuestas de un comentario, de la mas vieja a la mas nueva.

    Solo llegan con la sesion de la web abierta: la web las mete en el hueco
    `<div id="CCLIST<id>">` del comentario (de invitado el hueco viene vacio) y
    cada una es un `div` con el estilo de la web, el autor en un `<b>` y la
    fecha en un `<small>` al final. **No traen id propio** (solo un
    `CCDEL<id>` en las que uno mismo puede borrar), asi que se les fabrica
    `ident * 1000 + n`: unico, estable y ordenado, que es lo que hace falta
    para no repetir avisos. Si la web borra una, las de detras cambian de
    numero y se pueden repetir una vez.
    """
    hueco = bloque.find(_RESPUESTAS.format(id=ident))
    if hueco < 0:
        return []
    corte = bloque.find(f'id="CCEDIT{ident}"', hueco)
    trozo = bloque[hueco:corte if corte > 0 else len(bloque)]
    salida: list[Comentario] = []
    for numero, encontrada in enumerate(_RESPUESTA.finditer(trozo), start=1):
        dentro = encontrada.group(1)
        quien = _RESPUESTA_AUTOR.search(dentro)
        if quien is None:
            continue            # el hueco trae mas `div`s (el del editor)
        texto = _texto(dentro[quien.end():]).lstrip(": ").strip()
        pequeno = dentro.find("<small")
        salida.append(Comentario(
            id=ident * _REPLY_BASE + numero,
            title_id=int(title_id),
            autor=quien.group(1).strip(),
            fecha=_fecha(dentro[pequeno:] if pequeno >= 0 else dentro),
            votos=0,
            texto=texto,
            responde_a=autor,
        ))
    return salida


def _traer(sesion, title_id: int):
    """GET a `comments_show.php` con `all=1` (todos, del nuevo al viejo)."""
    _cortesia()
    return sesion.get(
        f"{WEB_URL}/ajax/comments_show.php",
        params={"title_id": int(title_id), "all": 1,
                "nocache": f"{random.random():.16f}"},
        timeout=TIMEOUT)


def pedir(title_id: int) -> list[Comentario]:
    """Todos los comentarios de una ficha, del mas nuevo al mas viejo.

    Una sola peticion a la web (con `all=1`, que es la unica forma de traerlos
    todos y en orden). Con cuenta en el `.env` se entra antes, y entonces la
    web manda tambien las respuestas dentro del bloque de su comentario, y
    `_respuestas()` las devuelve como un comentario mas de la lista. Si la
    web no devuelve la lista —mantenimiento, login wall o HTML nuevo— lanza
    `ErrorComentarios`: devolver [] a ciegas haria creer que la ficha no tiene
    comentarios y se repetirian avisos viejos.
    """
    sesion = _sesion()
    try:
        respuesta = _traer(sesion, title_id)
        texto = respuesta.text or ""
        if _hay_cuenta() and (_FUERA in texto or _SIN_ENTRAR in texto):
            # la sesion caduco: la web contesta con el login (o con su aviso)
            # en vez del AJAX, asi que se vuelve a entrar y se repite una vez
            _olvidar()
            _entrar(sesion)
            respuesta = _traer(sesion, title_id)
    except ErrorComentarios:
        raise
    except Exception as error:                      # noqa: BLE001
        raise ErrorComentarios(
            f"no se pudo leer la ficha {title_id} en la web: {error}") from error

    if respuesta.status_code != 200:
        raise ErrorComentarios(
            f"la web respondio HTTP {respuesta.status_code} al pedir los "
            f"comentarios de la ficha {title_id}")
    pagina = respuesta.text or ""
    if not _MARCAS.search(pagina):
        # sin marcas no hay nada que leer: o la ficha esta vacia (la web lo
        # dice con su plantilla) o es otra pagina (login, mantenimiento)
        if "No hay comentarios" in pagina:
            return []
        raise ErrorComentarios(
            f"la web no devolvio los comentarios de la ficha {title_id}")
    return _leer(pagina, int(title_id))


# --- la nota de la ficha ----------------------------------------------------
# La API manda `imdb_score` roto en algunas fichas (236585, 22042...: votos, no
# notas) y la unica nota buena esta en la ficha de la web, en su bloque de
# siempre:
#
#   <div id="STARS_CONTAINER" class="STARS_CONTAINER2"><div class="SEP">
#   <small>Puntuación IMDB</small><br/>
#   <img ...star_full.svg> ... <img ...star_empty2.svg>&nbsp;7.4
#   </div>
#
# El numero va pegado a las estrellas, detras de un `&nbsp;`, y las fichas sin
# nota de IMDb no traen ese bloque (solo el de "Puntuación usuarios"). Por eso
# se busca primero el `</div>` que lo cierra y el numero solo dentro de el.
_NOTA_BLOQUE = re.compile(r"<small>Puntuaci[oó]n IMDB</small>(.*?)</div>",
                          re.DOTALL)
_NOTA_NUMERO = re.compile(r"&nbsp;\s*(\d{1,2}(?:[.,]\d+)?)")

#: Notas ya pedidas a la web: id -> nota (None = la web tampoco la enseña).
_NOTAS: dict[int, float | None] = {}
_MAX_NOTAS = 400
_cerrojo_notas = threading.Lock()


def _nota_de(pagina: str) -> float | None:
    """La nota que la ficha de la web pinta junto a "Puntuación IMDB"."""
    bloque = _NOTA_BLOQUE.search(pagina or "")
    if bloque is None:
        return None
    numero = _NOTA_NUMERO.search(bloque.group(1))
    if numero is None:
        return None
    try:
        return round(float(numero.group(1).replace(",", ".")), 1)
    except ValueError:
        return None


def nota(title_id: int) -> float | None:
    """La nota de IMDb de una ficha, leida de la web (`7.4`), o None.

    La llama `hispashare._titulo()` por el gancho `NOTA_WEB` cuando el
    `imdb_score` de la API no es una nota (ver `hispashare._nota`). La ficha de
    la web pesa ~100 KB, asi que el resultado -- tambien el None -- se recuerda
    por id y no se vuelve a pedir; y sin cuenta en el `.env` ni se intenta: un
    invitado solo ve el formulario de login.

    Si algo falla devuelve None **sin recordarlo** (que se reintente en la
    proxima pasada): la nota es un adorno del texto, no puede tumbar un aviso.
    """
    try:
        title_id = int(title_id or 0)
    except (TypeError, ValueError):
        return None
    if not title_id or not _hay_cuenta():
        return None
    with _cerrojo_notas:
        if title_id in _NOTAS:
            return _NOTAS[title_id]

    try:
        sesion = _sesion()
        _cortesia()
        respuesta = sesion.get(f"{WEB_URL}/?view=title&id={title_id}",
                               timeout=TIMEOUT)
        texto = respuesta.text or ""
        if _FUERA in texto or _SIN_ENTRAR in texto:
            # la sesion caduco: la web contesta con el login en vez de la ficha
            _olvidar()
            _entrar(sesion)
            _cortesia()
            respuesta = sesion.get(f"{WEB_URL}/?view=title&id={title_id}",
                                   timeout=TIMEOUT)
            texto = respuesta.text or ""
        if respuesta.status_code != 200:
            return None
        valor = _nota_de(texto)
    except Exception:                               # noqa: BLE001
        return None

    with _cerrojo_notas:
        if len(_NOTAS) >= _MAX_NOTAS:
            _NOTAS.pop(next(iter(_NOTAS)), None)
        _NOTAS[title_id] = valor
    return valor
