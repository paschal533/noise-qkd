"""One decoy-state BB84 block, from weak pulses to keys, as each side runs it.

The steps of `session.py` with two changes. Alice picks a brightness for each
pulse as well as a basis and a bit, and after the detections are announced
she says which brightness each detected pulse had. And the length of the
final key comes from the decoy-state bounds on the single-photon detections
(`decoy.py`), not from the error rate alone.

Order of a block:
  1. pulses over the optical link; Bob reads the detector tags
  2. Bob announces which slots clicked and in which basis
  3. Alice answers with the matching bases and the brightness of each
  4. the decoy and vacuum bits are compared in full, a sample of the signal
     bits too; both sides run the decoy-state analysis on the same counts
  5. error correction (Cascade) on the remaining signal bits
  6. a check that both keys are now equal
  7. privacy amplification down to the single-photon share
"""

import random
import secrets
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from . import decoy
from . import postprocess as pp
from .channel import Channel, ProtocolError
from .photon_link import detections
from .session import KEY_BITS, Key, _keys

SIGNAL, DECOY, VACUUM = 0, 1, 2
LEVELS = 3


@dataclass(frozen=True)
class DecoyParams:
    pulses: int = 2_000_000  # pulses per block
    mu: float = 0.5  # mean photon number of a signal pulse
    nu: float = 0.1  # of a decoy pulse
    p_decoy: float = 0.2  # share of pulses sent as decoy
    p_vacuum: float = 0.1  # share sent as vacuum
    sample_fraction: float = 0.1  # share of sifted signal bits compared
    max_qber: float = 0.11  # above this the block is abandoned
    passes: int = 4  # Cascade passes
    sigmas: float = decoy.SIGMAS
    dead_slots: int = 0  # the detectors' dead time, in pulse slots

    def __post_init__(self) -> None:
        decoy.check_intensities(self.mu, self.nu)
        if self.pulses <= 0:
            raise ValueError("pulses must be positive")
        if min(self.p_decoy, self.p_vacuum) <= 0 or self.p_decoy + self.p_vacuum >= 1:
            raise ValueError("decoy and vacuum shares must be positive and leave room for signal")

    @property
    def intensities(self) -> Tuple[float, float, float]:
        return (self.mu, self.nu, 0.0)


@dataclass(frozen=True)
class DecoyReport:
    block: int
    pulses: int
    counts: Optional[decoy.Counts]
    estimate: Optional[decoy.Estimate]
    sifted_signal: int
    sample: int
    errors: int
    qber: float  # error rate of the signal sample
    leaked: int
    final_bits: int
    keys: int
    outcome: str  # "ok" or the reason the block was abandoned

    @property
    def key_rate(self) -> float:
        """Final secret bits per pulse sent, as achieved by this block."""
        return self.final_bits / self.pulses if self.pulses else 0.0


def _settings(n: int, params: DecoyParams) -> List[Tuple[int, int, int]]:
    """Alice's random choices: (basis, bit, level) for each pulse."""
    raw = secrets.token_bytes(3 * n)
    decoy_cut = int(params.p_decoy * 65536)
    vacuum_cut = decoy_cut + int(params.p_vacuum * 65536)
    out = []
    for i in range(n):
        pick = raw[3 * i] | (raw[3 * i + 1] << 8)
        level = DECOY if pick < decoy_cut else VACUUM if pick < vacuum_cut else SIGNAL
        byte = raw[3 * i + 2]
        out.append(((byte >> 1) & 1, byte & 1, level))
    return out


def _analyse(
    params: DecoyParams, sent: List[int], levels: List[int], same: List[int],
    errors_decoy: int,
) -> Tuple[decoy.Counts, decoy.Estimate]:
    detected = [levels.count(k) for k in range(LEVELS)]
    sifted_decoy = sum(1 for k, s in zip(levels, same) if k == DECOY and s)
    counts = decoy.Counts(
        params.mu, params.nu, sent[SIGNAL], sent[DECOY], sent[VACUUM],
        detected[SIGNAL], detected[DECOY], detected[VACUUM], sifted_decoy, errors_decoy,
    )
    return counts, decoy.estimate(counts, params.sigmas)


