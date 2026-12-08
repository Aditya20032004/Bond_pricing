# High-Precision Bond Pricing Engine
# Base image pinned to the exact CPython patch used by the local venv (3.10.22).
FROM python:3.10.22-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src

# All dependencies pinned with == in requirements.txt.
# quantlib==1.44 is a TEST-ONLY oracle; src/ never imports it.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY tests/ ./tests/
COPY Makefile README.md SUBMISSION.md AI_AUDIT_LOG.md pyproject.toml ./

# One command in the container: docker run bond-engine
# (deps already installed above; no venv needed in-container)
CMD ["python", "-m", "yubi_bond.cli"]
