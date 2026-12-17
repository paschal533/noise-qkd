#!/usr/bin/env python3
"""A key manager for the BB84 rig: ETSI GS QKD 014 calls over a growing key
store. Not a conformant KME.

It serves the calls NoiseQKD uses, over plain HTTP on 127.0.0.1:

    GET  /api/v1/keys/{slave_SAE_ID}/status
    GET  /api/v1/keys/{slave_SAE_ID}/enc_keys?number=1&size=256   (or POST)
    POST /api/v1/keys/{master_SAE_ID}/dec_keys                    (or GET ?key_ID=)

Each side runs one, over its own key store. Unlike `kme_mock.py` in `demo/` it reads the store again whenever the file has changed, so
keys a BB84 run adds later are served without a restart.

One store serves one pair of SAEs. The SAE whose ID sorts first hands out the
even-numbered entries as master and the other SAE the odd-numbered ones, so
the two sides never give out the same key. This is the rule of `kme_mock.py`.

What it does not do, as with the mock: authenticate the caller, use TLS,
talk to the other side's key manager, or remember what it handed out across
a restart.

Usage:
    python -m bb84.kme_store --sae-id ID --keys STORE --port PORT
"""

import argparse
import json
import os
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

from . import keystore

KEY_BITS = 256
MAX_BODY = 64 * 1024
PREFIX = "/api/v1/keys/"


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class Kme:
    def __init__(self, sae_id: str, path: str) -> None:
        self.sae_id = sae_id
        self.path = path
        self.keys: List[Dict[str, str]] = []
        self.index: Dict[str, int] = {}
        self.used: set = set()  # key IDs handed out by either call
        self.stamp: Tuple[float, int] = (-1.0, -1)
        self.lock = threading.Lock()

    def refresh(self) -> None:
        """Read the store again if the file changed. Call with the lock held."""
        try:
            stat = os.stat(self.path)
        except FileNotFoundError:
            return
        stamp = (stat.st_mtime, stat.st_size)
        if stamp == self.stamp:
            return
        keys = keystore.load(self.path)
        # Entries are only appended. A store that shrank or changed an old
        # entry is not the store this process was serving.
        if [k["key_ID"] for k in keys[: len(self.keys)]] != [
            k["key_ID"] for k in self.keys
        ]:
            raise ApiError(503, "the key store was replaced, restart the key manager")
        self.keys = keys
        self.index = {entry["key_ID"]: i for i, entry in enumerate(keys)}
        self.stamp = stamp

    @staticmethod
    def parity(master: str, slave: str) -> int:
        return 0 if master < slave else 1

    def check_peer(self, peer: str) -> None:
        if not peer or peer == self.sae_id:
            raise ApiError(400, "the SAE ID in the URL is not another SAE")

    def available(self, slave: str) -> List[int]:
        parity = self.parity(self.sae_id, slave)
        return [
            i
            for i in range(parity, len(self.keys), 2)
            if self.keys[i]["key_ID"] not in self.used
        ]

    def status(self, slave: str) -> Dict[str, Any]:
        self.check_peer(slave)
        with self.lock:
            self.refresh()
            stored = len(self.available(slave))
            total = len(self.keys)
        return {
            "source_KME_ID": "kme-bb84-" + self.sae_id,
            "target_KME_ID": "kme-bb84-" + slave,
            "master_SAE_ID": self.sae_id,
            "slave_SAE_ID": slave,
            "key_size": KEY_BITS,
            "stored_key_count": stored,
            "max_key_count": (total + 1) // 2,
            "max_key_per_request": 1,
            "max_key_size": KEY_BITS,
            "min_key_size": KEY_BITS,
            "max_SAE_ID_count": 0,
        }

    def enc_keys(self, slave: str, number: int, size: int) -> Dict[str, Any]:
        self.check_peer(slave)
        if number != 1:
            raise ApiError(400, "this key manager delivers one key per request")
        if size != KEY_BITS:
            raise ApiError(400, "this key manager delivers 256 bit keys only")
        with self.lock:
            self.refresh()
            free = self.available(slave)
            if not free:
                raise ApiError(503, "no keys left for this SAE")
            entry = self.keys[free[0]]
            self.used.add(entry["key_ID"])
            return {"keys": [entry]}

    def dec_keys(self, master: str, key_ids: List[Any]) -> Dict[str, Any]:
        self.check_peer(master)
        if len(key_ids) != 1:
            raise ApiError(400, "this key manager delivers one key per request")
        try:
            key_id = str(uuid.UUID(key_ids[0]))
        except (ValueError, AttributeError, TypeError):
            raise ApiError(400, "key_ID is not a UUID") from None
        not_found = ApiError(400, "one or more keys specified are not found on KME")
        with self.lock:
            self.refresh()
            i = self.index.get(key_id)
            if (
                i is None
                or key_id in self.used
                or i % 2 != self.parity(master, self.sae_id)
            ):
                raise not_found
            self.used.add(key_id)
            return {"keys": [self.keys[i]]}