def _outcome(est: decoy.Estimate, qber: float, remaining: int, params: DecoyParams) -> str:
    if qber > params.max_qber:
        return "error rate above %.0f%%" % (params.max_qber * 100)
    if est.outcome != "ok":
        return est.outcome
    if remaining < 2 * KEY_BITS:
        return "too few bits left after sifting"
    return "ok"


def alice_block(
    chan: Channel, link, session: str, block: int, params: DecoyParams
) -> Tuple[Optional[List[Key]], DecoyReport]:
    n = params.pulses
    rng = secrets.SystemRandom()
    settings = _settings(n, params)
    link.transmit(settings)
    chan.send("sent", session=session, block=block, pulses=n)

    # Bob speaks first: which slots clicked, and in which basis.
    reply = chan.recv("detections")
    slots, bob_bases = reply["slots"], pp.from_bitstring(reply["bases"])
    if (
        not isinstance(slots, list)
        or len(slots) != len(bob_bases)
        or any(not isinstance(s, int) or not 0 <= s < n for s in slots)
        or any(a >= b for a, b in zip(slots, slots[1:]))
    ):
        raise ProtocolError("bad detection list")
    same = [1 if settings[s][0] == b else 0 for s, b in zip(slots, bob_bases)]
    levels = [settings[s][2] for s in slots]
    sent = [0] * LEVELS
    for _, _, level in settings:
        sent[level] += 1

    # The sifted bits. Decoy and vacuum ones are compared in full, the signal
    # ones on a sample; whatever is compared is given up.
    signal = [settings[s][1] for s, k, m in zip(slots, levels, same) if m and k == SIGNAL]
    other = [settings[s][1] for s, k, m in zip(slots, levels, same) if m and k != SIGNAL]
    sample_size = int(len(signal) * params.sample_fraction)
    positions = sorted(rng.sample(range(len(signal)), sample_size))
    chan.send(
        "sift",
        same=pp.bitstring(same),
        levels="".join(map(str, levels)),
        sent=sent,
        other=pp.bitstring(other),
        positions=positions,
        bits=pp.bitstring([signal[i] for i in positions]),
    )
    errors = chan.recv("errors")
    wrong, wrong_decoy = errors["signal"], errors["decoy"]
    sifted_decoy = sum(1 for k, m in zip(levels, same) if m and k == DECOY)
    if (
        not isinstance(wrong, int) or not 0 <= wrong <= sample_size
        or not isinstance(wrong_decoy, int) or not 0 <= wrong_decoy <= sifted_decoy
    ):
        raise ProtocolError("bad error count")
    qber = wrong / sample_size if sample_size else 1.0
    counts, est = _analyse(params, sent, levels, same, wrong_decoy)
    chosen = set(positions)
    key = [b for i, b in enumerate(signal) if i not in chosen]

    def report(leaked: int, final_bits: int, keys: int, outcome: str) -> DecoyReport:
        return DecoyReport(block, n, counts, est, len(signal), sample_size, wrong, qber,
                           leaked, final_bits, keys, outcome)

    outcome = _outcome(est, qber, len(key), params)
    if outcome != "ok":
        return None, report(0, 0, 0, outcome)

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

    salt = secrets.token_bytes(16)
    chan.send("verify", salt=salt.hex(), tag=pp.verification_tag(key, salt))
    if not chan.recv("verified")["ok"]:
        return None, report(oracle.leaked, 0, 0, "keys differ after correction")

    length = decoy.final_length(len(key), est, oracle.leaked, pp.VERIFY_BITS)
    length -= length % KEY_BITS
    seed = secrets.randbits(pp.toeplitz_seed_bits(len(key), length)) if length else 0
    chan.send("amplify", seed=format(seed, "x"), length=length)
    if length == 0:
        return None, report(oracle.leaked, 0, 0, "nothing left after privacy amplification")
    keys = _keys(session, block, pp.toeplitz(key, seed, length))
    return keys, report(oracle.leaked, length, len(keys), "ok")


