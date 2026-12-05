# Audit: Device discovery and fingerprinting (backend/discovery/*)

The discovery pipeline is structured sensibly (parallel sources, MAC-keyed identity, scored multi-signal classifier), but I reproduced several defects that directly cause the "Unknown / Private randomized MAC" experience in the dashboard. The worst is a thread-safety bug in OUI lookup: with 12 fingerprint workers, most vendor lookups throw "event loop is already running", are swallowed, and the failure is cached forever. Naming is also weak. The mDNS hostname, Cast friendly name and SSDP friendlyName are never used, and the UI falls back to the vendor string "Private / randomized MAC" as a device name. The classifier has large coverage gaps for the most common household devices (Android, Echo, Xbox/PlayStation, Samsung TV, Nest Mini, Kasa/Tapo) and uses unbounded substring matching, so "Jonas-MacBook" scores as a NAS. Correlation has real bugs: a stale neighbor-cache IP overrides the fresh ARP IP, other interfaces' neighbors (Docker) leak in, and there is no handling of MAC rotation or first-run alert flooding. The scanner also port-scans every device and ARP-broadcasts the LAN every 60 seconds, which is noisy and battery-hostile. Tests cover only happy paths for these modules (5 tests for scan_runner, 12 for the fingerprinting module).

## DISC-01 — OUI lookup is not thread-safe: most vendor lookups silently fail during a scan and the failure is cached forever

- **Kind:** bug · **Severity:** high · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/discovery/oui_lookup.py` line 296 (line numbers refer to main@f79f4ce)

**Problem.** mac_vendor_lookup.MacLookup is a synchronous wrapper around ONE shared asyncio event loop. fingerprint_device runs lookup_vendor from up to 12 worker threads at once. Concurrent loop.run_until_complete calls raise 'This event loop is already running'. lookup_vendor catches Exception, falls back to the 29-entry table, returns None, and @lru_cache then memoizes None per MAC until restart. Result: many real devices show 'Unknown maker', get no vendor-rule score, and so are classified 'unknown' (trust score loses the +8 recognized-manufacturer factor). There is also a hidden network dependency: if ~/.cache/mac-vendors.txt (or .venv/cache) is missing, the first lookup downloads oui.txt over plain HTTP inside a scan worker with no timeout, and that call hits the same race.

**Suggested fix.** Drop mac-vendor-lookup. Ship a compact OUI table (the IEEE MA-L file reduced to a prefix-to-name JSON or SQLite, about 1 MB) and read it once under a lock, or guard lookups with a threading.Lock. Do not cache None results from exceptions, only genuine misses. Never download at scan time; refresh in the background updater with a timeout. Add a threaded test.

**Verifier.** Reproduced in the venv: 48 lookups across 12 threads left 36 as None and 12 resolved, with 'coroutine AsyncMacLookup.lookup was never awaited'. The code at oui_lookup.py:80-88 swallows the exception, falls to the 29-entry table, and returns None, and @lru_cache (line 68) memoizes it. The same MAC resolves single-threaded. The backend is one shared MacLookup (lines 51-58).

**Implementation notes.** The cited line (296) is wrong: oui_lookup.py is 88 lines and the relevant code is lines 51-88. Easiest fix is a module-level threading.Lock around backend.lookup, or a custom OUI table. Do not cache failures: split a cached inner function from the exception handling, or only cache genuine misses. Also check how the first-run oui.txt download behaves. The tests in test_fingerprint.py that patch lookup_vendor will need an additional threaded test.

## DISC-02 — 'Private / randomized MAC' is stored as the vendor and becomes the device NAME in the UI

- **Kind:** bug · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/discovery/oui_lookup.py` line 323 (line numbers refer to main@f79f4ce)

**Problem.** lookup_vendor returns the label string 'Private / randomized MAC' as a vendor. It is persisted in devices.vendor and flows to deviceName() (hostname || model || vendor), to the sidebar and device list subtitle, to the 'New device connected' alert label ('Private / randomized MAC joined the network...') and to the trust code, which special-cases the string (trust_scoring.py:22). Since most modern phones and laptops use private MACs and few routers publish reverse-DNS, most phones render with that label, which truncates badly on mobile. The locally-administered bit is also set on legitimate things (Docker 02:42, some VMs, some IoT).

**Suggested fix.** Return vendor=None plus a separate boolean, for example fingerprint['randomized_mac']=True or a devices.mac_randomized column. Drive display from a friendly-name pipeline: user nickname, mDNS/DHCP/Cast/SSDP name, model, then '<Type> (<vendor or Private address>)', for example 'Phone (private address)'. Never show a raw vendor string as a name. Filter the magic string out of the alert label.

**Verifier.** lookup_vendor returns the literal 'Private / randomized MAC' (oui_lookup.py:78) and it is persisted as devices.vendor. create_new_device_alert's label is hostname or model or vendor, so the alert reads 'Private / randomized MAC joined...'. trust_scoring.py:22 special-cases the string. The only grep hits for the string are oui_lookup.py and trust_scoring.py. The 02:xx locally-administered bit also covers Docker and VMs.

