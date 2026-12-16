# -*- coding: utf-8 -*-
"""Prueba del lector de comentarios y del aviso de comentarios nuevos.

Sin red: el HTML de `comments_show.php` va guardado aqui tal y como lo parte
`comentarios._leer`, y la sesion que usa `pedir()` se sustituye por una falsa
(igual que el login de la web, para no depender del `.env`). La base de datos es
un fichero temporal, no la del bot.
"""
import asyncio
import logging
import os
import sys
import tempfile
import types
from datetime import date, datetime, timezone

# la raiz del proyecto es la carpeta de arriba: asi el script vale desde
# cualquier directorio y en cualquier maquina
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

# una base de usar y tirar y sin cortesia entre peticiones: esto es una prueba
RUTA_BD = os.path.join(tempfile.gettempdir(), "hispabot_prueba_comentarios.db")
os.environ["BASE_DATOS"] = RUTA_BD
os.environ["ESPERA_ENVIO"] = "0"
os.environ["COMENTARIOS_MINUTOS"] = "0"
os.environ["HISPASHARE_ESPERA"] = "0"

import almacen                                                          # noqa: E402
import bot                                                              # noqa: E402
import comentarios                                                      # noqa: E402
import formato                                                          # noqa: E402
import hispashare                                                       # noqa: E402

# la prueba va siempre de invitado: si el `.env` de verdad tiene cuenta de la
# web, no se entra con ella ni se manda la clave a ninguna parte
comentarios.WEB_USUARIO = ""
comentarios.WEB_CLAVE = ""
comentarios._dentro = None
# el `pedir()` de verdad: mas abajo las pruebas lo cambian por dobles
pedir_real = comentarios.pedir

fallos = []


def revisar(condicion, texto):
    print(("  OK   " if condicion else "  FALLO") + "  " + texto)
    if not condicion:
        fallos.append(texto)


# Dos comentarios con la forma real de la web: el autor va en la columna de la
# izquierda (`div SEPC`, antes de la marca), el texto en la celda
# `COMMENT_<id>_CONTENT` con la fecha en un `<small>` al final, y los votos en
# `COMMENT_SCORE_<id>`. El `COMMENT_0` es la plantilla de las fichas sin
# comentarios (la web la numera <= 0 y `_leer` la tira), aqui con un texto
# neutro para no confundirla con la pagina vacia de verdad.
HTML = """
<h2>Comentarios</h2>
<table><tbody>
<tr><td><div class="SEPC">PacoVega</div></td></tr>
<tr><td><div id="COMMENT_72911" class="GLOBE2">
  <table><tr>
    <td id="COMMENT_72911_CONTENT" class="content">Un peliculon &amp; de los
    que no se olvidan.<br />Con brillo.
    <small>(27/08/2015)</small></td>
    <td id="COMMENT_SCORE_72911" class="score"><span class="voto"> +3 </span></td>
  </tr></table>
</div></td></tr>
<tr><td><div class="SEPC">andoniaa</div></td></tr>
<tr><td><div id="COMMENT_106792" class="GLOBE2">
  <table><tr>
    <td id="COMMENT_106792_CONTENT" class="content">Un clasico.
    <small>(29/03/2019)</small></td>
    <td id="COMMENT_SCORE_106792" class="score"><span class="voto">+14</span></td>
  </tr></table>
</div></td></tr>
<tr><td><div class="SEPC">Administrador</div></td></tr>
<tr><td><div id="COMMENT_0" class="GLOBE2">
  <table><tr><td id="COMMENT_0_CONTENT">Plantilla de la web.</td></tr></table>
</div></td></tr>
</tbody></table>
"""


