# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) 2026 Paschal Okwuosa

{.used.}

import chronos, results
import libp2p/multiaddress
import noise_qkd/noiseqkdlimit
import ./tools/[unittest]

proc source(address: string): string =
  lookupSource(Opt.some(MultiAddress.init(address).tryGet()))

suite "NoiseQKD lookup limit":
  let
    start = Moment.now()
    limit = QkdLookupLimit(failures: 3, window: 10.seconds)

  test "a source gets as many lookups as the limit and no more":
    let limiter = QkdLookupLimiter.new(limit)
    for i in 0 ..< 3:
      check limiter.charge("a", start + i.seconds)
    check not limiter.charge("a", start + 3.seconds)

  test "one source at its limit does not cost another its lookups":
    let limiter = QkdLookupLimiter.new(limit)
    for i in 0 ..< 3:
      check limiter.charge("a", start)
    check:
      not limiter.charge("a", start)
      limiter.charge("b", start)

  test "a lookup stops counting when the window has passed":
    let limiter = QkdLookupLimiter.new(limit)
    for i in 0 ..< 3:
      check limiter.charge("a", start + i.seconds)
    check:
      not limiter.charge("a", start + 9.seconds)
      # the first charge is 10 s old now, the other two are not
      limiter.charge("a", start + 10.seconds)
      not limiter.charge("a", start + 10.seconds)

  test "a refunded lookup does not count":
    let limiter = QkdLookupLimiter.new(limit)
    for i in 0 ..< 20:
      check limiter.charge("a", start + i.milliseconds)
      limiter.refund("a", start + i.milliseconds)
    check limiter.tracked == 0

  test "a refund gives back one lookup, not all of them":
    let limiter = QkdLookupLimiter.new(limit)
    for i in 0 ..< 3:
      check limiter.charge("a", start + i.seconds)
    limiter.refund("a", start + 1.seconds)
    check:
      limiter.charge("a", start + 3.seconds)
      not limiter.charge("a", start + 3.seconds)

  test "a refund nobody was charged for changes nothing":
    let limiter = QkdLookupLimiter.new(limit)
    check limiter.charge("a", start)
    limiter.refund("a", start + 1.seconds)
    limiter.refund("b", start)
    check limiter.tracked == 1

  test "a full table refuses a new source until charges expire":
    let limiter = QkdLookupLimiter.new(limit)
    for i in 0 ..< MaxTrackedSources:
      check limiter.charge("s" & $i, start)
    check:
      limiter.tracked == MaxTrackedSources
      not limiter.charge("new", start + 1.seconds)
      # a source already in the table still has its own allowance
      limiter.charge("s0", start + 1.seconds)
      limiter.charge("new", start + 11.seconds)
      limiter.tracked == 1

  test "the source of a connection is its IPv4 address without the port":
    check:
      source("/ip4/192.0.2.7/tcp/4001") == source("/ip4/192.0.2.7/tcp/9999")
      source("/ip4/192.0.2.7/tcp/4001") != source("/ip4/192.0.2.8/tcp/4001")
      source("/ip4/192.0.2.7/udp/4001/quic-v1") == source("/ip4/192.0.2.7/tcp/4001")

  test "the source of an IPv6 connection is its /64":
    check:
      source("/ip6/2001:db8:1:2::1/tcp/4001") ==
        source("/ip6/2001:db8:1:2:ffff:ffff:ffff:ffff/tcp/1")
      source("/ip6/2001:db8:1:2::1/tcp/4001") != source("/ip6/2001:db8:1:3::1/tcp/4001")
      source("/ip6/2001:db8:1:2::1/tcp/4001") != source("/ip4/192.0.2.7/tcp/4001")

  test "connections without an IP address share one source":
    check:
      lookupSource(Opt.none(MultiAddress)) == source("/dns4/example.org/tcp/1")
      lookupSource(Opt.none(MultiAddress)) != source("/ip4/192.0.2.7/tcp/4001")