**Implementation notes.** Line numbers are off: the return is at oui_lookup.py:78 and the alert label is in scan_runner.py create_new_device_alert (about line 168). Changing the return value to None breaks the test asserting the label (tests/test_fingerprint.py), trust_scoring.py:22, and the frontend deviceName/subtitle fallback. Existing DB rows already hold the string, so a migration or a display-time filter is also needed. Add a randomized flag to the fingerprint JSON.

## DISC-03 — Stale neighbor-cache IP overrides the fresh ARP IP, and neighbors from other interfaces leak into the device list

- **Kind:** bug · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/discovery/scan_runner.py` line 63 (line numbers refer to main@f79f4ce)

**Problem.** merge_discovery_results iterates arp then neighbor_cache and unconditionally does entry['ip'] = ip, so the last source wins. After DHCP churn the OS neighbor cache still holds the old STALE IP for a MAC. The merged host takes the stale IP, the port scan and reverse-DNS hit the wrong address (or the next device holding that lease), mDNS/SSDP observations keyed by the real IP fail to attach (mac_by_ip points at the wrong IP) and the DB records spurious ip_changed events. Also, neighbor_scan() in _discover_hosts is not filtered to the LAN subnet, so Docker bridge, VPN/Tailscale and other-interface neighbors become 'devices', are port-scanned and trigger 'New device connected' alerts. mac_by_ip also lets two MACs claim one IP and the later one silently wins for mDNS/SSDP.

**Suggested fix.** Give sources a priority (arp > active_neighbor > neighbor_cache) and keep the highest-priority IP. Parse neighbor state (REACHABLE/DELAY/PROBE beat STALE), drop STALE-only entries older than the active probe, and keep every IP for the MAC so mDNS/SSDP can match any of them. Filter all hosts to the scanned subnet(s) and skip docker/bridge/tun interfaces (use 'ip neigh show dev <iface>').

**Verifier.** merge_discovery_results does `entry['ip'] = ip` unconditionally while iterating arp then neighbor_cache, so the neighbor-cache IP wins. The neighbor_scan source in _discover_hosts is not subnet-filtered; neighbor_scanner.parse_neighbor_output has no subnet or state filter, and `ip neigh` includes STALE entries and other interfaces. In the ARP source, only _active_neighbor_scan filters by network. The mac_by_ip last-writer-wins behaviour is also visible in the code.

**Implementation notes.** The parser also keys by MAC, so a MAC with two neighbor lines keeps whichever IP comes last. Parse the state column of `ip neigh` (STALE/REACHABLE/FAILED). Filter hosts to the resolved subnet (config.LAN_SUBNET or detected). Update tests in tests/ for merge_discovery_results that may assume the last source wins. Cited line 63 is roughly right (merge is lines 46-79).

## DISC-04 — No handling of rotating/private MACs: every rotation creates a new device, a new warning alert and a fresh trust history

- **Kind:** design · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** large
- **Where:** `backend/discovery/scan_runner.py` line 134 (line numbers refer to main@f79f4ce)

**Problem.** Identity is purely MAC (devices.mac UNIQUE). iOS/Android/Windows private addresses rotate on 'Rotate Wi-Fi address' (iOS 18 default is every 2 weeks), when the network is forgotten, or on every connection (Android per-connection mode). Each rotation inserts a new device row plus 'new_device' event plus a 'warning' alert, orphans the old row (never marked offline), and loses the user's nickname, authorization state, habits and trust history. A household with 6 phones gets continuous 'New device connected' noise, which trains users to ignore the one alert that matters.

**Suggested fix.** When an unknown locally-administered MAC appears, look for a stale locally-administered device with the same hostname/mDNS instance name/model or the same IP (with the old one not seen for more than 10 minutes). Offer or auto-apply a 'same device, new address' merge (keep the old id, append the new MAC to a device_macs table, emit one info event instead of a warning). Downgrade alerts for randomized MACs to 'info' with the wording 'New phone-like device (private address)'.

## DISC-05 — First-run alert flood and no baseline: every pre-existing device raises a 'New device connected' warning on the first scan

- **Kind:** ux · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `backend/discovery/scan_runner.py` line 160 (line numbers refer to main@f79f4ce)

**Problem.** On a fresh install (or after a DB reset) the first scan of a 30-device home inserts about 30 warning alerts, one per device with 'classified as unknown with 0% confidence'. There is no learning/baseline window and no grouping. Alerts also include ' ... with 0% confidence' for unknown types, which reads like an error.

**Suggested fix.** If the devices table was empty (or setup_complete is false), insert devices silently and emit ONE summary info alert ('Found 28 devices on your network, review them'). Only alert per device afterwards. Drop the 'with N% confidence' clause when device_type is unknown and make the wording friendlier.

## DISC-06 — Overlapping scans race (new-device alerts duplicated), and one DB error aborts the whole scan

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/discovery/scan_runner.py` line 134 (line numbers refer to main@f79f4ce)

