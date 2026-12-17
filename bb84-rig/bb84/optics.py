"""The optical link between the sender (Alice) and the receiver (Bob).

A link has two ends. Alice's end takes a list of pulses, each a (basis, bit)
pair, and Bob's end measures the same number of pulses in bases he chooses.
Basis 0 is rectilinear (0 and 90 degrees), basis 1 is diagonal (45 and 135).

`SimSender` and `SimReceiver` are a simulated link over a socket, so the two
ends can sit in one process or two. A hardware link (lasers and photodiodes on
GPIO) has to offer the same two methods and nothing else changes above it.

The simulation is of the BB84 rules, not of the tabletop rig. A measurement in
the wrong basis gives a random bit here, as it would with single photons. With
the rig's classical light Bob would instead see two half-bright detectors.
"""

import random
import socket
import struct
from typing import List, Optional, Sequence, Tuple

Pulse = Tuple[int, int]  # (basis, bit)

MAX_PULSES = 1 << 22


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    chunks = []
    while n > 0:
        chunk = sock.recv(min(n, 65536))
        if not chunk:
            raise ConnectionError("optical link closed")
        chunks.append(chunk)
        n -= len(chunk)
    return b"".join(chunks)


class SimSender:
    """Alice's end of the simulated link."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock

    def transmit(self, pulses: Sequence[Pulse]) -> None:
        body = bytes((basis << 1) | bit for basis, bit in pulses)
        self.sock.sendall(struct.pack(">I", len(body)) + body)


class SimReceiver:
    """Bob's end of the simulated link, and everything that happens on the way.

    noise: chance that a detected bit is flipped.
    loss:  chance that a pulse is not detected at all.
    eve:   chance that an eavesdropper measures the pulse in a random basis
           and sends on what she saw (intercept and resend).
    """

    def __init__(
        self,
        sock: socket.socket,
        noise: float = 0.0,
        loss: float = 0.0,
        eve: float = 0.0,
        seed: Optional[int] = None,
    ) -> None:
        for name, value in (("noise", noise), ("loss", loss), ("eve", eve)):
            if not 0.0 <= value <= 1.0:
                raise ValueError(name + " must be between 0 and 1")
        self.sock = sock
        self.noise = noise
        self.loss = loss
        self.eve = eve
        self.rng = random.Random(seed)
        self.intercepted = 0

    def measure(self, bases: Sequence[int]) -> List[Optional[int]]:
        """One result per pulse: the bit Bob read, or None for no detection."""
        (count,) = struct.unpack(">I", _recv_exact(self.sock, 4))
        if count > MAX_PULSES or count != len(bases):
            raise ValueError("pulse count does not match the bases given")
        raw = _recv_exact(self.sock, count)
        rng = self.rng
        results: List[Optional[int]] = []
        for byte, bob_basis in zip(raw, bases):
            basis, bit = byte >> 1, byte & 1
            if rng.random() < self.eve:
                self.intercepted += 1
                eve_basis = rng.getrandbits(1)
                if eve_basis != basis:
                    bit = rng.getrandbits(1)
                basis = eve_basis
            if rng.random() < self.loss:
                results.append(None)
                continue
            if bob_basis != basis:
                bit = rng.getrandbits(1)
            if rng.random() < self.noise:
                bit ^= 1
            results.append(bit)
        return results
