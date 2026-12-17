# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) Status Research & Development GmbH
# Copyright (c) 2026 Paschal Okwuosa

{.used.}

import std/tables
import chronos, chronicles, json_serialization, stew/byteutils
import
  libp2p/[
    errors,
    stream/connection,
    transports/transport,
    transports/tcptransport,
    multiaddress,
    muxers/mplex/mplex,
    peerinfo,
    crypto/crypto,
    crypto/curve25519,
    crypto/mlkem768,
    protocols/protocol,
    protocols/secure/noise,
    protocols/secure/noisecommon,
    protocols/secure/noisehfs,
    protocols/secure/secure,
    upgrademngrs/upgrade,
    utils/redact,
  ]
import noise_qkd/[qkd014, noiseqkd, node]
import ./tools/[unittest, crypto, futures, multiaddress, switch_builder]

const
  TestCodec = ProtoCodec("/test/proto/1.0.0")
  jsonMarker = Json.encode(Redacted)

  # Field offsets inside the handshake messages.
  DhLen = 32 # an X25519 public key
  TagLen = 16 # a ChaChaPoly tag
  Ekem1Len = MLKEM768CiphertextLen + TagLen
  Ekem1Start = DhLen # message B: e, ekem1, s, payload
  StaticStartB = Ekem1Start + Ekem1Len
  PayloadStartB = StaticStartB + DhLen + TagLen
  # message D: qkem, then the tag of an empty payload
  QkemLen = QkdKeyIdLen + TagLen

  Completed = "handshake completed"
  ProviderDown = "NoiseQKD qkem, key provider failed: key server is down"
  ProviderTimedOut = "NoiseQKD qkem, key provider timed out"
  NoSuchKey = "NoiseQKD qkem, key provider failed: no key with this ID"
  TooManyLookups = "NoiseQKD qkem, too many failed key lookups from this address"

type
  TestProto = ref object of LPProtocol

  Node = object
    ## One side of a handshake: an identity, and a NoiseQKD whose SAE ID is
    ## that identity's peer id.
    key: PrivateKey
    peerId: PeerId
    noise: NoiseQKD

  WrongKeyProvider = ref object of QkdKeyProvider
    ## Collects the right key and hands back a different one.
    inner: QkdKeyProvider

  DownProvider = ref object of QkdKeyProvider ## A key server that refuses every call.

  CountingProvider = ref object of QkdKeyProvider
    ## Passes every call on and counts the lookups of a key by its ID.
    inner: QkdKeyProvider
    lookups: int

  SilentProvider = ref object of QkdKeyProvider ## A key server that never answers.

  InitiatorFault = enum
    honest
    signedOtherStatic
    notTheExpectedPeer
    foreignKey
    qkemTooShort
    qkemTooLong
    keyMixedBeforeEncrypt

method getKey(
    p: WrongKeyProvider, peerSaeId: string
): Future[QkdIssuedKey] {.async: (raises: [CancelledError, QkdError]).} =
  await p.inner.getKey(peerSaeId)

method getKeyWithId(
    p: WrongKeyProvider, peerSaeId: string, id: QkdKeyId
): Future[QkdKey] {.async: (raises: [CancelledError, QkdError]).} =
  var key = await p.inner.getKeyWithId(peerSaeId, id)
  key.bytes[0] = key.bytes[0] xor 1
  key

method getKey(
    p: CountingProvider, peerSaeId: string
): Future[QkdIssuedKey] {.async: (raises: [CancelledError, QkdError]).} =
  await p.inner.getKey(peerSaeId)

method getKeyWithId(
    p: CountingProvider, peerSaeId: string, id: QkdKeyId
): Future[QkdKey] {.async: (raises: [CancelledError, QkdError]).} =
  inc p.lookups
  await p.inner.getKeyWithId(peerSaeId, id)

method getKey(
    p: DownProvider, peerSaeId: string
): Future[QkdIssuedKey] {.async: (raises: [CancelledError, QkdError]).} =
  raise (ref QkdError)(msg: "key server is down")