**Problem.** The 60 s loop (main.py:_discovery_loop) and POST /api/scan (routes.py:573) both call run_discovery_scan with no mutual exclusion. Two scans can both see previous is None for the same MAC, so there are two alerts and double port scans. Separately, the write loop has no per-device try/except: one exception (for example IntegrityError from the race on the UNIQUE mac, or sqlite 'database is locked') aborts the loop and get_conn's rollback discards the devices already upserted in that pass. Also the SELECT in run_discovery_scan and the SELECT inside upsert_device are separate reads, so is_new is not authoritative.

**Suggested fix.** Guard run_discovery_scan with a module-level threading.Lock (the manual endpoint returns the last result or 409 if one is running). Make upsert_device return (id, created) and use that to decide whether to alert. Wrap each device in try/except with a SAVEPOINT so one failure is logged and the rest persist.

**Verifier.** _discovery_loop runs run_discovery_scan via to_thread, and POST /api/scan (routes.py:~571) calls it synchronously in the FastAPI threadpool. There is no lock. In run_discovery_scan, the SELECT for is_new and the SELECT inside upsert_device are separate reads, and the write loop has no per-device try/except. A UNIQUE mac collision or a locked DB aborts the loop. I did not reproduce the race live, but the code paths are clear. The window is small in practice, since it needs a manual scan to overlap the 60 s loop on a brand-new device.

**Implementation notes.** Fix: have upsert_device return (id, created) and use that for the alert. Add a module lock in scan_runner. Cited line 134 is about right. Consider also the DNS/other threads using get_conn. For savepoints use `conn.execute('SAVEPOINT x')` per device.

## DISC-07 — Every device is TCP-port-scanned (36 ports) and the whole /24 ARP-probed every 60 seconds

- **Kind:** performance · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/discovery/scan_runner.py` line 110 (line numbers refer to main@f79f4ce)

**Problem.** config.ARP_SCAN_INTERVAL_SECONDS=60 drives the full pipeline: UDP probes to all 254 hosts, an ARP broadcast, mDNS and SSDP queries, then reverse-DNS plus 36 TCP connects to EVERY known device, each cycle. For a household that is continuous port-scan traffic (about 1000+ SYNs/min) that: wakes Wi-Fi power-save phones and IoT radios (battery drain), trips router/IDS 'port scan' alarms, can crash fragile cameras and plugs, and creates 12 x 16 = 192 concurrent threads. The results are also overwritten each time (see DISC-08), so the work buys nothing after the first scan.

**Suggested fix.** Split into a cheap presence tick (neighbor cache plus ARP, about 15-60 s) and an expensive fingerprint pass run only for new devices, devices whose IP/MAC changed, and on a slow schedule (for example every 6-24 h or on demand from the device page). Add jitter and a global rate limit (max 4 hosts at once, max 4 ports in flight per host). Make port scanning opt-out in settings.

**Verifier.** config.COMMON_PORTS has 36 ports. scan_ports uses up to 16 threads per host. The code confirms the per-cycle behaviour: fingerprint_device always calls scan_ports (device_fingerprint.py:236) for every host, and _discover_hosts/_fingerprint_hosts run on the 60 s interval (main.py:34-40). arp_scanner sends UDP to every host each cycle. The 192 concurrent threads figure matches 12 workers x 16. The overwriting-results claim is supported by upsert_device (see DISC-08).

**Implementation notes.** Cited line 110 is off; the relevant call is fingerprint_device in device_fingerprint.py:~236 and the loop in main.py:34. Introduce a slow fingerprint schedule or per-device last_fingerprinted_at gating. Existing tests call fingerprint_device/run_discovery_scan directly, so keep the default behaviour available. Persist the last scan results so skipped hosts keep their ports.

## DISC-08 — Fingerprint evidence is replaced wholesale each scan, so classification flaps and 'type_changed' events spam when a signal is intermittent

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/db/models.py` line 123 (line numbers refer to main@f79f4ce)

**Problem.** upsert_device overwrites open_ports, services, discovery_sources and fingerprint with only the latest scan's observation, and replaces device_type and fingerprint_confidence whenever the new type is not 'unknown'. mDNS/SSDP are single 2-second best-effort listens and sleeping TVs, phones and printers often miss them. A Plex server that scored media_server (mDNS plex + SMB) drops to 'computer' on a scan without mDNS, then flips back, writing 'type_changed' events each time and lowering confidence. open_ports flicker to [] when a device is asleep.

**Suggested fix.** Accumulate evidence: union services/sources/ports over a sliding window (for example 7 days), re-classify from accumulated evidence, and only change device_type when the new score beats the stored one by a margin or the user has not pinned a type. Never lower confidence from a scan that saw strictly less data.

