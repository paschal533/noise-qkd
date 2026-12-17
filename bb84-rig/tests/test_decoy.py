"""Tests for the single-photon link and the decoy-state analysis.
Run from the bb84-rig folder: pytest"""

import math
import random
import socket
import threading

import pytest

from bb84 import decoy, keystore
from bb84.decoy_session import DecoyParams
from bb84.photon_link import (Detector, PnsEve, SpadReceiver, WcpSender, channel_of,
                              detections, transmittance)
from bb84.run_decoy import run

MU, NU = 0.5, 0.1


def link(pulses, intensities, **kwargs):
    """Send `pulses` over a fresh simulated link and return (tags, receiver)."""
    a, b = socket.socketpair()
    # Sent from a thread: a long burst does not fit in the socket's buffer.
    sender = threading.Thread(target=WcpSender(a).transmit, args=(pulses,))
    sender.start()
    try:
        receiver = SpadReceiver(b, intensities, **kwargs)
        return receiver.tags(len(pulses)), receiver
    finally:
        b.close()
        sender.join(timeout=30)
        a.close()


def ideal_counts(eta, dark=1e-6, error=0.015, n=10**9, pns=False):
    """The counts an endless run would give on a channel of transmittance eta."""
    q_mu = decoy.expected_gain(MU, eta, dark)
    q_nu = decoy.expected_gain(NU, eta, dark)
    if pns:  # the decoy rate an attacker who blocks single photons leaves
        q_nu = q_mu * (NU / MU) ** 2
    y0 = decoy.expected_gain(0, eta, dark)
    sent = [int(n * 0.7), int(n * 0.2), int(n * 0.1)]
    sifted = int(sent[1] * q_nu / 2)
    return decoy.Counts(MU, NU, sent[0], sent[1], sent[2], int(sent[0] * q_mu),
                        int(sent[1] * q_nu), int(sent[2] * y0), sifted, int(sifted * error))


# --- analysis ----------------------------------------------------------------

def test_rate_interval_holds_the_rate_and_copes_with_zero():
    low, high = decoy.rate_interval(50, 1000)
    assert low < 0.05 < high and high - low < 0.09
    low, high = decoy.rate_interval(0, 1000)
    assert low == 0.0 and 0 < high < 0.05
    assert decoy.rate_interval(0, 0) == (0.0, 1.0)
    with pytest.raises(ValueError):
        decoy.rate_interval(5, 4)


def test_bounds_are_on_the_safe_side_of_the_truth_and_close_to_it():
    eta = 0.05
    est = decoy.estimate(ideal_counts(eta))
    assert est.outcome == "ok"
    assert 0.9 * eta < est.y1_lower <= eta  # the true single-photon yield is eta
    assert 0.015 <= est.e1_upper < 0.03
    true_share = eta * MU * math.exp(-MU) / est.gain_signal
    assert 0.9 * true_share < est.single_fraction <= true_share
    assert decoy.key_rate(est, 0.015) > 0


def test_fewer_pulses_give_looser_bounds():
    many = decoy.estimate(ideal_counts(0.05, n=10**9))
    few = decoy.estimate(ideal_counts(0.05, n=3 * 10**6))
    assert few.outcome == "ok"
    assert few.y1_lower < many.y1_lower and few.e1_upper > many.e1_upper


def test_counts_of_a_photon_number_splitting_attack_give_no_key():
    est = decoy.estimate(ideal_counts(0.05, pns=True))
    assert est.outcome != "ok" and "single-photon" in est.outcome
    assert est.secret_fraction == 0 and decoy.key_rate(est, 0.015) == 0
    assert decoy.final_length(10000, est, 0) == 0


def test_a_high_decoy_error_rate_gives_no_key():
    est = decoy.estimate(ideal_counts(0.05, error=0.5))
    assert est.outcome == "single-photon error rate bound too high"


