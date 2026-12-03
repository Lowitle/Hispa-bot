#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""arr.py - los botones "Añadir a Radarr / Sonarr".

Radarr y Sonarr comparten la misma API v3, asi que casi todo vive en una clase
base y cada uno solo aporta lo suyo (biblioteca, lookup y como se da de alta).

Ninguno de los dos habla eD2K: el puente es mularr, que publica cada fichero de
hispashare como un magnet falso cuyo `btih` es **sha1 del hash eD2K** y que
lleva el elink dentro del parametro `dn`. Ese magnet es el que entiende su
qBittorrent de mentira para encargarle la descarga a aMule.

Con eso, "cazar" la release exacta tiene dos caminos:

1. si mularr ya la anuncia, aparece en `GET /release` con el hash como `guid` y
   basta `POST /release` para que el *arr la descargue;
2. si su indice todavia no la tiene (lo normal en una serie recien dada de
   alta), el bot fabrica el mismo magnet y lo empuja con `POST /release/push`,
   de modo que la decision la sigue tomando el *arr con su perfil y su lista de
   seguimiento, pero sin depender del catalogo de mularr. Con los nombres de
   hispashare (tildes, sin año, `HD720`...) el *arr contesta a veces "unable to
   parse", y como el idioma y los formatos personalizados los saca del propio
   nombre, tambien puede contestar "Spanish is wanted, but found English": para
   eso esta `titulo_rescate()`, que pone la ficha y su año delante y deja detras
   los idiomas y la calidad del nombre, sin tocar el elink que se descarga.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
import unicodedata
from datetime import datetime, timezone
from urllib.parse import quote

from dotenv import load_dotenv

load_dotenv()

TIMEOUT = float(os.getenv("ARR_TIMEOUT") or 60)
TIMEOUT_RELEASES = float(os.getenv("ARR_TIMEOUT_RELEASES") or 180)
CACHE = float(os.getenv("ARR_CACHE") or 60)


def _si(valor: str | None, por_defecto: bool = True) -> bool:
    if valor is None or not str(valor).strip():
        return por_defecto
    return str(valor).strip().lower() not in ("0", "no", "false", "off")


#: Intentar descargar exactamente la release avisada (por el hash eD2K del
#: fichero, que es el guid que ven Radarr y Sonarr).
CAZAR = _si(os.getenv("CAZAR_RELEASE"))

#: Nombre del indexer Torznab de mularr, para elegirlo si hay varios.
INDEXER = (os.getenv("ARR_INDEXER") or "mularr").strip()

#: Como llama el *arr a cada idioma -> como se dice en el boton.
IDIOMAS = {"english": "inglés", "spanish": "castellano", "french": "francés",
           "german": "alemán", "italian": "italiano", "portuguese": "portugués",
           "japanese": "japonés", "korean": "coreano", "russian": "ruso",
           "chinese": "chino", "dutch": "neerlandés", "swedish": "sueco",
           "unknown": "sin idioma", "any": "cualquiera", "original": "el original"}


def _idioma(nombre: str) -> str:
    """Los idiomas que nombra el *arr, en castellano (o tal cual)."""
    texto = str(nombre or "").strip()
    original = re.fullmatch(r"original language \((.+)\)", texto, re.IGNORECASE)
    if original:                        # "Original Language (English)"
        return f"el idioma original ({_idioma(original.group(1))})"
    if "," in texto:                    # "English, Unknown"
        return ", ".join(_idioma(parte) for parte in texto.split(","))
    return IDIOMAS.get(texto.lower(), texto)


#: Rechazos de Radarr/Sonarr -> lo que se le cuenta al usuario. Se buscan en
#: orden y, si el patron trae grupos con nombre, se rellenan en el texto: asi
#: "WEBDL-2160p is not wanted in profile" acaba en "el perfil no admite
#: WEBDL-2160p", que dice cual es la calidad que sobra. El orden es tambien el
#: de importancia en el mensaje: primero lo que de verdad impide la descarga y
#: al final lo que solo dice como ha leido la release (`_peso`), que si no tapa
#: el motivo bueno (el *arr rechaza por cuatro cosas y la que importa es una).
MOTIVOS = (
    (r"existing file meets cutoff", "ya lo tienes a esa calidad"),
    (r"existing file and the quality profile does not allow upgrades",
     "ya lo tienes y el perfil no permite mejorarlo"),
    (r"already meets cutoff|already in queue|in queue already",
     "ya hay una descarga igual en la cola"),
    (r"blacklist|blocklist", "esa release está en la lista negra"),
    (r"download client", "el cliente de descarga (mularr) no está disponible"),
    (r"(?P<calidad>[\w .+\-]+?) is not wanted in profile",
     "el perfil no admite {calidad}"),
    (r"episode wasn'?t requested", "ese episodio no está en seguimiento"),
    (r"series wasn'?t requested", "la serie no está en seguimiento"),
    (r"movie wasn'?t requested", "la película no está en seguimiento"),
    (r"wrong season|wrong series|wrong movie", "el fichero es de otra temporada"),
    (r"unable to match|unknown (movie|series)",
     "no lo reconoce como parte de la ficha"),
    (r"unable to parse", "no sabe leer el nombre del fichero"),
    (r"unknown quality|quality .*unknown", "no reconoce la calidad de la release"),
    # el *arr saca el idioma del propio nombre; si no lo dice da por hecho
    # ingles y un perfil en castellano lo tira ("Spanish is wanted, but found
    # English"). Es lo que arregla el titulo de rescate, que copia los idiomas
    (r"(?P<quiero>[\w ()]+?) is wanted, but found (?P<trae>[\w ,.\-]+)$",
     lambda grupos: (f"el perfil pide {_idioma(grupos['quiero'])} y la release "
                     f"viene en {_idioma(grupos['trae'])}")),
    # ...y los formatos personalizados, que salen de los tokens del nombre
    (r"custom formats?\s+have score (?P<puntos>-?\d+) below .*"
     r"minimum (?P<minimo>-?\d+)",
     "no llega al mínimo de formatos del perfil ({puntos} < {minimo})"),
    (r"not a custom format upgrade|custom formats", "los formatos no lo mejoran"),
)


