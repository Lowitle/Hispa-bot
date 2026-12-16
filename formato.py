#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""formato.py - como se ve un aviso en Telegram.

Aqui no se habla con la API ni con sqlite: entran objetos ya normalizados de
hispashare y sale HTML listo para `send_photo` (o texto plano si se pide
`--plano`), de modo que `python bot.py --preview` puede probar el aspecto del
mensaje sin Telegram ni tokens.

Hay dos vistas y las dos se pintan en el mismo mensaje (el boton que las abre
reescribe el aviso en su sitio, sin mandar nada nuevo, para no perder el punto
de lectura del chat):

* el **aviso**, que sigue el esquema acordado: portada, titulo (año), director,
  tipo con la nota de IMDb, generos, la novedad en una linea (que episodios
  nuevos o que release) y **solo la release anunciada**, en tres o cuatro
  lineas: release con tamaño y ripper, codecs, audios y subtitulos (y los
  episodios, si es una serie). El historico no se escribe: se abre con el
  boton "🔵 Ver ficha completa"; y
* la **ficha**, que añade la sinopsis y **todas** las releases, paginadas y
  esquemáticas —cabecera en negrita, capítulos y tamaño, audios y subtítulos
  con su bandera y fecha, y un botón con esa misma cabecera por release—,
  para poder elegir cualquier calidad y no solo la del aviso.

