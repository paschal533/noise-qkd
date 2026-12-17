# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) Status Research & Development GmbH
# Copyright (c) 2026 Paschal Okwuosa

## Demo dialer for NoiseQKD
## (`Noise_XXhfs_25519+MLKEM768+QKD014_ChaChaPoly_SHA256`).
##
## Dials the listener, completes the handshake as initiator with a key
## obtained from its key manager, exchanges one encrypted greeting each way,
## and exits. The listener's peer id is required: it is the SAE ID the key
## is asked for. See README.md for the whole demo.
##
## Usage:
##   qkd_dial <identity-file> id
##   qkd_dial <identity-file> <kme-url> <listener-peer-id> [port] [listener-ip]
##
## The port defaults to 9998 and the listener's address to 127.0.0.1.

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
    protocols/secure/noise,
    upgrademngrs/upgrade,
  ]

const
  Usage =
    "usage: qkd_dial <identity-file> id\n" &
    "       qkd_dial <identity-file> <kme-url> <listener-peer-id> [port] [listener-ip]"
  # How long the dialer waits for the peer to close after it replies.
  PeerCloseTimeout = 5.seconds

proc main() {.async.} =
  let
    port = portArg(4, Usage)
    rng = newRng()
    privKey = loadIdentity(paramStr(1), rng)
    provider = HttpQkdProvider.new(paramStr(2))
    listenerId = PeerId.init(paramStr(3)).valueOr:
      raise newException(ValueError, "invalid listener peer id: " & paramStr(3))
    noiseQKD = NoiseQKD.new(rng, privKey, provider)
    transport = TcpTransport.new(upgrade = Upgrade())
    host = hostArg(5)
    remoteMa = tcpAddress(host, port)

  emit("LOCAL " & $peerIdOf(privKey))
  stderr.writeLine("DIALING " & host & " port " & $port)
  let conn = await transport.dial(remoteMa)
  let sconn = await noiseQKD.secure(conn, Opt.some(listenerId))

  emit("PEER " & $sconn.peerId)

  # The initiator's handshake returns without any confirmation that the
  # responder got the same QKD key. This read is that confirmation: a
  # responder whose key differs has already hung up.
  let incoming = firstLine(string.fromBytes(await sconn.readMessage()))
  emit("RECV " & incoming)
  requireGreeting(incoming)
  await sconn.write(GreetingPrefix & "Nim\n")
  emit("SENT " & GreetingPrefix & "Nim")

  # Wait for the peer to close rather than tearing down straight away: an
  # abortive close can discard the frame just written before the peer reads it.
  try:
    discard await sconn.readMessage().wait(PeerCloseTimeout)
  except CancelledError as e:
    raise e
  except NoiseError as e:
    raise e
  except AsyncTimeoutError:
    discard
  except LPStreamError:
    discard

  await sconn.close()
  await conn.close()
  await provider.close()
  # The success line is the very last thing this process prints.
  emit(SuccessLine)

if paramCount() == 2 and paramStr(2) == "id":
  printIdAndQuit(paramStr(1))
if paramCount() notin 3 .. 5:
  quit(Usage, 1)

try:
  waitFor(main().wait(RunTimeout))
except AsyncTimeoutError:
  stderr.writeLine("ERROR no result after " & $RunTimeout)
  quit(1)
except CatchableError as e:
  stderr.writeLine("ERROR " & e.msg)
  quit(1)
