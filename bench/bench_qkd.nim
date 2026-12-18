# Handshake time of /noise,
# NoiseHFS and NoiseQKD over TCP on the loopback interface, and the time of
# one key fetch over plain HTTP and over HTTPS with a client certificate
# configured. Everything runs in one process on one event loop.

import std/[algorithm, base64, json, os, strutils]
import chronos, chronicles, chronos/apps/http/[httpclient, httpserver, shttpserver]
import chronos/streams/tlsstream
import
  libp2p/[
    stream/connection,
    transports/transport,
    transports/tcptransport,
    multiaddress,
    peerid,
    crypto/crypto,
    protocols/secure/noise,
    protocols/secure/noisehfs,
    protocols/secure/secure,
    upgrademngrs/upgrade,
  ]
import noise_qkd/[qkd014, qkd014_tls, noiseqkd]
import ../tests/tools/[crypto, multiaddress]

const
  Warmup = 30
  EtsiUuid = "550e8400-e29b-41d4-a716-446655440000"

proc report(name: string, samples: var seq[float]) =
  samples.sort()
  let
    n = samples.len
    median = samples[n div 2]
    p95 = samples[min(n - 1, (n * 95) div 100)]
  echo "RESULT ",
    name.alignLeft(34),
    " n=",
    n,
    " median_ms=",
    formatFloat(median, ffDecimal, 3),
    " p95_ms=",
    formatFloat(p95, ffDecimal, 3),
    " min_ms=",
    formatFloat(samples[0], ffDecimal, 3)

proc ms(d: Duration): float =
  d.nanoseconds.float / 1e6

type HandshakeCase = object
  name: string
  initiator, responder: Secure

proc benchHandshakes(
    cases: seq[HandshakeCase], responderId: PeerId, rounds: int
) {.async.} =
  ## One handshake of each case in every round, in turn. A run of one case
  ## after another would put whatever drifts over the life of the process
  ## (heap, sockets waiting to close, other load) on the later cases only.
  let
    serverTransport: TcpTransport = TcpTransport.new(upgrade = Upgrade())
    clientTransport: TcpTransport = TcpTransport.new(upgrade = Upgrade())
  await serverTransport.start(@[TcpWildcardAddress])
  var samples = newSeq[seq[float]](cases.len)

  for i in 0 ..< rounds + Warmup:
    for c in 0 ..< cases.len:
      let responder = cases[c].responder
      proc serve(): Future[void] {.async.} =
        let conn = await serverTransport.accept()
        let sconn = await responder.secure(conn, Opt.none(PeerId))
        await sconn.close()
        await conn.close()

      let
        serveFut = serve()
        conn = await clientTransport.dial(serverTransport.addrs[0])
        start = Moment.now()
        sconn = await cases[c].initiator.secure(conn, Opt.some(responderId))
        took = Moment.now() - start
      # The initiator's `secure` returns when it has sent the last message
      # and split the keys; the responder finishes on its own just after.
      await serveFut
      await sconn.close()
      await conn.close()
      if i >= Warmup:
        samples[c].add(ms(took))

  await serverTransport.stop()
  await clientTransport.stop()
  for c in 0 ..< cases.len:
    report(cases[c].name, samples[c])

proc startKme(secure: bool): HttpServerRef =
  var key: array[QkdKeyLen, byte]
  let body = $(%*{"keys": [{"key_ID": EtsiUuid, "key": base64.encode(key)}]})

  proc process(
      r: RequestFence
  ): Future[HttpResponseRef] {.async: (raises: [CancelledError]).} =
    if r.isErr():
      return defaultResponse()
    try:
      return await r.get().respond(Http200, body)
    except HttpError as exc:
      return defaultResponse(exc)

  let server =
    if secure:
      let (key, certificate) = tlsCertGenerator()
      HttpServerRef(
        SecureHttpServerRef
          .new(
            initTAddress("127.0.0.1:0"),
            process,
            key,
            certificate,
            # keeps a connection open after a response, as a key manager would
            serverFlags = {HttpServerFlags.Http11Pipeline},
            socketFlags = {ServerFlags.ReuseAddr},
          )
          .get()
      )
    else:
      HttpServerRef
        .new(
          initTAddress("127.0.0.1:0"), process, socketFlags = {ServerFlags.ReuseAddr}
        )
        .get()
  server.start()
  server

proc benchFetch(name: string, provider: HttpQkdProvider, rounds: int) {.async.} =
  var samples: seq[float]
  for i in 0 ..< rounds + Warmup:
    let start = Moment.now()
    discard await provider.getKey("bob")
    let took = Moment.now() - start
    if i >= Warmup:
      samples.add(ms(took))
  await provider.close()
  report(name, samples)

proc main() {.async.} =
  let rounds =
    if paramCount() >= 1:
      parseInt(paramStr(1))
    else:
      500
  let
    initiatorKey = PrivateKey.random()
    responderKey = PrivateKey.random()
    initiatorId = PeerId.init(initiatorKey).get()
    responderId = PeerId.init(responderKey).get()
    store = QkdMemoryStore.new()

  await benchHandshakes(
    @[
      HandshakeCase(
        name: "handshake /noise",
        initiator: Noise.new(rng(), initiatorKey, outgoing = true),
        responder: Noise.new(rng(), responderKey, outgoing = false),
      ),
      HandshakeCase(
        name: "handshake NoiseHFS",
        initiator: NoiseHFS.new(rng(), initiatorKey),
        responder: NoiseHFS.new(rng(), responderKey),
      ),
      HandshakeCase(
        name: "handshake NoiseQKD (memory keys)",
        initiator: NoiseQKD.new(
          rng(), initiatorKey, MemoryQkdProvider.new(store, $initiatorId, rng())
        ),
        responder: NoiseQKD.new(
          rng(), responderKey, MemoryQkdProvider.new(store, $responderId, rng())
        ),
      ),
    ],
    responderId,
    rounds,
  )

  let
    plainKme = startKme(secure = false)
    tlsKme = startKme(secure = true)
    (clientKey, clientCert) = tlsCertGenerator()
    tls = QkdTlsConfig(
      certificate: clientCert,
      privateKey: clientKey,
      flags: {TLSFlags.NoVerifyHost, TLSFlags.NoVerifyServerName},
    )
    tlsEachTime = QkdTlsConfig(
      certificate: clientCert,
      privateKey: clientKey,
      flags: {TLSFlags.NoVerifyHost, TLSFlags.NoVerifyServerName},
      keepAlive: ZeroDuration,
    )
  await benchFetch(
    "key fetch plain HTTP",
    HttpQkdProvider.new("http://" & $plainKme.instance.localAddress()),
    rounds,
  )
  await benchFetch(
    "key fetch HTTPS, new connection each",
    HttpQkdProvider.new("https://" & $tlsKme.instance.localAddress(), tlsEachTime),
    rounds,
  )
  await benchFetch(
    "key fetch HTTPS, connection kept",
    HttpQkdProvider.new("https://" & $tlsKme.instance.localAddress(), tls),
    rounds,
  )
  for kme in [plainKme, tlsKme]:
    await kme.stop()
    await kme.closeWait()

waitFor main()
