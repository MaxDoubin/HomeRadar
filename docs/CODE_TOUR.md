# Code tour: ten stops through Home Radar

[En español](es/RECORRIDO_CODIGO.md)

For students and anyone who wants to learn from a real program. Each stop explains one idea,
points at the exact files, and ends with a small exercise. You can do them in any order; the
first three belong together. Most take ten to twenty minutes.

You should know a little Python. Stop 10 also uses JavaScript. No stop needs a home network.

**Get ready.** You need Python 3.11 or newer and, the first time, [Node.js](https://nodejs.org/en/download)
20 or newer. From the project folder:

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
.venv/bin/python scripts/demo.py
```

On Windows type `python` instead of `python3`, and `.venv\Scripts\python` instead of
`.venv/bin/python` (also `.venv\Scripts\pip` for `.venv/bin/pip`).

Leave the demo running in one terminal and work in another. Where an exercise shows Python,
start `.venv/bin/python` in the project folder and type it in. You cannot break anything:
`git checkout .` throws your changes away. (That is worth knowing before you start. It also
throws away changes you wanted to keep.)

## 1. The journey of one lookup

When you open a website, your phone first asks "what is the address of `example.com`?".
Home Radar is the program that answers. Everything it blocks, it blocks here, by answering
"there is no such site".

- [`backend/dns/proxy.py`](../backend/dns/proxy.py): follow `_udp_loop` (a packet arrives),
  `_handle`, `_prepare` (who is asking, and may they?), `_resolve` (ask the outside world or
  the cache), `_finish` and `_send_udp`. `_record` writes it down for the dashboard.
- [The request flow](ARCHITECTURE.md#request-flow-one-dns-query) as a diagram.

**Exercise.** Ask the demo for a blocked name with
`dig -p 5354 @127.0.0.1 doubleclick.net`, or without `dig` with the Python line below. (If
port 5354 was taken, the demo uses another one; the Protection page shows it.) The answer contains the name
`blocked.homeradar.invalid`. Find the function that puts it there, and find out why it is
useful: which other file looks for it?

```bash
.venv/bin/python -c "from dnslib import DNSRecord; print(DNSRecord.parse(DNSRecord.question('doubleclick.net').send('127.0.0.1', 5354)))"
```

## 2. One place that decides

A household has many rules, and they can disagree: a bedtime, an allowed site, a block list.
If each part of the program decided for itself, the log and the screen would contradict each
other. So there is one function, `decide()`, with the rules in a fixed order.

- [`backend/dns/decision.py`](../backend/dns/decision.py): read `decide()` from top to bottom.
  It returns not just yes or no but also the reason, which is what the dashboard shows.
- [`frontend/src/components/DecisionSteps.jsx`](../frontend/src/components/DecisionSteps.jsx):
  the same rules as questions a family can read, under **Protection**, Check a website.
- [`tests/test_decision_matrix.py`](../tests/test_decision_matrix.py): the combinations,
  written as tests.

**Exercise.** Predict the answer before you run this. The device's internet is paused, but
the site is on its allowed list. Who wins, and which line decides it?

```python
from backend.dns.decision import QueryContext, decide
decide(QueryContext("example.com", policy={"internet_enabled": False, "allowed_domains": ["example.com"]}))
```

## 3. Searching a million names quickly

Block lists have hundreds of thousands of entries. An old laptop still has to check one in
far less time than you would notice. The trick is a `set`: looking something up in it takes
about as long with ten entries as with a million.

- [`backend/dns/blocklists.py`](../backend/dns/blocklists.py): `parse_blocklist` accepts
  several file formats, and `query_suffixes` turns `a.b.example.com` into the few names worth
  looking up.
- [`backend/dns/category_lists.py`](../backend/dns/category_lists.py): one list for each kind
  of website, and where each comes from.

**Exercise.** Which of these lines end up in the set, and in what form? Why is `localhost`
missing? Then use `query_suffixes("a.b.ads.example.com")` to explain why blocking
`ads.example.com` also blocks everything below it, but not `example.com`.

```python
from backend.dns.blocklists import parse_blocklist
parse_blocklist("""
0.0.0.0 ads.example.com
||tracker.example.net^
*.spy.example.org
127.0.0.1 localhost
""")
```

## 4. A tracker in disguise

A website can say "`metrics.shop.example` is just another name for `tracker.example`". If you
only check the first name, the tracker gets in. So Home Radar also checks the names an answer
points at, with the same `decide()` from stop 2.

- [`backend/dns/cache.py`](../backend/dns/cache.py): `alias_targets` collects those names.
- [`backend/dns/proxy.py`](../backend/dns/proxy.py): `_screen_aliases` and `_alias_decision`
  judge them. Read what happens when the family allowed the first name themselves.
- [`SECURITY.md`](../SECURITY.md#fixed) lists this under `DNS-FZ-13`: it was a real gap, found
  by a program that sends odd messages on purpose.

**Exercise.** Make `alias_targets` return `()` right away, as if this protection did not
exist, and run the tests below. Read the names of the ones that fail: they describe what you
just broke. Then undo it.

```bash
.venv/bin/python -m pytest tests/fuzz/test_dns_fuzz_regressions.py -k cname
```

## 5. How a device gets its name

A phone rarely says "I am a phone". Home Radar collects hints (who made the network chip,
which services it offers, what it calls itself), gives each hint points, and says how sure it
is. When the hints are weak, the honest answer is "unknown".

- [`backend/discovery/device_fingerprint.py`](../backend/discovery/device_fingerprint.py):
  `classify_details` adds up the points.
- [`backend/discovery/classifier_data.py`](../backend/discovery/classifier_data.py): the hints
  themselves, as plain tables you can extend.
- [`backend/discovery/naming.py`](../backend/discovery/naming.py) and
  [`backend/insights/naming.py`](../backend/insights/naming.py): which of several names to show.

**Exercise.** Compare these. Why does the first give up although Amazon makes it, and what do
the numbers in the last one stand for? Then find a device in your home that the tables do not
know, and add a rule and a test for it in
[`tests/test_classifier.py`](../tests/test_classifier.py).

```python
from backend.discovery.device_fingerprint import classify_details
classify_details("Amazon Technologies Inc.", None, [])
classify_details("Amazon Technologies Inc.", "kindle-fire", [])
classify_details("Hewlett Packard", None, [631, 9100])
```

## 6. Bedtime, and why clocks are hard

"Offline from 9 PM to 7 AM" sounds easy until you notice that 7 is smaller than 21, that 2 AM
on Saturday still belongs to Friday night, and that clocks change twice a year.

- [`backend/dns/policy.py`](../backend/dns/policy.py): `in_window` is three lines long and
  handles midnight. `active_span` deals with school nights and weekends.
- [`backend/family.py`](../backend/family.py): `compute_pause_until` decides when "until
  tomorrow" ends.

**Exercise.** On paper, work out `in_window(time(21), time(7), now)` for 11 PM, 6:59 AM, 7 AM
and noon. Then check yourself with `from datetime import time` and
`from backend.dns.policy import in_window`. What does it return when start and end are equal,
and which function makes sure that never happens?

## 7. A grade you can argue with

Many products show a score that nobody can explain. Here every lost point has a reason, and
the page lists what would win it back.

- [`backend/monitor/household_grade.py`](../backend/monitor/household_grade.py): the rules are
  in the comment at the top; `household_grade()` follows them.
- [`backend/monitor/trust_scoring.py`](../backend/monitor/trust_scoring.py): `score_device`
  does the same for one device.
- [How the scores are calculated](TRUST_SCORE.md) says it in words.
- [`tests/test_score_properties.py`](../tests/test_score_properties.py) checks promises
  instead of examples, such as "the points always add up".

**Exercise.** A home has eight devices, two of them never reviewed, and one open critical
alert. Everything else is perfect. Which letter does it get? Is that fair? Change the weights
to what you think is right, run `.venv/bin/python -m pytest tests/test_household_grade.py`,
and read which promises your version breaks.

## 8. Noticing what is unusual

A camera that suddenly sends a lot of data at 3 AM is worth a look. No fixed limit fits every
device, so Home Radar learns each device's own rhythm with an *isolation forest*. The idea:
cut the data at random places, again and again. A point that stands apart is alone after a few
cuts; a normal one takes many.

- [`backend/monitor/habits.py`](../backend/monitor/habits.py): the class `IsolationForest` is
  written in plain Python, without a library, so you can read all of it. `features` turns an
  hour into numbers, and `explain` puts the result into words.

**Exercise.** Teach it 200 ordinary hours and ask about four others. The last two get the same
score although one is a hundred times larger. Why? (Think about where the random cuts can be.)

```python
import random
from backend.monitor.habits import IsolationForest
rng = random.Random(1)
usual = [[rng.gauss(10, 2), rng.gauss(5, 1)] for _ in range(200)]
forest = IsolationForest().fit(usual)
for hour in ([10, 5], [14, 7], [60, 20], [6000, 2000]):
    print(hour, round(forest.score(hour), 2))
```

## 9. Who may ask, and who may not

Home Radar knows which websites a family visits. Another device on the Wi-Fi must not be able
to read that. The line between "may" and "may not" is called a trust boundary, and it should
be in one place where you can check it.

- [`backend/security.py`](../backend/security.py): every request passes
  `ApplianceSecurityMiddleware`. `authorization_decision` is the rule; `loopback_trusted`
  decides whether a request really comes from the appliance's own screen.
- [`backend/pairing.py`](../backend/pairing.py): six-digit codes, and why guessing them does
  not work.
- [`tests/test_trust_boundary_review.py`](../tests/test_trust_boundary_review.py) asks every
  single address as a stranger, also the ones added next year.
- [`SECURITY.md`](../SECURITY.md#threat-model): what this protects against, and what not.

**Exercise.** Run this for `/devices`, `/health` and `/pair/local-token`, with each
combination of `local` and `token_valid`. Then work out how many codes an attacker can try in
an hour with the limits in `pairing.py`, and compare that with a million possible codes.

```python
from backend.security import authorization_decision
authorization_decision("/devices", local=False, token_valid=False)
```

## 10. How a sentence becomes Spanish

Many families read Spanish better than English. In the code every sentence is written in
English inside `t("...")`, and a dictionary holds the Spanish one. If a translation is
missing, the English shows, and nothing breaks.

- [`frontend/src/lib/i18n.js`](../frontend/src/lib/i18n.js): `t()` is only a few lines. `tc()` is for
  words that need two different translations.
- [`frontend/src/i18n/es/`](../frontend/src/i18n/es/): the dictionaries.
- [`frontend/src/lib/backendText.js`](../frontend/src/lib/backendText.js): sentences that the
  Python side writes, with names and numbers inside, are recognized by their pattern.
- [`frontend/src/i18n/dictionaries.test.js`](../frontend/src/i18n/dictionaries.test.js) reads
  the program itself and fails when a sentence has no translation.

**Exercise.** In [`frontend/src/pages/Traffic.jsx`](../frontend/src/pages/Traffic.jsx) change
`t("Website lookups")` to `t("Website lookups today")`. In `frontend/`, run `npm ci` once and then
`npx vitest run src/i18n/dictionaries.test.js`. Read the message, add the translation and make
the test pass. Restart the demo with `--rebuild` to see your sentence in both languages.

## Where to go from here

- [Adding a feature](ADDING_A_FEATURE.md) builds a small one, dinner time, in four short files.
- Write a bug hunter: [`tests/fuzz/README.md`](../tests/fuzz/README.md) describes the programs
  that found most of the fixed problems in [`SECURITY.md`](../SECURITY.md#fixed).
- See the live updates arrive: [`backend/api/websocket.py`](../backend/api/websocket.py) sends,
  [`frontend/src/hooks/useDashboardSocket.js`](../frontend/src/hooks/useDashboardSocket.js)
  receives.
- Read the [full map of the code](ARCHITECTURE.md), then
  [send your first change](CONTRIBUTING.md).
