# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-12-14

Complete rewrite of the original single-file system (kept in `legacy/` for reference).

### Added

- **Stack.** FastAPI + PostgreSQL backend with Alembic migrations; React + TypeScript frontend served
  from the same origin.
- **Multiple events.** Each event has a lifecycle, per-event settings and duplication.
- **Accounts.** Individual accounts with roles (organizer, attendant, judge, team), Argon2id passwords,
  session cookies, CSRF protection and rate limits.
- **Passports.**
  - persistent delivery reservations that never hand the same card to two attendants;
  - explicit states;
  - revocation;
  - printable cards with local QR codes.
- **Evaluations.**
  - idempotent retries;
  - strict validation;
  - criteria versions and weights;
  - a separate jury evaluation.
- **Organization tools.**
  - realtime updates (SSE) for bus calls, notices and evaluations;
  - notices with read state;
  - audited raffles;
  - indicators, and CSV, XLSX and PDF exports;
  - audit trail with retention.
- **Migration.** Importer for the original database, with dry run, backup and reconciliation.
- **Packaging.** Basic PWA, Docker image, Compose stack with optional HTTPS, backup/restore scripts, and
  CI.
- **Quality.**
  - backend, characterization, unit and end-to-end suites (mobile, tablet and desktop, including
    keyboard-only use and console-error checks);
  - load harness with think time, arrival ramp, CPU, memory and connection-pool sampling;
  - measured results up to 10,000 visitors and 100,000 evaluations per event (docs/performance.md).

### Changed (relative to the original behaviour)

- **Activation** requires prior delivery.
- **Scores** must be strict integers; booleans are rejected.
- **Projects** with evaluations are archived instead of deleted.
- **Credentials** travel only in URL fragments.
- **Production startup** never loads demo data.

### Security

- **License.** The project is released under the MIT License.
- **CI hardening.** GitHub Actions are pinned to full commit SHAs, and workflows get read-only
  permissions.
- **Production guards.** The server refuses to start with insecure settings: non-secure cookies, a
  wildcard host, the sample database password, or a non-HTTPS public URL.
- **Minors.** The project form warns against entering full names of students, since many are minors.

### Removed

- The original system's deployment files (`Procfile`, `restart.sh`, an empty `requirements.txt`).

### Fixed during hardening

- **Activation lockout.** Visitors behind a shared IP were locked out of activation; now only wrong
  codes count.
- **Load deadlock.** A connection-pool deadlock appeared under load; admission control and a separate
  rate-limit pool fix it.
- **Stale reads under lock.** Rows locked by an evaluation could be read from a stale cache; they are
  now refreshed on lock.

[1.0.0]: https://github.com/itsuki-ALMA/mostra-descoberta/releases/tag/v1.0.0
