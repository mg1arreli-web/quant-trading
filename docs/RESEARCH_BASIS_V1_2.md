# V1.2 Research Basis

**Scope:** sources used to set engineering controls, not evidence that either strategy has alpha.

## Findings applied

| Finding | V1.2 control |
|---|---|
| In-sample selection can overstate performance. | Frozen synthetic replay is a correctness gate; the Yahoo run is explicitly non-gating and non-alpha evidence. |
| Repeated strategy/factor testing needs a predeclared protocol. | V1.2 adds no new factors or optimization; the universe, execution clock, costs, and risk settings are recorded in the replay evidence. |
| A daily backtest needs an information clock separate from its fill clock. | Signals must be visible through actual D-1; fills occur at the calendar-provided D open. |
| Audit evidence must preserve transactional lineage. | Research plan, snapshot, approval, events, and intents are revalidated and committed atomically; SQLite foreign keys are enabled and schema is verified. |
| Build provenance is part of trustworthy automation. | CI checks lock consistency, pins the build tool and container digest, and runs source, wheel, Docker, audit, and static-submission gates. |

## Sources

1. Bailey, Borwein, López de Prado, and Zhu, *The Probability of Backtest Overfitting*, Journal of Computational Finance (2016), DOI [10.21314/jcf.2016.322](https://doi.org/10.21314/jcf.2016.322).
2. Arnott, Harvey, and Markowitz, *A Backtesting Protocol in the Era of Machine Learning*, Journal of Financial Data Science (2019), DOI [10.3905/jfds.2019.1.064](https://doi.org/10.3905/jfds.2019.1.064).
3. Harvey, Liu, and Zhu, *… and the Cross-Section of Expected Returns*, Review of Financial Studies (2016), DOI [10.1093/rfs/hhv059](https://doi.org/10.1093/rfs/hhv059).
4. White, *A Reality Check for Data Snooping*, Econometrica (2000), DOI [10.1111/1468-0262.00152](https://doi.org/10.1111/1468-0262.00152).
5. SQLite, [Foreign Key Support](https://www.sqlite.org/foreignkeys.html) and [Transaction Control](https://www.sqlite.org/lang_transaction.html).
6. NIST, [SP 800-218 Secure Software Development Framework](https://csrc.nist.gov/pubs/sp/800/218/final).
7. SLSA, [Build requirements v1.1](https://slsa.dev/spec/v1.1/requirements).

## Deliberate limits

- The static current-ticker universe has survivorship and selection bias.
- Adjusted Yahoo history is not bitemporal point-in-time data.
- The daily simulator does not model liquidity, auction mechanics, taxes, borrowing, corporate-action processing, broker fills, or reconciliation.
- Future strategy work requires a preregistered hypothesis, train/validation separation, turnover controls, and a fresh independent review before it can influence any execution-stage proposal.
