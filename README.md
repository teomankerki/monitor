# VPS Docker Monitor

A small Python agent for monitoring VPS health and Docker containers. It sends Telegram
alerts when something breaks (and optional recovery notifications when it comes back), and
serves a password-protected single-page dashboard showing live server and project status.

This repository is designed to be public. Real Telegram tokens, chat IDs, the dashboard
password, server-specific config, and runtime state are ignored by git.

## What It Checks

- CPU, memory, disk usage, and 1-minute load per CPU
- Docker API availability
- Expected Docker containers that must exist
- Container status, including stopped, restarting, and unhealthy containers
- Alert state changes, so Telegram is not spammed every interval for the same issue

## Dashboard

`vps-monitor-web` runs the check loop, the Telegram alerting, and a web dashboard in a
single process. The dashboard is a single page behind a shared-password login:

- A summary banner (all-normal vs. number failing)
- **Server**: CPU, memory, disk, and load
- **Projects**: one row per Docker container with its status and health
- Auto-refreshes on an interval; no data leaves your server except the Telegram alerts

It binds to `127.0.0.1` by default — put a TLS reverse proxy in front before exposing it.
See [Security](#security).

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
cp config.example.yaml config.yaml
cp .env.example .env
```

Edit `config.yaml`:

```yaml
server_name: "vps-production-1"

checks:
  docker:
    expected_containers:
      - "nginx"
      - "postgres"
```

Edit `.env`:

```bash
TELEGRAM_BOT_TOKEN=123456:your-real-token
TELEGRAM_CHAT_ID=123456789

# Dashboard login + cookie signing key
MONITOR_PASSWORD=pick-a-strong-password
MONITOR_SECRET_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
```

Run a one-off check without sending Telegram messages:

```bash
vps-monitor --config config.yaml --once --no-alerts
```

Run the dashboard (this also runs the checks and Telegram alerting):

```bash
vps-monitor-web --config config.yaml
# then open http://127.0.0.1:8080
```

Run headless (alerts only, no dashboard):

```bash
vps-monitor --config config.yaml
```

## Telegram Setup

1. Open Telegram and message `@BotFather`.
2. Create a bot with `/newbot`.
3. Copy the bot token into `.env`.
4. Start a chat with your bot, or add it to a group.
5. Find the chat ID, for example by calling:

```bash
curl "https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates"
```

Put the chat ID in `.env`.

## Configuration

Use `config.example.yaml` as the template. Keep your real `config.yaml` private.

Important fields:

- `server_name`: included in every alert so you know which VPS is affected.
- `interval_seconds`: how often checks run in continuous mode.
- `state_file`: stores previous OK/FAIL states to prevent repeated alerts.
- `checks.host.disk_paths`: paths to check, usually `/`.
- `checks.docker.expected_containers`: containers that must exist.
- `checks.docker.ignore_containers`: containers to skip.
- `web.enabled`: turn the dashboard on or off.
- `web.host` / `web.port`: where the dashboard binds (default `127.0.0.1:8080`).
- `web.cookie_secure`: set `true` once you serve the dashboard over HTTPS.
- `web.session_ttl_seconds`: how long a login stays valid.

The dashboard password and cookie-signing key are read from the environment
(`MONITOR_PASSWORD`, `MONITOR_SECRET_KEY`), not from `config.yaml`, so they stay out of
any committed file.

### Running without a config file

`config.yaml` is optional. If it is missing, the app starts on built-in defaults — handy
for platforms like Coolify where mounting a file is awkward. A few key fields can then be
set via environment variables instead:

- `MONITOR_SERVER_NAME` — name shown in alerts and the dashboard
- `MONITOR_EXPECTED_CONTAINERS` — comma-separated containers that must exist (e.g. `nginx,postgres`)
- `MONITOR_IGNORE_CONTAINERS` — comma-separated containers to skip

## Deploy With systemd

On the VPS:

```bash
sudo mkdir -p /opt/vps-docker-monitor
sudo cp -R . /opt/vps-docker-monitor
cd /opt/vps-docker-monitor
python3 -m venv .venv
.venv/bin/pip install .
sudo cp deploy/systemd.service /etc/systemd/system/vps-docker-monitor.service
sudo systemctl daemon-reload
sudo systemctl enable --now vps-docker-monitor
```

Check logs:

```bash
sudo journalctl -u vps-docker-monitor -f
```

## Deploy With Docker Compose

```bash
cp config.example.yaml config.yaml
cp .env.example .env
chmod 600 .env
touch state.json
docker compose -f deploy/docker-compose.yml up -d --build
```

The compose setup runs a read-only `docker-socket-proxy` and points the monitor at it
via `DOCKER_HOST`, so the root-equivalent Docker socket is never mounted into the monitor
container itself. See the [Security](#security) section for why this matters.

## Development

```bash
pip install -e ".[dev]"
pytest
```

## Public Repo Safety

The following files are intentionally ignored:

- `.env`
- `config.yaml`
- `state.json`
- logs and Python build/cache output

Commit only `.env.example` and `config.example.yaml`.

## Security

The agent makes outbound HTTPS calls to Telegram, reads the local Docker socket, and —
when the dashboard is enabled — serves an authenticated web page. The main risks are the
Docker socket, the bot token, and the dashboard's inbound surface.

### Lock down the dashboard

The dashboard is the only inbound surface, so treat it carefully:

- **Set a strong `MONITOR_PASSWORD`.** The app fails to start if it is unset, so there is
  no accidentally-open dashboard. Logins are checked in constant time and rate-limited.
- **Set a long random `MONITOR_SECRET_KEY`** (`python -c "import secrets; print(secrets.token_urlsafe(32))"`).
  It signs the session cookie; if it is unset, an ephemeral key is generated and every
  session is dropped on restart.
- **Keep it bound to loopback and terminate TLS in front of it.** The default bind is
  `127.0.0.1`, and the Compose file publishes only to `127.0.0.1:8080`. Put nginx/Caddy
  in front to serve HTTPS, then set `web.cookie_secure: true` so the cookie is TLS-only.
  Never expose plain HTTP to the internet — the password would travel in cleartext.
- Session cookies are `HttpOnly` + `SameSite=Lax`, and responses carry a strict
  Content-Security-Policy and anti-framing headers. The dashboard never returns secrets,
  only check results.

Example Caddy reverse proxy (automatic HTTPS):

```
monitor.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

### The Docker socket is root-equivalent

Granting access to `/var/run/docker.sock` lets the holder create privileged containers,
mount the host filesystem, and become root on the host. A `:ro` mount only makes the
*socket file* read-only on disk — it does **not** make the Docker API read-only. Treat
socket access as equivalent to giving the holder root on your server.

The Docker Compose deployment therefore never mounts the socket into the monitor.
Instead it runs `tecnativa/docker-socket-proxy` with only the container-read endpoints
enabled (`CONTAINERS=1`, `POST=0` — every write/exec endpoint denied) and points the
monitor at it via `DOCKER_HOST=tcp://docker-socket-proxy:2375`. The proxy listens only
on the internal compose network; do not publish its port to the host.

If you deploy with **systemd** instead of Compose, the agent talks to the local socket
directly, so it must run as root or as a user in the `docker` group (root-equivalent).
There is no proxy in that path — keep the host itself well secured, or front the socket
with your own proxy and set `DOCKER_HOST` in `.env`.

### Protect the bot token

- The token in `.env` is a secret that can send messages as your bot. Keep `.env`
  out of git (it already is) and `chmod 600 .env` on the server.
- The application redacts the token from any log output, so request failures won't
  leak it into `journalctl`/stdout.

### Run with least privilege

- The Docker Compose template drops all Linux capabilities, sets
  `no-new-privileges`, uses a read-only root filesystem, and caps memory/PIDs.
- The systemd unit ships with sandboxing directives (`ProtectSystem=strict`,
  `NoNewPrivileges`, an empty `CapabilityBoundingSet`, etc.). To run it as a
  non-root user, create a dedicated account, add it to the `docker` group, and
  uncomment the `User=`/`Group=` lines in `deploy/systemd.service`.
- Only the host metrics and containers you actually want to watch need to be in
  scope; the monitor never executes commands from config or alerts.
