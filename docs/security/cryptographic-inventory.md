# Cryptographic inventory

**Status:** initial application-source and architecture inventory, 2026-12-04.
Baseline: `fed45b0384f034a058b0a63e64009156e8edda65` (0.3.0 package).
Not an exhaustive dependency, binary, hardware or live deployment inventory.
See [ADR 0013](../adr/0013-cryptographic-agility.md).

Paths below are relative to `src/fantacalciodummysystem/` unless stated otherwise.
The distinction between observed application configuration and inferred framework
behavior matters: confirm effective algorithms and provider versions at runtime.

## Existing application mechanisms

| Mechanism / location | Purpose and present behavior | Transition action |
| --- | --- | --- |
| Django default PBKDF2 hasher; `config/settings/base.py`, authentication contract | Salted password verification; work factor supplied by the installed framework | Retain initially; assess memory-hard alternatives and rehashing separately; measure offline guessing cost and login resource budget |
| `accounts/lifecycle.py` | `secrets.token_urlsafe(32)` account bearer tokens, SHA-256 stored digests, password/session fingerprint | Retain; validate expiry, replay, independent entropy and no secret logging |
| `accounts/lifecycle.py` | Truncated SHA-256 PostgreSQL advisory lock key | Concurrency coordination, not a cryptographic identity or security boundary; no PQC substitution |
| `accounts/throttles.py` | Django salted HMAC with SHA-256 for throttle identifiers | Review secret strength, domain separation and rotation without weakening rate limits |
| `config/settings/base.py`, Django session backend | Database-backed sessions, framework authentication hash and CSRF controls | Retain; verify framework signing and session invalidation on rotation; CSRF is not encryption |
| `config/settings/environment.py`, production/development profiles | Persistent Django `SECRET_KEY` supplied at runtime; testing/static generate separate random keys | Require CSPRNG generation (length validation is not entropy measurement); document rotation, fallback windows and effects on sessions, previews and throttles |
| `competitions/imports/preview.py` | Django timestamped symmetric signing; versioned salt, SHA-256 mapping/plan digests, 900-second TTL | Preserve binding and expiry; test rotation and rejection of obsolete or tampered tokens |
| `competitions/imports/candidate.py`, `snapshot_serialization.py`, `revisions.py` | SHA-256 source and canonical snapshot digests; revision integrity checks | Preserve v1 bytes and identifiers; use additive, versioned authenticity metadata rather than reinterpret existing hashes |
| `accounts/views.py` | Random nonce from `token_urlsafe(24)` | Retain independent secure randomness |

SHA-256 digests are not signatures or encryption. Quantum collision and preimage
search have different security bounds; evaluate the needed assurance for each
use rather than applying a universal bit-strength label. Low-entropy passwords
remain guessable even when the underlying hash has a large output.

## Infrastructure and future interfaces

| Boundary | Observed state | Required assessment |
| --- | --- | --- |
| Browser to reverse proxy | HTTPS architecture; secure production cookies and redirect configured; proxy not deployed by this baseline | TLS provider, negotiated hybrid groups, authentication certificates, cipher suites, resumption and fallback |
| Proxy to Django | Deployment topology not yet selected | Network isolation or independently authenticated/encrypted hop, trust of forwarded metadata |
| Django/worker to PostgreSQL | `config/settings/environment.py` supplies credentials and connect timeout; no explicit `sslmode` in this helper | Choose local isolation or verified TLS as appropriate; inventory libpq/OpenSSL versions, server identity and authentication; do not infer TLS enforcement from the driver |
| Email delivery | Optional SMTP STARTTLS in production; disabled by default | Provider support, certificate verification, delivery hops and exposure of short-lived bearer links; no claim of end-to-end email secrecy |
| Broker, worker and native subprocess | Planned; no deployed broker or executable adapter in the baseline | Minimize transmitted private data; authenticate and encrypt network hops where required; pin and authenticate native artifacts; no scientific seeds used for keys |
| Database files and backups | No implemented encryption/restore policy established by this baseline | Data classification, authenticated encryption or appropriate storage-layer protection, key custody, wrapping, recovery, retention and deletion |
| CI, source releases and artifact acquisition | Existing pinned actions and exact-commit source release procedure | Inventory external signing/transport trust, artifact verification, dependency provenance and unavoidable third-party classical trust |
| Research publication | Planned public projections and reproducible artifacts | Versioned detached signatures, trust anchor distribution, revocation and privacy review |

## Completion and maintenance

At 0.4.0 extend this inventory with a full source and dependency review,
including Python, Django, OpenSSL, psycopg/libpq, platform trust stores,
GitHub/CI, operating system and CRD acquisition. At each subsequent milestone
record selected runtime/build versions, algorithm and parameters, operation,
key owner and storage boundary, creation/expiry/rotation, protected data and
required protection lifetime, migration status, dependency constraints and
verification reference. Inventory live negotiation and certificate chains at
deployment. Mark unknown or third-party-controlled entries explicitly.

Keep secret material, bearer tokens, real account/league data and internal
operational endpoints out of public evidence. Preserve previous acceptance
records and attach observations to exact revisions and environments.
