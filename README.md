<h1 align="center">NoiseQKD</h1>

<p align="center">
  An experimental libp2p handshake that mixes a QKD key into the post-quantum Noise handshake,<br>
  with the software for a BB84 teaching rig that makes the keys.
</p>

<p align="center">
  <a href="https://github.com/paschal533/noise-qkd/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/paschal533/noise-qkd/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Licence: MIT or Apache-2.0" src="https://img.shields.io/badge/licence-MIT%20or%20Apache--2.0-blue">
  <img alt="Status: experimental" src="https://img.shields.io/badge/status-experimental-orange">
  <img alt="Nim 2.2.14" src="https://img.shields.io/badge/nim-2.2.14-f3d400">
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-3776ab">
</p>

<p align="center">
  <img src="docs/img/overview.svg" alt="Alice sends polarised pulses to Bob over a simulated link. Both end up with the same keys, each side's key manager serves them, and a libp2p dialer and listener mix the key into the NoiseQKD handshake. Only the key ID crosses the network." width="900">
</p>

> [!WARNING]
> **This is a teaching testbed, not a secure link, and it is not QKD.** The
> rig uses a simulation today and ordinary classical light later, never single
> photons, so anyone who taps the beam can read every key bit without being
> noticed. The handshake pattern has had no security analysis. The key
> managers are mocks of the ETSI GS QKD 014 key delivery interface, not
> conformant ones. Nobody other than the author has reviewed the design or the
> code. Use this to learn and to experiment. Do not use it to protect anything.

## Start here

The contribution is the handshake, about 500 lines of Nim and its spec.
Everything else is there to exercise it.

1. [`docs/NOISE_QKD_SPEC.md`](docs/NOISE_QKD_SPEC.md): what the handshake is,
   the wire format, what it does and does not protect, and what has not been
   checked.
2. [`noise_qkd/noiseqkd.nim`](noise_qkd/noiseqkd.nim): the handshake. It is
   nim-libp2p's NoiseHFS (`noisehfs.nim`) with one token added, `qkem`, in a
   fourth message. Comparing the two files shows the whole change.
3. [`noise_qkd/qkd014.nim`](noise_qkd/qkd014.nim): the key provider interface
   and the client for the ETSI GS QKD 014 calls.
   [`noiseqkdlimit.nim`](noise_qkd/noiseqkdlimit.nim) is the limit on key
   lookups.
4. [`tests/test_noiseqkd.nim`](tests/test_noiseqkd.nim): includes an initiator
   written token by token from the spec, run against the real responder.

The BB84 software, the TLS client certificate module (`qkd014_tls.nim`), the
benchmark, the interop test, the ProVerif models and the Raspberry Pi plan
can all be skipped on a first read.

## How it works

There are three stages, and each one only talks to the next through a narrow
interface.

| Stage | What happens | Where |
|---|---|---|
| 1. BB84 | Two sides turn pulses into identical 256-bit keys: sifting, an error estimate, error correction, privacy amplification | [`bb84-rig/`](bb84-rig/) |
| 2. Key delivery | Each side's key manager serves its copy of the keys through the ETSI GS QKD 014 calls, over HTTP on the local machine | [`bb84-rig/bb84/kme_store.py`](bb84-rig/bb84/kme_store.py), [`demo/kme_mock.py`](demo/kme_mock.py) |
| 3. Handshake | The dialer gets a key and its ID, sends the ID inside the handshake, and the listener collects the same key by that ID. Both mix it in | [`noise_qkd/`](noise_qkd/) |

The key itself never crosses the network. The handshake code knows nothing
about BB84: it only asks a key manager for a key.

### The handshake

`Noise_XXhfs_25519+MLKEM768+QKD014_ChaChaPoly_SHA256`, protocol id
`/noise-mlkem768-qkd-hfs/0.1.0`. The first three messages are nim-libp2p's
hybrid post-quantum handshake (NoiseHFS). The fourth is new.

```mermaid
sequenceDiagram
    autonumber
    participant KA as Dialer's key manager
    participant I as Dialer
    participant R as Listener
    participant KB as Listener's key manager

    I->>R: A: e, e1
    R->>I: B: e, ee, ekem1, s, es, signed identity
    Note over I: verifies the listener's identity
    I->>R: C: s, se, signed identity
    Note over R: verifies the dialer's identity
    I->>KA: get a key shared with the listener
    KA-->>I: key K and its 16 byte ID
    I->>R: D: qkem (the key ID, encrypted), then a tag keyed by K
    Note over I: MixKey(K)
    R->>KB: get the key with this ID, issued to this dialer
    KB-->>R: key K
    Note over R: MixKey(K), then checks the tag
```

