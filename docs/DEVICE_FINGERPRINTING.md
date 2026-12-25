# Device Fingerprinting

Home Radar identifies devices by combining weak signals instead of treating any single
signal as truth. This matters because vendors build many product types, hostnames can be
renamed, ports are reused, and modern phones often randomize their MAC addresses.

## Discovery signals

| Signal | Examples | Strength |
|---|---|---|
| ARP + neighbor cache | IPv4 address, stable LAN MAC | Identity and presence |
| IEEE OUI | Synology, Ubiquiti, Brother, Raspberry Pi | Brand; sometimes category |
| Reverse DNS | `office-printer`, `living-room-roku` | User/device-provided hint |
| Targeted TCP services | RTSP, IPP, Roku control, Home Assistant, Plex | Strong category evidence |
| mDNS/DNS-SD | AirPlay, Cast, Sonos, HomeKit, Matter, printers | Strong advertised capability |
| SSDP/UPnP | Internet gateway, media renderer, console | Strong advertised device role |
| Model/service names | Chromecast, Hue Bridge, HomePod | Strong product-family evidence |

## Confidence and evidence

Each matching signal adds weighted points to one or more categories. Strongly
device-specific signals, such as IPP printing, Roku control, Home Assistant or an
InternetGatewayDevice advertisement, carry more weight than generic services such as SSH
or a web interface. Names and models are compared word by word, never as arbitrary letters
inside a word. One kind of signal can only contribute so much, and a result that rests on a
single kind of signal never gets a confidence above 0.75. A device keeps its earlier type
unless new evidence is clearly stronger, so the icon does not flip back and forth.

The rules are plain tables in `backend/discovery/classifier_data.py`; the scoring is in
`backend/discovery/device_fingerprint.py`.

The API returns:

- `device_type`: the highest-scoring category;
- `fingerprint_confidence`: confidence from `0.0` to `0.99`;
- `brand` and `product_family`: such as "LG" and "webOS", when the evidence names them;
- `model`: the best advertised model string;
- `services`: mDNS and SSDP service identifiers;
- `discovery_sources`: how the device was found;
- `fingerprint.evidence`: human-readable reasons for the result;
- `fingerprint.scores`: competing category scores.

When evidence is insufficient, the classifier returns `unknown` with zero confidence.
That is safer than confidently assigning the wrong icon or security policy.

## Privacy and safety

Discovery stays on the local network. The scanner tries a short list of common home ports
(`COMMON_PORTS` in `backend/config.py`) to recognize a device, not to look for weaknesses.
Known devices are not port-scanned again on every pass, and
`HOMERADAR_PORT_SCAN=false` switches the port check off.

A UPnP device can offer a small description file with its name and model. Home Radar fetches
it only from the address that answered, only on a private address, without following
redirects, with a size limit and a time limit of a few seconds, and refuses XML that defines
its own entities.

MAC vendor lookup uses a table that ships with Home Radar, so no address is ever sent out to
be looked up. Randomized (private) addresses are labeled as such instead of being
attributed to a manufacturer they do not belong to.

## From signals to a name

`backend/discovery/naming.py` picks the best name a device offers about itself: its Cast,
UPnP or AirPlay name first, then its mDNS name, then its host name, leaving out names that
say nothing (addresses, "localhost", long serial numbers). `backend/insights/naming.py`
decides what the dashboard shows: the name the family typed, otherwise that friendly name,
otherwise the model, otherwise the maker and type ("Samsung TV"), otherwise "Unknown
device".
