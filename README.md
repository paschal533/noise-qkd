# NoiseQKD

An experimental libp2p handshake that mixes a key from a QKD key manager into
the post-quantum Noise handshake, and the software for a two-Raspberry-Pi
teaching rig that walks through BB84 from light pulses to that handshake.

**This is not secure and it is not QKD.** The rig uses a simulation today and
ordinary classical light later, never single photons, so anyone who taps the
beam can read every key bit without being noticed. The handshake pattern has
had no security analysis. The key managers are mocks of the ETSI GS QKD 014
key delivery interface, not conformant ones. Use this to learn and to
experiment. Do not use it to protect anything.

Nobody other than the author has reviewed the design or the code.

## Start here

The contribution is the handshake, about 500 lines of Nim and its spec.
Everything else is there to exercise it.

1. `docs/NOISE_QKD_SPEC.md`: what the handshake is, the wire format, what it
   does and does not protect, and what has not been checked.
2. `noise_qkd/noiseqkd.nim`: the handshake. It is nim-libp2p's NoiseHFS
   (`noisehfs.nim`) with one token added, `qkem`, in a fourth message.
   Comparing the two files shows the whole change.
3. `noise_qkd/qkd014.nim`: the key provider interface and the client for the
   ETSI GS QKD 014 calls. `noiseqkdlimit.nim` is the limit on key lookups.
4. `tests/test_noiseqkd.nim`: includes an initiator written token by token
   from the spec, run against the real responder.

The BB84 software, the TLS client certificate module (`qkd014_tls.nim`), the
benchmark and the Raspberry Pi plan can all be skipped on a first read.

## What is here

| Folder | What it is |
|---|---|
| `noise_qkd/` | The Nim library: `NoiseQKD`, a secure channel for [nim-libp2p](https://github.com/vacp2p/nim-libp2p) (`Noise_XXhfs_25519+MLKEM768+QKD014_ChaChaPoly_SHA256`, protocol id `/noise-mlkem768-qkd-hfs/0.1.0`), and a client for the ETSI GS QKD 014 key delivery calls |
| `docs/NOISE_QKD_SPEC.md` | The wire format, what is and is not protected, and what has not been checked |
| `demo/` | Two programs that complete one NoiseQKD handshake, on one machine or two, each with a mock key manager |
| `bb84-rig/` | BB84 in Python over a simulated optical link: sifting, error estimate, error correction, privacy amplification, a key store, and a key manager that serves it. Also a simulated single-photon version: decoy-state BB84 and a three-node trusted relay |
| `tests/` | Tests for the Nim library |
| `bench/` | A benchmark of the handshake and of key fetches, with one set of results |
| `pi-stage/` | The plan for running this on two Raspberry Pi 5s, and the parts list for the optical rig |

## How the pieces connect

```
BB84 run (bb84-rig)  ->  key store  ->  key manager  ->  NoiseQKD handshake
  simulated link          one file       ETSI 014 calls     (noise_qkd, demo)
  today, light later      per side       on 127.0.0.1
```

Each side runs its own key manager. The dialer asks its key manager for a key
and sends the key's ID inside the handshake; the listener collects the same
key from its own key manager by that ID. The key itself never crosses the
network.

## Try the BB84 part (Python only)

Python 3.9 or later, standard library only.

```bash
cd bb84-rig
python -m bb84.run_sim --out-dir run1              # makes keys
python -m bb84.run_sim --out-dir run2 --eve 1.0    # an eavesdropper: no keys
python -m pytest                                   # needs pytest
```

## Build the Nim part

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

`.github/workflows/ci.yml` runs these steps on Linux from a fresh checkout,
with the BB84 tests and both end-to-end runs. The Actions page of the
repository says whether it passes; the README does not claim it does.
`nimble setup` has not completed on the development machine. Development used
dependency checkouts already on the machine, listed in a `local.paths` file
next to `config.nims` (one `--path:"..."` line per package, plus
`--noNimblePath`); that route is the tested one. On Windows without nasm, add
`-d:BORINGSSL_USE_ASM=false` to each `nim c`.

To use the library in a program, build a switch as usual and then add
NoiseQKD to it:

```nim
import noise_qkd/node

let provider = HttpQkdProvider.new("http://127.0.0.1:9101")
let switch = SwitchBuilder.new().withRng(rng).withPrivateKey(key)
  .withNoiseHFS().withNoise().withTcpTransport().withMplex()
  .withAddress(address).build()
switch.mountNoiseQKD(rng, key, provider)
```

## What has been run

On Windows x64, with BoringSSL assembly off: the Nim tests, the demo on one
machine, the BB84 tests, and an end-to-end run in which a simulated BB84 run
made the key a NoiseQKD handshake then used, and the same with a key relayed
across the simulated three-node network. Not run: anything on a Raspberry
Pi or on Linux, any real key manager, any hardware.

## Licence

Licensed under either of the MIT licence (`LICENSE-MIT`) or the Apache
Licence, Version 2.0 (`LICENSE-APACHEv2`), at your option.

`tests/tools/`, `tests/stublogger.nim` and `demo/interop_common.nim` are
copied from nim-libp2p, which is under the same two licences, and keep its
copyright notice. `noise_qkd/noiseqkd.nim`, `tests/test_noiseqkd.nim`
and the three `demo/qkd_*.nim` programs are based on nim-libp2p's NoiseHFS
code, tests and interop harness, and carry both notices.