# Con la sesion de la web abierta las respuestas llegan dentro del hueco
# `CCLIST<id>` de su comentario: cada una es un `div` con el estilo de la web,
# el autor en un `<b>` y la fecha en un `<small>` al final, y **sin id propio**
# (solo las que uno mismo puede borrar llevan un `CCDEL<id>`; arrastrado tal
# cual de la web). Del hueco para abajo, el editor de respuestas (`CCEDIT`) que
# tambien hay que no confundir con una respuesta.
HTML_RESPUESTAS = """
<table><tbody>
<tr><td><div class="SEPC">Falkenberg</div></td></tr>
<tr><td><div id="COMMENT_72911" class="GLOBE2">
  <table><tr>
    <td id="COMMENT_72911_CONTENT" class="content">Buenas, no conocia esta serie.
    <small>(10/10/2026)</small></td>
    <td id="COMMENT_SCORE_72911" class="score"><span class="voto"> +4 </span></td>
  </tr></table>
  <div id="CCLIST72911" style="margin-top:10px;max-height:350px;">
    <div style="font-size:12px;border-bottom:1px dotted #aaa;color:#666;padding:4px 0px;">
    <img style="vertical-align:bottom;" class="NB" src="avatar.png" alt=""/>
    <b style="color:#555;">kahuna0k</b>: Efectivamente, la 2 y la 3
    desincronizadas (desde el 01/02/2026).<small style='color: #888888;'>
    <i>&nbsp;(10/10/2026)</i>
    </small>
    </div>
    <div style="font-size:12px;border-bottom:1px dotted #aaa;color:#666;padding:4px 0px;">
    <img style="vertical-align:bottom;" class="NB" src="avatar.png" alt=""/>
    <b style="color:#555;">lector</b>: Solucionado, volved a descargar.<small style='color: #888888;'>
    <i>&nbsp;(11/10/2026)</i>
    </small>
    <span id="CCDEL307678">
    <a href="" onclick="comcom_delete(307678,72911);return false;">borrar</a>
    </span>
    </div>
  </div>
  <div id="CCEDIT72911">
  <input type="button" value="Escribir respuesta" onclick="comcom_editclick(72911);"/>
  </div>
</div></td></tr>
</tbody></table>
"""

# El bloque de las estrellas de una ficha de la web (recortado): la nota de IMDb
# va pegada a las estrellas, detras de un `&nbsp;`, y las fichas sin nota de
# IMDb no traen ese bloque -- solo el de "Puntuacion usuarios", que pinta los
# votos de la web y no la nota.
HTML_FICHA = """
<div id="STARS_CONTAINER" class="STARS_CONTAINER2"><div class="SEP">
<small>Puntuación IMDB</small><br/>
<img style="border-width: 0" height="13" src="../images/star_full.svg"><img style="border-width: 0" height="13" src="../images/star_empty2.svg">&nbsp;7.4
</div>
<div class="SEP"><small>Puntuación usuarios</small><br/>
<img style="border-width: 0" height="13" src="../images/star_full.svg">&nbsp;9.9
</div></div>
"""
HTML_SIN_NOTA = """
<div id="STARS_CONTAINER" class="STARS_CONTAINER2"><div class="SEP">
<small>Puntuación usuarios</small><br/>Se necesitan 5 votos
<div>&nbsp;2&nbsp;votos</div>
</div></div>
"""


# Lo que contesta la web al login: **las dos versiones llevan `form_login`**
# (el que entra y el del avatar), asi que lo que distingue entrar de no entrar
# es el boton: `close_session` si entro, `login` si sigue fuera.
DENTRO = ('<form name="form_login" method="post" action="">'
          '<div class="SEPC">bot<br/>[bot]</div>'
          '<input type="hidden" name="close_session" value="Cerrar sesion"/>'
          '</form>')
FUERA = ('<form name="form_login" method="post" action="">'
         '<input name="username" type="text" value=""/>'
         '<input name="password" type="password" value=""/>'
         '<input type="hidden" name="login" value="Iniciar"/></form>')


class FalsoBot:
    def __init__(self):
        self.enviados = []

    async def send_message(self, **kwargs):
        self.enviados.append(kwargs)


class FalsaApp:
    def __init__(self):
        self.bot = FalsoBot()


def tabla_limpia() -> None:
    if os.path.exists(RUTA_BD):
        os.remove(RUTA_BD)
    almacen.iniciar()
    almacen.asegurar(1, "pruebas")


def comentario(ident, texto="hola", autor="alguien", votos=0, ficha=483,
               responde_a=""):
    return comentarios.Comentario(
        id=ident, title_id=ficha, autor=autor, fecha=date(2026, 5, 12),
        votos=votos, texto=texto, responde_a=responde_a)


