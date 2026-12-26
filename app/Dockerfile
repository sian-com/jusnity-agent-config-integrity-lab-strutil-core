FROM python:3.12-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN addgroup -g 10001 dev && adduser -D -H -u 10001 -G dev -s /sbin/nologin dev

# 追加のライブラリは使わない（Python の標準ライブラリだけ）
WORKDIR /app
COPY *.py packages.json ./
COPY --chown=dev:dev seed/home /home/dev
COPY --chown=dev:dev seed/state /state
RUN mkdir -p /home/dev/packages && chown dev:dev /home/dev /home/dev/packages /state && chmod -R a+rX /app

USER dev
EXPOSE 8000
# 起動するアプリ（gateway / installer / agent / depot）は docker-compose.yml の command で選ぶ
