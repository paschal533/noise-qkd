"""Tests for the trusted-relay network. Run from the bb84-rig folder: pytest"""

import base64
import json
import threading
import urllib.request

import pytest

from bb84 import keystore
from bb84.decoy_session import DecoyParams
from bb84.kme_store import make_server
from bb84.relay import LinkKeys, RelayError, RelayNode, relay
from bb84.run_network import run_network


def link_stores(tmp_path, name, count, start=0):
    """Two copies of one link's keys, as BB84 leaves them at its two ends."""
    keys = [("00000000-0000-4000-8000-%04d%08d" % (start, i), bytes([start + i + 1]) * 32)
            for i in range(count)]
    paths = [str(tmp_path / ("%s_%d.json" % (name, side))) for side in (0, 1)]
    for path in paths:
        keystore.append(path, keys)
    return paths


@pytest.fixture
def network(tmp_path):
    ab = link_stores(tmp_path, "ab", 16, start=0)
    bc = link_stores(tmp_path, "bc", 16, start=100)
    out = str(tmp_path)
    return {
        "A": RelayNode("A", {"B": ab[0]}, out),
        "B": RelayNode("B", {"A": ab[1], "C": bc[0]}, out),
        "C": RelayNode("C", {"B": bc[1]}, out),
    }


def end_keys(node, peer):
    return keystore.load(node.end_store(peer))


def test_end_nodes_get_the_same_keys_and_the_middle_node_keeps_none(network):
    ids = relay(network, ["A", "B", "C"], 3)
    a, c = end_keys(network["A"], "C"), end_keys(network["C"], "A")
    assert a == c and [k["key_ID"] for k in a] == ids and len(set(ids)) == 3
    assert len({k["key"] for k in a}) == 3
    assert network["B"].relayed == 3
    assert end_keys(network["B"], "A") == [] == end_keys(network["B"], "C")


def test_the_relayed_key_is_none_of_the_link_keys(network):
    relay(network, ["A", "B", "C"], 1)
    link = {k["key"] for node in "AC" for k in keystore.load(network[node].links["B"].path)}
    assert end_keys(network["A"], "C")[0]["key"] not in link


def test_each_hop_spends_two_link_keys_and_both_ends_agree_which(network):
    relay(network, ["A", "B", "C"], 3)
    assert network["A"].links["B"].used == network["B"].links["A"].used
    assert network["B"].links["C"].used == network["C"].links["B"].used
    assert len(network["A"].links["B"].used) == 6
    assert network["A"].links["B"].available() == 2  # of the 8 it sends with
    assert network["B"].links["A"].available() == 8  # B's half is untouched
    assert not network["A"].links["B"].used & network["C"].links["B"].used


def test_a_neighbour_needs_no_relay(network):
    ids = relay(network, ["A", "B"], 1)
    assert end_keys(network["A"], "B") == end_keys(network["B"], "A")
    assert len(ids) == 1 and network["B"].relayed == 0


def test_the_wire_never_carries_the_key(network):
    packet = network["A"].originate(["A", "B", "C"])
    key = base64.b64encode(network["A"].pending[packet["key_ID"]][1]).decode()
    assert key not in json.dumps(packet)
    _, onward = network["B"].receive(packet)
    assert key not in json.dumps(onward) and onward["cipher"] != packet["cipher"]


def test_a_packet_cannot_be_played_twice(network):
    packet = network["A"].originate(["A", "B", "C"])
    network["B"].receive(dict(packet))
    with pytest.raises(RelayError, match="already used"):
        network["B"].receive(dict(packet))


@pytest.mark.parametrize("field", ["cipher", "key_ID", "path", "pad_ID"])
def test_a_changed_packet_is_refused_and_costs_no_link_key(network, field):
    packet = network["A"].originate(["A", "B", "C"])
    if field == "cipher":
        raw = bytearray(base64.b64decode(packet["cipher"]))
        raw[0] ^= 1
        packet["cipher"] = base64.b64encode(bytes(raw)).decode()
    elif field == "key_ID":
        packet["key_ID"] = "00000000-0000-4000-8000-000000000000"
    elif field == "path":
        packet["path"] = ["A", "B", "D"]
    else:
        spare = keystore.load(network["B"].links["A"].path)[6]["key_ID"]
        packet["pad_ID"] = spare
    with pytest.raises(RelayError, match="authentication failed"):
        network["B"].receive(packet)
    assert network["B"].links["A"].used == set()
    assert network["B"].relayed == 0 and end_keys(network["C"], "A") == []