Una release es un bloque de la web —misma calidad, codecs y ripper—, no un
fichero: la ficha de una serie enseña un bloque por release y su boton baja
todos los capitulos de esa release (hispashare.releases() hace la cuenta).
"""
from __future__ import annotations

import html
import os
from datetime import date, datetime, timezone

from dotenv import load_dotenv

load_dotenv()                   # antes de importar los modulos que leen .env

import novedades                                                        # noqa: E402

try:
    from zoneinfo import ZoneInfo

    ZONA = ZoneInfo(os.getenv("ZONA_HORARIA") or "Europe/Madrid")
except Exception:                               # noqa: BLE001
    ZONA = timezone.utc

#: Telegram corta el pie de una foto en 1024 caracteres.
LIMITE_PIE = 1024
#: Y un mensaje de texto, en 4096.
LIMITE_TEXTO = 4096
#: Cuantas releases se detallan en el pie: el resto, solo en los botones.
RELEASES_EN_EL_PIE = 1
#: La sinopsis se recorta aqui: la ficha tiene que caber en el pie de la foto.
SINOPSIS_MAX = 420
#: Lo que se enseña de cada comentario en el aviso (el resto, en la ficha).
COMENTARIO_MAX = 460

NOMBRES_TIPO = {
    "movie": "Película",
    "series": "Serie",
    "documentary": "Documental",
    "music": "Música",
}

#: Bandera de cada idioma, tal y como los deja `_idiomas()`. Los que no tienen
#: emoji propio (catalán, gallego, euskera) se quedan sin bandera: es un
#: adorno, y una bandera que no toca dice más que ninguna.
BANDERAS = {
    "castellano": "🇪🇸",
    "español": "🇪🇸",
    "latino": "🇲🇽",
    "inglés": "🇬🇧",
    "francés": "🇫🇷",
    "alemán": "🇩🇪",
    "italiano": "🇮🇹",
    "portugués": "🇵🇹",
    "japonés": "🇯🇵",
    "coreano": "🇰🇷",
    "chino": "🇨🇳",
    "ruso": "🇷🇺",
    "checo": "🇨🇿",
}


def esc(texto) -> str:
    """Escapa para el modo HTML de Telegram (sin comillas, que no hacen falta)."""
    return html.escape(str(texto or ""), quote=False)


def tamano(bytes_: int) -> str:
    """4770000000 -> '4,77 GB'."""
    if not bytes_:
        return "—"
    for unidad, factor in (("TB", 1000 ** 4), ("GB", 1000 ** 3), ("MB", 1000 ** 2)):
        if bytes_ >= factor:
            valor = f"{bytes_ / factor:,.2f}"
            return valor.replace(",", "\0").replace(".", ",").replace("\0", ".") + f" {unidad}"
    return f"{bytes_ / 1000:.0f} KB"


def fecha(momento: datetime | None) -> str:
    """'2026-11-24T20:53:29Z' -> '24/11/2026' (hora local de ZONA_HORARIA)."""
    if momento is None:
        return "—"
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(ZONA).strftime("%d/%m/%Y")


def fecha_hora(momento) -> str:
    """Igual que fecha() pero con la hora: acepta datetime o texto ISO."""
    if not momento or momento == "—":
        return "—"
    if isinstance(momento, str):
        try:
            momento = datetime.fromisoformat(momento)
        except ValueError:
            return momento
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(ZONA).strftime("%d/%m/%Y %H:%M")


def tipo_texto(titulo) -> str:
    """'Película (4.0)', 'Serie'..."""
    base = NOMBRES_TIPO.get(titulo.tipo, "Ficha")
    if titulo.nota is not None:
        return f"{base} ({titulo.nota:.1f})"
    return base


def episodios(texto) -> str:
    """'T1E1, T1E2, T1E3' -> 'T01E01-E03' (dos cifras y tramos seguidos)."""
    import re

    grupos: dict = {}
    orden: list = []
    sueltos: list[str] = []
    for trozo in str(texto or "").split(","):
        trozo = trozo.strip()
        if not trozo:
            continue
        encontrado = re.fullmatch(r"[Tt](\d{1,3})[Ee](\d{1,3})", trozo)
        if encontrado:
            temporada, episodio = int(encontrado.group(1)), int(encontrado.group(2))
        else:
            encontrado = re.fullmatch(r"[Ee](\d{1,3})", trozo)
            if not encontrado:
                sueltos.append(trozo)
                continue
            temporada, episodio = None, int(encontrado.group(1))
        if temporada not in grupos:
            grupos[temporada] = []
            orden.append(temporada)
        grupos[temporada].append(episodio)

    piezas = [_tramo(temporada, grupos[temporada]) for temporada in orden]
    return ", ".join(pieza for pieza in piezas + sueltos if pieza)


def _tramo(temporada: int | None, numeros: list[int]) -> str:
    """[1, 2, 3, 7] -> 'T01E01-E03, T01E07'; sin temporada, 'E01-E03'."""
    if not numeros:
        return ""
    prefijo = f"T{temporada:02d}" if temporada is not None else ""
    ordenados = sorted(set(numeros))
    tramos = []
    inicio = anterior = ordenados[0]
    for numero in ordenados[1:] + [None]:
        if numero is not None and numero == anterior + 1:
            anterior = numero
            continue
        tramos.append(f"{prefijo}E{inicio:02d}" if inicio == anterior
                      else f"{prefijo}E{inicio:02d}-E{anterior:02d}")
        if numero is not None:
            inicio = anterior = numero
    return ", ".join(tramos)


def etiqueta(clave: str, detalle: str = "") -> str:
    """'episodio' + 'T1E1, T1E2' -> '🎞️ Nuevos episodios: T01E01-E02'.

    Los episodios se normalizan a dos cifras y se agrupan por tramos para que
    un pack de temporada no ocupe media pantalla.
    """
    texto = novedades.ETIQUETAS.get(clave, clave)
    if clave == "episodio":
        detalle = episodios(detalle)
    return f"{texto}: {detalle}" if detalle else texto


def _cabecera(titulo) -> str:
    """Nombre, firma, tipo con nota y generos: lo que identifica la ficha.

    El nombre va sin enlace a proposito: la web se abre con el ultimo boton y,
    al pulsar el nombre, Telegram no puede avisar al bot (el texto no lleva
    callbacks), asi que el enlace a la ficha del bot es un boton aparte.
    """
    nombre = f"<b>{esc(titulo.nombre_base)}</b>"
    if titulo.anyo:
        nombre += f" ({titulo.anyo})"
    lineas = [nombre]
    if titulo.directores:
        lineas.append(f"<i>({esc(', '.join(titulo.directores[:3]))})</i>")
    lineas.append(tipo_texto(titulo))
    if titulo.generos:
        lineas.append(esc(", ".join(titulo.generos)))
    return "\n".join(lineas)


def _idiomas(idiomas) -> tuple[list[str], list[str]]:
    """Separa lo que trae hispashare en (audios, subtitulos).

    La ficha mezcla todo en una lista ("Castellano", "Inglés", "Sub Español",
    "Forzado"), asi que los "Sub …" y los forzados son subtitulos y el resto,
    audios.
    """
    audios: list[str] = []
    subtitulos: list[str] = []
    for idioma in idiomas or []:
        texto = str(idioma).strip()
        if not texto:
            continue
        bajo = texto.lower()
        if bajo.startswith("sub"):
            resto = texto[3:].strip(" :·-")
            if len(resto) < 3:
                # "Subs" a secas: la ficha dice que hay subtitulos, no de que
                subtitulos.append("sin especificar")
            else:
                subtitulos.append(resto)
        elif bajo in {"forzado", "forzados", "forced"}:
            # hispashare manda "spanishfor" sin idioma: son los forzados en es
            subtitulos.append("Español (forzado)")
        elif bajo.startswith("forzado"):
            resto = texto[len("forzado"):].strip(" :·-")
            subtitulos.append(f"{resto} (forzado)")
        else:
            audios.append(texto)
    return audios, subtitulos


def bandera(idioma) -> str:
    """'Inglés' -> '🇬🇧'; '' si el idioma no tiene bandera clara.

    El "(forzado)" viaja con el texto del idioma ('Español (forzado)'), pero
    la bandera es la del idioma de debajo.
    """
    import re

    texto = re.sub(r"\s*\((?:forzado|forced)\)\s*$", "", str(idioma or ""),
                   flags=re.IGNORECASE)
    return BANDERAS.get(texto.strip().lower(), "")


def _con_banderas(idiomas) -> str:
    """'Castellano, Inglés' -> '🇪🇸 Castellano, 🇬🇧 Inglés', ya escapado.

    La bandera se pone delante y el texto se queda: se reconoce el idioma de
    un vistazo sin tener que saber qué bandera es cuál.
    """
    piezas = []
    for idioma in idiomas:
        emoji = bandera(idioma)
        piezas.append(f"{emoji} {esc(idioma)}" if emoji else esc(idioma))
    return ", ".join(piezas)


def _bloque(fichero) -> str:
    """El fichero anunciado, en tres o cuatro lineas y con su cabecera.

    La cabecera es `Release:` (la calidad del bloque al que pertenece el
    fichero) y los codecs caben en esa misma linea; la resolucion no se repite
    si ya viene en el nombre de la release. En las series se añade
    `Episodios:` con el tramo que cubre el fichero (un episodio suelto o un
    pack), que es lo unico que distingue dos releases de la misma calidad.
    """
    partes = [esc(fichero.info or "Release")]
    if fichero.resolucion and fichero.resolucion.lower() not in (fichero.info or "").lower():
        partes.append(esc(fichero.resolucion))
    if fichero.codecs:
        partes.append(esc(fichero.codecs))
    partes.append(tamano(fichero.tamano))
    if fichero.ripper:
        partes.append(f"by {esc(fichero.ripper)}")
    lineas = [f"<b>Release:</b> {' · '.join(parte for parte in partes if parte)}"]
    if fichero.capitulos and (fichero.temporada is not None
                              or len(fichero.episodios) > 1):
        lineas.append(f"Episodios: {episodios(fichero.capitulos)}")

    audios, subtitulos = _idiomas(fichero.idiomas)
    if audios:
        lineas.append(f"Audios: {_con_banderas(audios)}")
    if subtitulos:
        lineas.append(f"Subtítulos: {_con_banderas(subtitulos)}")
    if fichero.fecha:
        lineas.append(f"Publicada: {fecha(fichero.fecha)}")
    return "\n".join(lineas)


def distintas(ficheros) -> list:
    """Quita repetidos por hash, sin perder el orden que traia la lista."""
    vistas: set[str] = set()
    salida: list = []
    for fichero in ficheros or []:
        if fichero.hash not in vistas:
            vistas.add(fichero.hash)
            salida.append(fichero)
    return salida


def _recortar(texto: str, limite: int) -> str:
    """Deja el texto por debajo del limite quitando lineas enteras.

    Cortar a mitad dejaria una etiqueta HTML abierta y Telegram rechazaria el
    mensaje; quitar lineas de abajo es feo, pero nunca rompe el parseo.
    """
    if len(texto) <= limite:
        return texto
    lineas = texto.split("\n")
    while len(lineas) > 1 and len("\n".join(lineas + ["…"])) > limite:
        lineas.pop()
    return "\n".join(lineas + ["…"])


def _sinopsis(titulo, tope: int = SINOPSIS_MAX) -> str:
    """La sinopsis de la ficha en una sola tirada, recortada por palabras."""
    texto = " ".join(str(getattr(titulo, "sinopsis", "") or "").split())
    if not texto:
        return ""
    if len(texto) <= tope:
        return texto
    corte = texto.rfind(" ", 0, tope)
    return texto[:corte if corte > tope // 2 else tope].rstrip(" ,;.") + "…"


def ficha(titulo, ficheros, cabecera: str, total: int = 0) -> tuple[str, list]:
    """Pie de foto de un aviso: (html, ficheros que llevan boton).

    El orden es el de la ficha: datos, la novedad en una linea y, debajo, solo
    lo anunciado (`RELEASES_EN_EL_PIE`). El historico no se escribe, pero si se
    ofrece: `total` son las releases de la ficha y lo unico que hace es
    engordar el "+N releases más" del pie, porque ahora se abren con el boton
    "🔵 Ver ficha completa". Asi el texto cuenta lo que acaba de publicarse aunque el
    catalogo tenga calidades mejores de hace meses.
    """
    texto = _cabecera(titulo)
    if cabecera:
        texto += f"\n\n<b>{esc(cabecera)}</b>"
    anunciadas = distintas(ficheros)
    total = int(total or len(anunciadas))
    mostradas: list = []
    for fichero in anunciadas[:RELEASES_EN_EL_PIE]:
        bloque = _bloque(fichero)
        if mostradas and len(f"{texto}\n\n{bloque}") > LIMITE_PIE:
            break
        texto = f"{texto}\n\n{bloque}"
        mostradas.append(fichero)

    resto = total - len(mostradas)
    if resto > 0:
        texto += (f"\n\n<i>+{resto} {'releases' if resto > 1 else 'release'} más "
                  f"en la ficha completa</i>")
    return _recortar(texto, LIMITE_PIE), mostradas


def titular(release) -> str:
    """La cabecera de una release: 'WEB-DL 1080p · x264 / EAC3 · by Bryan_122'.

    Es la misma linea que se ve en negrita en la ficha y la que lleva su
    boton: asi se sabe cual se esta pidiendo sin leer el bloque entero. Deja
    fuera el tamaño y el numero de ficheros, que bajan a la linea siguiente.
    """
    partes = [release.etiqueta]
    if (release.resolucion
            and release.resolucion.lower() not in (release.info or "").lower()):
        partes.append(release.resolucion)
    if release.codecs:
        partes.append(release.codecs)
    if release.ripper:
        partes.append(f"by {release.ripper}")
    return " · ".join(parte for parte in partes if parte)


def linea_release(release) -> str:
    """Una release de la ficha, en cuatro o cinco lineas y bien separada.

    Primero su cabecera en negrita (la misma del boton) y debajo, un dato por
    linea: lo que se lleva —capitulos, ficheros y tamaño—, los audios y los
    subtitulos, cada idioma con su bandera, y cuando se publico. Antes iba
    todo en dos lineas unidas por puntos y, con seis releases, se leia como un
    muro: de un vistazo no se sabia donde acababa una y empezaba la siguiente.

    `release` es una release entera (`hispashare.Release`), que suma el tamaño
    y los capitulos de todos sus ficheros: el de uno solo no dice nada de una
    temporada de ocho capitulos.
    """
    lineas = [f"<b>{esc(titular(release))}</b>"]

    cuerpo: list[str] = []
    if release.capitulos:
        cuerpo.append(episodios(release.capitulos))
    total = int(getattr(release, "total", 1) or 1)
    if total > 1:
        cuerpo.append(f"{total} ficheros")
    if release.tamano:
        cuerpo.append(tamano(release.tamano))
    if cuerpo:
        lineas.append(" · ".join(cuerpo))

    audios, subtitulos = _idiomas(release.idiomas)
    if audios:
        lineas.append(f"Audios: {_con_banderas(audios)}")
    if subtitulos:
        lineas.append(f"Subtítulos: {_con_banderas(subtitulos)}")
    if release.fecha:
        lineas.append(f"Última actualización: {fecha(release.fecha)}")
    return "\n".join(lineas)


def _pagina_ficha(titulo, releases, cabecera: str, primera: bool, total: int,
                  desde: int) -> str:
    """Una pagina de la ficha completa, sin mirar todavia el limite."""
    if primera:
        texto = _cabecera(titulo)
        sinopsis = _sinopsis(titulo)
        if sinopsis:
            texto += f"\n\n{esc(sinopsis)}"
    else:
        texto = f"<b>{esc(titulo.nombre_base)}</b>"
        if titulo.anyo:
            texto += f" ({titulo.anyo})"
    if cabecera:
        texto += f"\n\n<b>{esc(cabecera)}</b>"
    if total > 1:
        texto += f"\n\n<i>{total} releases · {desde + 1}–{desde + len(releases)}</i>"
    elif total == 1:
        texto += "\n\n<i>1 release</i>"
    else:
        texto += "\n\n<i>Sin releases con elink válido</i>"
    for release in releases:
        texto += f"\n\n{linea_release(release)}"
    return texto


def ficha_completa(titulo, releases, cabecera: str = "",
                   limite: int = LIMITE_PIE) -> list[tuple[str, list]]:
    """La ficha entera troceada en paginas que quepan en un mensaje.

    `releases` son las releases ya agrupadas (`hispashare.releases`): una
    linea y un boton por bloque de la web (calidad, codecs, ripper y
    temporada), no uno por fichero. Devuelve [(html, releases de esa pagina)]
    y siempre al menos una pagina. La primera lleva los datos, la sinopsis y
    la novedad; las siguientes, una cabecera corta y mas releases. Cada
    pagina se llena release a release hasta que la siguiente ya no cabria: asi
    no se desaprovecha el limite (el pie de 1024 de una foto ni los 4096 de un
    mensaje de texto) y una ficha con veinticuatro releases no sale en ocho
    paginas de tres.
    """
    pendientes = novedades.orden_ficha(releases)
    total = len(pendientes)
    paginas: list[tuple[str, list]] = []
    desde = 0
    primera = True
    while pendientes:
        en_pagina: list = []
        for release in pendientes:
            candidata = en_pagina + [release]
            if en_pagina and len(_pagina_ficha(titulo, candidata,
                                               cabecera if primera else "",
                                               primera, total, desde)) > limite:
                break
            en_pagina = candidata
        texto = _pagina_ficha(titulo, en_pagina, cabecera if primera else "",
                              primera, total, desde)
        paginas.append((_recortar(texto, limite), en_pagina))
        pendientes = pendientes[len(en_pagina):]
        desde += len(en_pagina)
        primera = False
    if not paginas:
        paginas.append((_recortar(_pagina_ficha(titulo, [], cabecera, True, 0, 0),
                                  limite), []))
    return paginas


def resumen(titulos, cabecera: str = "🆕 <b>Últimas novedades</b>") -> str:
    """/novedades: lista compacta, sin portadas (una sola peticion a la API)."""
    lineas = [cabecera, ""]
    for numero, titulo in enumerate(titulos, 1):
        mejor = (novedades.ultima(titulo.ficheros) or [None])[0]
        detalles = [tipo_texto(titulo)]
        if mejor is not None:
            detalles.append(esc(mejor.etiqueta))
            detalles.append(tamano(mejor.tamano))
            if mejor.capitulos:
                detalles.append(episodios(mejor.capitulos))
        detalles.append(fecha(titulo.actualizado))
        enlace = f'<a href="{titulo.enlace}">{esc(titulo.nombre_base)}</a>'
        if titulo.anyo:
            enlace += f" ({titulo.anyo})"
        lineas.append(f"{numero}. {enlace}")
        lineas.append(f"     {' · '.join(d for d in detalles if d)}")
    return "\n".join(lineas)


def enlace_ficha(title_id: int) -> str:
    """La URL publica de una ficha (la misma que `hispashare.Titulo.enlace`)."""
    return f"https://www.hispashare.org/?view=title&id={int(title_id)}"


def _fecha_corta(valor) -> str:
    """'2026-05-12' (lo que guarda la base) -> '12/05/2026'."""
    texto = str(valor or "")
    try:
        return date.fromisoformat(texto).strftime("%d/%m/%Y")
    except ValueError:
        return texto


def _cuerpo_comentario(texto, tope: int = COMENTARIO_MAX) -> str:
    """El texto de un comentario, en una linea y recortado por el final."""
    limpio = " ".join(str(texto or "").split())
    if len(limpio) > tope:
        corte = limpio.rfind(" ", 0, tope)
        limpio = limpio[:corte if corte > tope // 2 else tope].rstrip() + "…"
    return esc(limpio)


def comentarios_nuevos(ficha: str, comentarios, maximo: int = 3) -> str:
    """El aviso de comentarios nuevos de una ficha.

    `comentarios` son las filas de la tabla (dicts con `autor`, `fecha`,
    `votos`, `texto` y `responde_a`), del mas viejo al mas nuevo. Se
    enseñan los `maximo` primeros y se dice cuantos quedan: el aviso es un
    empujon para ir a la ficha, no el hilo entero. Las respuestas de la web
    llevan `responde_a` (el autor al que contestan) y salen con su `↳`.
    """
    total = len(comentarios)
    if not total:
        return ""
    cabeza = ("💬 <b>1 comentario nuevo</b>" if total == 1
              else f"💬 <b>{total} comentarios nuevos</b>")
    if ficha:
        cabeza += f" en <b>{esc(ficha)}</b>"
    lineas = [cabeza, ""]
    for fila in comentarios[:maximo]:
        autor = esc(fila.get("autor") or "alguien")
        responde = str(fila.get("responde_a") or "")
        datos = [d for d in (_fecha_corta(fila.get("fecha")),
                             (f"{int(fila['votos']):+d}"
                              if int(fila.get("votos") or 0) else "")) if d]
        cabecera = (f"<b>{autor}</b> ↳ respuesta a <b>{esc(responde)}</b>"
                    if responde else f"<b>{autor}</b>")
        lineas.append(f"{cabecera} · {' · '.join(datos)}"
                      if datos else cabecera)
        lineas.append(_cuerpo_comentario(fila.get("texto")))
        lineas.append("")
    if total > maximo:
        lineas.append(f"<i>… y {total - maximo} más en la ficha.</i>")
    else:
        lineas.pop()
    return "\n".join(lineas)


def seguidas(fichas, sesion: str = "") -> str:
    """La lista de /comentarios: cada ficha seguida y lo que se ha leido.

    `sesion` es como esta la cuenta de la web (`comentarios.sesion_web()`): sin
    sesion no llegan las respuestas de los comentarios, y eso hay que poder
    verlo desde el propio comando.
    """
    cuenta = (f"\n\n<i>Web: {esc(sesion)}</i>" if sesion else "")
    if not fichas:
        return ("👀 <b>No sigues ninguna ficha.</b>\n\n"
                "Abre una ficha y pulsa <b>👀 Seguir comentarios</b>: el bot "
                "mirará sus comentarios cada poco y te avisará de los nuevos, "
                "sin gastar cupo de la API." + cuenta)
    lineas = [f"👀 <b>Fichas seguidas</b> ({len(fichas)})", ""]
    for numero, fila in enumerate(fichas, 1):
        nombre = fila.get("nombre") or fila.get("titulo") or "ficha"
        url = enlace_ficha(fila["title_id"])
        enlace = f'<a href="{url}">{esc(nombre)}</a>'
        # el nombre guardado al seguir ya lleva el año ("Pulp Fiction (1994)")
        if fila.get("anyo") and f"({fila['anyo']})" not in nombre:
            enlace += f" ({fila['anyo']})"
        total = int(fila.get("total") or 0)
        detalles = [f"{total} comentario{'s' if total != 1 else ''}"
                    if total else "sin comentarios todavía"]
        if fila.get("ultimo"):
            detalles.append(f"último {_fecha_corta(fila['ultimo'])}")
        lineas.append(f"{numero}. {enlace}")
        lineas.append(f"     {' · '.join(detalles)}")
    lineas.append("")
    lineas.append("<i>El botón «👀 Seguir comentarios» de una ficha lo activa o "
                  "lo quita; /comentarios off ID deja de seguir una.</i>")
    if sesion:
        lineas.append(f"<i>Web: {esc(sesion)}</i>")
    return "\n".join(lineas)


def ayuda() -> str:
    return (
        "<b>Bot de novedades de Hispashare</b>\n"
        "Avisa de cada ficha nueva, de los episodios nuevos y de cada release "
        "que aparece en hispashare.org, con la portada, los datos de la ficha "
        "y un botón para mandarla a Radarr o a Sonarr.\n\n"
        "<b>Comandos</b>\n"
        "/novedades [n] — últimas novedades, tal cual están ahora mismo\n"
        "/buscar — te pide el título en una ventanita (o escríbelo tal cual, "
        "sin comando)\n"
        "/filtrar — tipos, resolución mínima, tamaño máximo, audio\n"
        "/suscribir — activar los avisos en este chat\n"
        "/baja — dejar de recibir avisos\n"
        "/estado — cupo de la API, base de datos y estado de los *arr\n"
        "/comentarios — fichas cuyos comentarios sigues\n"
        "/sondear — mirar novedades ahora mismo\n\n"
        "<b>Filtros</b>\n"
        "/filtrar tipo pelis,series,docus\n"
        "/filtrar min 1080p — 2160p, 1080p, 720p… o <code>off</code>\n"
        "/filtrar max 8 — tamaño máximo por fichero en GB, o <code>off</code>\n"
        "/filtrar audio es — solo ficheros con castellano o latino\n"
        "/filtrar off — quitar todos los filtros\n\n"
        "El botón <b>🔥 ¡Lo quiero!</b> de una novedad la manda a su *arr con "
        "el perfil y la carpeta configurados y descarga la release exacta del "
        "aviso: mularr publica cada fichero eD2K como el magnet "
        "<code>btih=sha1(hash)</code>, y si su índice todavía no la tiene, el "
        "bot se la manda igualmente con <code>/release/push</code>. En una "
        "película encarga la release entera —todos sus ficheros, si trae más "
        "de uno—; en una serie abre su menú de descargas.\n\n"
        "<b>La notificación</b>\n"
        "<b>🔥 ¡Lo quiero!</b> y, en una película, <b>⚙️ Otras opciones</b> al "
        "lado (el mismo menú de descargas, para dejarla en Radarr sin bajar "
        "nada). Debajo, <b>🔵 Ver ficha completa</b> —la ficha con todas sus "
        "releases— y <b>🔗 Ver en Hispashare</b>, que abre la web.\n\n"
        "<b>El menú de descargas</b>\n"
        "Se abre con <b>🔥 ¡Lo quiero!</b> en una serie y con <b>⚙️ Otras "
        "opciones</b> en una película, reescribiendo el mismo mensaje: "
        "<b>🎯 Capturar la release</b> —todos sus ficheros de una vez—, "
        "<b>🆕 Últimos</b> —uno por capítulo, saltando los que Sonarr ya "
        "tiene—, <b>📺 Elegir capítulo</b>, <b>📺 Monitorizar</b> esa temporada "
        "o la serie completa con Sonarr (<b>🎬 Monitorizar</b> en una "
        "película: alta sin bajar nada), la ficha completa, la web y "
        "<b>↩️ Volver a la notificación</b>, que devuelve el aviso tal y como "
        "llegó. Si lo que se pide es mucho —más de cuatro ficheros, más de "
        "10 GB o una serie de más de tres temporadas— pregunta antes.\n\n"
        "<b>Navegar por una ficha</b>\n"
        "<b>🔵 Ver ficha completa</b> abre la ficha entera —sinopsis y todas "
        "las releases, cada una con su cabecera en negrita y un botón que se "
        "llama igual— reescribiendo el mismo mensaje, así que no se pierde el "
        "punto de lectura. Se pasa de página con <code>‹ 1/3 ›</code>, el "
        "último botón abre la web y <b>‹ Volver</b> devuelve al aviso o a la "
        "lista de donde se salió. En /novedades y /buscar, cada resultado "
        "lleva su botón para abrir la ficha igual.\n\n"
        "<b>Comentarios</b>\n"
        "Cada ficha lleva <b>👀 Seguir comentarios</b>. El bot mira de vez en "
        "cuando los comentarios de las fichas que sigues —en la web, no en la "
        "API: no gasta cupo— y avisa de los nuevos con el autor, la fecha, los "
        "votos y el texto, y al pie <b>Ver ficha completa</b>, <b>💬 Ver en "
        "Hispashare</b> y los botones <b>👀 Seguir comentarios</b> / <b>🔕 Dejar "
        "de seguir los comentarios</b>. La primera "
        "vuelta apunta lo que ya había sin avisar, y /comentarios lista lo que "
        "sigues, mira ahora (<code>/comentarios mirar</code>) y deja de seguir "
        "una con <code>/comentarios off ID</code>.\n\n"
        "Una <b>release</b> es un bloque de hispashare: misma calidad, mismos "
        "codecs y mismo ripper. Su botón encarga la release entera —los ocho "
        "capítulos de la temporada, no uno por botón— y en la notificación hay "
        "un solo <b>🔥 ¡Lo quiero!</b> por release, aunque el lote anuncie tres "
        "episodios."
    )


def plano(texto: str) -> str:
    """Quita el HTML de Telegram, para leer el aviso en la consola."""
    import re

    limpio = re.sub(r"<a href=\"[^\"]*\">(.*?)</a>", r"\1", texto, flags=re.DOTALL)
    limpio = re.sub(r"</?[a-z][^>]*>", "", limpio)
    return html.unescape(limpio)


def trocear(texto: str, limite: int = LIMITE_TEXTO) -> list[str]:
    """Parte un texto largo por lineas sin romper etiquetas HTML."""
    trozos: list[str] = []
    actual = ""
    for linea in texto.split("\n"):
        while len(linea) > limite:                  # una linea imposible de meter
            corte = linea.rfind(" ", 0, limite)
            corte = corte if corte > limite // 2 else limite
            if actual:
                trozos.append(actual)
                actual = ""
            trozos.append(linea[:corte])
            linea = linea[corte:]
        candidato = f"{actual}\n{linea}" if actual else linea
        if len(candidato) > limite:
            trozos.append(actual)
            actual = linea
        else:
            actual = candidato
    if actual:
        trozos.append(actual)
    return trozos or [""]
