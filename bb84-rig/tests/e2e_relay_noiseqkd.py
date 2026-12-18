#!/usr/bin/env python3
"""End to end over the relay: decoy-state BB84 on the links A-B and B-C of a
three-node network, keys for A and C carried through B, a key manager at A
and at C, and the NoiseQKD demo in `demo/` completing a handshake between
the two end nodes with one of the relayed keys.

Not collected by pytest: it needs the built demo programs.

    python tests/e2e_relay_noiseqkd.py --demo-dir ../demo
"""

import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from e2e_noiseqkd import arguments, handshake  # noqa: E402

from bb84.decoy_session import DecoyParams  # noqa: E402
from bb84.run_decoy import describe  # noqa: E402
from bb84.run_network import run_network  # noqa: E402


def main() -> None:
    args = arguments(__doc__.splitlines()[0])
    params = DecoyParams()
    with tempfile.TemporaryDirectory(prefix="relay-e2e-") as tmp:
        work = Path(tmp)
        # Two keys, since each end sends with its own half of the store, and
        # 6 dB links: at the default 10 dB a link makes 6 to 11 keys, and the
        # 7 that two relayed keys need are missed about one run in eight.
        result = run_network(str(work), 2, params, loss_db=(6.0, 6.0))
        for name, link in result.links.items():
            print("link %s\n%s" % (name, describe(link.reports[0], params)))
        print("relayed through B: %d keys" % result.relayed)
        if len(result.key_ids) != 2:
            sys.exit("E2E_FAILED: a link did not make enough keys")
        ok = handshake(Path(args.demo_dir), work, Path(result.stores["A"]),
                       Path(result.stores["C"]), args.port, args.kme_ports, args.host)
    if not ok:
        sys.exit("E2E_FAILED")
    print("E2E_OK: nodes A and C completed a NoiseQKD handshake with a key relayed through B")


if __name__ == "__main__":
    main()
