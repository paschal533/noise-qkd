# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) 2026 Paschal Okwuosa

## A key manager for the QKD provider tests: an HTTP server that gives one
## configured answer.

import std/[base64, json]
import chronos, chronos/apps/http/[httpserver, shttpserver]
import stew/byteutils
import noise_qkd/qkd014
import ./tools/crypto

const
  # The key ID that ETSI GS QKD 014 uses as its example (clause 6.3).
  EtsiUuid* = "550e8400-e29b-41d4-a716-446655440000"
  EtsiId*: QkdKeyId = [
    0x55'u8, 0x0e, 0x84, 0x00, 0xe2, 0x9b, 0x41, 0xd4, 0xa7, 0x16, 0x44, 0x66, 0x55,
    0x44, 0x00, 0x00,
  ]
  NotFound* = "one or more keys specified are not found on KME"

type CannedKme* = ref object
  ## An HTTP server that answers every request with one configured response
  ## and remembers the last request it got.
  server: HttpServerRef
  secure: bool
  status*: HttpCode
  response*: string
  lastMethod*: HttpMethod
  lastRawPath*: string
  lastBody*: string
  lastRemote*: string ## The address the last request came from: one per connection.

proc keyBytes*(): seq[byte] =
  ## A recognisable 32-byte key: 0, 1, 2, ...
  for i in 0 ..< QkdKeyLen:
    result.add(byte(i))

proc container*(keyId: string, key: openArray[byte]): string =
  $(%*{"keys": [{"key_ID": keyId, "key": base64.encode(key)}]})

proc start*(T: typedesc[CannedKme], secure = false, idleTimeout = 10.seconds): T =
  ## With `secure`, the server speaks HTTPS with a certificate nobody signed.
  ## It does not ask its clients for one: chronos's TLS server cannot. The
  ## server keeps a connection open after a response, unless the client asks
  ## it to close, and closes one that has sent no request for `idleTimeout`.
  let kme = T(status: Http200, secure: secure)

  proc process(
      r: RequestFence
  ): Future[HttpResponseRef] {.async: (raises: [CancelledError]).} =
    if r.isErr():
      return defaultResponse()
    let request = r.get()
    try:
      kme.lastMethod = request.meth
      kme.lastRawPath = request.rawPath
      kme.lastRemote = $request.remote().get(TransportAddress())
      kme.lastBody = string.fromBytes(await request.getBody())
      return await request.respond(kme.status, kme.response)
    except HttpError as exc:
      return defaultResponse(exc)

  if secure:
    let (key, certificate) = tlsCertGenerator()
    kme.server = SecureHttpServerRef
      .new(
        initTAddress("127.0.0.1:0"),
        process,
        key,
        certificate,
        socketFlags = {ServerFlags.ReuseAddr},
        serverFlags = {HttpServerFlags.Http11Pipeline},
        httpHeadersTimeout = idleTimeout,
      )
      .get()
  else:
    kme.server = HttpServerRef
      .new(
        initTAddress("127.0.0.1:0"),
        process,
        socketFlags = {ServerFlags.ReuseAddr},
        serverFlags = {HttpServerFlags.Http11Pipeline},
        httpHeadersTimeout = idleTimeout,
      )
      .get()
  kme.server.start()
  kme

proc url*(kme: CannedKme): string =
  (if kme.secure: "https://" else: "http://") & $kme.server.instance.localAddress()

proc stop*(kme: CannedKme) {.async.} =
  await kme.server.stop()
  await kme.server.closeWait()

proc errorOf*[T](fut: Future[T]): Future[string] {.async.} =
  ## The message of the `QkdError` that `fut` fails with.
  try:
    discard await fut
    return "no error"
  except QkdError as e:
    return e.msg
