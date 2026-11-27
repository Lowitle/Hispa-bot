"""Solo lectura: compara el magnet que fabricamos con el que sirve mularr."""
import json
import sqlite3

import almacen
import arr

almacen.iniciar()
con = sqlite3.connect(almacen.RUTA_BD)
con.row_factory = sqlite3.Row

print("indexer Radarr:", arr.RADARR.indexer_torznab())
print("indexer Sonarr:", arr.SONARR.indexer_torznab())
print()

fila = con.execute(
    "SELECT f.hash, f.elink, f.temporada, t.nombre, t.imdb_id FROM ficheros f "
    "JOIN titulos t ON t.title_id = f.title_id "
    "WHERE t.nombre LIKE 'Tierra de mafiosos%' AND f.elink <> '' "
    "ORDER BY f.temporada LIMIT 1").fetchone()
ficha = arr.SONARR.buscar(fila["imdb_id"]) or {}
serie = (arr.SONARR.en_biblioteca(ficha.get("tvdbId"))
         if ficha.get("tvdbId") else None) or {}
print("ficha TVDB:", ficha.get("tvdbId"), ficha.get("title"))
print("serie en Sonarr:", serie.get("id"), serie.get("title"))
print("fichero del catalogo:", fila["nombre"], "T", fila["temporada"],
      fila["hash"])
print("en seguimiento:", arr._temporada_en_seguimiento(serie, fila["temporada"]))
print()

releases = arr.SONARR.releases(int(serie.get("id") or 0), int(fila["temporada"]))
print(f"{len(releases)} releases en mularr para T{fila['temporada']}")
for release in releases[:4]:
    print("  guid:", str(release.get("guid"))[:70],
          "| hash del catalogo dentro:", fila["hash"] in str(release.get("guid")))
for release in releases:
    if fila["hash"].lower() in str(release.get("guid") or "").lower():
        nuestro = arr.magnet(fila["elink"], fila["hash"])
        suyo = str(release.get("magnetUrl") or release.get("downloadUrl") or "")
        print()
        print("title   :", str(release.get("title"))[:100])
        print("mularr  :", suyo[:120])
        print("nuestro :", nuestro[:120])
        print("IGUALES :", suyo == nuestro)
        print("dn suyo :", suyo.split("&dn=")[-1][:160])
        print("dn nuest:", nuestro.split("&dn=")[-1][:160])
        print("decision:", json.dumps({clave: release.get(clave) for clave in
                                       ("rejected", "rejections")},
                                      ensure_ascii=False)[:300])
        break
