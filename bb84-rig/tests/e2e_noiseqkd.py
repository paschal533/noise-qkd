#!/usr/bin/env python3
"""End to end: BB84 over the simulated link makes keys, two key managers
serve them, and the NoiseQKD demo in `demo/` completes a
handshake with one of them.

Not collected by pytest: it needs the built demo programs.

    python tests/e2e_noiseqkd.py --demo-dir ../demo
"""

import argparse
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from bb84.run_sim import run  # noqa: E402
from bb84.session import Params  # noqa: E402

TIMEOUT = 90
ENV = dict(os.environ, PYTHONPATH=str(HERE))


def binary(demo: Path, name: str) -> str:
    for candidate in (demo / name, demo / (name + ".exe")):
        if candidate.exists():
            return str(candidate)
    sys.exit("missing %s in %s: build the demo first" % (name, demo))


def first_line(proc: subprocess.Popen, prefix: str) -> str:
    # Reading a line has no timeout: a process that stays up and prints
    # nothing is killed at the deadline, which ends the read.
    watchdog = threading.Timer(TIMEOUT, proc.kill)
    watchdog.start()
    try:
        for line in proc.stdout:
            if line.startswith(prefix):
                return line.strip()
    finally:
        watchdog.cancel()
    sys.exit("a process ended without printing " + prefix)


def kme(sae_id: str, store: Path, port: int) -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, "-m", "bb84.kme_store",
         "--sae-id", sae_id, "--keys", str(store), "--port", str(port)],
        stdout=subprocess.PIPE, text=True, env=ENV,
    )
    first_line(proc, "KME_READY")
    return proc


def handshake(demo: Path, work: Path, listener_store: Path, dialer_store: Path,
              port: int, kme_ports, host: str) -> bool:
    """Start a key manager over each store and run the NoiseQKD demo between
    them. Prints what the two nodes printed. True when both ended well."""
    listen, dial = binary(demo, "qkd_listen"), binary(demo, "qkd_dial")

    def peer_id(program: str, identity: Path) -> str:
        out = subprocess.run([program, str(identity), "id"], check=True,
                             stdout=subprocess.PIPE, text=True, timeout=TIMEOUT)
        return out.stdout.strip().splitlines()[-1]

    listener_id = peer_id(listen, work / "listener.key")
    dialer_id = peer_id(dial, work / "dialer.key")
    started = []
    try:
        started.append(kme(listener_id, listener_store, kme_ports[0]))
        started.append(kme(dialer_id, dialer_store, kme_ports[1]))
        listener = subprocess.Popen(
            [listen, str(work / "listener.key"),
             "http://127.0.0.1:%d" % kme_ports[0], str(port), host],
            stdout=subprocess.PIPE, text=True,
        )
        started.append(listener)
        first_line(listener, "READY")
        dialer = subprocess.run(
            [dial, str(work / "dialer.key"), "http://127.0.0.1:%d" % kme_ports[1],
             listener_id, str(port), host],
            stdout=subprocess.PIPE, text=True, timeout=TIMEOUT,
        )
        listener_out, _ = listener.communicate(timeout=TIMEOUT)
    finally:
        for proc in started:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    for name, out in (("dialer", dialer.stdout), ("listener", listener_out)):
        for line in out.splitlines():
            print("  [%s] %s" % (name, line))
    return (dialer.returncode == 0 and listener.returncode == 0
            and dialer.stdout.strip().endswith("NOISE_QKD_OK")
            and listener_out.strip().endswith("NOISE_QKD_OK"))


def arguments(description: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--demo-dir", required=True)
    parser.add_argument("--port", type=int, default=9988)
    parser.add_argument("--kme-ports", type=int, nargs=2, default=[9181, 9182])
    parser.add_argument("--host", default="127.0.0.1",
                        help="address the listener listens on and the dialer dials")
    return parser.parse_args()


def main() -> None:
    args = arguments(__doc__.splitlines()[0])
    with tempfile.TemporaryDirectory(prefix="bb84-e2e-") as tmp:
        work = Path(tmp)
        report = run(str(work), 1, Params(pulses=12000), 0.01, 0.0, 0.0, None)[0]
        print("BB84: QBER %.2f%%, %d keys, %s" % (report.qber * 100, report.keys, report.outcome))
        if not report.keys:
            sys.exit("E2E_FAILED: BB84 made no keys")
        ok = handshake(Path(args.demo_dir), work, work / "alice_keys.json",
                       work / "bob_keys.json", args.port, args.kme_ports, args.host)
    if not ok:
        sys.exit("E2E_FAILED")
    print("E2E_OK: a NoiseQKD handshake used a key made by the simulated BB84 run (host %s)" % args.host)


if __name__ == "__main__":
    main()
