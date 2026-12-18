# NoiseQKD: NoiseHFS with a QKD key, for nim-libp2p

Status: experimental and unreviewed. Stage 1, software only: no quantum
hardware has been used, and the keys in every test and in the demo come from
a mock. Nobody other than the author has reviewed the design or the code.
The protocol identifier `/noise-mlkem768-qkd-hfs/0.1.0` and the Noise
protocol name are working names. Neither is registered or specified anywhere
else, there is no libp2p specification for this, and no other implementation
exists.

## Motivation

`NoiseHFS` (see `NOISE_HFS_SPEC.md`) keeps a session confidential while
either X25519 or ML-KEM-768 is unbroken. Both are assumptions about
computational hardness. A key distributed by quantum key distribution (QKD)
rests on something else: the physics of the link, and trust in the devices
and nodes that operate it. `NoiseQKD` mixes such a key into the NoiseHFS
handshake as a third secret, so the session keys depend on all three.

The intent is that the session stays confidential while any one of X25519,
ML-KEM-768 and the QKD key is unbroken, against an attacker who records the
handshake and attacks it later. "What this does not protect" below says
where that statement stops, and what changes for an attacker who can break
X25519 while the handshake runs.

That statement rests on an assumption about HKDF. Each secret enters through
`MixKey`, which is HKDF-SHA256 with the chaining key as salt and the new
secret as input key material. For the QKD key alone to protect the session,
HKDF has to give a pseudorandom output when the chaining key (the salt) is
known to the attacker and only `K` (the input key material) is secret. For
X25519 or ML-KEM-768 alone to do so, it has to stay pseudorandom when the
chaining key is secret and the later inputs are known. Needing both
directions is usually called the dual-PRF assumption on HMAC. It is a
commonly used assumption about HMAC, not a proven property of SHA-256.
Hybrid designs for TLS 1.3 also feed several secrets through an HKDF key
schedule, but their analyses are not for this pattern and are not relied on
here. The QKD-only case also needs `K` to be 256 uniformly random bits. That
is the key manager's job and nothing here checks it. No security analysis of
this pattern exists.

## Algorithm suite

`Noise_XXhfs_25519+MLKEM768+QKD014_ChaChaPoly_SHA256`

| Primitive | Choice |
|---|---|
| Classical DH | X25519 |
| PQC KEM | ML-KEM-768 (FIPS 203), raw |
| QKD key | 256 bits, from a key manager through ETSI GS QKD 014 |
| AEAD | ChaCha20-Poly1305 |
| Hash | SHA-256 |

The QKD key is a custom token and not the Noise `psk` modifier. A `psk`
has to be known to both sides before the message that uses it is read. Here
the responder learns which key to fetch from the very message that mixes it
in.

The handshake has four messages. An earlier form of this design, which
never left the author's machine, put `qkem` in the third message, ahead of
the initiator's identity. The responder then had to ask its key manager for
a key before it knew who was asking. The identifier was not changed when the
message moved, since no one else can hold the earlier form.

## Handshake pattern

```
Noise_XXhfs_25519+MLKEM768+QKD014_ChaChaPoly_SHA256:

  -> e, e1
  <- e, ee, ekem1, s, es
  -> s, se
  -> qkem
```

Messages A, B and C are the NoiseHFS messages, byte for byte in layout.
Their contents differ because the handshake hash starts from this protocol
name. Message D is new. The initiator sends it after message C without
waiting for anything from the responder, so the handshake still takes one
and a half round trips. Two messages in a row from one side is not a Noise
pattern as the Noise specification writes them, and no analysis of this one
exists.

| Token | Operation |
|---|---|
| `e`, `e1`, `ee`, `ekem1`, `s`, `es`, `se` | As in `NOISE_HFS_SPEC.md` |
| `qkem` | Initiator: get a key `K` and its ID from the key manager; `EncryptAndHash(key ID)` then `MixKey(K)`. Responder: `DecryptAndHash`, get `K` by its ID in the name of the peer that signed message C, `MixKey(K)` |

### Wire format

Messages A, B and C: see `NOISE_HFS_SPEC.md`. The payload of message C is
the initiator's signed identity, as there.

```
Message D (initiator -> responder):
  [32 B]   qkemBytes = EncryptAndHash(key ID)
  [16 B]   EncryptAndHash(empty payload)      (an AEAD tag, keyed by K as well)

key ID:
  [16 B]   UUID, raw bytes in network order
```