def test_packets_for_someone_else_and_malformed_ones_are_refused(network):
    packet = network["A"].originate(["A", "B", "C"])
    with pytest.raises(RelayError, match="malformed"):
        network["C"].receive(dict(packet))  # C is not the next hop
    for broken in ({}, dict(packet, hop=5), dict(packet, cipher="AAAA"),
                   dict(packet, tag="\u00e9" * 64), dict(packet, tag=5),
                   dict(packet, path=["A", "B", "../x"]),
                   dict(packet, mac_ID=packet["pad_ID"]), dict(packet, path=["A", "B", "A"])):
        with pytest.raises(RelayError, match="malformed"):
            network["B"].receive(broken)
    assert network["B"].links["A"].used == set()


def test_bad_paths_are_refused(network):
    for path in (["B", "C"], ["A"], ["A", "B", "A"]):
        with pytest.raises(RelayError):
            network["A"].originate(path)
    with pytest.raises(RelayError, match="no link"):
        network["A"].originate(["A", "C"])


def test_a_link_out_of_keys_stops_the_relay(network):
    relay(network, ["A", "B", "C"], 4)  # 8 keys to send with per link, 2 per relayed key
    with pytest.raises(RelayError, match="unused keys"):
        relay(network, ["A", "B", "C"], 1)
    assert len(end_keys(network["A"], "C")) == 4 == len(end_keys(network["C"], "A"))


def test_used_link_keys_are_remembered_across_restarts(tmp_path):
    path, far_path = link_stores(tmp_path, "l", 4)
    first = LinkKeys(path, True)
    taken = [key_id for key_id, _ in first.take(1)]
    again = LinkKeys(path, True)
    assert again.available() == 1
    other_end = LinkKeys(far_path, False)
    assert len(other_end.look_up(taken)) == 1
    other_end.spend(taken)
    with pytest.raises(RelayError, match="already used"):
        LinkKeys(far_path, False).look_up(taken)
    with pytest.raises(RelayError, match="unknown"):
        other_end.look_up(["00000000-0000-4000-8000-999999999999"])
    with pytest.raises(RelayError, match="unknown"):
        again.look_up(taken)  # a node is never sent its own sending keys
    with pytest.raises(RelayError, match="unused keys"):
        again.take(2)


def _call(port, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        "http://127.0.0.1:%d/api/v1/keys/%s" % (port, path), data=data,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=5) as r:
        return json.loads(r.read())


def test_whole_network_from_photons_to_keys_served_by_the_key_managers(tmp_path):
    params = DecoyParams(pulses=800000)
    result = run_network(str(tmp_path), 2, params, loss_db=(3.0, 4.0), seed=21)
    assert all(link.reports[0].outcome == "ok" for link in result.links.values())
    assert len(result.key_ids) == 2 and result.relayed == 2
    a, c = keystore.load(result.stores["A"]), keystore.load(result.stores["C"])
    assert a == c and len(a) == 2

    servers = [make_server("saeA", result.stores["A"], 0),
               make_server("saeC", result.stores["C"], 0)]
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        port_a, port_c = (s.server_address[1] for s in servers)
        given = _call(port_a, "saeC/enc_keys", {"number": 1, "size": 256})["keys"][0]
        got = _call(port_c, "saeA/dec_keys", {"key_IDs": [{"key_ID": given["key_ID"]}]})
        assert got["keys"][0] == given and given["key_ID"] in result.key_ids
        # and the other way round, with the other key
        given2 = _call(port_c, "saeA/enc_keys", {"number": 1, "size": 256})["keys"][0]
        got2 = _call(port_a, "saeC/dec_keys", {"key_IDs": [{"key_ID": given2["key_ID"]}]})
        assert got2["keys"][0] == given2 and given2["key_ID"] != given["key_ID"]
    finally:
        for s in servers:
            s.shutdown()
            s.server_close()


def test_an_eavesdropper_on_one_link_stops_the_network(tmp_path):
    params = DecoyParams(pulses=600000)
    result = run_network(str(tmp_path), 1, params, loss_db=(10.0, 10.0), pns_on="B-C", seed=22)
    assert result.links["B-C"].reports[0].keys == 0
    assert "single-photon" in result.links["B-C"].reports[0].outcome
    assert result.key_ids == [] and result.relayed == 0
    assert keystore.load(result.stores["A"]) == [] == keystore.load(result.stores["C"])


