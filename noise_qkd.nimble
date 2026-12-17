mode = ScriptMode.Verbose

packageName = "noise_qkd"
version = "0.1.0"
author = "Paschal Okwuosa"
description = "Experimental: a libp2p Noise handshake that mixes in a key from a QKD key manager"
license = "MIT OR Apache-2.0"
skipDirs = @["bb84-rig", "bench", "demo", "docs", "pi-stage", "tests"]

# nim-libp2p is pinned to the commit NoiseQKD was written and tested against.
requires "nim >= 2.2.14",
  "https://github.com/vacp2p/nim-libp2p#992716664420e9ffbb8d72bc757bfcafd64b2f76",
  "chronos >= 4.6.0", "json_serialization >= 0.4.4", "nimcrypto >= 0.6.0", "stew >= 0.4.2", "results",
  "chronicles >= 0.12.3", "unittest2 >= 0.2.5"
