#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""almacen.py - estado del bot en SQLite (una sola base, sin servidor).

Guarda tres cosas:

* los chats suscritos y sus filtros;
* el catalogo ya visto (fichas + hash eD2K de cada fichero), que es lo que
  permite distinguir "nuevo episodio" de "nueva release" y no repetir avisos; y
* el marcador de la ultima pasada, para que una pasada normal cueste una sola
  peticion a la API.

El hash eD2K es la clave natural de un fichero: es unico en todo eDonkey y es
justo el `guid` que Radarr y Sonarr reciben de mularr, asi que sirve a la vez
para deduplicar y para "cazar" la release exacta.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from dotenv import load_dotenv

load_dotenv()

RAIZ = os.path.dirname(os.path.abspath(__file__))
RUTA_BD = os.getenv("BASE_DATOS") or os.path.join(RAIZ, "datos", "hispabot.db")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS chats (
    chat_id        INTEGER PRIMARY KEY,
    nombre         TEXT    NOT NULL DEFAULT '',
    tipos          TEXT    NOT NULL DEFAULT 'movie,series,documentary',
    resolucion_min TEXT    NOT NULL DEFAULT '',
    max_gb         REAL    NOT NULL DEFAULT 0,
    audio_es       INTEGER NOT NULL DEFAULT 0,
    activo         INTEGER NOT NULL DEFAULT 1,
    alta           TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS titulos (
    title_id    INTEGER PRIMARY KEY,
    imdb_id     TEXT    NOT NULL DEFAULT '',
    tipo        TEXT    NOT NULL DEFAULT '',
    nombre      TEXT    NOT NULL DEFAULT '',
    anyo        INTEGER,
    primera     TEXT    NOT NULL,
    ultima      TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS ficheros (
    hash       TEXT    PRIMARY KEY,
    title_id   INTEGER NOT NULL,
    temporada  INTEGER,
    episodios  TEXT    NOT NULL DEFAULT '',
    resolucion TEXT    NOT NULL DEFAULT '',
    info       TEXT    NOT NULL DEFAULT '',
    ripper     TEXT    NOT NULL DEFAULT '',
    elink      TEXT    NOT NULL DEFAULT '',
    primera    TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ficheros_titulo ON ficheros(title_id);
CREATE TABLE IF NOT EXISTS estado (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS anadidos (
    clave   TEXT PRIMARY KEY,
    chat_id INTEGER,
    cuando  TEXT NOT NULL
);
"""

#: Columnas que se pueden tocar con guardar().
CAMPOS = ("nombre", "tipos", "resolucion_min", "max_gb", "audio_es", "activo")

TIPOS_POR_DEFECTO = "movie,series,documentary"


# --- utilidades -------------------------------------------------------------
def ahora() -> str:
    """Marca de tiempo en UTC, en ISO 8601 (como la API)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def conectar():
    """Conexion corta por operacion: el bot escribe poco y nunca a la vez."""
    os.makedirs(os.path.dirname(RUTA_BD), exist_ok=True)
    conexion = sqlite3.connect(RUTA_BD, timeout=15)
    conexion.row_factory = sqlite3.Row
    try:
        yield conexion
        conexion.commit()
    finally:
        conexion.close()


def _migrar(conexion) -> None:
    """Pone al dia la tabla de ficheros de una base anterior a este codigo.

    La tabla de ficheros se llamaba de otra forma (el nombre que ya no usa el
    bot) y esto la renombra a `ficheros`. Es solo compatibilidad: SQLite
    renombra tabla e indices de una vez, asi que el catalogo ya visto sigue
    intacto y no se repiten avisos. Se puede borrar cuando ninguna base
    instalada venga de antes.
    """
    tablas = {fila["name"] for fila in conexion.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "versiones" in tablas and "ficheros" not in tablas:
        conexion.execute("ALTER TABLE versiones RENAME TO ficheros")
        conexion.execute("DROP INDEX IF EXISTS idx_versiones_titulo")


def iniciar() -> None:
    """Crea la base si no existe y le pone al dia las columnas nuevas."""
    with conectar() as conexion:
        _migrar(conexion)
        conexion.executescript(ESQUEMA)
        columnas = {fila["name"] for fila in
                    conexion.execute("PRAGMA table_info(ficheros)")}
        if "elink" not in columnas:
            # bases creadas antes de guardar el elink (lo usa arr.py para
            # fabricar el magnet de mularr cuando su indice no tiene la release)
            conexion.execute("ALTER TABLE ficheros ADD COLUMN elink TEXT "
                             "NOT NULL DEFAULT ''")


# --- chats ------------------------------------------------------------------
def asegurar(chat_id: int, nombre: str = "") -> dict:
    """Da de alta el chat si es nuevo y devuelve sus ajustes."""
    with conectar() as conexion:
        conexion.execute(
            "INSERT INTO chats (chat_id, nombre, alta) VALUES (?, ?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET "
            "nombre = CASE WHEN excluded.nombre <> '' THEN excluded.nombre "
            "ELSE chats.nombre END",
            (int(chat_id), (nombre or "")[:64], ahora()))
        fila = conexion.execute("SELECT * FROM chats WHERE chat_id = ?",
                                (int(chat_id),)).fetchone()
    return dict(fila)


def ajustes(chat_id: int) -> dict | None:
    with conectar() as conexion:
        fila = conexion.execute("SELECT * FROM chats WHERE chat_id = ?",
                                (int(chat_id),)).fetchone()
    return dict(fila) if fila else None


def guardar(chat_id: int, **campos) -> dict:
    """Actualiza los ajustes indicados y devuelve la fila resultante."""
    cambios = {clave: valor for clave, valor in campos.items() if clave in CAMPOS}
    if cambios:
        columnas = ", ".join(f"{clave} = ?" for clave in cambios)
        with conectar() as conexion:
            conexion.execute(f"UPDATE chats SET {columnas} WHERE chat_id = ?",
                             (*cambios.values(), int(chat_id)))
    return ajustes(chat_id) or {}


def activos() -> list[dict]:
    """Chats a los que se avisa (activo = 1)."""
    with conectar() as conexion:
        filas = conexion.execute(
            "SELECT * FROM chats WHERE activo = 1 ORDER BY alta").fetchall()
    return [dict(fila) for fila in filas]


def chats() -> list[dict]:
    with conectar() as conexion:
        filas = conexion.execute("SELECT * FROM chats ORDER BY alta").fetchall()
    return [dict(fila) for fila in filas]


def total_chats() -> tuple[int, int]:
    """(chats, chats activos)."""
    with conectar() as conexion:
        fila = conexion.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(activo), 0) AS altos "
            "FROM chats").fetchone()
    return int(fila["total"]), int(fila["altos"])


# --- marcador de la ultima pasada ------------------------------------------
def leer_estado(clave: str, defecto: str | None = None) -> str | None:
    with conectar() as conexion:
        fila = conexion.execute("SELECT valor FROM estado WHERE clave = ?",
                                (clave,)).fetchone()
    return fila["valor"] if fila else defecto


def fijar_estado(clave: str, valor: str) -> None:
    with conectar() as conexion:
        conexion.execute(
            "INSERT INTO estado (clave, valor) VALUES (?, ?) "
            "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
            (clave, str(valor)))


def marcador() -> datetime | None:
    """`updated_at` del titulo mas nuevo ya procesado."""
    valor = leer_estado("marcador")
    if not valor:
        return None
    try:
        return datetime.fromisoformat(valor)
    except ValueError:
        return None


# --- catalogo visto ---------------------------------------------------------
def ficha(title_id: int) -> dict | None:
    with conectar() as conexion:
        fila = conexion.execute("SELECT * FROM titulos WHERE title_id = ?",
                                (int(title_id),)).fetchone()
    return dict(fila) if fila else None


def fichero(hash_fichero: str) -> dict | None:
    with conectar() as conexion:
        fila = conexion.execute("SELECT * FROM ficheros WHERE hash = ?",
                                (str(hash_fichero).lower(),)).fetchone()
    return dict(fila) if fila else None


def conocidas(title_id: int) -> set[str]:
    """Hashes eD2K ya vistos de una ficha."""
    with conectar() as conexion:
        filas = conexion.execute("SELECT hash FROM ficheros WHERE title_id = ?",
                                 (int(title_id),)).fetchall()
    return {fila["hash"] for fila in filas}


def previo(title_id: int) -> dict:
    """Lo que ya conociamos de una ficha, para clasificar la novedad.

    Devuelve {"existe", "temporadas", "episodios"}; con `existe = False` la
    ficha es nueva y todo lo que traiga sera "estreno".
    """
    with conectar() as conexion:
        fila = conexion.execute("SELECT title_id FROM titulos WHERE title_id = ?",
                                (int(title_id),)).fetchone()
        if fila is None:
            return {"existe": False, "temporadas": set(), "episodios": set()}
        filas = conexion.execute(
            "SELECT temporada, episodios FROM ficheros WHERE title_id = ?",
            (int(title_id),)).fetchall()

    temporadas: set[int] = set()
    episodios: set[tuple[int, int]] = set()
    for fila in filas:
        temporada = fila["temporada"]
        if temporada is not None:
            temporadas.add(int(temporada))
        for episodio in str(fila["episodios"] or "").split(","):
            if episodio.strip().isdigit():
                clave = int(temporada) if temporada is not None else -1
                episodios.add((clave, int(episodio)))
    return {"existe": True, "temporadas": temporadas, "episodios": episodios}


def apuntar_titulo(titulo) -> None:
    """Alta o refresco de la ficha (sin tocar sus ficheros)."""
    with conectar() as conexion:
        conexion.execute(
            "INSERT INTO titulos (title_id, imdb_id, tipo, nombre, anyo, primera, ultima) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(title_id) DO UPDATE SET "
            "imdb_id = excluded.imdb_id, tipo = excluded.tipo, "
            "nombre = excluded.nombre, anyo = excluded.anyo, "
            "ultima = excluded.ultima",
            (int(titulo.id), titulo.imdb_id, titulo.tipo, titulo.nombre,
             titulo.anyo, ahora(), ahora()))


def apuntar_ficheros(titulo_id: int, ficheros) -> int:
    """Guarda los ficheros que aun no estaban. Devuelve cuantos son nuevos."""
    nuevas = 0
    with conectar() as conexion:
        for fichero in ficheros:
            cursor = conexion.execute(
                "INSERT OR IGNORE INTO ficheros "
                "(hash, title_id, temporada, episodios, resolucion, info, ripper, "
                "elink, primera) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (fichero.hash, int(titulo_id), fichero.temporada,
                 ",".join(str(e) for e in fichero.episodios),
                 fichero.resolucion, fichero.info, fichero.ripper,
                 fichero.elink, ahora()))
            nuevas += cursor.rowcount or 0
            if not cursor.rowcount and fichero.elink:
                # fichero guardado antes de que se apuntase el elink
                conexion.execute(
                    "UPDATE ficheros SET elink = ? WHERE hash = ? AND elink = ''",
                    (fichero.elink, fichero.hash))
    return nuevas


def sin_elink() -> int:
    """Ficheros apuntados cuando aun no se guardaba el elink (para --rellenar)."""
    with conectar() as conexion:
        fila = conexion.execute(
            "SELECT COUNT(*) FROM ficheros WHERE elink = ''").fetchone()
    return int(fila[0]) if fila else 0


def contar() -> dict:
    """{"titulos", "ficheros", "chats"} para /estado."""
    with conectar() as conexion:
        fila = conexion.execute(
            "SELECT (SELECT COUNT(*) FROM titulos) AS titulos, "
            "(SELECT COUNT(*) FROM ficheros) AS ficheros, "
            "(SELECT COUNT(*) FROM chats WHERE activo = 1) AS chats").fetchone()
    return dict(fila)


# --- lo que ya se ha pedido a Radarr/Sonarr --------------------------------
def anotar_anadido(clave: str, chat_id: int | None = None) -> None:
    """Marca que esta ficha ya se pidio (clave: 'radarr:<tmdb>'...)."""
    with conectar() as conexion:
        conexion.execute(
            "INSERT INTO anadidos (clave, chat_id, cuando) VALUES (?, ?, ?) "
            "ON CONFLICT(clave) DO UPDATE SET cuando = excluded.cuando",
            (clave, chat_id, ahora()))


def anadido(clave: str) -> bool:
    with conectar() as conexion:
        fila = conexion.execute("SELECT 1 FROM anadidos WHERE clave = ?",
                                (clave,)).fetchone()
    return fila is not None


def ultimos_anadidos(limite: int = 5) -> list[dict]:
    with conectar() as conexion:
        filas = conexion.execute(
            "SELECT * FROM anadidos ORDER BY cuando DESC LIMIT ?",
            (int(limite),)).fetchall()
    return [dict(fila) for fila in filas]
