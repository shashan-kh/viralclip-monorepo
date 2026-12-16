FROM python:3.11-slim

# ffmpeg: audio/video work. nodejs: JS runtime yt-dlp needs for YouTube.
# fonts: bold Latin title font plus Noto for Kannada/Hindi captions.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg nodejs ca-certificates fonts-dejavu-core fonts-noto-core && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Everything the app writes lives under /app/data (a volume), so jobs, clips,
# caches and downloaded Whisper models survive container rebuilds.
ENV STREAMCLIPS_HOME=/app/data/streamclips \
    HOME=/app/data/home \
    PYTHONUNBUFFERED=1

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