def magnet(elink: str, hash_fichero: str = "") -> str:
    """El magnet que espera mularr a partir del elink eD2K.

    `btih` es sha1 del hash eD2K y el elink viaja urlencodeado en `dn`: es
    exactamente lo que publica su feed Torznab, comprobado con releases reales.
    """
    elink = (elink or "").strip()
    if not elink.lower().startswith("ed2k://"):
        return ""
    buscado = (hash_fichero or "").strip().lower()
    if len(buscado) != 32:
        partes = elink.split("|")
        buscado = partes[4].strip().lower() if len(partes) > 4 else ""
    if len(buscado) != 32:
        return ""
    return (f"magnet:?xt=urn:btih:{hashlib.sha1(buscado.encode()).hexdigest()}"
            f"&dn={quote(elink, safe='()')}")


def _nombre_fichero(elink: str) -> str:
    """El nombre del fichero eD2K tal cual: el titulo que publica mularr."""
    partes = str(elink or "").split("|")
    return partes[2].strip() if len(partes) > 2 else ""


def titulo_release(elink: str, hash_fichero: str = "") -> str:
    """El nombre del fichero eD2K en la forma que esperan Radarr y Sonarr.

    Es el plan B del push: los *arr leen bien el nombre tal cual lo publica
    hispashare, pero si algun dia contestan que no reconocen la release, los
    parentesis, el ".by.<ripper>" y la firma "(hispashare.org)" se quitan para
    dejar "Titulo.(2001).BDRip.1080p.x264-EAC3". El elink completo sigue
    viajando en el magnet, que es lo unico que mira mularr.
    """
    partes = str(elink or "").split("|")
    nombre = partes[2].strip() if len(partes) > 2 else ""
    if not nombre:
        return str(hash_fichero or "").strip()
    nombre = re.sub(r"\.(mkv|mp4|avi|m4v|ts|iso|wmv)$", "", nombre, flags=re.IGNORECASE)
    nombre = re.sub(r"\s*[\(\[]\s*hispashare[^\)\]]*[\)\]]", "", nombre,
                    flags=re.IGNORECASE)
    nombre = nombre.strip(" ._-")
    nombre = re.sub(r"[._\-]by[._\-][^._\-]+$", "", nombre, flags=re.IGNORECASE)
    nombre = re.sub(r"[()\[\]]", ".", nombre).strip(" ._-")
    return re.sub(r"(?:\s*\.\s*){2,}", ".", nombre)


def _sin_acentos(texto: str) -> str:
    """El texto en ASCII: los *arr no casan "Génesis" con "Genesis"."""
    return (unicodedata.normalize("NFKD", str(texto or ""))
            .encode("ascii", "ignore").decode().strip())


#: Como se llama la calidad en el fichero -> como la entiende el *arr.
RESOLUCIONES = ((r"2160|3840|micro4k|(?<![a-z0-9])4k", "2160p"),
                (r"1080", "1080p"), (r"720", "720p"),
                (r"576|dvd", "576p"), (r"480", "480p"))

#: La fuente, que es lo que mira el perfil: sin ella Radarr da por hecho HDTV.
FUENTES = ((r"bdremux|blu-?ray|bd-?rip|br-?rip", "BluRay"),
           (r"web-?dl|webdl", "WEB-DL"),
           (r"web-?rip", "WEBRip"),
           (r"hdtv|pdtv", "HDTV"),
           (r"dvd-?rip|dvd-?r\b|dvd5|dvd9", "DVD"))


def _resolucion_del_nombre(elink: str) -> str:
    nombre = _nombre_fichero(elink).lower()
    for patron, resolucion in RESOLUCIONES:
        if re.search(patron, nombre):
            return resolucion
    return ""


def _fuente_del_nombre(elink: str) -> str:
    nombre = _nombre_fichero(elink).lower()
    for patron, fuente in FUENTES:
        if re.search(patron, nombre):
            return fuente
    return ""


def _episodio_del_nombre(elink: str) -> str:
    """El "S03E07" del nombre del fichero, si lo lleva.

    Hispashare usa de todo: "S03E07", "T03E07", "T03C07" y "3x12".
    """
    nombre = _nombre_fichero(elink)
    for patron in (r"[SsTt](\d{1,2})[EeCc](\d{1,3})",
                   r"(?<![\dA-Za-z])(\d{1,2})x(\d{2,3})(?![\dA-Za-z])"):
        encontrado = re.search(patron, nombre)
        if encontrado:
            temporada, capitulo = int(encontrado.group(1)), int(encontrado.group(2))
            return f"S{temporada:02d}E{capitulo:02d}"
    return ""


def _cola_del_nombre(elink: str, anyo=None, episodio: str = "") -> str:
    """Lo que el nombre de hispashare trae detras de la ficha: idiomas y calidad.

    Se corta por donde acaba la ficha —el S03E12 (o 3x12) del capitulo, o el año
    de la pelicula— y se devuelve el resto del nombre ya limpio de
    `titulo_release()`, que es donde la firma del tracker y el ".by.<ripper>" ya
    no estan. Con "Ahora.y.siempre.(Henry.Hathaway,1934).(Spanish.English.Subs).
    BDRip.1080p.x264-AC3.by.Marc27.(hispashare.com).mkv" devuelve
    "Spanish.English.Subs.BDRip.1080p.x264-AC3".
    """
    limpio = titulo_release(elink)
    if not limpio:
        return ""
    ancla = None
    if episodio:
        ancla = re.search(r"[SsTt]\d{1,2}[EeCc]\d{1,3}"
                          r"|(?<![\dA-Za-z])\d{1,2}x\d{2,3}(?![\dA-Za-z])", limpio)
    if ancla is None and anyo:
        ancla = re.search(rf"(?<!\d){int(anyo)}(?!\d)", limpio)
    if ancla is None:
        return ""
    return limpio[ancla.end():].strip(" ._-")


