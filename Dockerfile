# Test environment for safe_thermostat.
# Home Assistant's pytest plugin imports fcntl and needs a POSIX system, so tests run in Linux.
# The repo is bind-mounted at /workspace by the qbuild test entry, so code edits need no rebuild.
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# build-essential: lru-dict (a Home Assistant dependency) has no wheel for this Python and is compiled.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Pin test dependencies to Home Assistant 2026.3.3 using core's own constraints file.
RUN curl -fsSL https://raw.githubusercontent.com/home-assistant/core/2026.3.3/homeassistant/package_constraints.txt \
        -o /tmp/package_constraints.txt \
    && pip install --no-cache-dir -c /tmp/package_constraints.txt \
        "homeassistant==2026.3.3" \
        "pytest-homeassistant-custom-component==0.13.319" \
        pytest \
    && rm /tmp/package_constraints.txt

WORKDIR /workspace

# Keep the container alive; tests are started with `docker exec`.
CMD ["sleep", "infinity"]
