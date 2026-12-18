# Interop with a key manager this project did not write

`kme_interop.nim` runs one NoiseQKD handshake in which each node asks its own
ETSI GS QKD 014 key manager for the key, over HTTPS with a client
certificate. `next_door.py` sets that up against
[next-door-key-simulator](https://github.com/CreepPork/next-door-key-simulator)
(MIT, commit `800efac` of 2026-01-20), which is not part of this repository.

```
git clone https://github.com/CreepPork/next-door-key-simulator
python -m venv sim-env
sim-env/bin/pip install -r next-door-key-simulator/requirements.txt
cd interop && nim c -d:release kme_interop.nim && cd ..
python interop/next_door.py next-door-key-simulator sim-env/bin/python
```

It needs the demo programs built (see `demo/README.md`) and `openssl` on the
path. It makes two identities, a throwaway certificate authority, and a
certificate for each node whose common name is the node's peer ID, since
that is the SAE ID NoiseQKD uses and the simulator takes the SAE ID from the
certificate.

## Result

Run on 2026-12-18 on Windows 11, Python 3.13, with the simulator's pinned
requirements:

| Simulator's default key size | Request for a new key | Result |
|---|---|---|
| 256 bits | GET | handshake completed |
| 32 bits (the simulator's own default) | POST with `{"number": 1, "size": 256}` | handshake completed |
| 32 bits | GET with `?number=1&size=256` | no handshake: the key is refused as not 256 bits |

So: `getKey` by GET or POST, `getKeyWithId` by POST, the UUID key IDs, the
base64 keys, mutual TLS, and the peer ID as SAE ID all work unchanged. The
third row is why `HttpQkdProvider.postGetKey` exists.

## What the simulator does differently

None of this is a fault in NoiseQKD, and some of it is a fault in neither.

- **GET ignores `number` and `size`.** It returns one key of the default
  size. The standard (clause 6.2) lets a client send these in the URL of a
  GET. Use `postGetKey` with this simulator unless its default is 256 bits.
- **A second new key for the same pair of SAEs discards the first.** With
  two keys asked for and neither collected yet, collecting the first is
  answered 400 and only the second can be had. Two handshakes between the
  same two nodes that overlap in time would lose one. Seen with a direct
  request to the simulator, not through NoiseQKD.
- **A key ID that was already collected, or never existed, is answered 401**
  with "The given master_sae_id is not involved in any key exchanges" when
  nothing else is outstanding for the pair, and 400 otherwise. NoiseQKD
  treats every answer but 200 as no key, so both end the handshake.
- **It checks certificates strictly under Python 3.13.** Certificates
  without key identifiers are refused, also between the two key managers.
  `next_door.py` adds the extensions.
- **Two key managers started at the same moment can wait on each other for
  ever:** each holds a lock while it asks the other for its status. The
  script starts them five seconds apart.
- **It prints every key to its log.** It is a simulator.

## What this does not show

- Nothing about a real key manager or a real QKD link.
- The key manager's certificate is not checked by `kme_interop` (the
  `NoVerifyHost` flags). Trust anchors from a PEM file are not wired up.
- One simulator. `qkd_kme_server` (Rust), `etsi-qkd-rest` and others were
  not run.
- One finding about our side: the TLS library under chronos does not read a
  PEM file with Windows line ends. `kme_interop` strips them; a caller of
  `qkd014_tls` has to do the same.