method getKeyWithId(
    p: DownProvider, peerSaeId: string, id: QkdKeyId
): Future[QkdKey] {.async: (raises: [CancelledError, QkdError]).} =
  raise (ref QkdError)(msg: "key server is down")

method getKey(
    p: SilentProvider, peerSaeId: string
): Future[QkdIssuedKey] {.async: (raises: [CancelledError, QkdError]).} =
  await sleepAsync(1.hours)

method getKeyWithId(
    p: SilentProvider, peerSaeId: string, id: QkdKeyId
): Future[QkdKey] {.async: (raises: [CancelledError, QkdError]).} =
  await sleepAsync(1.hours)

proc new(T: typedesc[TestProto]): T =
  let p = T()
  proc handle(stream: Stream, proto: ProtoCodec) {.async: (raises: [CancelledError]).} =
    try:
      let msg = string.fromBytes(await stream.readLp(1024))
      check "Hello!" == msg
      await stream.writeLp("Hello!")
    except LPStreamError:
      raiseAssert "LPStreamError while handling connection"
    finally:
      await stream.close()

  p.codec = TestCodec
  p.handler = handle
  p

proc memoryNode(store: QkdMemoryStore): Node =
  ## A node whose keys come from `store`.
  let
    key = PrivateKey.random()
    peerId = PeerId.init(key).get()
  Node(
    key: key,
    peerId: peerId,
    noise: NoiseQKD.new(rng(), key, MemoryQkdProvider.new(store, $peerId, rng())),
  )

proc nodeWith(provider: QkdKeyProvider, providerTimeout = QkdProviderTimeout): Node =
  ## A node that gets its keys from `provider`, whatever that does.
  let key = PrivateKey.random()
  Node(
    key: key,
    peerId: PeerId.init(key).get(),
    noise: NoiseQKD.new(rng(), key, provider, providerTimeout = providerTimeout),
  )

proc countingNode(
    store: QkdMemoryStore, failures: int, wrongKeys = false
): tuple[node: Node, provider: CountingProvider] =
  ## A node whose keys come from `store`, that allows one address `failures`
  ## key lookups without a completed handshake, and whose lookups are
  ## counted. With `wrongKeys` every key it collects comes back altered.
  let
    key = PrivateKey.random()
    peerId = PeerId.init(key).get()
    memory = MemoryQkdProvider.new(store, $peerId, rng())
    provider = CountingProvider(
      inner:
        if wrongKeys:
          QkdKeyProvider(WrongKeyProvider(inner: memory))
        else:
          QkdKeyProvider(memory)
    )
    noise = NoiseQKD.new(
      rng(), key, provider, lookupLimit = QkdLookupLimit(failures: failures)
    )
  (Node(key: key, peerId: peerId, noise: noise), provider)

type Mounted {.pure.} = enum
  Qkd
  Hfs
  Classic

proc qkdSwitch(
    key: PrivateKey, provider: QkdKeyProvider, order: openArray[Mounted]
): Switch =
  ## A switch with NoiseQKD mounted on it. NoiseHFS and Noise go through the
  ## builder in the order given. NoiseQKD is mounted where it comes in
  ## `order`: before the switch is given to the caller either way, but the
  ## two orders show that its place in the list does not depend on it.
  var b = SwitchBuilder.new().withRng(rng()).withPrivateKey(key)
  for protocol in order:
    case protocol
    of Mounted.Qkd:
      discard
    of Mounted.Hfs:
      b = b.withNoiseHFS()
    of Mounted.Classic:
      b = b.withNoise()
  let switch = b.withAddress(TcpWildcardAddress).withTcpTransport().withMplex().build()
  switch.mountNoiseQKD(rng(), key, provider)
  switch

