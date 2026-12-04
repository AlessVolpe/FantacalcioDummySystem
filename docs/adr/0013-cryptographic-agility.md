# ADR 0013: Cryptographic agility and post-quantum readiness

**Status:** Accepted direction 2026-12-04; implementation and verification
pending. Applies prospectively from milestone 0.4.0. Does not revise the
accepted 0.3.0 implementation or release evidence.

## Context

FDS handles private account and competition data and will preserve research
artifacts over long periods. A future cryptographically relevant quantum
computer could undermine widely used public-key key agreement and signatures.
An adversary can retain encrypted traffic now for future decryption. Long-lived
artifact authenticity is a separate concern.

The [NSA advisory announcement of 2026-12-02](https://www.nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4662430/nsa-advises-immediate-transition-to-post-quantum-cryptography-to-protect-nation/)
reinforces the need for inventory, risk assessment and migration. Its national
security requirements are not an FDS compliance claim. The [EU coordinated
migration roadmap](https://digital-strategy.ec.europa.eu/en/library/coordinated-implementation-roadmap-transition-post-quantum-cryptography)
and [NIST CSWP 39 Update 1](https://csrc.nist.gov/pubs/cswp/39/upd1/considerations-for-achieving-crypto-agility/final)
provide relevant planning guidance.

## Decision

Make cryptographic agility and verified post-quantum readiness cross-cutting
requirements, with measurable 1.0.0 acceptance criteria. Use maintained,
reviewed libraries and standardized protocols; do not implement cryptographic
primitives or ad hoc hybrid combiners in FDS or CRD. Select concrete providers,
parameter sets and supported versions at the relevant implementation milestone.

- Maintain a versioned [cryptographic inventory](../security/cryptographic-inventory.md)
  and [threat model](../security/post-quantum-threat-model.md). Record algorithm,
  purpose, provider, key lifecycle, dependency and trust boundary. Keep secret
  values out of the inventory, logs, tests and benchmark artifacts.
- Prioritize confidentiality of network traffic using standardized hybrid TLS
  1.3 key agreement. Evaluate `X25519MLKEM768` from RFC 10024. Verify negotiated
  groups and distinguish key agreement from certificate authentication and each
  subsequent network hop. Document and enforce fallback policy by trust boundary.
- Retain appropriate symmetric mechanisms, password hashing and existing
  authorization controls; review key strength, rotation and password cost
  independently. Prefer authenticated AES-256 encryption for sensitive backups
  and evaluate wrapping and recovery mechanisms with the selected provider.
- Preserve canonical snapshot v1 bytes and SHA-256 identifiers. New signatures
  or digest algorithms require explicitly versioned additive contracts; never
  silently rewrite frozen revisions or their historical identifiers.
- Evaluate ML-DSA for detached signatures on versioned research manifests,
  including verifier trust, key distribution, rotation, revocation and retained
  historical verification. Signing does not prove a scientific result correct.
- Keep cryptographic randomness independent of the deterministic scientific PRNG.
- Treat encryption as one privacy control, not a substitute for authorization,
  data minimization, anonymization, retention or lawful data handling.

## Consequences

The existing milestone sequence remains intact. Follow the [roadmap](../roadmap.md)
for design, prototype, implementation and deployment boundaries. Record evidence
using the [case study protocol](../research/post-quantum-case-study.md).

Before stable release, demonstrate hybrid transport where required, authenticated
backup/restore, independently verifiable post-quantum research signatures, key
lifecycle and algorithm migration, and documented residual classical dependencies.
Do not describe a hybrid key exchange as end-to-end post-quantum authentication.
Unsupported critical security requirements block acceptance; noncritical residual
risks must be explicitly assessed and approved. Reassess standards, provider
support and cryptanalytic developments before deployment and each major release.

This decision changes no executable code, package version, API, snapshot schema,
credentials or dependency lock. It does not assert FIPS validation, CNSA compliance,
formal security certification or deployed post-quantum protection.
