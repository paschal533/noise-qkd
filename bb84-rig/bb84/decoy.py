"""Decoy-state analysis: what can be said about the single-photon pulses.

A weak laser pulse holds a random number of photons. Only the pulses that
held exactly one are safe to make key from, and nobody can tell which those
were. Alice therefore sends each pulse at one of three brightnesses, chosen
at random: signal (mean photon number mu), decoy (nu, dimmer) and vacuum
(nothing). An eavesdropper cannot tell them apart, so whatever she does to a
pulse depends only on its photon number. Comparing how often each brightness
is detected then bounds

  Y1, the chance that a single-photon pulse is detected, from below, and
  e1, the error rate among those detections, from above.

The bounds are the vacuum + weak decoy ones of Ma, Qi, Zhao and Lo,
"Practical decoy state for quantum key distribution", Phys. Rev. A 72,
012326 (2005), equations 34 to 42, and the key rate is the GLLP one used
there.

Finite statistics are handled by widening every measured rate by a number of
standard deviations before it goes into a bound. That is the treatment of
the 2005 paper. It is not a composable finite-key proof, and the error rate
is taken over both bases together where a proof bounds the phase error of
the key basis. Treat the output as an estimate.
"""

import math
from dataclasses import dataclass
from typing import Tuple

from .postprocess import h2

SIGMAS = 5.0  # standard deviations of margin on every measured rate
EC_EFFICIENCY = 1.16  # assumed error-correction overhead, for rate estimates


def rate_interval(count: int, trials: int, sigmas: float = SIGMAS) -> Tuple[float, float]:
    """A (low, high) interval for a rate seen as `count` out of `trials`.

    The Wilson score interval: about `sigmas` standard deviations wide, and
    still sensible when the count is zero.
    """
    if trials <= 0:
        return 0.0, 1.0
    if not 0 <= count <= trials:
        raise ValueError("count outside 0..trials")
    z2 = sigmas * sigmas
    p = count / trials
    centre = p + z2 / (2 * trials)
    half = sigmas * math.sqrt(p * (1 - p) / trials + z2 / (4 * trials * trials))
    scale = 1 + z2 / trials
    return max(0.0, (centre - half) / scale), min(1.0, (centre + half) / scale)


@dataclass(frozen=True)
class Counts:
    """What one block measured. All counts are of pulses.

    sent_*:     pulses sent at each brightness
    detected_*: of those, how many Bob detected, in any basis
    sifted_decoy, errors_decoy: decoy detections with equal bases, and how
                many of them had the wrong bit
    """

    mu: float
    nu: float
    sent_signal: int
    sent_decoy: int
    sent_vacuum: int
    detected_signal: int
    detected_decoy: int
    detected_vacuum: int
    sifted_decoy: int
    errors_decoy: int


@dataclass(frozen=True)
class Estimate:
    gain_signal: float  # Q_mu as measured
    gain_decoy: float  # Q_nu as measured
    yield_vacuum: float  # Y0 as measured
    error_decoy: float  # E_nu as measured
    y1_lower: float  # lower bound on the single-photon yield
    e1_upper: float  # upper bound on the single-photon error rate
    single_fraction: float  # lower bound on the share of signal detections
    #                         that came from single-photon pulses
    secret_fraction: float  # secret bits per sifted signal bit, before the
    #                         cost of error correction
    outcome: str  # "ok" or why no key may be made


def check_intensities(mu: float, nu: float) -> None:
    if not 0 < nu < mu <= 1:
        raise ValueError("need 0 < nu < mu <= 1")


