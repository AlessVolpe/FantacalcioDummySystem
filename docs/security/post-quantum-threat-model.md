# Post-quantum threat model

**Status:** initial design, 2026-12-04; deployment assumptions and algorithms
must be verified during implementation. See [ADR 0013](../adr/0013-cryptographic-agility.md)
and the [inventory](cryptographic-inventory.md).

## Assets and trust boundaries

Private account identities, credentials, session and recovery tokens, historical
competition inputs, results, backups and signing keys require confidentiality
and/or integrity. Public research artifacts require durable provenance and
verifiable authenticity. Public projections must not disclose private inputs or
stable identifiers that permit unintended linkage. Define protection and retention
lifetimes by asset before selecting deployment parameters.

Trust boundaries include browser/proxy, proxy/application, application/database,
application/broker/worker, worker/native process, backup/key storage, email
provider, release/artifact acquisition and publisher/verifier. TLS termination
exposes plaintext to the terminating service. Neither transport encryption nor
signatures protect against an already compromised authorized endpoint.

| Threat | Proposed mitigation | Evidence required |
| --- | --- | --- |
| Passive recording of encrypted traffic for later quantum decryption | Standardized hybrid key agreement; verified TLS policy at relevant network boundaries | Actual negotiated group and suite; representative client/hop matrix |
| Future public-key signature forgery | PQ research signatures; review certificate and artifact trust chains separately | Independent verifier, trusted key distribution, explicit residual classical trust |
| Downgrade or misconfiguration | Allowlisted algorithms and minimum policies; no silent fallback where hybrid is required | Classical-only/unsupported-client and downgrade rejection tests; observable negotiation |
| Backup theft | Authenticated encryption, separate key custody, rotation and recovery | Correct restore; tampered data, wrong key and missing key rejection |
| Signing or encryption key compromise | Separate keys by purpose, restricted access, versioned key IDs, revocation and incident procedure | Rotation, revoked/unknown key handling, historical verification policy; recovery drill |
| Malicious or unauthorized export | Owner authorization, anonymized projections, data minimization and explicit publication policy | Cross-owner tests and privacy review; signature does not authorize disclosure |
| Invalid or substituted native artifact | Pinned artifact identity, authenticated provenance and trusted acquisition | Reject incorrect digest/version or untrusted artifact before execution |
| Resource exhaustion via larger handshakes or signatures | Bounded requests, concurrency and key operations; benchmark resource budgets | Stress tests, timeouts, failure behavior and operational monitoring |
| Quantum or classical password guessing | Appropriate password work factors, strong passwords, rate limits and recovery safeguards | Password-cost evaluation and existing authentication regression suite |

## Assumptions and exclusions

Use standard cryptographic providers, trustworthy entropy and secure host
administration. Shor's algorithm motivates migration of RSA and elliptic-curve
public-key operations; generic quantum search also affects symmetric security
margins but does not imply replacing symmetric encryption with a KEM.

No prediction of a quantum-computer arrival date is needed. A future compromise
of a classical certificate signature is distinct from retrospective decryption
of an earlier hybrid session. Hybrid TLS does not itself provide PQ certificate
authentication; email relays, public PKI and third-party infrastructure may retain
classical mechanisms. Document them, their impact and mitigation rather than
claiming universal quantum resistance.

Side channels, endpoint compromise, malicious administrators, traffic metadata,
linkability and unauthorized disclosure remain distinct threats. The project
will not implement quantum key distribution, custom primitives or a general
cryptographic service. External certification and an exhaustive security
assessment are not established by this design or the earlier PR 7 review.
