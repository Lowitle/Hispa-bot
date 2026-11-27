#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""novedades.py - decide que es nuevo en cada pasada y a quien le interesa.

Dos reglas que resumen el modulo:

* **Que es nuevo** = un hash eD2K que no estaba en la base. Comparar ficheros y
  no fichas evita repetir el aviso cuando la web solo reordena releases, y el
  aviso se cuenta con tres etiquetas: "Novedad" (primera publicacion de una
  ficha), "Nuevos episodios" y "Nueva release" (otra calidad de lo ya visto).
* **A quien le interesa** = los filtros del chat (tipos, resolucion minima,
  tamano maximo, audio en castellano). Sin filtros no vuelve nada.
"""
from __future__ import annotations

from datetime import timezone

from hispashare import ALTURAS, Fichero

#: Clave interna -> como empieza el mensaje. Tres casos y solo tres, que es lo
#: que el lector necesita saber de un aviso.
ETIQUETAS = {
    "estreno": "🆕 Novedad",            # la ficha no tenia ninguna otra release
    "episodio": "🎞️ Nuevos episodios",  # trae capitulos que no estaban
    "release": "♻️ Nueva release",       # otra release de algo ya publicado
}

#: `anterior` para cuando la ficha no tiene antecedentes (previews, pruebas).
SIN_ANTECEDENTES = {"existe": False, "temporadas": set(), "episodios": set()}

#: Tipos de ficha que se pueden filtrar con /filtrar.
TIPOS = {
    "movie": "movie",
    "movies": "movie",
    "pelicula": "movie",
    "peliculas": "movie",
    "peli": "movie",
    "pelis": "movie",
    "series": "series",
    "serie": "series",
    "documentary": "documentary",
    "documentaries": "documentary",
    "documental": "documentary",
    "documentales": "documentary",
    "docu": "documentary",
    "docus": "documentary",
    "docs": "documentary",
    "music": "music",
    "musica": "music",
}

GB = 1000 ** 3          # los tamanos de los ficheros se dan en GB decimales


def _temporadas(ficheros) -> list[int]:
    vistas: list[int] = []
    for fichero in ficheros:
        if fichero.temporada is not None and fichero.temporada not in vistas:
            vistas.append(fichero.temporada)
    return sorted(vistas)


def _texto_temporadas(temporadas: list[int]) -> str:
    if not temporadas:
        return ""
    if len(temporadas) == 1:
        return f"T{temporadas[0]}"
    if temporadas == list(range(temporadas[0], temporadas[-1] + 1)):
        return f"T{temporadas[0]}-T{temporadas[-1]}"
    return ", ".join(f"T{temporada}" for temporada in temporadas)


def _clave(fichero) -> tuple[int, int]:
    """Orden natural de un capitulo: (temporada, ultimo episodio)."""
    temporada = int(fichero.temporada) if fichero.temporada is not None else -1
    episodios = [int(e) for e in fichero.episodios] or [0]
    return temporada, max(episodios)


def _momento(fichero) -> float:
    """Cuando se publico el fichero (0 si la API no lo dice), para comparar."""
    if fichero.fecha is None:
        return 0.0
    momento = fichero.fecha
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.timestamp()


def _publicacion(fichero) -> tuple[int, int, float]:
    """Orden de publicacion: (temporada, ultimo episodio, fecha)."""
    temporada, episodio = _clave(fichero)
    return temporada, episodio, _momento(fichero)


def ultima(ficheros) -> list:
    """Solo lo mas reciente del lote: los ficheros de la ultima novedad.

    Un aviso cuenta la novedad, no el historico: si la web publica de golpe
    T03E01..E05, o el pack y varios sueltos, se avisa de lo ultimo y las otras
    calidades de ese mismo episodio quedan para los botones.

    En las series manda el capitulo y, a igualdad de capitulo, la fecha. En
    peliculas, documentales y musica manda la fecha: una ficha antigua puede
    llegar con ocho releases de golpe y la novedad es la de hoy, no la 2160p
    de hace nueve meses.
    """
    ficheros = list(ficheros or [])
    if not ficheros:
        return []
    tope = max(_publicacion(fichero) for fichero in ficheros)
    elegidas = [fichero for fichero in ficheros
                if _publicacion(fichero) == tope]
    # a igualdad de fecha y capitulo, la mejor calidad va primero
    elegidas.sort(key=lambda fichero: (fichero.altura, fichero.tamano),
                  reverse=True)
    return elegidas


def orden_ficha(ficheros) -> list:
    """Lo que enseña la ficha, de lo mas nuevo a lo mas viejo.

    Vale igual para los ficheros de una ficha que para sus releases ya
    agrupadas (`hispashare.releases`): las dos dicen temporada, episodios,
    fecha, resolucion y tamaño. Es el orden de la vista de ficha: la temporada
    y el capitulo mas avanzados primero (y, a igualdad de capitulo, la mejor
    calidad), o la publicacion mas reciente en peliculas. Asi la release del
    aviso queda arriba y su boton es el primero.
    """
    return sorted(ficheros or [],
                  key=lambda fichero: (*_publicacion(fichero),
                                       fichero.altura, fichero.tamano),
                  reverse=True)


def clasificar(titulo, nuevas, anterior: dict) -> tuple[str, str]:
    """Devuelve (clave de etiqueta, detalle) para un lote de ficheros nuevos.

    Tres casos y solo tres, por orden:

    * `episodio`: el lote trae capitulos que no se habian anunciado;
    * `estreno`: la ficha no tiene ninguna otra release, es su primera
      publicacion y todo lo que hay es lo que trae el lote;
    * `release`: es otra release de algo que ya estaba publicado.

    `anterior` sale de almacen.previo(): que episodios y temporadas se habian
    anunciado ya.
    """
    anunciadas = {fichero.hash for fichero in nuevas}
    previas = [fichero for fichero in titulo.ficheros
               if fichero.hash not in anunciadas]

    capitulos: list[str] = []
    for fichero in nuevas:
        for episodio in fichero.episodios:
            clave = (fichero.temporada if fichero.temporada is not None else -1,
                     episodio)
            if clave not in anterior["episodios"] and fichero.capitulos not in capitulos:
                capitulos.append(fichero.capitulos)
    if capitulos:
        return "episodio", ", ".join(capitulos)

    if not previas:
        temporadas_nuevas = [t for t in _temporadas(nuevas)
                             if t not in anterior["temporadas"]]
        return "estreno", _texto_temporadas(temporadas_nuevas)

    calidades: list[str] = []
    for fichero in nuevas:
        if fichero.etiqueta not in calidades:
            calidades.append(fichero.etiqueta)
    return "release", ", ".join(calidades[:4])


def tipos_del_chat(chat: dict) -> set[str]:
    return {parte.strip() for parte in str(chat.get("tipos") or "").split(",")
            if parte.strip()}


def _pasa_resolucion(fichero: Fichero, minima: str) -> bool:
    if not minima:
        return True
    return fichero.altura >= ALTURAS.get(minima, 0)


def valida(fichero: Fichero, chat: dict) -> bool:
    """¿Este fichero encaja con los filtros del chat?"""
    maximo = float(chat.get("max_gb") or 0)
    if maximo and fichero.tamano > maximo * GB:
        return False
    if int(chat.get("audio_es") or 0):
        idiomas = {idioma.lower() for idioma in fichero.idiomas}
        if not ({"castellano", "latino"} & idiomas):
            return False
    return _pasa_resolucion(fichero, str(chat.get("resolucion_min") or ""))


def filtrar(titulo, ficheros, chat: dict) -> list[Fichero]:
    """Ficheros del lote que el chat quiere ver, ordenados de mejor a peor."""
    tipos = tipos_del_chat(chat)
    if titulo.tipo not in tipos:
        return []
    elegidas = []
    for fichero in ficheros:
        # BSO y discografias solo si el chat ha pedido musica
        if fichero.es_musica and "music" not in tipos:
            continue
        if valida(fichero, chat):
            elegidas.append(fichero)
    elegidas.sort(key=lambda v: (v.altura, v.tamano), reverse=True)
    return elegidas
