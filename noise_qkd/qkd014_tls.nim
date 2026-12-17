# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) 2026 Paschal Okwuosa

## A TLS client certificate for `HttpQkdProvider`, as ETSI GS QKD 014 clause
## 5.1 asks: the key manager identifies the calling SAE by it.
##
## The chronos HTTP session opens its own TLS connections and cannot be given
## a client certificate or trust anchors. `tlsClientConnections` opens the
## connections in its place and hands them to the session through the hook
## `HttpQkdProvider.new` takes. To do that it fills in a chronos
## `HttpClientConnectionRef` and keeps the session's connection count.
## Those fields are exported by chronos and not documented, so this module is
## the part of the QKD code most likely to need changes when chronos does. It
## is kept apart from `qkd014.nim` for that reason.
##
## A connection is kept after a request and carries the next one, for as long
## as `QkdTlsConfig.keepAlive` says, so that a key fetch does not pay for a
## TLS handshake each time. chronos has a connection pool for this, off
## unless a session asks for it. This module asks for it in its own session
## and, before it uses a kept connection again, checks that the connection
## has not reached its end, which it has once the server closed it. What is
## left is the case every HTTP client has: a server that closes at the moment
## a request is sent. That request fails, and so does the handshake that
## asked for the key.
##
## Run against a test server only, never against a real key manager.

{.push raises: [].}

import std/tables
import chronos, chronos/apps/http/httpclient
import chronos/streams/[asyncstream, tlsstream]
import ./qkd014

const DefaultKeepAlive* = 30.seconds

type QkdTlsConfig* = object
  ## What an SAE needs to reach its key manager over HTTPS and be
  ## identified by it, as ETSI GS QKD 014 clause 5.1 asks.
  certificate*: TLSCertificate ## This SAE's certificate chain.
  privateKey*: TLSPrivateKey ## The key of `certificate`.
  trustAnchors*: TrustAnchorStore
    ## Who may have signed the key manager's certificate. `nil` is the set
    ## of public authorities chronos trusts by default, which a key manager
    ## on a private network will not chain to.
  flags*: set[TLSFlags]
    ## `NoVerifyHost` and `NoVerifyServerName` turn off the check of the
    ## key manager's certificate. For tests.
  keepAlive*: Duration = DefaultKeepAlive
    ## How long a connection may go unused and still carry the next request.
    ## Zero opens a connection for each request. Keep it below the time
    ## after which the key manager closes an idle connection.

proc usable(
    connection: HttpClientConnectionRef, now: Moment, idleTimeout: Duration
): bool =
  ## Whether a connection the session kept can carry another request: it is
  ## not in use, has not been idle too long, and the server has not closed
  ## it. The end of the transport is what shows a server that closed an idle
  ## connection: the TLS streams still count as running then. They are
  ## checked as well, for a connection that failed in the middle of a request.
  connection.state == HttpClientConnectionState.Ready and
    now - connection.timestamp < idleTimeout and not connection.transp.atEof() and
    connection.reader.running() and connection.writer.running()

