"""A trusted-relay network: keys for two nodes that share no optical link.

Each pair of neighbours makes keys over its own link (BB84). To give two
distant nodes a key, the first one picks it at random and sends it hop by
hop: on every hop it is encrypted with a link key as a one-time pad, and the
node in between decrypts it and encrypts it again for the next hop.

Every node on the path sees the key in the clear. That is what "trusted
relay" means: the end nodes have to trust the nodes between them. The key is
hidden only from whoever listens on the links.

Each hop spends two link keys per key carried: one as the pad, one to
authenticate the packet with HMAC-SHA256. The HMAC is a computational
authenticator, like the one on the BB84 discussion; a real system would use
an information-theoretic one. A link key is never used twice: used key IDs
are recorded next to the link's key store, and the two ends of a link draw
from separate halves of it (the node whose name sorts first sends with the
keys at even positions, the other with those at odd positions), so they can
never pick the same key at the same time.

The first node keeps a new key aside until it hears that the last node has
it, and only then puts it in its store. The stores of the two end nodes
therefore hold the same keys in the same order, which the key manager relies
on. For one pair of nodes, keys are always made by the node whose name sorts
first.

A packet is a JSON object, so it can go over any transport. Here the nodes
are in one process and packets are handed over directly.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import uuid
from typing import Any, Dict, List, Sequence, Tuple

from . import keystore

Packet = Dict[str, Any]
NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
TAG = re.compile(r"[0-9a-f]{64}")


class RelayError(Exception):
    """A packet was refused, or a link has run out of keys."""


def _xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


def _mac(key: bytes, packet: Packet) -> str:
    fields = {k: v for k, v in packet.items() if k != "tag"}
    body = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(key, body, hashlib.sha256).hexdigest()


class LinkKeys:
    """One node's copy of the keys it shares with one neighbour.

    `sends_even` says which half of the store this node sends with: the keys
    at even positions if true, at odd positions if not. The neighbour has
    the other half.
    """

    def __init__(self, path: str, sends_even: bool) -> None:
        self.path = path
        self.parity = 0 if sends_even else 1
        self.used_path = path + ".used"
        self.used = set()
        if os.path.exists(self.used_path):
            with open(self.used_path, encoding="utf-8") as f:
                self.used = set(json.load(f))

    def _entries(self) -> List[Dict[str, str]]:
        return keystore.load(self.path)

    def _fresh(self, parity: int) -> List[Dict[str, str]]:
        return [e for i, e in enumerate(self._entries())
                if i % 2 == parity and e["key_ID"] not in self.used]

    def available(self) -> int:
        """Unused keys this node may still send with."""
        return len(self._fresh(self.parity))

    def spend(self, key_ids: Sequence[str]) -> None:
        self.used.update(key_ids)
        temporary = self.used_path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(sorted(self.used), f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, self.used_path)

    def take(self, count: int) -> List[Tuple[str, bytes]]:
        """This node's next `count` unused keys, marked used before they are
        returned."""
        fresh = self._fresh(self.parity)[:count]
        if len(fresh) < count:
            raise RelayError("the link has %d unused keys, %d needed" % (len(fresh), count))
        self.spend([e["key_ID"] for e in fresh])
        return [(e["key_ID"], base64.b64decode(e["key"])) for e in fresh]

    def look_up(self, key_ids: Sequence[str]) -> List[bytes]:
        """The keys with these IDs, which the neighbour chose to send with.
        Nothing is marked used: call `spend` once the packet is accepted."""
        if len(set(key_ids)) != len(key_ids):
            raise RelayError("a link key named twice")
        theirs = {e["key_ID"]: e["key"] for i, e in enumerate(self._entries())
                  if i % 2 != self.parity}
        for key_id in key_ids:
            if key_id not in theirs:
                raise RelayError("unknown link key")
            if key_id in self.used:
                raise RelayError("link key already used")
        return [base64.b64decode(theirs[k]) for k in key_ids]


class RelayNode:
    """A node of the network.

    links:     the key store this node shares with each neighbour, by name
    store_dir: where the stores of end-to-end keys go, one per far node, in
               the format the key manager serves
    """

    def __init__(self, name: str, links: Dict[str, str], store_dir: str) -> None:
        self.name = name
        if not NAME.fullmatch(name) or not all(NAME.fullmatch(p) for p in links):
            raise ValueError("node names are letters, digits, - and _")
        self.links = {peer: LinkKeys(path, name < peer) for peer, path in links.items()}
        self.pending: Dict[str, Tuple[str, bytes]] = {}  # key_ID -> (far node, key)
        self.store_dir = store_dir
        self.relayed = 0  # keys this node passed on for others

    def end_store(self, peer: str) -> str:
        """The store of keys this node shares end to end with `peer`."""
        return os.path.join(self.store_dir, "%s_end_%s.json" % (self.name, peer))

    def _wrap(self, key_id: str, key: bytes, path: List[str], hop: int) -> Packet:
        link = self.links.get(path[hop + 1])
        if link is None:
            raise RelayError("%s has no link to %s" % (self.name, path[hop + 1]))
        (pad_id, pad), (mac_id, mac_key) = link.take(2)
        packet: Packet = {
            "key_ID": key_id,
            "path": path,
            "hop": hop,
            "pad_ID": pad_id,
            "mac_ID": mac_id,
            "cipher": base64.b64encode(_xor(key, pad)).decode("ascii"),
        }
        packet["tag"] = _mac(mac_key, packet)
        return packet

    def originate(self, path: List[str]) -> Packet:
        """Pick a key for the last node of `path` and wrap it for the first hop.

        The key is kept aside until `confirm` says the last node has it.
        """
        if (
            len(path) < 2 or path[0] != self.name or len(set(path)) != len(path)
            or not all(isinstance(p, str) and NAME.fullmatch(p) for p in path)
        ):
            raise RelayError("a path starts at this node and visits no node twice")
        if not path[0] < path[-1]:
            raise RelayError("keys for a pair of nodes are made by the one whose name sorts first")
        key_id, key = str(uuid.uuid4()), secrets.token_bytes(keystore.KEY_BYTES)
        packet = self._wrap(key_id, key, list(path), 0)
        self.pending[key_id] = (path[-1], key)
        return packet

    def confirm(self, key_id: str) -> None:
        """The last node has the key: put it in this node's store too. Keys
        have to be confirmed in the order the last node stored them."""
        if key_id not in self.pending:
            raise RelayError("no such key waiting for confirmation")
        peer, key = self.pending.pop(key_id)
        keystore.append(self.end_store(peer), [(key_id, key)])

    def receive(self, packet: Packet) -> Tuple[str, Any]:
        """Handle a packet from the previous node of its path.

        Returns ("forward", packet for the next hop) or ("delivered", key_ID).
        """
        try:
            path, hop = packet["path"], packet["hop"]
            key_id = str(uuid.UUID(packet["key_ID"]))
            pad_id, mac_id, tag = packet["pad_ID"], packet["mac_ID"], packet["tag"]
            cipher = base64.b64decode(packet["cipher"], validate=True)
        except (KeyError, ValueError, TypeError, AttributeError):
            raise RelayError("malformed packet") from None
        if (
            not isinstance(path, list)
            or not all(isinstance(p, str) and NAME.fullmatch(p) for p in path)
            or len(set(path)) != len(path)
            or not isinstance(hop, int)
            or not 0 <= hop < len(path) - 1
            or path[hop + 1] != self.name
            or not all(isinstance(x, str) for x in (pad_id, mac_id, tag))
            or not TAG.fullmatch(tag)
            or pad_id == mac_id
            or len(cipher) != keystore.KEY_BYTES
        ):
            raise RelayError("malformed packet")
        link = self.links.get(path[hop])
        if link is None:
            raise RelayError("%s has no link to %s" % (self.name, path[hop]))
        # Nothing is marked used until the tag is right, so a forged packet
        # costs no link key and the two ends keep the same record.
        mac_key, pad = link.look_up([mac_id, pad_id])
        if not hmac.compare_digest(tag, _mac(mac_key, packet)):
            raise RelayError("packet authentication failed")
        if hop + 2 < len(path):
            # Checked before anything is spent: a packet that cannot go on
            # must not cost the keys it came in with.
            onward = self.links.get(path[hop + 2])
            if onward is None:
                raise RelayError("%s has no link to %s" % (self.name, path[hop + 2]))
            if onward.available() < 2:
                raise RelayError(
                    "%s has %d unused keys to %s, 2 needed"
                    % (self.name, onward.available(), path[hop + 2])
                )
        link.spend([mac_id, pad_id])
        key = _xor(cipher, pad)
        if hop + 2 == len(path):
            keystore.append(self.end_store(path[0]), [(key_id, key)])
            return "delivered", key_id
        self.relayed += 1
        return "forward", self._wrap(key_id, key, path, hop + 1)


def relay(nodes: Dict[str, RelayNode], path: List[str], count: int) -> List[str]:
    """Carry `count` new keys from the first node of `path` to the last.

    Returns their key IDs. Each packet goes through JSON on every hop, as it
    would on a wire.
    """
    key_ids = []
    for _ in range(count):
        packet = nodes[path[0]].originate(path)
        for name in path[1:]:
            what, result = nodes[name].receive(json.loads(json.dumps(packet)))
            if what == "delivered":
                nodes[path[0]].confirm(result)  # the acknowledgement
                key_ids.append(result)
            else:
                packet = result
    return key_ids
