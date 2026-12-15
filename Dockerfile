# One image, used by every process of the prototype (API now, scoring worker later).
# The process is chosen by the command, so staging runs exactly what was tested.
# イメージは1つで、試作の全プロセスが使う（今は API、あとで採点ワーカー）。
# どのプロセスになるかはコマンドで決まるので、ステージングではテストしたものがそのまま動く。

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
# Dependencies first: this layer is rebuilt only when the lock file changes.
# 依存ライブラリを先に入れる。このレイヤーは lock ファイルが変わったときだけ作り直される。
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-default-groups --no-install-project
COPY src ./src
RUN uv sync --frozen --no-default-groups --no-editable

# The seed image (`docker build --target seed`): the application plus what makes the demo data, the
# data generator and the simulated analysts. It runs once in a deployment to fill an empty database
# (scripts/seed_demo.py) and is not what serves requests. It carries no data and no secret.
# seed のイメージ（`docker build --target seed`）: アプリに、デモ用のデータを作るもの（データの生成と、
# 模擬のアナリスト）を足したもの。配備先で1回だけ動かして、空のデータベースを満たす
# （scripts/seed_demo.py）。リクエストに応えるイメージではない。データもシークレットも入っていない。
FROM build AS seed-build
RUN uv sync --frozen --no-default-groups --group data --no-editable

FROM python:3.12-slim AS seed
# Tesseract reads the text of scanned images (evidence that arrives as a photo or a scan). Without it
# an image is registered as unreadable.
# Tesseract は、スキャン画像の文字を読む（写真やスキャンで届く evidence）。なければ、画像は「読めない」として
# 登録される。
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --system --uid 10001 --no-create-home app
WORKDIR /app
COPY --from=seed-build /app/.venv /app/.venv
COPY datagen ./datagen
COPY training ./training
COPY scripts ./scripts
# The user has no home directory; libraries that keep a cache (the embedding model) get /tmp for it.
# このユーザーにはホームディレクトリがない。キャッシュを持つライブラリ（embedding のモデル）には、/tmp を使わせる。
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONPATH=/app HOME=/tmp HF_HOME=/tmp/huggingface
USER app
CMD ["python", "-m", "scripts.seed_demo"]

FROM python:3.12-slim
# Run as an unprivileged user.
# 権限のないユーザーで動かす。
# Tesseract reads the text of scanned images (evidence that arrives as a photo or a scan). Without it
# an image is registered as unreadable.
# Tesseract は、スキャン画像の文字を読む（写真やスキャンで届く evidence）。なければ、画像は「読めない」として
# 登録される。
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --system --uid 10001 --no-create-home app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
# The manifest of the release this image is (written by CI after every gate has passed). A process
# started from the image compares itself with it and does not start when they differ. An image
# built by hand has no manifest, and no check.
# このイメージがどのリリースかを表す一覧（CI が、すべてのゲートを通ったあとに書く）。イメージから起動した
# プロセスは、自分を一覧と比べ、違っていれば起動しない。手でビルドしたイメージには一覧がなく、確認もしない。
ARG RELEASE_MANIFEST=""
COPY release-manifest.jso[n] /app/
# The user has no home directory; libraries that keep a cache (the embedding model) get /tmp for it.
# このユーザーにはホームディレクトリがない。キャッシュを持つライブラリ（embedding のモデル）には、/tmp を使わせる。
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 RELEASE_MANIFEST=${RELEASE_MANIFEST} \
    HOME=/tmp HF_HOME=/tmp/huggingface
USER app
EXPOSE 8000
CMD ["uvicorn", "riskcopilot.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
