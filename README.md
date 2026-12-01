<p align="center">
  <img src="assets/banner.svg" alt="containeer: tells you when a Docker container is new, missing or keeps crashing" width="720">
</p>

Tells you on Telegram when a Docker container is **new**, **missing** or **keeps crashing**. It checks on a schedule (every 4 hours by default) and only sends a message when something changed since the last check. No changes, no message.

```
containeer · myserver
Changes since 2026-12-01 08:00

➕ New (1)
• paperless-db (postgres:16)

➖ Missing (1)
• old-nginx (nginx:1.27)

🔁 Crash loop (1)
• worker: 5 crashes since 2026-12-01 09:12, last 2026-12-01 09:41 (exit code 1)
```

## Quick start

Create a `compose.yml`:

```yaml
services:
  containeer:
    image: ghcr.io/foorschtbar/containeer:latest
    container_name: containeer
    restart: unless-stopped
    env_file: .env
    security_opt:
      - no-new-privileges:true
    volumes:
      # See "Security" below: ":ro" does not make the socket read-only.
      - /var/run/docker.sock:/var/run/docker.sock:ro
      - ./data:/data
```

Create a `.env` from [.env.example](.env.example) and set at least `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Then:

```bash
docker compose up -d
docker compose logs -f
```

The image `ghcr.io/foorschtbar/containeer` is built for amd64, arm64 and armv7. To build it yourself, clone this repository and use `build: .` instead of `image:`.

The first start saves the current container list and sends one message with the number of containers. From then on you only hear about changes.

To test your Telegram settings without waiting for the schedule:

```bash
docker compose run --rm containeer test             # sends a test message
docker compose run --rm containeer check --dry-run  # shows what a check would send, saves nothing
```

## What it reports

| Event | Default | Meaning |
|---|---|---|
| `NOTIFY_NEW` | on | A container exists that was not there at the last check |
| `NOTIFY_MISSING` | on | A container that was there is gone (removed, not just stopped) |
| `NOTIFY_CRASH_LOOP` | on | A container crashed `CRASH_LOOP_COUNT` times within `CRASH_LOOP_WINDOW` |
| `NOTIFY_STOPPED` | off | A container stopped (or paused), or runs again |
| `NOTIFY_HEALTH` | off | A healthcheck turned unhealthy, or healthy again |
| `NOTIFY_IMAGE` | off | A container now uses a different image |

Every change is reported once.

Containers are matched **by name**. If Compose recreates `web` after an update, `web` is still there and nothing is reported (use `NOTIFY_IMAGE` if you want to hear about new images).

### What counts as a crash

A container that exits **on its own with a non-zero exit code** (including being killed by the out-of-memory killer). These do **not** count:

- `docker stop`, `docker restart`, `docker kill`, and what Compose does when it recreates a container
- a clean exit with code 0

So debugging a container with a few manual restarts never triggers a crash loop.

Crashes are recorded live from the Docker event stream, not only at check time, so the time window works independently of the check interval. A loop is reported at the next check. While it keeps going you are not reminded again. If the container stays quiet for longer than `CRASH_LOOP_WINDOW` and starts crashing again, that is a new loop and is reported again.

## Configuration

Everything is configured with environment variables, see [.env.example](.env.example).

| Variable | Default | |
|---|---|---|
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | | Required. Create a bot with @BotFather |
| `CHECK_CRON` | `0 */4 * * *` | 5-field cron expression, evaluated in `TZ` |
| `TZ` | `UTC` | Timezone for the schedule and for times in messages |
| `NOTIFY_*` | see above | `true` / `false` |
| `CRASH_LOOP_COUNT` | `3` | At least 2 |
| `CRASH_LOOP_WINDOW` | `1h` | `90s`, `30m`, `1h`, `2d` |
| `IGNORE_CONTAINERS` | | Comma-separated name patterns, e.g. `tmp-*,build?` |
| `HOST_NAME` | Docker host name | Shown in messages |
| `STATE_PATH` | `/data/state.json` | |

To exclude a single container, give it the label `containeer.ignore=true`.

**Short-lived containers.** A container that exists during one check and is gone at the next one (a `docker run --rm` job, a container started by cron) is reported as new and then as missing. Exclude those by name pattern or label.

## How it works, and its limits

- A check lists all containers (running or not) and compares the names with the list saved at the last check. The saved list only moves forward **after** the message was delivered. If Telegram is unreachable, nothing is lost and the same changes are sent at the next check.
- The state (container list, crash log) is a small JSON file in `/data`, written atomically. Keep that volume, otherwise containeer starts over with a new baseline after every recreate.
- If containeer itself was not running, containers that came and went in that time are never seen. Crashes during that time are caught up from Docker's event history on start, as far as the daemon still has it (best effort).
- Turning a category on later does not dump old changes on you. Only changes after that point are reported.
- Long messages are split to fit Telegram's size limit.

## Security: the Docker socket

containeer only reads from Docker, but access to the Docker socket is effectively root access to the host. Mounting it `:ro` does **not** make the API read-only. If that matters to you, put a socket proxy in front of it that only allows reading, and point containeer at it with the standard Docker variables (`DOCKER_HOST`, and `DOCKER_TLS_VERIFY` / `DOCKER_CERT_PATH` for TLS).

The bot token is never written to the log, including in error messages.

### Behind a socket proxy

containeer needs exactly these Docker API calls, all read-only:

| Call | Used for |
|---|---|
| `GET /_ping` | connection check at start |
| `GET /version` | API version negotiation |
| `GET /containers/json` | the container list (with `all=1`) |
| `GET /events` | crash detection |
| `GET /info` | host name in messages. Optional: if it is denied, set `HOST_NAME` |

Example with [sockguard](https://hub.docker.com/r/codeswhat/sockguard), which authenticates clients by certificate. Create a client certificate with the common name `containeer`, add it to `common_names`, and give it this profile in `sockguard.yaml`:

```yaml
clients:
  client_certificate_profiles:
    - profile: containeer
      common_names: [containeer]
  profiles:
    - name: containeer
      rules:
        - match: { method: GET, path: "/_ping" }
          action: allow
        - match: { method: GET, path: "/version" }
          action: allow
        - match: { method: GET, path: "/info" }
          action: allow
        - match: { method: GET, path: "/containers/json" }
          action: allow
        - match: { method: GET, path: "/events" }
          action: allow
        - match: { method: "*", path: "/**" }
          action: deny
