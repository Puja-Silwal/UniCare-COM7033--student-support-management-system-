# Project Plan and Risk Assessment

## SSDLC plan

1. Requirements and stakeholders
2. STRIDE threat modelling and trust boundaries
3. Flask architecture and database design
4. Iterative implementation and version control
5. Unit and integration testing
6. Deployment and configuration review
7. Evaluation and residual-risk assessment
8. Submission and demonstration readiness

## Risk register

| Risk | Likelihood | Impact | Treatment |
|---|---|---|---|
| Exposed development secrets | Medium | High | Environment variables and `.gitignore` |
| Lost encryption key | Low | High | Separate, tested key backup |
| Broken access control | Medium | High | Central role decorators and object checks |
| Password attack | Medium | High | scrypt hashing and account disablement |
| Database overwrite | Low | High | Backups and restricted file permissions |
| Unmet assessment deadline | Medium | High | Incremental commits and test early |

## Version control practice

Commit at each meaningful stage: project setup, authentication, case workflow, administration, security controls, tests and documentation. Use clear imperative commit messages.
