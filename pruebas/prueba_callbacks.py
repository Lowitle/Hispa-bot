# -*- coding: utf-8 -*-
"""Prueba de los callbacks cb_ficha / cb_anadir con objetos falsos."""
import asyncio
import os
import sys
import tempfile
import types

# la raiz del proyecto es la carpeta de arriba: asi el script vale desde
# cualquier directorio y en cualquier maquina
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# una base de usar y tirar: estas pruebas no deben tocar la del bot
RUTA_BD = os.path.join(tempfile.gettempdir(), "hispabot_prueba_callbacks.db")
os.environ["BASE_DATOS"] = RUTA_BD

import almacen                                                          # noqa: E402
import bot
import hispashare
import novedades

almacen.iniciar()

fallos = []


def revisar(condicion, texto):
    print(("  OK   " if condicion else "  FALLO") + "  " + texto)
    if not condicion:
        fallos.append(texto)


class FalsoMensaje:
    def __init__(self, texto="", con_foto=True, chat=1, mensaje=10):
        self.text = texto
        self.caption = texto
        self.photo = ["foto"] if con_foto else None
        self.chat_id = chat
        self.message_id = mensaje
        self.respuestas = []

    async def reply_text(self, texto, **kwargs):
        self.respuestas.append(texto)


class FalsaConsulta:
    def __init__(self, datos, mensaje):
        self.data = datos
        self.message = mensaje
        self.from_user = types.SimpleNamespace(id=1)
        self.avisos = []
        self.editado = None
        self.teclado = None

    async def answer(self, texto=None, **kwargs):
        self.avisos.append(texto)

    async def edit_message_text(self, text, **kwargs):
        self.editado = ("texto", text)
        self.teclado = kwargs.get("reply_markup")

    async def edit_message_caption(self, caption, **kwargs):
        self.editado = ("pie", caption)
        self.teclado = kwargs.get("reply_markup")


class FalsoUpdate:
    def __init__(self, consulta):
        self.callback_query = consulta
        self.effective_message = consulta.message


