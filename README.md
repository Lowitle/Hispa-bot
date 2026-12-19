# Hispa-bot

Bot de Telegram que vigila **hispashare.org** y avisa de lo nuevo —fichas,
episodios y releases— con la ficha lista para leer (portada, nota de IMDb,
releases con códecs e idiomas) y un botón para pedirla a **Radarr** o
**Sonarr**, con su menú de descargas al lado.

- **Cuesta una petición por pasada**: se pide `/titles` con `corte = marcador`
  y se compara lo que llega con lo que ya hay en la base. El cupo (250/hora) es
  el mismo que comparten mularr y su indexer.
- **Avisa solo de lo que no ha visto**, y por fichero: compara los hashes eD2K
  de las releases, así que reordenar releases en la web no repite avisos.
- **Sin servidor**: todo el estado es un SQLite (`datos/hispabot.db`).
- **Comentarios**: se sigue una ficha con un botón y avisa de las respuestas
  nuevas (se leen de la web, no gastan cupo de la API).
- Corre igual en Windows, Linux o un NAS, a pelo o en **Docker**.

## Arranque rápido

Necesita Python 3.11+ (probado con 3.12), el token de @BotFather y el de la
API de Hispashare (`https://www.hispashare.org/token/`).

```bash
pip install -r requirements.txt
cp .env.example .env        # y rellena TELEGRAM_BOT_TOKEN y HISPASHARE_API_TOKEN
python comprobar.py         # diagnóstico: dice qué falta
python bot.py --preview 3   # ver cómo queda un aviso, sin mandar nada
python bot.py               # arrancar
```

En Windows, `arrancar.bat` hace el diagnóstico y arranca el bot. La primera vez
la base está vacía: siembra en silencio y solo avisa de `SEMILLA_NOTIFICAR`
títulos (3 por defecto).

## En Docker

```bash
cp .env.example .env        # los tokens no entran en la imagen: los pasa compose
docker compose up -d --build
docker compose logs -f
```

El estado queda en `./datos` (`hispabot.db`) y `restart: unless-stopped` lo
levanta solo cuando arranca Docker o si se cae. No abre ningún puerto.

## Documentación

Todo lo demás —cada variable del `.env`, los comandos del bot, cómo se navega
por la ficha, los botones y la «caza» de la release exacta, los comentarios, las
pruebas y los problemas típicos— está en **[LEEME.md](LEEME.md)**.

## Licencia

GNU General Public License v3.0 — ver **[LICENSE](LICENSE)**.
