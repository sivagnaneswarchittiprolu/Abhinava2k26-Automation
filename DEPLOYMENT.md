# Deployment readiness

## Current status

**Not ready for public deployment.** The app is a Windows local prototype. It listens on `127.0.0.1`, stores the event database under `%LOCALAPPDATA%\Abhinava26`, and has no hosting target, domain, TLS proxy, backup job, or monitoring configured. Keep the event server private until the gates below are complete.

## What is in place

- Separate demo and event SQLite databases.
- Staff and student role checks on API operations.
- Persistent login throttling, password hashing, session cookies, origin checks, and request size limits.
- Per-student, per-round check-in codes and a database uniqueness constraint preventing duplicate attendance.
- Corrections recorded with admin and timestamp, plus an Excel corrections sheet.
- New response headers for framing, content types, referrers, browser permissions, and a same-origin content policy.
- The local test suite covers 17 cases, including concurrent duplicate scans, roster import rollback, login roles, HTTPS cookie mode, Cloudflare client-IP handling, certificate release, two contacts, formula-safe Excel export, and every schedule edge.

## Local burst check

`python tests/load_check.py 300` uses disposable SQLite data and loopback only. On the development machine, 300 simultaneous student-state requests completed with 0 failures (p50 0.144 s, p95 0.196 s). A burst of 300 simultaneous unique attendance marks across four volunteer sessions completed with 0 failures (p50 0.184 s, p95 3.433 s), and all 300 records were unique.

This is an encouraging local result for 300 simultaneous test clients, not a production capacity guarantee. It does not include the selected host, HTTPS proxy, mobile networks, camera scanning, or real event data.

## Cloudflare hosting paths

The current app cannot be uploaded unchanged as a Cloudflare Worker. It uses `ThreadingHTTPServer`, a local SQLite file, and Pillow. Cloudflare Python Workers run on Pyodide; `threading` is not functional there and their filesystem is ephemeral. A Workers + D1 version would need the API/backend, database access, QR generation, and certificate/export paths ported and tested. D1 is Cloudflare's relational storage service for Workers.

Cloudflare Containers can run a Linux image, but their disk is ephemeral by default. Container snapshots are currently public beta and are not an automatic durable database. Do not use the current SQLite file as authoritative attendance storage on a sleeping container without a separately designed persistence path.

The shortest Cloudflare route that preserves this tested app is a **named Cloudflare Tunnel** pointing at `http://127.0.0.1:8727`. Cloudflare provides the public HTTPS edge; the Python app and SQLite database remain on the Windows host. Keep that host powered, online, patched, and backed up for the whole event. Use a named Tunnel for stable production traffic, not a Quick Tunnel.

Before configuring the named Tunnel, the owner must provide or choose the Cloudflare-managed domain/hostname and confirm which reliable Windows host will run the Event server. The Tunnel credential and any service token must stay outside this project folder. Set `HTTPS_ONLY=1` and `TRUST_PROXY=cloudflare`; the app then uses a validated `CF-Connecting-IP` address from the authenticated Tunnel path for throttling rather than trusting a client-supplied `X-Forwarded-For` value.

Official references: [Python Workers standard library and filesystem](https://developers.cloudflare.com/workers/languages/python/stdlib/), [Cloudflare Containers architecture and ephemeral disk](https://developers.cloudflare.com/containers/concepts/architecture/), [Quick Tunnel production guidance](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/), and [Cloudflare storage choices](https://developers.cloudflare.com/workers/platform/storage-options/).

## Deployment gates

1. **Choose the host and operator.** Use a single persistent VM or managed host where the reverse proxy can connect to the app on the same host. The current app binds to loopback. No host, domain, owner, or operational contact has been selected.
2. **Choose the database and storage plan.** The event data is SQLite in a local AppData folder. Keep it on a persistent disk, define encrypted backups and restore steps, and verify the restore before launch. Moving to a managed SQL database requires code changes.
3. **Configure HTTPS at the proxy.** The proxy must enforce HTTPS, apply request rate and size limits, and route only to the Event server. Set `HTTPS_ONLY=1` before starting the app. Set `TRUST_PROXY=1` only if the trusted proxy overwrites `X-Forwarded-For`. Do not expose the Demo server or the project folder.
4. **Resolve student sign-in risk.** The confirmed student password is the shared team name. Any person who knows a student email and that team name can sign in as that student and display their attendance pass. Decide whether to keep this risk or approve an individual password/second-factor design before public access. Do not silently change the confirmed login method.
5. **Load the final roster.** `Roster.csv` in the project is only a header template. Import the approved final roster into the event database, then review row counts, duplicate emails, team assignments, and roll numbers. Keep the roster and database out of source archives and public storage.
6. **Verify event accounts.** Confirm the actual admin account and individual volunteer accounts through the private setup flow. Do not place passwords in source files, chat, or the deployment document. The `View Staff Logins.cmd` file now explains that this version does not create a credential file.
7. **Complete functional checks.** Tests cover PDF release/download, contact storage, formula-safe exported roster text, and all round boundaries. The rendered two-contact UI and full end-to-end flows still need review. Rehearse corrections and backup restoration.
8. **Measure event traffic.** Run a load test against the chosen host and proxy. The UI refreshes state about every 12 seconds while open. Measure normal use and a check-in burst; the local tests do not establish 230-user capacity.
9. **Check real devices.** Verify camera permission and QR scanning on the phones and browsers volunteers will use, with the actual HTTPS origin. Confirm manual code entry remains usable if camera access is unavailable.
10. **Prepare operations.** Name the on-call operator, confirm clock/timezone configuration, monitor app/proxy/database health, document event-day contact and recovery steps, and set an end-of-event backup/retention plan.

## Release rule

Do not point participants to a public URL until the selected host is configured, the student sign-in decision is documented, the final roster and staff accounts are confirmed, required tests and load checks pass, and a backup restore has been rehearsed. Deployment itself needs the owner to identify and authorize the concrete destination.
