"""One BB84 block, from pulses to keys, as run by each side.

Alice sends the light and answers Bob's questions. Bob measures, and does
the error correction. Both end a block with the same list of 256-bit keys, or
with None when the block was abandoned (error rate too high, too little
material, or the corrected keys did not match).

Order of a block:
  1. pulses over the optical link
  2. sifting: compare bases, keep the matches
  3. error estimate on a sample that is then thrown away
  4. error correction (Cascade)
  5. a check that both keys are now equal
  6. privacy amplification
"""

import secrets
import uuid
from dataclasses import dataclass
from typing import List, Optional, Tuple

from . import postprocess as pp
from .channel import Channel, ProtocolError

KEY_BITS = 256
KEY_ID_NAMESPACE = uuid.UUID("6f1d3c52-7a0e-4b57-9d1b-2f1f0c3e8a44")


@dataclass(frozen=True)
class Params:
    pulses: int = 40000  # pulses per block
    sample_fraction: float = 0.25  # share of sifted bits spent on the estimate
    max_qber: float = 0.11  # above this the block is abandoned
    passes: int = 4  # Cascade passes


@dataclass(frozen=True)
class BlockReport:
    block: int
    pulses: int
    detected: int
    sifted: int
    sample: int
    errors: int
    qber: float
    leaked: int
    final_bits: int
    keys: int
    outcome: str  # "ok" or the reason the block was abandoned


Key = Tuple[str, bytes]  # (key_ID, 32 bytes)