def test_final_length_takes_off_what_error_correction_gave_away():
    est = decoy.estimate(ideal_counts(0.05))
    full = decoy.final_length(10000, est, 0)
    assert 0 < full < 10000 * est.secret_fraction
    assert decoy.final_length(10000, est, 500) == full - 500
    assert decoy.final_length(10000, est, 10**6) == 0


@pytest.mark.parametrize("mu, nu", [(0.5, 0.5), (0.1, 0.5), (0.5, 0.0), (1.5, 0.1)])
def test_bad_intensities_are_refused(mu, nu):
    with pytest.raises(ValueError):
        decoy.check_intensities(mu, nu)
    with pytest.raises(ValueError):
        DecoyParams(mu=mu, nu=nu)


# --- the simulated link ------------------------------------------------------

def test_detection_rates_follow_the_brightness():
    n = 150000
    rng = random.Random(1)
    pulses = [(rng.getrandbits(1), rng.getrandbits(1), i % 3) for i in range(n)]
    detector = Detector(efficiency=0.5, dark=1e-6)
    tags, _ = link(pulses, (MU, NU, 0.0), loss_db=3.0, detector=detector, seed=2)
    eta = transmittance(3.0) * 0.5
    seen = [0, 0, 0]
    for slot in {slot for slot, _ in tags}:
        seen[slot % 3] += 1
    for level, intensity in ((0, MU), (1, NU)):
        expected = decoy.expected_gain(intensity, eta, 1e-6) * n / 3
        assert abs(seen[level] - expected) < 5 * math.sqrt(expected)
    assert seen[2] <= 3  # vacuum: dark counts only


def test_dark_counts_are_the_only_clicks_without_light():
    n = 100000
    tags, _ = link([(0, 0, 0)] * n, (0.0,), detector=Detector(dark=1e-3), seed=3)
    expected = 4e-3 * n
    assert abs(len(tags) - expected) < 5 * math.sqrt(expected)
    assert {ch for _, ch in tags} == {0, 1, 2, 3}


def test_right_basis_reads_the_bit_and_wrong_basis_reads_noise():
    n = 60000
    rng = random.Random(4)
    pulses = [(rng.getrandbits(1), rng.getrandbits(1), 0) for _ in range(n)]
    detector = Detector(efficiency=1.0, dark=0.0, misalignment=0.02)
    tags, _ = link(pulses, (0.2,), detector=detector, seed=5)
    same = wrong = other = other_ones = 0
    for slot, ch in tags:
        basis, bit, _ = pulses[slot]
        if ch >> 1 == basis:
            same += 1
            wrong += (ch & 1) != bit
        else:
            other += 1
            other_ones += ch & 1
    assert abs(wrong / same - 0.02) < 0.008
    assert abs(other_ones / other - 0.5) < 0.03
    assert abs(same / (same + other) - 0.5) < 0.03  # the beam splitter


def test_a_detector_is_blind_for_its_dead_time():
    dead = 7
    detector = Detector(efficiency=1.0, dark=0.0, dead_slots=dead, misalignment=0.0)
    receiver_tags, _ = link([(0, 1, 0)] * 4000, (5.0,), detector=detector, seed=6)
    last = {}
    for slot, ch in receiver_tags:
        if ch in last:
            assert slot - last[ch] > dead
        last[ch] = slot
    busy = [slot for slot, ch in receiver_tags if ch == channel_of(0, 1)]
    assert len(busy) > 300  # and it does click again once it has recovered


def test_dead_time_carries_over_from_one_block_to_the_next():
    a, b = socket.socketpair()
    try:
        detector = Detector(efficiency=1.0, dark=0.0, dead_slots=1000, misalignment=0.0)
        receiver = SpadReceiver(b, (20.0,), detector=detector, seed=7)
        sender = WcpSender(a)
        sender.transmit([(0, 0, 0)] * 10)
        first = receiver.tags(10)
        sender.transmit([(0, 0, 0)] * 10)
        second = receiver.tags(10)
    finally:
        a.close()
        b.close()
    assert first and all(0 <= slot < 10 for slot, _ in first + second)
    assert not {ch for _, ch in first} & {ch for _, ch in second}


