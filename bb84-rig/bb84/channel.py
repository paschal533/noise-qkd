"""The classical channel: framed JSON messages, each with an HMAC.

BB84 needs its public discussion authenticated, or someone in the middle can
run the protocol with each side separately. Each frame here carries
HMAC-SHA256 over the sender's role, a sequence number and the body, under a
key both sides already hold. A changed, replayed, reordered or reflected
frame fails the check.

Real QKD systems use an information-theoretic authenticator that consumes
key. HMAC is a computational one. It shows the step; it is not that step.
"""

import hashlib
import hmac
import json
import socket
import struct
from typing import Any, Dict, Tuple

MAX_FRAME = 16 * 1024 * 1024
MAC_LEN = 32
ROLES = ("alice", "bob")


class AuthError(Exception):
    """A frame did not carry a valid authenticator."""


class ProtocolError(Exception):
    """The peer sent something the protocol does not allow at this point."""


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    chunks = []
    while n > 0:
        chunk = sock.recv(min(n, 65536))
        if not chunk:
            raise ConnectionError("classical channel closed")
        chunks.append(chunk)
        n -= len(chunk)
    return b"".join(chunks)


class Channel:
    def __init__(self, sock: socket.socket, key: bytes, role: str) -> None:
        if role not in ROLES:
            raise ValueError("role must be alice or bob")
        if len(key) < 16:
            raise ValueError("the authentication key must be at least 16 bytes")
        self.sock = sock
        self.key = key
        self.role = role
        self.peer = ROLES[1 - ROLES.index(role)]
        self.sent = 0
        self.received = 0

    def _mac(self, role: str, seq: int, body: bytes) -> bytes:
        header = role.encode("ascii") + b"\x00" + struct.pack(">Q", seq)
        return hmac.new(self.key, header + body, hashlib.sha256).digest()

    def send(self, kind: str, **fields: Any) -> None:
        fields["kind"] = kind
        body = json.dumps(fields, separators=(",", ":")).encode("utf-8")
        if len(body) > MAX_FRAME:
            raise ValueError("message too large")
        mac = self._mac(self.role, self.sent, body)
        self.sent += 1
        self.sock.sendall(struct.pack(">I", len(body)) + body + mac)

    def recv_any(self) -> Tuple[str, Dict[str, Any]]:
        (length,) = struct.unpack(">I", _recv_exact(self.sock, 4))
        if length > MAX_FRAME:
            raise ProtocolError("frame too large")
        body = _recv_exact(self.sock, length)
        mac = _recv_exact(self.sock, MAC_LEN)
        if not hmac.compare_digest(mac, self._mac(self.peer, self.received, body)):
            raise AuthError("message authentication failed")
        self.received += 1
        try:
            fields = json.loads(body)
            kind = fields.pop("kind")
        except (ValueError, KeyError, AttributeError):
            raise ProtocolError("malformed message") from None
        if not isinstance(kind, str):
            raise ProtocolError("malformed message")
        return kind, fields

    def recv(self, kind: str) -> Dict[str, Any]:
        got, fields = self.recv_any()
        if got != kind:
            raise ProtocolError("expected %s, got %s" % (kind, got))
        return fields
