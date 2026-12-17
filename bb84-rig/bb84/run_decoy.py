#!/usr/bin/env python3
"""Run decoy-state BB84 over the simulated single-photon link, in one process.

    python -m bb84.run_decoy --out-dir d1
    python -m bb84.run_decoy --out-dir d2 --pns        # a photon-number-splitting eavesdropper

Alice and Bob run as two threads that share only the simulated link and the
authenticated classical channel. Each writes its own key store.
"""

import argparse
import os
import secrets
import socket
import sys
import threading
from dataclasses import dataclass
from typing import List, Optional, Set

from . import decoy, keystore
from .channel import Channel
from .decoy_session import DecoyParams, DecoyReport, alice_block, bob_block
from .photon_link import Detector, PnsEve, SpadReceiver, WcpSender, transmittance


@dataclass(frozen=True)
class LinkRun:
    reports: List[DecoyReport]
    eve_holds: Set[int]  # slots in which the eavesdropper kept a photon
    alice_store: str
    bob_store: str


def run(
    out_dir: str,
    blocks: int = 1,
    params: DecoyParams = DecoyParams(),
    loss_db: float = 10.0,
    detector: Detector = Detector(),
    eve: Optional[PnsEve] = None,
    seed: Optional[int] = None,
    names: tuple = ("alice", "bob"),
) -> LinkRun:
    """Run `blocks` blocks over one link. `names` label the two key stores."""
    os.makedirs(out_dir, exist_ok=True)
    alice_store = os.path.join(out_dir, names[0] + "_keys.json")
    bob_store = os.path.join(out_dir, names[1] + "_keys.json")
    auth_key = secrets.token_bytes(32)  # stands in for a pre-shared key
    session = secrets.token_hex(8)

    link_a, link_b = socket.socketpair()
    chan_a, chan_b = socket.socketpair()
    failure: List[BaseException] = []
    if detector.dead_slots != params.dead_slots:
        raise ValueError("the dead time in the parameters is not the detector's")
    receiver = SpadReceiver(link_b, params.intensities, loss_db, detector, eve, seed)

    def bob() -> None:
        try:
            chan = Channel(chan_b, auth_key, "bob")
            for _ in range(blocks):
                keys, _, _ = bob_block(chan, receiver, params)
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
        link = WcpSender(link_a)
        for block in range(blocks):
            keys, report = alice_block(chan, link, session, block, params)
            if keys:
                keystore.append(alice_store, keys)
            reports.append(report)
    except BaseException:
        chan_a.close()  # so that Bob stops waiting
        link_a.close()
        thread.join(timeout=600)
        if failure:  # Bob failed first; Alice's error is only its echo
            raise failure[0] from None
        raise
    finally:
        thread.join(timeout=600)
        for sock in (link_a, link_b, chan_a, chan_b):
            sock.close()
    if failure:
        raise failure[0]
    return LinkRun(reports, receiver.eve_holds, alice_store, bob_store)


def describe(r: DecoyReport, params: DecoyParams, expected: Optional[tuple] = None) -> str:
    """A few lines on one block, for a person to read."""
    c, e = r.counts, r.estimate
    lines = ["block %d: %d pulses, %s" % (r.block, r.pulses, r.outcome)]
    if c is None or e is None:
        return lines[0]
    lines.append(
        "  detection rate: signal %.3e, decoy %.3e, vacuum %.1e"
        % (e.gain_signal, e.gain_decoy, e.yield_vacuum)
    )
    if expected:
        lines.append("  honest channel would give: signal %.3e, decoy %.3e" % expected)
    lines.append(
        "  error rate: signal sample %.2f%% (%d of %d), decoy %.2f%% (%d of %d)"
        % (r.qber * 100, r.errors, r.sample, e.error_decoy * 100, c.errors_decoy, c.sifted_decoy)
    )
    lines.append(
        "  single-photon bounds: yield >= %.3e, error <= %.2f%%, share of signal "
        "detections >= %.1f%%" % (e.y1_lower, e.e1_upper * 100, e.single_fraction * 100)
    )
    lines.append(
        "  key: %d sifted signal bits, %d parity bits given away, %d final bits, "
        "%d keys, %.2e secret bits per pulse (asymptotic estimate %.2e per signal pulse)"
        % (r.sifted_signal, r.leaked, r.final_bits, r.keys, r.key_rate,
           decoy.key_rate(e, r.qber))
    )
    return "\n".join(lines)


def main() -> int:
    d = DecoyParams()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", required=True, help="where the two key stores go")
    parser.add_argument("--blocks", type=int, default=1)
    parser.add_argument("--pulses", type=int, default=d.pulses, help="per block")
    parser.add_argument("--mu", type=float, default=d.mu, help="signal mean photon number")
    parser.add_argument("--nu", type=float, default=d.nu, help="decoy mean photon number")
    parser.add_argument("--loss-db", type=float, default=10.0, help="channel loss")
    parser.add_argument("--efficiency", type=float, default=Detector.efficiency)
    parser.add_argument("--dark", type=float, default=Detector.dark,
                        help="dark count chance per detector per pulse")
    parser.add_argument("--dead-slots", type=int, default=Detector.dead_slots)
    parser.add_argument("--misalignment", type=float, default=Detector.misalignment)
    parser.add_argument("--pns", action="store_true",
                        help="a photon-number-splitting eavesdropper, tuned to keep "
                             "the signal detection rate unchanged")
    parser.add_argument("--seed", type=int, default=None, help="for the simulated link")
    args = parser.parse_args()

    params = DecoyParams(pulses=args.pulses, mu=args.mu, nu=args.nu,
                         dead_slots=args.dead_slots)
    detector = Detector(args.efficiency, args.dark, args.dead_slots, args.misalignment)
    channel = transmittance(args.loss_db)
    eve = PnsEve.matched(args.mu, channel, args.efficiency) if args.pns else None
    result = run(args.out_dir, args.blocks, params, args.loss_db, detector, eve, args.seed)
    eta = channel * args.efficiency
    expected = (decoy.expected_gain(args.mu, eta, args.dark),
                decoy.expected_gain(args.nu, eta, args.dark))
    out = sys.stdout
    if eve:
        out.write("eavesdropper: blocks %.0f%% of single-photon pulses, forwards %.0f%% of "
                  "multi-photon pulses less one photon\n"
                  % (eve.block_single * 100, eve.pass_multi * 100))
    for r in result.reports:
        out.write(describe(r, params, expected) + "\n")
    alice, bob = keystore.load(result.alice_store), keystore.load(result.bob_store)
    out.write("stores: alice %d keys, bob %d keys, identical: %s\n"
              % (len(alice), len(bob), "yes" if alice == bob else "NO"))
    return 0 if alice == bob else 1


if __name__ == "__main__":
    sys.exit(main())
