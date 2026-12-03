# iPod nano 5G and the HASH72 checksum scheme

This document records what was established while planning a device
synchronisation workflow. It is **interoperability documentation**: it explains
why the toolkit does not write to the device itself and where the signing step
actually happens. It contains no device serial numbers, no hashes of a specific
device's database, and no byte values read from anyone's iPod.

## What the scheme is

Legacy iPod databases carry a checksum that Apple's software validates. The
algorithm is identified in the database header and in the device's own metadata.
The iPod **nano 5th generation** is listed as `HASH72` in the public device
catalogue maintained by iOpenPod
(`device_registry/data/catalog.py` in <https://github.com/TheRealSavi/iOpenPod>).

That matters practically: if you sync a nano 5G with tooling that assumes a
different scheme, the device rejects the database and the library can disappear
from the player. This is why the toolkit performs **no** writes to
`iPod_Control`, `iTunesCDB`, `DCIM` or `Recordings`.

## What was observed (structure only)

Read-only inspection of an `iTunesCDB` header confirms the layout documented in
iOpenPod's public sources:

| Offset | Field | Type |
|---|---|---|
| `0x30` | `hashing_scheme` | u16 — selects the checksum scheme |
| `0x58` | `hash58` | 20 bytes |
| `0x70` | `hash_type_indicator` | u16 |
| `0x72` | `hash72` | 46 bytes |
| `0xAB` | `hashab` | 57 bytes |

The 46-byte `hash72` field is an envelope, not a plain digest. Per iOpenPod's
public signing code its shape is `iv (16) + random (12) + ciphertext (18)`.
Concrete values are deliberately omitted: they are device-specific and are
personal data.

## What is *not* true

* A missing `HashInfo` file on the device or in a backup is **not** by itself a
  fatal blocker. iOpenPod's documented recovery order (its ADR-0122) is:
  device-bound `HashInfo` → verified previously retained HASH72 signature →
  Locations checksum book. It does not invent key material.
* The presence of a populated `hash72` envelope in the header therefore does not
  guarantee the signing material is recoverable — it only means the envelope is
  present. Whether a given device can be synced is decided by iOpenPod's own
  preparation/verification step.
* Nothing here constitutes Apple documentation, and no Apple code or proprietary
  asset is reproduced.

## Where the actual signing happens

**In iOpenPod**, not in this toolkit. This project:

1. reads the device read-only to report capacity, file counts, and whether
   `iTunesCDB` / `HashInfo` exist;
2. prepares ALAC files on your PC;
3. launches the user's own iOpenPod installation so the user can preview
   ("Draft all changes") and then sync;
4. never generates, forges, decrypts or bypasses a signature, and never writes
   to the device.

## Practical safety rules

* Take a full backup of the iPod before the first sync and keep it.
* Disable automatic lossy→AAC conversion if you want your exact files preserved.
* Do not hand-edit `iTunesCDB` or the `mhbd`-headed structures: the checksum
  will be invalidated and the library can vanish from the player.
* Do not delete `iPod_Control`, `DCIM` or `Recordings` manually.
* Eject cleanly before unplugging.

## Legal note

This is a technical summary, not legal advice. It describes file-format
structure for interoperability, and points at the separate GPL-3 program that
actually performs device writes. Nothing in this repository circumvents a
technical protection measure.
