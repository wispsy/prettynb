FROM python:3.14.7-slim-bookworm@sha256:82bc3c539b8813ada9d68c63b40158fa002f7f33de9bf3312a3dfdc0620dff56

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY apps/web/requirements.lock /app/requirements.lock
RUN python -m pip install --require-hashes --only-binary=:all: -r requirements.lock
COPY apps/web/requirements-storage-build.lock apps/web/requirements-storage.lock /app/
RUN python -m pip install --require-hashes --only-binary=:all: -r requirements-storage-build.lock \
    && python -m pip install --require-hashes --no-build-isolation -r requirements-storage.lock

COPY pyproject.toml LICENSE /app/
COPY docs/prettynb.md /app/docs/prettynb.md
COPY src /app/src
RUN python -m pip install --no-deps --no-build-isolation . && python -m pip check

COPY apps/web/pyproject.toml apps/web/MANIFEST.in apps/web/README.md apps/web/LICENSE apps/web/__init__.py apps/web/launch.py apps/web/worker.py /app/web/
COPY apps/web/api /app/web/api
COPY apps/web/views /app/web/views
COPY apps/web/templates/shared /app/web/templates/shared
COPY apps/web/templates/home /app/web/templates/home
COPY apps/web/static /app/web/static
COPY apps/web/main.py apps/web/expose_web.py apps/web/native_requests.py apps/web/native_publishing.py apps/web/native_routes.py apps/web/native_assets.py apps/web/web_errors.py apps/web/web_templates.py apps/web/web_routing.py apps/web/web_hosts.py apps/web/web_reference.py apps/web/openapi.json apps/web/assets.py apps/web/web_config.py apps/web/install_assets.py apps/web/web-settings.json /app/web/
COPY apps/web/container/start.py apps/web/container/healthcheck.py /app/web/container/
RUN python -m pip install --no-deps --no-build-isolation /app/web \
    && python -m pip check \
    && python -m prettynb_web.install_assets --check

ARG PRETTYNB_REVISION
RUN python -c 'import os,re; revision=os.environ["PRETTYNB_REVISION"]; assert re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision); open("/app/revision", "w").write(revision+"\n")'
LABEL org.opencontainers.image.source="https://github.com/wispsy/prettynb" \
      org.opencontainers.image.revision=$PRETTYNB_REVISION

RUN groupadd --gid 10001 notebook && useradd --uid 10001 --gid 10001 --no-create-home notebook \
    && install -d -o 10001 -g 10001 -m 0700 /var/lib/prettynb
USER 10001:10001
WORKDIR /app/web
ENV PRETTYNB_DATA_DIR=/var/lib/prettynb PRETTYNB_ASSET_MODE=local PRETTYNB_PORT=8000 PRETTYNB_WORKERS=4
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=3 CMD ["python", "/app/web/container/healthcheck.py"]
ENTRYPOINT ["python", "/app/web/container/start.py"]
