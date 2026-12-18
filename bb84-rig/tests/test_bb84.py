"""Tests for the BB84 rig software. Run from the bb84-rig folder: pytest"""

import json
import math
import random
import socket
import threading
import urllib.error
import urllib.request

import pytest

from bb84 import keystore
from bb84 import postprocess as pp
from bb84.channel import NONCE_LEN, AuthError, Channel
from bb84.kme_store import make_server
from bb84.optics import SimReceiver, SimSender
from bb84.run_sim import run
from bb84.session import Params

KEY = b"k" * 32


# --- post-processing -------------------------------------------------------

def test_sift_keeps_detected_positions_with_equal_bases():
    assert pp.sift([0, 1, 1, 0], [0, 0, 1, 0], [True, True, True, False]) == [0, 2]


def test_permutation_is_a_permutation_and_pass_zero_is_identity():
    assert pp.permutation("s", 0, 50) == list(range(50))
    shuffled = pp.permutation("s", 1, 50)
    assert sorted(shuffled) == list(range(50)) and shuffled != list(range(50))
    assert shuffled == pp.permutation("s", 1, 50)
    assert shuffled != pp.permutation("t", 1, 50)


@pytest.mark.parametrize("rate", [0.0, 0.01, 0.05, 0.10])
def test_cascade_removes_every_error(rate):
    rng = random.Random(7)
    n = 4000
    alice = [rng.getrandbits(1) for _ in range(n)]
    bob = [b ^ (rng.random() < rate) for b in alice]
    oracle = pp.ParityOracle(alice, "seed", 4)
    fixed = pp.cascade(bob, oracle.answer, max(rate, 0.001), "seed", 4)
    assert fixed == alice
    assert oracle.leaked > 0
    # Cascade cannot beat the Shannon limit, and should not be far above it.
    if rate:
        assert n * pp.h2(rate) < oracle.leaked < 2.0 * n * pp.h2(rate) + 200


def test_parity_oracle_rejects_out_of_range_queries():
    oracle = pp.ParityOracle([0, 1, 1, 0], "seed", 2)
    for bad in ([2, 0, 1], [0, 0, 5], [0, 2, 2], [0, -1, 2], [0, 1]):
        with pytest.raises(ValueError):
            oracle.answer([bad])


def test_toeplitz_is_linear_and_fixed_by_its_seed():
    rng = random.Random(3)
    n, out = 300, 120
    seed = rng.getrandbits(pp.toeplitz_seed_bits(n, out))
    a = [rng.getrandbits(1) for _ in range(n)]
    b = [rng.getrandbits(1) for _ in range(n)]
    xor = [x ^ y for x, y in zip(a, b)]
    ha, hb, hx = (pp.toeplitz(v, seed, out) for v in (a, b, xor))
    assert hx == [x ^ y for x, y in zip(ha, hb)]
    assert len(ha) == out and ha == pp.toeplitz(a, seed, out)
    assert ha != pp.toeplitz(a, seed ^ 1, out)


def test_final_length_falls_with_errors_and_leaks():
    clean = pp.final_length(15000, 0.01, 5000, 1400)
    assert 0 < clean < 15000
    assert pp.final_length(15000, 0.05, 5000, 1400) < clean
    assert pp.final_length(15000, 0.01, 5000, 3000) < clean
    assert pp.final_length(15000, 0.25, 5000, 0) < 0.2 * 15000
    assert pp.final_length(0, 0.01, 0, 0) == 0


def test_final_length_is_the_tomamichel_formula():
    # n = 15000 key bits, k = 5000 compared, eps_sec = 1e-6, by hand:
    # mu = sqrt(20000/75e6 * 5001/5000 * ln(4e6)) = 0.063679...
    n, k, qber, leaked = 15000, 5000, 0.01, 1400
    mu = math.sqrt((n + k) / (n * k) * (k + 1) / k * math.log(4e6))
    assert abs(mu - 0.06368) < 1e-5
    expected = math.floor(n * (1 - pp.h2(qber + mu))) - leaked - 64 - 41
    assert pp.final_length(n, qber, k, leaked) == expected


def test_a_larger_sample_earns_a_smaller_allowance():
    few = pp.final_length(15000, 0.01, 500, 0)
    many = pp.final_length(15000, 0.01, 5000, 0)
    assert 0 < few < many


# --- classical channel -----------------------------------------------------

def _pair():
    a, b = socket.socketpair()
    return a, b, Channel(a, KEY, "alice"), Channel(b, KEY, "bob")


def test_channel_round_trip():
    a, b, alice, bob = _pair()
    alice.send("hello", n=3)
    assert bob.recv("hello") == {"n": 3}
    a.close(); b.close()


