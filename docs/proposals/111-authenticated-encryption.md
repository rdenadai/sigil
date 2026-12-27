---
sep: 111
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Authenticated Encryption

> **Status:** proposed. Answers [#739](https://git.rdenadai.dev/rdenadai/sigil/issues/739).

## Motivation

[SEP-084](084-digests-and-passwords.md) provides digests, HMAC and password
helpers. Applications that need authenticated encryption currently have to own
the native integration, the nonce lifecycle and the handling of unauthenticated
output.

## Proposed interfaces

Start with one-shot authenticated encryption, with AES-256-GCM through the
maintained OpenSSL EVP provider API as the initial candidate. Add
`std.security.aead`, with opaque key handles and one envelope format.

| Candidate interface | Behavior |
| --- | --- |
| `aead.generate() -> Result[SealingKey, AeadError]` | Generate a fresh sealing key using the provider's secure entropy. |
| `aead.opening_key(key: SealingKey) -> OpeningKey` | Make a restricted handle for opening data with the same key. |
| `aead.import_opening_key(bytes: list[byte]) -> Result[OpeningKey, AeadError]` | Copy a correctly sized external key for decryption. |
| `aead.seal(key: SealingKey, plaintext: list[byte], associated_data: list[byte] = []) -> Result[Envelope, AeadError]` | Seal with an internally managed nonce and authenticate the optional context. |
| `aead.open(key: OpeningKey, envelope: Envelope, associated_data: list[byte] = []) -> Result[list[byte], AeadError]` | Return plaintext only after successful authentication. |

```sigil
import std.security.aead as aead

fn protect(message: list[byte], context: list[byte]) -> Result[list[byte], aead.AeadError]:
    let key = try aead.generate()
    let sealed = try aead.seal(key, message, associated_data=context)
    return aead.open(aead.opening_key(key), sealed, associated_data=context)
```

## Semantics

The typed envelope identifies the version and contains a nonce, ciphertext
and authentication tag. The first candidate uses the provider's AES-256-GCM
parameters with 32-byte keys, 12-byte nonces and 16-byte tags. Associated data
is authenticated and stays with the application. Applications supply the same
bytes when sealing and opening. Specify a portable envelope encoding if
interoperable stored messages become part of this initial scope.

Public callers cannot provide sealing nonces. Approve the provider-backed nonce
strategy and an enforced per-key message and byte budget before accepting the
design. Aliases share the same key lifetime and budget. Counter reuse, key
export, copying sealing state across processes and importing a key for sealing
are outside this scope. Fail on entropy or provider failure. The initial
sealing handle is for one process lifetime; persistent application keys need
a separately reviewed lifecycle.

Hold all tentative decrypted output inside the native operation until the
provider authenticates the envelope. On failure, discard it and return a
single authentication error for a validly shaped envelope that does not
authenticate. Distinguish format, invalid key size, size limits, unavailable
provider and authentication with stable typed reasons. Check payload and
associated-data sizes before allocating. Keep key material outside diagnostic
text and logs and clean up temporary key and plaintext buffers on every exit.
The API cannot erase a caller-owned source buffer passed for key import.

## Integration and validation

Use the native dependency contract in [SEP-094](094-native-dependencies.md).
Review the result handling against [the OpenSSL EVP AEAD contract](https://docs.openssl.org/3.0/man3/EVP_EncryptInit/#aead-interface).
Confirm the provider, envelope encoding and bounded key lifetime with a
security review before approval. Validate published interoperability vectors,
valid empty messages, wrong context and keys, malformed envelopes, entropy
failure, and cleanup on unsuccessful authentication. Keep streaming, key
derivation and other algorithms out of the first interface.
