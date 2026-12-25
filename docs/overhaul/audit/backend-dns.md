# Audit: DNS firewall (backend/dns/*, DNS startup in main.py)

The core pipeline is simple and mostly readable, and some edge cases are handled well: UDP truncation, empty NODATA for custom records, and quiet hours that wrap past midnight. Several problems are serious for a household appliance. Any slow TCP client can stop all DNS (UDP too). SQLite contention can delay or lose answers. A spoofed UDP upstream reply is accepted and cached. The blocklist parser blocks whole domains from cosmetic rules and comment text. A fresh install protects nothing, because no list is ever downloaded and a failed first download is not retried for 24 hours. Per-device allowlists cannot override the community blocklist. Every ad/tracker hit becomes a warning alert and counts as a "threat blocked", which explains the inflated "160 threats blocked today" figure. I reproduced almost everything with scratch scripts under (scratch reproduction script) (t1-t17), using an in-process proxy, a fake upstream and a temp DB. I did not touch the repo or the live instance on port 8000. Feature gaps (DoT/DoH upstream, safe search, DoH-bypass blocking, categories, IPv6 listener) are listed at the end.

## DNS-01 — Slow TCP clients starve the shared 32-thread pool, so all DNS (UDP and TCP) stops

- **Kind:** reliability · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/dns/proxy.py` line 466 (line numbers refer to main@f79f4ce)

**Problem.** UDP and TCP handling share one ThreadPoolExecutor(max_workers=32). _handle_tcp sets connection.settimeout(3), but that applies to each recv(), not the whole message. _receive_exact loops until `size` bytes arrive. A client can claim a 65535-byte message and send 1 byte every 2 seconds, holding a worker for hours. Any LAN device, or a compromised IoT gadget, can take down DNS for the whole house with 32 connections. Connections from non-allowed clients also occupy workers, because the ACL check only runs inside _process after the read. DNS also fails with no useful signal: /health stays 'healthy'.

**Suggested fix.** Use a separate small pool, or asyncio/selectors, for TCP. Enforce a total deadline per connection (about 5s to read the query, with one monotonic deadline across all recv calls). Cap concurrent TCP connections, and cap them per client IP. Check client_is_allowed immediately after accept() and close the socket. Use a bounded queue for the UDP pool (see DNS-02). Support multiple queries per TCP connection with an idle timeout (see DNS-17).

**Verifier.** proxy.py:160 uses one ThreadPoolExecutor(32) for UDP and TCP. _handle_tcp sets settimeout per recv, and _receive_exact loops with no overall deadline, so a drip-feed client holds a worker indefinitely. The ACL check runs only inside _process, after the read. The auditor's reproduction (33 slow connections, UDP unanswered) matches the code.

**Implementation notes.** Severity is high rather than critical because the attacker must be on the LAN, or have the port exposed; the effect is a full household DNS outage. Add a monotonic deadline in _receive_exact. Check client_is_allowed on the accept thread. Use a separate bounded TCP pool or semaphore, with a per-IP cap. Add a test with a slow client.

## DNS-02 — The DNS reply is held back by synchronous SQLite logging, and the executor queue is unbounded

- **Kind:** reliability · **Severity:** high · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/dns/proxy.py` line 401 (line numbers refer to main@f79f4ce)

**Problem.** _process opens three separate SQLite connections per query: _upstreams (when dynamic), the policy read, and the log write. It then does log_traffic plus create_alert_once, and only after that returns the response. PRAGMA busy_timeout is 30000 ms, so any other writer (maintenance DELETE, backup, trust loop, discovery) can hold a cached query for up to 30s. That is well past client timeouts (about 2-5s). Meanwhile the UDP loop calls _pool.submit with no bound, so a flood or DB stall grows the work queue and memory without limit, and stale queries are answered long after clients gave up.

**Suggested fix.** Send the reply first, then log. Better, push log events onto a bounded in-memory queue drained by one writer thread that batches inserts in a single transaction every 0.5-1s. Drop or count log rows if the queue is full, because observability must never delay or block DNS. Read policy, custom records and timezone from a small in-memory snapshot refreshed on settings changes or every few seconds. Use a short busy_timeout (200 ms) on the DNS path. Bound the executor with a semaphore, and drop UDP queries beyond a depth limit.

**Verifier.** _process opens separate get_conn() blocks for policy and logging, and logs before returning the response. _upstreams also opens a connection when dynamic. The UDP loop submits to the pool with no bound. With busy_timeout of 30s a locked DB delays replies, as the auditor measured.

