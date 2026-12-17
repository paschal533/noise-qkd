# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) Status Research & Development GmbH
# Copyright (c) 2026 Paschal Okwuosa

## NoiseQKD: NoiseHFS with a QKD key mixed in. Experimental and unreviewed.
##
## Implements `Noise_XXhfs_25519+MLKEM768+QKD014_ChaChaPoly_SHA256`:
##
##   -> e, e1
##   <- e, ee, ekem1, s, es
##   -> s, se
##   -> qkem
##
## The first three messages are the NoiseHFS ones. In the fourth, which the
## initiator sends without waiting for an answer to the third, the `qkem`
## token carries the ID of a key the initiator obtained from its QKD key
## manager through the ETSI GS QKD 014 API (`crypto/qkd014.nim`). The
## responder, which by then knows who the initiator is, asks its own key
## manager for the key with that ID, and both sides mix it into the
## chaining key. The transport keys then depend on X25519, on ML-KEM-768 and
## on the QKD key, so the session stays confidential while any one of the
## three is unbroken.
##
## This module is a copy of `noisehfs.nim` with the `qkem` token added, not
## a refactoring of it, so that NoiseHFS itself is untouched. See
## `NOISE_QKD_SPEC.md` for the wire format and for what the QKD key does and
## does not protect.

{.push raises: [].}

import chronos, results, chronicles
import libp2p/protocodec
import nimcrypto/utils
import libp2p/stream/connection
import libp2p/peerid
import libp2p/utils/[opt, bytesview, redact]
import stew/[byteutils, endians2]
import libp2p/crypto/[crypto, chacha20poly1305, curve25519, mlkem768]
import libp2p/protocols/secure/[secure, noisecommon]
import ./[qkd014, noiseqkdlimit]

export NoiseHandshakeError, QkdLookupLimit

logScope:
  topics = "libp2p noiseqkd"

const
  # Working names. Neither is registered or specified anywhere outside
  # NOISE_QKD_SPEC.md, and both may change.
  NoiseQKDCodec* = ProtoCodec("/noise-mlkem768-qkd-hfs/0.1.0")
    ## Protocol id of Noise XXhfs with a QKD key.

  ProtocolXXHFSQKDName* = "Noise_XXhfs_25519+MLKEM768+QKD014_ChaChaPoly_SHA256"

  QkdProviderTimeout* = 10.seconds
    ## Default limit on one call to the key provider. It has to stay well
    ## under `HandshakeTimeout`: the connection's own timeout only bounds
    ## reads from the peer, not a key manager that stops answering.

  MaxSaeIdLen = 255 # the SAE ID length is one byte on the wire
  # qkem plaintext: [1 B] SAE ID length, the SAE ID, [16 B] key ID.
  MinQkemLen = 1 + 1 + QkdKeyIdLen + ChaChaPolyTag.len
  MaxQkemLen = 1 + MaxSaeIdLen + QkdKeyIdLen + ChaChaPolyTag.len

type
  HandshakeStateQKD = object
    ss: SymmetricState
    s: noisecommon.KeyPair # local static DH keypair
    e: noisecommon.KeyPair # local ephemeral DH keypair
    rs: Curve25519Key # remote static DH public key
    re: Curve25519Key # remote ephemeral DH public key
    e1: MLKEM768KeyPair # local ephemeral KEM keypair
    re1: MLKEM768PublicKeyBytes # remote ephemeral KEM public key
    # The KEM shared secret, between (de)capsulation and `mixKey`. It lives
    # here so that the `burnMem(hs)` on every exit path covers it too.
    kemSecret: MLKEM768SharedSecret
    # The QKD key, between the key provider's answer and `mixKey`. Here for
    # the same reason as `kemSecret`.
    qkdKey: QkdKey

  OutboundResult = object
    res: HandshakeResult
    # The responder, authenticated from message B before any key was asked
    # for. Passed on so that the payload is not verified a second time.
    remoteIdentity: RemoteIdentity

  InboundResult = object
    res: HandshakeResult
    # The initiator, authenticated from message C before any key was asked
    # for, and the same peer as the SAE ID in `qkem`.
    remoteIdentity: RemoteIdentity
    # The key lookup this handshake was charged for: where it came from and
    # when. `handshake` gives it back if the handshake completes.
    lookupFrom: string
    lookupAt: Moment

  NoiseQKD* = ref object of Secure
    rng: Rng
    localPrivateKey: PrivateKey
    localPublicKey: seq[byte]
    localSaeId: string # this node's SAE ID: its peer ID in string form
    noiseKeys: noisecommon.KeyPair
    commonPrologue: seq[byte]
    muxers: seq[ProtoCodec]
    provider: QkdKeyProvider
    providerTimeout: Duration
    lookups: QkdLookupLimiter # key lookups made as a responder, by source

  NoiseQKDHandshakeError* = object of NoiseHandshakeError
    ## A malformed handshake message, a key provider that did not deliver,
    ## or a source that has used up its key lookups. Failures of the peer
    ## authentication shared with `/noise` raise `NoiseHandshakeError`, and
    ## among them is a `qkem` token whose SAE ID is not the peer that signed
    ## the handshake.