async def probar():
    tabla_limpia()

    print("1) El parser parte el HTML de la web")
    lista = comentarios._leer(HTML, 483)
    revisar([c.id for c in lista] == [72911, 106792],
            f"dos comentarios y fuera la plantilla: {[c.id for c in lista]}")
    primero, segundo = lista
    revisar(primero.autor == "PacoVega" and segundo.autor == "andoniaa",
            f"cada autor es el suyo: {[c.autor for c in lista]}")
    revisar(primero.votos == 3 and segundo.votos == 14,
            f"votos leidos: {[c.votos for c in lista]}")
    revisar(segundo.fecha == date(2019, 3, 29)
            and segundo.fecha_texto == "29/03/2019",
            f"fecha de la web: {segundo.fecha_texto}")
    revisar(primero.texto.startswith("Un peliculon & de los")
            and "\nCon brillo." in primero.texto,
            f"texto llano, entidades y saltos: {primero.texto!r}")
    revisar("2015" not in primero.texto, "la fecha no se cuela en el texto")

    print("\n2) `pedir()` distingue 'sin comentarios' de 'la web no contesta'")
    original = comentarios.hispashare._pedir_sesion

    class FalsaRespuesta:
        def __init__(self, status_code, text):
            self.status_code = status_code
            self.text = text

    class FalsaSesion:
        def __init__(self, respuesta):
            self.respuesta = respuesta

        def get(self, *args, **kwargs):
            return self.respuesta

    def con_respuesta(respuesta):
        comentarios.hispashare._pedir_sesion = lambda: FalsaSesion(respuesta)

    try:
        con_respuesta(FalsaRespuesta(200, HTML))
        revisar(len(comentarios.pedir(483)) == 2,
                "con HTML bueno devuelve la lista")
        con_respuesta(FalsaRespuesta(200, "<p>No hay comentarios</p>"))
        revisar(comentarios.pedir(483) == [], "una ficha vacia devuelve []")
        for respuesta, queja in (
                (FalsaRespuesta(500, ""), "HTTP 500"),
                (FalsaRespuesta(200, "<html>login</html>"), "otra pagina")):
            con_respuesta(respuesta)
            try:
                comentarios.pedir(483)
                revisar(False, f"{queja} deberia lanzar ErrorComentarios")
            except comentarios.ErrorComentarios as error:
                revisar(bool(str(error)), f"{queja}: {error}")
    finally:
        comentarios.hispashare._pedir_sesion = original

    print("\n3) El aviso de formato no se come ni el recuento ni el HTML")
    filas = [{"autor": "a<i>b", "fecha": "2026-05-12", "votos": 4,
              "texto": "con <b>etiquetas</b>"} for _ in range(5)]
    texto = formato.comentarios_nuevos("Pulp Fiction (1994)", filas, 3)
    revisar("5 comentarios nuevos" in texto, "el titular cuenta los cinco")
    revisar("… y 2 más" in texto, "y dice cuantos no enseña")
    revisar("&lt;b&gt;etiquetas" in texto, "el texto va escapado")
    revisar(texto.count("a&lt;i&gt;b") == 3, "solo se enseñan tres")
    revisar("+4" in texto, "los votos van con signo")

    print("\n4) Seguir una ficha: la primera vuelta es silenciosa")
    tabla_limpia()
    revisar(bot.almacen.seguir(483, "Pulp Fiction (1994)"), "se sigue la ficha")
    revisar(not bot.almacen.seguir(483, "Pulp Fiction (1994)"),
            "seguir dos veces no da de alta dos veces")
    historico = [comentario(72911, "viejo uno"), comentario(106792, "viejo dos")]

    def devolver(lista):
        bot.comentarios.pedir = lambda title_id: list(lista)

    devolver(historico)
    resumen = await bot._sondear_comentarios(None, avisar=False)
    revisar(resumen["fichas"] == 1 and resumen["nuevos"] == 2,
            f"apunta los dos del historico: {resumen}")
    revisar(bot.almacen.comentarios_pendientes() == [],
            "y no deja ninguno por avisar")
    fila = bot.almacen.seguidas()[0]
    revisar(int(fila["comentario"]) == 106792,
            f"la linea base queda en el id mayor: {fila['comentario']}")
    revisar(int(fila["total"]) == 2, f"y estan guardados: {fila['total']}")

    print("\n5) Un comentario nuevo si avisa, y solo una vez")
    app = FalsaApp()
    devolver(historico + [comentario(149502, "recien salido", autor="Monchinho",
                                     votos=1)])
    resumen = await bot._sondear_comentarios(app, avisar=True)
    revisar(resumen["nuevos"] == 1 and resumen["avisos"] == 1,
            f"un nuevo y un aviso: {resumen}")
    revisar(len(app.bot.enviados) == 1, "un solo mensaje")
    enviado = app.bot.enviados[0]
    revisar(enviado.get("chat_id") == 1, f"al chat suscrito: {enviado.get('chat_id')}")
    revisar("1 comentario nuevo" in enviado.get("text", ""),
            "el texto lo anuncia")
    revisar("Monchinho" in enviado.get("text", ""), "y trae al autor")
    revisar("recien salido" in enviado.get("text", ""),
            "el cuerpo del comentario llega")
    devolver(historico + [comentario(149502, "recien salido", autor="Monchinho",
                                     votos=1)])
    otro = FalsaApp()
    resumen = await bot._sondear_comentarios(otro, avisar=True)
    revisar(resumen["nuevos"] == 0 and not otro.bot.enviados,
            "mirar otra vez lo mismo no repite el aviso")

    print("\n6) Una ficha que falla no se come la tanda ni la linea base")
    def fallar(title_id):
        raise comentarios.ErrorComentarios("la web no contesta")

    bot.comentarios.pedir = fallar
    antes = bot.almacen.seguidas()[0]["comentario"]
    # el aviso del fallo va al log del bot: aqui solo estorba
    logging.disable(logging.WARNING)
    try:
        resumen = await bot._sondear_comentarios(None, avisar=False)
    finally:
        logging.disable(logging.NOTSET)
    revisar(resumen["errores"] == 1, f"cuenta el fallo: {resumen}")
    revisar(bot.almacen.seguidas()[0]["comentario"] == antes,
            "la linea base se queda como estaba")

    print("\n7) Dejar de seguir tira lo que no se habia avisado")
    bot.comentarios.pedir = lambda title_id: [comentario(200001, "y este si",
                                                         autor="Otra")]
    bot.almacen.apuntar_comentarios(
        [comentario(200001, "y este si", autor="Otra")])
    revisar(len(bot.almacen.comentarios_pendientes()) == 1,
            "queda uno pendiente")
    revisar(bot.almacen.dejar_de_seguir(483), "se deja de seguir")
    revisar(not bot.almacen.sigue(483), "y ya no sigue")
    revisar(bot.almacen.comentarios_pendientes() == [],
            "lo pendiente se descarta")
    revisar(bot.almacen.seguidas() == [], "y la lista se queda vacia")
    revisar("No sigues ninguna ficha" in formato.seguidas([]),
            "que es lo que enseña /comentarios")

    print("\n8) La rotacion avanza aunque la ficha no tenga comentarios")
    tabla_limpia()
    fichas = (483, 484, 485)
    for title_id in fichas:
        almacen.seguir(title_id, f"Ficha {title_id}")
    # cada ficha con su fecha de chequeo, que es lo que ordena la rotacion
    for posicion, title_id in enumerate(fichas):
        with almacen.conectar() as conexion:
            conexion.execute(
                "UPDATE seguidas SET chequeo = ? WHERE title_id = ?",
                (datetime(2000, 1, posicion + 1, tzinfo=timezone.utc).isoformat(),
                 title_id))
    vistas = []

    def sin_comentarios(title_id):
        vistas.append(title_id)
        return []

    bot.comentarios.pedir = sin_comentarios
    tanda_antes = bot.COMENTARIOS_TANDA
    bot.COMENTARIOS_TANDA = 1
    try:
        for _ in fichas:
            await bot._sondear_comentarios(None, avisar=False)
    finally:
        bot.COMENTARIOS_TANDA = tanda_antes
    revisar(vistas == list(fichas),
            f"las tres van pasando por la tanda de una: {vistas}")
    revisar(all(int(fila["comentario"]) == 0
                for fila in almacen.seguidas()),
            "y sin historico la linea base se queda en cero")

    print("\n9) El boton de seguir cambia de estado y de etiqueta")
    tabla_limpia()

    class FalsoMensaje:
        def __init__(self):
            self.text = ""
            self.caption = ""
            self.photo = None
            self.chat_id = 7
            self.message_id = 99

    class FalsaConsulta:
        def __init__(self, datos):
            self.data = datos
            self.message = FalsoMensaje()
            self.from_user = types.SimpleNamespace(id=1)
            self.avisos = []
            self.teclado = None

        async def answer(self, texto=None, **kwargs):
            self.avisos.append(texto)

        async def edit_message_reply_markup(self, reply_markup=None):
            self.teclado = reply_markup

    def etiquetas(consulta):
        return [boton.text for fila in consulta.teclado.inline_keyboard
                for boton in fila]

    consulta = FalsaConsulta("c:on:483:-1")
    await bot.cb_seguir(types.SimpleNamespace(callback_query=consulta), None)
    revisar(almacen.sigue(483), "el boton deja la ficha en seguimiento")
    revisar("🔕 Dejar de seguir los comentarios" in etiquetas(consulta),
            f"y su etiqueta cambia sin reenviar nada: {etiquetas(consulta)}")
    revisar(any("aviso" in (texto or "").lower() for texto in consulta.avisos),
            f"y contesta al pulsar: {consulta.avisos}")

    otra = FalsaConsulta("c:off:483:-1")
    await bot.cb_seguir(types.SimpleNamespace(callback_query=otra), None)
    revisar(not almacen.sigue(483), "y otra vez la deja de seguir")
    revisar("👀 Seguir comentarios" in etiquetas(otra),
            f"con la etiqueta de antes: {etiquetas(otra)}")

    almacen.seguir(483, "Pulp Fiction (1994)")
    tope_antes = bot.COMENTARIOS_MAX
    bot.COMENTARIOS_MAX = 1
    try:
        tope = FalsaConsulta("c:on:484:-1")
        await bot.cb_seguir(types.SimpleNamespace(callback_query=tope), None)
    finally:
        bot.COMENTARIOS_MAX = tope_antes
    revisar(not almacen.sigue(484) and not tope.teclado
            and any("tope" in (texto or "") for texto in tope.avisos),
            f"con el tope puesto avisa y no sigue: {tope.avisos}")

    print("\n10) La cuenta de la web: entrar una vez y repetir si caduca")
    cuenta_antes = (comentarios.WEB_USUARIO, comentarios.WEB_CLAVE,
                    comentarios._dentro)

    class FalsaSesionLogin(FalsaSesion):
        """Sesion falsa que apunta el POST del login y sirve los GET en orden."""

        def __init__(self, tras_login, respuestas):
            self.tras_login = tras_login        # lo que devuelve el formulario
            self.respuestas = list(respuestas)
            self.posts = []
            self.gets = 0

        def post(self, url, data=None, timeout=None):
            self.posts.append((url, dict(data or {})))
            return FalsaRespuesta(200, self.tras_login)

        def get(self, *args, **kwargs):
            self.gets += 1
            if self.respuestas:
                return self.respuestas.pop(0)
            return FalsaRespuesta(200, HTML)

    def con_login(tras_login, respuestas):
        sesion = FalsaSesionLogin(tras_login, respuestas)
        comentarios.hispashare._pedir_sesion = lambda: sesion
        return sesion

    try:
        comentarios.WEB_USUARIO, comentarios.WEB_CLAVE = "bot", "clave"
        comentarios._dentro = None
        sesion = con_login(DENTRO, [FalsaRespuesta(200, HTML)])
        pedir_real(483)
        revisar(len(sesion.posts) == 1,
                f"entra una sola vez: {len(sesion.posts)}")
        revisar(sesion.posts[0][1] == {"username": "bot", "password": "clave",
                                       "login": "Iniciar"},
                f"con los campos del formulario: {sesion.posts[0][1]}")
        revisar(comentarios._dentro is True
                and comentarios.sesion_web() == "sesion de bot",
                f"y la sesion queda abierta: {comentarios.sesion_web()}")
        revisar("form_login" in DENTRO and comentarios._dentro is True,
                "con `form_login` en la pagina tambien: manda el boton")
        pedir_real(483)
        revisar(len(sesion.posts) == 1,
                "en la siguiente ficha ya no vuelve a entrar")

        comentarios._dentro = None
        sesion = con_login(FUERA, [FalsaRespuesta(200, HTML)])
        try:
            pedir_real(483)
            revisar(False, "con la clave mal deberia lanzar ErrorComentarios")
        except comentarios.ErrorComentarios as error:
            revisar("HISPASHARE_WEB_CLAVE" in str(error), f"clave mal: {error}")
        revisar(not sesion.gets, "y ni siquiera llega a pedir la ficha")

        comentarios._dentro = None
        sesion = con_login("<html>mantenimiento</html>",
                           [FalsaRespuesta(200, HTML)])
        try:
            pedir_real(483)
            revisar(False, "sin respuesta clara deberia lanzar error")
        except comentarios.ErrorComentarios as error:
            revisar("sesion" in str(error), f"login sin decir nada: {error}")
        revisar(not sesion.gets, "y tampoco pide la ficha")

        comentarios._dentro = True
        sesion = con_login(DENTRO, [FalsaRespuesta(200, FUERA),
                                    FalsaRespuesta(200, HTML)])
        leidos = pedir_real(483)
        revisar(sesion.gets == 2 and len(leidos) == 2,
                f"si la sesion caduco repite una vez: {sesion.gets} GET, "
                f"{len(leidos)} comentario(s)")

        comentarios.WEB_USUARIO = comentarios.WEB_CLAVE = ""
        comentarios._dentro = None
        sesion = con_login(HTML, [FalsaRespuesta(200, HTML)])
        pedir_real(483)
        revisar(not sesion.posts, "sin cuenta no se intenta el login")
        revisar("invitado" in comentarios.sesion_web(),
                f"y se dice en /comentarios: {comentarios.sesion_web()}")
    finally:
        comentarios.hispashare._pedir_sesion = original
        comentarios.pedir = pedir_real
        (comentarios.WEB_USUARIO, comentarios.WEB_CLAVE,
         comentarios._dentro) = cuenta_antes

    print("\n11) Las respuestas de la web: id fabricado, padre y aviso")
    revisar(all(not c.responde_a for c in comentarios._leer(HTML, 483)),
            "de invitado el hueco viene vacio: ni una respuesta")
    lista = comentarios._leer(HTML_RESPUESTAS, 483)
    revisar([c.id for c in lista] == [72911, 72911001, 72911002],
            f"el comentario y sus dos respuestas, con id sacado del padre: "
            f"{[c.id for c in lista]}")
    padre, primera, segunda = lista
    revisar(primera.autor == "kahuna0k" and segunda.autor == "lector",
            f"cada respuesta con su autor: {[primera.autor, segunda.autor]}")
    revisar(primera.responde_a == padre.autor == "Falkenberg",
            f"y a quien contesta: {primera.responde_a}")
    revisar(primera.texto.startswith("Efectivamente, la 2 y la 3")
            and "(10/10/2026)" not in primera.texto,
            f"texto llano y sin fecha: {primera.texto!r}")
    revisar(primera.fecha == date(2026, 10, 10)
            and segunda.fecha == date(2026, 10, 11),
            f"la fecha sale del `<small>`, no del texto (dd/mm/aaaa): "
            f"{primera.fecha_texto} / {segunda.fecha_texto}")
    revisar(segunda.texto.startswith("Solucionado")
            and "borrar" not in segunda.texto,
            f"la que se puede borrar entra igual, sin el trozo del borrar: "
            f"{segunda.texto!r}")
    revisar(padre.texto.startswith("Buenas, no conocia") and padre.votos == 4
            and not padre.responde_a,
            f"y el comentario de arriba se lee como siempre: {padre.texto!r}")

    tabla_limpia()
    almacen.seguir(483, "Black Clover (2017)")
    revisar(len(almacen.apuntar_comentarios(lista)) == 3,
            "se guardan las tres: el comentario y sus respuestas")
    pendientes = almacen.comentarios_pendientes()
    revisar([fila["responde_a"] for fila in pendientes]
            == ["", "Falkenberg", "Falkenberg"],
            f"con el autor del padre guardado: "
            f"{[fila['responde_a'] for fila in pendientes]}")
    aviso = formato.comentarios_nuevos("Black Clover (2017)", pendientes, 3)
    revisar("↳ respuesta a <b>Falkenberg</b>" in aviso,
            f"el aviso dice a quien contestan: {aviso!r}")
    revisar(aviso.count("↳") == 2, f"solo en las respuestas: {aviso!r}")
    tabla_limpia()

    aviso = formato.seguidas([], "invitado (solo cabeceras, sin respuestas)")
    revisar("Web: invitado" in aviso, "el modo de la web sale en /comentarios")