**Implementation notes.** Moving the log after the reply is not enough on its own over UDP. The executor thread is still held, so also add a bounded queue and a batched writer thread. Existing tests that assert log rows exist right after a query need to flush the writer queue. Cache the policy snapshot and invalidate it when settings or policies change.

## DNS-03 — Upstream UDP replies are accepted without checking source, transaction ID or question, which allows cache poisoning

- **Kind:** security · **Severity:** high · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/dns/proxy.py` line 271 (line numbers refer to main@f79f4ce)

**Problem.** _forward creates an unconnected UDP socket, sends the query, and takes the first datagram from any source with recvfrom(65535). It checks neither the source address/port, nor that the header ID equals the query ID, nor that the question section matches. The reply is then cached (up to 1 hour) and served to every device. Cache poisoning needs only the ephemeral source port (about 16 bits of entropy), because the ID is not verified. A malicious LAN device can also race the upstream, since the proxy sends from a socket on the LAN. The cache put at line 305 does not check bailiwick or question either. A poisoned answer for a banking domain would be served to the whole household.

**Suggested fix.** connect() the UDP socket to the upstream, so the kernel filters by source address and port. Randomise the upstream transaction ID per query (do not reuse the client's) and verify response.header.id, qr=1, and that the question section equals the request (case-preserved, for 0x20 mixing). Loop on recvfrom until a valid packet arrives or the deadline passes. Only cache replies that pass these checks. Prefer DoT/DoH upstream (DNS-16).

**Verifier.** _forward uses an unconnected UDP socket and recvfrom, and accepts the first datagram. It never checks source, ID or question. The raw client payload, with the client's ID, is forwarded, so the transaction ID gives no entropy. The reply is passed to cache.put without validation.

**Implementation notes.** Use connect() on the socket. Randomise the upstream ID and rewrite the client ID on the reply. Compare the question section case-insensitively, or exactly if 0x20 is used. Loop recvfrom until the deadline. Validate the TCP fallback reply too. Dropping an invalid reply should count as an upstream failure only after the timeout.

## DNS-04 — parse_blocklist blocks whole domains from adblock cosmetic rules and from words in '!' comments

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/dns/blocklists.py` line 263 (line numbers refer to main@f79f4ce)

**Problem.** The parser only strips '#' comments, then treats every whitespace-separated token as a domain candidate. (a) Cosmetic rules such as `example.com##.banner` or `news.site.com#@#.ad` are cut at '#', which leaves `example.com` and blocks the entire site. These rules mean 'hide one element on this site'. (b) '!' comment lines are tokenised word by word, so `! see example.org for more, e.g. docs` blocks `example.org` and `e.g`. (c) Rules like `||tracker.io$important` (options without '^') are silently dropped. (d) `@@||good.com^` exceptions are ignored, which is fine, but nothing records them. (e) The hosts-address set omits `::1`, `0`, `255.255.255.255` and others. The default sources are hosts and wildcard-domain lists, which are mostly safe, but the Settings screen and HOMERADAR_BLOCKLIST_URLS accept any URL, so users who add EasyList or AdGuard lists get false positives (broken sites).

**Suggested fix.** Detect the format per line. Skip lines starting with '!' or '[' entirely, and skip any line containing '##', '#@#', '#?#' or '#$#'. Handle adblock rules with a regex `^\|\|([a-z0-9.-]+)\^?(\$.*)?$` and ignore @@ rules and rules with paths, wildcards or options that are not plain domain rules. Only take the whole-line token for plain-domain lists, and take the single hostname after the IP for hosts lines. Add unit tests with real EasyList, AdGuard and hosts excerpts.

**Verifier.** I ran parse_blocklist on sample lines. The output was ['ads.net','e.g','example.com','example.org']. `example.com##.banner` blocks example.com, and words from a '!' comment become blocked domains. `||tracker.io$important` is dropped. The code only strips '#' (blocklists.py:54).

**Implementation notes.** Severity is medium: the shipped default lists are hosts or domain lists, so the risk applies only to user-added adblock-format lists. Skip lines starting with '!' or '[', and skip lines containing '##', '#@#', '#?#' or '#$#'. Strip `$options` from `||domain^` rules. Add regression tests.

## DNS-05 — Per-device allowed_domains cannot override the community blocklist, and there is no global allowlist

