# pkg/tls: TLS 1.3 and X.509 path validation, sans-I/O

> [!WARNING]
> **Blood TLS is early pre-alpha and unaudited. Do not use it in production.** APIs will change.

A copy of `pkg/tls` from Blood 0.0.19, with faster bulk reads, RS256 signatures, and `ClientConfig.check` for clients that verify less than everything added. The constant-time,
Wycheproof and certificate-path checks that Blood runs are run on its original, not on this copy.

Caller supplies incoming bytes, verification time and 32 fresh random bytes per handshake.
`step` consumes complete records from `rx` and appends outgoing records to `tx`. Pure Blood over
`std`, with no foreign symbols or package C sources. `pkg/tls/package.blood` currently declares
`caps: [.Fs]` solely because `TrustStore.system()` requests `std.sys.TlsRoots` (which currently
widens from `.Fs` because manifests have no dedicated `.TlsRoots` word; the manifest therefore
permits `.Fs`, though no non-test function in `pkg/tls` requests `std.sys.Fs` or any other host
service).

Both roles support all three RFC 8446 §B.4 suites, X25519/P-256, at most one HelloRetryRequest and
ALPN. The server selects an SNI identity with optional fallback and signs CertificateVerify with
Ed25519, ECDSA P-256/P-384 (RFC 6979), or RSA-PSS (`rsa_pss_rsae_sha256/384/512`) for
2048–4096-bit two-prime keys. RSA-PSS signing is blinded and post-checked (a failed post-check wipes the candidate signature before returning `BadSignature`); signing failures (blinding
exhaustion, failed `r * r^-1 == 1 mod n`, malformed packed RSA keys, mismatched key/scheme pairs)
fail `BadSignature` rather than trapping, and in a server handshake fail `Rule.InternalError`
(`internal_error`) before `ServerHello`. Client verifies Ed25519, ECDSA P-256/P-384, RSA-PSS
(`rsa_pss_rsae_*`, `rsa_pss_pss_*`); PKCS#1 v1.5 is certificate-only.

`ServerIdentity.from_pem` loads a leaf-first chain (up to 8 certificates) and an unencrypted
key: PKCS#8 (Ed25519, P-256/P-384, two-prime RSA), SEC1 (P-256/P-384), or PKCS#1 (two-prime RSA); encrypted keys are rejected. It
checks links, CA/usage constraints, RSA CRT relations and key correspondence. `ServerKey` is a public type with private fields wrapped behind linear `WipeGuard` (cleared via `wipe`); RSA needs an `rsaEncryption` leaf key.
The client checks chain, trust store, time and SAN DNS/IP; common names never establish identity.

TLS 1.3 only; NewSessionTicket is parsed and discarded. No resumption, 0-RTT, client certificate
authentication, `rsa_pss_pss_*` leaf signing or OCSP/CRL checking.

## Using it

`Net` is the transport: `read` appends arrived bytes and returns how many (0 at EOF);
`write` sends a buffer and empties it.

```blood
fn connect(cfg: ClientConfig, seed: [u8; 32], now: std.time.Timestamp, mut rx: std.bytes.Bytes, mut tx: std.bytes.Bytes) -> Session needs { Net } fails { Error } {
    defer Net.write(mut tx) // a step that fails leaves its alert in `tx`: send it on every way out
    loop (hs: TlsHandshake = TlsHandshake.client(cfg, seed, now)) {
        match hs.step(mut rx, mut tx)? {
            Progress.Established { session, peer } => break session
            Progress.NeedMore { hs: waiting } => {
                Net.write(mut tx)
                if Net.read(mut rx) == 0 { fail Error.Truncated { at: waiting.abort() } }
                continue(waiting)
            }
        }
    }
}
```

Call `tx.reserve(tls.sealed_len(plain.len))` before `session.seal(plain, mut tx)`. Writes become
records of at most 16,384 content bytes. The receiver checks the 16,640-byte ciphertext ceiling
before opening, then the 16,385-byte inner limit **including** type and padding after
authentication.

`session.update_keys(.Requested, mut tx)` appends KeyUpdate under the current write key then
switches to the next at sequence zero; `.NotRequested` rotates only sending. `open` handles peer
updates, replying in `tx`; flush `tx` even with no app data. Writes rotate at 2²³ records; `open`
requests `KeyUpdate(update_requested)` once per epoch at 2²³ and fails `SeqOverflow`
(`internal_error`) before decrypting at 2²⁴ (§5.5).

A peer `KeyUpdate(update_requested)` is answered once. While its answer sits at `tx`'s tail
(`0 < tx.len() <= saved.len`, tag unsent), further requests ratchet the read key without a reply
(§4.6.3). `open` checks the saved answer's trailing 16-byte AEAD tag (or remaining suffix <16); partial drains
set `saved.len = tx.len()`; the note clears on full drain (`tx.len() == 0`), growth past
`saved.len`, another buffer with nonmatching tail, or an appended trailing record (`.Requested`,
`seal`, `seal_pair`, `seal_empty`, teardown).

A session ends with `close_notify` or `abort`. EOF before authenticated `close_notify` is
truncation: `mark_failed` wipes both keys and exhausts both sequence numbers in place, so later
`seal`/`open` fails `SeqOverflow`. On `open` failure, send the pending alert and abort.

```sh
blood map pkg/tls
blood test pkg/tls/
```

## Record protection

Plain Blood with no C sources and no secret-indexed memory table
lookups. Both AES-GCM and ChaCha20-Poly1305 check the whole 16-byte tag in constant time with `ct_eq16` (stitched SIMD
`chacha20_poly1305_open` writes into `out`'s spare tail then calls `Bytes.truncate_zeroize` on tag
mismatch before returning).