class Handler(BaseHTTPRequestHandler):
    kme: "Kme"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        # Request line and status only: never a key.
        sys.stderr.write("kme[%s] %s\n" % (self.kme.sae_id[-8:], fmt % args))

    def reply(self, status: int, obj: Dict[str, Any]) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self) -> Dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError(400, "bad Content-Length") from None
        if length < 0 or length > MAX_BODY:
            raise ApiError(400, "request body too large")
        if length == 0:
            return {}
        try:
            obj = json.loads(self.rfile.read(length))
        except ValueError:
            raise ApiError(400, "request body is not JSON") from None
        if not isinstance(obj, dict):
            raise ApiError(400, "request body is not a JSON object")
        return obj

    def route(self, method: str) -> Dict[str, Any]:
        url = urlsplit(self.path)
        if not url.path.startswith(PREFIX):
            raise ApiError(400, "unknown path")
        parts = url.path[len(PREFIX):].split("/")
        if len(parts) != 2:
            raise ApiError(400, "unknown path")
        peer, call = unquote(parts[0]), parts[1]
        query = parse_qs(url.query)

        if call == "status" and method == "GET":
            return self.kme.status(peer)
        if call == "enc_keys":
            request = self.body() if method == "POST" else {}
            try:
                number = int(request.get("number", query.get("number", ["1"])[0]))
                size = int(request.get("size", query.get("size", [str(KEY_BITS)])[0]))
            except (ValueError, TypeError):
                raise ApiError(400, "number and size must be integers") from None
            return self.kme.enc_keys(peer, number, size)
        if call == "dec_keys":
            if method == "POST":
                entries = self.body().get("key_IDs")
                if not isinstance(entries, list) or not all(
                    isinstance(e, dict) for e in entries
                ):
                    raise ApiError(400, "key_IDs must be an array of objects")
                key_ids = [e.get("key_ID") for e in entries]
            else:
                key_ids = query.get("key_ID", [])
            return self.kme.dec_keys(peer, key_ids)
        raise ApiError(400, "unknown method")

    def handle_call(self, method: str) -> None:
        try:
            self.reply(200, self.route(method))
        except ApiError as e:
            self.reply(e.status, {"message": e.message})
        except (ValueError, KeyError, OSError) as e:
            self.reply(503, {"message": "key store unreadable: %s" % type(e).__name__})

    def do_GET(self) -> None:
        self.handle_call("GET")

    def do_POST(self) -> None:
        self.handle_call("POST")


def make_server(sae_id: str, path: str, port: int) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"kme": Kme(sae_id, path)})
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sae-id", required=True, help="the SAE this key manager serves")
    parser.add_argument("--keys", required=True, help="this side's key store")
    parser.add_argument("--port", type=int, required=True, help="TCP port on 127.0.0.1")
    args = parser.parse_args()
    server = make_server(args.sae_id, args.keys, args.port)
    sys.stdout.write("KME_READY %d\n" % server.server_address[1])
    sys.stdout.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