- **Kind:** bug · **Severity:** high · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/dns/proxy.py` line 376 (line numbers refer to main@f79f4ce)

**Problem.** evaluate_policy returns 'allowed' for a domain on the device's allowlist, but _process then checks `elif decision.blocked` independently, so the community blocklist still returns NXDOMAIN. The UI and docs promise an allowlist. A household that finds a false positive (a smart TV app, a school tool, or a StevenBlack entry like s.youtube.com or adservice.google.com that breaks a site) cannot fix it from the dashboard. 24,590 two-label entries in the downloaded StevenBlack list block every subdomain of that domain. The only escape is editing blocklist.txt, which the next update overwrites.

**Suggested fix.** Compute `allowed = policy allowlist match`, and skip the community-blocklist block when allowed (but not for the device-paused or household-blocked cases). Add a household-wide allowlist table and Settings UI, and apply it before the blocklist, kept across updates. Surface 'unblock this domain' on blocked-traffic rows in the dashboard.

**Verifier.** policy.py:124 returns PolicyDecision(False) for an allowlisted domain. proxy.py:376 then checks `elif decision.blocked` on the community blocklist independently, so the allowlist never overrides it. No household-wide allowlist exists in this code path.

**Implementation notes.** Add an `allowed` flag to PolicyDecision, because the current return of False cannot be told apart from 'no match'. Skip the community-blocklist branch only when the allowlist matches. Keep the paused-device and household-block cases as hard blocks; they are evaluated before the allowlist. A test must cover s.youtube.com-style subdomain matching.

## DNS-06 — Fresh install has no protection and the blocklist sidebar says 'Loading blocklists…' forever; a failed first download is retried only after 24h

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/main.py` line 59 (line numbers refer to main@f79f4ce)

**Problem.** This explains the lead's 'Loading blocklists…' observation. BLOCKLIST_AUTO_UPDATE defaults to false (config.py:61), and deploy/homeradar.env.example sets it false. Nothing ever downloads a list, so domain_count stays 0 and blocklist_metadata stays empty. The live demo instance reports domain_count 0 and sources []. Even with auto-update on, _blocklist_loop sleeps BLOCKLIST_UPDATE_HOURS (24h) after every run, including failures. A Pi that boots before Wi-Fi/NTP is up, or has a bad TLS clock, gets zero protection for a day even though the UI message says 'We'll retry automatically'. No seed list ships with the app. DNS_ENABLED defaults to false and the desktop sets it false, so the default dashboard experience is a DNS firewall that does nothing. The sidebar has no state for 'not downloaded / failed / disabled'.

**Suggested fix.** Download once at first run (setup completion) and after any failure retry with backoff (1 min, 5 min, 30 min, then hourly). Ship a small bundled seed list (a few thousand top malware/phishing/tracker domains) so protection starts at once. Return a status field (never_downloaded, downloading, ok, failed, disabled) from /blocklists and /status, and make the sidebar show a call to action or 'Download now'. Default auto-update to true wherever DNS is enabled.

**Verifier.** config.py:41 sets DNS_ENABLED default false. config.py:61 sets BLOCKLIST_AUTO_UPDATE default false, and deploy/homeradar.env.example:19 also sets it false. main.py _blocklist_loop sleeps BLOCKLIST_UPDATE_HOURS after every run, including failures, and only runs if auto-update is on and URLs are configured. The failure-backoff gap and the never-downloaded state are real.

**Implementation notes.** The sidebar needs a status field from the API (never_downloaded, failed, disabled, ok). Run the first download at setup or startup when URLs are configured. After a failure, retry with backoff and do not wait 24h. A bundled seed list is optional but valuable. The systemd timer path (DNS-13) interacts with this.

## DNS-07 — Every ad/tracker block is logged as a 'warning' threat and raises a per-domain alert, and bedtime blocks are counted as blocked traffic

- **Kind:** ux · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `backend/dns/proxy.py` line 407 (line numbers refer to main@f79f4ce)

**Problem.** This is the root cause of the 'N threats blocked today' inflation. Blocklist hits carry only the single reason 'community blocklist' and threat_level 'warning', with no category (ads, tracker, malware, phishing). All of them raise `Blocked DNS request: <domain>` alerts through create_alert_once, whose dedupe key includes the domain. A smart TV hitting 10 ad domains creates 10 open alerts, and one browsing session floods the Alerts page and drowns real alerts. In addition, was_blocked is set for policy blocks (bedtime, pause), so those inflate the same 'blocked' counter. Retry storms from a paused device make it worse. The alert description names only the device IP.

**Suggested fix.** Store a `block_category` or `block_source` (malware, phishing, ads, tracker, policy) per block. Make the blocklist manager return that category, for example by keeping one domain-to-category dict per source or by using separate lists. Add traffic_logs columns (category, blocked_by). Create alerts only for malware/phishing, and aggregate repeated ad blocks into a counter. Report 'threats blocked' (malware/phishing) separately from 'ads and trackers blocked' and 'paused by schedule'.

