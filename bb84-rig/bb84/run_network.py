#!/usr/bin/env python3
"""A three-node trusted-relay network in one process: A - B - C.

A and B make keys over one simulated single-photon link, B and C over
another (decoy-state BB84 on each). Then keys for A and C are carried
through B. A and C each end with a store of the same end-to-end keys, in the
format `bb84.kme_store` serves:

    python -m bb84.run_network --out-dir net1 --keys 3
    python -m bb84.kme_store --sae-id <A's SAE ID> --keys net1/A_end_C.json --port 9101
    python -m bb84.kme_store --sae-id <C's SAE ID> --keys net1/C_end_A.json --port 9102
"""

import argparse
import os
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from . import keystore
from .decoy_session import DecoyParams
from .photon_link import Detector, PnsEve, transmittance
from .relay import RelayNode, relay
from .run_decoy import LinkRun, describe, run

NODES = ("A", "B", "C")


@dataclass(frozen=True)
class NetworkRun:
    links: Dict[str, LinkRun]  # by "A-B", "B-C"
    key_ids: List[str]  # of the end-to-end keys
    stores: Dict[str, str]  # the end-to-end store of each end node
    relayed: int  # keys the middle node passed on
    link_keys_left: Dict[str, int]


def run_network(
    out_dir: str,
    keys: int,
    params: DecoyParams = DecoyParams(),
    loss_db: Sequence[float] = (10.0, 10.0),
    detector: Detector = Detector(),
    pns_on: Optional[str] = None,
    seed: Optional[int] = None,
) -> NetworkRun:
    """Make link keys on A-B and B-C, then relay `keys` keys from A to C.

    `pns_on` names a link ("A-B" or "B-C") with a photon-number-splitting
    eavesdropper on it.
    """
    os.makedirs(out_dir, exist_ok=True)
    links: Dict[str, LinkRun] = {}
    paths: Dict[str, Dict[str, str]] = {n: {} for n in NODES}
    for i, (near, far) in enumerate(zip(NODES, NODES[1:])):
        name = "%s-%s" % (near, far)
        eve = None
        if pns_on == name:
            eve = PnsEve.matched(params.mu, transmittance(loss_db[i]), detector.efficiency)
        result = run(
            os.path.join(out_dir, "link_" + name), 1, params, loss_db[i], detector, eve,
            None if seed is None else seed + i, names=(near, far),
        )
        links[name] = result
        paths[near][far] = result.alice_store
        paths[far][near] = result.bob_store
    nodes = {n: RelayNode(n, paths[n], out_dir) for n in NODES}
    # Each relayed key takes two link keys from the sending half of each link.
    short = nodes["A"].links["B"].available() < 2 * keys or \
        nodes["B"].links["C"].available() < 2 * keys
    key_ids = [] if short else relay(nodes, list(NODES), keys)
    return NetworkRun(
        links, key_ids,
        {"A": nodes["A"].end_store("C"), "C": nodes["C"].end_store("A")},
        nodes["B"].relayed,
        {"A-B": nodes["A"].links["B"].available(), "B-C": nodes["B"].links["C"].available()},
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--keys", type=int, default=3, help="end-to-end keys to relay")
    parser.add_argument("--pulses", type=int, default=DecoyParams.pulses, help="per link")
    parser.add_argument("--loss-db", type=float, nargs=2, default=[10.0, 10.0],
                        metavar=("AB", "BC"))
    parser.add_argument("--pns-on", choices=["A-B", "B-C"], default=None,
                        help="put a photon-number-splitting eavesdropper on one link")
    parser.add_argument("--seed", type=int, default=None, help="for the simulated links")
    args = parser.parse_args()

    params = DecoyParams(pulses=args.pulses)
    result = run_network(args.out_dir, args.keys, params, args.loss_db,
                         pns_on=args.pns_on, seed=args.seed)
    out = sys.stdout
    for name, link in result.links.items():
        out.write("link %s\n%s\n" % (name, describe(link.reports[0], params)))
    a, c = keystore.load(result.stores["A"]), keystore.load(result.stores["C"])
    out.write("relayed through B: %d keys; link keys left to send with: A-B %d, B-C %d\n"
              % (result.relayed, result.link_keys_left["A-B"], result.link_keys_left["B-C"]))
    out.write("end stores: A %d keys, C %d keys, identical: %s\n"
              % (len(a), len(c), "yes" if a == c else "NO"))
    if len(result.key_ids) != args.keys:
        out.write("NETWORK_FAILED: a link did not make enough keys\n")
        return 1
    return 0 if a == c else 1


if __name__ == "__main__":
    sys.exit(main())