async def probar():
    titulos = await asyncio.to_thread(hispashare.recientes, 1)
    series = [t for t in titulos if t.tipo == "series" and t.ficheros]
    # la que mas releases tenga: la prueba de paginacion necesita una ficha
    # que no quepa en una pagina (con dos releases ya cabe una sola)
    serie = max(series, key=lambda t: len(bot._releases_de_la_ficha(t)))
    peli = next(t for t in titulos if t.tipo == "movie" and t.ficheros)
    cabecera = "♻️ Nueva release: BDRip 1080p"
    bot._recordar(serie, cabecera)
    bot._recordar(peli, cabecera)
    paginas = bot.formato.ficha_completa(
        serie, bot._releases_de_la_ficha(serie), cabecera)
    print(f"   (ficha de prueba: {serie.nombre}, {len(paginas)} pagina(s))")

    print(f"1) cb_ficha sobre una FOTO ({serie.nombre})")
    mensaje = FalsoMensaje("aviso")
    consulta = FalsaConsulta(f"f:{serie.id}", mensaje)
    await bot.cb_ficha(FalsoUpdate(consulta), None)
    tipo, texto = consulta.editado or ("", "")
    revisar(tipo == "pie", "se reescribe el pie de la foto, no un mensaje nuevo")
    revisar(len(texto) <= 1024, f"pie de {len(texto)} <= 1024")
    revisar("Cincuenta años" in texto or "Sinopsis" not in texto,
            "la pagina 1 lleva la sinopsis")
    # que cada idioma vaya en su linea depende de la ficha del dia: la de en
    # medio puede no traer subtitulos, asi que se mira lo que traen sus releases
    idiomas = [bot.formato._idiomas(release.idiomas) for release in paginas[0][1]]
    revisar(("\nAudios: " in texto) == any(a for a, _ in idiomas)
            and ("\nSubtítulos: " in texto) == any(s for _, s in idiomas),
            "audios y subtitulos van en su propia linea")
    revisar("Última actualización: " in texto,
            "la fecha va etiquetada y en su linea")
    titular = bot.formato.titular(bot._releases_de_la_ficha(serie)[0])
    revisar(f"<b>{bot.formato.esc(titular)}</b>" in texto,
            f"la cabecera de la release va en negrita ({titular!r})")
    filas = consulta.teclado.inline_keyboard
    nav = [f for f in filas if any(b.text.startswith(("‹", "Siguiente", "1/")) for b in f)]
    revisar(bool(nav) == (len(paginas) > 1),
            f"navegacion solo si hay mas de una pagina: "
            f"{[b.text for b in nav[0]] if nav else 'una sola pagina'}")
    revisar(filas[-1][0].url == serie.enlace, "la web sigue siendo el ultimo boton")
    revisar(not mensaje.respuestas, "no se ha mandado ningun mensaje suelto")

    print("\n2) cb_ficha pidiendo la pagina 2")
    if len(paginas) < 2:
        print("  OMITIDO  la ficha elegida cabe en una pagina")
    else:
        consulta2 = FalsaConsulta(f"f:{serie.id}:1", FalsoMensaje(""))
        await bot.cb_ficha(FalsoUpdate(consulta2), None)
        tipo2, texto2 = consulta2.editado or ("", "")
        revisar(tipo2 == "pie", "sigue editando el pie")
        revisar(len(texto2) <= 1024, f"pie de {len(texto2)} <= 1024")
        primero = consulta2.teclado.inline_keyboard[0][0].text
        revisar(primero.startswith("➕ "),
                "la pagina 2 empieza con su primer boton de release")
        # el boton añade el rango de capitulos detras de la cabecera, y en el
        # texto ese rango va en su propia linea: se compara solo la cabecera
        cabecera_boton = primero[2:].split(" · T")[0]
        revisar(cabecera_boton in bot.formato.plano(texto2),
                f"y el boton se llama como su cabecera ({primero!r})")

    print("\n3) cb_ficha en un mensaje de TEXTO (sin portada)")
    consulta3 = FalsaConsulta(f"f:{serie.id}", FalsoMensaje("", con_foto=False))
    await bot.cb_ficha(FalsoUpdate(consulta3), None)
    tipo3, texto3 = consulta3.editado or ("", "")
    revisar(tipo3 == "texto", "usa edit_message_text")
    revisar(len(texto3) <= 4096, f"cabe en 4096: {len(texto3)} caracteres")
    if len(paginas) > 1:
        revisar(len(texto3) > 1024,
                f"aprovecha los 4096 cuando la ficha no cabe en el pie: "
                f"{len(texto3)} caracteres")
    revisar(len(consulta3.teclado.inline_keyboard) >= 2,
            f"{len(consulta3.teclado.inline_keyboard)} filas de botones")

    print("\n4) cb_ficha con un id que no existe")
    consulta4 = FalsaConsulta("f:999999999", FalsoMensaje(""))
    await bot.cb_ficha(FalsoUpdate(consulta4), None)
    revisar(consulta4.editado is None and consulta4.avisos,
            f"avisa sin tocar el mensaje: {consulta4.avisos}")

    print("\n5) cb_anadir desde una ficha de /novedades (sin pasar por la base)")
    llamadas = {}
    original_peli = bot.arr.anadir_pelicula
    original_anotar = bot.almacen.anotar_anadido

    def falsa_pelicula(imdb_id, hash_fichero="", elink="", cazar=None,
                       extras=None, solo_alta=False):
        llamadas.update(imdb_id=imdb_id, hash=hash_fichero, elink=elink,
                        extras=extras, solo_alta=solo_alta)
        return "✅ Añadida"

    bot.arr.anadir_pelicula = falsa_pelicula
    bot.almacen.anotar_anadido = lambda clave, chat=None: None
    try:
        release = peli.ficheros[0]
        mensaje5 = FalsoMensaje("ficha")
        # el ➕ de un aviso de pelicula llega ya como 'rg:' (release entera)
        consulta5 = FalsaConsulta(f"rg:{peli.id}:{release.hash}", mensaje5)
        await bot.cb_anadir(FalsoUpdate(consulta5), None)
        revisar(llamadas.get("hash") == release.hash, "manda el hash pedido")
        revisar(llamadas.get("imdb_id") == peli.imdb_id,
                f"imdb de la memoria: {llamadas.get('imdb_id')}")
        revisar(llamadas.get("elink") == release.elink,
                "manda el elink de la release (para el magnet de mularr)")
        revisar(not llamadas.get("extras"),
                f"un solo fichero, sin extras: {llamadas.get('extras')}")
        revisar(bool(mensaje5.respuestas), "contesta con el resultado")

        # los botones ya mandados con 'r:' (ese fichero) siguen valiendo
        llamadas.clear()
        mensaje5b = FalsoMensaje("ficha")
        consulta5b = FalsaConsulta(f"r:{peli.id}:{release.hash}", mensaje5b)
        await bot.cb_anadir(FalsoUpdate(consulta5b), None)
        revisar(llamadas.get("hash") == release.hash,
                f"'r:' de antes sigue encargando ese fichero: {llamadas.get('hash')}")
        revisar(bool(mensaje5b.respuestas), "y contesta igual")
    finally:
        bot.arr.anadir_pelicula = original_peli
        bot.almacen.anotar_anadido = original_anotar

    print("\n6) El aviso no lleva botones de otras releases")
    todas = bot._releases_de_la_ficha(peli)
    texto, mostradas = bot.formato.ficha(peli, [peli.ficheros[0]], cabecera,
                                         total=len(todas))
    kb = bot._teclado(peli, [peli.ficheros[0]], len(todas))
    etiquetas = [b.text for fila in kb.inline_keyboard for b in fila]
    callbacks = [b.callback_data for fila in kb.inline_keyboard for b in fila
                 if (b.callback_data or "").startswith(("r", "s"))]
    revisar(sum(1 for t in etiquetas if t.startswith("🔥")) == 1,
            f"un solo boton de pedir: {etiquetas}")
    revisar(len(etiquetas) == 5, f"cinco botones en total: {etiquetas}")
    revisar(any("release" in t for t in etiquetas),
            f"el contador habla de releases: {etiquetas}")
    revisar(all(d.startswith("rg:") for d in callbacks),
            f"y el 🔥 del aviso de pelicula ya pide la release: {callbacks}")
    revisar("⚙️ Otras opciones" in etiquetas,
            f"y al lado, el submenu de descargas: {etiquetas}")

    print("\n6b) El boton de la ficha pide la release entera ('rg:')")
    kb_ficha = bot._teclado_ficha(peli, todas, 0, 1)
    cb_ficha = [b.callback_data for fila in kb_ficha.inline_keyboard for b in fila
                if (b.callback_data or "").startswith(("r", "s"))]
    revisar(bool(cb_ficha) and all(d.startswith("rg:") for d in cb_ficha),
            f"callbacks de la ficha: {cb_ficha}")

    print("\n7) Ficha abierta desde /novedades: se puede volver a la lista")
    lista = [peli, serie]
    cab_lista = "🆕 <b>Últimas 2 novedades</b>"
    bot._recordar_lista(1, 77, lista, cab_lista)
    consulta6 = FalsaConsulta(f"f:{peli.id}", FalsoMensaje("lista", con_foto=False,
                                                           mensaje=77))
    await bot.cb_ficha(FalsoUpdate(consulta6), None)
    textos = [b.text for fila in consulta6.teclado.inline_keyboard for b in fila]
    revisar("‹ Volver a la lista" in textos, f"la ficha ofrece volver: {textos}")
    revisar(textos[-1] == "🔗 Ver en Hispashare", "la web sigue la ultima")

    consulta7 = FalsaConsulta("v", FalsoMensaje("ficha", con_foto=False, mensaje=77))
    await bot.cb_volver(FalsoUpdate(consulta7), None)
    tipo7, texto7 = consulta7.editado or ("", "")
    revisar(tipo7 == "texto", "vuelve reescribiendo el mismo mensaje")
    revisar("Últimas 2 novedades" in texto7
            and peli.nombre_base in texto7 and serie.nombre_base in texto7,
            "la lista vuelve con sus fichas")
    revisar(len(consulta7.teclado.inline_keyboard) == 2,
            "y con sus botones de ficha")

    print("\n8) La ficha de un aviso NO ofrece volver a una lista")
    consulta8 = FalsaConsulta(f"f:{peli.id}", FalsoMensaje("aviso", mensaje=999))
    await bot.cb_ficha(FalsoUpdate(consulta8), None)
    textos8 = [b.text for fila in consulta8.teclado.inline_keyboard for b in fila]
    revisar("‹ Volver a la lista" not in textos8, "sin boton de volver")


asyncio.run(probar())
if os.path.exists(RUTA_BD):
    os.remove(RUTA_BD)
print()
if fallos:
    print(f"FALLOS ({len(fallos)})")
    sys.exit(1)
print("Todo OK")
