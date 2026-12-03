# Evaluation and Risk Justification

## Security effectiveness

Password hashing protects stored credentials against plaintext database disclosure. Role checks and CSRF controls address privilege misuse and cross-site actions. Field encryption adds confidentiality to support descriptions and staff notes if the SQLite file is obtained without the application key. A separate audit database supports independent storage and backup handling, while audit logging improves accountability and supports incident investigation.

## Trade-offs

SQLite is easy to deploy and sufficient for an assessment prototype, but is less suitable than a managed server database for high concurrency and sophisticated replication. Encryption adds key-management complexity and can prevent recovery if the key is lost. A 15-minute inactivity session lifetime and a 15-minute lockout after five failed sign-ins improve security but may interrupt case work or be abused to deny access. Authenticator-app MFA with single-use recovery codes is implemented, but it is not a substitute for university SSO or centrally managed identity.

The per-IP login and registration limits reduce repeated attempts but can also throttle legitimate users sharing a campus or household network. The selected thresholds are suitable only for this prototype and should be reviewed against real usage.

The bounded local dashboard check returned HTTP 200 for 25 requests at five concurrent workers with 50 synthetic cases (p50 65.9 ms, p95 289.5 ms). This supports basic availability for the assessment prototype only; it does not establish production capacity, multi-worker behavior, or resistance to network floods.

## Residual risks

- Application-level TOTP MFA is available and can be required by policy; no production identity provider or university SSO is integrated
- Rate limits use in-memory storage by default; counters are per process and reset on restart
- Production-scale concurrency and SQLite write contention have not been tested
- Operational and audit database writes are not atomic across the two SQLite files
- Hash chaining and append-only triggers detect many audit changes but do not protect against a privileged host operator or compromised application process
- No centralised secure logging
- A compromised administrator can read or change records
- Database backups are not encrypted by the application
- An untrusted host administrator can potentially access the process key

## Improvements

Integrate university SSO/MFA, use a managed relational database, configure shared rate-limit storage and external SIEM-compatible audit logs, support field retention and deletion policies, and add automated vulnerability and dependency scanning.

## Ethical reflection

Only the minimum necessary data is collected. Students receive a purpose-specific form and can see only their own records. Staff receive restricted access and administrators receive a controlled role. Transparency and auditability are retained, while staff notes remain separate from student-visible content. Normal support operations still require human review: access control and encryption do not replace professional confidentiality.