proc securedWith(dialer, listener: Switch): Future[ProtoCodec] {.async.} =
  ## Dials `listener` from `dialer`, exchanges one message, and returns the
  ## secure channel codec multistream-select settled on for the connection.
  let conn = await dialer.dial(listener.peerId, listener.peerAddrs, TestCodec)
  await conn.writeLp("Hello!")
  check string.fromBytes(await conn.readLp(1024)) == "Hello!"
  await conn.close()

  let muxer = dialer.connManager.getConnections()[listener.peerId][0]
  SecureConn(muxer.connection).stream.protocol

proc hsFrame(body: seq[byte]): seq[byte] =
  ## A Noise handshake message as it goes on the wire: a 2-byte big-endian
  ## length, then the body.
  @[byte(body.len shr 8), byte(body.len and 0xff)] & body

proc readHsFrame(conn: Connection): Future[seq[byte]] {.async.} =
  ## Reads one Noise handshake message off the wire and returns its body.
  var lenBytes: array[2, byte]
  await conn.readExactly(addr lenBytes[0], lenBytes.len)
  var body = newSeq[byte]((lenBytes[0].int shl 8) or lenBytes[1].int)
  if body.len > 0:
    await conn.readExactly(addr body[0], body.len)
  return body

proc handshakeOutcome(
    noise: NoiseQKD, conn: Connection, peerId: Opt[PeerId]
): Future[string] {.async.} =
  ## Runs `noise`'s side of a handshake over `conn` and says how it ended:
  ## `Completed`, or the name of the error it raised.
  try:
    let sconn = await noise.secure(conn, peerId)
    await sconn.close()
    return Completed
  except NoiseQKDHandshakeError as e:
    return e.msg
  except NoiseDecryptTagError:
    return "NoiseDecryptTagError"
  except LPStreamError as e:
    return $e.name
  finally:
    await conn.close()

proc handshake(
    initiator, responder: Node, dialled = Opt.none(PeerId)
): Future[tuple[initiator, responder: string]] {.async.} =
  ## Runs one handshake between two real NoiseQKD nodes over TCP and returns
  ## how each side's ended. The initiator expects to reach `dialled`, which
  ## is the responder unless said otherwise.
  let
    serverTransport: TcpTransport = TcpTransport.new(upgrade = Upgrade())
    clientTransport: TcpTransport = TcpTransport.new(upgrade = Upgrade())
  await serverTransport.start(@[TcpWildcardAddress])

  proc serve(): Future[string] {.async.} =
    let conn = await serverTransport.accept()
    return await responder.noise.handshakeOutcome(conn, Opt.none(PeerId))

  let
    serveFut = serve()
    conn = await clientTransport.dial(serverTransport.addrs[0])
    initiatorOutcome = await initiator.noise.handshakeOutcome(
      conn, Opt.some(dialled.get(responder.peerId))
    )
    responderOutcome = await serveFut

  await serverTransport.stop()
  await clientTransport.stop()
  return (initiatorOutcome, responderOutcome)