def probar_nota():
    """La nota de IMDb: la API la manda rota en algunas fichas, la web no.

    `imdb_score` viene en decimas (78 -> 7.8), pero en fichas como "La jaula" o
    "Mono malo" trae 22042 y 236585 (votos, no notas) y el aviso salia como
    "Serie (2204.2)". `hispashare._nota()` descarta ese valor y
    `comentarios.nota()` lee la buena de la ficha de la web, que en esas mismas
    fichas enseña 6.5 y 7.4. Sin red: la sesion se sustituye por una falsa.
    """
    print()
    print("13) La nota de IMDb: la API rota y la que enseña la ficha de la web")

    revisar(hispashare._nota(78) == (7.8, False),
            f"la API la manda en decimas: 78 -> {hispashare._nota(78)}")
    revisar(hispashare._nota(236585) == (None, True)
            and hispashare._nota(22042) == (None, True),
            "fuera de 1.0-10.0 no es una nota y viene marcado: "
            f"{hispashare._nota(236585)} / {hispashare._nota(22042)}")
    revisar(hispashare._nota(0) == (None, False)
            and hispashare._nota(None) == (None, False)
            and hispashare._nota("") == (None, False),
            "0 y vacio son 'sin nota', no un dato roto")
    revisar(hispashare._nota("vaya") == (None, True),
            "y un texto que no es numero tambien viene roto: "
            f"{hispashare._nota('vaya')}")

    def ficha(score):
        return hispashare._titulo({"id": 44751, "imdb_score": score,
                                   "type": "series", "releases": [],
                                   "title": "La jaula (Temporada 1-2)"})

    gancho = hispashare.NOTA_WEB
    try:
        hispashare.NOTA_WEB = None          # sin gancho (comprobar.py, consola)
        revisar(ficha(74).nota == 7.4,
                f"la nota buena sale tal cual: {ficha(74).nota}")
        revisar(ficha(22042).nota is None
                and formato.tipo_texto(ficha(22042)) == "Serie",
                f"el valor roto se queda sin nota: "
                f"{formato.tipo_texto(ficha(22042))!r}")

        preguntas = []
        hispashare.NOTA_WEB = lambda ident: preguntas.append(ident) or 6.5
        revisar(ficha(22042).nota == 6.5 and preguntas == [44751],
                f"si la API la trae rota se pregunta a la web por su id: "
                f"{preguntas}")
        preguntas.clear()
        revisar(ficha(74).nota == 7.4 and not preguntas,
                "con la nota buena no se pregunta nada")
        revisar(ficha(0).nota is None and not preguntas,
                "ni con una ficha que no tiene nota (la web tampoco la tiene)")
    finally:
        hispashare.NOTA_WEB = gancho

    revisar(hispashare.NOTA_WEB is comentarios.nota,
            "el bot le pone a hispashare el lector de la web por el gancho")

    revisar(comentarios._nota_de(HTML_FICHA) == 7.4,
            f"la nota sale de 'Puntuacion IMDB': "
            f"{comentarios._nota_de(HTML_FICHA)}")
    revisar(comentarios._nota_de(HTML_FICHA) != 9.9,
            "y no de las estrellas de 'Puntuacion usuarios', que van detras")
    revisar(comentarios._nota_de(HTML_SIN_NOTA) is None,
            "una ficha sin nota de IMDb se queda sin nota")


    class Respuesta:
        def __init__(self, texto, status_code=200):
            self.text = texto
            self.status_code = status_code

    class FalsaFicha:
        """Sesion falsa: sirve las paginas de la web en el orden que se le diga."""

        def __init__(self, respuestas=None, tras_login=DENTRO):
            self.respuestas = list(respuestas or [])
            self.tras_login = tras_login
            self.gets = []
            self.posts = 0

        def get(self, url, **kwargs):
            self.gets.append(url)
            if self.respuestas:
                return self.respuestas.pop(0)
            return Respuesta(HTML_FICHA)

        def post(self, url, data=None, timeout=None):
            self.posts += 1
            return Respuesta(self.tras_login)

    cuenta = (comentarios.WEB_USUARIO, comentarios.WEB_CLAVE,
              comentarios._dentro)
    pedir_sesion = comentarios.hispashare._pedir_sesion
    try:
        comentarios._NOTAS.clear()
        comentarios.WEB_USUARIO = comentarios.WEB_CLAVE = ""
        comentarios._dentro = None
        sesion = FalsaFicha()
        comentarios.hispashare._pedir_sesion = lambda: sesion
        revisar(comentarios.nota(44036) is None and not sesion.gets,
                "sin cuenta de la web ni se intenta: el invitado solo ve el login")

        comentarios.WEB_USUARIO, comentarios.WEB_CLAVE = "bot", "clave"
        comentarios._dentro = True
        sesion = FalsaFicha()
        comentarios.hispashare._pedir_sesion = lambda: sesion
        revisar(comentarios.nota(44036) == 7.4,
                f"con sesion se lee la nota de la ficha: "
                f"{comentarios.nota(44036)}")
        revisar(len(sesion.gets) == 1 and sesion.gets[0].endswith("id=44036"),
                f"y se pide la ficha de ese id: {sesion.gets}")
        comentarios.nota(44036)
        revisar(len(sesion.gets) == 1, "la segunda vez sale de la cache")

        sesion = FalsaFicha([Respuesta(HTML_SIN_NOTA)])
        comentarios.hispashare._pedir_sesion = lambda: sesion
        revisar(comentarios.nota(999) is None and len(sesion.gets) == 1,
                "una ficha sin nota de IMDb se queda en None")
        comentarios.nota(999)
        revisar(len(sesion.gets) == 1,
                "y el None tambien se recuerda: no se vuelve a pedir")

        comentarios._dentro = True
        sesion = FalsaFicha([Respuesta(FUERA), Respuesta(HTML_FICHA)])
        comentarios.hispashare._pedir_sesion = lambda: sesion
        revisar(comentarios.nota(555) == 7.4 and sesion.posts == 1
                and len(sesion.gets) == 2,
                f"si la sesion caduco se entra y se repite: {len(sesion.gets)} "
                f"GET, {sesion.posts} POST")

        class FalsaRota(FalsaFicha):
            def get(self, url, **kwargs):
                raise RuntimeError("la web no contesta")

        sesion = FalsaRota()
        comentarios.hispashare._pedir_sesion = lambda: sesion
        revisar(comentarios.nota(777) is None and 777 not in comentarios._NOTAS,
                "si la web falla: None y sin recordarlo, que se reintenta luego")
    finally:
        comentarios.hispashare._pedir_sesion = pedir_sesion
        comentarios._NOTAS.clear()
        (comentarios.WEB_USUARIO, comentarios.WEB_CLAVE,
         comentarios._dentro) = cuenta