def titulo_rescate(titulo: str, anyo=None, elink: str = "",
                   episodio: str = "") -> str:
    """Un nombre que Radarr y Sonarr reconocen seguro: ficha, año y calidad.

    Media hispashare llega como "Terminator.Génesis.(Spanish.English.Subs).
    HD720.x264-AC3": sin año, con tildes y con resoluciones que no son las de
    siempre, y el *arr contesta "Unable to parse release". Con la ficha de
    TMDb/TVDB se compone el principio ("Terminator.Genesis.2015") y detras se
    copia **tal cual** lo que ya traia el nombre ("Spanish.English.Subs.HD720.
    x264-AC3"), que no es adorno:

    * el idioma sale del nombre y, si no lo dice, el *arr da por hecho **ingles**
      y un perfil en castellano tira la release ("Spanish is wanted, but found
      English"); y
    * los formatos personalizados tambien salen de ahi ("Spanish.Subs", "x264")
      y el perfil exige un minimo de puntuacion: un nombre inventado de cero
      saca 0 y no vale ("Custom Formats have score 0 below ... minimum 4").

    Solo cambia el titulo que se le manda: el magnet sigue llevando el elink de
    verdad, asi que lo que se descarga es el fichero avisado.
    """
    piezas = [re.sub(r"[^A-Za-z0-9]+", ".", _sin_acentos(titulo)).strip(" .")]
    if anyo and str(int(anyo)) not in piezas[0].split("."):
        piezas.append(str(int(anyo)))    # "Trinity 2026" no lleva "2026.2026"
    if episodio:
        piezas.append(episodio)
    cola = _cola_del_nombre(elink, anyo, episodio)
    if cola:
        piezas.append(cola)
    else:
        # sin año ni episodio en el nombre no hay donde cortar: al menos la
        # fuente y la resolucion, que sin fuente el *arr da por hecho HDTV
        piezas.append(_fuente_del_nombre(elink))
        piezas.append(_resolucion_del_nombre(elink))
    return ".".join(pieza for pieza in piezas if pieza)


#: Rechazos que otro titulo puede arreglar. No es solo que el *arr no sepa que
#: ficha es o con que calidad se come el nombre: tambien saca del propio nombre
#: el idioma (sin el, da por hecho ingles) y los tokens de los formatos
#: personalizados, que el perfil exige con una puntuacion minima. Con los nombres
#: de hispashare, "(Spanish.English.Subs)" y "x264-AC3" son justo eso.
_ARREGLABLE = re.compile(r"unable to (parse|match)"
                         r"|unknown (movie|series|quality)"
                         r"|is wanted, but found"
                         r"|custom formats?\s+have score")


def _arreglable(decision: dict) -> bool:
    """La release no esta mal: es que hay que mandarsela con otro nombre."""
    return any(_ARREGLABLE.search(str(motivo).lower())
               for motivo in decision.get("rejections") or [])


def _traducir(texto: str) -> str:
    """Un rechazo del *arr, en corto y en castellano (o vacio si no se sabe)."""
    for patron, traduccion in MOTIVOS:
        encontrado = re.search(patron, str(texto), flags=re.IGNORECASE)
        if encontrado:
            if callable(traduccion):    # hay motivos que necesitan traducir
                return traduccion(encontrado.groupdict())    # el idioma
            try:
                return traduccion.format(**encontrado.groupdict())
            except (KeyError, IndexError):
                return traduccion
    return ""


def _rescates_de_ficha(fichas, anyo=None, elink: str = "",
                       episodio: str = "") -> list[str]:
    """Titulos de rescate, uno por cada nombre con el que el *arr ve la ficha.

    Radarr y Sonarr casan la release empujada con la biblioteca por el titulo:
    el principal, el original y los alternativos. El de `/lookup` no vale, que
    puede venir en otro idioma que el de la ficha ya dada de alta y no casar
    nunca ("Unable to match to existing movie in Library"). Por eso se prueban
    todos los que trae la propia ficha.
    """
    titulos: list[str] = []
    for ficha in fichas:
        if not ficha:
            continue
        titulos.append(ficha.get("title"))
        titulos.append(ficha.get("originalTitle"))
        for alternativo in ficha.get("alternativeTitles") or []:
            titulos.append(alternativo.get("title")
                           if isinstance(alternativo, dict) else alternativo)
    vistos = dict.fromkeys(str(titulo or "").strip() for titulo in titulos)
    return [titulo_rescate(titulo, anyo, elink, episodio)
            for titulo in vistos if titulo]


def _fecha_arr(fecha=None) -> str:
    """Fecha ISO 8601 en UTC: el `publishDate` que pide /release/push."""
    if isinstance(fecha, datetime):
        momento = fecha if fecha.tzinfo else fecha.replace(tzinfo=timezone.utc)
    else:
        momento = datetime.now(timezone.utc)
    return momento.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ErrorArr(RuntimeError):
    """Radarr/Sonarr no configurado, sin respuesta o rechazando la peticion."""


_sesion = None
_cerrojo = threading.Lock()


def _pedir_sesion():
    global _sesion
    with _cerrojo:
        if _sesion is None:
            from curl_cffi import requests as curl_requests

            _sesion = curl_requests.Session()
        return _sesion


def _mensaje_error(respuesta) -> str:
    """Saca el texto util de un 4xx de Radarr/Sonarr (lista de errores)."""
    try:
        datos = respuesta.json()
    except ValueError:
        return f"HTTP {respuesta.status_code}"
    if isinstance(datos, list):
        textos = []
        for elemento in datos:
            if isinstance(elemento, dict):
                textos.append(str(elemento.get("errorMessage")
                                  or elemento.get("message") or elemento))
            else:
                textos.append(str(elemento))
        return "; ".join(textos)[:400] or f"HTTP {respuesta.status_code}"
    if isinstance(datos, dict):
        return str(datos.get("message") or datos.get("errorMessage")
                   or datos)[:400]
    return f"HTTP {respuesta.status_code}"