## DNS-08 — Upstream failover is incomplete and sticky; a malformed reply, SERVFAIL or REFUSED does not fail over, and a recovered upstream is never retried

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/dns/proxy.py` line 266 (line numbers refer to main@f79f4ce)

**Problem.** (a) _forward only catches OSError. A short or garbage reply makes DNSRecord.parse raise DNSError, which aborts the loop without trying the next upstream, and the client gets SERVFAIL. (b) A SERVFAIL or REFUSED rcode from an upstream is returned as is, with no failover. (c) _upstreams sorts by (failures, latency). After one blip on the primary, its failures=1 sorts it behind the secondary, which then always goes first. The primary is never queried again, so its failures never decay and it never recovers, even if it was the preferred or faster server. A dead server costs the full 3s timeout on every miss, because there is no hedging or health probe. (d) IPv6 upstream addresses pass validation but fail on an AF_INET socket with gaierror. (e) The dynamic read of the setting happens in _upstreams on every call, including inside the wait branch of _resolve (line 299).

**Suggested fix.** Wrap parse and validation in the try and treat malformed replies and SERVFAIL as failures. Add exponential-decay scoring with a 'penalty until' timestamp, so a failed upstream is retried after 30-60s. Send a periodic health probe (for example a lookup of '.' or a root NS) to each upstream. Consider hedged requests, sending to the second upstream after about 150 ms. Support AF_INET6 sockets or reject IPv6 upstreams at validation.

**Verifier.** _forward catches only OSError, and DNSRecord.parse is inside the try. A DNSError from a malformed reply propagates out of the loop, so the next upstream is never tried. _upstreams sorts by (failures, latency). After a blip the primary has failures=1 and sorts last, so it is never queried and its failures never decay. The socket is AF_INET only, so IPv6 upstreams fail.

**Implementation notes.** Catch Exception around parse, or catch DNSError as well as OSError. Treat SERVFAIL as a failure only if another upstream remains, and return it if all fail. Use time-based decay or a retry-after timestamp. Reject IPv6 upstreams at validation unless AF_INET6 sockets are added. Check existing tests for upstream ordering.

## DNS-09 — Non-queries are processed: QR=1 packets and non-QUERY opcodes are answered or forwarded, and extra questions are never inspected

- **Kind:** bug · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/dns/proxy.py` line 44 (line numbers refer to main@f79f4ce)

**Problem.** inspect_query never checks header.qr or header.opcode, and only the first question is evaluated. (a) A packet with QR=1 (a response) is answered with another response, so two reflecting servers can ping-pong, and a spoofed source from an allowed range gets a reflection. (b) UPDATE or NOTIFY opcodes are forwarded upstream as a query. (c) error_response rebuilds the header and drops the opcode. (d) With QDCOUNT=2 and a blocked second question, the packet is forwarded upstream and answered NOERROR, which bypasses blocklists for multi-question queries (rare in practice, but trivially crafted).

**Suggested fix.** Drop packets with qr=1. Reply NOTIMP to any opcode other than QUERY. Reply FORMERR when qdcount != 1 (the standard resolver behaviour). Reject over-long names (more than 253 octets) early.

**Verifier.** inspect_query evaluates only questions[0] and never checks header.qr, opcode or qdcount. error_response rebuilds the DNSHeader without the opcode, so a QR=1 packet gets a response and UPDATE or NOTIFY opcodes are processed as queries.

**Implementation notes.** Impact is small in a LAN-only resolver. Drop qr=1 packets silently. Return NOTIMP for non-QUERY opcodes and FORMERR when qdcount != 1. Do this before the ACL and policy work so it costs little.

