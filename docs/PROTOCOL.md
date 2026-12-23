# NIIMBOT D101 protocol

How a program prints on a NIIMBOT D101 over Bluetooth. This is not vendor documentation. It describes one printer
(software 8.06, hardware 8.01). Other firmware versions can differ.

Unless a line says **unverified**, the behavior was seen on that printer. **Unverified** means that it is implemented here
but was never seen on the wire.

Notation: frames are hex bytes. Multi-byte numbers are big-endian. `data[0]` is the first byte after LEN.

## 1. Connection

- Bluetooth Classic, serial port profile (SPP), RFCOMM channel 1. No PIN, no login, no encryption.
- The printer serves one connection at a time.
- On the tested printer, the USB-C port only charges.
- The printer switches itself off about 60 minutes after the connection starts, also while a program sends heartbeats.
  After that, a connection attempt times out or fails with "Host is down".
- A printer that is on can also miss the first call and give "Host is down". Try again before you report an error.

## 2. Frames

```
55 55 | CMD | LEN | DATA[LEN] | CHK | AA AA
CHK = CMD xor LEN xor DATA[0] xor ... xor DATA[LEN-1]
```

- The first frame of a session has one extra leading byte: `03 55 55 C1 01 01 C1 AA AA`.
- Frames can arrive split or joined. Buffer the bytes, find `55 55`, read LEN, and wait for LEN + 7 bytes.
- `55 55 00 01 01 00 AA AA` means that the printer does not support the command.
- `55 55 DB 01 <err> <chk> AA AA` is an error. Error 1 is an open cover, seen as the reply to "start job". Error 2 is
  missing paper (unverified).

## 3. Handshake

| Step | Send | Receive |
|---|---|---|
| Connect | `C1` `01` (with the leading `03`) | `C2` `03` |
| Model | `40` `08` | `48` `0A 00` (2560 = D101) |
| Hardware | `A5` `01` | `B5` + 10 bytes. `data[2..3]` = size of the row buffer in packets (1700). `data[4..5]` = rows per block (200). |

This software accepts a printer only if all three replies have this form. Another reply can mean a printer that needs a
different print sequence.

## 4. Commands

| CMD | Data | Reply | Meaning |
|---|---|---|---|
| 40 | 09 / 0C | 49 / 4C + 2 bytes | Software / hardware version: `08 06` is 8.06 |
| 40 | 0B | 4B + ASCII | Serial number |
| 40 | 0A | 4A + 1 byte | Battery 0-4 |
| 40 | 07 | 47 + 1 byte | Level of the automatic power-off |
| DC | 01 | DD + 10 bytes | Heartbeat. `data[8]`: 1 = cover closed. `data[9]`: battery 0-4. |
| 1A | 01 | 1B + data | Label roll, see section 5 |
| 23 | type | 33 01 | Label type: 1 = paper with gaps, 5 = transparent |
| 21 | density | 31 01 | Density 1-3. Only 2 was printed so far. |
| 8E | type | 8F 01 | Calibration: learn the label gaps. Feeds two to three blank labels. Type 5 is unverified. |
| 01 | copies (2) | 02 01 | Start job |
| 03 | 01 | 04 01 | Start page |
| 13 | rows (2), columns (2), copies (2) | 14 01 00 | Page size |
| 84, 83, 85 | row data | none | Section 7 |
| 86 | last row (2), 01 | D3 | Ask for a missing block reply (unverified) |
| E3 | 01 | E4 01 | End page |
| A3 | 01 | B3 + 8 bytes | Print status, see below |
| F3 | 01 | F4 01 | End job |

A second reply byte `00` in place of `01` means refused (unverified).

Print status `B3`: `data[0..1]` = finished labels, `data[2]` = percent of the current label, `data[4..5]` = free packets in
the row buffer, `data[6]` = error code, 0 = none.

## 5. Label roll

Genuine rolls have an RFID tag. The `1B` reply holds, in this order:

| Bytes | Content |
|---|---|
| 8 | Tag identifier |
| 1 + n | Length and text of the label barcode |
| 1 + m | Length and text of the batch number |
| 2 | Labels on the roll |
| 2 | Labels used |
| 1 | Roll type. Seen: 1 on a paper roll, 5 on a transparent roll. This matches the label type of command 23. |

A reply with one byte means that no tag was read, for example because the cover is open. The printer does not report the
label size. The barcode is the same for rolls of the same product, so a program can remember a size for it.

## 6. Print job

| # | Send | Wait for |
|---|---|---|
| 1 | `23` label type | `33 01` |
| 2 | `21` density | `31 01` |
| 3 | `01` total copies | `02 01` |
| 4 | `A3` | `B3` |
| 5 | `03` | `04 01` |
| 6 | `13` rows, 192, copies | `14` |
| 7 | All packets of rows 0-199 in one write | `D3 00 C7 01` |
| 8 | `A3`, until the free packets are more than the packets of the next block | `B3` |
| 9 | The next block. Repeat 8 and 9. The last block can be shorter. | `D3 <last row> 01` |
| 10 | `E3` | `E4 01` |
| 11 | `A3` every 100 ms, until the finished labels equal the copies | `B3` |
| 12 | `F3` | `F4 01` |