redactType(HandshakeStateQKD, exported = false)
redactType(OutboundResult, exported = false)
redactType(InboundResult, exported = false)
redactType(NoiseQKD)

proc init(_: type[HandshakeStateQKD]): HandshakeStateQKD =
  HandshakeStateQKD(ss: SymmetricState.init(ProtocolXXHFSQKDName))

proc issueKey(
    p: NoiseQKD, peerSaeId: string
): Future[QkdIssuedKey] {.async: (raises: [CancelledError, NoiseQKDHandshakeError]).} =
  ## `getKey`, bounded in time. Every way of not getting a key ends the
  ## handshake: there is no continuing without one.
  try:
    return await p.provider.getKey(peerSaeId).wait(p.providerTimeout)
  except AsyncTimeoutError:
    raise (ref NoiseQKDHandshakeError)(msg: "NoiseQKD qkem, key provider timed out")
  except QkdError as e:
    raise (ref NoiseQKDHandshakeError)(
      msg: "NoiseQKD qkem, key provider failed: " & e.msg, parent: e
    )

proc collectKey(
    p: NoiseQKD, peerSaeId: string, id: QkdKeyId
): Future[QkdKey] {.async: (raises: [CancelledError, NoiseQKDHandshakeError]).} =
  ## `getKeyWithId`, with the same rules as `issueKey`.
  try:
    return await p.provider.getKeyWithId(peerSaeId, id).wait(p.providerTimeout)
  except AsyncTimeoutError:
    raise (ref NoiseQKDHandshakeError)(msg: "NoiseQKD qkem, key provider timed out")
  except QkdError as e:
    raise (ref NoiseQKDHandshakeError)(
      msg: "NoiseQKD qkem, key provider failed: " & e.msg, parent: e
    )

