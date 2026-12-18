# BB84 teaching rig on two Raspberry Pi 5s: hardware list

Companion to `PLAN.md` (stage 2). Prices were looked up on 2026-12-17.

**How to read the prices.** Every price is from a web search result on
2026-12-17, not from an open listing page. No shipping cost or delivery time
was checked for any item. Many AliExpress results show $0.99 or $1.09,
which looks like a promotional price; expect more at checkout. "Not priced"
means I did not find or did not search a price. Nothing here has been bought or
tested.

**Already owned:** two Raspberry Pi 5 boards, each with power supply and SD
card.

## Two tiers

- **Must-have** builds a working rig: four laser sources behind polarising
  film, four amplified detectors behind film, a 12-bit ADC, proper tools.
  Priced items come to about **$159**.
- **Nice-to-have** replaces film and loose parts with laboratory optics on a
  drilled aluminium plate: beam splitter cubes, wave plates, adjustable
  mounts, better lasers. This is the tier that gives the textbook BB84 layout,
  cleaner measurements, and parts that carry over to other optics projects.
  Priced items come to about **$1,617**.
- Both together: about **$1,776** for the priced items, before shipping,
  customs and the unpriced items listed at the end.

The software is the same for both tiers.

## Must-have

### Light sources and optics

| # | Part | Spec | Count | Why this one | Price | Where |
|---|---|---|---|---|---|---|
| 1 | Red laser module | 650 nm, 5 V, 5 mW, 6 mm dot | 5 used, pack of 10 | A laser beam stays narrow and is already partly polarised; an LED spreads and needs a lens | about $10.90 per 10 | [AliExpress](https://www.aliexpress.us/item/3256805779589745.html?gatewayAdapt=glo2usa4itemAdapt) |
| 2 | Neutral density filter | 25 mm glass, 10% transmission | 4 | Brings each 5 mW beam under 1 mW for eye safety and stops the detectors saturating; glass does not drift like a resistor-dimmed laser | $9.75 each, $39.00 | [AliExpress](https://www.aliexpress.com/item/4001164298353.html) |
| 3 | Linear polarising film | 30 x 20 cm, no adhesive | 1 pack of 5 | Enough for all eight polarisers plus spares | $5.36 | [AliExpress](https://www.aliexpress.com/item/1005006995170634.html) |

### Detectors and electronics

| # | Part | Spec | Count | Why this one | Price | Where |
|---|---|---|---|---|---|---|
| 4 | Photodiode with built-in amplifier | OPT101P, DIP-8 | 5 used, buy 10 | Photodiode and amplifier in one chip, runs from the Pi's 3.3 V, no hand-built amplifier to debug. Beats a bare BPW34 plus op-amp | $15.41 per 5, $30.82 | [AliExpress search](https://www.aliexpress.com/w/wholesale-photodiode-opt101.html). Counterfeits are a risk for this part: prefer DigiKey, Mouser or LCSC (not priced) |
| 5 | ADC | MCP3208-CI/P, 12-bit, 8 channels, SPI, DIP-16 | 1 used, buy 2 | 12-bit and fast, all five detectors on one chip. The MCP3008 is 10-bit; the ADS1115 is too slow to sample every symbol on four channels | $0.99 each, $1.98 (one result showed $5.60 shipping) | [AliExpress](https://www.aliexpress.us/item/2251832629517028.html?gatewayAdapt=deu2usa4itemAdapt) |
| 6 | Op-amp | MCP6004-I/P, quad, rail-to-rail, DIP-14 | 1 used, pack of 10 | Turns the clock detector's signal into a clean edge for a GPIO pin; works at 3.3 V where an LM358 does not reach the rail | $1.09 per 10 (that listing had a 1.0 rating, choose another seller) | [AliExpress](https://www.aliexpress.us/item/3256803072090083.html?gatewayAdapt=esp2usa4itemAdapt) |
| 7 | Switching transistor | 2N2222A, TO-92 | 5 used, pack of 100 | A laser module draws more than a GPIO pin should supply | $0.73 per 100 | [AliExpress](https://www.aliexpress.us/item/3256802654525624.html?gatewayAdapt=deu2usa4itemAdapt) |
| 8 | Resistor kit | 30 values, 1/4 W, 1% metal film, 600 pieces | 1 | 1% parts keep the four detector channels matched | $1.09 | [AliExpress](https://www.aliexpress.com/item/1005006706508149.html) |
| 9 | Capacitor kit | 100 nF ceramic and 10 uF electrolytic at least | 1 | Supply decoupling at every chip; without it the detector readings are noisy | not priced | AliExpress or local |

### Wiring and Pi connection

| # | Part | Spec | Count | Why this one | Price | Where |
|---|---|---|---|---|---|---|
| 10 | Breadboard with wires | 830 points, with 65 jumpers | 2 | One per Pi | $2.54 each, $5.08 | [AliExpress](https://www.aliexpress.us/item/3256806569413918.html?gatewayAdapt=pol2usa4itemAdapt) |
| 11 | Dupont jumper wires | mixed male and female, 120 pieces | 1 | | $1.09 | [AliExpress](https://www.aliexpress.us/item/3256803032782196.html) |
| 12 | GPIO breakout | 40-pin T-type with ribbon cable, Pi 5 compatible | 2 | Keeps wiring mistakes away from the Pi's own header | $4.42 each, $8.84 | [AliExpress](https://www.aliexpress.us/item/3256809784622040.html?gatewayAdapt=pol2usa4itemAdapt) |
| 13 | Ethernet cable | Cat 5e or better, 1 to 2 m | 1 | A direct link between the Pis for the sifting messages, no Wi-Fi jitter | not priced | local |
| 14 | Perfboard, pin headers, IC sockets | 5 x 7 cm boards, DIP-8/14/16 sockets | a few of each | To move the working circuit off the breadboard so it survives handling | not priced | AliExpress or local |

### Safety

| # | Part | Spec | Count | Why | Price | Where |
|---|---|---|---|---|---|---|
| 15 | Laser safety glasses | rated for 635 to 680 nm, OD4+ | 2 | The 5 mW modules are above the eye-safe limit until the filters are fitted. Wear them whenever a beam is unfiltered. Ask the seller for the test certificate | about $5.92 each, $11.84 | [AliExpress search](https://www.aliexpress.us/w/wholesale-650nm-laser-safety-goggle.html) |
| 16 | Enclosure and beam stops | black foam board or card, matte black tape, blackout cloth | as needed | Keeps room light out of the detectors and keeps every beam inside the box | not priced | local |

### Tools

| # | Part | Spec | Count | Why this one | Price | Where |
|---|---|---|---|---|---|---|
| 17 | Soldering iron | Pinecil V1, temperature controlled, with a USB-C PD or 12 to 21 V supply | 1 | Controlled temperature protects the chips; a plain iron does not | $35.45 (kit); supply not priced | [AliExpress](https://www.aliexpress.us/item/3256808695743125.html?gatewayAdapt=tur2usa4itemAdapt) |
| 18 | Logic analyser | 8 channels, 24 MHz, USB, works with PulseView | 1 | Shows the clock and the SPI lines together, which is how timing faults get found | about $5.77 | [AliExpress](https://www.aliexpress.us/item/3256806678881503.html?gatewayAdapt=glo2usa4itemAdapt) |
| 19 | Multimeter | auto-ranging, with continuity beeper | 1 | Checking supply rails and wiring before a Pi is connected | not priced | AliExpress or local |
| 20 | Hand tools and consumables | solder, flux, wire stripper, flush cutters, tweezers, hook-up wire, heat-shrink, protractor | 1 set | | not priced | local |

**Must-have, priced items: about $159.**

## Nice-to-have

### Laboratory optics

| # | Part | Spec | Count | Why it beats the must-have part | Price | Where |
|---|---|---|---|---|---|---|
| 21 | Collimated laser module | Thorlabs CPS635R, 635 nm, 1.2 mW, round beam | 4 | Round, stable, low-power beam with a known specification. The search result lists it as Class 3R, so the glasses still apply | $114.39 each (list price, page may be old), $457.56 | [Thorlabs](https://www.thorlabs.com/item/CPS635R) |
| 22 | Polarising beam splitter cube | 12.7 mm, 632.8 nm | 4 (2 Alice, 2 Bob) | Splits or sets polarisation far more cleanly than film, and lets Bob measure both outcomes of a basis at once | $55 each, $220 | [AliExpress, Lighten Optics](https://www.aliexpress.com/store/group/Polarizing-Beamsplitter-Cube/912240_507677554.html) |
| 23 | Non-polarising beam splitter cube | 50:50, visible or 633 nm | 2 (1 Alice, 1 Bob) | Combines Alice's beams onto one line; makes Bob's basis choice random and passive | about $46.20 each (size not stated in the result), $92.40 | [AliExpress search](https://www.aliexpress.com/w/wholesale-polarizing-beam-splitter-cube.html) |
| 24 | Half-wave plate | for 633 nm | 2 (1 Alice, 1 Bob) | Rotates polarisation by 45 degrees without tilting a cube | $111.69 each, $223.38 | AliExpress (listing found in search only; no direct link) |
| 25 | Optical breadboard | aluminium, 300 x 300 x 13 mm, M6 holes | 2 (one per station) | Everything bolts down and stays aligned; the base for any later optics work | $55.49 each (other sellers $38.75 to $98.39), $110.98 | [AliExpress](https://www.aliexpress.us/item/3256803139599735.html?gatewayAdapt=deu2usa4itemAdapt) |
| 26 | Kinematic mount | two-axis tip and tilt, for 1 inch or smaller parts | 4 | Aims each laser onto the common line with fine screws | $91.76 each, $367.04 | [AliExpress search](https://de.aliexpress.com/w/wholesale-kinematic-mount.html) |
| 27 | Optical posts | 12 mm, M6 | 12 | Holds each part at beam height | $12.12 each, $145.44 | [AliExpress](https://www.aliexpress.us/item/3256812900014391.html?gatewayAdapt=esp2usa4itemAdapt) |
| 28 | Post holders or bases, cube platforms, rotation mounts for the wave plates | to match items 22 to 27 | about 12 bases, 6 platforms, 2 rotation mounts | | not priced | AliExpress or Thorlabs |
| 29 | Glass linear polariser | 400 to 700 nm, extinction 1000:1, 12.7 or 25.4 mm | 2 | A known-good reference to measure the film and cubes against | not priced | [AliExpress](https://www.aliexpress.com/i/3256802303319396.html?gatewayAdapt=deu2glo4itemAdapt) |
| 30 | M6 screw and washer set, hex keys | stainless | 1 | | not priced | local |

### Instruments

| # | Part | Spec | Count | Why | Price | Where |
|---|---|---|---|---|---|---|
| 31 | Oscilloscope | 2 channels or more, 100 MHz class | 1 | Shows the analogue detector pulses, which the logic analyser cannot | not priced | |
| 32 | Pi 5 active cooler | official type | 2 | Long compile and capture runs without throttling | not priced | |

**Nice-to-have, priced items: about $1,617.**

## Totals

| Tier | Priced items | Not included |
|---|---|---|
| Must-have | about $159 | items 9, 13, 14, 16, 19, 20, the iron's supply; shipping; customs |
| Nice-to-have | about $1,617 | items 28 to 32; shipping; customs |
| Both | about $1,776 | all of the above |

## Laser safety

- The 650 nm modules are 5 mW. Fit the 10% filters before anything else and
  keep the glasses on until they are fitted.
- Keep every beam inside the enclosure and below eye level. Fit beam stops
  behind the detectors and at every unused cube face (each cube has one).
- Take off watches and rings when aligning: they reflect.
- The glasses block the red beam, so alignment is done at reduced power with
  a white card, not by taking them off.

## What the two tiers above cannot do

All of it is classical light. No part in the two tiers above is a
single-photon source or detector, so that rig demonstrates the BB84
procedure and gives no security. The next section is the path beyond it.

## Single-photon path at 405 nm (decided 2026-12-18)

The single-photon path uses **405 nm**, not red. The detectors within reach
are silicon photomultipliers, and read off the onsemi C-Series datasheet
plot they detect roughly 39% of photons at 405 nm against about 12% at
650 nm. Prices in this section were looked up on 2026-12-18; those from
DigiKey are from the product page, the rest are marked unconfirmed. Nothing
here has been bought or tested.

### What this changes in the lists above

| Item above | For the 405 nm path |
|---|---|
| 1, red laser modules | Still worth $11 for learning alignment with a beam that is easy to see. Not the final source. |
| 3, polarising film | **Unknown at 405 nm.** Film made for displays can lose most of its extinction in the violet. Measure it on the classical bench with a 405 nm module before buying any detector (see the first test below). |
| 15, glasses for 635 to 680 nm | **Do not protect at 405 nm.** A second pair rated for 405 nm is needed (item S2). |
| 21, 635 nm collimated modules | Do not buy for this path. |
| 22 to 24, cubes and wave plate for 633 nm | Do not buy for this path: they are made for red. The 405 nm versions are priced below and cost several times as much. |
| 29, glass polariser 400 to 700 nm | Covers 405 nm on its stated range. The one reference polariser worth having early. |

### Stage S: one detector counting photons

First milestone: one detector counting photons from a dimmed 405 nm pulse,
with click statistics that match a Poisson source.

**How to read these prices.** Looked up on 2026-12-18. DigiKey prices were
read from the live product page. Thorlabs, Edmund, Amazon and the other
shops refuse automatic readers, so their prices come from a crawler's copy
of the product page and may be a few days old; Amazon rows show no stock.
Shipping, customs and delivery to Nigeria were not checked for any item.
AliExpress was not searched for this section.

| # | Part | Spec | Count | Why | Price | Where |
|---|---|---|---|---|---|---|
| S1 | 405 nm laser module | sold as 5 mW, 3 to 5 V, 12 mm, focusable; runs 45 s on, 15 s off | 2 used, buy 4 | The source at the detector's best wavelength | $8.80 each, $35.20 | [Amazon](https://www.amazon.com/BEINME-Adjustable-Dot-Positioning-beam/dp/B0CYL38NYL) |
| S2 | Laser safety glasses for 405 nm | 190 to 540 nm, OD6+ as sold, 50% visible light through | 2 | See the safety notes. The seller states EN 207:2017; no protection level is given | $39.99 each, $79.98 | [Amazon](https://www.amazon.com/MCWlaser-190-540nm-Protective-Ultraviolet-Absorption/dp/B088WN62C7), or $39.00 from [the maker](https://www.mcwlaser.net/products/mcwlaser-laser-goggle-190-540nm-safety-protective-glasses-ep-3-absorption-type) |
| S3 | SiPM on an evaluation board | onsemi MICROFC-SMTPA-10035-GEVB (pin adapter), or MICROFC-SMA-10035-GEVB (SMA) | 1 | 1 mm sensor: dark count 30 kHz typical, a tenth of the 3 mm part. The board avoids reflow soldering | $138.60, not stocked, 3 weeks; or $188.59, 2 in stock | [DigiKey, pin adapter](https://www.digikey.com/en/products/detail/onsemi/MICROFC-SMTPA-10035-GEVB/9744741); [DigiKey, SMA](https://www.digikey.com/en/products/detail/onsemi/MICROFC-SMA-10035-GEVB/9744734) |
| S4 | Bias supply | MT3608 boost module, 2 to 24 V in, up to 28 V out, set by a trimmer | 1 used, pack of 10 | Sets the over-voltage above the 24.2 to 24.7 V breakdown. 28 V is its stated limit, which gives about 3.5 V over breakdown. It is a plain switching converter: it needs a filter after it, not priced | $6.99 per 10 | [Amazon](https://www.amazon.com/dp/B08NV16WNH) |
| S5 | Fast comparator | LTC6752IS5 (5 ns), or TLV3501AIDBVR (10 ns), both SOT-23 size | 2 | Turns detector pulses into logic levels | $6.16 each; or $4.64 each | [DigiKey, LTC6752](https://www.digikey.com/en/products/detail/analog-devices-inc/LTC6752IS5-TRMPBF/5080561); [DigiKey, TLV3501](https://www.digikey.com/en/products/detail/texas-instruments/TLV3501AIDBVR/4135047) |
| S6 | Absorptive neutral density filters | Thorlabs NE510B, NE520B, NE530B, NE540B: 12.7 mm, OD 1, 2, 3 and 4 | 1 of each | Stack to a nominal OD 10. **The density is specified at 633 nm only**; measure each at 405 nm | $26.35 each, $105.40 | [Thorlabs](https://www.thorlabs.com/item/NE510B) (the others at the same address with their part number) |
| S7 | Raspberry Pi Pico 2 | SC1631 | 2 | Pulse trigger and gated counter; 7.5 ns timing steps were reported for the earlier Pico | $6.12 each, $12.24 | [DigiKey](https://www.digikey.com/en/products/detail/raspberry-pi/SC1631/24627136) |
| S8 | Time-to-digital converter | TI TDC7200PW, 14-pin TSSOP | 2 | Arrival-time histograms at 55 ps resolution | $4.42 each, $8.84 | [DigiKey](https://www.digikey.com/en/products/detail/texas-instruments/TDC7200PW/5213897) |
| S9 | Adapter board for S8 | TSSOP-14 to DIP, Aries LCQT-TSSOP14 | 2 | Makes the TDC7200 usable on a breadboard | $4.63 each, $9.26 | [DigiKey](https://www.digikey.com/product-detail/en/aries-electronics/LCQT-TSSOP14/A882AR-ND/4754590) |
| S10 | Polarising film specified for 400 to 700 nm | Thorlabs LPVISE2X2, 50 x 50 mm sheet | 1 | A polariser with a stated range that reaches 405 nm, to cut up. The mounted version of this film is given as better than 100:1 from 400 to 500 nm; the sheet's own page gives no figure | $10.41 | [Thorlabs](https://www.thorlabs.com/thorproduct.cfm?partnumber=LPVISE2X2) |
| S11 | Amplifier for the detector's fast output, filter parts for S4, light-tight box, SMA leads, a lens | | 1 set | Stray light is the first thing that swamps a single-photon detector | not priced | |

**Priced items: about $419** with the pin-adapter board, **about $469** with
the SMA board that is in stock. S11 is extra. An oscilloscope (item 31) is in
practice required as well.

Two cautions on S1 and S2, since they are the safety items:

- No hobby listing found states a laser class or a measured power. "5 mW" is
  the seller's word. A different cheap module titled "5mW-10mW" lists 6 to
  29 mW in its own table. Treat every one of these as stronger than its
  label until measured.
- The glasses' certification is the seller's claim. Thorlabs LG3 glasses
  (180 to 532 nm, OD 7+, with a certificate) are $190.59 a pair:
  [Thorlabs](https://www.thorlabs.com/thorproduct.cfm?partnumber=LG3).

### Optics at 405 nm: what the listings say

Checked on 2026-12-18, same sources as above. The short version: **laboratory
cubes and wave plates for 405 nm cost several times the red ones, and the
four-state rig does not need them.** Four lasers behind film polarisers at
0, 90, 45 and 135 degrees need no wave plate, and film can do the
receiver's analysis as it does in the must-have tier.

| Part | Option | Stated range | Price | Note |
|---|---|---|---|---|
| Polarising beam splitter cube | [Thorlabs PBS101](https://www.thorlabs.com/thorproduct.cfm?partnumber=PBS101), 10 mm | 420 to 680 nm | $237.69 | **405 nm is outside its stated range** |
| | [Edmund #71-024](https://www.edmundoptics.com/p/127mm-405nm-high-energy-polarizing-cube-beamsplitter/53499/), 12.7 mm | 395 to 415 nm, 1000:1 | $875.00 | The only cube found that is specified at 405 nm |
| Non-polarising 50:50 cube | [Thorlabs BS010](https://www.thorlabs.com/thorproduct.cfm?partnumber=BS010), 10 mm | 400 to 700 nm | $191.94 | Its split at 405 nm was not read |
| Half-wave plate | [Thorlabs WPH05ME-405](https://www.thorlabs.com/item/WPH05ME-405), 12.7 mm polymer, mounted | 405 nm | $311.54 | |
| | [Edmund #91-011](https://www.edmundoptics.com/p/405nm-lambda2-polymer-waveplate/32522/), 25 mm polymer | 405 nm | $332.00 | |
| Mounted film polariser | [Thorlabs LPVISE100-A](https://www.thorlabs.com/thorproduct.cfm?partnumber=LPVISE100-A), 25 mm | better than 100:1 from 400 to 500 nm | $113.40 | The reference polariser for the first test below |

Two passive basis choices at the receiver would need one 50:50 cube
($191.94) if film is used for the rest. Nothing in this table is needed for
Stage S.

**Three tests, in this order:**

1. *Before any detector is bought:* on the classical bench, measure the
   polarising film's extinction at 405 nm with a photodiode. If it is poor,
   the four-state stage needs glass polarisers, and that changes its cost.
2. Dark and stray counts: count with the laser blocked, with gates from
   10 ns to 1 microsecond, box open and closed.
3. Photon number: scan filter combinations and fit the click probability
   `1 - exp(-eta * mu)`. The fitted efficiency should agree with the
   datasheet within a stated error.

### Stage T: four-state BB84 at the single-photon level

Three more detector boards ($416 to $566), or bare sensors on a board made
for them ($32.81 each at
[DigiKey](https://www.digikey.com/en/products/detail/onsemi/MICROFC-10035-SMT-TR1/9744770),
none in DigiKey's own stock on 2026-12-18), four matched pulsers, three more
comparators, and one 50:50 cube. Roughly **$650 to $850 with boards and
film polarisers**, by adding the prices above, and several hundred more
with laboratory polarisers. Not worth pricing closely until Stage S has
worked.

### Safety at 405 nm

- The eye is far less sensitive at 405 nm than at red, so a 5 mW violet beam
  looks faint. Do not judge the hazard by brightness.
- The red glasses (item 15) pass 405 nm. Wear the pair rated for the beam
  that is on, and never run both colours unfiltered at once.
- Many white cards and papers fluoresce blue under 405 nm, which helps to
  find the beam at reduced power.

### What even this cannot do

It would not be secure key distribution. Four separate lasers can be told
apart by spectrum, timing and beam shape, and detector blinding and
backflash would be untested. What it can do is measure and publish those
flaws on a cheap open rig.