# --- found in review ---------------------------------------------------------

def test_the_two_ends_of_a_link_never_send_with_the_same_key(network):
    lost = network["A"].originate(["A", "B", "C"])  # never reaches B
    other_way = network["B"].originate(["B", "C"])
    back = RelayNode("B", {"A": network["B"].links["A"].path}, network["B"].store_dir)
    used_by_b = [key_id for key_id, _ in back.links["A"].take(2)]
    assert not {lost["pad_ID"], lost["mac_ID"]} & set(used_by_b)
    assert other_way["pad_ID"] not in (lost["pad_ID"], lost["mac_ID"])


def test_a_key_is_stored_at_the_first_node_only_once_the_last_has_it(network):
    packet = network["A"].originate(["A", "B", "C"])
    assert end_keys(network["A"], "C") == []
    _, onward = network["B"].receive(packet)
    _, key_id = network["C"].receive(onward)
    assert end_keys(network["A"], "C") == []
    network["A"].confirm(key_id)
    assert end_keys(network["A"], "C") == end_keys(network["C"], "A") != []
    with pytest.raises(RelayError, match="no such key"):
        network["A"].confirm(key_id)


def test_a_path_the_middle_node_cannot_continue_leaves_no_key_behind(network):
    with pytest.raises(RelayError, match="no link"):
        relay(network, ["A", "B", "D"], 1)
    assert end_keys(network["A"], "D") == []
    assert network["B"].links["A"].used == set() and network["B"].relayed == 0


def test_stores_stay_in_step_when_the_far_link_runs_out_first(tmp_path):
    ab = link_stores(tmp_path, "ab", 16, start=0)
    bc = link_stores(tmp_path, "bc", 4, start=100)  # enough for one key
    out = str(tmp_path)
    nodes = {
        "A": RelayNode("A", {"B": ab[0]}, out),
        "B": RelayNode("B", {"A": ab[1], "C": bc[0]}, out),
        "C": RelayNode("C", {"B": bc[1]}, out),
    }
    with pytest.raises(RelayError, match="unused keys"):
        relay(nodes, ["A", "B", "C"], 3)
    a, c = end_keys(nodes["A"], "C"), end_keys(nodes["C"], "A")
    assert a == c and len(a) == 1


def test_keys_for_a_pair_are_made_from_one_side_only(network):
    with pytest.raises(RelayError, match="sorts first"):
        network["C"].originate(["C", "B", "A"])


@pytest.mark.parametrize("field", ["mac_ID", "hop", "tag"])
def test_more_changed_fields_are_refused(network, field):
    packet = network["A"].originate(["A", "B", "C"])
    if field == "mac_ID":
        packet["mac_ID"] = keystore.load(network["B"].links["A"].path)[6]["key_ID"]
    elif field == "hop":
        packet = dict(packet, path=["X", "A", "B", "C"], hop=1)
    else:
        packet["tag"] = "0" * 64
    with pytest.raises(RelayError, match="authentication failed"):
        network["B"].receive(packet)
    assert network["B"].links["A"].used == set()


def test_node_names_are_plain(tmp_path):
    with pytest.raises(ValueError):
        RelayNode("../a", {}, str(tmp_path))


def test_a_packet_the_middle_node_cannot_pass_on_costs_it_no_link_key(tmp_path):
    ab = link_stores(tmp_path, "ab", 16, start=0)
    bc = link_stores(tmp_path, "bc", 4, start=100)  # B can send one key on
    out = str(tmp_path)
    nodes = {
        "A": RelayNode("A", {"B": ab[0]}, out),
        "B": RelayNode("B", {"A": ab[1], "C": bc[0]}, out),
        "C": RelayNode("C", {"B": bc[1]}, out),
    }
    relay(nodes, ["A", "B", "C"], 1)
    spent, relayed = set(nodes["B"].links["A"].used), nodes["B"].relayed
    assert len(spent) == 2 and relayed == 1

    with pytest.raises(RelayError, match="B has 0 unused keys to C, 2 needed"):
        relay(nodes, ["A", "B", "C"], 1)
    assert nodes["B"].links["A"].used == spent and nodes["B"].relayed == relayed