def _tapped():
    """Alice and Bob with the test in the middle: what Alice sends arrives at
    `tap_a`, and what is written to `tap_b` arrives at Bob, and the same the
    other way. The opening nonces are passed on, as an honest wire would."""
    a, tap_a = socket.socketpair()
    tap_b, b = socket.socketpair()
    alice, bob = Channel(a, KEY, "alice"), Channel(b, KEY, "bob")
    tap_b.sendall(tap_a.recv(NONCE_LEN))
    tap_a.sendall(tap_b.recv(NONCE_LEN))
    return alice, bob, tap_a, tap_b, (a, b, tap_a, tap_b)


def _close(socks):
    for s in socks:
        s.close()


def test_channel_rejects_a_changed_frame():
    alice, bob, tap_a, tap_b, socks = _tapped()
    alice.send("hello", n=3)
    frame = bytearray(tap_a.recv(4096))
    frame[6] ^= 1  # one bit of the body
    tap_b.sendall(bytes(frame))
    with pytest.raises(AuthError):
        bob.recv("hello")
    _close(socks)


def test_channel_rejects_a_replayed_frame():
    alice, bob, tap_a, tap_b, socks = _tapped()
    alice.send("hello", n=3)
    frame = tap_a.recv(4096)
    tap_b.sendall(frame + frame)
    assert bob.recv("hello") == {"n": 3}
    with pytest.raises(AuthError):
        bob.recv("hello")
    _close(socks)


def test_channel_rejects_a_frame_reflected_to_its_sender():
    alice, bob, tap_a, tap_b, socks = _tapped()
    alice.send("hello", n=3)
    tap_a.sendall(tap_a.recv(4096))
    with pytest.raises(AuthError):
        alice.recv("hello")
    _close(socks)


def test_channel_rejects_a_recording_of_an_earlier_connection():
    # Everything Alice sent on one connection, nonce included, played to a
    # new Bob who holds the same key.
    a, tap = socket.socketpair()
    old_bob_side, old_b = socket.socketpair()
    alice, old_bob = Channel(a, KEY, "alice"), Channel(old_b, KEY, "bob")
    alice_nonce = tap.recv(NONCE_LEN)
    old_bob_side.sendall(alice_nonce)
    tap.sendall(old_bob_side.recv(NONCE_LEN))
    alice.send("hello", n=3)
    frame = tap.recv(4096)
    old_bob_side.sendall(frame)
    assert old_bob.recv("hello") == {"n": 3}  # it was a good frame then

    replay, b = socket.socketpair()
    bob = Channel(b, KEY, "bob")
    replay.sendall(alice_nonce + frame)
    with pytest.raises(AuthError):
        bob.recv("hello")
    _close((a, tap, old_bob_side, old_b, replay, b))


def test_channel_rejects_the_wrong_key():
    a, b = socket.socketpair()
    alice, bob = Channel(a, KEY, "alice"), Channel(b, b"x" * 32, "bob")
    alice.send("hello")
    with pytest.raises(AuthError):
        bob.recv("hello")
    a.close(); b.close()


# --- simulated link --------------------------------------------------------

def _measure(pulses, bases, **kw):
    a, b = socket.socketpair()
    SimSender(a).transmit(pulses)
    out = SimReceiver(b, seed=5, **kw).measure(bases)
    a.close(); b.close()
    return out


def test_clean_link_same_basis_gives_the_bit_sent():
    rng = random.Random(1)
    pulses = [(rng.getrandbits(1), rng.getrandbits(1)) for _ in range(2000)]
    assert _measure(pulses, [p[0] for p in pulses]) == [p[1] for p in pulses]


def test_wrong_basis_gives_a_coin_flip():
    pulses = [(0, 1)] * 4000
    ones = sum(_measure(pulses, [1] * 4000))
    assert 1800 < ones < 2200


def test_full_interception_gives_a_quarter_errors_in_matching_bases():
    rng = random.Random(2)
    pulses = [(rng.getrandbits(1), rng.getrandbits(1)) for _ in range(8000)]
    out = _measure(pulses, [p[0] for p in pulses], eve=1.0)
    errors = sum(1 for p, r in zip(pulses, out) if r != p[1])
    assert 0.22 < errors / 8000 < 0.28


def test_loss_gives_missing_detections():
    out = _measure([(0, 1)] * 2000, [0] * 2000, loss=0.5)
    assert 800 < out.count(None) < 1200


# --- whole runs ------------------------------------------------------------

SMALL = Params(pulses=12000)


def test_run_makes_identical_keys_on_both_sides(tmp_path):
    reports = run(str(tmp_path), 2, SMALL, noise=0.01, loss=0.1, eve=0.0, seed=11)
    alice = keystore.load(str(tmp_path / "alice_keys.json"))
    bob = keystore.load(str(tmp_path / "bob_keys.json"))
    assert alice == bob and len(alice) == sum(r.keys for r in reports) > 0
    assert all(r.outcome == "ok" and r.qber < 0.03 for r in reports)
    assert len({k["key_ID"] for k in alice}) == len(alice)
    assert len({k["key"] for k in alice}) == len(alice)


