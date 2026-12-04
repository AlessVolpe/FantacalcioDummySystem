# Documentation

This documentation describes Fantacalcio Dummy System (FDS), the application
layer of the Fantacalcio counterfactual research project. It is the canonical
application reference; the native mathematical and algorithmic contracts remain
in [Central Ranking Dogma (CRD)](https://github.com/AlessVolpe/CentralRankingDogma/blob/master/docs/index.md).

**Status:** repository foundations (0.1.1) and backend foundations (0.2.0)
released. Competition management (0.3.0) is implemented and verified; its
[acceptance record](verification/competition-0.3.0.md) distinguishes implementation
evidence from automatic release publication. See [competition architecture](architecture/competitions.md),
[private competition API](architecture/competition-api.md), [historical imports](architecture/competition-import-v1.md)
and the [security review](verification/competition-security-review-0.3.0.md).
Native integration (0.4.0) is the next implementation milestone.

[Cryptographic agility](adr/0013-cryptographic-agility.md) is a cross-cutting
requirement for the subsequent milestones, not an implemented PQC capability.
See the [inventory](security/cryptographic-inventory.md),
[threat model](security/post-quantum-threat-model.md) and
[case study](research/post-quantum-case-study.md).

## Reading paths

| Audience | Documents |
| --- | --- |
| Developers | [System architecture](architecture/system.md), [backend foundations](architecture/backend.md), [authentication](architecture/authentication.md), [competition management](architecture/competitions.md), [competition API](architecture/competition-api.md), [historical imports](architecture/competition-import-v1.md), [module boundaries and logical data model](architecture/modules.md), [data flow](architecture/data-flow.md), [contributing](../CONTRIBUTING.md) |
| Researchers | [Research workflow and lifecycle](architecture/data-flow.md), [reproducibility](adr/0005-experiment-reproducibility.md), [CRD methodology](https://github.com/AlessVolpe/CentralRankingDogma/blob/master/docs/research/methodology.md) |
| Maintainers | [Architecture decision records](adr/README.md), [roadmap and milestone exit criteria](roadmap.md), [security policy](../SECURITY.md), [backend acceptance](verification/backend-0.2.0.md), [competition acceptance](verification/competition-0.3.0.md), [competition security review](verification/competition-security-review-0.3.0.md), [release procedure](releasing.md), [changelog](../CHANGELOG.md) |

## Documentation conventions

Separate established contracts, proposed design and implemented behavior. Update
current references and the roadmap together when a milestone changes. Record
significant architectural choices in ADRs; supersede rather than silently rewrite
accepted decisions. Link to the upstream native specification instead of copying
its mathematics or schemas into an independently drifting application reference.
