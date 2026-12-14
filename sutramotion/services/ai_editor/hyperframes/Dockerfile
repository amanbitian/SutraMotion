FROM node:24.16.0-bookworm-slim@sha256:2c87ef9bd3c6a3bd4b472b4bec2ce9d16354b0c574f736c476489d09f560a203
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-liberation \
    ca-certificates libasound2 libatk-bridge2.0-0 libatk1.0-0 libcups2 libdbus-1-3 \
    libdrm2 libgbm1 libglib2.0-0 libgtk-3-0 libnspr4 libnss3 libx11-6 libxcb1 \
    libxcomposite1 libxdamage1 libxext6 libxfixes3 libxkbcommon0 libxrandr2 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/sutramotion
RUN apt-get update && apt-get install -y --no-install-recommends unzip && rm -rf /var/lib/apt/lists/*
ENV PUPPETEER_CACHE_DIR=/opt/chrome
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts && npm exec --offline -- puppeteer browsers install chrome-headless-shell@155.0.8059.39 \
    && find /opt/chrome -name chrome-headless-shell -type f -exec ln -s {} /usr/local/bin/hf-chromium \; \
    && /usr/local/bin/hf-chromium --version \
    && mkdir /out && touch /out/progress /out/result.mp4 /out/result.mov /out/result.png
COPY runner.mjs .
RUN printf '#!/bin/sh\nexec /usr/bin/ffmpeg -filter_threads 1 -filter_complex_threads 1 -threads 1 "$@"\n' \
    > /usr/local/bin/ffmpeg && chmod 755 /usr/local/bin/ffmpeg
ENV PRODUCER_HEADLESS_SHELL_PATH=/usr/local/bin/hf-chromium HOME=/tmp TMPDIR=/tmp
USER 1000:1000
ENTRYPOINT ["node", "/opt/sutramotion/runner.mjs"]
