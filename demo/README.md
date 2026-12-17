# NoiseQKD demo

A two-process demo of `Noise_XXhfs_25519+MLKEM768+QKD014_ChaChaPoly_SHA256`
(protocol id `/noise-mlkem768-qkd-hfs/0.1.0`): a listener and a dialer, on one
machine or two, each with its own mock key manager. Experimental and unreviewed. See
`../docs/NOISE_QKD_SPEC.md` for the wire format.

There is no quantum hardware here. `kme_mock.py` serves the ETSI GS QKD 014
calls NoiseQKD uses, over plain HTTP on 127.0.0.1, from a key file. Both key
managers are given the same file, and that file is what stands in for the
quantum link. The header of `kme_mock.py` lists what a real key manager does
and the mock does not.

## Build

From this directory, with Nim and the dependencies set up as the top-level
README describes:

```bash
nim c -d:release --outdir:. qkd_listen.nim
nim c -d:release --outdir:. qkd_dial.nim
```

Python 3.9 or later is needed for `kme_mock.py` and `run_demo.py`. Both use
the standard library only.

## Run it in one command

```bash
python run_demo.py
```

It generates a key file, starts the two key managers, the listener and the
dialer, and ends with `DEMO_OK: both nodes completed a NoiseQKD handshake`,
or with `DEMO_FAILED` and exit code 1. Ports: `--port` (listener, default
9998) and `--kme-ports` (default `9101 9102`).

## Run it by hand

A node's SAE ID is its peer id, and a key manager has to be told which SAE it
serves. So the two programs keep their identity key in a file, and print its
peer id with the `id` command. Use an empty working directory: the identity
files hold private keys in the clear, and the key file holds the keys.

```bash
# 1. A key file with 8 keys, shared by both key managers.
python kme_mock.py --generate 8 keys.json

# 2. The two identities. Each command prints a peer id.
./qkd_listen listener.key id        # prints <LISTENER_ID>
./qkd_dial dialer.key id            # prints <DIALER_ID>

# 3. One key manager per node, in two terminals.
python kme_mock.py --sae-id <LISTENER_ID> --keys keys.json --port 9101
python kme_mock.py --sae-id <DIALER_ID> --keys keys.json --port 9102

# 4. The listener, in a third terminal. It prints READY 9998.
./qkd_listen listener.key http://127.0.0.1:9101 9998

# 5. The dialer, in a fourth.
./qkd_dial dialer.key http://127.0.0.1:9102 <LISTENER_ID> 9998
```

Both nodes print, on stdout:

```
LOCAL <peer-id>
READY <port>          (listener only)
PEER <peer-id>
SENT hello from Nim
RECV hello from Nim
NOISE_QKD_OK          (last line, exit 0)
```

Anything else goes to stderr, including the library's Chronicles logs. Any
failure prints `ERROR <msg>` to stderr and exits 1, and so does a run that
has no result after 60 seconds.

The listener speaks first. The dialer's handshake returns without knowing
whether the listener got the same QKD key, so the greeting it then reads is
what confirms it.

## Two machines

Both programs take an IP address after the port. The listener's is the
address it listens on, the dialer's is where the listener is:

```bash
# machine A, address 192.0.2.10
./qkd_listen listener.key http://127.0.0.1:9101 9998 192.0.2.10

# machine B
./qkd_dial dialer.key http://127.0.0.1:9102 <LISTENER_ID> 9998 192.0.2.10
```

Each machine runs its own key manager on its own 127.0.0.1, as before, and
both key managers need the same key file: copy it from one machine to the
other over a channel you trust. Host names are not resolved, and
`run_demo.py` stays a one-machine script.

## What to try

- Stop the listener's key manager before step 5. The listener fails with
  `NoiseQKD qkem, key provider failed` and the dialer with a read error.
- Give the two key managers different key files. The listener fails with
  `key provider failed: KME answered 400: one or more keys specified are not
  found on KME`.
- Run step 5 nine times against a fresh listener each time. A file of 8 keys
  gives each direction 4, so the fifth dial fails with `KME answered 503: no
  keys left for this SAE`. A key manager remembers what it handed out in
  memory only, so restarting one starts its count again.