class Servicio:
    """Lo comun de Radarr y Sonarr (API v3 con cabecera X-Api-Key)."""

    nombre = "arr"
    puerto = 0
    ruta_biblioteca = ""

    def __init__(self) -> None:
        prefijo = self.nombre.upper()
        self.base = (os.getenv(f"{prefijo}_URL")
                     or f"http://localhost:{self.puerto}").rstrip("/")
        self.clave = (os.getenv(f"{prefijo}_API_KEY") or "").strip()
        try:
            self.perfil = int(os.getenv(f"{prefijo}_PERFIL") or 4)
        except ValueError:
            self.perfil = 4
        self.raiz = (os.getenv(f"{prefijo}_ROOT") or "").rstrip("/")
        self._cache: list | None = None
        self._cache_cuando = 0.0
        self._indexer: dict | None = None

    # -- infraestructura ----------------------------------------------------
    @property
    def configurado(self) -> bool:
        return bool(self.base and self.clave)

    @property
    def titulo(self) -> str:
        return self.nombre.title()

    def __str__(self) -> str:
        return f"{self.titulo} ({self.base})"

    def _pedir(self, metodo: str, ruta: str, **opciones):
        if not self.configurado:
            raise ErrorArr(f"{self.titulo} no esta configurado "
                           f"(faltan {self.nombre.upper()}_URL o "
                           f"{self.nombre.upper()}_API_KEY)")
        opciones.setdefault("timeout", TIMEOUT)
        try:
            respuesta = _pedir_sesion().request(
                metodo, f"{self.base}/api/v3{ruta}",
                headers={"X-Api-Key": self.clave, "Accept": "application/json"},
                **opciones)
        except Exception as error:                  # noqa: BLE001
            raise ErrorArr(f"{self.titulo}: no responde ({error})") from error
        if respuesta.status_code >= 400:
            raise ErrorArr(f"{self.titulo}: {_mensaje_error(respuesta)}")
        if not respuesta.content:
            return None
        try:
            return respuesta.json()
        except ValueError:
            return None

    def biblioteca(self, refrescar: bool = False) -> list[dict]:
        """Todo lo que hay dado de alta (cacheado unos segundos)."""
        if (refrescar or self._cache is None
                or time.monotonic() - self._cache_cuando > CACHE):
            self._cache = self._pedir("GET", self.ruta_biblioteca) or []
            self._cache_cuando = time.monotonic()
        return self._cache

    def perfil_valido(self) -> str | None:
        """Nombre del perfil configurado, o None si ese id no existe."""
        for perfil in self._pedir("GET", "/qualityprofile") or []:
            if int(perfil.get("id") or 0) == self.perfil:
                return str(perfil.get("name") or self.perfil)
        return None

    def raiz_valida(self) -> bool:
        for carpeta in self._pedir("GET", "/rootfolder") or []:
            if str(carpeta.get("path") or "").rstrip("/") == self.raiz:
                return True
        return False

    def indexer_torznab(self) -> dict | None:
        """El indexer Torznab del *arr (el de mularr): {"id", "name"}.

        El push necesita identificarlo; si hay varios se queda con el que se
        llame como ARR_INDEXER ("mularr" por defecto) y, si no, con el primero.
        """
        if self._indexer is not None:
            return self._indexer or None
        elegido = None
        for indexer in self._pedir("GET", "/indexer") or []:
            if str(indexer.get("implementation") or "") != "Torznab":
                continue
            if elegido is None:
                elegido = indexer
            if INDEXER and INDEXER.lower() in str(indexer.get("name") or "").lower():
                elegido = indexer
                break
        self._indexer = ({"id": int(elegido.get("id") or 0),
                          "name": str(elegido.get("name") or "")}
                         if elegido else {})
        return self._indexer or None

    def empujar(self, hash_fichero: str, elink: str, fecha=None,
                titulo: str = "", rescates=()) -> dict:
        """Manda al *arr una release que mularr aun no anuncia.

        Se fabrica el mismo magnet que publicaria su feed y se manda a
        `/release/push`: el *arr lo evalua con su perfil y su lista de
        seguimiento y, si le vale, lo encarga como cualquier otra descarga.
        Devuelve su decision (`approved`, `rejections`...).

        El titulo va tal cual lo publica hispashare, que es el que mularr
        anuncia y el que ya conocen los perfiles (formatos personalizados
        incluidos). Si el *arr contesta que no sabe leerlo ("unable to parse",
        "unknown quality", "unable to match"), que la lee en otro idioma ("is
        wanted, but found English") o que no llega al minimo de formatos, se
        reintenta con el titulo limpio de `titulo_release()` y con los de
        `rescates`: el nombre de la ficha con su año, la calidad y los idiomas
        del fichero, que compone `_rescates_de_ficha()` (uno por cada titulo con
        el que el *arr conoce la ficha, que es por donde busca). Se para en la
        primera decision que no se pueda arreglar cambiando el nombre: si el
        perfil la rechaza de verdad ("ya lo tienes a esa calidad"), ningun
        titulo lo cambia. Un 400 ("Unable to parse") tampoco corta la cascada:
        ese titulo no hay quien lo lea, pero el siguiente puede valer.
        """
        enlace = magnet(elink, hash_fichero)
        if not enlace:
            raise ErrorArr("esa release no trae un elink eD2K válido")
        partes = str(elink or "").split("|")
        cuerpo = {
            "downloadUrl": enlace,
            "magnetUrl": enlace,
            "protocol": "torrent",
            "publishDate": _fecha_arr(fecha),
            "size": int(partes[3]) if len(partes) > 3 and partes[3].isdigit() else 0,
            "indexerId": 0,
            "indexer": "",
            "categories": [],
        }
        indexer = self.indexer_torznab()
        if indexer:
            cuerpo["indexerId"] = indexer["id"]
            cuerpo["indexer"] = indexer["name"]
        candidatos = [candidato for candidato in dict.fromkeys(
            (titulo, _nombre_fichero(elink),
             titulo_release(elink, hash_fichero), *rescates))
            if candidato and candidato.strip()]
        decision: dict = {}
        ultimo_error: ErrorArr | None = None
        for candidato in candidatos or [hash_fichero]:
            cuerpo["title"] = candidato
            try:
                decision = self._push(cuerpo)
            except ErrorArr as error:       # 400: ese nombre no hay quien lo lea
                ultimo_error = error
                continue
            ultimo_error = None
            if not _arreglable(decision):
                break
        if ultimo_error is not None and not decision:
            raise ultimo_error
        return decision

    def _push(self, cuerpo: dict) -> dict:
        """Un POST a `/release/push` con su decision ya normalizada."""
        decision = self._pedir("POST", "/release/push", json=cuerpo,
                               timeout=TIMEOUT_RELEASES)
        if isinstance(decision, list):
            decision = decision[0] if decision else {}
        return decision or {}