def estimate(c: Counts, sigmas: float = SIGMAS) -> Estimate:
    """Bound the single-photon yield and error rate from one block's counts."""
    check_intensities(c.mu, c.nu)
    mu, nu = c.mu, c.nu
    q_mu_lo, q_mu_hi = rate_interval(c.detected_signal, c.sent_signal, sigmas)
    q_nu_lo, q_nu_hi = rate_interval(c.detected_decoy, c.sent_decoy, sigmas)
    y0_lo, y0_hi = rate_interval(c.detected_vacuum, c.sent_vacuum, sigmas)
    _, e_nu_hi = rate_interval(c.errors_decoy, c.sifted_decoy, sigmas)

    gain_signal = c.detected_signal / c.sent_signal if c.sent_signal else 0.0
    gain_decoy = c.detected_decoy / c.sent_decoy if c.sent_decoy else 0.0
    yield_vacuum = c.detected_vacuum / c.sent_vacuum if c.sent_vacuum else 0.0
    error_decoy = c.errors_decoy / c.sifted_decoy if c.sifted_decoy else 0.0

    def result(y1: float, e1: float, single: float, secret: float, outcome: str) -> Estimate:
        return Estimate(gain_signal, gain_decoy, yield_vacuum, error_decoy,
                        y1, e1, single, secret, outcome)

    if min(c.sent_signal, c.sent_decoy, c.sent_vacuum) <= 0 or c.sifted_decoy <= 0:
        return result(0.0, 0.5, 0.0, 0.0, "too few pulses of one brightness to analyse")

    # Lower bound on Y1 (Ma et al., eq. 34 and 35). Every measured rate is
    # taken at the end of its interval that makes the bound smaller.
    y1 = (mu / (mu * nu - nu * nu)) * (
        q_nu_lo * math.exp(nu)
        - q_mu_hi * math.exp(mu) * nu * nu / (mu * mu)
        - (mu * mu - nu * nu) / (mu * mu) * y0_hi
    )
    if y1 <= 0:
        return result(
            max(y1, 0.0), 0.5, 0.0, 0.0,
            "no single-photon detections can be shown: the decoy pulses were "
            "detected too rarely for the signal rate (photon-number splitting, "
            "or too much loss)",
        )

    # Upper bound on e1 (eq. 37). Vacuum detections are errors half the time.
    e1 = (e_nu_hi * q_nu_hi * math.exp(nu) - 0.5 * y0_lo) / (y1 * nu)
    e1 = min(0.5, max(0.0, e1))
    single = min(1.0, y1 * mu * math.exp(-mu) / q_mu_hi)
    secret = single * (1 - h2(e1))
    if secret <= 0:
        return result(y1, e1, single, 0.0, "single-photon error rate bound too high")
    return result(y1, e1, single, secret, "ok")


def key_rate(est: Estimate, error_signal: float, sift: float = 0.5,
             ec_efficiency: float = EC_EFFICIENCY) -> float:
    """Estimated secret bits per signal pulse sent (GLLP, Ma et al. eq. 1).

    R = sift * Q_mu * (single_fraction * (1 - h2(e1)) - f * h2(E_mu))
    """
    if est.outcome != "ok":
        return 0.0
    per_sifted = est.secret_fraction - ec_efficiency * h2(error_signal)
    return max(0.0, sift * est.gain_signal * per_sifted)


def final_length(n: int, est: Estimate, leaked: int, verify_bits: int = 64,
                 failure: float = 1e-6) -> int:
    """Bits privacy amplification may keep from `n` corrected signal bits.

    n * single_fraction * (1 - h2(e1)) - leaked - verification - margin
    """
    if n <= 0 or est.outcome != "ok":
        return 0
    margin = 2 * math.ceil(math.log2(1 / failure))
    return max(0, math.floor(n * est.secret_fraction) - leaked - verify_bits - margin)


def expected_gain(intensity: float, transmittance: float, dark: float,
                  detectors: int = 4) -> float:
    """The detection chance of a pulse on an honest channel, for comparison.

    `transmittance` is channel times detector efficiency, `dark` the dark
    count chance per detector per pulse.
    """
    quiet = (1 - dark) ** detectors
    return 1 - quiet * math.exp(-intensity * transmittance)
