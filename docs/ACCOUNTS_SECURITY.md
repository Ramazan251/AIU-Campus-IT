# Security and scope — AIU Campus IT 3.1

## What is implemented

- Argon2id with 64 MiB memory, time cost 3, parallelism 1 and random per-hash salt; no plaintext account password. 12–128-character passwords and repeated-entry checking.
- Persistent per-email login failure throttling (5 failures, 5-minute block). Unknown users use a dummy Argon2 hash and the same invalid-login message.
- First local account is the administrator; subsequent registrations require administrator approval. Non-admins cannot administer users, configure SMTP through the GUI, or export a full DB backup through the authenticated facade.
- Opaque random in-memory session tokens, absolute 8-hour lifetime; logout, password reset and deactivation revoke sessions. A new process requires a fresh login.
- Reset/verification codes are random 8-digit values, Argon2-hashed in SQLite, expire after 10 minutes, are consumed atomically, allow 5 attempts and never appear in app logs. Per-email/per-purpose request rate: 1/minute, max 5/hour. Fresh codes revoke older codes of the same purpose. Password changes invalidate outstanding codes.
- Recovery requires a verified address and an active account. Email change requires the current password plus a code received at the new address; other sessions are revoked on confirmation.
- AuthenticatedDatabase checks the session when a GUI storage operation is invoked, including previously fetched methods. The guarded transaction context checks access again on entry.
- SMTP requires SSL or STARTTLS with certificate/hostname verification. Attachments are limited to PDF/CSV/JSON and 12 MiB total; addresses/subjects reject header injection. A provider rejection is not reported as success.
- SMTP password is session-only by default. Optional Windows persistence uses user-scoped DPAPI; config JSON never stores the password. Environment-based settings are supported. Secrets are excluded from release archives.
- SMTP network work is performed in a Qt worker; UI success/failure updates return through Qt signals. Mail acceptance is not a delivery/read receipt.

## Limits that must not be concealed

This is a local educational desktop application, not a production university identity service. The database is not encrypted. The person controlling the OS account and source files can bypass application logic or use an older client. Protect project folders/backups with OS access controls and do not distribute live user databases. Users share one inventory; this is not multi-tenant isolation or fine-grained departmental RBAC.

Administrator approval is not verification of university employment. The profile does not integrate with AIU/Platonus SSO. Ordinary account changes are not equivalent to MFA. Recovery request messages are generic, but variable SMTP timing is not guaranteed constant-time. No CAPTCHA, remote API, OAuth2, high-availability mail queue or server-side audit tamper-proofing is implemented.

Activity history links shared inventory events and per-account analysis/email logs. Old inventory events may lack actor attribution; the app does not invent an author. New results are saved only after successful computation. This archive does not backfill past computations.

No external SMTP account was configured in the development environment. SMTP happy/error paths use test doubles. Real provider acceptance, delivery, Windows DPAPI and the GUI must be checked on the user's configured machine. See the JSON test report for skipped cases.

## Submission hygiene

Use the provided demo database for public submission. Exclude `config/smtp.json`, `config/smtp_secret.dpapi`, `.env`, logs and live account databases/backups. Do not share a real password in chat, a repository, or the written report. New source code is an educational aid; each student must understand and truthfully document their own contribution.
