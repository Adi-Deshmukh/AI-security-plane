# 0002. Secret encryption at rest and key management

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

The platform stores third-party credentials (GitHub PAT, AI provider API key). They must be
encrypted at rest. They must never be returned by the API or written to logs, and a ciphertext
copied to the wrong row (bad migration, restored backup, SQL injection) must not silently decrypt
as a different credential.

## Decision

- **Algorithm:** AES-256-GCM via `cryptography`'s `AESGCM` (`aiscp.core.crypto.SecretBox`),
  with a random 96-bit nonce per encryption.
- **Associated data (AAD):** `organization_id | credential kind | row id`. A ciphertext moved
  to another row, kind or tenant fails authentication instead of decrypting.
- **Storage:** each `credentials` row stores `key_id`, `nonce` and `ciphertext` (tag included).
  No plaintext, no partial plaintext (no "last 4").
- **Key ring from the environment:** `AISCP_ENCRYPTION_KEYS="k2:<base64 32 bytes>,k1:<base64 32 bytes>"`
  and `AISCP_ACTIVE_KEY_ID=k2`. New secrets are encrypted with the active key. Decryption uses the
  key named by the row's `key_id`. Startup fails fast if the ring is missing or malformed, or the
  active id is unknown, and the error never prints key material.
- **Separation:** the key ring is separate from `AISCP_SESSION_SECRET` (configuration rejects
  reusing a key as the session secret).
- **Undecryptable secrets:** if a row's `key_id` is unknown or the tag fails, the API reports
  `status: "undecryptable"` and the UI asks the operator to re-enter the secret (D-24). The
  ciphertext is never returned.
- **pgcrypto rejected:** keys would transit SQL and could end up in logs and statistics.

## Procedures

### Generate a key

```
python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"
```

Add it to the env file (`%USERPROFILE%\.config\aiscp\backend.env`, outside the repository and
outside OneDrive) as `kid:<value>`.

### Back up

- Keep a copy of `AISCP_ENCRYPTION_KEYS` in a password manager or other offline store **outside
  OneDrive** and outside the repository.
- A database backup is useless for credentials without the key ring, and the key ring should
  never be stored next to the database backup.

### Rotate (manual today)

1. Generate a new key and add it to the ring: `AISCP_ENCRYPTION_KEYS="k2:<new>,k1:<old>"`.
2. Set `AISCP_ACTIVE_KEY_ID=k2` and restart the backend. New writes use `k2`; existing rows
   still decrypt with `k1`.
3. Re-save each secret in Settings (GitHub token, AI key), which re-encrypts it under `k2`.
4. Once no row references `k1` (`SELECT kind, key_id FROM credentials`), remove `k1` from the
   ring and restart.

A `rotate-keys` CLI that re-encrypts every row in one transaction and writes an audit event is
**Planned**. It does not exist yet.

### Key loss

If a key is lost, every row encrypted with it is permanently undecryptable. The API marks those
credentials `undecryptable`, and the operator must re-enter them. There is no recovery path, by
design.

## Status of implementation

| Item | Status |
|------|--------|
| AES-256-GCM `SecretBox` with AAD binding and key ring | Implemented |
| Fail-fast key-ring validation | Implemented |
| `undecryptable` status and re-enter UI | Implemented |
| Canary tests (API bodies, logs, DB columns, DOM via Playwright) | Implemented |
| `rotate-keys` CLI | Planned |
| External KMS / secret manager | Planned (post-MVP) |

## Consequences

- Positive: strong, misuse-resistant AEAD with row binding, simple ops for a single machine.
- Negative: key material lives in an env file on the host. Anyone with host access and that
  file can decrypt. Rotation is manual until the CLI exists.
