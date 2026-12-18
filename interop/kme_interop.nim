# One NoiseQKD handshake, and the key manager calls under it, against two
# ETSI GS QKD 014 key managers that this project did not write: one for each
# node, reached over HTTPS with a client certificate. See README.md here.
#
# The key managers' certificates are not checked. This is a test program.

import std/[os, strutils]
import chronos, chronicles
import chronos/streams/tlsstream
import
  libp2p/[
    stream/connection,
    transports/transport,
    transports/tcptransport,
    multiaddress,
    peerid,
    crypto/crypto,
    protocols/secure/secure,
    upgrademngrs/upgrade,
  ]
import noise_qkd/[qkd014, qkd014_tls, noiseqkd]
import ../demo/qkd_common

const Usage =
  "usage: kme_interop <id-file-a> <kme-url-a> <cert-a> <key-a>\n" &
  "                   <id-file-b> <kme-url-b> <cert-b> <key-b> [post]"

proc say(line: string) =
  echo line
  flushFile(stdout)

proc provider(url, certFile, keyFile: string, post: bool): HttpQkdProvider =
  let tls = QkdTlsConfig(
    # chronos does not read a PEM file with Windows line ends.
    certificate: TLSCertificate.init(readFile(certFile).replace("\r", "")),
    privateKey: TLSPrivateKey.init(readFile(keyFile).replace("\r", "")),
    flags: {TLSFlags.NoVerifyHost, TLSFlags.NoVerifyServerName},
  )
  result = HttpQkdProvider.new(url, tls)
  result.postGetKey = post

proc refused[T](fut: Future[T]): Future[string] {.async.} =
  ## The error of a call that is expected to fail, or "" if it did not.
  try:
    discard await fut
    return ""
  except QkdError as e:
    return e.msg

proc main() {.async.} =
  if paramCount() < 8:
    quit(Usage, 1)
  let
    post = paramCount() >= 9 and paramStr(9) == "post"
    rng = newRng()
    keyA = loadIdentity(paramStr(1), rng)
    keyB = loadIdentity(paramStr(5), rng)
    idA = peerIdOf(keyA)
    idB = peerIdOf(keyB)
    kmeA = provider(paramStr(2), paramStr(3), paramStr(4), post)
    kmeB = provider(paramStr(6), paramStr(7), paramStr(8), post)
  say("MODE " & (if post: "POST" else: "GET"))

  # The two calls on their own: A asks for a key to share with B, B collects
  # it by its ID from its own key manager.
  let issued = await kmeA.getKey($idB)
  say("CALL getKey: a 256-bit key and a UUID key ID")
  let collected = await kmeB.getKeyWithId($idA, issued.id)
  doAssert collected.bytes == issued.key.bytes, "the two ends got different keys"
  say("CALL getKeyWithId: the same key at the other key manager")

  let again = await refused(kmeB.getKeyWithId($idA, issued.id))
  say(
    "CALL the same key ID a second time: " &
      (if again.len > 0: again else: "DELIVERED AGAIN")
  )
  var unknown: QkdKeyId
  let missing = await refused(kmeB.getKeyWithId($idA, unknown))
  say(
    "CALL a key ID that was never issued: " &
      (if missing.len > 0: missing else: "DELIVERED")
  )

  # The handshake.
  let
    initiator = NoiseQKD.new(rng, keyA, kmeA)
    responder = NoiseQKD.new(rng, keyB, kmeB)
    serverTransport: TcpTransport = TcpTransport.new(upgrade = Upgrade())
    clientTransport: TcpTransport = TcpTransport.new(upgrade = Upgrade())
  await serverTransport.start(@[tcpAddress("127.0.0.1", 0)])

  proc serve(): Future[PeerId] {.async.} =
    let conn = await serverTransport.accept()
    let sconn = await responder.secure(conn, Opt.none(PeerId))
    result = sconn.peerId
    await sconn.close()
    await conn.close()

  let
    serveFut = serve()
    conn = await clientTransport.dial(serverTransport.addrs[0])
    sconn = await initiator.secure(conn, Opt.some(idB))
    seenByResponder = await serveFut
  doAssert sconn.peerId == idB and seenByResponder == idA
  say("HANDSHAKE NoiseQKD completed, each side authenticated the other")
  await sconn.close()
  await conn.close()
  await serverTransport.stop()
  await clientTransport.stop()
  await kmeA.close()
  await kmeB.close()
  say("INTEROP_OK")

waitFor main()
