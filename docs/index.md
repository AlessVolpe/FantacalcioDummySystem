# Documentation

This documentation describes Fantacalcio Dummy System (FDS), the application
layer of the Fantacalcio counterfactual research project. It is the canonical
application reference; the native mathematical and algorithmic contracts remain
in [Central Ranking Dogma (CRD)](https://github.com/AlessVolpe/CentralRankingDogma/blob/master/docs/index.md).

**Status:** repository foundations (0.1.1) and backend implementation (0.2.0)
complete. Django, PostgreSQL, authentication and REST API foundations passed
local and Linux/Windows CI verification; see the
[backend acceptance record](verification/backend-0.2.0.md). Source prerelease
publication follows [release verification](releasing.md). Competition management
(0.3.0) is next. The diagrams and module names below describe the broader target
design, not an inventory of existing Python modules.

## Reading paths

| Audience | Documents |
| --- | --- |
| Developers | [System architecture](architecture/system.md), [backend foundations](architecture/backend.md), [authentication](architecture/authentication.md), [module boundaries and logical data model](architecture/modules.md), [data flow](architecture/data-flow.md), [contributing](../CONTRIBUTING.md) |
| Researchers | [Research workflow and lifecycle](architecture/data-flow.md), [reproducibility](adr/0005-experiment-reproducibility.md), [CRD methodology](https://github.com/AlessVolpe/CentralRankingDogma/blob/master/docs/research/methodology.md) |
| Maintainers | [Architecture decision records](adr/README.md), [roadmap and milestone exit criteria](roadmap.md), [security policy](../SECURITY.md), [changelog](../CHANGELOG.md) |

## Documentation conventions

Separate established contracts, proposed design and implemented behavior. Update
current references and the roadmap together when a milestone changes. Record
significant architectural choices in ADRs; supersede rather than silently rewrite
accepted decisions. Link to the upstream native specification instead of copying
its mathematics or schemas into an independently drifting application reference.
