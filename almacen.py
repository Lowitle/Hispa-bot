#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""almacen.py - estado del bot en SQLite (una sola base, sin servidor).

Guarda cuatro cosas:

* los chats suscritos y sus filtros;
* el catalogo ya visto (fichas + hash eD2K de cada fichero), que es lo que
  permite distinguir "nuevo episodio" de "nueva release" y no repetir avisos;
* el marcador de la ultima pasada, para que una pasada normal cueste una sola
  peticion a la API; y
* las fichas cuyos comentarios se siguen a mano (`seguidas`) y los
  comentarios ya leidos de cada una (`comentarios`), que es lo que evita
  repetir el aviso cuando alguien comenta dos veces en la misma ficha.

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
CREATE TABLE IF NOT EXISTS seguidas (
    title_id   INTEGER PRIMARY KEY,
    nombre     TEXT    NOT NULL DEFAULT '',
    alta       TEXT    NOT NULL,
    chequeo    TEXT    NOT NULL DEFAULT '',
    comentario INTEGER NOT NULL DEFAULT -1
);
CREATE TABLE IF NOT EXISTS comentarios (
    comment_id INTEGER PRIMARY KEY,
    title_id   INTEGER NOT NULL,
    autor      TEXT    NOT NULL DEFAULT '',
    fecha      TEXT    NOT NULL DEFAULT '',
    votos      INTEGER NOT NULL DEFAULT 0,
    texto      TEXT    NOT NULL DEFAULT '',
    visto      TEXT    NOT NULL,
    avisado    INTEGER NOT NULL DEFAULT 0,
    responde_a TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_comentarios_titulo ON comentarios(title_id);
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
        columnas = {fila["name"] for fila in
                    conexion.execute("PRAGMA table_info(comentarios)")}
        if "responde_a" not in columnas:
            # bases de antes de las respuestas de la web: el aviso dice a quien
            # contesta una respuesta (las guardadas hasta ahora se quedan sin)
            conexion.execute("ALTER TABLE comentarios ADD COLUMN responde_a "
                             "TEXT NOT NULL DEFAULT ''")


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
    """{"titulos", "ficheros", "chats", "seguidas", "comentarios"} para /estado."""
    with conectar() as conexion:
        fila = conexion.execute(
            "SELECT (SELECT COUNT(*) FROM titulos) AS titulos, "
            "(SELECT COUNT(*) FROM ficheros) AS ficheros, "
            "(SELECT COUNT(*) FROM chats WHERE activo = 1) AS chats, "
            "(SELECT COUNT(*) FROM seguidas) AS seguidas, "
            "(SELECT COUNT(*) FROM comentarios) AS comentarios").fetchone()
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


# --- comentarios: fichas seguidas y lo ya leido ------------------------------
# El seguimiento es a mano (el boton "👀 Seguir comentarios" de una ficha): no
# hay feed global en la web y barrer decenas de miles de fichas cada 15 minutos
# no es una opcion. `seguidas.comentario` es el id del ultimo comentario ya
# guardado: -1 = sin linea base (la primera vuelta apunta lo que ya habia, en
# silencio), 0 = linea base fijada con la ficha sin comentarios todavia. Con
# cuenta en la web entran tambien las respuestas, que no traen id propio y
# llevan uno fabricado (`padre * 1000 + n`), asi que ese numero puede pegar un
# salto: solo sirve para saber que la ficha ya se miro.
def seguir(title_id: int, nombre: str = "") -> bool:
    """Pone una ficha en seguimiento. Devuelve True si no estaba ya."""
    with conectar() as conexion:
        cursor = conexion.execute(
            "INSERT OR IGNORE INTO seguidas (title_id, nombre, alta) "
            "VALUES (?, ?, ?)",
            (int(title_id), (nombre or "")[:120], ahora()))
        nuevo = bool(cursor.rowcount)
        if nombre:
            conexion.execute(
                "UPDATE seguidas SET nombre = ? WHERE title_id = ? AND nombre = ''",
                (nombre[:120], int(title_id)))
    return nuevo


def dejar_de_seguir(title_id: int) -> bool:
    """Quita una ficha del seguimiento. Devuelve True si estaba.

    Los comentarios ya guardados se quedan (si se vuelve a seguir, la linea
    base sigue donde estaba y no se re-avisa lo viejo), pero los que aun no se
    habian avisado se descartan: no tiene sentido avisar de una ficha que se
    acaba de dejar.
    """
    with conectar() as conexion:
        cursor = conexion.execute("DELETE FROM seguidas WHERE title_id = ?",
                                  (int(title_id),))
        estaba = bool(cursor.rowcount)
        conexion.execute(
            "UPDATE comentarios SET avisado = 2 WHERE title_id = ? AND avisado = 0",
            (int(title_id),))
    return estaba


def sigue(title_id: int) -> bool:
    with conectar() as conexion:
        fila = conexion.execute("SELECT 1 FROM seguidas WHERE title_id = ?",
                                (int(title_id),)).fetchone()
    return fila is not None


def seguidas() -> list[dict]:
    """Fichas seguidas, de la que hace mas tiempo que no se mira a la ultima.

    Es el orden de la rotacion: cada pasada mira las primeras `N`, y como
    `chequeo` se actualiza al mirarlas, la siguiente tanda empieza por otras.
    Trae el año de la ficha, cuantos comentarios hay guardados y la fecha del
    ultimo, que es lo que enseña /comentarios.
    """
    with conectar() as conexion:
        filas = conexion.execute(
            "SELECT s.*, t.anyo AS anyo, t.nombre AS titulo, "
            "(SELECT COUNT(*) FROM comentarios c WHERE c.title_id = s.title_id) "
            "AS total, "
            "(SELECT MAX(c.fecha) FROM comentarios c WHERE c.title_id = s.title_id) "
            "AS ultimo "
            "FROM seguidas s LEFT JOIN titulos t ON t.title_id = s.title_id "
            "ORDER BY s.chequeo, s.alta").fetchall()
    return [dict(fila) for fila in filas]


def total_seguidas() -> int:
    with conectar() as conexion:
        fila = conexion.execute("SELECT COUNT(*) FROM seguidas").fetchone()
    return int(fila[0]) if fila else 0


def marcar_chequeo(title_id: int, base: bool = True) -> None:
    """Apunta que la ficha se acaba de mirar (y fija la linea base si no hay).

    Con `base=False` solo se apunta la vuelta: es lo que hace una ficha que
    falló, que así pasa al final de la rotación sin que su linea base (lo ya
    leido) se toque.
    """
    sentencia = ("UPDATE seguidas SET chequeo = ?, "
                 "comentario = MAX(comentario, 0) WHERE title_id = ?"
                 if base else
                 "UPDATE seguidas SET chequeo = ? WHERE title_id = ?")
    with conectar() as conexion:
        conexion.execute(sentencia, (ahora(), int(title_id)))


def apuntar_comentarios(comentarios, avisados: bool = False) -> list:
    """Guarda los comentarios que aun no estaban. Devuelve los nuevos.

    La clave es `comment_id` (global en la web), asi que un comentario editado
    conserva su id y no se vuelve a avisar. Con `avisados` se guardan ya
    marcados como vistos: es lo que hace la primera pasada de una ficha recien
    seguida, que apunta el historico sin escupirlo a Telegram.
    """
    nuevos: list = []
    if not comentarios:
        return nuevos
    with conectar() as conexion:
        for comentario in comentarios:
            cursor = conexion.execute(
                "INSERT OR IGNORE INTO comentarios (comment_id, title_id, autor, "
                "fecha, votos, texto, visto, avisado, responde_a) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (int(comentario.id), int(comentario.title_id),
                 (comentario.autor or "")[:80],
                 comentario.fecha.isoformat() if comentario.fecha else "",
                 int(comentario.votos), comentario.texto, ahora(),
                 1 if avisados else 0,
                 (comentario.responde_a or "")[:80]))
            if cursor.rowcount:
                nuevos.append(comentario)
        mayor = max(int(comentario.id) for comentario in comentarios)
        conexion.execute(
            "UPDATE seguidas SET comentario = MAX(comentario, ?), chequeo = ? "
            "WHERE title_id = ?",
            (mayor, ahora(), int(comentarios[0].title_id)))
    nuevos.sort(key=lambda comentario: int(comentario.id))
    return nuevos


def comentarios_pendientes(limite: int = 40) -> list[dict]:
    """Comentarios guardados que aun no se han avisado, del mas viejo al nuevo.

    Con el nombre de la ficha al lado (`ficha`), que es lo que se enseña en el
    aviso. Si el aviso no llego a ningun chat, se quedan pendientes y la
    siguiente pasada los reintenta.
    """
    with conectar() as conexion:
        filas = conexion.execute(
            "SELECT c.*, COALESCE(NULLIF(s.nombre, ''), t.nombre, '') AS ficha, "
            "t.anyo AS anyo "
            "FROM comentarios c "
            "LEFT JOIN seguidas s ON s.title_id = c.title_id "
            "LEFT JOIN titulos t ON t.title_id = c.title_id "
            "WHERE c.avisado = 0 ORDER BY c.comment_id LIMIT ?",
            (int(limite),)).fetchall()
    return [dict(fila) for fila in filas]


def marcar_avisados(ids) -> None:
    """Marca comentarios como avisados (1)."""
    ids = [int(ident) for ident in ids or ()]
    if not ids:
        return
    with conectar() as conexion:
        conexion.executemany(
            "UPDATE comentarios SET avisado = 1 WHERE comment_id = ?",
            [(ident,) for ident in ids])