proc handshakeXXHFSQKDOutbound(
    p: NoiseQKD, conn: RawConn, p2pSecret: seq[byte], responderId: PeerId
): Future[OutboundResult] {.async: (raises: [CancelledError, LPStreamError]).} =
  var hs = HandshakeStateQKD.init()

  try:
    hs.ss.mixHash(p.commonPrologue)
    hs.s = p.noiseKeys

    block: # -> e, e1
      hs.e = genKeyPair(p.rng)
      hs.ss.mixHash(hs.e.publicKey)

      mlkem768.generateKeyPair(hs.e1)
      hs.ss.mixHash(hs.e1.publicKey)

      let hbytes = hs.ss.encryptAndHash([])
      conn.sendHSMessage(hs.e.publicKey.getBytes, @(hs.e1.publicKey), hbytes)

    var remoteP2psecret: seq[byte]
    block: # <- e, ee, ekem1, s, es
      var msg = BytesView.init(await conn.receiveHSMessage())

      if msg.len < Curve25519Key.len:
        raise (ref NoiseQKDHandshakeError)(msg: "NoiseQKD e, expected more data")
      hs.re[0 .. Curve25519Key.high] = msg.toOpenArray(0, Curve25519Key.high)
      hs.ss.mixHash(hs.re)
      msg.consume(Curve25519Key.len)

      hs.ss.mixKeyDh(hs.e.privateKey, hs.re) # ee

      let ekem1Len = MLKEM768CiphertextLen + ChaChaPolyTag.len
      if msg.len < ekem1Len:
        raise (ref NoiseQKDHandshakeError)(msg: "NoiseQKD ekem1, expected more data")
      let ciphertext = hs.ss.decryptAndHash(msg.toOpenArray(0, ekem1Len - 1))
      msg.consume(ekem1Len)

      # Not reachable while `ekem1Len` is what sizes `ciphertext`; kept so a
      # wrong length can never reach the C call.
      mlkem768.decapsulate(ciphertext, hs.e1, hs.kemSecret).isOkOr:
        raise
          (ref NoiseQKDHandshakeError)(msg: "NoiseQKD ekem1, invalid ciphertext length")
      hs.ss.mixKey(hs.kemSecret.bytes) # after decrypt, mirroring the sender's order
      burnMem(hs.kemSecret)

      let rsLen =
        if hs.ss.hasKey:
          Curve25519Key.len + ChaChaPolyTag.len
        else:
          Curve25519Key.len
      if msg.len < rsLen:
        raise (ref NoiseQKDHandshakeError)(msg: "NoiseQKD s, expected more data")
      hs.rs[0 .. Curve25519Key.high] =
        hs.ss.decryptAndHash(msg.toOpenArray(0, rsLen - 1))
      msg.consume(rsLen)

      hs.ss.mixKeyDh(hs.e.privateKey, hs.rs) # es (initiator)

      remoteP2psecret = hs.ss.decryptAndHash(msg.data())

    # Message B carries the responder's signed identity. It is checked here,
    # as `/noise` does, and not after the handshake as in NoiseHFS, so that a
    # key is asked for only once the peer is known to be the one dialled.
    # Otherwise whoever answers a dial would cost the initiator one key.
    let remoteIdentity =
      authenticateRemote(remoteP2psecret, hs.rs, Opt.some(responderId), true)

    block: # -> s, se
      let sbytes = hs.ss.encryptAndHash(hs.s.publicKey)
      hs.ss.mixKeyDh(hs.s.privateKey, hs.re) # se (initiator)

      # This side's signed identity, as in NoiseHFS. It goes out before the
      # key does, so that the responder knows who is asking before it turns
      # to its key manager.
      let hbytes = hs.ss.encryptAndHash(p2pSecret)
      conn.sendHSMessage(sbytes, hbytes)

    block: # -> qkem
      var issued = await p.issueKey($responderId)
      hs.qkdKey = issued.key
      burnMem(issued.key)

      var qkem = newSeqOfCap[byte](1 + p.localSaeId.len + QkdKeyIdLen)
      qkem.add(byte(p.localSaeId.len))
      qkem.add(p.localSaeId.toBytes())
      qkem.add(issued.id)
      let qkemBytes = hs.ss.encryptAndHash(qkem)
      hs.ss.mixKey(hs.qkdKey.bytes) # after encrypt, same rule as ekem1
      burnMem(hs.qkdKey)

      # An empty payload: its tag is the first thing made under a key that
      # includes the QKD key, and is what tells the responder both sides
      # hold the same one.
      let confirmation = hs.ss.encryptAndHash([])

      conn.sendHSMessage(qkemBytes, confirmation)

    return OutboundResult(
      res: hs.ss.toHandshakeResult(remoteP2psecret, hs.rs),
      remoteIdentity: remoteIdentity,
    )
  finally:
    burnMem(hs)

