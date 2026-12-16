#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hispashare.py - cliente de la API oficial de Hispashare.

Lee https://api.hispashare.org (JSON + Bearer) y normaliza cada ficha a los
dataclasses de este modulo, que es lo unico que el resto del bot necesita
conocer. Tres detalles que conviene tener presentes:

* la API responde 403 a un cliente HTTP sin pinta de navegador (urllib pelado),
  asi que se usa curl_cffi con huella de Chrome;
* el cupo del token son 250 peticiones/hora y lo comparten mularr, el
  hispa-indexer y este bot, por eso se publica CUOTA y se corta en seco ante un
  429 en vez de insistir; y
* /titles ya trae todo lo que se pinta (portada, directores, generos, nota,
  sinopsis y las releases con sus elinks eD2K resueltos): una sola peticion por
  pasada, y la misma sirve para la vista de ficha. Ojo: **no hay /titles/{id}**
  (responde 404) y los parametros que no conoce los ignora en silencio, asi que
  una ficha suelta se pide por IMDb o por `q` (`por_id()`), y se cachea porque
  la vista de ficha se pagina. El nombre del fichero dentro del elink es la
  unica fuente del ripper, de la temporada y de los episodios. Y `q` compara
  **literalmente** (las mayusculas no importan, pero las comas y las tildes si:
  "come reza ama" no encuentra "Come, reza, ama"), por eso `buscar()` reintenta
  con la coma de las listas puesta a mano y con cada palabra clave antes de
  darse por vencida.

Y un aviso sobre `imdb_score`, que costo un buen rato: la API lo manda en
decimas (78 -> 7.8), pero en algunas fichas ese campo trae un numero que **no**
es una nota (236585, 22042, 1676784...: votos, a juzgar por la web, que en esa
misma ficha enseña 7.4). `_nota()` descarta cualquier valor fuera de 1.0-10.0
-- antes se pintaba "Serie (2204.2)" -- y, si el bot ha puesto el gancho
`NOTA_WEB` (`comentarios.nota`), la nota buena se le pide a la ficha de la web.

Y ojo con las dos palabras, que la web usa con sentido propio:

* `Fichero` es **un fichero** (un elink eD2K: un episodio, o la pelicula);
* `Release` es **una release**, que es como lo cuenta la web: los ficheros de
  un mismo bloque (misma calidad, mismos codecs, mismo ripper y misma
  temporada). "Los anillos de poder" trae 88 ficheros y solo 7 releases;
  "Sensacion de vivir", 208 ficheros y 7 releases (una por temporada).
  `releases()` hace esa agrupacion.
