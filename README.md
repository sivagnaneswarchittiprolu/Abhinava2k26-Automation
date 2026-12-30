# ABHINAVA 2K26 — Attendance Portal

[![CI](https://github.com/sivagnaneswarchittiprolu/Abhinava2k26-Automation/actions/workflows/ci.yml/badge.svg)](https://github.com/sivagnaneswarchittiprolu/Abhinava2k26-Automation/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![AWS](https://img.shields.io/badge/AWS-EC2%20%7C%20CloudFormation%20%7C%20S3-FF9900?logo=amazonwebservices&logoColor=white)
![HTTPS](https://img.shields.io/badge/TLS-Caddy%202%20(Let's%20Encrypt)-1F88C0)
[![Live Portal](https://img.shields.io/badge/Live-iste.vishnu.edu.in%2FAttendance-4A0E1B)](https://iste.vishnu.edu.in/Attendance)

**Live Portal:** [https://iste.vishnu.edu.in/Attendance](https://iste.vishnu.edu.in/Attendance)

Attendance and event-operations portal for **ABHINAVA 2K26** (Quiz + Hackathon, **28–31 December 2026**), organized by the **ISTE Student Chapter, Vishnu Institute of Technology, Bhimavaram**.

Built with a zero-framework Python HTTP backend, single-file responsive web frontend (with offline-capable QR scanning and WebP-optimized assets), SQLite in WAL mode, Docker Compose, automatic HTTPS via Caddy, and AWS CloudFormation infrastructure.

---

## Architecture

```mermaid
flowchart LR
    U["Students / Volunteers / Admins<br/>(Mobile & Desktop)"] -->|HTTPS :443| C["Caddy 2<br/>(Auto Let's Encrypt TLS)"]
    C -->|HTTP :8727 internal| P["portal.py<br/>(Python 3.13, non-root)"]
    P --> DB[("SQLite (WAL)<br/>Encrypted gp3 EBS")]
    B["backup-sqlite.sh<br/>(cron every 30 min)"] -.->|Online .backup| DB
    B -.->|gzip + local / optional S3| S3[("Encrypted Backups<br/>EBS / Private S3")]
```

- **Backend:** [portal.py](portal.py) — Python `ThreadingHTTPServer`, `scrypt` password hashing, `SHA-256` hashed sessions, server-side IST window validation, PII masking, SQLite WAL with uniqueness constraints, formula-safe 5-sheet Excel export, ETag-cached static assets, QR & PDF generation.
- **Frontend:** [index.html](index.html) — Single-file responsive SPA using vendored `jsQR.js` (no external CDN dependencies, strict CSP) and WebP brand assets with PNG fallbacks.
- **Reverse Proxy:** [Caddyfile](Caddyfile) — Automatic Let's Encrypt HTTPS, `zstd`/`gzip` compression, request-size limit (`3 MB`), `Server`/`Via` header stripping, and verified `X-Forwarded-For` forwarding.
- **Infrastructure:** [deploy/aws-ec2.yaml](deploy/aws-ec2.yaml) — Single `t3.small` Ubuntu 24.04 EC2 instance (IMDSv2, encrypted 20 GB `gp3` EBS, Elastic IP, ports `80`/`443` only, private versioned SSE-S3 backup bucket).

---

## Attendance Schedule (IST)

| Round | Date | Window (IST) |
|---|---|---|
| **01** | 28 Dec 2026 | 08:00 AM – 10:00 AM |
| **02** | 28 Dec 2026 | 01:20 PM – 02:20 PM |
| **03** | 29 Dec 2026 | 08:00 AM – 10:00 AM |
| **04** | 29 Dec 2026 | 01:20 PM – 02:20 PM |
| **05** | 30 Dec 2026 | 08:00 AM – 10:00 AM |
| **06** | 30 Dec 2026 | 02:00 PM – 03:00 PM |
| **07** | 30 Dec 2026 | 09:00 PM – 10:30 PM |

- **Closing Ceremony:** 31 Dec 2026, 11:00 AM – 12:00 PM IST *(no attendance window and no checkout).*
- Closing times are exclusive and enforced server-side in IST (`UTC+05:30`).
- Admins can also manually open a round, pause/close attendance, or return to the automatic IST schedule from **Session control**.

---

## Features by Role

### Student
- Sign in with **Unstop email** and **exact team name** (case and internal spaces respected) — or a custom password if set by an admin.
- Profile summary showing name, roll number (when present), Unstop email, and team.
- Round-specific **QR code** and **6-character manual fallback code** with one-tap copy and live countdown timer.
- **My Team** status showing each teammate's check-in state for the active round (without exposing teammates' emails or codes).
- **Attendance History** across all 7 rounds with dates, IST windows, status pills, and exact check-in timestamps.
- **Evaluation Leaderboard** (when toggled visible by admins) showing 4-round (`R1`–`R4`) tie-aware rankings with other teams anonymized as irreversible `Team-XXXX` aliases and the signed-in student's own team highlighted.
- **Feedback Form** (`1–5` star rating, category, message) and **Help Message Box** (private support thread per student with topic, message, and admin reply status).
- Mobile-friendly **5-tab bottom navigation** and two clickable emergency contact links (`tel:`).

### Volunteer
- Sign in with individual email and password (self-service password change signs out other sessions).
- **Camera QR scanner** (`jsQR.js`, front/rear camera toggle) that stays active with an inline warning and cooldown on invalid QRs, plus **manual 6-character code** entry.
- Two-step **identity confirmation modal** with duplicate-scan detection and attribution (`marked_at`, `marked_by`). Unmasked student identity is returned only on valid QR/code lookup.
- **My Check-in History** with round selector tabs (`R1`–`R7`) showing personal scan counts per round, including between windows.
- Live **Round Check-ins** overview with search, team/status filters, and Students / Teams views (auto-sync every 12 seconds), with **server-side PII masking** (masked name, email, roll number, and `Team-XXXX` alias).

### Admin *(includes all Volunteer capabilities)*
- **Session control:** Switch between automatic IST schedule, manual **Open round**, **Pause / Close**, or **create additional attendance sessions** (custom label, IST date/start/end, optional immediate open, automatic QR/6-char pass generation for every student, and safe removal of empty latest custom rounds).
- **KPI Overview:** Live tiles for Total Students, Total Teams, Present (% progress bar), and Pending counts, plus round-wise chips (`R1`–`R7`).
- **Manage accounts (tabbed):**
  - **Students:** Manual student addition (optional custom password; defaults to exact team name), bulk `.csv`/`.xlsx` import (up to 1,000 rows, atomic rollback, optional `Password` column), and per-student password reset (`custom`, `auto-generated`, or reset to `team name`).
  - **Volunteers & Admins:** Create volunteer or admin accounts (optional custom password or auto-generated one-time credential modal), rename, reset passwords, and disable/enable volunteer accounts with instant session revocation.
- **Evaluation scores (`R1`–`R4`):** Enter, update, or clear decimal scores (`0–1000`) per team with optional notes, tie-aware ranking (`1, 1, 3`), and a **show/hide leaderboard** toggle for students.
- **Feedback & Help Inbox:** Review participant ratings/feedback (with average rating summary) and reply to, resolve, or reopen student help messages.
- **Attendance corrections:** Adjust any started or manually opened round with a mandatory reason (`3–300` chars). Viewable in the **in-page Correction History table** and exported to Excel.
- **Excel export (`Attendance.xlsx`):** Five sheets (`Attendance IST`, `Corrections`, `Evaluation Scores`, `Feedback`, and `Help Messages`), protected against spreadsheet formula injection (`data_type='s'`).
- **Emergency contacts:** Configure Contact 1 and Contact 2 displayed across all roles.

### Excluded Scope
Food coupons, profile photos, room/table allocation, check-out, live announcements, and certificate verification QR codes are intentionally excluded.

---

## Security & Reliability

- **Password hashing & timing mitigation:** `scrypt` (`n=16384, r=8, p=1`) with per-user 16-byte salt and `hmac.compare_digest`. Hashing runs outside the global mutex so concurrent logins don't stall on a single thread, and unknown emails still run a dummy `scrypt` check to equalize response timing and prevent email enumeration.
- **Session security:** 12-hour `HttpOnly`, `SameSite=Strict` cookies (`Secure` + HSTS when `HTTPS_ONLY=1`), session tokens stored **SHA-256 hashed at rest** in SQLite (`hash_token()`), `X-Portal` + `Origin` CSRF validation, and strict CSP/security headers (`nosniff`, `DENY` framing, `no-referrer`, `camera=(self)`).
- **Privacy & PII minimization:**
  - Unauthenticated `/state` returns only `{demo, now, slots, r}` (never exposing internal override mode or admin state).
  - Student leaderboard anonymizes all other teams with irreversible **HMAC-SHA256 `Team-XXXX` aliases** (key stored in `config.alias_key`).
  - Volunteer `/state` rows mask student name, email, roll number, and team server-side; unmasked identity is returned only on valid QR/code `/lookup`.
  - Server fingerprint headers (`Server`, `Via`) are stripped by both `portal.py` and Caddy.
- **Performance & asset caching:** Brand images are served as optimized WebP (`logo.webp` `6.4 KB`, `banner.webp` `151 KB`) with compressed PNG fallbacks (`logo.png` `62 KB`, `banner.png` `626 KB`). Static assets (`/logo.*`, `/banner.*`, `/jsQR.js`) use in-memory caching with `ETag`/`304 Not Modified` and `Cache-Control: public, max-age=86400, stale-while-revalidate=604800`, while `/` and all API, QR, and PDF responses remain `no-store`.
- **Persistent login throttling:** SQLite-backed limits per `(email, ip)`, per `email`, and per `ip` (tuned higher in production via `THROTTLE_IP_PER_MIN=300` for shared campus Wi-Fi NAT).
- **Audit logging:** Auth events (`auth_log`) and attendance corrections (`corrections`) never record plaintext passwords.
- **Duplicate prevention:** Database-level `PRIMARY KEY (uid, r)` with `insert or ignore`.
- **Input & import safety:** Atomic transaction rollback on invalid roster rows, clean `400` errors on malformed UTF-8 CSV or corrupt `.xlsx` files, and Excel formula-injection protection.
- **Product tradeoff note:** Using the shared team name as the default student password is a confirmed product requirement for event convenience. Admins can assign individual passwords per student manually or via the optional `Password` column during import. Volunteers should visually verify student identity before confirming check-in.

---

## Quick Start

### 1. Run locally with Docker Compose
```bash
docker compose up -d --build
```
Open `http://127.0.0.1:8727/`. The first admin password is printed once in the container logs:
```bash
docker compose logs portal | grep "SAVE FIRST LOGIN NOW"
```

### 2. Run in production with automatic HTTPS (Caddy)
```bash
DOMAIN=your-subdomain.example.com \
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```
For EC2 deployment without a custom domain yet, point `DOMAIN` to `<ip-with-dashes>.sslip.io` for an immediate Let's Encrypt certificate. Full AWS provisioning and backup instructions are in [deploy/DEPLOY.md](deploy/DEPLOY.md).

### 3. Windows local launcher (legacy prototype mode)
- `Start Demo.cmd` — isolated practice database (`127.0.0.1:8726`)
- `Start Event.cmd` — event database (`127.0.0.1:8727`)
- Admin CLI recovery: `python portal.py --reset-admin <admin-email>`

> **Note:** On Linux/Docker, always set `SKIP_VENDOR_LIB=1` (already configured in [Dockerfile](Dockerfile)) so clean native Linux wheels from [requirements.txt](requirements.txt) are installed instead of the vendored `lib/` directory.

---

## Testing

The test suite covers **22 cases**: auth/roles, login throttling, origin & security headers, HTTPS cookie mode, Cloudflare IP validation, roster import rollback, concurrent duplicate check-ins, manual session control, custom attendance session creation/removal, manual student creation & password resets, custom staff/admin creation, 4-round evaluation scores & masked leaderboard, feedback & help box workflows, PII masking & token hashing, corrections audit, formula-safe Excel export, certificate release, and all IST schedule boundaries.

```bash
docker build -t abhinava-portal:local .
docker run --rm -v "$(pwd)/tests:/app/tests:ro" abhinava-portal:local \
  python -m unittest discover -s /app/tests -v
```

---

## CI / CD (GitHub Actions)

| Workflow | Trigger | Purpose |
|---|---|---|
| [.github/workflows/ci.yml](.github/workflows/ci.yml) | Push / PR to `main` | Checks Python syntax, inline JS syntax, Compose configs, builds Docker image, and runs all 22 unit tests inside the container. |
| [.github/workflows/deploy.yml](.github/workflows/deploy.yml) | Manual (`workflow_dispatch`, requires typing `DEPLOY`) | Takes an online SQLite backup on EC2, uploads the app tarball via temporary SSH + EC2 Instance Connect (revoked on exit), and rebuilds/restarts `portal` without disturbing Caddy or `/opt/abhinava/data`. |

To enable the manual deploy workflow, configure GitHub OIDC and add:
- **Secret:** `AWS_DEPLOY_ROLE_ARN`
- **Variables:** `AWS_REGION`, `EC2_INSTANCE_ID`, `EC2_AZ`, `EC2_PUBLIC_IP`, `EC2_SG_ID`

---

## Repository Structure

```text
.
├── .github/workflows/
│   ├── ci.yml                 # Automated syntax, Compose, Docker & test CI
│   └── deploy.yml             # Manual OIDC + EC2 Instance Connect deploy
├── deploy/
│   ├── aws-ec2.yaml           # CloudFormation template (EC2, EIP, SG, S3)
│   ├── backup-sqlite.sh       # Online SQLite WAL backup + optional S3 upload
│   └── DEPLOY.md              # Step-by-step AWS deployment guide
├── tests/
│   ├── test_portal.py         # 22 unit & integration tests
│   └── load_check.py          # Loopback burst check script
├── Caddyfile                  # Reverse proxy & automatic Let's Encrypt TLS
├── Dockerfile                 # Python 3.13-slim production image (non-root)
├── docker-compose.yml         # Local Docker Compose setup
├── docker-compose.prod.yml    # Production overlay with Caddy & campus NAT tuning
├── index.html                 # Single-file responsive frontend SPA
├── jsQR.js                    # Offline QR decoding library (+ jsQR-LICENSE)
├── logo.webp / logo.png       # Optimized ABHINAVA 2K26 logo (WebP + PNG fallback)
├── banner.webp / banner.png   # Optimized ABHINAVA 2K26 banner (WebP + PNG fallback)
├── portal.py                  # HTTP server, auth, DB, exports & API
├── requirements.txt           # Linux/Docker Python dependencies
└── Roster-template.csv        # Sample roster import header
```

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `HOST` | `127.0.0.1` | Bind address (`0.0.0.0` in Docker). |
| `PORT` | `8727` (`8726` demo) | HTTP listen port. |
| `ABH_DATA` | `%LOCALAPPDATA%\Abhinava26` | Directory storing `event.sqlite` (`/data` in Docker). |
| `SKIP_VENDOR_LIB` | `0` | Set `1` in Docker/Linux to use installed wheels. |
| `HTTPS_ONLY` | `0` | Set `1` behind TLS proxy for `Secure` cookies and HSTS. |
| `TRUST_PROXY` | `0` | Set `1` behind Caddy (overwrites `X-Forwarded-For`) or `cloudflare` (`CF-Connecting-IP`). |
| `CERT_FONT` | *(auto-detected)* | Path to serif TTF font for PDF certificate generation. |
| `THROTTLE_IP_PER_MIN` | `50` (`300` in prod) | Failed login threshold per IP per minute. |
| `THROTTLE_ACCT_PER_5MIN` | `30` | Failed login threshold per email per 5 minutes. |
| `THROTTLE_AI_PER_MIN` | `10` | Failed login threshold per `(email, ip)` per minute. |

---

## Confidentiality Notice

Never commit real student rosters, `event.sqlite` files, exported `.xlsx`/`.pdf` documents, `.env` files, SSH keys, or generated passwords. `.gitignore` and `.dockerignore` exclude these by default.

---

**Maintained by:** ISTE Student Chapter · Vishnu Institute of Technology, Bhimavaram
