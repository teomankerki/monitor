FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md ./
COPY monitor ./monitor

RUN pip install --no-cache-dir .

# Serve the dashboard (which also runs the check loop + Telegram alerting in-process).
# Bind 0.0.0.0 inside the container; the compose file publishes the port to the host's
# loopback only. Put a TLS reverse proxy in front before exposing it to the internet.
EXPOSE 8080
CMD ["vps-monitor-web", "--config", "/app/config.yaml", "--host", "0.0.0.0"]