**Verifier.** upsert_device's UPDATE (models.py:123-140) always overwrites open_ports, services, discovery_sources and fingerprint with the latest values, while device_type/confidence only keep the old value when the new type is 'unknown'. A type_changed event is written whenever old and new types are both non-unknown and differ. The mDNS/SSDP dependence is real since classification uses only the current observation. I did not demonstrate flapping end to end with a simulated intermittent signal, but the logic is unambiguous.

**Implementation notes.** Also check the user-pinned type: there is no pin check in upsert_device. Existing tests in tests/test_models or test_fingerprint that assert overwrite behaviour must be updated. Handle confidence separately: only lower it when evidence count did not shrink.

## DISC-09 — Friendly names are never used: mDNS host/instance names, Cast 'fn', AirPlay and SSDP friendlyName are discarded, so most devices have no name

- **Kind:** feature · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `backend/discovery/mdns_scanner.py` line 22 (line numbers refer to main@f79f4ce)

**Problem.** Names come only from socket.gethostbyaddr, which returns nothing on most consumer routers (they do not publish DHCP names to DNS). So hostname is None for most devices and deviceName falls back to model or vendor ('Private / randomized MAC'). Meanwhile available signals go unused: zeroconf ServiceInfo.server ('Johns-iPhone.local.'), the instance names already collected in service_names (stored in fingerprint but never shown), the Google Cast TXT 'fn' (e.g. 'Living Room TV') and 'md', the AirPlay/HomeKit 'name', Hue/Sonos names, and the SSDP LOCATION XML (friendlyName, manufacturer, modelName), which is never fetched (ssdp_scanner stores only the URL). Also IPv6-only mDNS answers are dropped (mdns_scanner.py:82).

**Suggested fix.** Add a display_name field computed with priority: user nickname, Cast fn, SSDP friendlyName, mDNS server minus '.local', DHCP/NetBIOS name, model, '<Type> by <vendor>'. Fetch SSDP LOCATION XML (2 s timeout, 64 KB cap, same-subnet host only) in the fingerprint worker. Strip trailing UUID/hex suffixes and normalize 'Johns-iPhone' to 'John's iPhone'. Do not use the SERVER header as a model. Persist display_name in the devices table and use it in deviceName().

## DISC-10 — Large fingerprint coverage gaps for the most common home devices (Android phones, Echo, Fire TV, Xbox/PlayStation, Samsung/LG TVs, Nest Mini, Kasa/Tapo)

- **Kind:** bug · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/discovery/device_fingerprint.py` line 35 (line numbers refer to main@f79f4ce)

**Problem.** Reproduced with classify_details: Android hostnames ('android-a1b2c3', 'Pixel-7', 'Galaxy-S23') give 'unknown' because the name tokens are the phrases 'android phone', 'pixel phone', 'galaxy phone', which never occur in real hostnames. Amazon (Echo, Fire TV, Kindle), Sony (PlayStation), Microsoft (Xbox), Samsung and Google have no vendor rule, so Echo=unknown and an Xbox at port 3074 or a PS5 at 9295 are unknown. A Samsung TV on 8001/8002 is unknown. 'Google Nest Mini'/'Nest Hub' via Cast become streaming_device instead of smart_speaker/display. HP Inc. is scored printer (HP laptops are the majority of HP OUIs). TP-Link is always router, so Tapo cameras/Kasa plugs score router. Apple with no hostname/mDNS stays unknown (no iPhone/Mac/HomePod from vendor plus ports). The mDNS types _companion-link._tcp and _apple-mobdev2._tcp, which the classifier checks for, are never browsed (SERVICE_TYPES lacks them), so those Apple branches are dead code. Port rules/COMMON_PORTS lack 5555 (ADB), 8001/8002 (Samsung), 3000/3001 (LG webOS), 9295-9297 (PlayStation), 3074 (Xbox), 7000 (AirPlay, in the port list but with no rule), 5900, 37777, 8554, 6668.

**Suggested fix.** Add name patterns (android-, pixel-, galaxy-, oneplus, sm-, iphone, ipad, macbook, desktop-, laptop-, echo-, amazon-, kindle, firetv/aftt, ps4/ps5, xbox, nintendo, roku, chromecast, nest-, google-home, kasa/tapo/hs1xx, ring-). Add vendor rules for Amazon, Sony Interactive, Microsoft, Samsung, Google/Nest, and make Apple/Samsung/Google vendor-only scores mild (phone/tablet/computer ambiguity resolved by other signals). Browse _companion-link._tcp, _apple-mobdev2._tcp, _airplay (already), _androidtvremote2._tcp, _nvstream._tcp, _ssh._tcp, _sleep-proxy._udp, and use zeroconf's _services._dns-sd._udp meta-query to enumerate unknown types. Extend port rules and COMMON_PORTS (5555 should also raise an exposure finding). Make HP/TP-Link vendor scores low and let name/ports decide.

**Verifier.** Reproduced with classify_details: ('Private / randomized MAC','android-a1b2c3',[]) gives unknown 0.0, ('Amazon Technologies Inc.','echo',[]) gives unknown with empty scores, and ('HP Inc.','HP-Laptop',[]) scores computer 10 against printer 7. device_fingerprint.py:184 references _companion-link/_apple-mobdev as tokens, and the SERVICE_TYPES list in mdns_scanner.py has no such types (grep found only the classifier reference). COMMON_PORTS lacks 5555/8001/3074/9295 as stated. I did not individually reproduce the Samsung TV, Xbox or Nest Mini cases, but they follow from the same rule tables.

**Implementation notes.** Cited line 35 is the start of the rule tables, which is fine. Adding ports to COMMON_PORTS increases scan cost (see DISC-07), so do it together with the throttling. Adding vendor rules changes existing test expectations in tests/test_fingerprint.py. Weight Apple/Samsung/Google vendor scores low to avoid wrong phone/computer guesses.

## DISC-11 — Unbounded substring matching causes wrong categories ('Jonas-MacBook' = NAS, 'Spring-iPhone' = doorbell, 'Duplex-Printer' = media server)

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/discovery/device_fingerprint.py` line 134 (line numbers refer to main@f79f4ce)

