# High-Precision Bond Pricing Engine
# Base image pinned to the exact CPython patch used by the local venv (3.10.22).
FROM python:3.10.22-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src

# Runtime dependencies only (llvmlite/numba/numpy), all pinned with ==.
# The QuantLib oracle lives in requirements-dev.txt (TEST-ONLY per
# CONVENTIONS.md rule 6) and is not part of this image.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# The `make run` pipeline (generate -> price -> self-checks -> report) needs
# only the src/ package; run.py creates out/ itself, but /app/out is created
# here explicitly (STEP C1 decision). No web app in this image.
COPY src/ ./src/
RUN mkdir -p /app/out

# One command in the container: the same pipeline as `make run`
# (python -m yubi_bond.run) with PYTHONPATH=/app/src set above.
CMD ["python", "-m", "yubi_bond.run"]