def test_link_refuses_a_wrong_pulse_count_and_an_unknown_level():
    with pytest.raises(ValueError):
        a, b = socket.socketpair()
        try:
            WcpSender(a).transmit([(0, 0, 0)] * 5)
            SpadReceiver(b, (0.5,)).tags(6)
        finally:
            a.close()
            b.close()
    with pytest.raises(ValueError):
        link([(0, 0, 2)], (0.5,))
    with pytest.raises(ValueError):
        Detector(efficiency=1.5)
    with pytest.raises(ValueError):
        transmittance(-1)


def test_tags_become_one_detection_per_slot():
    rng = random.Random(8)
    assert detections([(3, 2), (9, 1)], rng) == {3: (1, 0), 9: (0, 1)}
    # both detectors of one basis: the basis is kept, the bit is random
    bits = {detections([(0, 0), (0, 1)], rng)[0] for _ in range(50)}
    assert bits == {(0, 0), (0, 1)}
    # one detector in each basis: either may be picked, with the bit it read
    picks = {detections([(0, 1), (0, 2)], rng)[0] for _ in range(50)}
    assert picks == {(0, 1), (1, 0)}
    with pytest.raises(ValueError):
        detections([(0, 4)], rng)


# --- the eavesdropper --------------------------------------------------------

def test_matched_attack_blocks_single_photons_when_the_loss_allows():
    eve = PnsEve.matched(MU, transmittance(10.0), 0.5)
    assert eve.block_single == 1.0 and 0 < eve.pass_multi < 1
    gentle = PnsEve.matched(MU, transmittance(1.0), 0.5)
    assert gentle.pass_multi == 1.0 and 0 < gentle.block_single < 1


def test_attack_keeps_the_signal_rate_and_holds_a_photon_of_every_detection():
    n = 400000
    rng = random.Random(9)
    pulses = [(rng.getrandbits(1), rng.getrandbits(1), 0) for _ in range(n)]
    detector = Detector(efficiency=0.5, dark=0.0)
    eve = PnsEve.matched(MU, transmittance(10.0), 0.5)
    honest, _ = link(pulses, (MU,), loss_db=10.0, detector=detector, seed=10)
    tapped, receiver = link(pulses, (MU,), loss_db=10.0, detector=detector, eve=eve, seed=11)
    honest_slots = {slot for slot, _ in honest}
    tapped_slots = {slot for slot, _ in tapped}
    assert abs(len(tapped_slots) - len(honest_slots)) < 5 * math.sqrt(len(honest_slots))
    assert tapped_slots <= receiver.eve_holds  # she holds a photon of each
    errors = sum(1 for slot, ch in tapped if ch >> 1 == pulses[slot][0] and ch & 1 != pulses[slot][1])
    matched = sum(1 for slot, ch in tapped if ch >> 1 == pulses[slot][0])
    assert errors / matched < 0.03  # and she adds no errors


# --- whole runs --------------------------------------------------------------

FAST = DecoyParams(pulses=400000)


def test_honest_run_makes_identical_keys(tmp_path):
    result = run(str(tmp_path), params=FAST, loss_db=3.0, seed=12)
    r = result.reports[0]
    assert r.outcome == "ok" and r.keys > 0 and r.final_bits == 256 * r.keys
    assert r.qber < 0.04 and r.estimate.y1_lower > 0 and r.estimate.e1_upper < 0.11
    eta = transmittance(3.0) * 0.5
    assert 0.7 * eta < r.estimate.y1_lower <= 1.05 * eta
    assert r.final_bits < r.sifted_signal * r.estimate.single_fraction
    alice, bob = keystore.load(result.alice_store), keystore.load(result.bob_store)
    assert alice == bob and len(alice) == r.keys
    assert not result.eve_holds