proc handshakeXXHFSQKDInbound(
    p: NoiseQKD, conn: RawConn, p2pSecret: seq[byte]
): Future[InboundResult] {.async: (raises: [CancelledError, LPStreamError]).} =
  var hs = HandshakeStateQKD.init()

  try:
    hs.ss.mixHash(p.commonPrologue)
    hs.s = p.noiseKeys

    block: # <- e, e1
      var msg = BytesView.init(await conn.receiveHSMessage())

      if msg.len < Curve25519Key.len:
        raise (ref NoiseQKDHandshakeError)(msg: "NoiseQKD e, expected more data")
      hs.re[0 .. Curve25519Key.high] = msg.toOpenArray(0, Curve25519Key.high)
      hs.ss.mixHash(hs.re)
      msg.consume(Curve25519Key.len)

      if msg.len < MLKEM768PublicKeyLen:
        raise (ref NoiseQKDHandshakeError)(msg: "NoiseQKD e1, expected more data")
      hs.re1[0 .. MLKEM768PublicKeyLen - 1] =
        msg.toOpenArray(0, MLKEM768PublicKeyLen - 1)
      hs.ss.mixHash(hs.re1)
      msg.consume(MLKEM768PublicKeyLen)

      # Message A carries no payload (NOISE_QKD_SPEC.md, "Wire format").
      # Anything here would be unauthenticated plaintext that nothing reads,
      # so it is refused rather than accepted and ignored.
      if msg.len != 0:
        raise
          (ref NoiseQKDHandshakeError)(msg: "NoiseQKD message A, unexpected payload")
      discard hs.ss.decryptAndHash(msg.data())

    block: # -> e, ee, ekem1, s, es
      hs.e = genKeyPair(p.rng)
      hs.ss.mixHash(hs.e.publicKey)
      let ebytes = hs.e.publicKey.getBytes

      hs.ss.mixKeyDh(hs.e.privateKey, hs.re) # ee

      var kemCiphertext: MLKEM768CiphertextBytes
      mlkem768.encapsulate(hs.re1, kemCiphertext, hs.kemSecret).isOkOr:
        raise (ref NoiseQKDHandshakeError)(msg: "NoiseQKD ekem1, invalid remote e1")
      let ekem1bytes = hs.ss.encryptAndHash(kemCiphertext)
      hs.ss.mixKey(hs.kemSecret.bytes) # after encrypt, per the wire spec
      burnMem(hs.kemSecret)

      let sbytes = hs.ss.encryptAndHash(hs.s.publicKey)
      hs.ss.mixKeyDh(hs.s.privateKey, hs.re) # es (responder)
      let hbytes = hs.ss.encryptAndHash(p2pSecret)

      conn.sendHSMessage(ebytes, ekem1bytes, sbytes, hbytes)

    var
      remoteP2psecret: seq[byte]
      remoteIdentity: RemoteIdentity
      lookupFrom: string
      lookupAt: Moment
    block: # <- s, se
      var msg = BytesView.init(await conn.receiveHSMessage())
      let rsLen =
        if hs.ss.hasKey:
          Curve25519Key.len + ChaChaPolyTag.len
        else:
          Curve25519Key.len
      if msg.len < rsLen:
        raise (ref NoiseQKDHandshakeError)(msg: "NoiseQKD s, expected more data")
      hs.rs[0 .. Curve25519Key.high] =
        hs.ss.decryptAndHash(msg.toOpenArray(0, rsLen - 1))
      msg.consume(rsLen)

      hs.ss.mixKeyDh(hs.e.privateKey, hs.rs) # se (responder)

      remoteP2psecret = hs.ss.decryptAndHash(msg.data())

    block: # <- qkem
      let msg = await conn.receiveHSMessage()

      # The message is the token and the tag of an empty payload, so its
      # length gives the token's.
      if msg.len < MinQkemLen + ChaChaPolyTag.len:
        raise (ref NoiseQKDHandshakeError)(msg: "NoiseQKD qkem, expected more data")
      if msg.len > MaxQkemLen + ChaChaPolyTag.len:
        raise (ref NoiseQKDHandshakeError)(msg: "NoiseQKD qkem, invalid length")
      let
        qkemLen = msg.len - ChaChaPolyTag.len
        qkem = hs.ss.decryptAndHash(msg.toOpenArray(0, qkemLen - 1))

      let saeIdLen = int(qkem[0])
      if saeIdLen == 0 or qkem.len != 1 + saeIdLen + QkdKeyIdLen:
        raise (ref NoiseQKDHandshakeError)(msg: "NoiseQKD qkem, malformed token")
      let initiatorSaeId = string.fromBytes(qkem.toOpenArray(1, saeIdLen))
      var keyId: QkdKeyId
      keyId[0 .. keyId.high] = qkem.toOpenArray(1 + saeIdLen, qkem.high)

      # The SAE ID selects whose keys are asked for. It has to be the peer
      # that signed message C, and that is settled before the key manager
      # hears of it: a peer cannot have keys looked up in another's name.
      let claimed = PeerId.init(initiatorSaeId).valueOr:
        raise
          (ref NoiseQKDHandshakeError)(msg: "NoiseQKD qkem, SAE ID is not a peer id")
      if $claimed != initiatorSaeId:
        raise
          (ref NoiseQKDHandshakeError)(msg: "NoiseQKD qkem, SAE ID is not a peer id")
      remoteIdentity =
        authenticateRemote(remoteP2psecret, hs.rs, Opt.some(claimed), false)

      # Peer ids cost nothing to make, so an authenticated peer can still
      # name keys that do not exist. The lookup is charged to the address it
      # came from before the key manager is asked.
      lookupFrom = lookupSource(conn.observedAddr)
      lookupAt = Moment.now()
      if not p.lookups.charge(lookupFrom, lookupAt):
        raise (ref NoiseQKDHandshakeError)(
          msg: "NoiseQKD qkem, too many failed key lookups from this address"
        )

      hs.qkdKey = await p.collectKey(initiatorSaeId, keyId)
      hs.ss.mixKey(hs.qkdKey.bytes) # after decrypt, mirroring the sender's order
      burnMem(hs.qkdKey)

      # A key that differs from the initiator's fails here, on the tag.
      discard hs.ss.decryptAndHash(msg.toOpenArray(qkemLen, msg.high))

    return InboundResult(
      res: hs.ss.toHandshakeResult(remoteP2psecret, hs.rs),
      remoteIdentity: remoteIdentity,
      lookupFrom: lookupFrom,
      lookupAt: lookupAt,
    )
  finally:
    burnMem(hs)

