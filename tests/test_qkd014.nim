# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) 2026 Paschal Okwuosa

{.used.}

import std/[base64, json, strutils]
import chronos, chronos/apps/http/[httpclient, httpserver]
import libp2p/crypto/crypto
import noise_qkd/qkd014
import ./tools/[unittest, crypto]
import ./qkd014_kme

suite "QKD key provider (ETSI GS QKD 014)":
  teardown:
    checkTrackers()

  test "key IDs are written and read in the UUID form":
    check:
      EtsiId.toUuid() == EtsiUuid
      parseUuid(EtsiUuid) == Opt.some(EtsiId)
      parseUuid("550E8400-E29B-41D4-A716-446655440000") == Opt.some(EtsiId)
      parseUuid("").isNone
      parseUuid(EtsiUuid[0 ..< 35]).isNone
      parseUuid(EtsiUuid & "0").isNone
      parseUuid("550e8400e-29b-41d4-a716-446655440000").isNone # a dash out of place
      parseUuid("550e8400-e29b-41d4-a716-44665544000g").isNone
      parseUuid("550e8400-e29b-41d4-a716-4466554400 0").isNone

  asyncTest "memory: a key is handed out once and collected once":
    let
      store = QkdMemoryStore.new()
      alice = MemoryQkdProvider.new(store, "alice", rng())
      bob = MemoryQkdProvider.new(store, "bob", rng())
      issued = await alice.getKey("bob")
    check:
      store.len == 1
      issued.id in store

    let collected = await bob.getKeyWithId("alice", issued.id)
    check:
      collected.bytes == issued.key.bytes
      store.len == 0
      (await errorOf(bob.getKeyWithId("alice", issued.id))) == "no key with this ID"

  asyncTest "memory: two keys for the same peer differ":
    let
      store = QkdMemoryStore.new()
      alice = MemoryQkdProvider.new(store, "alice", rng())
      first = await alice.getKey("bob")
      second = await alice.getKey("bob")
    check:
      first.id != second.id
      first.key.bytes != second.key.bytes
      store.len == 2

  asyncTest "memory: only the SAE the key was issued for can collect it":
    let
      store = QkdMemoryStore.new()
      alice = MemoryQkdProvider.new(store, "alice", rng())
      bob = MemoryQkdProvider.new(store, "bob", rng())
      carol = MemoryQkdProvider.new(store, "carol", rng())
      issued = await alice.getKey("bob")
      refused = "key belongs to another pair of SAEs"
    check:
      (await errorOf(carol.getKeyWithId("alice", issued.id))) == refused
      (await errorOf(bob.getKeyWithId("carol", issued.id))) == refused
      (await errorOf(alice.getKeyWithId("bob", issued.id))) == refused
      store.len == 1 # a refused request leaves the key for its owner
      (await bob.getKeyWithId("alice", issued.id)).bytes == issued.key.bytes

  asyncTest "http: getKey sends the ETSI Get key request and reads the container":
    let
      kme = CannedKme.start()
      provider = HttpQkdProvider.new(kme.url & "/")
    kme.response = container(EtsiUuid, keyBytes())

    let issued = await provider.getKey("site A/1")
    check:
      issued.id == EtsiId
      @(issued.key.bytes) == keyBytes()
      kme.lastMethod == MethodGet
      # The SAE ID is URL-encoded, and `size` is in bits.
      kme.lastRawPath == "/api/v1/keys/site%20A%2F1/enc_keys?number=1&size=256"

    await provider.close()
    await kme.stop()

  asyncTest "http: getKeyWithId sends the ETSI Get key with key IDs request":
    let
      kme = CannedKme.start()
      provider = HttpQkdProvider.new(kme.url)
    kme.response = container(EtsiUuid, keyBytes())

    let key = await provider.getKeyWithId("alice", EtsiId)
    check:
      @(key.bytes) == keyBytes()
      kme.lastMethod == MethodPost
      kme.lastRawPath == "/api/v1/keys/alice/dec_keys"
      parseJson(kme.lastBody) == %*{"key_IDs": [{"key_ID": EtsiUuid}]}

    await provider.close()
    await kme.stop()

  asyncTest "http: getKey can ask with POST and a JSON body":
    let
      kme = CannedKme.start()
      provider = HttpQkdProvider.new(kme.url)
    provider.postGetKey = true
    kme.response = container(EtsiUuid, keyBytes())

    let issued = await provider.getKey("site A/1")
    check:
      issued.id == EtsiId
      @(issued.key.bytes) == keyBytes()
      kme.lastMethod == MethodPost
      kme.lastRawPath == "/api/v1/keys/site%20A%2F1/enc_keys"
      parseJson(kme.lastBody) == %*{"number": 1, "size": 256}

    await provider.close()
    await kme.stop()

  asyncTest "http: an error answer is reported with its status and message":
    let
      kme = CannedKme.start()
      provider = HttpQkdProvider.new(kme.url)

    kme.status = Http400
    kme.response = $(%*{"message": NotFound})
    check (await errorOf(provider.getKeyWithId("alice", EtsiId))) ==
      "KME answered 400: " & NotFound

    kme.status = Http503
    kme.response = "not json"
    check (await errorOf(provider.getKey("bob"))) == "KME answered 503"

    kme.status = Http401
    kme.response = $(%*{"message": "not the SAE this key was issued for"})
    check (await errorOf(provider.getKeyWithId("alice", EtsiId))) ==
      "KME answered 401: not the SAE this key was issued for"

    await provider.close()
    await kme.stop()

  asyncTest "http: an error message is cut short and made printable":
    let
      kme = CannedKme.start()
      provider = HttpQkdProvider.new(kme.url)

    kme.status = Http400
    kme.response = $(%*{"message": "line one\nline two\x1b[31m" & repeat('x', 500)})
    let msg = await errorOf(provider.getKey("bob"))
    check:
      msg.startsWith("KME answered 400: line one?line two?[31mxxx")
      msg.len == "KME answered 400: ".len + 120

    await provider.close()
    await kme.stop()

  asyncTest "http: a response longer than the limit is refused":
    let
      kme = CannedKme.start()
      provider = HttpQkdProvider.new(kme.url)
      good = container(EtsiUuid, keyBytes())

    # Spaces after a JSON value are still JSON: the same container, padded.
    kme.response = good & repeat(' ', MaxKmeResponseLen - good.len)
    check @((await provider.getKey("bob")).key.bytes) == keyBytes()

    kme.response = good & repeat(' ', MaxKmeResponseLen - good.len + 1)
    check (await errorOf(provider.getKey("bob"))) == "KME response is too long"

    kme.status = Http503
    kme.response = repeat('x', 1_000_000)
    check (await errorOf(provider.getKey("bob"))) == "KME response is too long"

    # The provider is still usable after a body it did not read to the end.
    kme.status = Http200
    kme.response = good
    check @((await provider.getKey("bob")).key.bytes) == keyBytes()

    await provider.close()
    await kme.stop()

  asyncTest "http: a container that is not exactly one 32-byte key is refused":
    let
      kme = CannedKme.start()
      provider = HttpQkdProvider.new(kme.url)
      otherUuid = "bc490419-7d60-487f-adc1-4ddcc177c139"
      oneKey = %*{"key_ID": EtsiUuid, "key": base64.encode(keyBytes())}

    proc getKeyError(response: string): Future[string] {.async.} =
      kme.response = response
      return await errorOf(provider.getKey("bob"))

    check:
      (await getKeyError(container(EtsiUuid, keyBytes()[0 ..< 31]))) ==
        "KME returned a key that is not 32 bytes"
      (await getKeyError(container(EtsiUuid, keyBytes() & @[0'u8]))) ==
        "KME returned a key that is not 32 bytes"
      (await getKeyError($(%*{"keys": [oneKey, oneKey]}))) ==
        "KME response is not a container of one key"
      (await getKeyError($(%*{"keys": []}))) ==
        "KME response is not a container of one key"
      (await getKeyError($(%*{"keys": [{"key_ID": EtsiUuid}]}))) ==
        "KME response has no key_ID or key"
      (await getKeyError(container("not-a-uuid", keyBytes()))) ==
        "KME response key_ID is not a UUID"
      (await getKeyError("{")) == "KME response is not valid JSON or base64"

    # Get key with key IDs must return the key that was asked for.
    kme.response = container(otherUuid, keyBytes())
    check (await errorOf(provider.getKeyWithId("alice", EtsiId))) ==
      "KME returned a key with another ID"

    await provider.close()
    await kme.stop()

  asyncTest "http: a key server that is not there is an error":
    let kme = CannedKme.start()
    let address = kme.url
    await kme.stop()

    let
      provider = HttpQkdProvider.new(address)
      outcome = await errorOf(provider.getKey("bob"))
    check outcome.startsWith("KME request failed")

    await provider.close()

  asyncTest "http: connections come from the hook the provider was given":
    var asked = 0
    proc refuse(
        request: HttpClientRequestRef
    ): Future[HttpClientConnectionRef] {.
        async: (raises: [CancelledError, HttpConnectionError])
    .} =
      inc asked
      raiseHttpConnectionError("refused by the test hook")

    let
      kme = CannedKme.start()
      provider = HttpQkdProvider.new(kme.url, refuse)
    kme.response = container(EtsiUuid, keyBytes())

    check:
      (await errorOf(provider.getKey("bob"))) ==
        "KME request failed: refused by the test hook"
      asked == 1
      kme.lastRawPath == ""

    await provider.close()
    await kme.stop()

  asyncTest "http: a key is fetched over connections from a hook":
    let
      kme = CannedKme.start()
      provider = HttpQkdProvider.new(kme.url, directProvider())
    kme.response = container(EtsiUuid, keyBytes())

    let issued = await provider.getKey("bob")
    check:
      issued.id == EtsiId
      @(issued.key.bytes) == keyBytes()

    await provider.close()
    await kme.stop()
