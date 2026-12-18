# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) 2026 Paschal Okwuosa

## A limit on the key lookups a NoiseQKD responder makes for one source.
##
## A responder asks its key manager for the key an initiator names once that
## initiator has authenticated, but any peer can authenticate: a peer id costs
## nothing to make. Without a limit, anyone who can reach the responder can
## make it send requests to its key manager, one for each handshake.
##
## A lookup is charged to the address it came from when it is made. The
## charge is given back if the handshake it belongs to completes, and stays
## for `window` otherwise. A source with `failures` charges standing gets no
## more lookups: its handshakes are refused before the key manager is asked.
## Charging first is what covers handshakes that run at the same time.
##
## The limit counts lookups that did not end in a completed handshake,
## whatever the reason. A key manager that is down therefore uses up the
## allowance of honest peers too, for as long as `window`.

{.push raises: [].}

import std/[net, sequtils, tables]
import chronos, results
import libp2p/multiaddress

const
  MaxTrackedSources* = 4096
    ## Sources with a standing charge that are remembered at one time. When
    ## the table is full a source not yet in it gets no lookup.
  UnknownSource = "unknown"
  Ip6PrefixLen = 8 # bytes: one /64, the least a host is usually given

type
  QkdLookupLimit* = object
    failures*: int = 5
      ## Lookups without a completed handshake that one source may have
      ## standing.
    window*: Duration = 1.minutes ## How long such a lookup counts.

  QkdLookupLimiter* = ref object
    limit: QkdLookupLimit
    charges: Table[string, seq[Moment]]

proc new*(T: typedesc[QkdLookupLimiter], limit = QkdLookupLimit()): T =
  doAssert limit.failures > 0, "QkdLookupLimit.failures must be positive"
  doAssert limit.window > ZeroDuration, "QkdLookupLimit.window must be positive"
  T(limit: limit)

func lookupSource*(observed: Opt[MultiAddress]): string =
  ## What lookups from a connection are counted under: its IPv4 address, or
  ## the /64 of its IPv6 address. Connections whose address has no IP in it,
  ## or that have no address, are counted together.
  let address = observed.valueOr:
    return UnknownSource
  let ip = address.getIp().valueOr:
    return UnknownSource
  case ip.family
  of IpAddressFamily.IPv4:
    $ip
  of IpAddressFamily.IPv6:
    var prefix = IpAddress(family: IpAddressFamily.IPv6)
    for i in 0 ..< Ip6PrefixLen:
      prefix.address_v6[i] = ip.address_v6[i]
    $prefix & "/64"

proc dropExpired(l: QkdLookupLimiter, now: Moment) =
  var emptied: seq[string]
  for source, times in l.charges.mpairs:
    times.keepItIf(now - it < l.limit.window)
    if times.len == 0:
      emptied.add(source)
  for source in emptied:
    l.charges.del(source)

proc charge*(l: QkdLookupLimiter, source: string, now: Moment): bool =
  ## Charges one lookup to `source`. False if the source has no lookups
  ## left: the caller must not ask the key manager then.
  if source notin l.charges and l.charges.len >= MaxTrackedSources:
    l.dropExpired(now)
    if l.charges.len >= MaxTrackedSources:
      return false
  var times = l.charges.getOrDefault(source)
  times.keepItIf(now - it < l.limit.window)
  if times.len >= l.limit.failures:
    l.charges[source] = times
    return false
  times.add(now)
  l.charges[source] = times
  true

proc refund*(l: QkdLookupLimiter, source: string, at: Moment) =
  ## Gives back the lookup charged to `source` at `at`: its handshake
  ## completed.
  var times = l.charges.getOrDefault(source)
  let i = times.find(at)
  if i < 0:
    return
  times.delete(i)
  if times.len == 0:
    l.charges.del(source)
  else:
    l.charges[source] = times

func tracked*(l: QkdLookupLimiter): int =
  ## Sources with a standing charge.
  l.charges.len
