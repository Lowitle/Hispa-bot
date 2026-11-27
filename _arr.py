"""Inspeccion de solo lectura de Radarr/Sonarr: indexers y cliente de descarga."""
import json

import arr


def volcar(servicio) -> None:
    print(f"\n===== {servicio.titulo} ({servicio.base}) =====")
    try:
        estado = servicio._pedir("GET", "/system/status") or {}
        print("version:", estado.get("version"))
    except arr.ErrorArr as error:
        print("sin acceso:", error)
        return

    print("\n-- indexers --")
    for indexer in servicio._pedir("GET", "/indexer") or []:
        campos = {c.get("name"): c.get("value")
                  for c in indexer.get("fields") or []}
        print(f"  #{indexer.get('id')} {indexer.get('name')} "
              f"[{indexer.get('implementationName')}] "
              f"enableRss={indexer.get('enableRss')} "
              f"enableSearch={indexer.get('enableAutomaticSearch')}/"
              f"{indexer.get('enableInteractiveSearch')}")
        for clave in ("baseUrl", "apiPath", "categories", "apiKey"):
            if clave in campos:
                valor = campos[clave]
                if clave == "apiKey":
                    valor = "***"
                print(f"      {clave}: {json.dumps(valor, ensure_ascii=False)[:200]}")

    print("\n-- clientes de descarga --")
    for cliente in servicio._pedir("GET", "/downloadclient") or []:
        campos = {c.get("name"): c.get("value")
                  for c in cliente.get("fields") or []}
        print(f"  #{cliente.get('id')} {cliente.get('name')} "
              f"[{cliente.get('implementationName')}]")
        for clave in ("host", "port", "urlBase", "category", "tvCategory",
                      "movieCategory", "nzbFolder", "torrentFolder",
                      "watchFolder", "useSsl", "username"):
            if clave in campos:
                print(f"      {clave}: {campos[clave]}")

    print("\n-- salud --")
    for aviso in servicio._pedir("GET", "/health") or []:
        print(f"  [{aviso.get('type')}] {aviso.get('message')}")


volcar(arr.RADARR)
volcar(arr.SONARR)
