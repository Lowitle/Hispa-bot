"""Solo lectura: estado de las releases en Sonarr para series del catalogo."""
import json
import sqlite3

import almacen
import arr

con = sqlite3.connect(almacen.RUTA_BD)
con.row_factory = sqlite3.Row
filas = con.execute(
    "SELECT t.title_id, t.imdb_id, t.nombre, f.hash, f.temporada, f.episodios "
    "FROM titulos t JOIN ficheros f ON f.title_id = t.title_id "
    "WHERE t.tipo = 'series' AND t.imdb_id <> '' "
    "GROUP BY t.title_id, f.temporada ORDER BY t.ultima DESC").fetchall()
print(f"{len(filas)} (serie, temporada) en el catalogo; "
      f"biblioteca Sonarr: {len(arr.SONARR.biblioteca())} series\n")

revisadas = 0
for fila in filas:
    if revisadas >= 3:
        break
    try:
        encontrada = arr.SONARR.buscar(fila["imdb_id"])
        if not encontrada:
            continue
        ficha = arr.SONARR.en_biblioteca(encontrada["tvdbId"])
        if not ficha:
            print(f"- {fila['nombre']!r}: NO esta en Sonarr")
            continue
        revisadas += 1
        releases = arr.SONARR.releases(ficha["id"], fila["temporada"])
        print(f"\n=== {fila['nombre']!r} T{fila['temporada']} "
              f"({len(releases)} releases) busco {fila['hash'][:12]}… ===")
        for release in releases[:3]:
            print(json.dumps({clave: valor for clave, valor in release.items()
                              if clave in ("guid", "indexerId", "title", "size",
                                           "rejected", "rejections", "protocol",
                                           "downloadUrl", "quality")},
                             indent=2, ensure_ascii=False)[:1600])
            print("-" * 50)
    except arr.ErrorArr as error:
        print(f"- {fila['nombre']!r}: {error}")


