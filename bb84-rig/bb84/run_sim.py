#!/usr/bin/env python3
"""Run BB84 end to end over a simulated optical link, in one process.

Alice and Bob run as two threads that share only the simulated link and the
authenticated classical channel. Each writes its own key store. Start two
`bb84.kme_store` key managers over the two stores to serve the keys.

    python -m bb84.run_sim --out-dir run1
    python -m bb84.run_sim --out-dir run2 --eve 1.0     # an eavesdropper
"""

import argparse
import os
import secrets
import socket
import sys
import threading
from typing import List, Optional

from . import keystore
from .channel import Channel
from .optics import SimReceiver, SimSender
from .session import BlockReport, Params, alice_block, bob_block


def run(
    out_dir: str,
    blocks: int,
    params: Params,
    noise: float,
    loss: float,
    eve: float,
    seed: Optional[int],
) -> List[BlockReport]:
    """Run `blocks` blocks. Returns Alice's report for each."""
    os.makedirs(out_dir, exist_ok=True)
    alice_store = os.path.join(out_dir, "alice_keys.json")
    bob_store = os.path.join(out_dir, "bob_keys.json")
    auth_key = secrets.token_bytes(32)  # stands in for a pre-shared key
    session = secrets.token_hex(8)

    link_a, link_b = socket.socketpair()
    chan_a, chan_b = socket.socketpair()
    failure: List[BaseException] = []

    def bob() -> None:
        try:
            chan = Channel(chan_b, auth_key, "bob")
            link = SimReceiver(link_b, noise=noise, loss=loss, eve=eve, seed=seed)
            for _ in range(blocks):
                keys, _, _ = bob_block(chan, link, params)
                if keys:
                    keystore.append(bob_store, keys)
        except BaseException as e:  # reported by the main thread
            failure.append(e)
            chan_b.close()
            link_b.close()

    thread = threading.Thread(target=bob, name="bob")
    thread.start()
    reports = []
    try:
        chan = Channel(chan_a, auth_key, "alice")
        link = SimSender(link_a)
        for block in range(blocks):
            keys, report = alice_block(chan, link, session, block, params)
            if keys:
                keystore.append(alice_store, keys)
            reports.append(report)
    finally:
        thread.join(timeout=120)
        for sock in (link_a, link_b, chan_a, chan_b):
            sock.close()
    if failure:
        raise failure[0]
    return reports


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", required=True, help="where the two key stores go")
    parser.add_argument("--blocks", type=int, default=1)
    parser.add_argument("--pulses", type=int, default=Params.pulses, help="per block")
    parser.add_argument("--noise", type=float, default=0.01, help="bit flip chance")
    parser.add_argument("--loss", type=float, default=0.0, help="chance a pulse is lost")
    parser.add_argument("--eve", type=float, default=0.0,
                        help="share of pulses an eavesdropper intercepts and resends")
    parser.add_argument("--seed", type=int, default=None, help="for the simulated link")
    args = parser.parse_args()

    params = Params(pulses=args.pulses)
    reports = run(args.out_dir, args.blocks, params, args.noise, args.loss, args.eve, args.seed)
    out = sys.stdout
    total = 0
    for r in reports:
        out.write(
            "block %d: pulses %d, detected %d, sifted %d, sample %d, errors %d, "
            "QBER %.2f%%, parity bits given away %d, final bits %d, keys %d, %s\n"
            % (r.block, r.pulses, r.detected, r.sifted, r.sample, r.errors,
               r.qber * 100, r.leaked, r.final_bits, r.keys, r.outcome)
        )
        total += r.keys
    alice = keystore.load(os.path.join(args.out_dir, "alice_keys.json"))
    bob = keystore.load(os.path.join(args.out_dir, "bob_keys.json"))
    out.write("keys made this run: %d\n" % total)
    out.write("stores: alice %d keys, bob %d keys, identical: %s\n"
              % (len(alice), len(bob), "yes" if alice == bob else "NO"))
    return 0 if alice == bob else 1


if __name__ == "__main__":
    sys.exit(main())
