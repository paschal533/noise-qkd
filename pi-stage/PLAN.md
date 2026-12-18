# NoiseQKD on two Raspberry Pi 5s: plan

Nothing in this file has been run on a Pi. Where something is a guess it says
so.

Hardware: two Raspberry Pi 5. The optical parts are listed in `HARDWARE.md`.

## Stage 1: software only, no optical hardware

Goal: show that NoiseQKD builds and runs on arm64 Linux, then run one
handshake between the two Pis. Keys still come from a shared file.

### What each Pi needs

- Raspberry Pi OS 64-bit (`uname -m` prints `aarch64`), network, SSH.
- About 2 GB free disk (guess: Nim source build plus dependencies plus build
  cache).
- The Pis on the same LAN.

### Steps

1. **Each Pi: run the setup script** with the address of this repository.

   ```bash
   ./setup_pi.sh <repository URL or path>
   ```

   It installs build tools with apt (asks for sudo), builds Nim 2.2.14 from
   the source tarball, clones the repository, fetches the dependencies with
   nimble, builds `qkd_listen` and `qkd_dial`, and runs `run_demo.py`. The
   last lines say `DEMO_OK` or `DEMO_FAILED` and whether BoringSSL assembly
   was on. Everything is logged.

   A pass here means: the arm64 build works and a NoiseQKD handshake
   completes on one Pi, both nodes on 127.0.0.1.

2. **Between the two Pis.** Pi A listens, Pi B dials. Work in `demo/` on both.

   ```bash
   # Pi A
   python3 kme_mock.py --generate 8 keys.json
   ./qkd_listen listener.key id            # prints <LISTENER_ID>
   scp keys.json <user>@<pi-b>:<path to demo>/

   # Pi B
   ./qkd_dial dialer.key id                # prints <DIALER_ID>

   # Pi A, two terminals
   python3 kme_mock.py --sae-id <LISTENER_ID> --keys keys.json --port 9101
   ./qkd_listen listener.key http://127.0.0.1:9101 9998 <pi-a address>

   # Pi B, two terminals
   python3 kme_mock.py --sae-id <DIALER_ID> --keys keys.json --port 9102
   ./qkd_dial dialer.key http://127.0.0.1:9102 <LISTENER_ID> 9998 <pi-a address>
   ```

   Both nodes should end with `NOISE_QKD_OK`. The `scp` of `keys.json` is what
   stands in for the quantum link at this stage. Each key manager stays on the
   127.0.0.1 of its own Pi.

### What may break on the Pi

| Risk | What is known | Fallback |
|---|---|---|
| Dependency fetch | `nimble setup` against the pinned nim-libp2p commit runs in this repository's CI on Linux amd64, with nimble 0.24.1 and the flags `--requires:"nim == 2.2.14" --resolver:minver`. `setup_pi.sh` uses the nimble that Nim's own build makes, without those two flags, and that combination has not been run anywhere; nor has any of it on arm64. If it picks other versions than CI does, use CI's command (`.github/workflows/ci.yml`). | Clone nim-libp2p at the pinned commit and its dependencies by hand and list them in `local.paths` (see the top-level README). |
| BoringSSL assembly | nim-libp2p's BoringSSL wrapper compiles a fixed list of `.S` files on every non-Windows target; each file is expected to guard itself by architecture. Its CI covers arm64 on macOS; no Linux arm64 job was found. The CI builds on Linux amd64 have assembly on; the Windows builds had it off (no nasm). Linux arm64 with assembly on has not been built. | The script retries with `-d:BORINGSSL_USE_ASM=false`, the setting every test so far used. |
| Nim install | `nim-2.2.14.tar.xz` from nim-lang.org, built with `build.sh` then `koch`. Standard route, not tried on arm64 here. | A prebuilt arm64 Nim if one exists for 2.2.14 (not checked). |
| lsquic, libplum, secp256k1 C code | Compiled into every nim-libp2p program. Not tried on Linux arm64 here. | None prepared. Read the compiler error. |
| Memory and time | Unknown. The script uses 2 C compiler jobs. | `JOBS=1 ./setup_pi.sh ...` |

### What stage 1 shows and does not

Shows: the code builds and passes its demo on arm64 Linux; one handshake
between two physical machines; real numbers for handshake time on a Pi 5 if
the benchmark in `../bench/` is also built there.

Does not show: anything about QKD. The keys are random bytes in a file copied
with `scp`.

## Stage 2: a tabletop BB84 rig as the key source

### Shape

```
 Pi A (Alice)                                             Pi B (Bob)
 4 light sources, one per polarisation      4 detectors, each behind an analyser
   0, 90, 45, 135 degrees   ==== dark tube, a few cm ====>   0, 90, 45, 135 degrees
 1 sync source              ------------------------------>  1 sync detector
        |                                                          |
   bb84 sender  <------- LAN: sifting, error check, ------->  bb84 receiver
        |                 reconciliation, key IDs                  |
   key store (file)                                          key store (file)
        |                                                          |
   key manager, ETSI 014 on 127.0.0.1               key manager, ETSI 014 on 127.0.0.1
        |                                                          |
   NoiseQKD node  <============ libp2p over LAN ============>  NoiseQKD node
```

Nothing changes in the handshake code. NoiseQKD talks only to `enc_keys` and
`dec_keys`, so the rig sits entirely behind the key manager.

### Optics, version 1: film polarisers, no beam splitters

- Alice: four sources, each behind a piece of linear polarising film fixed at
  0, 90, 45 or 135 degrees. For each symbol she picks a random basis and a
  random bit and pulses the one matching source.
