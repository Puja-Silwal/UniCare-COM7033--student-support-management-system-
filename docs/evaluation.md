# Evaluation and Risk Justification

## Security effectiveness

Password hashing protects stored credentials against plaintext database disclosure. Role checks and CSRF controls address privilege misuse and cross-site actions. Field encryption adds confidentiality to support descriptions and staff notes if the SQLite file is obtained without the application key. Audit logging improves accountability and supports incident investigation.

## Trade-offs

SQLite is easy to deploy and sufficient for an assessment prototype, but is less suitable than a managed server database for high concurrency and sophisticated replication. Encryption adds key-management complexity and can prevent recovery if the key is lost. A 30-minute session lifetime improves security but may interrupt case work. The prototype avoids MFA because it has no external identity platform, but MFA would materially improve authentication.

## Residual risks

- No MFA or production identity provider
- No login throttling or lockout
- No centralised secure logging
- A compromised administrator can read or change records
- Database backups are not encrypted by the application
- An untrusted host administrator can potentially access the process key

## Improvements

Integrate university SSO/MFA, use a managed relational database, add rate limiting, implement external SIEM-compatible audit logs, support field retention and deletion policies, and add automated vulnerability and dependency scanning.

## Ethical reflection

Only the minimum necessary data is collected. Students receive a purpose-specific form and can see only their own records. Staff receive restricted access and administrators receive a controlled role. Transparency and auditability are retained, while staff notes remain separate from student-visible content. Normal support operations still require human review: access control and encryption do not replace professional confidentiality.