method handshake*(
    p: NoiseQKD, conn: RawConn, initiator: bool, peerId: Opt[PeerId]
): Future[SecureConn] {.async: (raises: [CancelledError, LPStreamError]).} =
  trace "NoiseQKD handshake started", conn, initiator

  # The initiator asks its key manager for a key shared with one named SAE,
  # so it has to know who it is dialling. Checked before anything is sent.
  var responderId: PeerId
  if initiator:
    responderId = peerId.valueOr:
      raise (ref NoiseQKDHandshakeError)(
        msg: "NoiseQKD needs the peer id of the peer being dialled"
      )

  let timeout = conn.timeout
  conn.timeout = HandshakeTimeout
  defer:
    # The connection belongs to the caller: give it back with its own
    # timeout whether the handshake succeeded, failed or was cancelled.
    conn.timeout = timeout

  let payload = encodeHandshakePayload(
    p.localPrivateKey, p.localPublicKey, p.noiseKeys.publicKey, p.muxers
  )

  var
    handshakeRes: HandshakeResult
    lookupFrom: string
    lookupAt: Moment
    authenticatedRemote = Opt.none(RemoteIdentity)
  if initiator:
    var outbound = await handshakeXXHFSQKDOutbound(p, conn, payload, responderId)
    handshakeRes = outbound.res
    authenticatedRemote = Opt.some(outbound.remoteIdentity)
    burnMem(outbound.res)
  else:
    var inbound = await handshakeXXHFSQKDInbound(p, conn, payload)
    handshakeRes = inbound.res
    authenticatedRemote = Opt.some(inbound.remoteIdentity)
    lookupFrom = inbound.lookupFrom
    lookupAt = inbound.lookupAt
    burnMem(inbound.res)

  let secure = newNoiseConnection(
    conn, handshakeRes, initiator, peerId, p.muxers, authenticatedRemote
  )

  if not initiator:
    # The key went to the peer it was issued for: the lookup does not count.
    p.lookups.refund(lookupFrom, lookupAt)

  trace "NoiseQKD handshake completed", initiator, peerId = secure.peerId

  return secure

proc newNoiseQKD(
    rng: Rng,
    privateKey: PrivateKey,
    provider: QkdKeyProvider,
    commonPrologue: seq[byte],
    muxers: seq[ProtoCodec],
    providerTimeout: Duration,
    lookupLimit: QkdLookupLimit,
): NoiseQKD =
  # Not generic on purpose: `Secure.new` logs through Chronicles, and
  # instantiating it from the generic `new` below would resolve the log
  # stream in the caller's module instead of this one.
  doAssert not provider.isNil, "NoiseQKD needs a key provider"
  let
    publicKey = privateKey.getPublicKey().expect("Expected valid Private Key")
    pkBytes = publicKey.getBytes().expect("Couldn't get public Key bytes")
    localSaeId = $PeerId.init(publicKey).expect("Couldn't derive the local peer id")
  doAssert localSaeId.len in 1 .. MaxSaeIdLen, "peer id does not fit an SAE ID"

  let noiseQKD = NoiseQKD.new(NoiseQKDCodec)
  noiseQKD.rng = rng
  noiseQKD.localPrivateKey = privateKey
  noiseQKD.localPublicKey = pkBytes
  noiseQKD.localSaeId = localSaeId
  noiseQKD.provider = provider
  noiseQKD.providerTimeout = providerTimeout
  noiseQKD.lookups = QkdLookupLimiter.new(lookupLimit)
  noiseQKD.noiseKeys = genKeyPair(rng)
  noiseQKD.commonPrologue = commonPrologue
  noiseQKD.muxers = muxers
  noiseQKD

proc new*(
    T: typedesc[NoiseQKD],
    rng: Rng,
    privateKey: PrivateKey,
    provider: QkdKeyProvider,
    commonPrologue: seq[byte] = @[],
    muxers: seq[ProtoCodec] = @[],
    providerTimeout: Duration = QkdProviderTimeout,
    lookupLimit: QkdLookupLimit = QkdLookupLimit(),
): T =
  ## `provider` is where this node gets its QKD keys. Its SAE ID is the peer
  ## id of `privateKey`, in string form. `lookupLimit` bounds the key lookups
  ## this node makes, as a responder, for one address without a handshake
  ## completing: see `noiseqkdlimit`.
  newNoiseQKD(
    rng, privateKey, provider, commonPrologue, muxers, providerTimeout, lookupLimit
  )
