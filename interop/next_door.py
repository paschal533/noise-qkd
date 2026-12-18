"""Run NoiseQKD against two key managers of next-door-key-simulator.

    python interop/next_door.py <simulator checkout> [python for the simulator]

The simulator (github.com/CreepPork/next-door-key-simulator, MIT) is not part
of this repository. Clone it, install its requirements into a Python
environment, and pass that environment's interpreter as the second argument.
Needs `openssl` on the path and `interop/kme_interop` and the demo programs
built. Everything it makes goes into a temporary folder that is removed at
the end. See README.md in this folder for what was found.
"""

import http.client
import os
import pathlib
import ssl
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
EXE = ".exe" if sys.platform == "win32" else ""
PORTS = (8010, 8020)
START_TIMEOUT = 60.0
RUN_TIMEOUT = 60.0
# Python 3.13 checks certificates strictly: without these the simulator's
# key managers refuse each other's certificates.
LEAF_EXTENSIONS = (
    "subjectAltName=IP:127.0.0.1\nbasicConstraints=CA:FALSE\n"
    "keyUsage=critical,digitalSignature,keyEncipherment\n"
    "extendedKeyUsage=serverAuth,clientAuth\n"
    "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n"
)


def run(work, *args):
    subprocess.run(args, cwd=work, check=True, capture_output=True, timeout=RUN_TIMEOUT)


def unix_line_ends(path):
    # openssl on Windows writes CRLF, which the TLS library under chronos
    # does not read as PEM.
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))


def make_certificates(work, names):
    run(work, "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", "ca.key.pem", "-out", "ca.crt.pem", "-days", "2",
        "-subj", "/CN=interop test CA",
        "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    (work / "ext.cnf").write_text(LEAF_EXTENSIONS)
    for stem, common_name in names.items():
        run(work, "openssl", "req", "-newkey", "rsa:2048", "-nodes",
            "-keyout", f"{stem}.key.pem", "-out", f"{stem}.csr.pem",
            "-subj", f"/CN={common_name}")
        run(work, "openssl", "x509", "-req", "-in", f"{stem}.csr.pem",
            "-CA", "ca.crt.pem", "-CAkey", "ca.key.pem", "-CAcreateserial",
            "-out", f"{stem}.crt.pem", "-days", "2", "-extfile", "ext.cnf")
        unix_line_ends(work / f"{stem}.crt.pem")
        unix_line_ends(work / f"{stem}.key.pem")


def peer_id(work, name):
    out = subprocess.run(
        [str(HERE.parent / "demo" / f"qkd_dial{EXE}"), name, "id"],
        cwd=work, check=True, capture_output=True, text=True, timeout=RUN_TIMEOUT,
    ).stdout
    return out.split()[-1]


def start_kme(work, simulator, python, index, sae_ids, key_bits):
    other = 1 - index
    env = {
        "HOST": "127.0.0.1", "PORT": str(PORTS[index]), "KME_ID": f"kme-{index + 1}",
        "ATTACHED_SAE_ID": sae_ids[index],
        "OTHER_KMES": f"https://127.0.0.1:{PORTS[other]}",
        "DEFAULT_KEY_SIZE": str(key_bits), "MIN_KEY_SIZE": "32", "MAX_KEY_SIZE": "1024",
        "MAX_KEY_COUNT": "1000", "MAX_KEYS_PER_REQUEST": "128", "KEY_GEN_SEC_TO_GEN": "1",
        "CA_FILE": "ca.crt.pem", "KME_CERT": f"kme-{index + 1}.crt.pem",
        "KME_KEY": f"kme-{index + 1}.key.pem", "SAE_CERT": f"sae-{index + 1}.crt.pem",
    }
    log = open(work / f"kme-{index + 1}.log", "w")
    return subprocess.Popen(
        [python, str(simulator / "app.py")], cwd=work, env={**os.environ, **env},
        stdout=log, stderr=subprocess.STDOUT,
    )


def status_answer(work, index, sae_ids):
    """Ask key manager `index` for its status about the other SAE. An answer
    of 200 also shows that it has found the other key manager."""
    context = ssl.create_default_context(cafile=str(work / "ca.crt.pem"))
    context.load_cert_chain(str(work / f"sae-{index + 1}.crt.pem"),
                            str(work / f"sae-{index + 1}.key.pem"))
    conn = http.client.HTTPSConnection("127.0.0.1", PORTS[index], context=context, timeout=5)
    try:
        conn.request("GET", f"/api/v1/keys/{sae_ids[1 - index]}/status")
        return conn.getresponse().status
    finally:
        conn.close()


def wait_until_paired(work, sae_ids):
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        try:
            if all(status_answer(work, i, sae_ids) == 200 for i in (0, 1)):
                return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError("the two key managers did not find each other")


def handshake(work, post):
    args = [str(HERE / f"kme_interop{EXE}")]
    for index, name in enumerate(("id_a", "id_b")):
        args += [name, f"https://127.0.0.1:{PORTS[index]}",
                 f"sae-{index + 1}.crt.pem", f"sae-{index + 1}.key.pem"]
    if post:
        args.append("post")
    done = subprocess.run(args, cwd=work, capture_output=True, text=True, timeout=RUN_TIMEOUT)
    lines = (done.stdout + done.stderr).strip().splitlines()
    return done.returncode == 0 and lines[-1] == "INTEROP_OK", lines


def one_setting(work, simulator, python, sae_ids, key_bits, post):
    kmes = []
    try:
        for index in (0, 1):
            kmes.append(start_kme(work, simulator, python, index, sae_ids, key_bits))
            # Started apart: each key manager holds a lock while it asks the
            # other for its status, and two that ask at once wait for ever.
            time.sleep(5)
        wait_until_paired(work, sae_ids)
        return handshake(work, post)
    finally:
        for kme in kmes:
            kme.kill()
            kme.wait()


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    simulator = pathlib.Path(sys.argv[1]).resolve()
    python = sys.argv[2] if len(sys.argv) > 2 else sys.executable
    failed = False
    with tempfile.TemporaryDirectory() as folder:
        work = pathlib.Path(folder)
        sae_ids = [peer_id(work, "id_a"), peer_id(work, "id_b")]
        make_certificates(work, {
            "kme-1": "kme-1", "kme-2": "kme-2", "sae-1": sae_ids[0], "sae-2": sae_ids[1],
        })
        # (simulator's default key size, ask with POST, should it work)
        for key_bits, post, expected in ((256, False, True), (32, True, True), (32, False, False)):
            ok, lines = one_setting(work, simulator, python, sae_ids, key_bits, post)
            verdict = "as expected" if ok == expected else "NOT AS EXPECTED"
            failed = failed or ok != expected
            print(f"default {key_bits} bits, {'POST' if post else 'GET'}: "
                  f"{'handshake completed' if ok else 'no handshake'} ({verdict})")
            if not ok:
                print("    " + lines[-1])
    print("NEXT_DOOR_FAILED" if failed else "NEXT_DOOR_OK")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