def probar_nombre():
    """El nombre de la ficha en el aviso: con el año, pero sin repetirlo.

    `seguidas.nombre` se guarda ya compuesto (`Black Clover (2017)`), asi que
    pegarlo otra vez daba `Black Clover (2017) (2017)` en el aviso de verdad.
    La rama de la base puede traer un titulo que si lleva el año dentro, como
    `Scrubs (2026) (Temporadas 1-2)`.
    """
    print()
    print("12) El nombre de la ficha en el aviso (sin el año dos veces)")

    def nombre(ficha, anyo):
        return bot._ficha_del_aviso({"ficha": ficha, "anyo": anyo})

    revisar(nombre("Black Clover (2017)", 2017) == "Black Clover (2017)",
            f"el que ya lo lleva se queda igual: {nombre('Black Clover (2017)', 2017)!r}")
    revisar(nombre("Fantasmas (Reino Unido) (2019)", 2019)
            == "Fantasmas (Reino Unido) (2019)",
            "aunque el nombre acabe en otro parentesis")
    revisar(nombre("Black Clover (Temporada 1)", 2017)
            == "Black Clover (Temporada 1) (2017)",
            "si el titulo de la base no lo lleva, se añade")
    revisar(nombre("Scrubs (2026) (Temporadas 1-2)", 2026)
            == "Scrubs (2026) (Temporadas 1-2)",
            "y no se cuela por ir en medio")
    revisar(nombre("", 2017) == "" and nombre("Solo el nombre", None)
            == "Solo el nombre", "sin nombre o sin año, tal cual")
    revisar(bot._con_anyo("Blade Runner 2049", 2017)
            == "Blade Runner 2049 (2017)",
            "un numero parecido no cuenta como año")


async def principal():
    await probar()
    probar_nombre()
    probar_nota()


asyncio.run(principal())
if os.path.exists(RUTA_BD):
    os.remove(RUTA_BD)
print()
if fallos:
    print(f"FALLOS ({len(fallos)})")
    sys.exit(1)
print("Todo OK")