- Bob: four detectors side by side, each behind film at one of the four
  angles, all lit by the same widened beam. For each symbol he picks a random
  basis in software and reads only that pair of detectors: the brighter one is
  his bit.
- Same basis: one detector of the pair is bright and the other dark. Other
  basis: both get about half, Bob's bit is noise, and sifting throws the symbol
  away.
- A fifth source and detector carry a clock pulse so both sides agree on which
  symbol is which. A wire would do the same job but joins the two Pis
  electrically.

Version 2, if wanted later: replace Bob's film array with one 50:50
non-polarising beam splitter and two polarising beam splitter cubes (one
turned 45 degrees). Closer to the textbook receiver, several times the cost,
needs alignment. It changes nothing in the software.

### Electronics

- The Pi 5 has no analogue inputs. Bob needs an ADC (an 8-channel SPI one
  covers four detectors plus sync), with an amplifier per photodiode. The
  parts are listed in `HARDWARE.md`. Reading
  analogue levels, rather than on/off, is what lets the rig report how good
  the polarisers are and a real error rate.
- Alice's sources draw more than a GPIO pin should supply, so each goes
  through a transistor.
- GPIO on the Pi 5 goes through the RP1 chip. The old `RPi.GPIO` library is, as
  far as I know, not usable on a Pi 5; `gpiozero` with `lgpio`, or `libgpiod`,
  are the candidates. To confirm on the device.
- Use LEDs or Class 2 laser modules (under 1 mW). Nothing brighter is needed
  over a few centimetres, and brighter lasers are an eye hazard.

### Software

The software is in `../bb84-rig/` and runs today over a simulated optical
link: sender and receiver logic, sifting, error estimate, Cascade error
correction, privacy amplification, an append-only key store, and a key
manager that serves the store through the ETSI 014 calls and reads it again
when it grows. Its README lists what each file does.

What the hardware stage adds:

1. **A hardware link.** One class with the two methods of the simulated one:
   `transmit` drives the sources, `measure` samples the detectors, one symbol
   per clock pulse. The symbol rate is unknown until tried; user-space GPIO in
   Python should manage hundreds per second (guess).
2. **Two machines.** Today both sides run in one process. The session code
   already speaks through sockets, so this is a wrapper plus a pre-shared
   authentication key on each Pi.
3. **Wrong-basis readings.** With classical light Bob sees two half-bright
   detectors where a single photon would give a random click. The driver has
   to turn that into a random bit, or report it, and the write-up has to say
   which.

Rough budget, a guess: about half the symbols survive sifting and more go to
the error check and correction. The simulation makes 36 keys of 256 bits from
40,000 pulses at 1% error, so plan on 1,000 or more symbols per key.

### Parts to buy (types and counts)

Core, version 1:

| Part | Count | Note |
|---|---|---|
| Red LEDs, high brightness, or Class 2 (<1 mW) red laser modules | 5 + spares | 4 states + sync |
| Linear polarising film sheet | 1 | cut into 8 pieces |
| Silicon PIN photodiodes (or phototransistors) | 5 + spares | 4 detectors + sync |
| Quad op-amp, rail-to-rail, single supply | 2 | one amplifier per photodiode |
| 8-channel SPI ADC, 10 or 12 bit | 1 | Bob's side |
| Small NPN transistors or logic-level MOSFETs | 5 + spares | drive the sources |
| Resistor assortment, a few small capacitors | 1 kit | |
| Solderless breadboards | 2 | one per Pi |
| Jumper wires, male-female and male-male | 1 set each | |
| 40-pin GPIO breakout with ribbon cable | 2 | optional, protects the Pi headers |
| Matte black tube or box, black card, tape | as needed | keeps room light out |
| Small protractor or printed angle template | 1 | setting the film angles |

Optional, version 2 optics: 1 non-polarising 50:50 beam splitter cube, 2
polarising beam splitter cubes, mounts for them, and laser modules instead of
LEDs.

Optional, for an eavesdropper demonstration: a third controller with one more
source and detector set (intercept and resend), or simply a loose piece of
film to push into the beam by hand.

Not needed: single-photon sources or detectors, fibre, anything cooled.

### What the rig can show

- The whole chain running: light pulses, sifting, error rate, keys in a key
  manager, an ETSI 014 call, a NoiseQKD handshake that uses that key, on two
  real machines.
- A measured error rate, and how it moves with misaligned film or room light.
- The textbook eavesdropping signature: something measuring and resending in
  the middle pushes the error rate towards 25 percent, and the software can
  refuse to make keys above a threshold.
- Key supply as a real constraint: handshakes fail with the key manager's
  `503` when the rig has not produced enough.

### What it cannot show, and must not be claimed

- **No security.** Each pulse holds a huge number of photons. Anyone can split
  off part of the beam, measure in both bases, and learn every bit without
  raising the error rate. BB84's guarantee comes from single photons; this rig
  has none. The keys are as secret as the table they cross.
- No claim that it is QKD, a QKD emulator of any standard, or an ETSI 014
  conformant key manager.
- No claim about NoiseQKD's security either. The handshake pattern has had no
  analysis (the spec says so).
- Rates and distances mean nothing for real links.

A fair one-line description: a classical-light teaching model of BB84 feeding
an experimental handshake through the real key delivery interface.

## Open questions

1. Authenticate the sifting channel on the rig with a provisioned key (the
   simulation makes a fresh one per run), and how to provision it.
2. Optics: start with version 1 (film), as recommended here, or go straight
   to the cube optics in `HARDWARE.md`.
3. How the driver reports a wrong-basis reading.

## Not done

- No command has been run on either Pi. `setup_pi.sh` was syntax-checked only.
- No hardware link has been written.
- Nothing in the parts list has been bought or tested.
