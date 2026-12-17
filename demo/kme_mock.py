#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) 2026 Paschal Okwuosa
"""A mock QKD key manager (KME) for the NoiseQKD demo. Not a KME.

It serves the two key delivery calls of ETSI GS QKD 014 V1.1.1 that NoiseQKD
uses, plus "Get status", over plain HTTP on 127.0.0.1:

    GET  /api/v1/keys/{slave_SAE_ID}/status
    GET  /api/v1/keys/{slave_SAE_ID}/enc_keys?number=1&size=256   (or POST)
    POST /api/v1/keys/{master_SAE_ID}/dec_keys                    (or GET ?key_ID=)

Each node in the demo runs its own copy. Both copies are given the same key
file, and that shared file is what stands in for the quantum link: there is
no QKD here, only two processes reading the same list of random keys.

What a real KME does and this does not:

  * It does not authenticate the caller. A real KME identifies the calling SAE
    from its TLS client certificate (clause 5.1); this one is told its SAE's
    ID on the command line and believes every caller is that SAE.
  * It does not use TLS.
  * The two copies do not talk to each other. So a copy cannot know which
    slave SAE the master named when it took a key, and cannot refuse a
    "Get key with key IDs" call on that ground as clause 5.4 requires.
  * What has been handed out is remembered in memory only. Restart a copy and
    it hands out the same keys again.

One key file serves one pair of SAEs. So that the two copies never hand out
the same key when each side dials the other, the SAE whose ID sorts first
takes the even-numbered entries of the file as master and the other SAE takes
the odd-numbered ones.

Usage:
    kme_mock.py --generate N KEYFILE
    kme_mock.py --sae-id ID --keys KEYFILE --port PORT
"""

import argparse
import base64
import json
import secrets
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

KEY_BITS = 256
KEY_BYTES = KEY_BITS // 8
MAX_BODY = 64 * 1024
PREFIX = "/api/v1/keys/"


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def generate(count: int, path: str) -> None:
    """Write `count` fresh (key_ID, key) pairs, in the Key container format."""
    keys = [
        {
            "key_ID": str(uuid.uuid4()),
            "key": base64.b64encode(secrets.token_bytes(KEY_BYTES)).decode("ascii"),
        }
        for _ in range(count)
    ]
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"keys": keys}, f, indent=2)
        f.write("\n")


def load(path: str) -> list[dict[str, str]]:
    with open(path, encoding="utf-8") as f:
        keys = json.load(f)["keys"]
    seen: set[str] = set()
    for entry in keys:
        key_id = str(uuid.UUID(entry["key_ID"]))
        if key_id in seen:
            raise ValueError("duplicate key_ID in key file")
        if len(base64.b64decode(entry["key"], validate=True)) != KEY_BYTES:
            raise ValueError("a key in the key file is not 32 bytes")
        seen.add(key_id)
        entry["key_ID"] = key_id
    return keys


class Kme:
    def __init__(self, sae_id: str, keys: list[dict[str, str]]) -> None:
        self.sae_id = sae_id
        self.keys = keys
        self.index = {entry["key_ID"]: i for i, entry in enumerate(keys)}
        self.used: set[int] = set()  # indexes handed out by either call
        self.lock = threading.Lock()

    @staticmethod
    def parity(master: str, slave: str) -> int:
        """Which entries of the file belong to the master -> slave direction."""
        return 0 if master < slave else 1

    def check_peer(self, peer: str) -> None:
        if not peer or peer == self.sae_id:
            raise ApiError(400, "the SAE ID in the URL is not another SAE")

    def available(self, slave: str) -> list[int]:
        parity = self.parity(self.sae_id, slave)
        return [
            i
            for i in range(parity, len(self.keys), 2)
            if i not in self.used
        ]

    def status(self, slave: str) -> dict[str, Any]:
        self.check_peer(slave)
        with self.lock:
            stored = len(self.available(slave))
        return {
            "source_KME_ID": "kme-mock-" + self.sae_id,
            "target_KME_ID": "kme-mock-" + slave,
            "master_SAE_ID": self.sae_id,
            "slave_SAE_ID": slave,
            "key_size": KEY_BITS,
            "stored_key_count": stored,
            "max_key_count": (len(self.keys) + 1) // 2,
            "max_key_per_request": 1,
            "max_key_size": KEY_BITS,
            "min_key_size": KEY_BITS,
            "max_SAE_ID_count": 0,
        }

    def enc_keys(self, slave: str, number: int, size: int) -> dict[str, Any]:
        """Get key: this KME's SAE is the master, `slave` is in the URL."""
        self.check_peer(slave)
        if number != 1:
            raise ApiError(400, "this mock delivers one key per request")
        if size != KEY_BITS:
            raise ApiError(400, "this mock delivers 256 bit keys only")
        with self.lock:
            free = self.available(slave)
            if not free:
                raise ApiError(503, "no keys left for this SAE")
            self.used.add(free[0])
            return {"keys": [self.keys[free[0]]]}

    def dec_keys(self, master: str, key_ids: list[Any]) -> dict[str, Any]:
        """Get key with key IDs: this KME's SAE is the slave."""
        self.check_peer(master)
        if len(key_ids) != 1:
            raise ApiError(400, "this mock delivers one key per request")
        try:
            key_id = str(uuid.UUID(key_ids[0]))
        except (ValueError, AttributeError, TypeError):
            raise ApiError(400, "key_ID is not a UUID") from None
        not_found = ApiError(400, "one or more keys specified are not found on KME")
        with self.lock:
            i = self.index.get(key_id)
            # A key of the other direction is one this SAE hands out itself,
            # not one `master` could have been given.
            if i is None or i in self.used or i % 2 != self.parity(master, self.sae_id):
                raise not_found
            self.used.add(i)
            return {"keys": [self.keys[i]]}


class Handler(BaseHTTPRequestHandler):
    kme: "Kme"  # set by serve()
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        # The default log line holds only the request line and status: no key.
        sys.stderr.write("kme[%s] %s\n" % (self.kme.sae_id[-8:], fmt % args))

    def reply(self, status: int, obj: dict[str, Any]) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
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

    def route(self, method: str) -> dict[str, Any]:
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

    def do_GET(self) -> None:
        self.handle_call("GET")

    def do_POST(self) -> None:
        self.handle_call("POST")


def serve(sae_id: str, key_path: str, port: int) -> None:
    Handler.kme = Kme(sae_id, load(key_path))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("KME_READY %d" % server.server_address[1], flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--generate", type=int, metavar="N",
                        help="write N fresh keys to KEYFILE and exit")
    parser.add_argument("keyfile", nargs="?", help="with --generate: the file to write")
    parser.add_argument("--sae-id", help="the SAE this KME serves")
    parser.add_argument("--keys", help="key file shared with the peer's KME")
    parser.add_argument("--port", type=int, help="TCP port on 127.0.0.1")
    args = parser.parse_args()

    if args.generate is not None:
        if args.generate < 1 or not args.keyfile:
            parser.error("--generate needs a positive count and a file name")
        generate(args.generate, args.keyfile)
        return
    if not args.sae_id or not args.keys or args.port is None:
        parser.error("serving needs --sae-id, --keys and --port")
    serve(args.sae_id, args.keys, args.port)


if __name__ == "__main__":
    main()
