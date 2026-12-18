#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) 2026 Paschal Okwuosa
"""Run the whole NoiseQKD demo on one machine.

Starts two mock key managers that share one freshly generated key file, then
a listener and a dialer that each talk to their own key manager, and reports
whether both finished with the success line. Everything it creates (key file,
identity files) lives in a temporary directory that is removed at the end.

Build `qkd_listen` and `qkd_dial` first (see README.md), then:

    python run_demo.py
"""

import argparse
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXE = ".exe" if os.name == "nt" else ""
SUCCESS = "NOISE_QKD_OK"
START_TIMEOUT = 20.0
RUN_TIMEOUT = 90.0


def binary(name: str) -> str:
    path = HERE / (name + EXE)
    if not path.exists():
        sys.exit(f"{path.name} is not built: see README.md")
    return str(path)


def peer_id(program: str, identity: Path) -> str:
    out = subprocess.run(
        [binary(program), str(identity), "id"],
        check=True, capture_output=True, text=True, timeout=START_TIMEOUT,
    )
    return out.stdout.strip()


def wait_for_line(proc: subprocess.Popen, prefix: str, what: str) -> str:
    """Block until `proc` prints a stdout line starting with `prefix`."""
    assert proc.stdout is not None
    # `readline` has no timeout of its own: a program that stays up and
    # prints nothing would hold it for ever. Killing the program at the
    # deadline ends its output, and with it the read.
    watchdog = threading.Timer(START_TIMEOUT, proc.kill)
    watchdog.start()
    try:
        while True:
            line = proc.stdout.readline()
            if not line:
                break
            print(f"  [{what}] {line.rstrip()}")
            if line.startswith(prefix):
                return line.strip()
    finally:
        watchdog.cancel()
    sys.exit(f"{what} did not print {prefix!r}")


def start_kme(sae_id: str, keys: Path, port: int, what: str) -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, str(HERE / "kme_mock.py"),
         "--sae-id", sae_id, "--keys", str(keys), "--port", str(port)],
        stdout=subprocess.PIPE, text=True,
    )
    wait_for_line(proc, "KME_READY", what)
    return proc


def finish(proc: subprocess.Popen, what: str) -> bool:
    """Wait for a node to exit; true if it exited 0 after the success line."""
    try:
        out, _ = proc.communicate(timeout=RUN_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, _ = proc.communicate()
    lines = [line for line in out.splitlines() if line]
    for line in lines:
        print(f"  [{what}] {line}")
    return proc.returncode == 0 and bool(lines) and lines[-1] == SUCCESS


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=9998, help="listener port")
    parser.add_argument("--kme-ports", type=int, nargs=2, default=[9101, 9102],
                        metavar=("LISTENER_KME", "DIALER_KME"))
    args = parser.parse_args()
    listener_kme_port, dialer_kme_port = args.kme_ports

    started: list[subprocess.Popen] = []
    with tempfile.TemporaryDirectory(prefix="noise-qkd-demo-") as tmp:
        work = Path(tmp)
        keys = work / "keys.json"
        try:
            subprocess.run(
                [sys.executable, str(HERE / "kme_mock.py"), "--generate", "8", str(keys)],
                check=True,
            )
            listener_id = peer_id("qkd_listen", work / "listener.key")
            dialer_id = peer_id("qkd_dial", work / "dialer.key")
            print(f"listener SAE ID {listener_id}")
            print(f"dialer   SAE ID {dialer_id}")

            started.append(start_kme(listener_id, keys, listener_kme_port, "listener KME"))
            started.append(start_kme(dialer_id, keys, dialer_kme_port, "dialer KME"))

            listener = subprocess.Popen(
                [binary("qkd_listen"), str(work / "listener.key"),
                 f"http://127.0.0.1:{listener_kme_port}", str(args.port)],
                stdout=subprocess.PIPE, text=True,
            )
            started.append(listener)
            wait_for_line(listener, "READY", "listener")

            dialer = subprocess.Popen(
                [binary("qkd_dial"), str(work / "dialer.key"),
                 f"http://127.0.0.1:{dialer_kme_port}", listener_id, str(args.port)],
                stdout=subprocess.PIPE, text=True,
            )
            started.append(dialer)

            dialer_ok = finish(dialer, "dialer")
            listener_ok = finish(listener, "listener")
        finally:
            for proc in started:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()

    if dialer_ok and listener_ok:
        print("DEMO_OK: both nodes completed a NoiseQKD handshake")
        return
    sys.exit("DEMO_FAILED")


if __name__ == "__main__":
    main()