## DNS-10 — Cache is keyed without the DO/CD/RD bits, has no negative caching, stores whole replies including the first client's EDNS state, and has no TTL floor

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/dns/cache.py` line 48 (line numbers refer to main@f79f4ce)

**Problem.** (a) The key is (qname, qtype, qclass) only. A reply cached for an EDNS+DO client (with RRSIGs and the AD bit) is served to non-DNSSEC clients, and a reply fetched without DO is served to DNSSEC-aware clients, which then cannot validate. (b) put() refuses anything but NOERROR with answers, so NXDOMAIN and NODATA answers are never cached. Every repeat lookup of a non-existent name (very common: search-domain suffix tries, captive-portal probes, typos, mDNS .local leakage) goes to the network, and with the unbounded inflight logic every waiter sends its own query. (c) The cached packet keeps the first client's OPT record, so a plain client receives an OPT it did not ask for (confirmed). (d) The TTL is the minimum of the answer RRs and does not look at CNAME chains. (e) There is no minimum TTL, so a TTL of 0-5s means no caching. (f) No serve-stale on upstream failure. (g) The cached packet is fully re-parsed and re-packed on every hit.

**Suggested fix.** Include (do_bit, cd) in the key, and strip or rebuild the OPT record per client. Implement RFC 2308 negative caching using the SOA minimum, with a cap of about 5-15 min. Add min_ttl (30s) and serve-stale (RFC 8767) for outages. Cache pre-packed bytes and patch the ID and TTLs at fixed offsets to avoid the parse and pack round trip.

**Verifier.** cache.py put() returns False for any rcode other than NOERROR and for responses with no answer records, so NXDOMAIN and NODATA are never cached. The key comes from cache_key(payload) (qname, qtype, qclass), with no DO or CD bits. The whole reply, including the first client's OPT record, is stored.

**Implementation notes.** Negative caching needs the SOA minimum from the authority section, capped. Add the DO bit to the key, or strip and rebuild the OPT record per client. Update the cache tests that assert NXDOMAIN is not cached. Serve-stale and the min TTL are optional extras.

## DNS-11 — Blocked replies are bare NXDOMAIN with no SOA, no EDNS echo and no Extended DNS Error, and blocked AAAA/HTTPS/SVCB take the same NXDOMAIN path

- **Kind:** bug · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/dns/proxy.py` line 58 (line numbers refer to main@f79f4ce)

**Problem.** Because the authority section is empty, RFC 2308 says clients cannot negatively cache the reply. Browsers, apps and smart TVs retry blocked names aggressively, which multiplies DNS volume, log rows (DNS-02) and alert/was_blocked counts. NXDOMAIN for a blocked name is also semantically wrong for sibling types: an NXDOMAIN on a name that has a CNAME, or for types like HTTPS/SVCB, can make clients conclude the whole name is gone, and some resolvers then assume the parent zone is empty (RFC 8020), wrongly 'blocking' sibling labels in strict resolvers. There is no EDE code 15 ('Blocked') or 17 ('Filtered'), so clients and the block page cannot tell a blocked query from a real NXDOMAIN. The request's OPT record is not echoed, contrary to RFC 6891, and the opcode is dropped.

**Suggested fix.** Return NOERROR+NODATA for AAAA/HTTPS/SVCB and 0.0.0.0/:: (or NXDOMAIN) for A/AAAA, always with a synthetic SOA (TTL 60-300) and an EDE option. Echo the client's OPT with a matching UDP size. Choose one policy deliberately (the common choice is a 0.0.0.0 A answer and :: AAAA answer with a short TTL so apps fail fast instead of retrying). Offer a 'block page' mode using a household-hosted IP for child profiles.

**Verifier.** error_response builds a bare header with no authority record, no OPT echo and no EDE, and blocked_response calls it with NXDOMAIN. proxy.py:376-383 uses this for every blocked query type, including AAAA and HTTPS.

**Implementation notes.** The behaviour is a design choice used by many DNS blockers. The real gain is a synthetic SOA so clients can negatively cache, plus an EDE. Returning 0.0.0.0 or :: is a policy change and must match what the UI and docs say. Existing tests assert NXDOMAIN, so update them.

## DNS-12 — Blocklist download is unsafe and unvalidated: 50 MB silent truncation, HTTPS-to-HTTP redirects, no sanity checks, no total deadline, concurrent updates

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `backend/dns/blocklists.py` line 388 (line numbers refer to main@f79f4ce)