class Radarr(Servicio):
    """Peliculas: /movie, /movie/lookup, /release?movieId=."""

    nombre = "radarr"
    puerto = 7878
    ruta_biblioteca = "/movie"

    def buscar(self, imdb_id: str) -> dict | None:
        """Ficha de TMDb a partir del IMDb id (el que trae hispashare)."""
        datos = self._pedir("GET", "/movie/lookup",
                            params={"term": f"imdb:{imdb_id}"}) or []
        for pelicula in datos:
            if str(pelicula.get("imdbId") or "").lower() == imdb_id.lower():
                return pelicula
        return datos[0] if datos else None

    def en_biblioteca(self, tmdb_id: int) -> dict | None:
        for pelicula in self.biblioteca():
            if int(pelicula.get("tmdbId") or 0) == int(tmdb_id):
                return pelicula
        return None

    def anadir(self, pelicula: dict) -> dict:
        """Alta en Radarr sin buscar todavia (la busqueda se decide despues)."""
        cuerpo = {
            "tmdbId": pelicula.get("tmdbId"),
            "title": pelicula.get("title"),
            "year": pelicula.get("year") or 0,
            "qualityProfileId": self.perfil,
            "rootFolderPath": self.raiz,
            "monitored": True,
            "minimumAvailability": pelicula.get("minimumAvailability") or "released",
            "addOptions": {"searchForMovie": False},
        }
        if pelicula.get("images"):
            cuerpo["images"] = pelicula["images"]
        anadida = self._pedir("POST", "/movie", json=cuerpo) or {}
        self._cache = None                      # la proxima consulta, de cero
        return anadida

    def monitorear(self, pelicula: dict) -> dict:
        """Deja la pelicula en seguimiento si estaba en la biblioteca sin el."""
        cuerpo = dict(pelicula)
        cuerpo["monitored"] = True
        actualizada = self._pedir("PUT", f"/movie/{int(pelicula['id'])}",
                                  json=cuerpo) or {}
        self._cache = None
        return actualizada

    def releases(self, movie_id: int) -> list[dict]:
        """Lanza una busqueda en los indexers y devuelve lo que ve Radarr."""
        return self._pedir("GET", "/release",
                           params={"movieId": int(movie_id)},
                           timeout=TIMEOUT_RELEASES) or []

    def coger(self, release: dict) -> None:
        self._pedir("POST", "/release",
                    json={"guid": release["guid"],
                          "indexerId": release["indexerId"]})

    def buscar_ahora(self, movie_id: int) -> None:
        self._pedir("POST", "/command",
                    json={"name": "MoviesSearch", "movieIds": [int(movie_id)]})


class Sonarr(Servicio):
    """Series: /series, /series/lookup, /release?seriesId=&seasonNumber=."""

    nombre = "sonarr"
    puerto = 8989
    ruta_biblioteca = "/series"

    def buscar(self, imdb_id: str) -> dict | None:
        datos = self._pedir("GET", "/series/lookup",
                            params={"term": f"imdb:{imdb_id}"}) or []
        for serie in datos:
            if str(serie.get("imdbId") or "").lower() == imdb_id.lower():
                return serie
        return datos[0] if datos else None

    def en_biblioteca(self, tvdb_id: int) -> dict | None:
        for serie in self.biblioteca():
            if int(serie.get("tvdbId") or 0) == int(tvdb_id):
                return serie
        return None

    def anadir(self, serie: dict, temporadas: list[int] | None = None) -> dict:
        """Alta en Sonarr. Con `temporadas`, solo esas quedan en seguimiento.

        El `monitor` va en "skip" a proposito: Sonarr crea los episodios
        copiando la marca de su temporada, y con "none" los dejaria todos sin
        seguir y no descargaria nada de lo que le empujemos.
        """
        todas = [int(t.get("seasonNumber") or 0)
                 for t in serie.get("seasons") or []]
        elegidas = [t for t in (temporadas or todas) if t in todas] or todas
        cuerpo = {
            "tvdbId": serie.get("tvdbId"),
            "title": serie.get("title"),
            "year": serie.get("year") or 0,
            "qualityProfileId": self.perfil,
            "rootFolderPath": self.raiz,
            "monitored": True,
            "seasonFolder": True,
            "seasons": [{"seasonNumber": numero,
                         "monitored": numero in elegidas} for numero in todas],
            "addOptions": {
                "monitor": "skip" if temporadas else "all",
                "searchForMissingEpisodes": False,
            },
            "images": serie.get("images") or [],
        }
        anadida = self._pedir("POST", "/series", json=cuerpo) or {}
        self._cache = None
        return anadida

    def releases(self, series_id: int, temporada: int | None) -> list[dict]:
        parametros = {"seriesId": int(series_id)}
        if temporada is not None:
            parametros["seasonNumber"] = int(temporada)
        return self._pedir("GET", "/release", params=parametros,
                           timeout=TIMEOUT_RELEASES) or []

    def coger(self, release: dict) -> None:
        self._pedir("POST", "/release",
                    json={"guid": release["guid"],
                          "indexerId": release["indexerId"]})

    def buscar_ahora(self, series_id: int, temporada: int | None) -> None:
        if temporada is None:
            self._pedir("POST", "/command",
                        json={"name": "SeriesSearch", "seriesId": int(series_id)})
        else:
            self._pedir("POST", "/command",
                        json={"name": "SeasonSearch", "seriesId": int(series_id),
                              "seasonNumber": int(temporada)})

    def episodios(self, series_id: int,
                  temporada: int | None = None) -> list[dict]:
        """Los episodios de una temporada o, sin numero, los de la serie."""
        parametros = {"seriesId": int(series_id)}
        if temporada is not None:
            parametros["seasonNumber"] = int(temporada)
        return self._pedir("GET", "/episode", params=parametros) or []

    def monitorear(self, serie: dict, temporada: int | None = None) -> dict:
        """Pone en seguimiento una temporada, o la serie entera sin numero.

        Con `temporada` se marca solo esa y se respeta lo que ya estuviera
        marcado; sin ella se marcan todas, que es lo que pide "serie
        completa". La serie entera necesita ademas `monitored` en la ficha, no
        solo en las temporadas: una serie sin seguir no busca nada.
        """
        cuerpo = dict(serie)
        cuerpo["monitored"] = True          # una serie sin seguir no busca nada
        cuerpo["seasons"] = [
            {"seasonNumber": int(estacion.get("seasonNumber") or 0),
             "monitored": bool(estacion.get("monitored"))
             or temporada is None
             or int(estacion.get("seasonNumber") or 0) == int(temporada)}
            for estacion in serie.get("seasons") or []
        ]
        actualizada = self._pedir("PUT", f"/series/{int(serie['id'])}",
                                  json=cuerpo) or {}
        self._cache = None
        return actualizada

    def seguir_episodios(self, series_id: int,
                         temporada: int | None = None) -> list[int]:
        """Marca como seguidos los episodios sueltos de la temporada o serie.

        Con `monitor: "skip"` Sonarr crea los episodios sin seguir y el push
        se rechazaria con "Episode wasn't requested". Al tocar la temporada
        suele marcarlos, pero no siempre: se comprueban uno a uno y se rematan
        por `/episode/monitor`. Sin `temporada` vale para la serie entera, que
        es lo que necesita "serie completa". Devuelve los que ha tenido que
        marcar.
        """
        if not series_id:
            return []
        pendientes = [int(episodio["id"])
                      for episodio in self.episodios(series_id, temporada)
                      if episodio.get("id") and not episodio.get("monitored")]
        if pendientes:
            self._pedir("PUT", "/episode/monitor",
                        json={"episodeIds": pendientes, "monitored": True})
        return pendientes


