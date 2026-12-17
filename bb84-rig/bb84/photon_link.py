"""The single-photon optical link: weak laser pulses in, detector clicks out.

This is the light layer of the larger rig, in simulation. Its two ends:

  sender.transmit(pulses)   pulses is a list of (basis, bit, level); level
                            picks one of the source's brightness settings
  receiver.tags(count)      the clicks seen while `count` pulses arrived, as
                            (slot, channel) pairs in slot order, slot 0
                            being the first of these pulses

A tag is what a time tagger behind four single-photon detectors gives once
its timestamps are binned into pulse slots: which pulse slot, which detector.
Bob's basis choice is passive (a beam splitter sends each photon to one of
two analysers), so there are four detectors and the channel number says both
which basis measured the photon and which bit it read:

  channel = 2 * basis + bit

A hardware link has to offer these two methods and nothing else changes
above it. The binning of raw timestamps into slots belongs to that driver.

`WcpSender` and `SpadReceiver` are the simulated link, over a socket. The
receiver end simulates everything on the way: the photon number of each
pulse, an optional photon-number-splitting eavesdropper, channel loss, and
the detectors (efficiency, dark counts, dead time, misalignment).
"""

import math
import random
import socket
import struct
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .optics import MAX_PULSES, _recv_exact

WcpPulse = Tuple[int, int, int]  # (basis, bit, level)
Tag = Tuple[int, int]  # (slot, channel)

CHANNELS = 4
MAX_LEVELS = 8


def channel_of(basis: int, bit: int) -> int:
    return 2 * basis + bit


def transmittance(loss_db: float) -> float:
    if loss_db < 0:
        raise ValueError("loss in dB cannot be negative")
    return 10 ** (-loss_db / 10)


@dataclass(frozen=True)
class Detector:
    """One single-photon detector, and the four of them are alike.

    efficiency:   chance an arriving photon makes a click
    dark:         chance of a click in a slot with no photon
    dead_slots:   pulse slots the detector is blind for after a click
    misalignment: chance a photon measured in its own basis lands on the
                  detector for the other bit
    """

    efficiency: float = 0.5
    dark: float = 1e-6
    dead_slots: int = 0
    misalignment: float = 0.015

    def __post_init__(self) -> None:
        for name in ("efficiency", "dark", "misalignment"):
            if not 0.0 <= getattr(self, name) <= 1.0:
                raise ValueError(name + " must be between 0 and 1")
        if self.dead_slots < 0:
            raise ValueError("dead_slots cannot be negative")


@dataclass(frozen=True)
class PnsEve:
    """A photon-number-splitting eavesdropper.

    She counts the photons in each pulse without disturbing them. From a
    pulse with two or more she keeps one and sends the rest on; a pulse with
    one she can only block or let through. What she lets through travels on
    a lossless line of her own, so that Bob still sees the detection rate he
    expects. She waits for the bases to be announced before measuring what
    she kept, so she causes no errors.

    block_single: chance she blocks a single-photon pulse
    pass_multi:   chance she forwards a multi-photon pulse (less one photon)
    """

    block_single: float = 1.0
    pass_multi: float = 1.0

    def __post_init__(self) -> None:
        for name in ("block_single", "pass_multi"):
            if not 0.0 <= getattr(self, name) <= 1.0:
                raise ValueError(name + " must be between 0 and 1")

    @staticmethod
    def matched(mu: float, channel: float, efficiency: float) -> "PnsEve":
        """The strongest attack that leaves the signal detection rate as it
        would be on an honest channel of transmittance `channel`."""
        target = 1 - math.exp(-mu * channel * efficiency)
        multi = 0.0
        p = math.exp(-mu) * mu  # P(n = 1)
        p_single = p
        for n in range(2, 40):
            p = p * mu / n
            multi += p * (1 - (1 - efficiency) ** (n - 1))
        if multi >= target:
            return PnsEve(block_single=1.0, pass_multi=target / multi)
        through = (target - multi) / (p_single * efficiency)
        return PnsEve(block_single=max(0.0, 1 - through), pass_multi=1.0)


class WcpSender:
    """Alice's end: a weak-coherent-pulse source with a few brightness levels."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock

    def transmit(self, pulses: Sequence[WcpPulse]) -> None:
        body = bytes((level << 2) | (basis << 1) | bit for basis, bit, level in pulses)
        self.sock.sendall(struct.pack(">I", len(body)) + body)


def _poisson_cdf(mean: float) -> List[float]:
    cdf, p, total = [], math.exp(-mean), 0.0
    for n in range(40):
        total += p
        cdf.append(total)
        p = p * mean / (n + 1)
    return cdf


class SpadReceiver:
    """Bob's end of the simulated link, and everything that happens on the way.

    intensities: mean photon number of each brightness level of the source
    loss_db:     channel loss
    eve:         a photon-number-splitting eavesdropper, or None