**Problem.** _apply_rules uses `token in text` on the joined lowercase string. Short tokens match inside ordinary names and vendor strings: 'nas' (Jonas, Dianas, Hanas) gives NAS 12 and beats a MacBook's computer 10; 'ring-' and vendor 'ring' hit 'Spring-', 'Herring', 'Sterling'; 'plex' hits 'Duplex'/'Complex'; 'kasa' hits 'Kasandra'; 'switch' hits any 'switch' name; 'watch', 'server', 'emby' similar. A kid's 'Jonas-MacBook' flagged as a NAS would also misdirect exposure/risk advice.

**Suggested fix.** Tokenize hostnames on [^a-z0-9] and match whole tokens (or token prefixes for things like 'iphone14'); keep substring matching only for long distinctive tokens. Also cap the points from name-only rules and require a second signal for generic words (nas, server, switch, ring).

**Verifier.** Reproduced: ('Apple','Jonas-MacBook',[]) scores computer 15 and nas 12; ('Apple','Spring-iPhone',[]) scores phone 19 with doorbell 12; ('Apple','Duplex-Printer',[]) scores printer 12 and media_server 11. _apply_rules uses `token in text` on the joined string. The final classification was correct in the first two because of stronger tokens, so the user impact is the spurious runner-up score and wrong results when there is no stronger token (e.g. a bare 'Jonas' device with vendor unknown). Real but lower impact than described.

**Implementation notes.** The title examples overstate it: Jonas-MacBook and Spring-iPhone still classify correctly today (computer, phone). A bare 'Jonas-Laptop' style name with weak other signals is where NAS would win. Tokenize on [^a-z0-9] and keep prefix matching for 'iphone', 'macbook' etc. Note the text blob also contains the vendor and model, so match per-field.

## DISC-12 — Uncaught exceptions in the raw ARP path discard the already-collected neighbor results (notably on Windows without Npcap)

