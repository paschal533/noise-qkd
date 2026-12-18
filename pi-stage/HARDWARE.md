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
| 22 to 24, cubes and wave plate for 633 nm | Do not buy for this path: they are made for red. Parts for 405 nm have not been priced. |
| 29, glass polariser 400 to 700 nm | Covers 405 nm on its stated range. The one reference polariser worth having early. |

### Stage S: one detector counting photons

First milestone: one detector counting photons from a dimmed 405 nm pulse,
with click statistics that match a Poisson source.

| # | Part | Spec | Count | Why | Price | Where |
|---|---|---|---|---|---|---|
| S1 | 405 nm laser module | 5 mW, 3 to 5 V | 2 used, buy 4 | The source at the detector's best wavelength | about $9 each (unconfirmed) | AliExpress or eBay |
| S2 | Laser safety glasses for 405 nm | marked OD4+ over a range that includes 405 nm, for example 190 to 540 nm | 2 | 405 nm is at the edge of what the eye sees, so the beam looks far dimmer than it is. Ask the seller for the test certificate. | not priced | |
| S3 | SiPM on an evaluation board | onsemi MICROFC-SMTPA-10035-GEVB (pin adapter) or MICROFC-SMA-10035-GEVB (SMA) | 1 | 1 mm sensor: dark count 30 kHz typical, a tenth of the 3 mm part. The board avoids reflow soldering. | $138.60 (not stocked, 3 weeks) or $188.59 (2 in stock) | DigiKey |
| S4 | Bias supply | 27 to 30 V, adjustable, low ripple | 1 | Sets the over-voltage above the 24.2 to 24.7 V breakdown | $5 to $30 (unconfirmed) | |
| S5 | Amplifier and fast comparator | for millivolt pulses under 2 ns wide | 1 | Turns detector pulses into logic levels | $10 to $30 (unconfirmed) | |
| S6 | Absorptive neutral density filters | to a total optical density of 7 or more | 1 set | Brings a pulse below one photon. Optical densities add. | $20 to $50 (unconfirmed) | |
| S7 | Raspberry Pi Pico 2 | | 2 | Pulse trigger and gated counter; 7.5 ns timing steps were reported for the earlier Pico | $6.12 each | DigiKey |
| S8 | Time-to-digital converter | TI TDC7200PW, with a TSSOP adapter board | 2 | Arrival-time histograms at 55 ps resolution | $4.42 each | DigiKey |
| S9 | Light-tight box, SMA leads, a lens | | 1 set | Stray light is the first thing that swamps a single-photon detector | $25 to $50 (unconfirmed) | |

About **$230 to $420**, most of it the detector board. An oscilloscope
(item 31) is in practice required as well.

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

Three more detector boards ($416 to $566) or bare sensors on a board made
for them, four matched pulsers, and polarisers and beam splitters for
405 nm. Roughly **$700 to $1,500, unconfirmed**, and not worth pricing
closely until Stage S has worked.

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