The session keys depend on X25519, on ML-KEM-768 and on the QKD key. The
intent is that the session stays confidential while any one of the three is
unbroken, against someone who records the handshake and attacks it later.
Someone who can break X25519 while the handshake runs can pose as the other
peer; the QKD key still protects the session then, and ML-KEM alone does
not. A symbolic model of the handshake agrees on both points:
see [formal/](formal/README.md). The spec says what the statement assumes
and where it stops:
see [What this does not protect](docs/NOISE_QKD_SPEC.md#what-this-does-not-protect).

## What the simulation shows

Every figure below comes from a command in this repository. `--seed` fixes
the noise of the simulated link and nothing else: the bits and bases the two
sides choose come from the system's random source, as they must, so the
counts move a little from one run to the next. The ranges given are what
repeated runs produced. They describe how the software behaves over a
simulated link. They say nothing about real detectors.

### An eavesdropper is noticed

<p align="center">
  <img src="docs/img/eavesdropper.svg" alt="With no eavesdropper the measured error rate is about 1 percent and about 30 keys are made. With an eavesdropper who intercepts and resends every pulse it is about 25 percent, above the 11 percent limit, and no keys are made." width="900">
</p>

```bash
cd bb84-rig
python -m bb84.run_sim --out-dir run1             # QBER 0.8 to 1.3%, 29 to 31 keys
python -m bb84.run_sim --out-dir run2 --eve 1.0   # QBER 24 to 26%, 0 keys
```

Ten runs of the first command and five of the second gave those ranges.

### Decoy states and a photon-number-splitting attack

A weak laser pulse sometimes holds more than one photon, and an eavesdropper
can keep the spare. The single-photon version of the rig sends each pulse at
one of three brightnesses and uses the detection rate of each to bound how
many detections came from single-photon pulses. Only that share becomes key.

<p align="center">
  <img src="docs/img/decoy.svg" alt="Keys from one block of two million pulses, in typical runs: about 91 at 3 dB of loss, about 37 at 6 dB, about 9 at 10 dB, none at 15 dB, and none at 10 dB under a photon-number-splitting attack." width="900">
</p>

```bash
python -m bb84.run_decoy --out-dir d1 --loss-db 10          # 8 or 9 keys
python -m bb84.run_decoy --out-dir d2 --loss-db 10 --pns    # 0 keys
```

Three runs at each loss gave 89 to 93 keys at 3 dB, 36 or 37 at 6 dB, 8 or 9
at 10 dB and none at 15 dB. Three runs of the attack gave none.

In the attack run the signal pulses are detected as often as on an honest
channel (about 2.5e-2 of them either way), but the decoy pulses are detected
about four times too rarely (1.1e-3 to 1.2e-3 against about 5.0e-3). The bound on the
single-photon share falls to zero and no key is made.

The decoy-state numbers use a simple allowance for finite statistics (five
standard deviations on each measured rate), not a finite-key security proof.

### A three-node trusted relay

```mermaid
flowchart LR
    A["Node A"] <-->|"decoy-state BB84 link"| B["Node B, the relay"]
    B <-->|"decoy-state BB84 link"| C["Node C"]
    A -.->|"end-to-end key, carried hop by hop under one-time pads"| C
```

```bash
python -m bb84.run_network --out-dir net1 --keys 2 --loss-db 6 6   # 2 keys relayed
```

A and C have no link of their own. B carries a key between them, encrypted on
each hop with a link key and authenticated with a second one. B sees every
relayed key: that is what a trusted relay is. Carrying one key costs each
link two of its own, and each end of a link may send with only half of the
link's keys, so a link that makes few keys relays fewer. The end-to-end run in CI
completes a NoiseQKD handshake between A and C with a key relayed this way.

### Handshake cost

Median time for a whole handshake on the loopback interface, initiator's
side, 1000 rounds, five passes, the three handshakes taken in turn inside
each round. Windows x64, background load not measured, so treat these as
indicative. The full output is in
[`bench/results-2026-12-18.txt`](bench/results-2026-12-18.txt).

| Handshake | Median over the five passes |
|---|---|
| `/noise` (X25519) | 1.59 to 1.67 ms |
| NoiseHFS (X25519 + ML-KEM-768) | 1.88 to 1.96 ms |
| NoiseQKD, keys from memory | 1.99 to 2.07 ms |

The NoiseQKD row leaves out the key manager. One key fetch over plain HTTP on
the same machine had a median of 0.45 to 0.50 ms, and one over HTTPS on a
connection that was kept open 0.26 to 0.33 ms.

### What a symbolic model says

Two ProVerif models of the handshake are in [`formal/`](formal/), run with each combination of X25519,
ML-KEM-768 and the QKD keys given to the attacker.

- **An attacker who records and attacks later** learns the session secret
  only when all three are broken.
- **An attacker who acts during the handshake** learns it when X25519 and
  the QKD keys are both broken, whatever the state of ML-KEM. ML-KEM is used
  between ephemeral keys, so it does not show who is at the other end.
- **With X25519 broken, and ML-KEM as well, secrecy still holds** because of
  the QKD key, as long as the key manager gives a key only to the two
  parties named for it.

Several agreement queries got no answer within 45 minutes, and the models
leave out one-time delivery of a key among other things.
[`formal/README.md`](formal/README.md) has the full table and the list of
what is not shown.

### A key manager this project did not write

[`interop/`](interop/) runs a NoiseQKD handshake in which each node asks its
own [next-door-key-simulator](https://github.com/CreepPork/next-door-key-simulator)
key manager over HTTPS with a client certificate. It completes. With the
simulator's default key size of 32 bits the new key has to be asked for with
POST (`HttpQkdProvider.postGetKey`), because the simulator ignores the size
in a GET. [`interop/README.md`](interop/README.md) has the commands, the
results and what the simulator does differently.

## Quick start

### The BB84 part (Python only)

Python 3.9 or later, standard library only.

```bash
cd bb84-rig
python -m bb84.run_sim --out-dir run1              # makes keys
python -m bb84.run_sim --out-dir run2 --eve 1.0    # an eavesdropper: no keys
python -m pytest                                   # needs pytest
```

### The Nim part

Needs Nim 2.2.14 and a C compiler. nim-libp2p is a dependency, pinned in
`noise_qkd.nimble` to the commit this was written against.

```bash
nimble setup -l           # fetches the dependencies, writes nimble.paths
cd tests && nim c -r test_all.nim
cd ../demo
nim c -d:release --outdir:. qkd_listen.nim
nim c -d:release --outdir:. qkd_dial.nim
python run_demo.py        # ends with DEMO_OK
```

On Windows without nasm, add `-d:BORINGSSL_USE_ASM=false` to each `nim c`.

The CI job ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs these
steps on Linux from a fresh checkout, with the BB84 tests and both end-to-end
runs. The badge at the top shows whether it passes. On the Windows development
machine `nimble setup` has not completed: development there used dependency
checkouts already on the machine, listed in a `local.paths` file next to
`config.nims` (one `--path:"..."` line per package, plus `--noNimblePath`).

### Use it in a program

Build a switch as usual, then add NoiseQKD to it:

```nim
import noise_qkd/node

let provider = HttpQkdProvider.new("http://127.0.0.1:9101")
let switch = SwitchBuilder.new().withRng(rng).withPrivateKey(key)
  .withNoiseHFS().withNoise().withTcpTransport().withMplex()
  .withAddress(address).build()
switch.mountNoiseQKD(rng, key, provider)
```

## What has been run, and what has not

| | |
|---|---|
| **Run** on Windows x64 (BoringSSL assembly off) | The Nim tests, the demo on one machine, the BB84 tests, an end-to-end run in which a simulated BB84 run made the key a NoiseQKD handshake then used, and the same with a key relayed across the simulated three-node network |
| **Run** on Windows x64, by hand | The handshake against two key managers of next-door-key-simulator, and the ProVerif models (in WSL). Neither is in CI |
| **Run** on Linux, in CI | The same steps as the first row, from a fresh checkout |
| **Not run** | Anything on a Raspberry Pi, two machines, any real key manager, any hardware |

## Repository layout

| Folder | What it is |
|---|---|
| [`noise_qkd/`](noise_qkd/) | The Nim library: `NoiseQKD`, a secure channel for [nim-libp2p](https://github.com/vacp2p/nim-libp2p), and a client for the ETSI GS QKD 014 key delivery calls |
| [`docs/`](docs/) | The spec: the wire format, what is and is not protected, and what has not been checked |
| [`demo/`](demo/) | Two programs that complete one NoiseQKD handshake, on one machine or two, each with a mock key manager |
| [`bb84-rig/`](bb84-rig/) | BB84 in Python over a simulated optical link, a key store, and a key manager that serves it. Also a simulated single-photon version: decoy-state BB84 and a three-node trusted relay |
| [`tests/`](tests/) | Tests for the Nim library |
| [`bench/`](bench/) | A benchmark of the handshake and of key fetches, with one set of results |
| [`interop/`](interop/) | A handshake against an ETSI GS QKD 014 key manager simulator from another project |
| [`formal/`](formal/) | ProVerif models of the handshake, and their results |
| [`pi-stage/`](pi-stage/) | The plan for running this on two Raspberry Pi 5s, and the parts list for the optical rig: a classical-light bench, then a single-photon stage at 405 nm ([`HARDWARE.md`](pi-stage/HARDWARE.md)). Nothing on the list has been bought or tested |

## Licence

Licensed under either of the MIT licence (`LICENSE-MIT`) or the Apache
Licence, Version 2.0 (`LICENSE-APACHEv2`), at your option.

`tests/tools/`, `tests/stublogger.nim` and `demo/interop_common.nim` are
copied from nim-libp2p, which is under the same two licences, and keep its
copyright notice. `noise_qkd/noiseqkd.nim`, `tests/test_noiseqkd.nim`
and the three `demo/qkd_*.nim` programs are based on nim-libp2p's NoiseHFS
code, tests and interop harness, and carry both notices.