proc responderOutcome(
    fault: InitiatorFault
): Future[tuple[outcome: string, lookups: int]] {.async.} =
  ## Runs a handshake against a real NoiseQKD responder from an initiator
  ## written out token by token from NOISE_QKD_SPEC.md, not produced by
  ## `noiseqkd.nim`, so that message D can also be built wrongly on purpose.
  ## Returns how the responder's handshake ended and how many keys it asked
  ## its provider for. `honest` is the control: the real responder must
  ## complete against it.
  let
    store = QkdMemoryStore.new()
    (responder, responderKeys) = countingNode(store, failures = 5)
    identity = PrivateKey.random()
    identityBytes = identity.getPublicKey().get().getBytes().get()
    # `foreignKey`: the initiator holds a key that was issued to another
    # SAE, and authenticates as itself.
    saeId =
      if fault == foreignKey:
        $PeerId.random()
      else:
        $PeerId.init(identity).get()
    keyManager = MemoryQkdProvider.new(store, saeId, rng())
    s = genKeyPair(rng())
    e = genKeyPair(rng())
    serverTransport: TcpTransport = TcpTransport.new(upgrade = Upgrade())
    clientTransport: TcpTransport = TcpTransport.new(upgrade = Upgrade())
  await serverTransport.start(@[TcpWildcardAddress])

  proc serve(): Future[string] {.async.} =
    let conn = await serverTransport.accept()
    # `notTheExpectedPeer`: the responder's caller expects someone else.
    let expected =
      if fault == notTheExpectedPeer:
        Opt.some(PeerId.random())
      else:
        Opt.none(PeerId)
    return await responder.noise.handshakeOutcome(conn, expected)

  let
    serveFut = serve()
    conn = await clientTransport.dial(serverTransport.addrs[0])

  var e1: MLKEM768KeyPair
  mlkem768.generateKeyPair(e1)

  var ss = SymmetricState.init(ProtocolXXHFSQKDName)
  ss.mixHash(default(seq[byte])) # empty prologue

  # -> e, e1
  ss.mixHash(e.publicKey)
  ss.mixHash(e1.publicKey)
  ss.mixHash(default(seq[byte])) # empty payload
  await conn.write(hsFrame(e.publicKey.getBytes & @(e1.publicKey)))

  # <- e, ee, ekem1, s, es
  let
    messageB = await conn.readHsFrame()
    re = intoCurve25519Key(messageB.toOpenArray(0, DhLen - 1))
  ss.mixHash(re)
  ss.mixKeyDh(e.privateKey, re) # ee
  let kemCiphertext =
    ss.decryptAndHash(messageB.toOpenArray(Ekem1Start, StaticStartB - 1))
  var kemSecret: MLKEM768SharedSecret
  check mlkem768.decapsulate(kemCiphertext, e1, kemSecret).isOk
  ss.mixKey(kemSecret.bytes)
  let rs = intoCurve25519Key(
    ss.decryptAndHash(messageB.toOpenArray(StaticStartB, PayloadStartB - 1))
  )
  ss.mixKeyDh(e.privateKey, rs) # es
  discard ss.decryptAndHash(messageB.toOpenArray(PayloadStartB, messageB.high))

  # -> s, se
  var messageC = ss.encryptAndHash(s.publicKey)
  ss.mixKeyDh(s.privateKey, re) # se
  # `signedOtherStatic`: the identity signs a static key that is not the one
  # this handshake uses.
  let signedStatic =
    if fault == signedOtherStatic:
      genKeyPair(rng()).publicKey
    else:
      s.publicKey
  messageC.add(
    ss.encryptAndHash(
      encodeHandshakePayload(identity, identityBytes, signedStatic, @[])
    )
  )
  await conn.write(hsFrame(messageC))

  # -> qkem
  let
    issued = await keyManager.getKey($responder.peerId)
    token =
      case fault
      of qkemTooShort:
        issued.id[0 ..< QkdKeyIdLen - 1]
      of qkemTooLong:
        @(issued.id) & @[byte(0)]
      else:
        @(issued.id)
  if fault == keyMixedBeforeEncrypt:
    ss.mixKey(issued.key.bytes)
  var messageD = ss.encryptAndHash(token)
  if fault != keyMixedBeforeEncrypt:
    ss.mixKey(issued.key.bytes)
  messageD.add(ss.encryptAndHash(default(seq[byte]))) # empty payload: a tag
  case fault
  of qkemTooShort:
    check messageD.len == QkemLen + TagLen - 1
  of qkemTooLong:
    check messageD.len == QkemLen + TagLen + 1
  else:
    discard
  try:
    await conn.write(hsFrame(messageD))
  except LPStreamError:
    discard # a responder that refused message C has already hung up

  let outcome = await serveFut
  await conn.close()
  await serverTransport.stop()
  await clientTransport.stop()
  return (outcome, responderKeys.lookups)