def test_photon_number_splitting_is_caught_by_the_decoys_alone(tmp_path):
    params = DecoyParams(pulses=600000)
    eve = PnsEve.matched(params.mu, transmittance(10.0), 0.5)
    result = run(str(tmp_path), params=params, loss_db=10.0, eve=eve, seed=13)
    r = result.reports[0]
    eta = transmittance(10.0) * 0.5
    # Nothing in the signal pulses gives her away: rate and error look honest.
    expected = decoy.expected_gain(params.mu, eta, 1e-6)
    assert abs(r.estimate.gain_signal - expected) < 0.1 * expected
    assert r.qber < 0.04
    # The decoy pulses do.
    assert r.estimate.gain_decoy < 0.5 * decoy.expected_gain(params.nu, eta, 1e-6)
    assert r.outcome != "ok" and "single-photon" in r.outcome
    assert r.keys == 0 and r.final_bits == 0 and r.leaked == 0
    assert keystore.load(result.alice_store) == [] == keystore.load(result.bob_store)
    assert result.eve_holds


def test_too_much_loss_for_the_block_size_makes_no_key(tmp_path):
    result = run(str(tmp_path), params=DecoyParams(pulses=60000), loss_db=20.0, seed=14)
    assert result.reports[0].keys == 0 and result.reports[0].outcome != "ok"


def test_two_blocks_add_to_the_same_stores(tmp_path):
    result = run(str(tmp_path), blocks=2, params=FAST, loss_db=3.0, seed=15)
    total = sum(r.keys for r in result.reports)
    alice = keystore.load(result.alice_store)
    assert all(r.outcome == "ok" for r in result.reports)
    assert len(alice) == total and alice == keystore.load(result.bob_store)


# --- found in review ---------------------------------------------------------

def test_bounds_match_the_formulas_worked_by_hand():
    # Chosen so that every interval end and both vacuum terms matter.
    c = decoy.Counts(MU, NU, 700000, 200000, 100000, 17500, 1000, 40, 500, 10)
    est = decoy.estimate(c)
    q_mu_lo, q_mu_hi = decoy.rate_interval(17500, 700000)
    q_nu_lo, q_nu_hi = decoy.rate_interval(1000, 200000)
    y0_lo, y0_hi = decoy.rate_interval(40, 100000)
    _, e_hi = decoy.rate_interval(10, 500)
    y1 = MU / (MU * NU - NU**2) * (
        q_nu_lo * math.exp(NU) - q_mu_hi * math.exp(MU) * NU**2 / MU**2
        - (MU**2 - NU**2) / MU**2 * y0_hi)
    e1 = (e_hi * q_nu_hi * math.exp(NU) - 0.5 * y0_lo) / (y1 * NU)
    single = y1 * MU * math.exp(-MU) / q_mu_hi
    assert est.y1_lower == pytest.approx(y1, rel=1e-12)
    assert est.e1_upper == pytest.approx(e1, rel=1e-12)
    assert est.single_fraction == pytest.approx(single, rel=1e-12)
    assert est.secret_fraction == pytest.approx(single * (1 - decoy.h2(e1)), rel=1e-12)
    # each end is the one that hurts: the other choice would look better
    assert q_mu_lo < q_mu_hi and q_nu_lo < q_nu_hi and 0 < y0_lo < y0_hi


def test_more_margin_gives_a_smaller_key():
    c = ideal_counts(0.05, n=3 * 10**6)
    loose, usual = decoy.estimate(c, sigmas=0), decoy.estimate(c)
    wide = decoy.estimate(c, sigmas=8)
    assert loose.y1_lower > usual.y1_lower > wide.y1_lower
    assert loose.e1_upper < usual.e1_upper
    assert loose.secret_fraction > usual.secret_fraction
    low, high = decoy.rate_interval(100, 10000)
    assert high - low == pytest.approx(2 * 5 * math.sqrt(0.01 * 0.99 / 10000), rel=0.1)


def test_final_length_is_the_documented_rule(tmp_path):
    r = run(str(tmp_path), params=FAST, loss_db=3.0, seed=16).reports[0]
    n = r.sifted_signal - r.sample  # compared bits are not in the key
    expected = math.floor(n * r.estimate.secret_fraction) - r.leaked - 64 - 40
    assert r.sample == int(r.sifted_signal * FAST.sample_fraction) > 0
    assert r.leaked > 0 and r.final_bits == expected - expected % 256