RADARR = Radarr()
SONARR = Sonarr()


# --- utilidades comunes -----------------------------------------------------
def _por_hash(releases, hash_fichero: str) -> dict | None:
    """La release cuyo guid lleva el hash eD2K del elink que hemos avisado."""
    buscado = (hash_fichero or "").strip().lower()
    if not buscado:
        return None
    for release in releases or []:
        if buscado in str(release.get("guid") or "").lower():
            return release
    return None


def _peso(texto: str) -> int:
    """Que importante es un rechazo: su sitio en MOTIVOS (lo grave, primero)."""
    for indice, (patron, _) in enumerate(MOTIVOS):
        if re.search(patron, str(texto), flags=re.IGNORECASE):
            return indice
    return len(MOTIVOS)


def _motivos(release: dict) -> str:
    """Los rechazos del *arr, traducidos y en corto (para el mensaje).

    El *arr rechaza por todo lo que no le cuadra, asi que se ordenan por
    importancia antes de recortar: contar "Spanish is wanted, but found English"
    cuando lo que pasa es que "ya lo tienes a esa calidad" lía mas que ayuda.
    """
    from formato import esc

    motivos: list[tuple[int, str]] = []
    for motivo in release.get("rejections") or []:
        if not motivo:
            continue
        texto = str(motivo)
        frase = _traducir(texto) or texto[:120]
        if frase not in [ya_dicha for _, ya_dicha in motivos]:
            motivos.append((_peso(texto), frase))
    motivos.sort(key=lambda par: par[0])
    return (esc("; ".join(frase for _, frase in motivos[:3]))
            or "sin permisos en el perfil")


def _motivo_de_error(error: Exception) -> str:
    """Un fallo del *arr, traducido si es uno de los que se conocen."""
    from formato import esc

    texto = str(error)
    return esc(_traducir(texto) or texto)


def _en_cola(servicio: Servicio, releases, pendientes,
             rescates=()) -> list[str]:
    """Encarga en el *arr los ficheros pedidos y cuenta lo que ha pasado.

    `pendientes` es [(hash, elink)] en el orden que se quieren, porque una
    release de hispashare puede ser los ocho capitulos de una temporada. Cada
    fichero se busca primero en lo que ya ve el *arr (el guid lleva el hash
    eD2K) y, si mularr todavia no lo anuncia, se le empuja el magnet del elink.
    `rescates` son los titulos de `_rescates_de_ficha()` para cuando el *arr se
    atasca con el nombre que publica mularr (aunque ya lo tenga en su indice, si
    no lo sabe leer —o lo lee en otro idioma, o sin formatos— no hay nada que
    coger: hay que empujarlo con otro nombre, que es lo que arregla el rescate).
    Devuelve las lineas del mensaje (vacio si no habia nada que encargar).
    """
    from formato import esc

    pedidos = [(hash_fichero, elink) for hash_fichero, elink in pendientes
               if hash_fichero]
    if not pedidos:
        return []

    encargados: list[str] = []
    rechazos: list[str] = []
    for hash_fichero, elink in pedidos:
        objetivo = _por_hash(releases, hash_fichero)
        # si la rechaza por algo que otro nombre arregla (no la sabe leer, otro
        # idioma, formatos), cogerla daria el mismo rechazo: se empuja el rescate
        arreglable = (objetivo is not None and bool(objetivo.get("rejected"))
                      and _arreglable(objetivo))
        if objetivo is not None and not arreglable:
            if objetivo.get("rejected"):
                rechazos.append(_motivos(objetivo))
                continue
            servicio.coger(objetivo)
            encargados.append(_nombre_release(objetivo))
            continue
        if not elink:
            if objetivo is not None:
                rechazos.append(_motivos(objetivo))
            continue
        try:
            decision = servicio.empujar(hash_fichero, elink, rescates=rescates)
        except ErrorArr as error:
            rechazos.append(_motivo_de_error(error))
            continue
        if decision.get("approved"):
            encargados.append(_nombre_release(decision) or _nombre_fichero(elink))
        else:
            rechazos.append(_motivos(decision))

    lineas: list[str] = []
    if len(encargados) == 1:
        lineas.append("🎯 Descargando la release del aviso: "
                      f"<code>{encargados[0]}</code>")
    elif encargados:
        lineas.append(f"🎯 {len(encargados)} de {len(pedidos)} ficheros de la "
                      "release en cola.")
    for motivo in dict.fromkeys(rechazos):
        lineas.append(f"🚫 {servicio.titulo} no acepta parte de la release: "
                      f"{motivo}")
    return lineas


