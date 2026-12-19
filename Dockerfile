# Hispa-bot en Docker: un solo proceso, el estado (SQLite) en el volumen
# /app/datos y el log por stdout (se ve con `docker compose logs`).
# El .env NO va dentro de la imagen: lo pasa docker-compose con env_file.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Europe/Madrid

WORKDIR /app

# primero las dependencias: la capa se reutiliza mientras no cambie requirements.txt
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# el código (ver .dockerignore: fuera .env, datos/, pruebas/ y los scripts _*)
COPY *.py ./

# usuario sin privilegios; la base vive en /app/datos, que es un volumen
RUN useradd --system --uid 1000 --home-dir /app --shell /usr/sbin/nologin bot \
 && mkdir -p /app/datos \
 && chown -R bot:bot /app
USER bot

VOLUME ["/app/datos"]

CMD ["python", "bot.py"]
