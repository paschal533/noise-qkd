# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) 2026 Paschal Okwuosa

## Keys from a QKD key manager, through the ETSI GS QKD 014 key delivery API.
##
## A Secure Application Entity (SAE) asks its Key Management Entity (KME) for
## a key shared with a named peer SAE (`getKey`, ETSI "Get key"), tells the
## peer the key ID, and the peer asks its own KME for the key with that ID
## (`getKeyWithId`, ETSI "Get key with key IDs"). The two KMEs hold the same
## key because a QKD link delivered it to both.
##
## Two providers are here: `MemoryQkdProvider`, where two instances share one
## table in memory, for tests, and `HttpQkdProvider`, which calls a KME over
## HTTP. ETSI GS QKD 014 clause 5.1 requires HTTPS with mutual
## authentication. `HttpQkdProvider` on its own does neither and is for a
## mock key server on the same machine. It can be given the procedure that
## opens its connections, and `qkd014_tls.nim` has one that presents a TLS
## client certificate.
##
## https://www.etsi.org/deliver/etsi_gs/QKD/001_099/014/01.01.01_60/gs_qkd014v010101p.pdf

{.push raises: [].}

import std/[tables, json, uri, base64, strutils]
import chronos, chronos/apps/http/httpclient
import nimcrypto/utils
import stew/byteutils
import libp2p/crypto/rng
import libp2p/utils/redact

const
  QkdKeyIdLen* = 16 ## A key ID is a UUID: 16 bytes in network order.
  QkdKeyLen* = 32 ## The only key size this module requests or accepts, in bytes.
  QkdKeyBits = QkdKeyLen * 8 # ETSI "size" is in bits (clause 6.2).
  UuidTextLen = 36
  MaxKmeResponseLen* = 8192
    ## The longest response body read from a KME, in bytes. A container of
    ## one 256-bit key is under 200; whatever is longer is refused unread.
  MaxErrorDetailLen = 120 # of a KME's error message, in an exception message
  UuidDashes = [8, 13, 18, 23]

type
  QkdKeyId* = array[QkdKeyIdLen, byte]

  # An object and not an alias of `array[32, byte]`, for the reason given at
  # `MLKEM768SharedSecret`: an alias could not be redacted on its own.
  QkdKey* = object
    bytes*: array[QkdKeyLen, byte]

  QkdIssuedKey* = tuple[id: QkdKeyId, key: QkdKey]

  QkdError* = object of CatchableError

  QkdKeyProvider* = ref object of RootObj
    ## Where a node gets its QKD keys. Both calls consume the key: a key ID
    ## is good for one `getKey` on one side and one `getKeyWithId` on the
    ## other.

  MemoryEntry = object
    masterSaeId: string
    slaveSaeId: string
    key: QkdKey

  QkdMemoryStore* = ref object
    ## The keys two or more `MemoryQkdProvider`s share. It stands in for the
    ## pair of KMEs and the QKD link between them.
    keys: Table[QkdKeyId, MemoryEntry]

  MemoryQkdProvider* = ref object of QkdKeyProvider
    store: QkdMemoryStore
    saeId: string
    rng: Rng

  HttpQkdProvider* = ref object of QkdKeyProvider
    session: HttpSessionRef
    baseUrl: string
    postGetKey*: bool
      ## Ask for a new key with POST and a JSON body, where the default is
      ## GET with `number` and `size` in the URL. Clause 6.2 allows GET for
      ## exactly this request. A key manager that does not read the URL
      ## parameters of a GET would hand out a key of its own default size,
      ## which is refused here unless that is 256 bits.

redactType(QkdKey)
redactType(MemoryEntry, exported = false)
redactType(QkdMemoryStore)

method getKey*(
    p: QkdKeyProvider, peerSaeId: string
): Future[QkdIssuedKey] {.base, async: (raises: [CancelledError, QkdError]).} =
  ## A fresh key shared with `peerSaeId`, and the ID the peer needs to ask
  ## for the same key. ETSI "Get key"; the caller is the master SAE.
  raiseAssert("[QkdKeyProvider.getKey] abstract method not implemented!")

method getKeyWithId*(
    p: QkdKeyProvider, peerSaeId: string, id: QkdKeyId
): Future[QkdKey] {.base, async: (raises: [CancelledError, QkdError]).} =
  ## The key that `peerSaeId` obtained with `getKey` and named `id`. ETSI
  ## "Get key with key IDs"; the caller is the slave SAE.
  raiseAssert("[QkdKeyProvider.getKeyWithId] abstract method not implemented!")

# Key IDs as text

func toUuid*(id: QkdKeyId): string =
  ## The 8-4-4-4-12 lowercase hexadecimal form ETSI GS QKD 014 uses on the wire.
  const Hex = "0123456789abcdef"
  result = newStringOfCap(UuidTextLen)
  for i, b in id:
    if result.len in UuidDashes:
      result.add('-')
    result.add(Hex[b shr 4])
    result.add(Hex[b and 0x0f])