`qkemBytes` is the key ID plus a 16 byte AEAD tag, so message D is always 48
bytes. A responder rejects any other length.

Like every handshake message, message D follows a 2 byte length. With it
the handshake is 50 bytes longer than NoiseHFS.

The token does not say whose key it names. The responder already knows: the
initiator signed message C, and its SAE ID is its peer id (next section). A
deployment in which SAE IDs are not peer ids would need a mapping from one
to the other at the responder, or the SAE ID back in the token. Neither is
specified.

### SAE IDs

In stage 1 a node's SAE ID is its libp2p peer id in its usual string form
(for example `12D3KooW...`). The initiator asks its key manager for a key
shared with the responder's SAE ID, so it must know the peer id it is
dialling: an initiator that is not given one fails before sending anything.

### `qkem` token ordering

The initiator's `qkem` step runs in exactly this order:

```
1. (keyId, K) = provider.getKey(responderSaeId)
2. qkemBytes  = EncryptAndHash(keyId)           # under the se-derived key
3. MixKey(K)                                    # AFTER encrypting the token
```

and the responder mirrors it:

```
1. keyId = DecryptAndHash(qkemBytes)
2. K = provider.getKeyWithId(initiatorSaeId, keyId)
3. MixKey(K)
```

where `initiatorSaeId` is the peer id whose signature in message C was
verified when message C arrived.

This is the `ekem1` rule again. Mixing `K` before the token is encrypted
on one side only produces divergent chaining keys and breaks the handshake.
`K` must be exactly 32 bytes; any other length from the key manager ends
the handshake.

### Key confirmation

The empty payload of message D is the first thing encrypted after
`MixKey(K)`. A responder whose `K` differs from the initiator's fails the
AEAD tag check on it and ends the handshake.

This is one-sided. Message D is the last message of the pattern, so the
initiator's handshake returns before the responder has checked anything, as
it does in XX and in NoiseHFS. An initiator whose responder had no such key,
or a different one, finds out on its first read from the connection, which
fails because the responder has hung up.

### Whose key is spent

The responder verifies the signature in the payload of message C when that
message arrives, before it reads message D. The signature ties the identity
to a static key; that the peer holds that static key is shown when the
payload of message C decrypts, since `se` is mixed before it. The key manager
is asked only after both. It is asked
for the key in the name of that peer id and no other, so a peer cannot have keys
looked up in another's name. A peer that got hold of a key issued to another
SAE cannot use it under its own identity either: the key manager is asked
for that key ID as issued to the authenticated peer, and has none.

### Failure

Nothing continues without `K`. A key manager that refuses, has no key,
returns a key of the wrong length or does not answer within the provider
timeout (10 seconds by default) ends the handshake with
`NoiseQKDHandshakeError`. So does a `qkem` token from an address that has
used up its key lookups: see "What this does not protect". There is no
fallback to NoiseHFS inside the handshake.

## Key delivery: ETSI GS QKD 014

`noise_qkd/qkd014.nim` defines the provider interface, with two calls
that map onto the key delivery API of ETSI GS QKD 014:

| Provider call | ETSI method | Caller |
|---|---|---|
| `getKey(peerSaeId)` | Get key | initiator (master SAE) |
| `getKeyWithId(peerSaeId, id)` | Get key with key IDs | responder (slave SAE) |

The HTTP provider sends:

```
GET  {kme}/api/v1/keys/{slave_SAE_ID}/enc_keys?number=1&size=256
  -> {"keys":[{"key_ID":"<uuid>","key":"<base64, 32 bytes>"}]}

POST {kme}/api/v1/keys/{master_SAE_ID}/dec_keys
  body {"key_IDs":[{"key_ID":"<uuid>"}]}
  -> {"keys":[{"key_ID":"<uuid>","key":"<base64, 32 bytes>"}]}
```

These paths, methods and JSON field names were checked against ETSI GS QKD
014 V1.1.1 (2019-02), clauses 5.3, 5.4 and 6.2 to 6.5. They needed no
correction. Points from the document that matter here:

- `size` is in bits (clause 6.2), hence 256.
- The SAE ID in the path is URL-encoded (clauses 5.3, 5.4).
- A simple "Get key" request may be a GET with `number` and `size` as query
  parameters; "Get key with key IDs" may be a GET only for a single key ID
  (clauses 6.2, 6.4). This client uses GET for the first and POST for the
  second.