- **Kind:** bug · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/discovery/arp_scanner.py` line 271 (line numbers refer to main@f79f4ce)

**Problem.** _raw_arp_scan catches only ImportError, PermissionError, OSError and Scapy_Exception. On Windows (the Electron desktop shell) without Npcap, scapy raises RuntimeError ('Sniffing and sending packets is not available at layer 2') and other platform errors (for example on the scapy import itself) are possible. The exception propagates out of scan(), so _run_source logs it and returns [] AFTER _active_neighbor_scan already succeeded, so the ARP source contributes zero hosts. The resulting scan loses everything except the passive neighbor-cache read.

**Suggested fix.** Catch Exception around the raw scan (log at info once) and return the active-neighbor results. Probe scapy capability once at startup rather than every 60 s, and skip raw ARP entirely when not root/NET_RAW. Pass iface=<detected interface> to srp so multi-homed machines scan the right NIC.

**Verifier.** _raw_arp_scan (arp_scanner.py:92-110) catches only ImportError, then (PermissionError, OSError, Scapy_Exception) around srp. scan() (lines 126-151) computes the active-neighbor results first and then calls _raw_arp_scan with no try/except, so any other exception loses `merged`. _run_source in scan_runner.py:19-24 turns that into []. Scapy's windows module does raise RuntimeError (a RuntimeError is raised at scapy/arch/windows/__init__.py:1027), and I could not run it on Linux. Impact is partial: the separate neighbor_scan source in _discover_hosts still returns the OS ARP table, so only the active sweep results are lost, not everything.

**Implementation notes.** Cited line 271 is wrong (file is 151 lines; the handler is at line 107). Wrap the raw call in `except Exception` and log. Severity is lower than 'medium' because of the independent neighbor-cache source. Also consider that Windows ship builds may not include scapy at all.

## DISC-13 — Scan scales poorly beyond a /24: neighbor-table overflow and single-shot ARP

- **Kind:** performance · **Severity:** low · **Verification:** plausible · **Effort:** medium
- **Where:** `backend/discovery/arp_scanner.py` line 245 (line numbers refer to main@f79f4ce)

**Problem.** The 'privilege-free' probe sends a UDP packet to every host (up to 4094 addresses accepted) from 64 threads, creating up to 4094 neighbor entries. Linux's default gc_thresh3 is 1024, so on a /20 the kernel logs 'Neighbour table overflow', drops entries and evicts the very devices just found. The raw ARP scan is one broadcast with no retry (srp default), so power-saving phones miss it. On a /24 the cost is still a full-subnet sweep every 60 s (see DISC-07). detect_local_subnet also falls back to /24 even when the interface is a /22, and uses only the first global address (so a Docker/VPN address can be chosen first).

**Suggested fix.** Cap the active sweep at 1024 addresses and rely on the neighbor cache plus ARP replies for larger subnets. Use retry=2 on srp, prefer the default-route interface (parse `ip route get 1.1.1.1`) instead of candidates[0], and sweep only on startup and on demand, using passive sources (ARP broadcasts, DHCP, mDNS) between sweeps.

**Verifier.** The code matches the description: the sweep probes every host with up to 64 threads (arp_scanner.py:63-70), the guard is num_addresses > 4096 (line 138), srp has no retry (line 100), and detect_local_subnet takes candidates[0] (line 28-29). The Linux prefix IS preserved, so the 'falls back to /24 even when /22' claim applies only to the non-Linux UDP-route fallback (line 48). The neighbor-table overflow on /20 is a known Linux gc_thresh3 behaviour but I did not reproduce it. Most households are /24, so impact is limited.

**Implementation notes.** Cited line 245 is wrong (file is 151 lines). Clarify that the /24 fallback is only the non-Linux path. Preferring the default-route interface is a worthwhile fix, since candidates[0] can be a Docker or VPN address. Lower the 4096 cap rather than adding new limits.

## DISC-14 — mDNS resolution is serialized and blocking in the browser callbacks, so devices are missed in the 2 s window, and properties from different services overwrite each other

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/discovery/mdns_scanner.py` line 74 (line numbers refer to main@f79f4ce)

**Problem.** add_service calls zeroconf.get_service_info(..., timeout=750) synchronously inside the ServiceBrowser callback thread, so each browser resolves one instance at a time (up to 750 ms each). In a home with several _http/_smb/_hap instances only about 2 resolve before the 2 s sleep ends; unresolved ones are lost, and discover() cancels browsers while resolutions are in flight. Results from different services of one IP are merged with result['properties'].update(...), so a later _http TXT record can overwrite a _googlecast 'md' or 'fn', and 'model' takes the first value seen, which can come from a noisy _http service. Common services are also missing (see DISC-10) and the 2 s listen is shorter than the browser's own retry cadence.

**Suggested fix.** Use AsyncServiceBrowser/ServiceInfo.async_request with a concurrent gather (or hand the work to a small thread pool), extend the browse window to 4-5 s on the first scan and keep one long-lived Zeroconf instance that listens passively and fills the cache continuously instead of building a new one every minute. Store properties keyed by service type and choose the model by service priority (googlecast/airplay/ipp before http).

**Verifier.** add_service (mdns_scanner.py:73-92) calls zeroconf.get_service_info(..., timeout=750) synchronously inside the listener, and discover sleeps only max(0.05, timeout) (default 2.0 s from config) before closing browsers (lines 124-131). Properties are merged with result['properties'].update(properties), so later services overwrite earlier keys such as md/fn, and model takes the first non-empty value. The exact number of instances resolved in 2 s depends on zeroconf's threading (one handler thread per browser), which I did not measure, so the '~2 resolve' figure is an estimate.

**Implementation notes.** Cited line 74 is correct. Keeping a long-lived Zeroconf instance is a bigger change that affects tests that patch the browser. A cheaper fix is to raise the window and key properties by service type.