def _nombre(datos: dict) -> str:
    from formato import esc

    anyo = datos.get("year")
    texto = str(datos.get("title") or "?")
    return esc(f"{texto} ({anyo})" if anyo else texto)


def _nombre_release(release: dict) -> str:
    from formato import esc

    return esc(str(release.get("title") or release.get("guid") or "")[:120])


def _temporada_en_seguimiento(serie: dict, temporada: int) -> bool:
    for estacion in serie.get("seasons") or []:
        if int(estacion.get("seasonNumber") or 0) == int(temporada):
            return bool(estacion.get("monitored"))
    return False


def _todas_en_seguimiento(serie: dict) -> bool:
    """¿La serie entera ya estaba en seguimiento? (temporadas y la ficha)."""
    estaciones = serie.get("seasons") or []
    return (bool(serie.get("monitored"))
            and all(bool(estacion.get("monitored")) for estacion in estaciones))


def ya_tengo(imdb_id: str, ficheros) -> set[str]:
    """Hashes de esos ficheros que Sonarr ya tiene en disco.

    Mira temporada y episodio, que es lo que Sonarr conoce, no el hash: si el
    episodio ya esta, su elink da igual. Sirve para no volver a encargar los
    "ultimos capitulos" que ya bajamos. Nunca impide encargar: sin ficha, sin
    red o sin datos devuelve vacio.
    """
    try:
        encontrada = SONARR.buscar(imdb_id)
        if not encontrada or not encontrada.get("tvdbId"):
            return set()
        serie = SONARR.en_biblioteca(encontrada["tvdbId"])
        if serie is None:
            return set()
        tienen: set[tuple[int, int]] = set()
        temporadas = {int(fichero.temporada) for fichero in ficheros
                      if fichero.temporada is not None}
        for temporada in temporadas:
            for episodio in SONARR.episodios(int(serie["id"]), temporada):
                if episodio.get("hasFile"):
                    tienen.add((temporada,
                                int(episodio.get("episodeNumber") or 0)))
        return {fichero.hash for fichero in ficheros
                if fichero.temporada is not None and fichero.episodios
                and all((int(fichero.temporada), int(episodio)) in tienen
                        for episodio in fichero.episodios)}
    except (ErrorArr, KeyError, TypeError, ValueError):
        return set()


# --- peliculas --------------------------------------------------------------
def anadir_pelicula(imdb_id: str, hash_fichero: str = "", elink: str = "",
                    cazar: bool | None = None, extras=None,
                    solo_alta: bool = False) -> str:
    """Da de alta la pelicula en Radarr y descarga la release avisada.

    `elink` es el elink eD2K del fichero anunciado: sirve para fabricar el
    magnet cuando mularr todavia no la anuncia. `extras` son los demas ficheros
    de la release ([(hash, elink)]), para encargarla entera de una vez: en una
    pelicula casi siempre viene vacio, pero una release puede traer dos
    ficheros. Con `solo_alta` se queda en el alta y el seguimiento, sin encargar
    ni buscar nada. Devuelve el texto (HTML) que se le enseña al usuario. Nunca
    lanza: los errores de Radarr se convierten en lineas del mensaje.
    """
    cazar = CAZAR if cazar is None else bool(cazar)
    if not RADARR.configurado:
        return "⚠️ Radarr no está configurado (faltan RADARR_URL o RADARR_API_KEY)."
    if not imdb_id:
        return "⚠️ Esta ficha no trae IMDb id: Radarr no sabría cuál es."

    try:
        encontrada = RADARR.buscar(imdb_id)
    except ErrorArr as error:
        return f"⚠️ {error}"
    if not encontrada or not encontrada.get("tmdbId"):
        return f"⚠️ TMDb no conoce {imdb_id}: Radarr no puede añadirla."

    try:
        pelicula = RADARR.en_biblioteca(encontrada["tmdbId"])
        nueva = pelicula is None
        if nueva:
            pelicula = RADARR.anadir(encontrada)
        # el nombre con el que esta dada de alta, que no tiene por que ser el de
        # TMDb (la ficha en castellano y el lookup en ingles, por ejemplo)
        nombre = _nombre(pelicula) or _nombre(encontrada)
        lineas = [("✅ <b>Añadida a Radarr</b>: " if nueva
                   else "ℹ️ <b>Ya estaba en Radarr</b>: ") + nombre]
    except ErrorArr as error:
        return f"⚠️ {error}"

    if not pelicula.get("monitored", True):
        try:                            # alta sin seguir: no la buscaría nunca
            pelicula = RADARR.monitorear(pelicula)
            lineas.append("👁️ Puesta en seguimiento.")
        except ErrorArr as error:
            lineas.append(f"⚠️ {error}")
    if solo_alta:
        lineas.append("🎬 Nada en cola todavía: irá entrando según se anuncie.")
        return "\n".join(lineas)

    ficha_id = pelicula.get("id") or encontrada.get("id")
    rescates = _rescates_de_ficha(
        (pelicula, encontrada),
        pelicula.get("year") or encontrada.get("year"), elink)
    try:
        if cazar:
            lineas_lote = _en_cola(RADARR, RADARR.releases(ficha_id),
                                   [(hash_fichero, elink)] + list(extras or []),
                                   rescates=rescates)
            if lineas_lote:
                lineas.extend(lineas_lote)
                if any(linea.startswith("🎯") for linea in lineas_lote):
                    return "\n".join(lineas)
                # no ha entrado nada: se cuenta el motivo y se sigue, que aun
                # queda la busqueda normal

        if pelicula.get("hasFile"):
            lineas.append("🎬 La película ya tiene fichero; no se vuelve a descargar.")
            return "\n".join(lineas)

        RADARR.buscar_ahora(ficha_id)
        lineas.append("🔎 No he podido encargar la release exacta: he lanzado "
                      "una búsqueda normal.")
        return "\n".join(lineas)
    except ErrorArr as error:
        lineas.append(f"⚠️ {error}")
        return "\n".join(lineas)