"""
from __future__ import annotations

import os
import re
import threading
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone

from dotenv import load_dotenv

load_dotenv()                  # .env junto al bot antes de leer variables

API_URL = (os.getenv("HISPASHARE_API_URL") or "https://api.hispashare.org")
API_URL = API_URL.rstrip("/")
TOKEN = (os.getenv("HISPASHARE_API_TOKEN") or "").strip()
TIMEOUT = float(os.getenv("HISPASHARE_TIMEOUT") or 30)
ESPERA = float(os.getenv("HISPASHARE_ESPERA") or 1.0)
#: Minutos que se recuerda una ficha completa ya pedida (0 = no cachear).
CACHE_MIN = float(os.getenv("HISPASHARE_CACHE_MIN") or 10)

#: Ultima cuota vista en las cabeceras de la API (para /estado).
CUOTA: dict[str, int] = {"limite": 0, "restante": -1}

#: Gancho para la nota que la API no sabe dar: `id -> nota` o None. Lo pone
#: `bot.py` con `comentarios.nota`, que es quien tiene abierta la sesion de la
#: web. Sin gancho (comprobar.py, consola) esa ficha se queda sin nota.
NOTA_WEB = None

TIPOS = ("movie", "series", "documentary", "music")

#: Tipos que la web puede mandar con capitulos: una docuserie llega como
#: `documentary` aunque sus ficheros digan T01, T02... (Maraton Man), y una
#: serie mal clasificada llegaria como `otro`. En estos dos manda la forma del
#: contenido; en `movie` y `music` manda la web y no se discute.
TIPOS_DE_SERIE = ("documentary", "otro")

#: Idiomas de hispashare -> como se escriben en el mensaje.
IDIOMAS = {
    "spanish": "Castellano",
    "latino": "Latino",
    "spanishlatino": "Latino",
    "english": "Inglés",
    "spanishsub": "Sub Español",
    "englishsub": "Sub Inglés",
    "spanishfor": "Forzado",
    "catala": "Catalán",
    "catalan": "Catalán",
    "gallego": "Gallego",
    "vasco": "Euskera",
    "french": "Francés",
    "german": "Alemán",
    "italian": "Italiano",
    "portuguese": "Portugués",
    "japanese": "Japonés",
    "korean": "Coreano",
    "chinese": "Chino",
    "russian": "Ruso",
    "czech": "Checo",
    "music": "Música",
}

#: Altura de la resolucion: sirve para ordenar y para filtrar por minimo.
ALTURAS = {"2160p": 2160, "1080p": 1080, "720p": 720, "576p": 576,
           "480p": 480, "360p": 360}


class ErrorHispashare(RuntimeError):
    """Fallo al leer la API (red, token, formato de respuesta...)."""


class SinCuota(ErrorHispashare):
    """La API respondio 429: se ha agotado el cupo del token."""

    def __init__(self, mensaje: str, espera: int = 0) -> None:
        super().__init__(mensaje)
        self.espera = espera


# --- dataclasses ------------------------------------------------------------
@dataclass(slots=True)
class Fichero:
    """Un fichero de la ficha: el elink eD2K de un episodio o de la pelicula.

    Es la unidad que se descarga y la que se deduplica por hash. Varios
    ficheros con la misma calidad, codecs, ripper y temporada forman una
    `Release` (el bloque que se enseña y se pide de una vez).
    """

    hash: str                       # 32 hex en minusculas: el guid de los *arr
    fichero: str
    tamano: int
    elink: str
    info: str                       # release_info, p.ej. "BDrip 1080p"
    formato: str                    # mkv, avi, rar...
    video: str
    audio: str
    idiomas: tuple[str, ...]
    fecha: datetime | None
    temporada: int | None
    episodios: tuple[int, ...]
    resolucion: str
    fuente: str
    ripper: str

    @property
    def es_musica(self) -> bool:
        """BSO, discografias y demas: no es una pelicula ni una serie."""
        return (self.formato.lower() in {"rar", "flac", "mp3", "zip"}
                or "bso" in self.info.lower()
                or "music" in self.info.lower())

    @property
    def altura(self) -> int:
        return ALTURAS.get(self.resolucion, 0)

    @property
    def codecs(self) -> str:
        return " / ".join(parte for parte in (self.video, self.audio) if parte)

    @property
    def etiqueta(self) -> str:
        """Texto corto para cabeceras y botones: 'BDrip 1080p'."""
        return self.info or self.resolucion or "release"

    @property
    def capitulos(self) -> str:
        """'T1E1', 'T1E1E2' o '' cuando el fichero no dice nada."""
        if not self.episodios:
            return ""
        if self.temporada is None:
            return ", ".join(f"E{episodio}" for episodio in self.episodios)
        return ", ".join(f"T{self.temporada}E{episodio}"
                         for episodio in self.episodios)


@dataclass(slots=True)
class Release:
    """Una release completa: los ficheros de un mismo bloque de la web.

    hispashare parte cada ficha en bloques ("WEB-DL 2160p HDR DV: mkv
    (x265-EAC3 Atmos)", con su ripper, sus idiomas y su fecha) y cada bloque
    trae sus ficheros: los capitulos de una temporada o el unico de una
    pelicula. Esa es la release que elige el usuario, y la que lleva un boton:
    misma resolucion, mismos codecs, mismo ripper y misma temporada. La
    temporada entra en la cuenta a proposito: en una serie es lo que se
    descarga de una vez, y sin ella "Sensacion de vivir" seria un solo boton
    de 208 ficheros.

    Guarda los ficheros en el orden en que los da la API y expone los mismos
    atributos que `Fichero` (temporada, episodios, fecha, altura, tamano...) a
    proposito: asi `novedades.orden_ficha()` y `formato` funcionan igual con
    una release que con un fichero.
    """

    ficheros: tuple[Fichero, ...]

    @property
    def primera(self) -> Fichero:
        """El fichero que identifica la release en los botones."""
        return self.ficheros[0]

    @property
    def total(self) -> int:
        """Cuantos ficheros la forman (lo que pide el boton de una vez)."""
        return len(self.ficheros)

    @property
    def hash(self) -> str:
        return self.primera.hash

    @property
    def info(self) -> str:
        return self.primera.info

    @property
    def formato(self) -> str:
        return self.primera.formato

    @property
    def video(self) -> str:
        return self.primera.video

    @property
    def audio(self) -> str:
        return self.primera.audio

    @property
    def ripper(self) -> str:
        return self.primera.ripper

    @property
    def resolucion(self) -> str:
        return self.primera.resolucion

    @property
    def altura(self) -> int:
        return self.primera.altura

    @property
    def etiqueta(self) -> str:
        return self.primera.etiqueta

    @property
    def codecs(self) -> str:
        return self.primera.codecs

    @property
    def es_musica(self) -> bool:
        return all(fichero.es_musica for fichero in self.ficheros)

    @property
    def temporada(self) -> int | None:
        """La temporada de la release (la primera que digan sus ficheros)."""
        for fichero in self.ficheros:
            if fichero.temporada is not None:
                return fichero.temporada
        return None

    @property
    def episodios(self) -> tuple[int, ...]:
        """Todos los episodios de la release, sin repetir y en orden."""
        numeros: list[int] = []
        for fichero in self.ficheros:
            for episodio in fichero.episodios:
                if episodio not in numeros:
                    numeros.append(episodio)
        return tuple(sorted(numeros))

    @property
    def capitulos(self) -> str:
        """'T3E1, T3E2, T3E3' (formato.episodios() lo deja en tramos)."""
        temporada = self.temporada
        prefijo = f"T{temporada}" if temporada is not None else ""
        return ", ".join(f"{prefijo}E{episodio}" for episodio in self.episodios)

    @property
    def tamano(self) -> int:
        """Lo que ocupa la release entera: la suma de sus ficheros."""
        return sum(fichero.tamano for fichero in self.ficheros)

    @property
    def fecha(self) -> datetime | None:
        """La publicacion mas reciente de la release."""
        fechas = [fichero.fecha for fichero in self.ficheros if fichero.fecha]
        return max(fechas) if fechas else None

    @property
    def idiomas(self) -> tuple[str, ...]:
        """Los idiomas del bloque, sin repetir (normalmente los mismos)."""
        vistos: list[str] = []
        for fichero in self.ficheros:
            for idioma in fichero.idiomas:
                if idioma not in vistos:
                    vistos.append(idioma)
        return tuple(vistos)


@dataclass(slots=True)
class Titulo:
    """Una ficha de /titles ya normalizada."""

    id: int
    imdb_id: str
    nota: float | None
    nombre: str
    original: str
    sinopsis: str
    directores: tuple[str, ...]
    generos: tuple[str, ...]
    anyo: int | None
    tipo: str                       # movie, series, documentary, music u "otro"
    cover: str
    actualizado: datetime | None
    ficheros: tuple[Fichero, ...]

    @property
    def enlace(self) -> str:
        return f"https://www.hispashare.org/?view=title&id={self.id}"

    @property
    def nombre_base(self) -> str:
        """'Gnomos (Temporada 1)' -> 'Gnomos'; el sufijo va en la etiqueta."""
        limpio = re.sub(
            r"\s*\((?:temporadas?[^)]*|serie completa|miniserie|miniseries?)\)\s*$",
            "", self.nombre, flags=re.IGNORECASE)
        return limpio.strip() or self.nombre

    @property
    def temporadas(self) -> list[int]:
        return temporadas_en_titulo(self.nombre)

    @property
    def es_serie(self) -> bool:
        """Si esta ficha se da de alta en Sonarr en vez de en Radarr.

        Es la unica regla que decide a que *arr va una ficha: el tipo de la web
        manda cuando es claro (`series` si, `movie` no, y `music` nunca: un
        disco no es ni pelicula ni serie), pero una docuserie viene como
        `documentary` aunque sus ficheros traigan temporada —Maraton Man es
        T01 y T02— y Radarr no la conoce: ahi manda la forma del contenido,
        que es justo lo que separa a los dos programas.
        """
        if self.tipo == "series":
            return True
        if self.tipo not in TIPOS_DE_SERIE:
            return False
        return any(fichero.temporada is not None for fichero in self.ficheros)


# --- sesion HTTP ------------------------------------------------------------
_sesion = None
_cerrojo = threading.Lock()
_ultima = 0.0


def _pedir_sesion():
    """Sesion de curl_cffi con huella de Chrome, creada una sola vez."""
    global _sesion
    with _cerrojo:
        if _sesion is None:
            from curl_cffi import requests as curl_requests

            _sesion = curl_requests.Session(impersonate="chrome")
        return _sesion


def _cortesia() -> None:
    """Deja pasar ESPERA segundos entre dos peticiones seguidas."""
    global _ultima
    if ESPERA <= 0:
        return
    hueco = time.monotonic() - _ultima
    if 0 < hueco < ESPERA:
        time.sleep(ESPERA - hueco)
    _ultima = time.monotonic()


def _anotar_cuota(cabeceras) -> None:
    limite = cabeceras.get("ratelimit-limit")
    restante = cabeceras.get("ratelimit-remaining")
    try:
        if limite is not None:
            CUOTA["limite"] = int(limite)
        if restante is not None:
            CUOTA["restante"] = int(restante)
    except (TypeError, ValueError):
        pass


def _peticion(ruta: str, **parametros) -> dict:
    """GET autenticado a la API. Devuelve el JSON o lanza ErrorHispashare."""
    if not TOKEN:
        raise ErrorHispashare("falta HISPASHARE_API_TOKEN en el fichero .env")
    _cortesia()
    try:
        respuesta = _pedir_sesion().get(
            f"{API_URL}{ruta}",
            params={k: v for k, v in parametros.items() if v not in (None, "")},
            headers={"Authorization": f"Bearer {TOKEN}",
                     "Accept": "application/json"},
            timeout=TIMEOUT)
    except Exception as error:                      # noqa: BLE001
        raise ErrorHispashare(f"no se pudo contactar con la API: {error}") from error

    _anotar_cuota(respuesta.headers)
    if respuesta.status_code == 429:
        espera = 0
        try:
            espera = int(respuesta.headers.get("retry-after") or 0)
        except (TypeError, ValueError):
            pass
        raise SinCuota("la API ha agotado el cupo del token"
                       + (f" (reintentar en {espera}s)" if espera else ""), espera)
    if respuesta.status_code in (401, 403):
        raise ErrorHispashare("el token de la API no vale (¿regenerado en la web?)")
    if respuesta.status_code >= 400:
        raise ErrorHispashare(f"la API respondio HTTP {respuesta.status_code}")
    try:
        return respuesta.json()
    except ValueError as error:
        raise ErrorHispashare("la API no devolvio JSON") from error


# --- normalizacion ----------------------------------------------------------
def _fecha(valor: str | None) -> datetime | None:
    """'2026-11-24T20:53:29.000Z' -> datetime con zona UTC."""
    if not valor:
        return None
    try:
        return datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None


def resolucion(info: str) -> str:
    """'Micro4K 2160p HDR' -> '2160p'; 'HDrip' -> ''."""
    texto = (info or "").lower()
    encontrado = re.search(r"(?<!\d)(\d{3,4})[pi](?![a-z0-9])", texto)
    if encontrado:
        valor = f"{encontrado.group(1)}p"
        if valor in ALTURAS:
            return valor
    if "4k" in texto:
        return "2160p"
    return ""


def ripper(fichero: str) -> str:
    """'...x265-EAC3.by.piter332.(hispashare.org).mkv' -> 'piter332'.

    Algunos ficheros repiten la palabra ("...by.by.hispashare.org") o meten ahi
    el dominio: eso no es un ripper y, como ahora el nombre se enseña en los
    botones, se descarta en vez de pintar "by by".
    """
    encontrado = re.search(r"\.by\.([^.()\[\]]+)", fichero or "", re.IGNORECASE)
    if not encontrado:
        return ""
    nombre = encontrado.group(1).strip(" ._-")
    return "" if nombre.lower() in {"by", "hispashare", "org", "www"} else nombre


def temporadas_en_titulo(nombre: str) -> list[int]:
    """'Gnomos (Temporada 1)' -> [1]; '(Temporadas 1 a 17)' -> [1..17]."""
    encontrado = re.search(r"\(temporadas?\s+([^)]*)\)", nombre or "",
                           re.IGNORECASE)
    if not encontrado:
        return []
    texto = encontrado.group(1)
    rango = re.match(r"^\s*(\d{1,2})\s*(?:-|–|a)\s*(\d{1,2})\s*$", texto,
                     re.IGNORECASE)
    if rango:
        primero, ultimo = int(rango.group(1)), int(rango.group(2))
        if 0 <= ultimo - primero <= 40:
            return list(range(primero, ultimo + 1))
        return []
    return [int(numero) for numero in re.findall(r"\d{1,2}", texto)]


def _temporada_de_fichero(fichero: str) -> tuple[int | None, tuple[int, ...]]:
    """Saca temporada y episodios del nombre del fichero eD2K."""
    patrones = (
        (r"(?<![a-z0-9])(\d{1,2})x(\d{1,3})(?![0-9])", 1, 2),           # 1x01
        (r"(?<![a-z0-9])s(\d{1,2})[ ._-]?e(\d{1,3})(?![0-9])", 1, 2),   # S01E02
        (r"(?<![a-z0-9])(\d{1,2})ª?\s*temporada[ ._-]?(\d{1,3})", 1, 2),
    )
    for patron, grupo_temporada, grupo_episodio in patrones:
        encontrado = re.search(patron, fichero or "", re.IGNORECASE)
        if encontrado:
            return (int(encontrado.group(grupo_temporada)),
                    (int(encontrado.group(grupo_episodio)),))
    capitulo = re.search(r"\b(?:cap|capitulo|capítulo)[ .]?(\d{1,3})\b",
                         fichero or "", re.IGNORECASE)
    if capitulo:
        return None, (int(capitulo.group(1)),)
    return None, ()


def _idiomas(valores) -> tuple[str, ...]:
    """Normaliza la lista de idiomas de la ficha.

    hispashare pega el sufijo sin guion ('Spanishsub', 'Catalasub',
    'gallegosub'), asi que se resuelve por tabla y, si el idioma no esta, por
    el sufijo: 'Xsub' -> 'Sub X'. Asi un subtitulo no acaba contado como audio.
    """
    limpios: list[str] = []
    for valor in valores or []:
        texto = str(valor).strip()
        if not texto:
            continue
        clave = texto.lower()
        nombre = IDIOMAS.get(clave)
        if nombre is None and clave.endswith("sub") and len(clave) > 3:
            base = IDIOMAS.get(clave[:-3]) or texto[:-3].capitalize()
            nombre = f"Sub {base}"
        nombre = nombre or texto
        if nombre.lower() not in {v.lower() for v in limpios}:
            limpios.append(nombre)
    return tuple(limpios)


def _fichero(elink: str, release: dict, titulo: str) -> Fichero | None:
    """Convierte un elink eD2K + su release en un Fichero.

    Formato: ed2k://|file|nombre|tamaño|hash|/   (a veces con |h=AICH| delante
    del cierre), asi que el nombre va en el indice 2 y el hash en el 4.
    """
    partes = (elink or "").split("|")
    if len(partes) < 5 or partes[1].lower() != "file" or not partes[0].lower().startswith("ed2k:"):
        return None
    fichero = partes[2]
    try:
        tamano = int(partes[3] or 0)
    except ValueError:
        tamano = 0
    hash_fichero = (partes[4] or "").strip().lower()
    if len(hash_fichero) != 32:
        return None

    info = str(release.get("release_info") or "").strip()
    temporada, episodios = _temporada_de_fichero(fichero)
    if temporada is None and episodios:
        # '(Cap.01)' sin temporada: se toma la que anuncia el titulo
        anunciadas = temporadas_en_titulo(titulo)
        temporada = anunciadas[0] if len(anunciadas) == 1 else None
    return Fichero(
        hash=hash_fichero,
        fichero=fichero,
        tamano=tamano,
        elink=elink,
        info=info,
        formato=str(release.get("format") or "").strip(),
        video=str(release.get("codec_video") or "").strip(),
        audio=str(release.get("codec_audio") or "").strip(),
        idiomas=_idiomas(release.get("language")),
        fecha=_fecha(release.get("date")),
        temporada=temporada,
        episodios=episodios,
        resolucion=resolucion(info),
        fuente=(info.split()[0] if info else ""),
        ripper=ripper(fichero),
    )


def _momento(fichero) -> float:
    """Cuando se publico el fichero (0 si la API no lo dice), para comparar."""
    if fichero.fecha is None:
        return 0.0
    momento = fichero.fecha
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.timestamp()


def _sin_repetir(ficheros) -> list[Fichero]:
    """Un fichero por capitulo: si hay original y REPACK, queda el ultimo.

    hispashare publica los arreglos como otro fichero del mismo bloque
    ("3x01 ... REPACK"), asi que una release no puede llevarse los dos: se
    queda el de fecha mas reciente, que es el bueno. En una pelicula no hay
    capitulos con los que comparar y se respetan todos los ficheros.
    """
    salida: list[Fichero] = []
    posiciones: dict[tuple, int] = {}
    for fichero in ficheros or []:
        clave = ((fichero.temporada, fichero.episodios) if fichero.episodios
                 else (None, (fichero.hash,)))
        if clave not in posiciones:
            posiciones[clave] = len(salida)
            salida.append(fichero)
            continue
        indice = posiciones[clave]
        if _momento(fichero) > _momento(salida[indice]):
            salida[indice] = fichero
    return salida


def releases(ficheros) -> list[Release]:
    """Agrupa los ficheros de una ficha en releases de verdad.

    La clave es lo que el usuario ve como una release y lo que la web pinta
    como un bloque: misma calidad (`WEB-DL 2160p HDR DV`), mismo formato,
    mismos codecs, mismo ripper y misma temporada. Se conserva el orden en que
    llegan los grupos, y dentro de cada uno se queda un fichero por capitulo
    (`_sin_repetir`).

    Hoy cada `release` de la API es ya uno de esos bloques, pero no se usa
    `release` como clave a proposito: la API no manda su id, un bloque puede
    traer dos temporadas juntas (los anillos de poder las trae) y el ripper
    solo se puede leer del nombre del fichero. Con esta clave, dos releases
    del mismo ripper y la misma calidad que la web parte por temporadas
    quedan como dos releases, que es lo que se descarga.
    """
    grupos: dict[tuple, list[Fichero]] = {}
    orden: list[tuple] = []
    for fichero in ficheros or []:
        clave = (fichero.info.lower(), fichero.formato.lower(),
                 fichero.video.lower(), fichero.audio.lower(),
                 fichero.ripper.lower(), fichero.temporada)
        if clave not in grupos:
            grupos[clave] = []
            orden.append(clave)
        grupos[clave].append(fichero)

    salida: list[Release] = []
    for clave in orden:
        ficheros = _sin_repetir(grupos[clave])
        if ficheros:
            salida.append(Release(tuple(ficheros)))
    return salida


def _tipo(valor) -> str:
    texto = str(valor or "").strip().lower()
    return texto if texto in TIPOS else "otro"


#: La nota de IMDb va en decimas (78 = 7.8): fuera de esta horquilla el campo
#: no trae una nota, trae otra cosa (236585, 22042...).
NOTA_MINIMA, NOTA_MAXIMA = 10, 100


def _nota(valor) -> tuple[float | None, bool]:
    """`imdb_score` de la API -> (nota de 0 a 10, si el dato venia roto).

    Un 0 o un vacio es "esta ficha no tiene nota" (la web tampoco la enseña),
    pero un numero fuera de 1.0-10.0 es un dato roto -- la API manda ahi los
    votos de algunas fichas -- y se devuelve como nota None **marcado**, para
    que `_titulo()` le pida la buena a la web por el gancho `NOTA_WEB`. Antes
    de esto, "La jaula" salia como "Serie (2204.2)" y "Mono malo" como
    "Serie (23658.5)".
    """
    if valor in (None, ""):
        return None, False
    try:
        crudo = float(valor)
    except (TypeError, ValueError):
        return None, True
    if crudo <= 0:
        return None, False
    if not NOTA_MINIMA <= crudo <= NOTA_MAXIMA:
        return None, True
    return round(crudo / 10, 1), False


def _titulo(bruto: dict) -> Titulo:
    """Convierte un objeto de /titles en un Titulo."""
    nombre = str(bruto.get("title") or "").strip()

    ficheros: list[Fichero] = []
    vistos: set[str] = set()
    for release in bruto.get("releases") or []:
        for elink in release.get("elinks") or []:
            fichero = _fichero(elink, release, nombre)
            if fichero is not None and fichero.hash not in vistos:
                vistos.add(fichero.hash)
                ficheros.append(fichero)

    directores = bruto.get("directors")
    if isinstance(directores, str):
        directores = [directores]
    generos = [g.get("name") if isinstance(g, dict) else g
               for g in (bruto.get("genres") or [])]

    nota, rota = _nota(bruto.get("imdb_score"))
    ident = int(bruto.get("id") or 0)
    if rota and ident and NOTA_WEB is not None:
        nota = NOTA_WEB(ident)          # la API la trae rota: manda la web

    try:
        anyo = int(bruto["production_year"]) if bruto.get("production_year") else None
    except (TypeError, ValueError):
        anyo = None

    return Titulo(
        id=int(bruto.get("id") or 0),
        imdb_id=str(bruto.get("imdb_id") or "").strip(),
        nota=nota,
        nombre=nombre,
        original=str(bruto.get("original_title") or "").strip(),
        sinopsis=str(bruto.get("synopsis") or "").strip(),
        directores=tuple(str(d).strip() for d in (directores or []) if str(d).strip()),
        generos=tuple(str(g).strip() for g in generos if g),
        anyo=anyo,
        tipo=_tipo(bruto.get("type")),
        cover=str(bruto.get("cover") or "").strip(),
        actualizado=_fecha(bruto.get("updated_at")),
        ficheros=tuple(ficheros),
    )


# --- API publica del modulo -------------------------------------------------
def _titulos(datos: dict) -> list[Titulo]:
    """Los objetos de un JSON de /titles ya normalizados."""
    return [_titulo(bruto) for bruto in datos.get("data") or []]


def recientes(paginas: int = 1, corte: datetime | None = None) -> list[Titulo]:
    """Ultimas fichas tocadas, de la mas nueva a la mas vieja.

    `corte` permite parar en cuanto se llega al marcador de la pasada anterior:
    asi una pasada normal cuesta una sola peticion.
    """
    titulos: list[Titulo] = []
    cursor = None
    for _ in range(max(1, int(paginas))):
        datos = _peticion("/titles", sort_by="updated_at", sort_order="desc",
                          cursor=cursor)
        for bruto in datos.get("data") or []:
            titulo = _titulo(bruto)
            if corte is not None and titulo.actualizado and titulo.actualizado <= corte:
                return titulos
            titulos.append(titulo)
        cursor = datos.get("next_cursor")
        if not datos.get("has_more") or not cursor:
            break
    return titulos


#: Palabras que no distinguen un titulo: no cuentan en la comparacion ni valen
#: como palabra clave de la busqueda.
VACIAS = frozenset(
    "el la lo los las un una uno unos unas de del al a ante con contra en "
    "entre para por segun sin sobre y o e u que se su sus mi tu te le les "
    "es son al the an of and to in".split())


def _plano(texto: str) -> str:
    """Minusculas, sin acentos y con la puntuacion hecha espacio."""
    descompuesto = unicodedata.normalize("NFKD", texto or "")
    sin_tildes = "".join(c for c in descompuesto if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^0-9a-z]+", " ", sin_tildes.lower()).split())


def _puntuacion(consulta: str) -> str:
    """'come,reza :ladra' -> 'come, reza: ladra', o '' si no habia nada que arreglar.

    Los titulos de la web llevan la coma pegada a la palabra y un espacio
    detras ("Come, reza, ladra"), y `q` compara literalmente: escrito sin ese
    espacio no encuentra nada.
    """
    arreglada = " ".join(re.sub(r"\s*([,;:!?])\s*", r"\1 ", consulta).split())
    return arreglada if arreglada != consulta else ""


def _con_comas(consulta: str) -> str:
    """'come reza ama' -> 'come, reza, ama', o '' si no tiene pinta de lista.

    La web guarda los titulos con lista con la coma pegada a la palabra ("Come,
    reza, ama") y `q` compara literalmente, asi que ahi hay que meter la coma a
    mano. No se intenta con frases que llevan articulos o preposiciones
    ("el padrino parte ii"), que nunca van asi.
    """
    if re.search(r"[,;:!?]", consulta):
        return ""
    palabras = consulta.split()
    if len(palabras) < 2 or any(_plano(p) in VACIAS for p in palabras):
        return ""
    return ", ".join(palabras)


def _palabras_clave(consulta: str) -> list[str]:
    """Las palabras que mas distinguen, de la mas larga a la mas corta.

    Se prueban en ese orden porque la mas larga es la que menos fichas comparte
    (`ladra` antes que `come`, que aparece hasta en las sinopsis).
    """
    palabras = [p for p in re.split(r"[^0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", consulta) if p]
    utiles = [p for p in palabras if len(p) > 2 and _plano(p) not in VACIAS]
    return sorted(dict.fromkeys(utiles), key=len, reverse=True)


def _encaja(titulo: Titulo, consulta: str) -> bool:
    """Si estan todas las palabras de la consulta en el titulo (o el original)."""
    buscadas = [p for p in _plano(consulta).split() if p not in VACIAS]
    if not buscadas:
        return False
    heno = set(_plano(f"{titulo.nombre} {titulo.original}").split())
    return all(palabra in heno for palabra in buscadas)


def buscar(texto: str, maximo: int = 4) -> list[Titulo]:
    """/buscar: el mismo endpoint, con el parametro `q`.

    `q` compara literalmente (las mayusculas no, pero las comas y las tildes
    si): "come reza ama" no encuentra "Come, reza, ama". Asi que si la consulta
    tal cual no devuelve nada se prueba, por este orden, con la puntuacion
    arreglada, con la coma de las listas puesta a mano y, por ultimo, con cada
    palabra clave, quedandose solo con las fichas que tienen todas las palabras
    (el titulo o el original, sin acentos ni mayusculas). Nada de devolver
    fichas que no encajan: eso llenaba la pantalla de titulos que no eran.

    Cuesta como mucho `maximo` peticiones del cupo, y solo las que hacen falta:
    con la primera acertando, una.
    """
    consulta = " ".join((texto or "").split())
    if not consulta:
        return []

    gastadas = 0
    #: Terminos ya pedidos (`q` no distingue mayusculas, pero si comas): asi no
    #: se repite la misma peticion con otro envoltorio.
    vistas = {consulta.lower()}

    def pedir(termino: str) -> list[Titulo]:
        nonlocal gastadas
        gastadas += 1
        vistas.add(termino.lower())
        datos = _peticion("/titles", q=termino, sort_by="updated_at",
                          sort_order="desc")
        return _titulos(datos)

    titulos = pedir(consulta)
    if titulos:
        return titulos

    for variante in (_puntuacion(consulta), _con_comas(consulta)):
        if not variante or variante.lower() in vistas:
            continue
        if gastadas >= maximo:
            return []
        titulos = pedir(variante)
        if titulos:
            return titulos

    for clave in _palabras_clave(consulta):
        if clave.lower() in vistas:
            continue
        if gastadas >= maximo:
            break
        encajan = [titulo for titulo in pedir(clave) if _encaja(titulo, consulta)]
        if encajan:
            return encajan
    return []


def por_imdb(imdb_id: str) -> Titulo | None:
    """Ficha de un IMDb id (`tt1234567`). Devuelve la primera o None."""
    if not re.fullmatch(r"tt\d+", (imdb_id or "").strip()):
        return None
    datos = _peticion(f"/titles/imdb/{imdb_id.strip()}")
    return next(iter(_titulos(datos)), None)


# --- ficha suelta, cacheada -------------------------------------------------
#: Fichas completas ya pedidas: id -> (momento del pedido, Titulo).
_FICHAS: dict[int, tuple[float, "Titulo"]] = {}
_MAX_FICHAS = 60
_cerrojo_fichas = threading.Lock()


def _cache_leer(titulo_id: int) -> Titulo | None:
    """La ficha cacheada, si sigue fresca."""
    with _cerrojo_fichas:
        guardado = _FICHAS.get(titulo_id)
        if guardado is None:
            return None
        momento, titulo = guardado
        if CACHE_MIN > 0 and time.monotonic() - momento > CACHE_MIN * 60:
            _FICHAS.pop(titulo_id, None)
            return None
        return titulo


def _cache_guardar(titulo: Titulo) -> None:
    """Recuerda una ficha (y tira la mas vieja si ya hay demasiadas)."""
    if CACHE_MIN <= 0:
        return
    with _cerrojo_fichas:
        _FICHAS.pop(titulo.id, None)        # reinsertar refresca su antiguedad
        _FICHAS[titulo.id] = (time.monotonic(), titulo)
        while len(_FICHAS) > _MAX_FICHAS:
            _FICHAS.pop(next(iter(_FICHAS)), None)


def por_id(titulo_id: int, nombre: str = "", imdb_id: str = "") -> Titulo | None:
    """La ficha completa de un id, con sus releases tal y como estan ahora.

    Hace falta porque `/titles/{id}` no existe (404) y los parametros que la API
    no conoce los ignora devolviendo la ultima pagina. Se llega por el camino
    corto: el endpoint de IMDb si hay id y, si no, `q` por nombre (y, de
    propina, por el nombre sin el "(Temporada N)"). El resultado se cachea
    `CACHE_MIN` minutos: la vista de ficha se pagina y no conviene gastar cupo
    a cada clic.
    """
    if not titulo_id:
        return None
    titulo_id = int(titulo_id)
    cacheado = _cache_leer(titulo_id)
    if cacheado is not None:
        return cacheado

    titulo: Titulo | None = None
    if re.fullmatch(r"tt\d+", (imdb_id or "").strip()):
        datos = _peticion(f"/titles/imdb/{imdb_id.strip()}")
        titulo = next((t for t in _titulos(datos) if t.id == titulo_id), None)

    consultas: list[str] = []
    for texto in (nombre, re.sub(r"\s*\([^)]*\)\s*$", "", nombre or "")):
        limpio = (texto or "").strip()
        if limpio and limpio not in consultas:
            consultas.append(limpio)
    for consulta in consultas:
        if titulo is not None:
            break
        cursor = None
        for _ in range(3):              # `q` suele devolver todas de una tirada
            datos = _peticion("/titles", q=consulta, cursor=cursor)
            titulo = next((t for t in _titulos(datos) if t.id == titulo_id), None)
            cursor = datos.get("next_cursor")
            if titulo is not None or not datos.get("has_more") or not cursor:
                break

    if titulo is not None:
        _cache_guardar(titulo)
    return titulo


def portada(url: str) -> bytes | None:
    """Descarga la portada (Telegram no siempre puede bajarla por su cuenta)."""
    if not url:
        return None
    try:
        respuesta = _pedir_sesion().get(url, timeout=TIMEOUT)
    except Exception:                               # noqa: BLE001
        return None
    if respuesta.status_code != 200 or not respuesta.content:
        return None
    return respuesta.content


def cupo() -> str:
    """Texto corto con la ultima cuota vista: '242/250'."""
    if CUOTA["restante"] < 0:
        return "sin datos"
    return f"{CUOTA['restante']}/{CUOTA['limite'] or '?'}"