Tags count slots from the start of the call that returned them; dead
    time carries over from one call to the next. After a run, `eve_holds` is
    the set of slots, counted from the first pulse ever, in which the
    eavesdropper kept a photon and Bob was sent the rest.
    """

    def __init__(
        self,
        sock: socket.socket,
        intensities: Sequence[float],
        loss_db: float = 0.0,
        detector: Detector = Detector(),
        eve: Optional[PnsEve] = None,
        seed: Optional[int] = None,
    ) -> None:
        if not 0 < len(intensities) <= MAX_LEVELS:
            raise ValueError("between 1 and %d brightness levels" % MAX_LEVELS)
        if any(m < 0 for m in intensities):
            raise ValueError("a mean photon number cannot be negative")
        self.sock = sock
        self.cdfs = [_poisson_cdf(m) for m in intensities]
        self.channel = transmittance(loss_db)
        self.detector = detector
        self.eve = eve
        self.rng = random.Random(seed)
        self.dead_until = [0] * CHANNELS
        self.slot = 0  # slots seen so far, so that dead time spans calls
        self.eve_holds: set = set()

    def _photons(self, level: int) -> int:
        u = self.rng.random()
        cdf = self.cdfs[level]
        n = 0
        while n < len(cdf) - 1 and u > cdf[n]:
            n += 1
        return n

    def tags(self, count: int) -> List[Tag]:
        (sent,) = struct.unpack(">I", _recv_exact(self.sock, 4))
        if sent > MAX_PULSES or sent != count:
            raise ValueError("pulse count does not match")
        raw = _recv_exact(self.sock, count)
        rng, det, eve = self.rng, self.detector, self.eve
        random_, dead = rng.random, self.dead_until
        any_dark = 1 - (1 - det.dark) ** CHANNELS
        out: List[Tag] = []
        for index, byte in enumerate(raw):
            level, basis, bit = byte >> 2, (byte >> 1) & 1, byte & 1
            if level >= len(self.cdfs):
                raise ValueError("brightness level the source does not have")
            photons = self._photons(level)
            dark = random_() < any_dark
            if photons == 0 and not dark:
                continue
            slot = self.slot + index  # counted from the first pulse ever
            survive = self.channel
            if eve is not None and photons:
                if photons == 1:
                    if random_() < eve.block_single:
                        photons = 0
                elif random_() < eve.pass_multi:
                    photons -= 1
                    self.eve_holds.add(slot)
                else:
                    photons = 0
                survive = 1.0  # her own lossless line
            hit = [False] * CHANNELS
            for _ in range(photons):
                if random_() >= survive or random_() >= det.efficiency:
                    continue
                measured = rng.getrandbits(1)  # the beam splitter
                if measured == basis:
                    read = bit ^ 1 if random_() < det.misalignment else bit
                else:
                    read = rng.getrandbits(1)
                hit[channel_of(measured, read)] = True
            if dark:
                # One detector fired on its own. Two at once is rarer than
                # the dark rate squared and is left out.
                hit[rng.randrange(CHANNELS)] = True
            for ch in range(CHANNELS):
                if hit[ch] and slot >= dead[ch]:
                    out.append((index, ch))
                    dead[ch] = slot + 1 + det.dead_slots
        self.slot += count
        return out


def detections(
    tags: Sequence[Tag], rng: random.Random, dead_slots: int = 0
) -> Dict[int, Tuple[int, int]]:
    """Turn tags into one (basis, bit) per slot that had a click.

    A slot can have clicks on more than one detector. Throwing those slots
    away would let an eavesdropper choose which slots survive, so they are
    kept: the basis is picked at random among those that clicked, and the bit
    is random when both detectors of that basis fired.

    `dead_slots` is the detectors' dead time. While one detector of a basis
    is dead, a click in that basis can only be the other bit, so anyone who
    knows the earlier click knows this one. Such slots are dropped: a slot
    counts only if both detectors of the chosen basis were awake.
    """
    if dead_slots < 0:
        raise ValueError("dead_slots cannot be negative")
    by_slot: Dict[int, List[int]] = {}
    for slot, channel in tags:
        if not 0 <= channel < CHANNELS:
            raise ValueError("no such detector channel")
        by_slot.setdefault(slot, []).append(channel)
    out: Dict[int, Tuple[int, int]] = {}
    last = [None] * CHANNELS  # the slot of each detector's latest click
    for slot in sorted(by_slot):
        channels = by_slot[slot]
        bases = sorted({ch >> 1 for ch in channels})
        basis = bases[0] if len(bases) == 1 else rng.choice(bases)
        bits = sorted({ch & 1 for ch in channels if ch >> 1 == basis})
        bit = bits[0] if len(bits) == 1 else rng.getrandbits(1)
        awake = all(
            last[ch] is None or slot - last[ch] > dead_slots
            for ch in (channel_of(basis, 0), channel_of(basis, 1))
        )
        for ch in channels:
            last[ch] = slot
        if awake:
            out[slot] = (basis, bit)
    return out
