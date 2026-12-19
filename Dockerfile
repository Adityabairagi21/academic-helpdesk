FROM python:3.12-slim@sha256:0f59c3b79279cf86522808185036a94dea807d1588f3c954763aeb2b380e15d6 AS build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential pkg-config default-libmysqlclient-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
ARG REQUIREMENTS=base
# Only this file, so a change in one lock file does not rebuild every image.
COPY requirements/${REQUIREMENTS}.txt requirements/
# The cache stays on the build computer and is not part of the image.
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m venv /venv && /venv/bin/pip install --require-hashes -r requirements/${REQUIREMENTS}.txt

FROM python:3.12-slim@sha256:0f59c3b79279cf86522808185036a94dea807d1588f3c954763aeb2b380e15d6
RUN apt-get update && apt-get install -y --no-install-recommends libmariadb3 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home app \
    && install -d -o app -g app /data/media /data/static
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=build /venv /venv
WORKDIR /app
COPY . .
USER app
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]