- The image is sent once for all copies.
- The printer sends `D3 <last row (2)> <state>` by itself after each block. State 1 = accepted, 2 = send the block again
  (unverified).
- Send no heartbeat during a job.
- One 50 mm label takes about 1.7 s, three copies about 4 s.
- If the cover is open, step 3 gets the error frame. Send `F3` to end the job.

## 7. Row data

The page has 192 columns and 8 rows per mm. Each run of identical rows is one packet:

| Black dots in the row | CMD | Data |
|---|---|---|
| 0 | 84 | row (2), repeat |
| 1-5 | 83 | row (2), c1, c2, c3, repeat, then the column of each dot (2 bytes each) |
| 6 or more | 85 | row (2), c1, c2, c3, repeat, 24 bytes of pixels |

- row = first row of the run, from 0. repeat = 1-255.
- c1, c2, c3 = black dots in columns 0-63, 64-127 and 128-191.
- Pixels: the most significant bit of the first byte is column 0. 1 is black.
- A run never crosses a block border (every 200 rows).
- Send every row, also blank ones.

## 8. Position on the label

- The print head has 192 dots at 203 dpi, which is 24 mm.
- Row 0 is printed first. For text along the label, draw it in reading direction and turn it 90 degrees clockwise. Then the
  left edge of the text is row 0, and its top edge is at column 191.
- After a roll change, the first print can start anywhere. The printer finds the label edge by itself for the next print.
- Narrow labels sit at the side of column 191, not in the center. On a 14 mm roll, 1.0 to 1.4 mm was out of reach there.
  On a 12.5 mm cable label, the whole width was in reach.
- A 25 mm label was centered to within 0.2 mm: about 0.3 mm was out of reach at the side of column 191, and about 0.7 mm
  at the other side.
- About the first 0.8 mm of the print is squeezed together, probably because the paper starts to move slowly.
- After that, the print is a little too long along the feed. How much depends on the roll: 0.8 % on a paper roll, 2 % on
  cable labels (`docs/MEASURING.md`).
- Together, this means that the last 0.5 mm of a 50 mm page falls off the label. Keep about 1 mm free at both short ends.

## 9. Pairing

The printer has no pairing mode. It accepts a new pairing at any time when it is on and no other host is connected.

Linux:

- Pair with `bluetoothctl`: `scan bredr`, `pair <address>`, then `yes`. A normal user can do this and can connect after it.
  `bluetoothctl` makes the adapter bondable. Without that, the key is not stored, and each connection fails with
  "permission denied".
- The printer also announces a Bluetooth LE address with the same name. The first three bytes are the same, in another
  order. RFCOMM needs the Classic address, which `scan bredr` shows.
- BlueZ can keep the link open after the program ends. `bluetoothctl disconnect <address>` releases the printer for other
  hosts.

Windows:

- Pair in the Settings app, or with a program in a logged-in desktop session. A program failed over a remote shell.
- After a disconnect, wait at least 0.6 s before the next connection. Earlier ones were accepted, and then broke within
  0.6 s, together with the old link.
- After that, Python sockets (`AF_BLUETOOTH`, `BTPROTO_RFCOMM`) connect, also from a service account.

If one Bluetooth adapter is used by two operating systems, pair again after each change.

## 10. Example

A page of 192 x 8 dots, in `tests/fixtures/worked_example_192x8.pbm`. The frames follow the rules above. This page was
not sent to a printer.

| Rows | Content | Packet |
|---|---|---|
| 0-1 | blank | 84, repeat 2 |
| 2 | dots at columns 0, 63 and 64 | 83, counts 2 1 0 |
| 3-4 | all black | 85, counts 64 64 64, repeat 2 |
| 5 | columns 0-7 black | 85, counts 8 0 0 |
| 6-7 | blank | 84, repeat 2 |

```
55 55 23 01 01 23 AA AA
55 55 21 01 02 22 AA AA
55 55 01 02 00 01 02 AA AA
55 55 A3 01 01 A3 AA AA
55 55 03 01 01 03 AA AA
55 55 13 06 00 08 00 C0 00 01 DC AA AA
55 55 84 03 00 00 02 85 AA AA
55 55 83 0C 00 02 02 01 00 01 00 00 00 3F 00 40 F0 AA AA
55 55 85 1E 00 03 40 40 40 02 FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF FF DA AA AA
55 55 85 1E 00 05 08 00 00 01 FF 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 68 AA AA
55 55 84 03 00 06 02 83 AA AA
55 55 E3 01 01 E3 AA AA
55 55 A3 01 01 A3 AA AA
55 55 F3 01 01 F3 AA AA
```

## Related projects

[niimbluelib](https://github.com/MultiMote/niimbluelib) and the
[NIIMBOT community wiki](https://github.com/MultiMote/niimbot-wiki) document many NIIMBOT models.
