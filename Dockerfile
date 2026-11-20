# Nookling in one container. The home's data lives in the /data volume; the image holds only the program.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1

WORKDIR /app

# What some parts of the home use from the computer (设置 → 环境, lively.md, 111): a browser for its pictures
# (looking at rooms and people), ffmpeg for watching videos, and CJK fonts so Chinese shows in the pictures.
RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium ffmpeg fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

# Dependencies first, so changing the code does not reinstall them.
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev

# Not root: the program only needs its own data folder.
RUN useradd --create-home --uid 1000 nookling \
    && mkdir /data \
    && chown nookling:nookling /data
USER nookling

ENV NOOKLING_HOME=/data \
    PATH="/app/.venv/bin:$PATH" \
    PHONE_BROWSER=/usr/bin/chromium \
    NOOKLING_NO_SANDBOX=1
VOLUME /data
EXPOSE 8790

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8790/api/health', timeout=4)"

# Inside the container it listens on every address; docker-compose.yml decides who can reach it.
CMD ["nookling", "--host", "0.0.0.0", "--no-browser"]