## DISC-15 — SSDP is a single unbound multicast packet on the default interface, and Windows PCs/phones mis-fingerprint via UPnP types

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/discovery/ssdp_scanner.py` line 186 (line numbers refer to main@f79f4ce)

**Problem.** One M-SEARCH is sent once on whatever interface the OS picks (no IP_MULTICAST_IF, no retry), over lossy UDP; multi-NIC hosts (Docker, VPN, Wi-Fi plus Ethernet) may search the wrong network. Windows laptops with media sharing and many phones advertise MediaRenderer/MediaServer, which the rules classify as streaming_device/media_server at 9 points. 'dial' as a substring also matches unrelated URNs. The SERVER header is used verbatim as a model string, and the first responder's headers win for usn/location.

**Suggested fix.** Bind to the LAN IP and set IP_MULTICAST_IF, send 2-3 times 300 ms apart with ST: upnp:rootdevice plus ssdp:all, and parse the device description XML for the real deviceType, manufacturer and modelName. Lower the weight of MediaRenderer/MediaServer and boost on the XML manufacturer/modelName instead of the SERVER banner.

**Verifier.** ssdp_scanner.discover (lines 45-72) creates a plain UDP socket, sets only IP_MULTICAST_TTL, sends one M_SEARCH with sendto, and never retries or sets IP_MULTICAST_IF. _SSDP_RULES (device_fingerprint.py:72-79) gives streaming_device 9 for 'mediarenderer'/'roku'/'dial' and media_server 9 for 'mediaserver', as stated; 'dial' is a bare substring. The server header fallback to model is in _advertised_model (device_fingerprint.py:~225). The misclassification of Windows PCs is plausible but I did not reproduce it with real responses.

**Implementation notes.** Cited line 186 is wrong (file is 72 lines; sendto is around line 49). Fetching device-description XML adds network calls to scan time, so limit to new devices and use a short timeout.

## DISC-16 — Reverse DNS has no timeout, returns junk or stale names after DHCP churn, and mis-names new devices

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/discovery/device_fingerprint.py` line 104 (line numbers refer to main@f79f4ce)

**Problem.** socket.gethostbyaddr has no timeout; a slow or unreachable resolver blocks a fingerprint worker for 5-30 s per host (12 workers stall the scan; discovery_loop waits on the whole batch). Names returned are used as hostname, and the hostname uses COALESCE(?, hostname) in upsert so a wrong one sticks. After DHCP churn the router's reverse zone may still map the IP to the previous lease holder, so a new phone is named after a retired laptop, and names like '192-168-1-23.lan', '_gateway' or 'localhost' count as hostnames and drive classification and display. DHCP hostnames, NetBIOS and LLMNR are not consulted even though they are the best source for Windows/Android names.

**Suggested fix.** Wrap in a bounded call (ThreadPool with a 1.5 s deadline, or use dnspython with lifetime=1) and reject IP-looking, 'localhost', '_gateway' and the host's own domain names. Prefer, in order: the dnsmasq/ISC lease file when readable, mDNS server name, NetBIOS (UDP 137), then reverse DNS. Store the source of the name and drop a reverse-DNS name when the IP changed owners.

**Verifier.** lookup_hostname (device_fingerprint.py:104-109) calls socket.gethostbyaddr(ip) directly, with no timeout, and catches only herror/gaierror/OSError. It is the only hostname source (grep shows one definition and call). upsert_device uses hostname = COALESCE(?, hostname), so a returned junk or stale name overwrites the stored one on every scan. Nothing filters IP-like names, 'localhost' or '_gateway'. The 5-30 s stall depends on the resolver, and I did not reproduce it.

**Implementation notes.** Cited line 104 is correct. gethostbyaddr cannot be interrupted, so a thread-pool deadline leaves the thread running; prefer dnspython with lifetime. Existing tests may monkeypatch device_fingerprint.lookup_hostname, so keep the function name.

## DISC-17 — Confidence is overstated and unrelated to evidence quality

- **Kind:** quality · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `backend/discovery/device_fingerprint.py` line 196 (line numbers refer to main@f79f4ce)

**Problem.** confidence = 0.35 + 0.035*top + 0.015*margin means a single hostname token (phone=12) gives 0.95 and a lone name rule is shown as '95% confidence' even though anyone can name a device 'iphone'. Unknown with no scores returns 0.0, so 'classified as unknown with 0% confidence' appears in alerts. Ties in score are broken alphabetically (max over (score, name)), so e.g. 'router' beats 'network_switch' and 'phone' beats 'nas' arbitrarily. Name-only signals have the same weight as an actual open Roku control port.

**Suggested fix.** Weight by signal reliability (port/mDNS service/SSDP type > vendor > name), require two independent signal classes for more than 0.8, resolve ties by a priority table, and surface 'low confidence, tap to set the type' in the UI.

## DISC-18 — Port scan fan-out is unbounded across hosts and uses only 0.5 s timeouts, so it is both slow on dead hosts and aggressive on live ones

- **Kind:** quality · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `backend/discovery/port_scanner.py` line 238 (line numbers refer to main@f79f4ce)

**Problem.** Per-host pool of 16 threads times 12 hosts in parallel gives 192 simultaneous connect_ex calls. Hosts that drop SYNs (phones, firewalled PCs) cost ceil(36/16) x 0.5 s = 1.5 s each; offline hosts still in the neighbor cache cost the same every minute. connect_ex swallows all errors as 'closed', and open sockets get no banner/grab, so there is no service identity, only open/closed. Scanned IPs are never validated as private-range, and fingerprint_device scans whatever IP the neighbor cache reports.

**Suggested fix.** Use a shared global semaphore (for example 64 sockets total), skip hosts the neighbor state marks FAILED/STALE-only, confirm IPs are RFC1918/link-local before probing, and consider a short HTTP/Cast/UPnP banner grab on 80/8008/8060 for identity instead of raw port presence.