func parseUuid*(text: string): Opt[QkdKeyId] =
  ## The reverse of `toUuid`. Upper case digits are accepted; anything else
  ## that is not exactly the 8-4-4-4-12 form is not.
  if text.len != UuidTextLen:
    return Opt.none(QkdKeyId)
  var
    id: QkdKeyId
    nibbles = 0
  for i, c in text:
    if i in UuidDashes:
      if c != '-':
        return Opt.none(QkdKeyId)
      continue
    let digit =
      case c
      of '0' .. '9':
        ord(c) - ord('0')
      of 'a' .. 'f':
        ord(c) - ord('a') + 10
      of 'A' .. 'F':
        ord(c) - ord('A') + 10
      else:
        return Opt.none(QkdKeyId)
    id[nibbles div 2] = (id[nibbles div 2] shl 4) or byte(digit)
    inc nibbles
  Opt.some(id)

# In-memory provider

proc new*(T: typedesc[QkdMemoryStore]): T =
  T()

func len*(store: QkdMemoryStore): int =
  ## How many keys have been handed out by `getKey` and not yet collected.
  store.keys.len

func contains*(store: QkdMemoryStore, id: QkdKeyId): bool =
  id in store.keys

proc new*(
    T: typedesc[MemoryQkdProvider], store: QkdMemoryStore, saeId: string, rng: Rng
): T =
  ## The provider of the node whose SAE ID is `saeId`. Providers that are to
  ## agree on keys are given the same `store`.
  doAssert not store.isNil, "QkdMemoryStore is nil"
  T(store: store, saeId: saeId, rng: rng)

method getKey*(
    p: MemoryQkdProvider, peerSaeId: string
): Future[QkdIssuedKey] {.async: (raises: [CancelledError, QkdError]).} =
  var issued: QkdIssuedKey
  p.rng.generate(issued.id)
  p.rng.generate(issued.key.bytes)
  if issued.id in p.store.keys:
    burnMem(issued.key)
    raise (ref QkdError)(msg: "key ID collision")
  p.store.keys[issued.id] =
    MemoryEntry(masterSaeId: p.saeId, slaveSaeId: peerSaeId, key: issued.key)
  issued

method getKeyWithId*(
    p: MemoryQkdProvider, peerSaeId: string, id: QkdKeyId
): Future[QkdKey] {.async: (raises: [CancelledError, QkdError]).} =
  var
    key: QkdKey
    found = false
    allowed = false
  p.store.keys.withValue(id, entry):
    found = true
    # What ETSI GS QKD 014 clause 5.4 asks of a KME: only the slave SAE the
    # master named may collect the key. A refused request leaves the key in
    # place for the SAE it belongs to.
    allowed = entry.masterSaeId == peerSaeId and entry.slaveSaeId == p.saeId
    if allowed:
      key = entry.key
      burnMem(entry.key) # in place: `del` would leave it in the table's storage
  if not found:
    raise (ref QkdError)(msg: "no key with this ID")
  if not allowed:
    raise (ref QkdError)(msg: "key belongs to another pair of SAEs")
  p.store.keys.del(id)
  key

# HTTP provider

proc new*(T: typedesc[HttpQkdProvider], baseUrl: string, session: HttpSessionRef): T =
  ## A provider that sends its requests to the KME at `baseUrl` through
  ## `session`. The caller makes the session, which lets it set what the
  ## chronos HTTP client offers, and `close` closes it.
  doAssert not session.isNil, "HttpSessionRef is nil"
  var url = baseUrl
  url.removeSuffix('/')
  T(session: session, baseUrl: url)

proc new*(
    T: typedesc[HttpQkdProvider],
    baseUrl: string,
    connections: HttpConnectionProvider = nil,
): T =
  ## A provider that calls the KME at `baseUrl`, such as
  ## `http://127.0.0.1:9101`. See the module documentation for why, as it
  ## stands, this must not be pointed at anything but a local mock.
  ##
  ## `connections` opens the connection for each request in place of the
  ## chronos HTTP client, which is how a caller adds what that client cannot
  ## do, such as a TLS client certificate. `nil` leaves it to chronos.
  T.new(baseUrl, HttpSessionRef.new(provider = connections))

proc close*(p: HttpQkdProvider) {.async: (raises: []).} =
  await p.session.closeWait()

proc keysAddress(
    p: HttpQkdProvider, peerSaeId, call: string
): HttpAddress {.raises: [QkdError].} =
  # Clauses 5.3 and 5.4: the SAE ID in the path is URL-encoded.
  let url =
    p.baseUrl & "/api/v1/keys/" & encodeUrl(peerSaeId, usePlus = false) & "/" & call
  getHttpAddress(url).valueOr:
    raise (ref QkdError)(msg: "invalid KME address: " & $error)

proc burnString(s: var string) =
  ## Wipes the characters of `s`. nimcrypto's `burnMem` has no overload for
  ## strings: given one it clears the reference and leaves the text.
  if s.len > 0:
    burnMem(addr s[0], s.len)

