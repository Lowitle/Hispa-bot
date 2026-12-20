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

## Despliegue en un minuto (sin clonar nada)

La imagen ya está hecha y publicada en GHCR: `ghcr.io/lowitle/hispa-bot:latest`
(amd64 y arm64; la construye GitHub Actions en cada push a `master`). Se
despliega pegando este bloque en la UI de Docker y rellenando los dos tokens:

| Dónde | Cómo |
| --- | --- |
| **Portainer** | Stacks → Add stack → **Web editor** → pegar → *Deploy stack* |
| **Synology Container Manager** | Proyecto → **Crear** → pegar → *Siguiente* → *Hecho* |
| **Dockge** | **+** → Compose → pegar → *Deploy* |

```yaml
services:
  hispabot:
    image: ghcr.io/lowitle/hispa-bot:latest
    container_name: hispabot
    restart: unless-stopped
    environment:
      TZ: Europe/Madrid
      TELEGRAM_BOT_TOKEN: ""     # @BotFather (obligatorio)
      TELEGRAM_CHAT_ID: ""       # opcional: chat del aviso "bot conectado"
      HISPASHARE_API_TOKEN: ""   # https://www.hispashare.org/token/ (obligatorio)
      # Radarr / Sonarr (opcional: sin clave, los botones no salen)
      # RADARR_URL: http://192.168.1.10:7878
      # RADARR_API_KEY: ""
      # SONARR_URL: http://192.168.1.10:8989
      # SONARR_API_KEY: ""
    volumes:
      - hispabot_datos:/app/datos
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"

volumes:
  hispabot_datos:
```

Es el mismo bloque que [`docker-compose.stack.yml`](docker-compose.stack.yml).
La base (`hispabot.db`) queda en el volumen `hispabot_datos`: Docker pone los
permisos bien en cualquier NAS. Si prefieres una carpeta tuya, cambia la línea
por `./datos:/app/datos` y dale el usuario 1000 (`chown -R 1000:1000 datos`).
El resto de opciones —cada cuánto mira, Radarr/Sonarr, cuenta de la web— se
añaden como líneas `environment:` con el mismo nombre que en
[`.env.example`](.env.example). No abre ningún puerto: Telegram va por salida.

## En Docker desde el repo

```bash
cp .env.example .env           # los tokens no entran en la imagen: los pasa compose
docker compose up -d --build   # construye en local (o `docker compose pull` para la de GHCR)
docker compose logs -f
```

Igual que el stack, pero con todas las variables del `.env` (`env_file`) y la
base en `./datos` (`hispabot.db`). `restart: unless-stopped` lo levanta solo
cuando arranca Docker o si se cae.

## A pelo, con Python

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

## Documentación

Todo lo demás —cada variable del `.env`, los comandos del bot, cómo se navega
por la ficha, los botones y la «caza» de la release exacta, los comentarios, las
pruebas y los problemas típicos— está en **[LEEME.md](LEEME.md)**.

## Licencia

GNU General Public License v3.0 — ver **[LICENSE](LICENSE)**.