```

Put the client's `ca.pem`, `cert.pem` and `key.pem` into `./certs` and use this `compose.yml` instead of the one above:

```yaml
services:
  containeer:
    image: ghcr.io/foorschtbar/containeer:latest
    container_name: containeer
    restart: unless-stopped
    env_file: .env
    read_only: true
    security_opt:
      - no-new-privileges:true
    environment:
      - DOCKER_HOST=tcp://sockguard:2376
      - DOCKER_TLS_VERIFY=1
      - DOCKER_CERT_PATH=/certs
    volumes:
      - ./certs:/certs:ro
      - ./data:/data
    networks:
      - default # a way out, to reach api.telegram.org
      - sockguard

networks:
  sockguard:
    external: true
```

If your proxy network is `internal` (no way out), as in this example, keep the `default` network so that containeer can still reach Telegram.

## Development

```bash
docker run --rm -v "$PWD":/src:ro -w /tmp python:3.12-slim sh -c \
  'cp -r /src /work && cd /work && pip install -q -r requirements-dev.txt && python -m pytest -q'
```

The tests need no Docker daemon and no network.

Code layout (in `app/`): `detect.py` compares container lists and finds crash loops (pure functions), `docker_source.py` talks to the daemon, `state.py` stores the state, `notify.py` sends messages (add other channels there), `service.py` ties it together.

### Logo and assets

`assets/` holds the logo (`logo.svg`, `logo-round.svg`, `logo.png`), the README banner and `telegram-avatar.png` for the bot's profile picture (set it with `/setuserpic` in @BotFather). They are generated by `scripts/make_assets.py`, see the header of that file for the command.

## License

[MIT](LICENSE.md)
