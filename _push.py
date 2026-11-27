"""Ensayo del push: releases que ya estan en la biblioteca (no descargan nada).

Comprueba tres cosas sin riesgo:
  1. que /release/push acepta nuestro cuerpo y el *arr reconoce la ficha,
  2. que el titulo que se manda es el del fichero (y cual seria el de plan B,
     arr.titulo_release, si el *arr no reconociera la release),
  3. como quedan traducidos sus rechazos en el mensaje del boton.
"""
import json
import sqlite3

import almacen
import arr

almacen.iniciar()
con = sqlite3.connect(almacen.RUTA_BD)
con.row_factory = sqlite3.Row


def decision_corta(decision: dict) -> str:
    return json.dumps({clave: decision.get(clave) for clave in
                       ("title", "approved", "rejected", "temporarilyRejected",
                        "downloadAllowed", "rejections")},
                      indent=2, ensure_ascii=False)[:900]


def titulos(elink: str) -> None:
    print("titulo  :", arr._nombre_fichero(elink))
    print("plan B  :", arr.titulo_release(elink))


# --- pelicula -----------------------------------------------------------------
fila = con.execute(
    "SELECT f.hash, f.elink, t.nombre FROM ficheros f "
    "JOIN titulos t ON t.title_id = f.title_id "
    "WHERE t.nombre = 'Sentido y sensibilidad' AND f.elink <> '' "
    "ORDER BY f.resolucion DESC LIMIT 1").fetchone()
print("PELICULA:", fila["nombre"], fila["hash"])
titulos(fila["elink"])
print(decision_corta(arr.RADARR.empujar(fila["hash"], fila["elink"])))
print("mensaje :", " ".join(arr._en_cola(arr.RADARR, [],
                                             [(fila["hash"], fila["elink"])])))
print()

# --- serie --------------------------------------------------------------------
biblioteca = {int(serie.get("tvdbId") or 0): serie for serie in arr.SONARR.biblioteca()}
candidatas = []
for fila in con.execute(
        "SELECT DISTINCT t.imdb_id, t.nombre, f.hash, f.elink, f.temporada "
        "FROM titulos t JOIN ficheros f ON f.title_id = t.title_id "
        "WHERE t.tipo = 'series' AND t.imdb_id <> '' AND f.elink <> '' "
        "ORDER BY t.ultima DESC"):
    ficha = arr.SONARR.buscar(fila["imdb_id"]) or {}
    serie = biblioteca.get(int(ficha.get("tvdbId") or 0))
    if serie and fila["temporada"] is not None:
        candidatas.append((fila, serie))
print(f"{len(biblioteca)} serie(s) en Sonarr, {len(candidatas)} del catalogo")

if candidatas:
    fila, serie = candidatas[0]
    print("SERIE   :", fila["nombre"], f"T{fila['temporada']}", "id", serie.get("id"))
    titulos(fila["elink"])
    print("sueltos :", arr.SONARR.seguir_episodios(serie.get("id"),
                                                   fila["temporada"]))
    print(decision_corta(arr.SONARR.empujar(fila["hash"], fila["elink"])))
    print("mensaje :", " ".join(arr._en_cola(
        arr.SONARR, [], [(fila["hash"], fila["elink"])])))