- Errors are HTTP 400, 401 or 503, with a JSON body holding a `message`
  (clause 6.5). The client reports the status and the message.
- A response that does not hold exactly one key, or whose key is not 32
  bytes, or (for the second call) whose `key_ID` is not the one asked for,
  is refused.

Clause 5.1 requires HTTPS with TLS 1.2 or higher and mutual
authentication, by which the key manager identifies the calling SAE. The
client is in two parts, so that the first can be used and reviewed without
the second:

- `qkd014.nim`: `HttpQkdProvider.new(baseUrl)` speaks plain HTTP and
  presents no credentials. It is for the mock key server on the same machine
  and must not be pointed at anything else. The demo and the mock use this
  form. `new` also takes a `connections` argument, the procedure that opens
  the connection for each request; it is the `provider` argument of the
  chronos HTTP session, passed through.
- `qkd014_tls.nim`: `tlsClientConnections(tls)` is such a procedure. It
  speaks HTTPS and presents a client certificate (`QkdTlsConfig`:
  certificate, private key, trust anchors for the key manager's
  certificate), and refuses an address that is not `https`.
  `HttpQkdProvider.new(baseUrl, tls)` is short for passing it. TLS is that
  of chronos and BearSSL, which is TLS 1.2 only. A connection is kept after
  a request and carries the next one, if the key manager leaves it open and
  it has not been idle for longer than `QkdTlsConfig.keepAlive` (30 seconds
  by default; zero opens a connection for each request). A kept connection
  that the key manager has closed is not used again. A key manager that
  closes one at the moment a request is sent fails that request, and the
  handshake that asked for the key.

What has been checked of the second part: against a test server, a key is
fetched, a second request goes over the connection of the first, a
connection the server closed or that was idle too long is not used again, a
key manager whose certificate is not trusted is refused, and a
server that requires a client certificate accepts the one configured and
rejects another. The last of these was a manual run against a Python
server, since the TLS server in chronos cannot ask for a client certificate,
so no test in this repository covers it. It has not been run against a real
key manager. Two limits: the caller has to build the trust anchors, because
chronos has no function that reads them from a certificate file, and the
connection is opened by code in `qkd014_tls.nim` that stands in for the one
in the chronos HTTP client, which cannot be given a client certificate. That
code fills in chronos types whose fields are exported and not documented. If
chronos comes to accept a client certificate itself, the module shrinks to a
call of it and its callers do not change.

## Implementation

- `noise_qkd/qkd014.nim` - `QkdKeyProvider` and its two
  implementations: `MemoryQkdProvider`, where providers that share a
  `QkdMemoryStore` agree on keys, for tests; and `HttpQkdProvider`, built on
  the `chronos` HTTP client that nim-libp2p already depends on.
- `noise_qkd/qkd014_tls.nim` - connections with a TLS client
  certificate for `HttpQkdProvider`.
- `noise_qkd/noiseqkd.nim` - the `NoiseQKD` connection
  encrypter. It is a copy of `noisehfs.nim` with the `qkem` token added, so
  `noisehfs.nim` and `noisecommon.nim` are unchanged.
- `noise_qkd/noiseqkdlimit.nim` - the limit on key lookups a
  responder makes for one address.
- `noise_qkd/node.nim` - `mountNoiseQKD`, which adds NoiseQKD to a built
  switch ahead of its other secure channels. nim-libp2p's `SwitchBuilder`
  has a fixed list of secure channels and cannot be given another.
- `demo/` - a mock key manager in Python and a two-process
  demo.

## Negotiation and downgrade

When a switch mounts several of them, NoiseQKD is proposed first, then
NoiseHFS, then `/noise`: `mountNoiseQKD` puts it at the head of the list. Two peers
that both mount NoiseQKD use it; a peer without it gets the best of the
rest.

As with NoiseHFS, that fallback is not downgrade-protected.
multistream-select runs in the clear before any handshake and its choice is
not bound into the Noise transcript, so an attacker who can modify traffic
while the connection is being set up can make both peers settle on NoiseHFS
or `/noise`. A node that must not open a session without a QKD key mounts
NoiseQKD alone. QUIC is outside all of this, as described in
`NOISE_HFS_SPEC.md`.

Once NoiseQKD is selected there is no fallback: a dial fails when no key can
be had.

## What this does not protect

