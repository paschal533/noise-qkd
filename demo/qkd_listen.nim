# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) Status Research & Development GmbH
# Copyright (c) 2026 Paschal Okwuosa

## Demo listener for NoiseQKD
## (`Noise_XXhfs_25519+MLKEM768+QKD014_ChaChaPoly_SHA256`).
##
## Accepts one connection, completes the handshake as responder with a key
## collected from its key manager, exchanges one encrypted greeting each
## way, and exits. See README.md for the whole demo.
##
## Usage:
##   qkd_listen <identity-file> id
##   qkd_listen <identity-file> <kme-url> [port] [listen-ip]
##
## The port defaults to 9998 and the listen address to 127.0.0.1. Give the
## machine's own address, or 0.0.0.0, to accept a dialer on another machine.

import std/os
import chronos
import stew/byteutils
import ./qkd_common
import noise_qkd/[qkd014, noiseqkd]
import
  libp2p/[
    stream/connection,
    transports/transport,
    transports/tcptransport,
    multiaddress,
    peerid,
    crypto/crypto,
    crypto/rng,
    upgrademngrs/upgrade,
  ]

const Usage =
  "usage: qkd_listen <identity-file> id\n" &
  "       qkd_listen <identity-file> <kme-url> [port] [listen-ip]"

proc main() {.async.} =
  let
    port = portArg(3, Usage)
    rng = newRng()
    privKey = loadIdentity(paramStr(1), rng)
    provider = HttpQkdProvider.new(paramStr(2))
    noiseQKD = NoiseQKD.new(rng, privKey, provider)
    transport = TcpTransport.new(upgrade = Upgrade())
    listenMa = tcpAddress(hostArg(4), port)

  emit("LOCAL " & $peerIdOf(privKey))
  await transport.start(@[listenMa])
  emit("READY " & $port)

  # accept() returns nil for a connection that went away before it could be
  # handed over: keep waiting for the real dialer.
  var conn = await transport.accept()
  while conn.isNil:
    conn = await transport.accept()

  let sconn = await noiseQKD.secure(conn, Opt.none(PeerId))
  emit("PEER " & $sconn.peerId)

  await sconn.write(GreetingPrefix & "Nim\n")
  emit("SENT " & GreetingPrefix & "Nim")
  let reply = firstLine(string.fromBytes(await sconn.readMessage()))
  emit("RECV " & reply)
  requireGreeting(reply)

  await sconn.close()
  await conn.close()
  await transport.stop()
  await provider.close()
  # The success line is the very last thing this process prints.
  emit(SuccessLine)

if paramCount() == 2 and paramStr(2) == "id":
  printIdAndQuit(paramStr(1))
if paramCount() notin 2 .. 4:
  quit(Usage, 1)

try:
  waitFor(main().wait(RunTimeout))
except AsyncTimeoutError:
  stderr.writeLine("ERROR no result after " & $RunTimeout)
  quit(1)
except CatchableError as e:
  stderr.writeLine("ERROR " & e.msg)
  quit(1)
