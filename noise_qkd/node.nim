# SPDX-License-Identifier: Apache-2.0 OR MIT
# Copyright (c) 2026 Paschal Okwuosa

## Putting NoiseQKD on a nim-libp2p switch.
##
## `SwitchBuilder` in nim-libp2p knows a fixed list of secure channels, and
## NoiseQKD is not on it. So a switch is built the usual way and NoiseQKD is
## added to it afterwards:
##
##   let switch = SwitchBuilder.new().withRng(rng).withPrivateKey(key)
##     .withNoiseHFS().withNoise().withTcpTransport().withMplex()
##     .withAddress(address).build()
##   switch.mountNoiseQKD(rng, key, provider)
##
## Call it before `switch.start()`.

{.push raises: [].}

import std/sequtils
import libp2p/[switch, crypto/crypto, crypto/rng, muxers/muxer]
import libp2p/protocols/secure/secure
import libp2p/transports/transport
import libp2p/upgrademngrs/[upgrade, muxedupgrade]
import ./[qkd014, noiseqkd]

export noiseqkd, qkd014

proc mountNoiseQKD*(
    switch: Switch,
    rng: Rng,
    privateKey: PrivateKey,
    provider: QkdKeyProvider,
    lookupLimit = QkdLookupLimit(),
    only = false,
) =
  ## Add NoiseQKD to every transport of `switch`, ahead of the secure
  ## channels it already has. multistream-select proposes them in list order,
  ## so two peers that both have NoiseQKD settle on it, and a peer without it
  ## still gets one of the others. With `only` the others are removed, and
  ## such a peer is refused.
  ##
  ## `privateKey` has to be the key the switch was built with. A dial fails
  ## when the key provider has no key: nothing inside the handshake falls
  ## back.
  doAssert not provider.isNil, "mountNoiseQKD needs a key provider"
  var upgraders: seq[Upgrade]
  for transport in switch.transports:
    if not transport.upgrader.isNil and transport.upgrader notin upgraders:
      upgraders.add(transport.upgrader)
  for upgrader in upgraders:
    let muxers =
      if upgrader of MuxedUpgrade:
        MuxedUpgrade(upgrader).muxers.mapIt(it.codec)
      else:
        @[]
    let noiseQKD = NoiseQKD.new(
      rng, privateKey, provider, muxers = muxers, lookupLimit = lookupLimit
    )
    if only:
      upgrader.secureManagers = @[Secure(noiseQKD)]
    else:
      upgrader.secureManagers.insert(Secure(noiseQKD), 0)