proc printable(text: string): string =
  ## `text` as it may go into an error message and from there into a log:
  ## cut to `MaxErrorDetailLen`, with nothing but printable ASCII in it.
  for c in text:
    if result.len == MaxErrorDetailLen:
      break
    result.add(if c in {' ' .. '~'}: c else: '?')

proc errorMessage(body: openArray[byte]): string =
  ## The `message` of an ETSI Error object (clause 6.5), if the body is one.
  try:
    let node = parseJson(string.fromBytes(body))
    if node.kind == JObject and node.hasKey("message") and
        node["message"].kind == JString:
      return printable(node["message"].getStr())
  except CatchableError:
    discard
  ""

proc parseKeyContainer(
    body: sink seq[byte], expectedId: Opt[QkdKeyId]
): QkdIssuedKey {.raises: [QkdError].} =
  ## Reads a Key container (clause 6.3) that must hold exactly one key of
  ## `QkdKeyLen` bytes. The body and what is decoded from it hold the key, so
  ## every copy made here is wiped before returning.
  var
    text = string.fromBytes(body)
    encoded: string
    decoded: string
    issued: QkdIssuedKey
  defer:
    burnMem(body)
    burnString(text)
    burnString(encoded)
    burnString(decoded)
  try:
    # The parsed tree is a third copy of the base64 text that nothing here
    # can wipe: it stays until the garbage collector reuses the memory.
    let node = parseJson(text)
    if node.kind != JObject or not node.hasKey("keys") or node["keys"].kind != JArray or
        node["keys"].len != 1:
      raise (ref QkdError)(msg: "KME response is not a container of one key")
    let entry = node["keys"][0]
    if entry.kind != JObject or not entry.hasKey("key_ID") or not entry.hasKey("key") or
        entry["key_ID"].kind != JString or entry["key"].kind != JString:
      raise (ref QkdError)(msg: "KME response has no key_ID or key")
    issued.id = parseUuid(entry["key_ID"].getStr()).valueOr:
      raise (ref QkdError)(msg: "KME response key_ID is not a UUID")
    encoded = entry["key"].getStr()
    decoded = base64.decode(encoded)
  except QkdError as e:
    raise e
  except CatchableError:
    # No detail on purpose: a JSON or base64 error message may quote the body.
    raise (ref QkdError)(msg: "KME response is not valid JSON or base64")

  if expectedId.isSome and expectedId.get() != issued.id:
    raise (ref QkdError)(msg: "KME returned a key with another ID")
  if decoded.len != QkdKeyLen:
    raise (ref QkdError)(msg: "KME returned a key that is not 32 bytes")
  copyMem(addr issued.key.bytes[0], addr decoded[0], QkdKeyLen)
  issued

proc fetchKey(
    p: HttpQkdProvider, request: HttpClientRequestRef, expectedId: Opt[QkdKeyId]
): Future[QkdIssuedKey] {.async: (raises: [CancelledError, QkdError]).} =
  var response: HttpClientResponseRef
  try:
    response = await request.send()
    # One byte more than is accepted, so that a longer body shows as one.
    var body = await response.getBodyBytes(MaxKmeResponseLen + 1)
    if body.len > MaxKmeResponseLen:
      burnMem(body)
      raise (ref QkdError)(msg: "KME response is too long")
    if response.status != 200:
      let detail = errorMessage(body)
      burnMem(body)
      raise (ref QkdError)(
        msg:
          "KME answered " & $response.status &
          (if detail.len > 0: ": " & detail else: "")
      )
    return parseKeyContainer(move(body), expectedId)
  except HttpError as e:
    raise (ref QkdError)(msg: "KME request failed: " & e.msg, parent: e)
  finally:
    if not response.isNil:
      await response.closeWait()
    await request.closeWait()

method getKey*(
    p: HttpQkdProvider, peerSaeId: string
): Future[QkdIssuedKey] {.async: (raises: [CancelledError, QkdError]).} =
  # Clause 6.2: a request that sets only `number` and `size` may be a GET.
  let request =
    if p.postGetKey:
      HttpClientRequestRef.post(
        p.session,
        p.keysAddress(peerSaeId, "enc_keys"),
        body = $(%*{"number": 1, "size": QkdKeyBits}),
        headers = [("Content-Type", "application/json")],
      )
    else:
      HttpClientRequestRef.get(
        p.session, p.keysAddress(peerSaeId, "enc_keys?number=1&size=" & $QkdKeyBits)
      )
  await p.fetchKey(request, Opt.none(QkdKeyId))

method getKeyWithId*(
    p: HttpQkdProvider, peerSaeId: string, id: QkdKeyId
): Future[QkdKey] {.async: (raises: [CancelledError, QkdError]).} =
  let
    body = $(%*{"key_IDs": [{"key_ID": id.toUuid()}]})
    request = HttpClientRequestRef.post(
      p.session,
      p.keysAddress(peerSaeId, "dec_keys"),
      body = body,
      headers = [("Content-Type", "application/json")],
    )
  var issued = await p.fetchKey(request, Opt.some(id))
  result = issued.key
  burnMem(issued.key)
