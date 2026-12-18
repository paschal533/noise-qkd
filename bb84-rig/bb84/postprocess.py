"""The steps after the light: sifting, error estimate, error correction,
privacy amplification. Pure functions, no I/O.

Bits are lists of 0 and 1. Positions always refer to the list as it stands at
that step.
"""

import hashlib
import math
from typing import Callable, List, Optional, Sequence, Tuple

Query = Tuple[int, int, int]  # (pass, start, end) in that pass's shuffled order
Ask = Callable[[List[Query]], List[int]]


def sift(
    bases_a: Sequence[int], bases_b: Sequence[int], detected: Sequence[bool]
) -> List[int]:
    """Positions where Bob detected a pulse and both used the same basis."""
    return [
        i
        for i, (a, b, d) in enumerate(zip(bases_a, bases_b, detected))
        if d and a == b
    ]


def h2(p: float) -> float:
    """Binary entropy, in bits."""
    if p <= 0.0 or p >= 1.0:
        return 0.0
    return -p * math.log2(p) - (1 - p) * math.log2(1 - p)


def permutation(seed: str, pass_no: int, n: int) -> List[int]:
    """The shuffled order of pass `pass_no`. Pass 0 is the natural order.

    Both sides derive it from the public seed. It is defined by hashes rather
    than by a library shuffle so that two machines always agree.
    """
    if pass_no == 0:
        return list(range(n))
    prefix = ("%s:%d:" % (seed, pass_no)).encode("ascii")
    return sorted(
        range(n), key=lambda i: hashlib.sha256(prefix + str(i).encode()).digest()
    )


def block_size(qber: float, n: int) -> int:
    """First-pass block size for Cascade: about 0.73 / error rate."""
    return max(2, min(n, math.ceil(0.73 / max(qber, 0.005))))


class ParityOracle:
    """Alice's side of error correction: she answers parity questions."""

    def __init__(self, bits: Sequence[int], seed: str, passes: int) -> None:
        self.bits = list(bits)
        self.perms = [permutation(seed, p, len(bits)) for p in range(passes)]
        self.leaked = 0

    def answer(self, queries: Sequence[Sequence[int]]) -> List[int]:
        n = len(self.bits)
        out = []
        for query in queries:
            if len(query) != 3:
                raise ValueError("bad parity query")
            p, start, end = query
            if not (0 <= p < len(self.perms) and 0 <= start < end <= n):
                raise ValueError("bad parity query")
            perm = self.perms[p]
            out.append(sum(self.bits[perm[i]] for i in range(start, end)) & 1)
        self.leaked += len(out)
        return out


def cascade(
    bits: Sequence[int], ask: Ask, qber: float, seed: str, passes: int = 4
) -> List[int]:
    """Bob's side of Cascade: returns his bits corrected towards Alice's.

    `ask` sends parity queries to Alice and returns her answers. Every answer
    is one bit given away; the oracle on Alice's side counts them.
    """
    n = len(bits)
    bits = list(bits)
    first = block_size(qber, n)
    perms: List[List[int]] = []
    where: List[List[int]] = []  # where[p][index] = position in pass p's order
    sizes: List[int] = []
    alice: List[List[int]] = []

    def parity(p: int, start: int, end: int) -> int:
        perm = perms[p]
        return sum(bits[perm[i]] for i in range(start, end)) & 1

    def bounds(p: int, block: int) -> Tuple[int, int]:
        start = block * sizes[p]
        return start, min(start + sizes[p], n)

    for p in range(passes):
        perm = permutation(seed, p, n)
        inverse = [0] * n
        for position, index in enumerate(perm):
            inverse[index] = position
        perms.append(perm)
        where.append(inverse)
        sizes.append(min(n, first * (2**p)))
        count = math.ceil(n / sizes[p])
        alice.append(ask([(p,) + bounds(p, j) for j in range(count)]))

        work = [
            (p, j) for j in range(count) if parity(p, *bounds(p, j)) != alice[p][j]
        ]
        while work:
            q, j = work.pop()
            low, high = bounds(q, j)
            if parity(q, low, high) == alice[q][j]:
                continue  # an earlier fix already repaired this block
            while high - low > 1:
                mid = (low + high) // 2
                if parity(q, low, mid) != ask([(q, low, mid)])[0]:
                    high = mid
                else:
                    low = mid
            index = perms[q][low]
            bits[index] ^= 1
            # The fix changes the parity of one block in every earlier pass,
            # which may expose a second error hidden there.
            for r in range(p + 1):
                block = where[r][index] // sizes[r]
                if parity(r, *bounds(r, block)) != alice[r][block]:
                    work.append((r, block))
    return bits


def verification_tag(bits: Sequence[int], salt: bytes) -> str:
    """A 64-bit check that both corrected keys are the same."""
    data = salt + bytes(bits)
    return hashlib.sha256(data).hexdigest()[:16]


VERIFY_BITS = 64


def final_length(
    n: int,
    qber: float,
    sample: int,
    leaked: int,
    failure: float = 1e-6,
) -> int:
    """How many bits privacy amplification may keep.

    The key length of Tomamichel, Lim, Gisin and Renner, "Tight finite-key
    analysis for quantum cryptography" (2012), equation 2, with q = 1:

        n(1 - h2(Q + mu)) - leak_EC - log2(2 / (eps_sec^2 eps_cor))
        mu = sqrt((n + k)/(n k) * (k + 1)/k * ln(4 / eps_sec))

    where n is the length of the key block, k the number of compared bits,
    `failure` is eps_sec, and eps_cor is 2^-VERIFY_BITS, the chance that the
    equality check passes on keys that differ. mu covers the compared bits
    being a sample of the block, not the block itself.

    Two things differ from the paper, so this is its formula and not its
    proof: Q here is the rate that was observed, where the paper fixes a
    tolerance beforehand and aborts above it, and the compared bits are
    drawn from both bases, where the paper keys one basis and tests the
    other. With classical light there is no secrecy for it to protect.
    """
    if n <= 0 or sample <= 0:
        return 0
    allowance = math.sqrt(
        (n + sample) / (n * sample) * (sample + 1) / sample * math.log(4 / failure)
    )
    worst = min(0.5, qber + allowance)
    margin = math.ceil(math.log2(2 / failure**2))
    return max(0, math.floor(n * (1 - h2(worst))) - leaked - VERIFY_BITS - margin)


def toeplitz_seed_bits(n: int, out: int) -> int:
    return n + out - 1


def toeplitz(bits: Sequence[int], seed: int, out: int) -> List[int]:
    """Privacy amplification: multiply the key by a Toeplitz matrix over GF(2).

    The matrix has `out` rows and len(bits) columns and is fixed by a public
    random seed of len(bits) + out - 1 bits. Row i is the seed shifted by i.
    """
    n = len(bits)
    if out < 0 or out > n:
        raise ValueError("output longer than input")
    key = 0
    for bit in bits:
        key = (key << 1) | bit
    mask = (1 << n) - 1
    return [bin((seed >> i) & mask & key).count("1") & 1 for i in range(out)]


def to_bytes(bits: Sequence[int]) -> bytes:
    if len(bits) % 8:
        raise ValueError("not a whole number of bytes")
    return bytes(
        int("".join(map(str, bits[i : i + 8])), 2) for i in range(0, len(bits), 8)
    )


def bitstring(bits: Sequence[Optional[int]]) -> str:
    return "".join("1" if b else "0" for b in bits)


def from_bitstring(text: str) -> List[int]:
    if not isinstance(text, str) or text.strip("01"):
        raise ValueError("not a bit string")
    return [1 if c == "1" else 0 for c in text]