suite "NoiseQKD":
  teardown:
    checkTrackers()

  let ma = TcpWildcardAddress

  test "protocol id and protocol name are the ones in NOISE_QKD_SPEC.md":
    check $NoiseQKDCodec == "/noise-mlkem768-qkd-hfs/0.1.0"
    check ProtocolXXHFSQKDName == "Noise_XXhfs_25519+MLKEM768+QKD014_ChaChaPoly_SHA256"

  test "NoiseQKD and its QKD key are redacted via `$`, Chronicles and Json.encode":
    let
      noiseQKD = memoryNode(QkdMemoryStore.new()).noise
      key = QkdKey()
    check:
      $noiseQKD == Redacted
      Json.encode(noiseQKD) == jsonMarker
      chroniclesFormatItIMPL(noiseQKD) == Redacted
      $key == Redacted
      Json.encode(key) == jsonMarker
      chroniclesFormatItIMPL(key) == Redacted

  asyncTest "e2e: both directions carry data, and the key is gone from the provider":
    let
      store = QkdMemoryStore.new()
      server = memoryNode(store)
      client = memoryNode(store)

    let transport1: TcpTransport = TcpTransport.new(upgrade = Upgrade())
    asyncSpawn transport1.start(@[ma])

    proc acceptHandler(): Future[string] {.async.} =
      let conn = await transport1.accept()
      let sconn = await server.noise.secure(conn, Opt.none(PeerId))
      try:
        check sconn.peerId == client.peerId
        await sconn.write("Hello!")
        var reply = newSeq[byte](8)
        await sconn.readExactly(addr reply[0], reply.len)
        return string.fromBytes(reply)
      finally:
        await sconn.close()
        await conn.close()

    let
      acceptFut = acceptHandler()
      transport2: TcpTransport = TcpTransport.new(upgrade = Upgrade())
      conn = await transport2.dial(transport1.addrs[0])

    check store.len == 0 # nothing is asked of the provider before a handshake

    let sconn = await client.noise.secure(conn, Opt.some(server.peerId))

    var msg = newSeq[byte](6)
    await sconn.readExactly(addr msg[0], msg.len)
    await sconn.write("Hi back!")
    let serverReceived = await acceptFut

    await sconn.close()
    await conn.close()
    await transport1.stop()
    await transport2.stop()

    check:
      string.fromBytes(msg) == "Hello!"
      serverReceived == "Hi back!"
      sconn.peerId == server.peerId
      store.len == 0 # one key was handed out, and collected

  asyncTest "e2e: the responder fails when its provider has no such key":
    let
      clientStore = QkdMemoryStore.new()
      serverStore = QkdMemoryStore.new()
      (initiator, responder) =
        await handshake(memoryNode(clientStore), memoryNode(serverStore))
    check:
      responder == "NoiseQKD qkem, key provider failed: no key with this ID"
      # The initiator has nothing left to read after message C, so its side
      # cannot tell. See "Key confirmation" in NOISE_QKD_SPEC.md.
      initiator == Completed
      clientStore.len == 1
      serverStore.len == 0

  asyncTest "e2e: an address over its limit is refused and the key provider is not asked":
    let
      (server, provider) = countingNode(QkdMemoryStore.new(), failures = 2)
      # an initiator whose keys the responder's key manager never had
      client = memoryNode(QkdMemoryStore.new())
    var outcomes: seq[string]
    for i in 0 ..< 4:
      outcomes.add((await handshake(client, server)).responder)
    check:
      outcomes == @[NoSuchKey, NoSuchKey, TooManyLookups, TooManyLookups]
      provider.lookups == 2

  asyncTest "e2e: handshakes that complete do not use up the limit":
    let
      store = QkdMemoryStore.new()
      (server, provider) = countingNode(store, failures = 1)
      client = memoryNode(store)
    for i in 0 ..< 4:
      check (await handshake(client, server)) == (Completed, Completed)
    check provider.lookups == 4

  asyncTest "e2e: a lookup whose key fails the tag check counts against the limit":
    let
      store = QkdMemoryStore.new()
      (server, provider) = countingNode(store, failures = 1, wrongKeys = true)
      client = memoryNode(store)
      first = (await handshake(client, server)).responder
      second = (await handshake(client, server)).responder
    check:
      first == "NoiseDecryptTagError"
      second == TooManyLookups
      provider.lookups == 1

  asyncTest "e2e: the responder fails when the two sides get different keys":
    let
      store = QkdMemoryStore.new()
      client = memoryNode(store)
      serverKey = PrivateKey.random()
      serverId = PeerId.init(serverKey).get()
      server = Node(
        key: serverKey,
        peerId: serverId,
        noise: NoiseQKD.new(
          rng(),
          serverKey,
          WrongKeyProvider(inner: MemoryQkdProvider.new(store, $serverId, rng())),
        ),
      )
      (initiator, responder) = await handshake(client, server)
    check:
      responder == "NoiseDecryptTagError"
      initiator == Completed

  asyncTest "e2e: a key provider that refuses fails that side's handshake":
    block: # the initiator's
      let (initiator, responder) =
        await handshake(nodeWith(DownProvider()), memoryNode(QkdMemoryStore.new()))
      check:
        initiator == ProviderDown
        responder != Completed

    block: # the responder's
      let (initiator, responder) =
        await handshake(memoryNode(QkdMemoryStore.new()), nodeWith(DownProvider()))
      check:
        responder == ProviderDown
        initiator == Completed

  asyncTest "e2e: a key provider that never answers fails the handshake in bounded time":
    const Limit = 200.milliseconds
    check QkdProviderTimeout < HandshakeTimeout

    block: # the initiator's
      let
        start = Moment.now()
        (initiator, responder) = await handshake(
          nodeWith(SilentProvider(), Limit), memoryNode(QkdMemoryStore.new())
        )
      check:
        initiator == ProviderTimedOut
        responder != Completed
        Moment.now() - start < HandshakeTimeout

    block: # the responder's
      let
        start = Moment.now()
        (initiator, responder) = await handshake(
          memoryNode(QkdMemoryStore.new()), nodeWith(SilentProvider(), Limit)
        )
      check:
        responder == ProviderTimedOut
        initiator == Completed
        Moment.now() - start < HandshakeTimeout

  asyncTest "e2e: an initiator without the peer id fails before sending anything":
    let
      store = QkdMemoryStore.new()
      client = memoryNode(store)
      transport1: TcpTransport = TcpTransport.new(upgrade = Upgrade())
      transport2: TcpTransport = TcpTransport.new(upgrade = Upgrade())
    await transport1.start(@[ma])

    proc bytesReceived(): Future[int] {.async.} =
      ## How many bytes arrive before the dialer hangs up.
      let conn = await transport1.accept()
      var
        buf: array[64, byte]
        total = 0
      try:
        while true:
          let n = await conn.readOnce(addr buf[0], buf.len)
          if n == 0:
            break
          total += n
      except LPStreamError:
        discard # end of stream
      finally:
        await conn.close()
      return total

    let
      receivedFut = bytesReceived()
      conn = await transport2.dial(transport1.addrs[0])
      timeoutBefore = conn.timeout
      outcome = await client.noise.handshakeOutcome(conn, Opt.none(PeerId))

    check:
      outcome == "NoiseQKD needs the peer id of the peer being dialled"
      conn.timeout == timeoutBefore
      (await receivedFut) == 0
      store.len == 0 # and no key was spent

    await transport1.stop()
    await transport2.stop()

  asyncTest "e2e: an initiator that reaches another peer spends no key":
    # Whoever answers the dial is authenticated from message B, before the
    # initiator asks its key manager for anything.
    let
      store = QkdMemoryStore.new()
      initiator = memoryNode(store)
      responder = memoryNode(store)
      outcome = await handshake(initiator, responder, Opt.some(PeerId.random()))

    check:
      outcome.initiator == "NoiseHandshakeError"
      outcome.responder != Completed
      store.len == 0

  asyncTest "e2e: the responder completes against an initiator written from the spec":
    check (await responderOutcome(honest)) == (Completed, 1)

  asyncTest "e2e: a key issued to another SAE is not found under the authenticated peer":
    # The key is asked for in the name of the peer that signed message C, so
    # the key manager is asked once and has no such key for that peer.
    # The refusal checked for is the one that leaves the key in the store
    # for the pair it belongs to.
    check (await responderOutcome(foreignKey)) ==
      ("NoiseQKD qkem, key provider failed: key belongs to another pair of SAEs", 1)

  asyncTest "e2e: an initiator that fails authentication in message C costs no key lookup":
    check:
      (await responderOutcome(signedOtherStatic)) == ("NoiseHandshakeError", 0)
      (await responderOutcome(notTheExpectedPeer)) == ("NoiseHandshakeError", 0)

  asyncTest "e2e: the responder rejects a malformed qkem":
    check:
      (await responderOutcome(qkemTooShort)) == ("NoiseQKD qkem, expected more data", 0)
      (await responderOutcome(qkemTooLong)) == ("NoiseQKD qkem, invalid length", 0)

  asyncTest "e2e: the responder needs qkem encrypted before the QKD key is mixed in":
    # NOISE_QKD_SPEC.md, "qkem token ordering". `honest` above is the
    # control for this one.
    check (await responderOutcome(keyMixedBeforeEncrypt)) == ("NoiseDecryptTagError", 0)

  asyncTest "e2e: two NoiseQKD switches negotiate NoiseQKD, whatever the builder order":
    const
      QkdFirst = [Mounted.Qkd, Mounted.Hfs, Mounted.Classic]
      QkdLast = [Mounted.Classic, Mounted.Hfs, Mounted.Qkd]
    for (dialerOrder, listenerOrder) in [
      (QkdFirst, QkdFirst), (QkdLast, QkdLast), (QkdFirst, QkdLast), (QkdLast, QkdFirst)
    ]:
      let
        store = QkdMemoryStore.new()
        listenerKey = PrivateKey.random()
        dialerKey = PrivateKey.random()
        listener = qkdSwitch(
          listenerKey,
          MemoryQkdProvider.new(store, $PeerId.init(listenerKey).get(), rng()),
          listenerOrder,
        )
        dialer = qkdSwitch(
          dialerKey,
          MemoryQkdProvider.new(store, $PeerId.init(dialerKey).get(), rng()),
          dialerOrder,
        )
      listener.mount(TestProto.new())
      await listener.start()
      await dialer.start()

      check (await dialer.securedWith(listener)) == NoiseQKDCodec
      check store.len == 0

      await allFuturesRaising(listener.stop(), dialer.stop())

  asyncTest "e2e: a NoiseQKD switch and a NoiseHFS-only switch negotiate NoiseHFS":
    for qkdDials in [true, false]:
      let
        store = QkdMemoryStore.new()
        qkdKey = PrivateKey.random()
        qkdNode = qkdSwitch(
          qkdKey,
          MemoryQkdProvider.new(store, $PeerId.init(qkdKey).get(), rng()),
          [Mounted.Qkd, Mounted.Hfs, Mounted.Classic],
        )
        hfsNode = SwitchBuilder
          .new()
          .withRng(rng())
          .withNoiseHFS()
          .withAddress(TcpWildcardAddress)
          .withTcpTransport()
          .withMplex()
          .build()
        (dialer, listener) =
          if qkdDials:
            (qkdNode, hfsNode)
          else:
            (hfsNode, qkdNode)
      listener.mount(TestProto.new())
      await listener.start()
      await dialer.start()

      check (await dialer.securedWith(listener)) == NoiseHFSCodec
      check store.len == 0 # no QKD key is spent on a NoiseHFS session

      await allFuturesRaising(listener.stop(), dialer.stop())