**Problem.** (a) response.read(50_000_000) silently truncates, so a cut-off last line can add a bogus domain and nothing flags the truncation. Memory use is the 50 MB bytes, the decoded str, the splitlines list and the set at once, which is hundreds of MB on a Pi. Measured: 275k domains took 13.4s to parse with a 32 MiB steady and 49 MiB peak set. (b) urllib follows redirects, including https to http (and ftp), so the 'HTTPS only' check in _validated_https_url is bypassable by a redirect (code reading; urllib's default redirect handler allows http, https and ftp targets). (c) timeout=30 is per socket operation, not a total, so a slow-drip server can stall the update thread indefinitely. (d) A 200 response with an HTML error page parses to 0 domains and is recorded as status 'ok'. A source that suddenly shrinks (for example 95%) is accepted and replaces the list. No min-count, content-type, ETag/If-Modified-Since or size-shrink guard. (e) No lock around update(): the scheduled loop, POST /blocklists/update and scripts/update_blocklists.py can run concurrently. (f) User-supplied URLs (settings/env) accept any HTTPS host, including LAN hosts. (g) The domain count reported is the merged count and the per-source count is not clearly de-duplicated. (h) Domains from a source that fails are kept forever (merged |= self._domains), so a source you remove or that is permanently dead never expires its entries.

**Suggested fix.** Stream with a total deadline and a hard byte limit that raises instead of truncating. Use a custom HTTPRedirectHandler that only follows https to the same or another HTTPS host. Use ETag/If-Modified-Since and require a minimum plausible domain count, plus a maximum shrink ratio versus the previous list, before swapping. Hold an update lock. Expire the 'kept' domains of failed sources after a grace period. Parse line by line from the stream instead of building the whole text.

**Verifier.** blocklists.py:186-189 calls urllib.request.urlopen with the default opener, so redirects are followed, and Python's HTTPRedirectHandler allows http, https and ftp. It then does response.read(50_000_000), which silently truncates. timeout is per socket operation. There is no minimum-count or shrink check, and no lock around update(). I read the code but did not live-test the redirect.

**Implementation notes.** A custom redirect handler should allow https targets only. Make the read raise when the limit is reached by reading one byte more than the cap. Hold a threading.Lock in update(). Reject an empty or shrunken list (for example 0 domains from a 200 response). The blocklist.txt file is shared with scripts/update_blocklists.py, so a cross-process lock or atomic replace matters.

## DNS-13 — Running service never sees a blocklist updated by the separate systemd timer process

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/dns/blocklists.py` line 355 (line numbers refer to main@f79f4ce)

**Problem.** The Debian install enables homeradar-blocklists.timer, which runs scripts/update_blocklists.py in a separate process. That process writes blocklist.txt atomically, but the long-running service only loads the file at start (BlocklistManager.__init__) and when its own update runs. With HOMERADAR_BLOCKLIST_AUTO_UPDATE=false (the shipped deploy/homeradar.env.example), the service never reloads, so the timer's work is ignored until the next restart. If the service started before the first download, it runs with 0 domains indefinitely, while /blocklists metadata (written by the timer) shows a successful update.

**Suggested fix.** Re-stat the file every minute (mtime/size check) in the existing loop or on each is_blocked call, and reload on change. Alternatively, have the timer unit call POST /blocklists/update on localhost instead of a second process.

**Verifier.** BlocklistManager loads the file only in __init__ and in its own update(). The systemd timer runs a separate process, and AUTO_UPDATE is false in deploy/homeradar.env.example. The running service therefore never sees the timer's new file. The auditor's two-instance reproduction matches the code.

**Implementation notes.** Re-stat the file's mtime in the existing loop, or on is_blocked at most once a minute, and reload on change. Also make sure the metadata the timer writes does not claim success while the service holds 0 domains.

## DNS-14 — Device attribution by IP alone: duplicate IPs, no index, and unknown IPs bypass all policy

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/dns/proxy.py` line 368 (line numbers refer to main@f79f4ce)

**Problem.** find_device_by_ip does `SELECT * FROM devices WHERE ip = ?` with no index, no ORDER BY and no LIMIT. When a DHCP lease moves from one device to another and the old row has not been refreshed, two rows share the IP and the first row wins arbitrarily. Its policy, its is_authorized=2 (household block) and its traffic attribution are applied to the wrong person. A device with an IP not yet discovered (or any child who sets a static IP) gets no policy at all, so bedtime and pause are trivially bypassed. There is no per-query MAC lookup and no IPv6 handling.

**Suggested fix.** Add `CREATE INDEX idx_devices_ip ON devices(ip)`. Resolve conflicts by last_seen DESC (and clear the stale row's IP when a new device claims it). Consider a default policy for unknown IPs, or optional 'strict mode' (new unknown devices get a restricted profile). Look up via an in-memory ip-to-device map refreshed by discovery rather than a per-query SQL call.

**Verifier.** models.py:257 find_device_by_ip runs `SELECT * FROM devices WHERE ip = ?` with no ORDER BY or LIMIT, and a grep of db/*.py found no idx_devices_ip. If two rows share an IP the result is arbitrary. An unknown IP gets policy None, which is the no-policy path.

**Implementation notes.** Add the index in the schema and migrations. Use ORDER BY last_seen DESC LIMIT 1. Consider clearing a stale device's IP when discovery assigns that IP to another device. Tests need a duplicate-IP fixture.

## DNS-15 — Policy domain rules are not validated, so wildcard, URL and bare-name rules are silently ignored

- **Kind:** quality · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `backend/api/routes.py` line 160 (line numbers refer to main@f79f4ce)

**Problem.** DevicePolicyUpdate accepts any strings in blocked_domains and allowed_domains. _domain_matches re-runs normalize_domain on every entry on every query (slow, and it rebuilds the parent set), and rules that normalize to None never match. A parent who types '*.tiktok.com', 'https://www.tiktok.com/', 'tiktok', or '.tiktok.com' sees the rule saved but never enforced. Entries like 'www.tiktok.com' block only that host and not the sibling hosts, which is a surprise.

**Suggested fix.** Normalise on save (strip scheme, path and leading '*.'/'.', lowercase, IDNA-encode) and reject invalid entries with a clear 422 message. Store the normalised set and match with a set lookup per label suffix. Show the normalised form back to the user.

## DNS-16 — Upstream is plaintext UDP/TCP on port 53 only; no DoT/DoH, no DNSSEC validation

- **Kind:** feature · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** large
- **Where:** `backend/dns/proxy.py` line 260 (line numbers refer to main@f79f4ce)

**Problem.** Every query the household makes leaves the house in cleartext to 1.1.1.1/9.9.9.9. Their ISP can see, log and tamper with it, and DNS-03 shows poisoning is feasible. For a security appliance placing in a national app challenge, encrypted upstream is table stakes (Pi-hole and AdGuard Home both offer it). Only IP literals are accepted for upstream settings (_normalize_upstreams), so DoT or DoH hostnames cannot be configured.

**Suggested fix.** Add DoT (TLS to port 853, with connection reuse and SNI/pinning by hostname) first, DoH second, using the stdlib ssl module or httpx/h2. Allow `tls://1.1.1.1#cloudflare-dns.com` or provider presets in Settings. Optionally request DO and trust the AD bit from a validating upstream, and surface it in the UI.

## DNS-17 — TCP handler answers only one query per connection and resets pipelined queries

- **Kind:** bug · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/dns/proxy.py` line 466 (line numbers refer to main@f79f4ce)

**Problem.** RFC 7766 requires servers to accept multiple queries on one TCP connection and to keep it open for a short idle timeout. _handle_tcp reads one message and closes, so DoT forwarders, systemd-resolved, and any client that reuses the connection get a reset on the second query. It has no EDNS-TCP-keepalive, no handling of TC retry bursts, and the 'size <= 0' return path silently closes the connection with no FORMERR.

**Suggested fix.** Loop reading framed messages until idle timeout (about 10s) or a cap of 100 queries, answering in order. Combine with the connection deadlines from DNS-01.

**Verifier.** _handle_tcp reads one framed message, answers once and exits the `with connection` block, which closes the socket. A second pipelined query on the same connection gets a reset. A size of 0 returns without any reply.

**Implementation notes.** Loop with an idle timeout and a query cap. It shares the deadline work in DNS-01, so implement them together. Keep a per-message read deadline.

## DNS-18 — No DoH/DoT bypass protection, safe search, per-category blocking or per-device profiles

- **Kind:** feature · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** large
- **Where:** `backend/dns/proxy.py` line 380 (line numbers refer to main@f79f4ce)

**Problem.** A family-protection DNS firewall is trivially bypassed. Browsers use DoH to cloudflare-dns.com, dns.google and others (public DoH domain lists exist). Firefox's canary domain use-application-dns.net and Apple's mask.icloud.com / mask-h2.icloud.com are not answered with NXDOMAIN, so Firefox and iCloud Private Relay silently route around Home Radar. Port 853 (DoT) and hard-coded 8.8.8.8 are only blockable at the router. Beyond bypass: no safe-search enforcement (CNAME www.google.com to forcesafesearch.google.com, Bing strict, YouTube restrict.youtube.com, DuckDuckGo safe), no per-category blocking (ads, trackers, malware, adult, social, gambling) with per-device profiles, no 'pause for 1 hour' (the only pause is a permanent internet_enabled toggle, so a parent forgets to re-enable), and no per-day-of-week schedules.

**Suggested fix.** Ship a built-in 'bypass' list (public DoH resolvers and canary domains) that returns NXDOMAIN for the canary domains and blocks DoH hostnames when enabled. Add safe-search rewriting (synthesise CNAME + A from a rewrite table, per device toggle). Keep sources as named categories (ads, trackers, malware, adult, etc.) and allow per-device category sets. Add `paused_until` with expiry and schedules per weekday. Document in the UI that port 53/853 blocking needs a router rule, and offer a DHCP-takeover option.

## DNS-19 — Request coalescing (_inflight) shares nothing for uncacheable replies and can wait the full timeout

- **Kind:** reliability · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `backend/dns/proxy.py` line 284 (line numbers refer to main@f79f4ce)

**Problem.** When the first request for a name is the owner, waiters block in event.wait(...) for up to DNS_TIMEOUT_SECONDS * number of upstreams. When the owner's reply is uncacheable (NXDOMAIN, NODATA, TTL 0, SERVFAIL), the waiters wake up, find nothing in the cache and each send their own upstream query. That defeats the coalescing exactly for the repeat-heavy negative lookups. Waiters also hold pool threads for the whole duration. An exception in the owner leaves waiters to repeat the same failure serially, each with a full timeout.

**Suggested fix.** Have the owner publish its response object in the inflight entry (a Future) so waiters reuse the result, including negative results and failures.

**Verifier.** In _resolve, waiters re-read the cache after event.wait. Because NXDOMAIN, NODATA and SERVFAIL are never cached (cache.put), each waiter then calls _forward itself. The wait is up to timeout times the number of upstreams and holds a pool thread. If the owner throws, the waiters repeat the failure serially.

**Implementation notes.** Replace the Event with a Future-like object that carries the result or the exception. Remove the inflight entry in finally. Waiters must rewrite the transaction ID in the shared reply.

## DNS-20 — Weak client ACL and resource limits: no rate limiting, is_private includes TEST-NET ranges, REFUSED replies still cost a worker

- **Kind:** bug · **Severity:** low · **Verification:** plausible · **Effort:** medium
- **Where:** `backend/dns/proxy.py` line 122 (line numbers refer to main@f79f4ce)

**Problem.** There is no per-client rate limit, so one device in a loop (or a spoofed LAN source) can consume all 32 workers and the SQLite writer. client_is_allowed uses ipaddress.is_private, which also treats documentation and benchmark ranges (192.0.2.0/24, 198.51.100.0/24, 198.18.0.0/15, 240.0.0.0/4) as private. REFUSED is sent to public sources at the cost of a thread, so an open-port deployment (UDP 53 port-forwarded by accident) is used as a reflector with about 1:1 amplification and as a thread sink. The bind is AF_INET only, and the IPv6 branches of client_is_allowed are dead code.

**Suggested fix.** Check the ACL on the receiving thread before queuing and silently drop (do not reply) for non-allowed sources. Add a token-bucket limit per client IP (for example 100 qps burst, 50 sustained) and a global queue limit. Restrict allowed ranges to RFC1918, ULA, link-local, loopback and CGNAT explicitly, or to the detected local subnets. Add a dual-stack listener (AF_INET6 with IPV6_V6ONLY off) so IPv6 clients (RDNSS-advertised) can use Home Radar.

**Verifier.** The code confirms the ACL runs inside _process after the work is queued, that there is no rate limiting, and that the sockets are AF_INET only. client_is_allowed uses ipaddress.is_private, which includes TEST-NET and benchmark ranges. The practical impact is low and I did not reproduce the reflection claim. Public-source clients are refused by default, and the TEST-NET and IPv6 points matter little for a home LAN.

**Implementation notes.** Do the ACL check and rate limit on the receive thread, and drop silently. This overlaps DNS-01 and DNS-02. IPv6 listener support is a separate feature. Tests for client_is_allowed need updating if the ranges are narrowed.

## DNS-21 — Test suite does not cover the failure modes above and has no policy.py or blocklist-parser tests

- **Kind:** test-gap · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `tests/test_dns_proxy.py` line 1 (line numbers refer to main@f79f4ce)

**Problem.** tests/test_dns_proxy.py has 23 tests, covering framing, truncation, and a TCP round trip with a fake socket. There is no test for: slow or idle TCP clients, spoofed or mismatched upstream replies, malformed upstream replies and failover, allowlist-versus-community-blocklist precedence, cosmetic and comment lines in adblock lists, multi-question, QR=1 and non-QUERY packets, negative caching, DB lock contention latency, concurrent update() calls, or blocklist reload from another process. There is no DNS fuzz or property test (random bytes into _process must never raise, never hang, and always yield a bounded reply).

**Suggested fix.** Port t1, t3, t4, t8, t9, t10, t16 and t17 into the repo as regression tests once fixed. Add a hypothesis/random-bytes fuzz test on _process and parse_blocklist, and real-list fixtures for hosts, domains and adblock formats.