def bob_block(
    chan: Channel, link, params: DecoyParams
) -> Tuple[Optional[List[Key]], str, int]:
    """Returns (keys or None, session id, block number)."""
    n = params.pulses
    seen: Dict[int, Tuple[int, int]] = detections(
        link.tags(n), random.Random(secrets.randbits(64)), params.dead_slots
    )
    sent_msg = chan.recv("sent")
    session, block = str(sent_msg["session"]), int(sent_msg["block"])
    if sent_msg["pulses"] != n:
        raise ProtocolError("the two sides disagree on the block size")

    slots = sorted(seen)
    chan.send("detections", slots=slots, bases=pp.bitstring([seen[s][0] for s in slots]))
    sift = chan.recv("sift")
    same = pp.from_bitstring(sift["same"])
    levels_text, sent = sift["levels"], sift["sent"]
    if (
        len(same) != len(slots)
        or not isinstance(levels_text, str)
        or len(levels_text) != len(slots)
        or levels_text.strip("012")
        or not isinstance(sent, list)
        or len(sent) != LEVELS
        or any(not isinstance(c, int) or c < 0 for c in sent)
        or sum(sent) != n
    ):
        raise ProtocolError("bad sifting message")
    levels = [int(c) for c in levels_text]
    signal = [seen[s][1] for s, k, m in zip(slots, levels, same) if m and k == SIGNAL]
    other = [(seen[s][1], k) for s, k, m in zip(slots, levels, same) if m and k != SIGNAL]

    alice_other = pp.from_bitstring(sift["other"])
    positions, sample_bits = sift["positions"], pp.from_bitstring(sift["bits"])
    expected = int(len(signal) * params.sample_fraction)
    if (
        len(alice_other) != len(other)
        or not isinstance(positions, list)
        or len(positions) != expected
        or len(sample_bits) != expected
        or len(set(positions)) != expected
        or any(not isinstance(i, int) or not 0 <= i < len(signal) for i in positions)
    ):
        raise ProtocolError("bad sample")
    wrong = sum(1 for i, b in zip(positions, sample_bits) if signal[i] != b)
    wrong_decoy = sum(1 for (b, k), a in zip(other, alice_other) if k == DECOY and a != b)
    chan.send("errors", signal=wrong, decoy=wrong_decoy)
    qber = wrong / expected if expected else 1.0
    _, est = _analyse(params, sent, levels, same, wrong_decoy)
    chosen = set(positions)
    key = [b for i, b in enumerate(signal) if i not in chosen]

    if _outcome(est, qber, len(key), params) != "ok":
        return None, session, block

    seed = secrets.token_hex(16)
    chan.send("ec_start", seed=seed)

    leaked = 0

    def ask(queries: List[pp.Query]) -> List[int]:
        nonlocal leaked
        chan.send("parity", queries=[list(q) for q in queries])
        answers = pp.from_bitstring(chan.recv("parity")["bits"])
        if len(answers) != len(queries):
            raise ProtocolError("wrong number of parities")
        leaked += len(answers)
        return answers

    key = pp.cascade(key, ask, qber, seed, params.passes)
    chan.send("ec_done")

    verify = chan.recv("verify")
    equal = pp.verification_tag(key, bytes.fromhex(verify["salt"])) == verify["tag"]
    chan.send("verified", ok=equal)
    if not equal:
        return None, session, block

    amplify = chan.recv("amplify")
    length = amplify["length"]
    # Bob counted the parity bits himself, so he knows the one right length.
    allowed = decoy.final_length(len(key), est, leaked, pp.VERIFY_BITS)
    allowed -= allowed % KEY_BITS
    if length != allowed:
        raise ProtocolError("bad final length")
    if length == 0:
        return None, session, block
    return _keys(session, block, pp.toeplitz(key, int(amplify["seed"], 16), length)), session, block
