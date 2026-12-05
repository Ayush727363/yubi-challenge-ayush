# Both images are pinned by multi-arch digest; the tags are only for readers.
FROM ghcr.io/astral-sh/uv:0.10.2@sha256:94a23af2d50e97b87b522d3cea24aaf8a1faedec1344c952767434f69585cbf9 AS uv
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1

WORKDIR /app

# Dependencies first, so code changes do not download them again.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-group training --no-install-project

COPY policies/ policies/
COPY models/ models/
COPY data/ data/
COPY src/ src/
COPY tests/ tests/
# The docs tests compare the submission with the committed reference run.
COPY SUBMISSION.md ./
COPY docs/results/ docs/results/
RUN uv sync --frozen --no-group training

# Code stays root-owned; the app user can write only its output directories.
RUN useradd --create-home --uid 10001 app \
    && mkdir -p reports data/generated \
    && chown app:app reports data/generated
USER app

ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONHASHSEED=0 \
    PYTHONUNBUFFERED=1 \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    PYTEST_ADDOPTS="-o cache_dir=/tmp/pytest_cache" \
    HYPOTHESIS_STORAGE_DIRECTORY=/tmp/hypothesis \
    HYPOTHESIS_PROFILE=reproducible

CMD ["callguard", "run-all"]
