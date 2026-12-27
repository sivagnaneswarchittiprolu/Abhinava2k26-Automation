# ABHINAVA 2K26 Attendance Portal

## Project context

This is a local Python HTTP server with a plain HTML/CSS/JavaScript frontend. Start the demo with Start Demo.cmd or the separate event database with Start Event.cmd. Python libraries are included in lib/. Keep the burgundy and deep red theme, official logo.png and banner.png, and simple UI. Animations are optional.

Read README.txt before changing the launch or storage setup.

## Confirmed requirements

- Event dates are 28–31 December 2026, India Standard Time.
- Attendance windows:
  - 28 Dec, 08:00–10:00 and 13:20–14:20
  - 29 Dec, 08:00–10:00 and 13:20–14:20
  - 30 Dec, 08:00–10:00, 14:00–15:00 and 21:00–22:30
- No check-out and no attendance window on 31 December. Closing ceremony is 11:00–12:00.
- Students sign in using their individual Unstop email and the exact team name as the shared team password. Respect capitalization and spaces.
- Each student has an individual, round-specific QR/manual code. Team members can see each other's attendance status.
- Volunteers have individual email accounts. Volunteer names are optional.
- Admin can import students, export attendance, and correct attendance with a required reason. Record admin and timestamp in the corrections export.
- Show two emergency contacts configured by admin.
- All shortlisted students receive a participation certificate automatically at noon IST on 31 December 2026.
- Target cohort is about 230 students. Validate performance before claiming simultaneous capacity.
- No food coupons, profile photos, room/table allocation, live announcements, or certificate verification QR.

## Important implementation/security considerations

- Team name as password is a confirmed product decision, but it is shared and guessable. Do not silently change it. Before a public deployment, explain the account impersonation risk and propose a per-student password or another private second factor.
- Treat roster import as sensitive. Never commit, publish, log, or place real student data or generated credentials in the source archive.
- Keep the demo database separate from the event database.
- Add login throttling that works across server restarts and simultaneous requests.
- Restrict sensitive APIs by role and protect state-changing requests.
- Check QR round and time window on the server. Prevent duplicates with database constraints.
- Use HTTPS for deployment and camera access. Do not expose the current loopback-only server directly to the internet.
- Keep timezone conversions explicit and test every round boundary.
- Do not claim hosting is free or that 230 simultaneous users work until the chosen provider's current limits and load tests verify it.

## Work to continue

1. Review portal.py and index.html for correctness before expanding features. The current app is an early local prototype.
2. Run and improve unit/integration tests for login roles, roster import, QR/manual attendance, round boundaries, duplicate prevention, corrections, exports, certificate release, and two-contact display.
3. Check the current demo login flow against the latest student email + team-name decision.
4. Add robust input validation and error handling. Make CSV import/export safe for spreadsheet formulas.
5. Finish accessible, responsive student, volunteer, and admin screens using the existing brand assets. Keep animation optional.
6. Prepare a deployment design with managed database, HTTPS, secrets, backups, audit logs, monitoring, and a rollback plan. Do not deploy or enter credentials without the owner authorizing the concrete destination.
7. On receipt of the shortlist, map the actual columns, validate duplicate emails and team names, and import only after review. Do not assume all teams have four members.
8. Integrate the approved certificate design when supplied.
9. Test on actual phones and run a realistic load test before event day.

## Working instructions

Make small, reviewable changes. Preserve the confirmed schedule and brand. Explain any security tradeoffs clearly. Do not print or paste account passwords into chat or documentation. Keep generated credentials in a private local file with appropriate access controls. Run tests after code changes and report exactly what they cover and what remains unverified.