def test_run_with_an_eavesdropper_makes_no_keys(tmp_path):
    reports = run(str(tmp_path), 1, SMALL, noise=0.01, loss=0.0, eve=1.0, seed=11)
    assert reports[0].keys == 0 and reports[0].qber > 0.2
    assert "error rate" in reports[0].outcome
    assert keystore.load(str(tmp_path / "alice_keys.json")) == []
    assert keystore.load(str(tmp_path / "bob_keys.json")) == []


def test_partial_eavesdropping_raises_the_error_rate_and_costs_keys(tmp_path):
    clean = run(str(tmp_path / "a"), 1, SMALL, 0.01, 0.0, 0.0, seed=4)[0]
    tapped = run(str(tmp_path / "b"), 1, SMALL, 0.01, 0.0, 0.2, seed=4)[0]
    assert tapped.qber > clean.qber + 0.02
    assert tapped.keys < clean.keys


# --- key store and key manager ----------------------------------------------

def _call(port, path, body=None):
    url = "http://127.0.0.1:%d/api/v1/keys/%s" % (port, path)
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data)
    if data:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=5) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


@pytest.fixture
def two_kmes(tmp_path):
    stores = [str(tmp_path / "a.json"), str(tmp_path / "b.json")]
    servers = [make_server("saeA", stores[0], 0), make_server("saeB", stores[1], 0)]
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    yield stores, [s.server_address[1] for s in servers]
    for s in servers:
        s.shutdown()
        s.server_close()


def _fill(stores, count, start=0):
    keys = [("00000000-0000-4000-8000-%012d" % (start + i), bytes([start + i]) * 32)
            for i in range(count)]
    for store in stores:
        keystore.append(store, keys)


def test_key_store_append_keeps_order_and_rejects_short_keys(tmp_path):
    path = str(tmp_path / "k.json")
    assert keystore.load(path) == []
    _fill([path], 2)
    _fill([path], 1, start=2)
    assert [k["key_ID"][-1] for k in keystore.load(path)] == ["0", "1", "2"]
    with pytest.raises(ValueError):
        keystore.append(path, [("00000000-0000-4000-8000-000000000009", b"short")])


def test_kme_hands_a_key_to_the_master_and_the_same_key_to_the_slave(two_kmes):
    stores, (port_a, port_b) = two_kmes
    _fill(stores, 4)
    status, got = _call(port_a, "saeB/enc_keys?number=1&size=256")
    assert status == 200
    key = got["keys"][0]
    status, same = _call(port_b, "saeA/dec_keys", {"key_IDs": [{"key_ID": key["key_ID"]}]})
    assert status == 200 and same["keys"][0] == key
    # Used once on each side: neither hands it out again.
    assert _call(port_b, "saeA/dec_keys", {"key_IDs": [{"key_ID": key["key_ID"]}]})[0] == 400
    assert _call(port_a, "saeB/enc_keys")[1]["keys"][0]["key_ID"] != key["key_ID"]


def test_kme_directions_never_share_a_key(two_kmes):
    stores, (port_a, port_b) = two_kmes
    _fill(stores, 4)
    from_a = {_call(port_a, "saeB/enc_keys")[1]["keys"][0]["key_ID"] for _ in range(2)}
    from_b = {_call(port_b, "saeA/enc_keys")[1]["keys"][0]["key_ID"] for _ in range(2)}
    assert len(from_a) == len(from_b) == 2 and not from_a & from_b
    assert _call(port_a, "saeB/enc_keys")[0] == 503
    # A key of B's own direction is not one A could have been given.
    assert _call(port_b, "saeA/dec_keys", {"key_IDs": [{"key_ID": from_b.pop()}]})[0] == 400


def test_kme_serves_keys_added_after_it_started(two_kmes):
    stores, (port_a, _) = two_kmes
    assert _call(port_a, "saeB/enc_keys")[0] == 503
    _fill(stores, 2)
    assert _call(port_a, "saeB/status")[1]["stored_key_count"] == 1
    first = _call(port_a, "saeB/enc_keys")
    assert first[0] == 200
    assert _call(port_a, "saeB/enc_keys")[0] == 503
    _fill(stores, 2, start=2)
    second = _call(port_a, "saeB/enc_keys")
    assert second[0] == 200
    assert second[1]["keys"][0]["key_ID"] != first[1]["keys"][0]["key_ID"]


def test_kme_refuses_bad_requests(two_kmes):
    stores, (port_a, _) = two_kmes
    _fill(stores, 2)
    assert _call(port_a, "saeA/enc_keys")[0] == 400          # its own SAE
    assert _call(port_a, "saeB/enc_keys?number=2")[0] == 400
    assert _call(port_a, "saeB/enc_keys?size=128")[0] == 400
    assert _call(port_a, "saeB/dec_keys", {"key_IDs": [{"key_ID": "nope"}]})[0] == 400
    assert _call(port_a, "saeB/nothing")[0] == 400
