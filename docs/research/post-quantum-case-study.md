# Post-quantum migration case study

**Status:** planned secondary engineering study, not experimental results.
See [ADR 0013](../adr/0013-cryptographic-agility.md).

## Research question

How can a research-oriented web application migrate toward quantum-resistant
confidentiality and artifact authenticity while preserving compatibility,
reproducibility and bounded resource use? The primary FDS research remains
counterfactual fixture analysis; this study evaluates its infrastructure.

## Experimental design

Compare a conventional TLS 1.3 baseline (for example X25519) with the
standardized hybrid `X25519MLKEM768` group (RFC 10024), using the same library,
certificate authentication, cipher suite, workload and host configuration where
possible. Report resumption separately from full handshakes. Compare a supported
classical signature baseline with ML-DSA (ML-DSA-65 is a candidate, not a final
choice) for identical manifest bytes and trusted-key policies. Do not equate
these algorithms' security levels solely from performance comparisons.

| Experiment | Measurements and checks |
| --- | --- |
| Transport handshake | Negotiated group, success/fallback, latency distribution, bytes exchanged, CPU and peak memory |
| Concurrent HTTPS | Throughput, p50/p95/p99 latency, resource utilization, failures at defined concurrency levels |
| Research signatures | Key/signature size, signing and verification time, manifest/export size, tamper rejection |
| Backup protection | Backup/restore time, expansion, CPU/memory, authenticated rejection, rotation/recovery |
| Migration and interoperability | Supported clients/providers, strict-policy rejection, key rotation, verification of historical artifacts |

Use synthetic datasets, reproducible workload generation and separate ephemeral
cryptographic keys. Record platform, hardware, runtime and provider versions,
exact source and configuration revision, network conditions, warmup, sample
count, measurement method, randomized run order where useful and uncertainty.
Report medians, tails and variability, not merely a single best measurement.
Define acceptable operational budgets before production testing; no numerical
performance threshold is assumed at this planning stage. Preserve failed trials
and explain exclusions. Use isolated benchmark infrastructure; do not exercise
production identities, keys or league data.

## Research manifest design boundary

The existing canonical FDS snapshot v1 and its SHA-256 identifier remain intact.
Future manifests should bind snapshot digest, effective configuration and result
digests, artifact identity, native protocol, PRNG and seed, and schema versions.
Sign explicitly defined canonical manifest bytes with a detached signature
record containing an allowlisted algorithm and key identifier. Specify domain
separation, encoding, signed fields, trusted key distribution and historic
verification before implementation. An untrusted key embedded in an artifact
is not an authenticity guarantee. Use a separate provenance envelope for any
new digest algorithm; do not modify immutable historical revisions. Scientific
replay must not generate cryptographic keys or signing randomness.

## Evidence and acceptance

Retain scripts, synthetic fixtures, sanitized configuration, raw measurements
and analysis code with exact commits and environment information. Document
independent reproduction instructions, limitations and negative results. Report
security outcomes separately from performance. Verify tamper, downgrade,
unsupported algorithm, wrong key and expired/revoked key behavior. Historical
verification policy must distinguish signatures valid under the former trust
policy from signatures trusted now; revocation must not be silently ignored.

Before 1.0.0, demonstrate the roadmap's transport, key lifecycle, backup and
publication acceptance criteria and document unresolved dependencies. Do not
claim scientific correctness from a signature, confidentiality from a digest,
or complete quantum resistance from hybrid key establishment alone.

## Standards and planning references

- [NIST post-quantum standards](https://csrc.nist.gov/projects/post-quantum-cryptography):
  FIPS 203 (ML-KEM), 204 (ML-DSA), 205 (SLH-DSA).
- [NIST CSWP 39 Update 1: cryptographic agility](https://csrc.nist.gov/pubs/cswp/39/upd1/considerations-for-achieving-crypto-agility/final).
- [RFC 10024: PQ/traditional hybrid key agreement for TLS 1.3](https://www.rfc-editor.org/rfc/rfc10024.html).
- [EU coordinated PQC migration roadmap](https://digital-strategy.ec.europa.eu/en/library/coordinated-implementation-roadmap-transition-post-quantum-cryptography).
- [NSA transition announcement, 2026-12-02](https://www.nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4662430/nsa-advises-immediate-transition-to-post-quantum-cryptography-to-protect-nation/).

Re-evaluate current standards and provider support before freezing implementation
and benchmark parameters. Adoption of an algorithm standard is not evidence that
a particular implementation or deployment is validated or certified.