proc tlsClientConnections*(tls: QkdTlsConfig): HttpConnectionProvider =
  ## Connections whose TLS handshake presents `tls.certificate`, to give to
  ## the HTTP session of an `HttpQkdProvider`. A request to an address that
  ## is not `https` fails.
  ##
  ## In a session with the chronos connection pool turned on, as
  ## `HttpQkdProvider.new(baseUrl, tls)` makes it, a connection is kept after
  ## the response and used again while it is `usable`. In any other session
  ## one connection is opened for each request and closed after the response.
  doAssert not tls.certificate.isNil and not tls.privateKey.isNil,
    "QkdTlsConfig needs a certificate and its private key"
  return proc(
      request: HttpClientRequestRef
  ): Future[HttpClientConnectionRef] {.
      async: (raises: [CancelledError, HttpConnectionError])
  .} =
    let
      session = request.session
      ha = request.address
    if ha.scheme != HttpClientScheme.Secure:
      raiseHttpConnectionError("a client certificate needs an https address")

    let
      now = Moment.now()
      pooled = HttpClientFlag.NewConnectionAlways notin session.flags
    if pooled:
      # A connection that is not usable is left where it is: the session
      # closes it when its idle time is up, or when the session closes.
      for connection in session.connections.getOrDefault(ha.id):
        if connection.usable(now, tls.keepAlive):
          connection.timestamp = now
          connection.flags.incl(HttpClientConnectionFlag.KeepAlive)
          connection.state = HttpClientConnectionState.Acquired
          return connection

    let addresses =
      if ha.addresses.len > 0:
        ha.addresses
      else:
        try:
          resolveTAddress(ha.hostname, Port(ha.port))
        except TransportAddressError as e:
          raiseHttpConnectionError("could not resolve the KME address: " & e.msg)
    if addresses.len == 0:
      raiseHttpConnectionError("the KME address resolves to nothing")

    let transp =
      try:
        await connect(addresses[0], bufferSize = session.connectionBufferSize).wait(
          session.connectTimeout
        )
      except AsyncTimeoutError:
        raiseHttpConnectionError("connecting to the KME timed out")
      except TransportError as e:
        raiseHttpConnectionError("could not connect to the KME: " & e.msg)
    let
      treader = newAsyncStreamReader(transp)
      twriter = newAsyncStreamWriter(transp)

    var
      stream: TLSAsyncStream
      connected = false
    try:
      try:
        stream =
          if tls.trustAnchors.isNil:
            newTLSClientAsyncStream(
              treader,
              twriter,
              ha.hostname,
              bufferSize = session.connectionBufferSize,
              flags = tls.flags,
              certificate = tls.certificate,
              privateKey = tls.privateKey,
            )
          else:
            newTLSClientAsyncStream(
              treader,
              twriter,
              ha.hostname,
              bufferSize = session.connectionBufferSize,
              flags = tls.flags,
              trustAnchors = tls.trustAnchors,
              certificate = tls.certificate,
              privateKey = tls.privateKey,
            )
        await stream.handshake().wait(session.connectTimeout)
      except TLSStreamInitError as e:
        raiseHttpConnectionError(e.msg)
      except AsyncTimeoutError:
        raiseHttpConnectionError("the TLS handshake with the KME timed out")
      except AsyncStreamError as e:
        raiseHttpConnectionError("TLS handshake with the KME failed: " & e.msg)
      connected = true
    finally:
      if not connected:
        var pending: seq[Future[void].Raising([])]
        if not stream.isNil:
          pending.add(stream.reader.closeWait())
          pending.add(stream.writer.closeWait())
        pending.add(treader.closeWait())
        pending.add(twriter.closeWait())
        pending.add(transp.closeWait())
        await noCancel allFutures(pending)

    # What the session does for a connection it opened itself, so that its
    # own release of the connection balances. With the pool on, the session
    # also has to know the connection to keep it and, in the end, close it.
    inc(session.counter)
    inc(session.connectionsCount)
    trackCounter(HttpClientConnectionTrackerName)
    let connection = HttpClientConnectionRef(
      id: session.counter,
      kind: HttpClientScheme.Secure,
      transp: transp,
      treader: treader,
      twriter: twriter,
      tls: stream,
      reader: stream.reader,
      writer: stream.writer,
      state: HttpClientConnectionState.Acquired,
      remoteHostname: ha.id,
      timestamp: now,
    )
    if pooled:
      connection.flags.incl(HttpClientConnectionFlag.KeepAlive)
      session.connections.mgetOrPut(ha.id, default(seq[HttpClientConnectionRef])).add(
        connection
      )
    connection

proc new*(T: typedesc[HttpQkdProvider], baseUrl: string, tls: QkdTlsConfig): T =
  ## A provider that calls the KME at `baseUrl`, an `https` address, and
  ## presents `tls.certificate` to it. Connections are kept between requests
  ## for `tls.keepAlive`.
  if tls.keepAlive <= ZeroDuration:
    return HttpQkdProvider.new(baseUrl, tlsClientConnections(tls))

  # `Http11Pipeline` is how chronos 4.6 has its connection pool turned on. It
  # is deprecated as a name for that, and no request is pipelined here: a
  # connection carries one request at a time.
  {.push warning[Deprecated]: off.}
  let session = HttpSessionRef.new(
    flags = {HttpClientFlag.Http11Pipeline},
    idleTimeout = tls.keepAlive,
    provider = tlsClientConnections(tls),
  )
  {.pop.}
  HttpQkdProvider.new(baseUrl, session)
