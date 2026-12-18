# BB84 rig software

The software half of a two-Raspberry-Pi BB84 teaching rig: the protocol from
pulses to keys, a simulated optical link so it runs with no hardware, a key
store, and a key manager that serves the keys through the ETSI GS QKD 014 key
delivery calls. NoiseQKD (the experimental libp2p handshake) takes its keys
from that key manager.

**Nothing here is secure.** The link is a simulation today and classical
light later, never single photons, so the keys are not secret in the way QKD
keys are. The authentication of the public discussion is an HMAC, not the
information-theoretic kind. The key manager is not a conformant KME. This is
for learning and experiment.

Python 3.9 or later, standard library only. Tests need pytest.

## Run it

From this folder:

```bash
python -m bb84.run_sim --out-dir run1                 # 1% noise, no eavesdropper
python -m bb84.run_sim --out-dir run2 --eve 1.0       # every pulse intercepted
python -m bb84.run_sim --out-dir run3 --eve 0.2 --blocks 2
```

Each line of output is one block: how many pulses were detected and sifted,
the error rate measured on the sample, how many parity bits error correction
gave away, and how many 256-bit keys came out. `run1` ends with two identical
key stores. `run2` measures an error rate near 25% and makes no keys.

## The single-photon version, in simulation

The larger rig replaces bright classical pulses with weak laser pulses and
single-photon detectors. Its software runs today over a simulated link:

```bash
python -m bb84.run_decoy --out-dir d1            # decoy-state BB84, 10 dB of loss
python -m bb84.run_decoy --out-dir d2 --pns      # a photon-number-splitting eavesdropper
python -m bb84.run_network --out-dir net1 --keys 2 --loss-db 6 6   # three nodes, keys relayed A - B - C
```

`run_decoy` sends each pulse at one of three brightnesses (signal, decoy,
vacuum), reads detector clicks, and uses the detection rate of each
brightness to bound how many detections came from single-photon pulses. Only
that share becomes key. The `--pns` run shows an eavesdropper who keeps one
photon of every multi-photon pulse and blocks the rest: the signal pulses
look untouched, the decoy pulses are detected too rarely, and no key is
made. Where the loss is too low for her to block every single-photon pulse,
keys are still made, fewer of them, from the single-photon share that can
still be shown.

`run_network` runs that on two links and then carries keys for the end
nodes A and C through B. It writes `A_end_C.json` and `C_end_A.json`, which
`bb84.kme_store` serves like any other store. B sees every relayed key:
that is what a trusted relay is. Carrying one key costs each link two of
its keys, and each end of a link may send with only half of the link's
keys, so that the two ends can never use the same one.

This is a simulation of single photons. It says how the software behaves,
not how a real detector will. The decoy-state numbers use a simple
allowance for finite statistics (five standard deviations on each measured
rate), not a finite-key security proof.

The light layer is `bb84/photon_link.py` and has two methods: the sender's
`transmit(pulses)` and the receiver's `tags(count)`, which returns
`(slot, detector channel)` pairs as a time tagger behind four detectors
would. Hardware replaces that file and nothing above it.

Serve a store:

```bash
python -m bb84.kme_store --sae-id <this side's SAE ID> --keys run1/alice_keys.json --port 9101
```

The key manager reads the store again whenever it changes, so a later BB84
run that appends keys needs no restart.

## What each file does

| File | Role |
|---|---|
| `bb84/optics.py` | The optical link: `transmit` for the sender, `measure` for the receiver. The simulated link models noise, loss and an intercept-and-resend eavesdropper |
| `bb84/channel.py` | The classical channel: framed JSON, each frame with an HMAC over role, sequence number and body |
| `bb84/postprocess.py` | Sifting, Cascade error correction, the equality check, the final-length rule, Toeplitz privacy amplification |
| `bb84/session.py` | One block as Alice runs it and as Bob runs it |
| `bb84/photon_link.py` | The single-photon link: weak pulses with a brightness level in, detector tags out. The simulated link models photon number, loss, detector efficiency, dark counts, dead time, misalignment and a photon-number-splitting eavesdropper |
| `bb84/decoy.py` | Decoy-state analysis: bounds on the single-photon yield and error rate, key rate, final length |
| `bb84/decoy_session.py` | One decoy-state block as Alice runs it and as Bob runs it |
| `bb84/run_decoy.py` | Both sides of one decoy-state link in one process |
| `bb84/relay.py` | The trusted relay: link key bookkeeping, and carrying a key hop by hop under one-time pads |
| `bb84/run_network.py` | Three nodes, two links, keys relayed end to end |
| `bb84/keystore.py` | The append-only key store, in the ETSI 014 key container format |
| `bb84/kme_store.py` | The key manager |
| `bb84/run_sim.py` | Both sides in one process over the simulated link |
| `tests/test_bb84.py` | Unit and whole-run tests |
| `tests/test_decoy.py`, `tests/test_relay.py` | Tests for the single-photon link, the decoy-state analysis and the relay |
| `tests/e2e_relay_noiseqkd.py` | Relayed keys into the NoiseQKD demo, needs the built Nim programs |
| `tests/e2e_noiseqkd.py` | BB84 keys into the NoiseQKD demo: `python tests/e2e_noiseqkd.py --demo-dir ../demo`, needs the built Nim programs |

## Choices made, and why

- **Python, standard library only.** It runs on Raspberry Pi OS as installed,
  and the GPIO libraries for the Pi 5 are Python.
- **Separate from the Nim library.** NoiseQKD only ever talks to a key
  manager over HTTP, so nothing about BB84 belongs in the handshake code.
- **The public discussion is authenticated**, with HMAC-SHA256 under a
  pre-shared key. Leaving it out would skip a step BB84 cannot do without.
- **Wrong-basis measurements are random in the simulation**, as with single
  photons. The classical-light rig will behave differently there, and the
  hardware driver will have to say how it treats that case.

## Not done yet

- A hardware link (lasers, photodiodes, ADC). The simulated link is the only
  implementation of `transmit` and `measure`.
- Two processes on two machines. `run_sim` runs both sides in one process;
  the session code already speaks through sockets, so this is a thin wrapper.
- The pre-shared authentication key is made fresh inside `run_sim`. Two
  machines will need it provisioned.
- The final-length rule of `run_sim` is the key-length formula of Tomamichel,
  Lim, Gisin and Renner (2012), applied to an error rate measured on bits
  from both bases. Their proof keys one basis and tests the other, and fixes
  the tolerated error rate beforehand, so the formula is used here without
  the proof behind it.
- A run is not reproducible from `--seed`, which fixes only the noise of the
  simulated link. The bits and bases come from the system's random source.

For the single-photon version:

- A hardware light layer (attenuated laser with intensity modulation, four
  single-photon detectors, a time tagger). The simulated link is the only
  implementation of `transmit` and `tags`, and binning raw timestamps into
  pulse slots is not written.
- The detector model has not been compared with a real detector. Afterpulsing
  and timing jitter are not modelled.
- The decoy-state length rule has not been checked against a published
  finite-key analysis, and it bounds the error rate over both bases together.
  It bounds the expected single-photon share, with no allowance for how far
  one block's share can fall below that.
- Detections made while the partner detector is dead are dropped, within one
  block. A click late in one block is not remembered in the next.
- The relay runs its nodes in one process and hands packets over directly.
  There is no routing: the path is given. The acknowledgement that lets the
  first node store a key is a function call, not a message, and nothing
  recovers a key lost on the way. One process per node is assumed: the
  record of used link keys is not locked against a second one.
