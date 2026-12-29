# Authentication

As of 29 December 2026. How `iceblood serve` tells its clients apart ([documentation](../authentication.md)), what each part follows, and where it differs.

| Mechanism | Source | What iceblood does |
|---|---|---|
| JWT validation | RFC 7519, RFC 8725 (best current practices), RFC 9068 (access tokens) | The unverified `iss` only picks a provider whose `issuer` is equal; its keys alone are tried. `alg` must be in the provider's list and fit the key's `kty` and `crv`, so neither `none` nor an HMAC over a public key passes. `exp` has no grace; `nbf` and `iat` have 60 s |
| Key rotation | OpenID Connect Discovery 1.0, RFC 7517 | Keys are fetched again in the background, and once when a token names an unknown `kid`, at most once per interval, so that made-up `kid`s don't reach the provider |
| Scopes from rules, not from tokens | | A provider's `scope` says what a client was granted there, not what a user may do here. Only the older `--oauth-issuer` trusts `iceblood.read` and `iceblood.write`, and only at `/mcp` |
| Identity | OpenID Connect Core 1.0, section 5.7 | Ownership of queries and transactions goes by the hash of provider and subject. Email addresses are only shown, as providers let them change and reassign them |
| Password hashes | RFC 5802, RFC 7677 (SCRAM-SHA-256) | The file holds salt, iterations, `StoredKey` and `ServerKey`, the verifier that PostgreSQL keeps too, so one user can sign in over HTTP Basic and SCRAM. PBKDF2 runs outside all locks, at most four at a time |
| Unknown users | RFC 5802, section 9; PostgreSQL's `mock_scram_secret` | Get a verifier made from their name and a secret of the process, so that the answer and its timing are those of a wrong password |
| Wrong passwords | | 5 free, then exponential waiting by user and network (IPv6: the /64). By user alone, anyone could lock others out |
| Short-lived tokens | RFC 9068 for their shape | ES256 with the deterministic nonces of RFC 6979. At most 300 s, never beyond the credential they were made from, and not exchangeable again, so a stolen one can't be prolonged |
| Browser login | RFC 6749, RFC 7636 (PKCE), RFC 8252 (native apps), RFC 8628 (device grant, section 5.4) | The server is the provider's client, so the command line needs no registration. There are two PKCE pairs, one between the server and the provider, one between the command line and the server. `state` is used up before the code is exchanged. The page shows a code of 40 random bits, which the user types or the page hands to `127.0.0.1`; three wrong ones end the login |
| Who a query runs for | | The server passes the caller to the engine process in a header on their own connection, which a secret protects. The same header from a client is ignored |
| Read-only callers | | The engine takes the right to write from its lake for the statement, below the check of the statement's kind. A statement whose kind was misjudged still can't commit |

## Not built

- **Permissions per table, column and row.** They need one place through which every read of a table goes, metadata tables and the sources of `INSERT`, `UPDATE` and `MERGE` included.
- **Client certificates.** The TLS server doesn't ask for them.
- **Token introspection** (RFC 7662) for opaque tokens. JWTs are checked without asking the provider per request.
- **Revocation.** A token counts until its `exp`. API keys and users end when the server restarts without them.
