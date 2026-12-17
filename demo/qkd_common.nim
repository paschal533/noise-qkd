# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) Status Research & Development GmbH
# Copyright (c) 2026 Paschal Okwuosa

## Shared helpers for the NoiseQKD demo dialer and listener: the identity
## file, and command-line parsing. The stdout contract and the greeting
## checks are the ones of nim-libp2p's NoiseHFS harness (`interop/noise-pq`),
## whose `interop_common.nim` is copied here.
##
## A node's SAE ID is its peer id, and its key manager has to be told that
## ID before the node runs. So unlike the NoiseHFS harness, these programs
## keep their identity key in a file: `<program> <identity-file> id` creates
## it if needed and prints the peer id.

import std/[os, strutils]
import stew/byteutils
import ./interop_common
import libp2p/[multiaddress, peerid, crypto/crypto, crypto/rng]

export interop_common

const
  DefaultPort* = 9998
  DefaultHost* = "127.0.0.1"
  SuccessLine* = "NOISE_QKD_OK"

proc loadIdentity*(
    path: string, rng: Rng
): PrivateKey {.raises: [IOError, ValueError].} =
  ## The identity key stored in `path`, as the hex of its protobuf encoding.
  ## A file that does not exist yet is created with a fresh Ed25519 key.
  ## The file holds a private key in the clear: this is a demo.
  if fileExists(path):
    let bytes = hexToSeqByte(readFile(path).strip())
    return PrivateKey.init(bytes).valueOr:
      raise newException(ValueError, "not an identity file: " & path)

  let key = PrivateKey.random(Ed25519, rng).valueOr:
    raise newException(ValueError, "could not generate an identity key")
  let bytes = key.getBytes().valueOr:
    raise newException(ValueError, "could not encode the identity key")
  writeFile(path, byteutils.toHex(bytes) & "\n")
  key

proc peerIdOf*(key: PrivateKey): PeerId {.raises: [ValueError].} =
  PeerId.init(key).valueOr:
    raise newException(ValueError, "could not derive the peer id")

proc portArg*(index: int, usage: string): int {.raises: [].} =
  ## The TCP port given as argument `index`, or `DefaultPort` without one.
  if paramCount() < index:
    return DefaultPort
  let arg = paramStr(index)
  if arg.len == 0 or arg.len > 5 or not arg.allCharsInSet(Digits):
    quit(usage, 1)
  let port =
    try:
      parseInt(arg)
    except ValueError:
      quit(usage, 1)
  if port < 1 or port > int(uint16.high):
    quit(usage, 1)
  port

proc hostArg*(index: int): string {.raises: [].} =
  ## The IP address given as argument `index`, or `DefaultHost` without one.
  if paramCount() < index:
    return DefaultHost
  paramStr(index)

proc tcpAddress*(host: string, port: int): MultiAddress {.raises: [ValueError].} =
  ## The TCP multiaddress of an IPv4 or IPv6 address literal. Host names are
  ## not resolved.
  let family = if ':' in host: "/ip6/" else: "/ip4/"
  MultiAddress.init(family & host & "/tcp/" & $port).valueOr:
    raise newException(ValueError, "not an IP address: " & host)

proc printIdAndQuit*(identityPath: string) {.raises: [].} =
  ## The `id` command: print the peer id of the identity file, and exit.
  try:
    emit($peerIdOf(loadIdentity(identityPath, newRng())))
    quit(0)
  except CatchableError as e:
    quit("ERROR " & e.msg, 1)
