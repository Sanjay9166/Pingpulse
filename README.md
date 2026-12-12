# PingPulse

![PingPulse dashboard](Dashboard.png)
A small uptime monitor. Add a URL, and PingPulse checks it on a schedule, stores response times in a database, shows a live dashboard, and sends an alert (Telegram or webhook) when the site goes down or recovers.

Built with **Python, Flask, SQLite and vanilla JavaScript**. Ready to deploy with Docker on AWS EC2.

## Features

- Add and remove monitors from a dashboard or through a REST API
- Background scheduler checks each monitor at its own interval (10 s to 1 hour) using a thread pool
- Tracks status code, response time and errors for every check
- Dashboard shows state, 24-hour uptime, average response time and a bar of the last 40 checks
- **Flap protection:** a monitor is marked DOWN only after 2 failed checks in a row, so one network blip does not trigger an alert
- Alerts only on state changes (DOWN and RECOVERED), never on every failed check
- **SSRF protection:** URLs that point to localhost or private networks are rejected unless `ALLOW_PRIVATE_HOSTS=true`
- Input validation with consistent JSON error responses
- 16 automated tests (pytest)

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open http://localhost:5000.

## Run tests

```bash
python -m pytest -q
```

## Run with Docker

```bash
docker build -t pingpulse .
docker run -p 5000:5000 -v pingpulse-data:/data -e PINGPULSE_DB=/data/pingpulse.db pingpulse
```

## Deploy on AWS EC2 (Ubuntu)

1. Launch an EC2 instance and open port 5000 (or 80 behind a reverse proxy) in the security group.
2. Install Docker: `sudo apt update && sudo apt install -y docker.io`
3. Clone this repo, then build and run the container as shown above (add `-d --restart unless-stopped`).
4. Visit `http://<your-ec2-public-ip>:5000`.

## Alerts

Copy `.env.example` to `.env` and fill in any of these:

| Variable | Purpose |
| --- | --- |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Send alerts to a Telegram chat |
| `ALERT_WEBHOOK_URL` | POST `{"text": "..."}` to a Slack/Discord-style webhook |
| `ALLOW_PRIVATE_HOSTS` | Allow monitoring localhost/private URLs (default `false`) |
| `PINGPULSE_DB` | SQLite file path (default `pingpulse.db`) |

With nothing set, alerts are written to the application log.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/monitors` | List monitors with 24h uptime, average response time, recent results |
| POST | `/api/monitors` | Create a monitor |
| DELETE | `/api/monitors/<id>` | Delete a monitor and its history |
| GET | `/api/monitors/<id>/checks?limit=50` | Check history, newest first |
| POST | `/api/monitors/<id>/check` | Run a check immediately |
| GET | `/health` | Service health |

Create example:

```json
POST /api/monitors
{ "name": "My portfolio", "url": "https://example.com", "interval_seconds": 60, "expected_status": 200 }
```

## Project structure

```
pingpulse/
├── app.py            # Flask app, routes, validation
├── checker.py        # HTTP checks, state logic, background scheduler
├── alerts.py         # Telegram and webhook alerts
├── db.py             # SQLite schema and connection helper
├── templates/index.html   # Dashboard
├── tests/test_app.py
├── wsgi.py, Dockerfile, requirements.txt, .env.example
```

## Design decisions

- **SQLite** keeps setup to zero. The `db.py` layer is small, so switching to MySQL or PostgreSQL only means changing that module and the SQL dialect.
- **One gunicorn worker** in the Dockerfile, because the scheduler thread must run only once. For several workers, move the scheduler into its own process.
- **In-flight tracking** stops a slow site from being checked twice at the same time.

## Possible next steps

- User login and per-user monitors
- Response-time charts and incident history page
- Keyword and SSL-expiry checks
- MySQL backend
