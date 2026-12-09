# Derleme bağlamı depo köküdür (docker-compose.yml: context: .)
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
# Yüz kontrol modelleri (ticari kullanıma açık lisanslı, ~39 MB, sha256 ile doğrulanır)
COPY scripts/get_face_models.sh /tmp/
RUN bash /tmp/get_face_models.sh /srv/models
COPY api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY api/app ./app
COPY character ./character
COPY kaggle ./kaggle
ENV CHARACTER_DIR=/srv/character FACE_MODEL_DIR=/srv/models MEDIA_DIR=/srv/data/media \
    KAGGLE_RUNNER=/srv/kaggle/runner.py MUSIC_DIR=/srv/character/music
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