def test_a_noisy_link_is_abandoned_before_error_correction(tmp_path):
    detector = Detector(misalignment=0.15)
    r = run(str(tmp_path), params=FAST, loss_db=3.0, detector=detector, seed=17).reports[0]
    assert r.qber > 0.11 and r.outcome == "error rate above 11%"
    assert r.keys == 0 and r.leaked == 0


def test_gentle_attack_also_keeps_the_signal_rate():
    n = 300000
    pulses = [(0, 0, 0)] * n
    detector = Detector(efficiency=0.5, dark=0.0)
    eve = PnsEve.matched(MU, transmittance(1.0), 0.5)
    tapped, _ = link(pulses, (MU,), loss_db=1.0, detector=detector, eve=eve, seed=18)
    expected = decoy.expected_gain(MU, transmittance(1.0) * 0.5, 0.0) * n
    assert abs(len({slot for slot, _ in tapped}) - expected) < 5 * math.sqrt(expected)


def test_wrong_basis_reading_does_not_follow_the_bit_sent():
    n = 40000
    detector = Detector(efficiency=1.0, dark=0.0, misalignment=0.0)
    ones, _ = link([(0, 1, 0)] * n, (0.2,), detector=detector, seed=19)
    wrong_basis = [ch & 1 for _, ch in ones if ch >> 1 == 1]
    assert abs(sum(wrong_basis) / len(wrong_basis) - 0.5) < 0.03
    assert all(ch & 1 == 1 for _, ch in ones if ch >> 1 == 0)


def test_clicks_during_a_dead_time_are_dropped():
    rng = random.Random(20)
    # detector 0 clicks at slot 10; its partner (1) clicks while it is dead
    tags = [(10, 0), (12, 1), (13, 2), (15, 1), (40, 1)]
    assert detections(tags, rng) == {10: (0, 0), 12: (0, 1), 13: (1, 0), 15: (0, 1), 40: (0, 1)}
    kept = detections(tags, rng, dead_slots=5)
    assert kept == {10: (0, 0), 13: (1, 0), 40: (0, 1)}
    with pytest.raises(ValueError):
        detections(tags, rng, dead_slots=-1)


def test_with_dead_time_a_key_bit_is_never_forced_by_an_earlier_click():
    n, dead = 60000, 20
    rng = random.Random(21)
    pulses = [(rng.getrandbits(1), rng.getrandbits(1), 0) for _ in range(n)]
    detector = Detector(efficiency=0.5, dark=0.0, dead_slots=dead)
    tags, _ = link(pulses, (MU,), loss_db=0.0, detector=detector, seed=22)
    forced = 0
    last = {}
    for slot, ch in tags:
        partner = ch ^ 1
        if partner in last and slot - last[partner] <= dead:
            forced += 1
        last[ch] = slot
    assert forced > 1000  # the raw tags are full of them
    kept = detections(tags, rng, dead_slots=dead)
    assert 1000 < len(kept) < len({slot for slot, _ in tags})
    last = {}
    by_slot = {}
    for slot, ch in tags:
        by_slot.setdefault(slot, []).append(ch)
    for slot in sorted(by_slot):
        if slot in kept:
            basis = kept[slot][0]
            for ch in (2 * basis, 2 * basis + 1):
                assert ch not in last or slot - last[ch] > dead
        for ch in by_slot[slot]:
            last[ch] = slot


def test_dead_time_run_still_makes_matching_keys(tmp_path):
    params = DecoyParams(pulses=400000, dead_slots=10)
    detector = Detector(dead_slots=10)
    result = run(str(tmp_path), params=params, loss_db=3.0, detector=detector, seed=23)
    r = result.reports[0]
    assert r.outcome == "ok" and r.keys > 0
    assert keystore.load(result.alice_store) == keystore.load(result.bob_store)
    with pytest.raises(ValueError):
        run(str(tmp_path / "x"), params=FAST, detector=detector)
