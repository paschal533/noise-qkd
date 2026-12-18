# NoiseQKD in the symbolic model

Two ProVerif models of the handshake, and a script that runs each with every
combination of X25519, ML-KEM-768 and the QKD keys broken.

- `noiseqkd_passive.pv`: an attacker who records handshakes and cannot
  touch them.
- `noiseqkd.pv`: an attacker who owns the network, can pose as anyone whose
  secrets it has, and can register identities of its own with the key
  manager.
- `run_models.py`: `python3 formal/run_models.py passive` or `active`.

Each model's header lists what it leaves out. The symbolic model treats the
hash, HKDF and the cipher as perfect, so a "holds" below is a statement
about the design of the message flow and says nothing about key lengths or
about the code.

"Broken" means broken from the start: the attacker is given every X25519
secret of the honest peers (ephemeral and static), or every ML-KEM
decapsulation key, or every key the key manager issues to them.

## Results

ProVerif 2.05 on 2026-12-18, in WSL on a machine with 8 GB for it.

### Attacker who only listens

| Broken | Session secret |
|---|---|
| nothing, or any one, or any two | stays secret |
| all three | learned |

This is the "record now, decrypt later" case, and it matches the claim that
the session stays confidential while any one of the three is unbroken. Each
of the eight runs takes about ten seconds.

### Attacker who acts during the handshake

S1 and S2: what the initiator and the responder send under their transport
keys to an honest peer stays secret. A1: an initiator that accepted message
B from an honest peer was talking to that peer. A2: a responder that
finished with an honest peer agrees with it on the key ID, the QKD key and
the handshake hash.

| Broken | S1 | S2 | A1 | A2 |
|---|---|---|---|---|
| nothing | holds | holds | holds | holds (1) |
| X25519 | holds | holds | **fails** | holds |
| ML-KEM | holds (1) | holds (1) | holds (1) | no answer |
| QKD | holds | holds | holds | no answer |
| X25519 and ML-KEM | holds | holds | **fails** | no answer |
| X25519 and QKD | **fails** | **fails** | **fails** | **fails** |
| ML-KEM and QKD | holds | holds | holds | no answer |
| all three | **fails** | **fails** | **fails** (2) | **fails** (2) |

(1) Not answered directly. It follows from a row where more is broken: the
models differ only in what the attacker is handed, so a property that holds
with more handed over holds with less.
(2) By the same argument the other way round, from the row above it.

"No answer" means ProVerif reached the limit it was given (45 minutes, or 3
to 4.5 GB of memory) before it answered. It is neither a proof nor an
attack.

## What the table says

1. **Against an attacker who acts, ML-KEM alone is not enough.** With X25519
   and the QKD keys both broken, the attacker poses as the responder: it has
   the responder's static X25519 key, it makes the ML-KEM ciphertext itself,
   and it has the QKD key. ML-KEM in this handshake is used between
   ephemeral keys only, so it protects against recording and proves nothing
   about who is at the other end. The same is true of NoiseHFS, without the
   QKD part.
2. **The QKD key stands in for authentication when X25519 is broken.** With
   X25519 broken, and even with ML-KEM broken as well, both secrecy
   properties still hold: the attacker can pose as the responder (A1
   fails), but it cannot get the QKD key, which the key manager gives only
   to the two SAEs named for it, so it cannot compute the transport keys.
   This rests on the key manager checking who asks. The mock key manager
   does not.
3. **The initiator can finish a handshake with nobody.** A1 failing while
   S1 holds is the model's view of "the initiator gets no confirmation" in
   the spec: the initiator's data is safe, but it has no proof anyone
   received it.
4. **Swapping key IDs does not work in the two cases that were answered.**
   A2 holds with nothing broken and with X25519 broken, with an attacker
   that owns an SAE and can ask the key manager for keys of its own. A2 is
   unanswered in four cases.

## What is not shown

- That the handshake can run to its end in the model with nothing broken.
  ProVerif found a complete run with X25519 broken, with X25519 and ML-KEM
  broken, and with X25519 and QKD broken; asked about the model with
  nothing broken it ran out of 3 GB. A property about a responder that
  finishes is only as good as the fact that it can finish.
- A peer that both starts and answers handshakes. That model did not finish
  in 15 minutes.
- Injective agreement (each responder finish matched to a different
  initiator send). The query was dropped after it did not finish.
- Everything in the "not modelled" list at the top of `noiseqkd.pv`, first
  among it one-time delivery of a key.

## Related work

- Hövelmanns, Planken, Schaffner, Verschoor, "QKD Oracles for Authenticated
  Key Exchange", arXiv 2509.12478: a computational model of key exchange
  with an ETSI 014-like QKD oracle, and attacks on combiners that do not
  bind the key ID.
- Kobeissi, "FATT Chance", ePrint 2026/1147, and github.com/symbolicsoft/reftls:
  ProVerif models of hybrid ML-KEM in TLS 1.3 with broken components, the
  approach followed here.
- Noise Explorer, github.com/symbolicsoft/noiseexplorer: ProVerif models of
  the Noise patterns. These models were written from `noiseqkd.nim`, not
  generated by it.
