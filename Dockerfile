# The official Python image, from AWS's public mirror of Docker Hub's official
# images: the same image, but GitHub's builds don't depend on Docker Hub's
# sign-in, which kept failing with "401 Unauthorized".
FROM public.ecr.aws/docker/library/python:3.12-slim

# Links the published image to its GitHub repo (shown on the package page)
LABEL org.opencontainers.image.source="https://github.com/guptohkl/discord-bot" \
      org.opencontainers.image.description="Discord music bot: YouTube playback, song/album recognition, YouTube Music autoplay"

# Install ffmpeg and build dependencies
RUN apt-get update && \
    apt-get install -y \
    ffmpeg \
    gcc \
    g++ \
    python3-dev \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Copy requirements and install dependencies (dev = pytest, so the tests can run in the container)
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-dev.txt

# Copy application files and tests (unraid/ too: the tests check the template)
COPY *.py pytest.ini start.sh ./
COPY tests ./tests
COPY unraid ./unraid

# Upgrade yt-dlp / ytmusicapi, then run the bot (see start.sh)
CMD ["sh", "start.sh"]