**The QKD key is only as good as everything that handles it.** The key
reaches the node from a key manager, over a local API. ETSI GS QKD 014
assumes the key manager, the node and the site they share are secure, and
that every trusted node on the QKD path is. Whoever can read the key
manager's store, or the traffic between a node and its key manager, has the
key. In stage 1 that traffic is plain HTTP on the loopback interface and the
keys come from a file.

**Only what follows `MixKey(K)` depends on the QKD key.** That is the
transport keys. Messages B and C, with both peers' signed identities, and
the `qkem` token itself are encrypted under keys derived from X25519 and
ML-KEM-768 alone. Someone who breaks both learns the
identities of the two peers and the key ID. They do not learn
`K`, which never crosses the connection.

**Neither side asks for a key before it knows its peer, and peer ids are
free.** The initiator verifies the responder's signed identity from message
B before it asks its key manager for anything, as `/noise` in this
repository does and NoiseHFS does not. Someone who answers a dial and is not
the peer that was dialled therefore costs the initiator no key. The
responder verifies the initiator's identity from message C before it asks
for the key `qkem` names, and asks in that identity's name. What
this settles is whose keys are asked for. It does not settle who may ask:
nothing here keeps a list of peers that are allowed a key, and anyone can
make a peer id. A peer needs a valid key ID, issued for this responder and
for its own SAE, to make the responder spend a key, and the supply of keys
is finite: a dial fails when it runs out. A key ID that names no key waiting
for this responder costs it a request to its key manager and no key: the
in-memory provider and the mock key manager refuse such a request and give
nothing out. Whether a real key manager does the same has not been checked.

The responder limits how many such requests one address can cause. A key
lookup is charged to the address the connection came from, before the key
manager is asked, and the charge is given back when the handshake completes
with the tag check passed. A lookup that ends any other way (no such key,
a key that fails the tag check, a key manager that fails or does not
answer) stays charged for one minute. A message D that fails before the
lookup, for instance on its length, is not charged. An
address with five lookups charged gets no more: its handshakes fail with
`NoiseQKD qkem, too many failed key lookups from this address` and the key
manager is not asked. Both numbers are `QkdLookupLimit`, set through
`NoiseQKD.new` or `mountNoiseQKD`. They are a first guess and no deployment
has informed them. An IPv4 address counts by itself and an IPv6 address by
its /64. Connections with no IP address to go by, relayed ones among them,
are counted as one source. Three things this does not do: it does not stop
someone with many addresses; it does not tell a peer's fault from the key
manager's, so a key manager that is down uses up the allowance of honest
peers for a minute; and peers behind one address share one allowance. At
most 4096 sources are remembered, and when that table is full a source not
in it gets no lookup until charges expire.

**The initiator gets no confirmation.** See "Key confirmation".

**Authentication is that of NoiseHFS.** A peer still proves its identity by
a signature over its static X25519 key that contains nothing from the
session; see "What this does not protect" in `NOISE_HFS_SPEC.md`. The QKD
key adds something only where the key managers enforce who may have a key:
a key manager that delivers a key to the two SAEs named for it, and to no
one else, keeps an impersonator from computing the session keys. The mock
key manager does not enforce this.

**ML-KEM does not authenticate.** It is used between ephemeral keys only.
An attacker who can break X25519 at the time of the handshake has the
responder's static key and can pose as the responder; ML-KEM does nothing
against that. What still keeps such an attacker from the session keys is
the QKD key, under the condition in the paragraph above. So against an
attacker who acts during the handshake, the session is confidential while
X25519 or the QKD key holds, and ML-KEM alone is not enough. The ProVerif
models in `formal/` give this result; `formal/README.md` has the table and
what the models leave out.

**Copies of the key in memory.** `K` is wiped from the handshake state
right after it is mixed in and on every exit path. The provider interface
returns it by value through a future, and the HTTP provider parses it out of
JSON, so further copies exist that this code cannot reach to wipe. They
last until the memory is reused.

**Key supply.** Every handshake spends one 256 bit key. Nothing here
rations keys, reuses them or falls back when there are none.

## Interoperability status

There is one implementation, this one, and it has only been run against
itself: in `tests/test_noiseqkd.nim` with the in-memory
provider, including against an initiator written out token by token in the
test (which shares its reading of this document with the implementation,
having the same author), and in the `demo/` programs with two processes and two mock
key managers on one machine. It has not been run against a real key
manager.