def _keys(session: str, block: int, bits: List[int]) -> List[Key]:
    out = []
    for i in range(len(bits) // KEY_BITS):
        key_id = uuid.uuid5(KEY_ID_NAMESPACE, "%s:%d:%d" % (session, block, i))
        out.append((str(key_id), pp.to_bytes(bits[i * KEY_BITS : (i + 1) * KEY_BITS])))
    return out


def _outcome(qber: float, remaining: int, params: Params) -> str:
    if qber > params.max_qber:
        return "error rate above %.0f%%" % (params.max_qber * 100)
    if remaining < 2 * KEY_BITS:
        return "too few bits left after sifting"
    return "ok"


def alice_block(
    chan: Channel, link, session: str, block: int, params: Params
) -> Tuple[Optional[List[Key]], BlockReport]:
    n = params.pulses
    rng = secrets.SystemRandom()
    bases = [rng.getrandbits(1) for _ in range(n)]
    bits = [rng.getrandbits(1) for _ in range(n)]
    link.transmit(list(zip(bases, bits)))
    chan.send("sent", session=session, block=block, pulses=n)

    # Sifting. Bob speaks first so that Alice's bases are only revealed once
    # his are fixed.
    reply = chan.recv("bases")
    bob_bases = pp.from_bitstring(reply["bases"])
    detected = [bool(b) for b in pp.from_bitstring(reply["detected"])]
    if len(bob_bases) != n or len(detected) != n:
        raise ProtocolError("wrong number of bases")
    chan.send("bases", bases=pp.bitstring(bases))
    kept = pp.sift(bases, bob_bases, detected)
    sifted = [bits[i] for i in kept]

    # Error estimate on a random sample, which is then discarded.
    sample_size = int(len(sifted) * params.sample_fraction)
    positions = sorted(rng.sample(range(len(sifted)), sample_size))
    chan.send(
        "sample",
        positions=positions,
        bits=pp.bitstring([sifted[i] for i in positions]),
    )
    errors = chan.recv("errors")["errors"]
    if not isinstance(errors, int) or not 0 <= errors <= sample_size:
        raise ProtocolError("bad error count")
    qber = errors / sample_size if sample_size else 1.0
    chosen = set(positions)
    key = [b for i, b in enumerate(sifted) if i not in chosen]

    def report(leaked: int, final_bits: int, keys: int, outcome: str) -> BlockReport:
        return BlockReport(
            block, n, sum(detected), len(sifted), sample_size, errors, qber,
            leaked, final_bits, keys, outcome,
        )

    outcome = _outcome(qber, len(key), params)
    if outcome != "ok":
        return None, report(0, 0, 0, outcome)

    # Error correction: answer Bob's parity questions until he is done.
    start = chan.recv("ec_start")
    oracle = pp.ParityOracle(key, str(start["seed"]), params.passes)
    while True:
        kind, fields = chan.recv_any()
        if kind == "ec_done":
            break
        if kind != "parity":
            raise ProtocolError("expected parity or ec_done, got " + kind)
        try:
            answers = oracle.answer(fields["queries"])
        except (ValueError, TypeError, KeyError):
            raise ProtocolError("bad parity query") from None
        chan.send("parity", bits=pp.bitstring(answers))

    # Are the two keys equal now?
    salt = secrets.token_bytes(16)
    chan.send("verify", salt=salt.hex(), tag=pp.verification_tag(key, salt))
    if not chan.recv("verified")["ok"]:
        return None, report(oracle.leaked, 0, 0, "keys differ after correction")

    # Privacy amplification.
    length = pp.final_length(len(key), qber, sample_size, oracle.leaked)
    length -= length % KEY_BITS
    seed = secrets.randbits(pp.toeplitz_seed_bits(len(key), length)) if length else 0
    chan.send("amplify", seed=format(seed, "x"), length=length)
    if length == 0:
        return None, report(oracle.leaked, 0, 0, "nothing left after privacy amplification")
    keys = _keys(session, block, pp.toeplitz(key, seed, length))
    return keys, report(oracle.leaked, length, len(keys), "ok")


def bob_block(
    chan: Channel, link, params: Params
) -> Tuple[Optional[List[Key]], str, int]:
    """Returns (keys or None, session id, block number)."""
    n = params.pulses
    rng = secrets.SystemRandom()
    bases = [rng.getrandbits(1) for _ in range(n)]
    results = link.measure(bases)
    sent = chan.recv("sent")
    session, block = str(sent["session"]), int(sent["block"])
    if sent["pulses"] != n:
        raise ProtocolError("the two sides disagree on the block size")

    detected = [r is not None for r in results]
    chan.send("bases", bases=pp.bitstring(bases), detected=pp.bitstring(detected))
    alice_bases = pp.from_bitstring(chan.recv("bases")["bases"])
    if len(alice_bases) != n:
        raise ProtocolError("wrong number of bases")
    kept = pp.sift(alice_bases, bases, detected)
    sifted = [results[i] for i in kept]

    sample = chan.recv("sample")
    positions = sample["positions"]
    sample_bits = pp.from_bitstring(sample["bits"])
    expected = int(len(sifted) * params.sample_fraction)
    if (
        not isinstance(positions, list)
        or len(positions) != expected
        or len(sample_bits) != expected
        or len(set(positions)) != expected
        or any(not isinstance(i, int) or not 0 <= i < len(sifted) for i in positions)
    ):
        raise ProtocolError("bad sample")
    errors = sum(1 for i, b in zip(positions, sample_bits) if sifted[i] != b)
    chan.send("errors", errors=errors)
    qber = errors / expected if expected else 1.0
    chosen = set(positions)
    key = [b for i, b in enumerate(sifted) if i not in chosen]

    if _outcome(qber, len(key), params) != "ok":
        return None, session, block

    seed = secrets.token_hex(16)
    chan.send("ec_start", seed=seed)

    def ask(queries: List[pp.Query]) -> List[int]:
        chan.send("parity", queries=[list(q) for q in queries])
        answers = pp.from_bitstring(chan.recv("parity")["bits"])
        if len(answers) != len(queries):
            raise ProtocolError("wrong number of parities")
        return answers

    key = pp.cascade(key, ask, qber, seed, params.passes)
    chan.send("ec_done")

    verify = chan.recv("verify")
    same = pp.verification_tag(key, bytes.fromhex(verify["salt"])) == verify["tag"]
    chan.send("verified", ok=same)
    if not same:
        return None, session, block

    amplify = chan.recv("amplify")
    length = amplify["length"]
    if not isinstance(length, int) or length < 0 or length > len(key) or length % KEY_BITS:
        raise ProtocolError("bad final length")
    if length == 0:
        return None, session, block
    seed_bits = int(amplify["seed"], 16)
    return _keys(session, block, pp.toeplitz(key, seed_bits, length)), session, block