# --- series -----------------------------------------------------------------
def anadir_serie(imdb_id: str, hash_fichero: str = "", temporada: int | None = None,
                 elink: str = "", cazar: bool | None = None, extras=None,
                 solo_alta: bool = False, completa: bool = False) -> str:
    """Da de alta la serie (y pone en seguimiento esa temporada) en Sonarr.

    `elink` es el elink eD2K de la release del aviso, para empujarla cuando
    mularr todavia no la anuncia (lo habitual justo despues de darla de alta).
    `extras` son los demas ficheros de la release ([(hash, elink)]): el boton
    de la ficha pide la release entera, o sea los ocho capitulos de la
    temporada, y se encargan todos con esta sola llamada.
    `solo_alta` se queda en el alta y el seguimiento, sin encargar ni buscar
    nada (el boton "añadir y monitorizar"); `completa` pone en seguimiento
    todas las temporadas en vez de solo `temporada`.
    """
    cazar = CAZAR if cazar is None else bool(cazar)
    if not SONARR.configurado:
        return "⚠️ Sonarr no está configurado (faltan SONARR_URL o SONARR_API_KEY)."
    if not imdb_id:
        return "⚠️ Esta ficha no trae IMDb id: Sonarr no sabría cuál es."

    try:
        encontrada = SONARR.buscar(imdb_id)
    except ErrorArr as error:
        return f"⚠️ {error}"
    if not encontrada or not encontrada.get("tvdbId"):
        return f"⚠️ TVDB no conoce {imdb_id}: Sonarr no puede añadirla."

    nombre = _nombre(encontrada)
    if completa:
        sufijo = " · serie completa"
    elif temporada is not None:
        sufijo = f" · T{temporada}"
    else:
        sufijo = ""
    try:
        serie = SONARR.en_biblioteca(encontrada["tvdbId"])
        if serie is None:
            serie = SONARR.anadir(
                encontrada,
                None if completa or temporada is None else [temporada])
            lineas = [f"✅ <b>Añadida a Sonarr</b>: {nombre}{sufijo}"]
        else:
            lineas = [f"ℹ️ <b>Ya estaba en Sonarr</b>: {nombre}{sufijo}"]
        if completa:
            if not _todas_en_seguimiento(serie):
                serie = SONARR.monitorear(serie)
                lineas.append("👁️ Serie completa puesta en seguimiento.")
            # de nada sirve empujar si Sonarr tiene los episodios sin seguir
            sueltos = SONARR.seguir_episodios(
                serie.get("id") or encontrada.get("id"))
            if sueltos:
                lineas.append(f"👁️ {len(sueltos)} episodio(s) de la serie "
                              "puestos en seguimiento.")
        elif temporada is not None:
            if not _temporada_en_seguimiento(serie, temporada):
                serie = SONARR.monitorear(serie, temporada)
                lineas.append(f"👁️ T{temporada} puesta en seguimiento.")
            sueltos = SONARR.seguir_episodios(
                serie.get("id") or encontrada.get("id"), temporada)
            if sueltos:
                lineas.append(f"👁️ {len(sueltos)} episodio(s) de T{temporada} "
                              "puestos en seguimiento.")
    except ErrorArr as error:
        return f"⚠️ {error}"

    if solo_alta:
        lineas.append("🎬 Nada en cola todavía: irá bajando según se anuncie.")
        return "\n".join(lineas)

    ficha_id = serie.get("id") or encontrada.get("id")
    rescates = _rescates_de_ficha(
        (serie, encontrada), serie.get("year") or encontrada.get("year"), elink,
        _episodio_del_nombre(elink))
    try:
        if cazar:
            lineas_lote = _en_cola(
                SONARR, SONARR.releases(ficha_id, temporada),
                [(hash_fichero, elink)] + list(extras or []), rescates=rescates)
            if lineas_lote:
                lineas.extend(lineas_lote)
                if any(linea.startswith("🎯") for linea in lineas_lote):
                    return "\n".join(lineas)
                # no ha entrado nada: se cuenta el motivo y se sigue, que aun
                # queda la busqueda normal

        if temporada is not None:
            pendientes = [episodio for episodio
                          in SONARR.episodios(ficha_id, temporada)
                          if not episodio.get("hasFile")]
            if not pendientes:
                lineas.append("🎬 Esa temporada ya está completa; no se busca nada.")
                return "\n".join(lineas)

        SONARR.buscar_ahora(ficha_id, temporada)
        lineas.append("🔎 No he podido encargar la release exacta: he lanzado "
                      "una búsqueda normal.")
        return "\n".join(lineas)
    except ErrorArr as error:
        lineas.append(f"⚠️ {error}")
        return "\n".join(lineas)


# --- estado para /estado y comprobar.py ------------------------------------
def resumen() -> list[str]:
    """Una linea por *arr: version (la del propio programa), perfil, raiz y fichas."""
    lineas = []
    for servicio in (RADARR, SONARR):
        if not servicio.configurado:
            lineas.append(f"• {servicio.titulo}: sin configurar (los botones de "
                          f"{servicio.titulo} no salen)")
            continue
        try:
            estado = servicio._pedir("GET", "/system/status") or {}
            perfil = servicio.perfil_valido()
            raiz = "ok" if servicio.raiz_valida() else "⚠️ no existe"
            lineas.append(f"• {servicio.titulo} {estado.get('version') or '?'}: "
                          f"perfil {servicio.perfil} ({perfil or '⚠️ no existe'}) · "
                          f"{servicio.raiz} ({raiz}) · "
                          f"{len(servicio.biblioteca())} fichas")
        except ErrorArr as error:
            lineas.append(f"• {servicio.titulo}: ⚠️ {error}")
    return lineas