## DISC-19 — No presence tracking: offline devices are never marked offline, and stale entries appear present for long periods

- **Kind:** design · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `backend/discovery/scan_runner.py` line 134 (line numbers refer to main@f79f4ce)

**Problem.** The scan only upserts; devices not seen are untouched (last_seen is the only signal) and no 'went offline' or 'reconnected' event is generated (the schema even mentions 'reconnected'). Because STALE neighbor-cache entries linger (and the neighbor-cache source is accepted as presence), a device that left hours ago can still be 'found' and have last_seen refreshed. The dashboard cannot show an honest online/offline state and the bedtime/habit insights are built on noisy presence.

**Suggested fix.** Track confirmed presence (ARP reply or REACHABLE state in this scan) separately from 'seen in cache', add an online flag plus last_confirmed_seen, and emit 'disconnected'/'reconnected' events after N missed scans (for example 5).

## DISC-20 — Vendor rules over-generalize and miss common IEEE names

- **Kind:** design · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `backend/discovery/device_fingerprint.py` line 17 (line numbers refer to main@f79f4ce)

**Problem.** Vendor tokens are matched as substrings against the full IEEE registration names: 'intel corporate' marks laptops and also Intel NICs inside NAS/servers/mini-PCs as computers; 'dell', 'lenovo' mark phones/monitors; 'arlo' etc. rely on exact legal names; 'xen' and 'ring' can match inside unrelated vendor strings; 'netgear'/'tp-link'/'cisco' are all 'router' although they make switches, extenders, cameras and plugs. Common IEEE names such as 'Amazon Technologies Inc.', 'Google, Inc.', 'Sony Interactive Entertainment Inc.', 'Microsoft Corporation', 'SAMSUNG ELECTRONICS CO.,LTD', 'Signify Netherlands B.V.', 'Tuya Smart Inc.', 'Hon Hai/Foxconn' are absent or only partly covered. The built-in fallback OUI table has 29 entries and no Samsung, Sony, Microsoft, Roku, Nintendo or Intel despite the docstring promising the 'obvious cases'.

**Suggested fix.** Normalize vendor strings once (strip Inc/Ltd/Co./punctuation, lowercase, map aliases: 'amazon technologies' to Amazon, 'google' to Google, 'signify' to Philips Hue) and drive categories from a vendor-to-(brand, likely types) table with low weights. Expand or bundle a real OUI database (see DISC-01).

## DISC-21 — Device icons/brand, 'what is this?' help and IPv6 gaps are not supported by the data model

- **Kind:** feature · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** large
- **Where:** `backend/discovery/device_fingerprint.py` line 214 (line numbers refer to main@f79f4ce)

**Problem.** The scanner outputs only device_type plus free-text vendor/model, so the dashboard cannot show per-brand icons (Apple/Google/Amazon/Sonos logos) or distinguish iPhone vs iPad vs Mac, Echo vs Fire TV, or PS5 vs Xbox, because the categories are coarse (phone, tablet, computer, smart_speaker, streaming_device, game_console) and a brand/product family field does not exist. IPv6 is unsupported end to end: neighbor scanning uses 'ip -4 neigh', the ARP scanner rejects IPv6, mDNS skips v6 addresses and merge only keys on IPv4. IPv6-only SLAAC devices and hosts that answer only on NDP are invisible to the correlation, and IPv6 privacy addresses are not tied back to the MAC.

**Suggested fix.** Add 'brand' and 'product_family' (for example Apple/iPhone, Amazon/Echo, Sony/PS5) and an icon key to the fingerprint output so the frontend can map them. Parse `ip -6 neigh` (and NDP on macOS/Windows) to attach IPv6 addresses to the same MAC, keep them in a device_addresses table, and let mDNS observations match any of a device's addresses.

## DISC-22 — Discovery tests cover only happy paths; none exercise concurrency, stale IPs, rotation or realistic hostnames

- **Kind:** test-gap · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `tests/test_scan_runner.py` line 1 (line numbers refer to main@f79f4ce)

**Problem.** test_scan_runner has 5 tests, test_fingerprint 12; there is no test for threaded lookup_vendor, merge_discovery_results with conflicting IPs/other-subnet neighbors, first-run alert behavior, concurrent scans, a type-flapping device across scans, Android/Echo/Xbox/Samsung samples, word-boundary matching or the 'Private / randomized MAC' naming. The tests monkeypatch sources and fingerprint_device wholesale, so the failures reproduced in DISC-01, DISC-03 and DISC-11 would pass CI.

**Suggested fix.** Add a table-driven classifier test with 50+ real hostnames/vendors/ports (including the false-positive cases above), a threaded lookup_vendor test (12 threads, expect zero errors), merge tests for stale IPs and out-of-subnet neighbors, and a two-scan test asserting a single alert and no spurious type_changed.

