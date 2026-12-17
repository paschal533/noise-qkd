# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) 2026 Paschal Okwuosa

{.used.}

import std/strutils
import chronos, chronos/apps/http/httpserver
import chronos/streams/tlsstream
import noise_qkd/[qkd014, qkd014_tls]
import ./tools/[unittest, crypto]
import ./qkd014_kme

const NoVerify = {TLSFlags.NoVerifyHost, TLSFlags.NoVerifyServerName}

proc clientTls(flags: set[TLSFlags] = {}, keepAlive = DefaultKeepAlive): QkdTlsConfig =
  ## A client certificate of this SAE's own making.
  let (key, certificate) = tlsCertGenerator()
  QkdTlsConfig(
    certificate: certificate, privateKey: key, flags: flags, keepAlive: keepAlive
  )

proc fetchTwice(
    kme: CannedKme, provider: HttpQkdProvider, pause = ZeroDuration
): Future[tuple[first, second: string]] {.async.} =
  ## Fetches two keys, `pause` apart, and returns the address the key manager
  ## saw each request come from. Two requests on one connection come from
  ## one address.
  kme.response = container(EtsiUuid, keyBytes())
  check (await provider.getKey("bob")).id == EtsiId
  let first = kme.lastRemote
  await sleepAsync(pause)
  check (await provider.getKeyWithId("alice", EtsiId)).bytes == keyBytes()
  return (first, kme.lastRemote)

suite "QKD key provider: TLS client certificate":
  teardown:
    checkTrackers()

  asyncTest "https: a key is fetched with a client certificate configured":
    let kme = CannedKme.start(secure = true)
    kme.response = container(EtsiUuid, keyBytes())

    let
      provider = HttpQkdProvider.new(kme.url, clientTls(NoVerify))
      first = await provider.getKey("bob")
      second = await provider.getKeyWithId("alice", EtsiId)

    check:
      first.id == EtsiId
      first.key.bytes == keyBytes()
      second.bytes == keyBytes()
      kme.lastMethod == MethodPost

    await provider.close()
    await kme.stop()

  asyncTest "https: a key manager whose certificate is not trusted is refused":
    let kme = CannedKme.start(secure = true)
    kme.response = container(EtsiUuid, keyBytes())

    let
      provider = HttpQkdProvider.new(kme.url, clientTls())
      outcome = await errorOf(provider.getKey("bob"))
    check:
      outcome.startsWith("KME request failed")
      kme.lastRawPath == ""

    await provider.close()
    await kme.stop()

  asyncTest "https: a client certificate is not sent to a plain http address":
    let kme = CannedKme.start()
    kme.response = container(EtsiUuid, keyBytes())

    let
      provider = HttpQkdProvider.new(kme.url, clientTls())
      outcome = await errorOf(provider.getKey("bob"))
    check:
      outcome == "KME request failed: a client certificate needs an https address"
      kme.lastRawPath == ""

    await provider.close()
    await kme.stop()

  asyncTest "https: a second request goes over the connection of the first":
    let
      kme = CannedKme.start(secure = true)
      provider = HttpQkdProvider.new(kme.url, clientTls(NoVerify))
      (first, second) = await kme.fetchTwice(provider)
    check:
      first.len > 0
      first == second

    await provider.close()
    await kme.stop()

  asyncTest "https: with keepAlive zero each request has its own connection":
    let
      kme = CannedKme.start(secure = true)
      provider =
        HttpQkdProvider.new(kme.url, clientTls(NoVerify, keepAlive = ZeroDuration))
      (first, second) = await kme.fetchTwice(provider)
    check first != second

    await provider.close()
    await kme.stop()

  asyncTest "https: a connection idle for longer than keepAlive is not used again":
    let
      kme = CannedKme.start(secure = true)
      provider =
        HttpQkdProvider.new(kme.url, clientTls(NoVerify, keepAlive = 100.milliseconds))
      (first, second) = await kme.fetchTwice(provider, pause = 300.milliseconds)
    check first != second

    await provider.close()
    await kme.stop()

  asyncTest "https: a connection the key manager closed is not used again":
    # The key manager closes an idle connection long before the client would
    # give it up. The second request must notice and open another.
    let
      kme = CannedKme.start(secure = true, idleTimeout = 200.milliseconds)
      provider = HttpQkdProvider.new(kme.url, clientTls(NoVerify))
      (first, second) = await kme.fetchTwice(provider, pause = 1.seconds)
    check first != second

    await provider.close()
    await kme.stop()
