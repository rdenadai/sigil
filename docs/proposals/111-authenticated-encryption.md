---
sep: 111
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [security, serialization]
depends-on: [061, 094]
related: [072, 084]
---

# Authenticated Encryption

> **Status:** accepted on 2026-12-29. Implementation tracked in [#739](https://git.rdenadai.dev/rdenadai/sigil/issues/739).

## Motivation

[SEP-084](084-digests-and-passwords.md) provides digests, HMAC and password
helpers. Applications that need authenticated encryption currently have to own
the native integration, the nonce lifecycle and the handling of unauthenticated
output.

A server may write an encrypted file today and read it after a restart. It
must be able to rotate its writing key while continuing to read old files.
The caller supplies an application context, for example the account and file
identifier, so a file copied to a different context fails authentication.
The caller remains responsible for detecting replay of an earlier valid file.

## Interfaces

Use `std.security.aead`. All operations below except `opening_key` and
`encode` return `Result[T, AeadError]`, where `T` is the success type shown.
Keys and envelopes are opaque. A key reference is a name in a configured
protected store, never a password, a path to a plaintext file or raw key bytes.

| Call | Success | Contract |
|---|---|---|
| `generate()` | `SealingKey` | Fresh in-memory key for this process only. |
| `create(name: string)` | `SealingKey` | Atomically create a fresh persistent key and its issuance state. Refuse an existing name. |
| `load(name: string)` | `SealingKey` | Reopen a persistent key with permission to seal. |
| `import_key(reference: string)` | `SealingKey` | Attach an externally provisioned managed key with an authoritative issuance service. |
| `opening_key(key: SealingKey)` | `OpeningKey` | Restrict a handle to decryption. |
| `load_opening_key(name: string)` | `OpeningKey` | Open a stored key with read permission alone, including after rotation. |
| `import_opening_key(data: list[byte])` | `OpeningKey` | Copy a 32-byte external key for reading existing messages. |
| `seal(key: SealingKey, plaintext: list[byte], associated_data: list[byte] = [])` | `Envelope` | Authenticate and encrypt a complete message. |
| `open(key: OpeningKey, envelope: Envelope, associated_data: list[byte] = [])` | `list[byte]` | Release an owned copy only after successful authentication. |
| `encode(envelope: Envelope)` | `list[byte]` | Produce an independent portable byte sequence. |
| `decode(data: list[byte])` | `Envelope` | Validate framing and copy bytes. Authentication happens in `open`. |

## Complete example

Provision `orders-v1` once with `create` in a configured store. The writing
process can return the encoded bytes to a storage layer. A different process
needs only read access. The record identifier stays outside the envelope.

```sigil
import std.security.aead as aead

fn save(data: list[byte], id: list[byte]) -> Result[list[byte], aead.AeadError]:
    let key = try aead.load('orders-v1')
    return Ok(aead.encode(try aead.seal(key, data, associated_data=id)))

fn read(data: list[byte], id: list[byte]) -> Result[list[byte], aead.AeadError]:
    let key = try aead.load_opening_key('orders-v1')
    let message = try aead.decode(data)
    return aead.open(key, message, associated_data=id)

fn main() -> Result[None, Error]:
    try round_trip()
    return Ok(None)

fn round_trip() -> Result[None, aead.AeadError]:
    let data: list[byte] = [byte(1), byte(2), byte(3)]
    let id: list[byte] = [byte(42)]
    let stored = try save(data, id)
    print(try read(stored, id))  # [1, 2, 3]
    return Ok(None)
```

A different identifier yields `AuthenticationFailed`. A missing store must
fail the application explicitly. A silent fallback to an ephemeral key
would leave the next process unable to read the file.

## Semantics

### Portable envelope

The proposed version 1 wire layout uses an exact byte sequence.

| Offset | Bytes | Contents |
|---|---|---|
| 0 | 4 | ASCII `SGAE` |
| 4 | 1 | Version 1, selecting AES-256-GCM |
| 5 | 12 | Nonce issued for this key |
| 17 | N | Ciphertext, possibly empty |
| 17 + N | 16 | Authentication tag |

A complete buffer defines one frame. Compute N from its length only after
checking the 33-byte minimum. Authenticate the five-byte header followed
by the exact associated data. No text conversion or implicit separators
are added. Store key selection metadata separately, bind it into the
application context when appropriate and select the intended key before
opening. Arbitrary key lookup from an untrusted message is never implicit.

### Persistence, ownership and rotation

Require an established protected key store for persistent use. Configure
one adapter, namespace and service identity in trusted deployment settings
before first use. Freeze the selection for that process. Reject ambiguous
settings. Key names select entries only within that namespace. Grant create,
seal and open permissions independently. Never accept credentials in CLI
arguments, messages or key names. In-memory generation needs no store.

A missing or unavailable store fails with `ProviderUnavailable`. Report
`KeyUnavailable` for an absent or inaccessible entry and `UnsafeKeyState`
when the adapter cannot establish continuity. Refuse persistence on
unsupported platforms. Never create a replacement implicitly after a
failed load. A restart must reopen the same version or fail. Rotate by
creating a new version under a distinct name, retiring the old version
for sealing across all handles and preserving authorized reads.

A sealing key has one authority for nonce issuance and usage limits across
all aliases and processes. Reserve each persistent use durably before
encryption. In-memory keys coordinate reservations within their process.
A crash can waste a reservation. Reopening, renaming or importing the same
key cannot reset its state. Reject stale snapshots, uncoordinated replicas,
inherited in-memory sealing handles after fork and external keys whose
prior usage cannot be accounted for. If continuity cannot be established,
keep the old key for opening and provision a fresh key for future writes.

Store operations and sealing that may consult durable state carry the
`Blocking` effect. Keep key material out of formatting, diagnostics and
serialization. Release native resources on the last alias and clear temporary
secret buffers on all exits. An imported byte list remains the caller's
responsibility. The provider must hold tentative plaintext privately until
authentication completes, including for empty plaintext and nonempty context.

## Errors

Follow [SEP-061](061-errors-of-the-standard-library.md). `AeadError.reason`
distinguishes `InvalidFormat`, `UnsupportedVersion`, `InvalidKeySize`,
`AlreadyExists`, `KeyUnavailable`, `UnsafeKeyState`, `LimitExceeded`,
`ProviderUnavailable`, `ProviderFailure` and `AuthenticationFailed`.
Use the last reason for every well-framed message that fails authentication.
Messages expose neither key data nor partial plaintext. Check size, integer
conversion and allocation bounds before work. Never retry by switching the
algorithm or resetting key state.

## Implementation notes

Use [OpenSSL EVP](https://docs.openssl.org/3.0/man3/EVP_EncryptInit/#aead-interface)
through a small native boundary, validating every provider result. Keep
framing, validation and error mapping in Sigil. Probe libcrypto only when
used under [SEP-094](094-native-dependencies.md). Treat the protected store
as a separate integration. An EVP cipher context alone provides no durable
reservation service.

## Decisions and review gates

OpenSSL, persistent keys, managed import and interoperable messages are in
scope. Before accepting an implementation, review the envelope against
independent fixtures, choose the protected store adapter and its
configuration, and specify enforced
message, byte and per-key budgets with the nonce policy against
[NIST SP 800-38D](https://csrc.nist.gov/pubs/sp/800/38/d/final). Require
evidence for restart, concurrent writers, rollback and exhausted budgets.
A backend unable to satisfy these requirements cannot offer managed sealing.

Require a security review independent of the implementer before accepting
the implementation.
Publish a support matrix with tested provider versions, supported operating
systems, deployment settings, authentication and recovery procedures.
Review the lifecycle against [NIST SP 800-57 Part 1](https://csrc.nist.gov/pubs/sp/800/57/pt1/r5/final).
Exercise denied access, revocation on a live handle, store outages before
and after a reservation, restore from backup and read-only access to retired
versions. Record the evidence and unresolved risks in #739. Selecting a
provider and approving its operational limits remain explicit review gates.

## Alternatives considered

Raw key export would require another protection and distribution policy.
Importing arbitrary bytes for sealing would give the runtime no history of
uses under that key. The scoped opening handle covers legacy readers.
Streaming requires an independent framing and release policy and is deferred.

## Performance and validation

Measure time, peak memory and copies for empty, 1 KiB and 1 MiB messages,
separating provider work, encoding and durable reservations. Expect linear
work in payload plus context and linear payload storage. Compare normal and
optimized builds with an EVP harness using identical inputs. Verify published
vectors, independent decoding, wrong context, unknown versions, denied access,
rotation, concurrent aliases, interrupted writes and provider failures.
Test cleanup under sanitizers and check that diagnostics contain no secrets.

## Revision history

### Update — 2026-12-28

- Specified OpenSSL, versioned envelopes and managed persistent keys.
- Required a protected storage provider, lifecycle tests and independent review before
  accepting persistent sealing.
- Indexed the proposal under `security`, `serialization` and recorded prerequisites
  for implementation planning.
- Kept domain errors in example helpers and propagated them through
  `Result[None, Error]` in `main` to use a supported entry point.

### Update — 2026-12-29

- The maintainer endorsed the design in [PR #751](https://git.rdenadai.dev/rdenadai/sigil/pulls/751).
  Formal acceptance still requires independent security review and evidence
  for the protected store, nonce policy and per-key limits in #739.
- Accepted the design. Implementation approval still requires independent
  security review and the evidence listed in #739. No provider or operating
  limits have been approved by this decision.
