# Home Radar family guide

A plain-language guide for parents. No networking background needed.
Leer en español: [Guía familiar](es/GUIA_FAMILIAR.md).

Everything here describes what the code in this repository does. Where a feature exists in
Home Radar's engine but does not yet have a screen in the dashboard, this guide says so.

## The one idea to understand first

Home Radar protects a device when that device asks Home Radar to look up websites (this
lookup service is called DNS). Blocking, bedtimes, pauses and safe search all work by
answering, or refusing to answer, those lookups. Two things follow:

- A device that does not use Home Radar for lookups is not filtered. See
  [Am I protected?](#am-i-protected-and-dns-setup).
- Home Radar sees the *names* of websites (for example `youtube.com`), not the pages,
  messages or videos themselves.

## The security grade

Every device gets a trust score from 0 to 100, and your home gets one overall score shown
as a letter grade (A+ to F). The home score is the average of your devices' scores, minus a
penalty for open alerts (1 point for an info alert, 4 for a warning, 10 for a critical one,
35 points at most). 90 and up is an A, 80 a B, 70 a C, 60 a D, anything lower an F.

A low grade means "look at this and read the reasons", never "you have been hacked".

**How to raise it**

1. **Review your devices.** A device you mark as trusted gains 15 points, and a trusted
   device with a clean recent record gains 10 more.
2. **Deal with open alerts.** Each open warning or critical alert lowers the device's score
   (4 points each, up to 20) and the home score as well. Open an alert, read it, resolve it.
3. **Fix what "Security checks" finds.** Unresolved exposure findings cost a device up to
   25 points (12 per critical, 5 per warning, 1 per info).
4. **Look at devices that keep hitting blocked sites.** Blocked requests (3 points each, up
   to 25) and matches against known-bad sites (7 each, up to 35) lower a score. Ordinary ad
   and tracker lookups do not count against a device.
5. **Help Home Radar identify devices.** A recognized maker (+8), device type (+7) and a
   confident identification (+5) all add points.

Open any device and read "Why this trust score" to see the exact reasons. Scores are
recalculated every 5 minutes by default. Full details: [TRUST_SCORE.md](TRUST_SCORE.md).

## Reviewing new devices

New devices appear on the **Devices** page marked "Needs review". Open one and use
"Decide about this device":

- **Trust this device** if it is yours.
- **Block this device** to cut it off from the internet (for devices using Home Radar).
- **Reset decision** puts it back on your review list.

Not sure what it is? Check the maker, device type and "Recent websites" in the same panel.
A phone that shows a private (randomized) hardware address may show up as a new device
again.

## Approve-before-access and guest passes

Home Radar can hold brand-new devices until you approve them. The household setting has
three modes:

| Mode | What a new device gets |
|---|---|
| `off` (default) | Normal access. You review it when you like. |
| `block` | No website lookups until you approve it. |
| `guest_limited` | Limited guest access until you approve it. In this version that means the device's own rules (pause, blocked websites, bedtime) apply; a stricter guest filter is planned. |

Things to know:

- It is **off by default**, because a device that suddenly has no internet can lock a
  family out of smart-home or work equipment.
- Turning it on only affects devices first seen **after** you turn it on. Devices already
  on your network, the Home Radar computer and your router are never held.
- Marking a device as trusted releases it. Turning the mode back to `off` releases every
  held device at once.
- A **guest pass** lets a waiting device online for a set time, from 1 hour up to 168 hours
  (7 days). When it runs out, the device goes back to waiting. You can end a pass early.
- You get a "New device waiting for approval" alert.

**Dashboard status:** in this version there is no settings switch or guest-pass button in
the dashboard yet. The feature is in the engine (`/settings/quarantine`,
`/quarantine/devices`, `/devices/{id}/guest-pass`), so for now it needs someone
comfortable calling the API.

## Family profiles

A profile groups one person's devices so a rule applies to all of them. Each person has a
name (up to 40 characters), an optional emoji and colour, and a role: kid, teen, adult or
guest. A device belongs to one person at a time; assigning it to someone else moves it.

A profile also gives you a "today" summary for that person, including an estimate of active
time. It is an estimate: Home Radar counts the 5-minute stretches of the day in which one
of the person's devices looked up a website, so background chatter can overcount and long
reading sessions can undercount.

Removing a device from a person removes the bedtime and pause that came from that person.

**Dashboard status:** profiles are in the engine (`/people`) but do not have a
dashboard screen in this version. What you can do in the dashboard today is set rules one
device at a time (next section).

## Pausing the internet and bedtimes

**In the dashboard today (one device at a time)** - open a device, then "Rules & bedtime":

- **Internet access**: turn it off to pause that device's website lookups until you turn it
  back on.
- **Bedtime**: set "Bedtime starts" and "Back online at" to pause the device every night
  automatically, for example 9:00 PM to 7:00 AM. Windows can cross midnight.
- **Blocked websites**: a comma-separated list blocked for just that device.

The Home page lists your bedtimes in one place.

**In the engine (per person or per device)**

- **Timed pauses**: 15 minutes, 1 hour, "until tomorrow" or "until resumed". "Until
  tomorrow" ends at the household wake time (7:00 AM by default); a pause started at 2 AM
  ends at 7 AM the same morning. Timed pauses end on their own.
- **School-night and weekend bedtimes**: each person can have two windows. School nights
  are Sunday to Thursday evenings; weekend nights are Friday and Saturday. A night is named
  for the evening it starts, so 2 AM on Saturday still belongs to Friday night. Times use
  the 24-hour clock (`21:00`), and each window needs both a start and an end.
- Pausing a person, or changing their bedtimes, is copied to every device assigned to them
  and is recorded in the household activity log.

**Honest limits.** A pause stops new website lookups. An app that is already connected, or
a video that is already playing, can carry on for a little while. A phone that switches to
mobile data is no longer on your network at all.

## SafeSearch and YouTube Restricted Mode

Find these in **Settings**, in the Protection section.

- **Safe search for search engines** hides adult and explicit results. Home Radar handles
  Google (including country sites such as google.co.uk), Bing and DuckDuckGo.
- **YouTube Restricted Mode** has three levels: off (videos play as usual), moderate (hides
  most videos meant for adults) and strict (hides more, including some mature topics; best
  for younger kids).

Both are off by default and apply to every device using Home Radar. You can set a different
choice for one device in that device's details. It works in every browser and app with
nothing to install, because Home Radar sends the device to the search engine's own "safe"
address. If that safe address cannot be reached, the search site fails to load rather than
quietly opening unfiltered.

Other search engines are not covered, and a device that skips Home Radar's lookups skips
this too.

## Always-allowed websites and "Check a website"

When a site will not open, go to **Traffic** and use **Check a website**. Type the address
and Home Radar tells you what it would do and why: which rule matched, whether it is on
your always-allowed list, or that nothing in Home Radar is stopping it (in which case the
problem is probably the site itself or your connection).

If it is blocked, **Allow this website** adds it to your always-allowed list:

- For the whole household or for one device.
- For good, or for a set time (from 1 minute to 1 year).
- If the site is on a list of known malware, phishing or scam sites, Home Radar warns you
  and asks you to confirm that you understand the risk first. Choose "Keep it blocked"
  unless you are sure.
- Some blocks cannot be overridden by an allow rule. Allowing a site also will not help a
  device you have blocked or whose internet is paused; lift that first.

Review or remove entries under "Always allowed websites" in **Settings**. A change may take
a moment for devices to notice.

## The weekly email

A short summary of the week sent to one inbox: new devices, blocked threats, and one tip.
Set it up in **Settings** under "Weekly email":

1. Enter the address under "Send the summary to" and save. With no address the email stays
   off.
2. Home Radar needs your mail server details to send anything. Until those are added, the
   weekly email is off. Use the test email to check they work.
3. Under "Security summary" you can preview what this week's email would say, or send it
   now.

It goes out weekly, on Sunday at 6:00 PM household time unless the schedule is changed. The
same summary is shown on the Home page.

## "Am I protected?" and DNS setup

The **Am I protected?** page answers one question: is each device actually using Home
Radar? It shows how many devices are protected, and **Test my protection** asks for one
normal website and one that should be blocked and checks both answers. It takes a few
seconds.

**Set up protection** gives you one address to type in as the DNS server, with a copy
button:

- **Best way: change your router once.** Every device is covered, including ones you
  cannot change yourself.
- **Or set it on one device.** Steps are included for Windows, Mac, iPhone/iPad, Android,
  Chromebook and game consoles.

**If your router will not let you change DNS (Cox Panoramic and other ISP gateways).**
Gateways such as the Cox Panoramic Wifi gateway often lock this setting. You have three
options:

1. Set the DNS by hand on each device. This works with any gateway, but you do it per
   device.
2. Put the gateway into bridge mode (sometimes called IP passthrough) and use your own
   router, where you can set DNS. Cox support can help turn this on.
3. Plug your own router into the gateway and join your devices to the new router. This
   means two routers in a row (double NAT), which is fine for most homes but can bother
   some games and hosting.

**Stop apps from skipping Home Radar** (Settings). Some browsers and phones can send their
lookups through a private route Home Radar cannot see. Three switches close those gaps:

- *Stop apps from switching DNS off*: tells browsers and Apple devices that private DNS is
  not available on this network. Side effects: iCloud Private Relay stops working at home,
  and Firefox stops using its own encrypted DNS. On for new installs; off after an upgrade
  until you turn it on.
- *Block outside private DNS services*: refuses well-known public encrypted-DNS services
  such as Cloudflare and Google. Off by default; some privacy apps and VPNs may stop
  working.
- *Tell me when a device tries to skip Home Radar*: one alert per device per day. On by
  default, and blocks nothing by itself.

To undo the DNS change later, see [INSTALL.md](INSTALL.md). Problems: see
[TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Internet health

The **Internet health** page tells you whether a problem is your internet or something
else. It shows one of: working, slow or unreliable, or down. Underneath are three checks:

- **Your router**: is it answering?
- **Website lookups**: are website names being looked up? If not, pages will not load even
  when the connection is up.
- **Web connection**: did a secure test connection work? If not, your internet provider
  may be having trouble.

You also get the share of time your internet was available, typical lookup speed, and a
list of outages and slowdowns. An outage is only recorded after two bad checks in a row, so
a single blip is not counted.

**Router checkup** on the same page looks at your router for open doors that strangers on
the internet could use, such as a login page with no encryption or ports opened for
devices. It can take up to a minute.

## Privacy controls

The **Privacy** page has two parts.

**Who's tracking you?** lists the advertising and analytics companies your devices contact
and how many of those requests Home Radar blocked.

**Your data** covers what Home Radar itself keeps:

- **Outside connections**: every outside service Home Radar talks to, what it sends, how
  to turn it off, and what Home Radar never sends.
- **How long to keep history**: website lookups (30 days by default), alerts (180 days)
  and internet checks (14 days). Change the number of days or choose "Use recommended".
  Older history is cleared automatically each night.
- **Download my data**: a copy of everything stored (devices, alerts, website lookups and
  settings) as JSON or as spreadsheets in a ZIP. Passwords and keys are never included.
- **Delete history**: choose what to delete (website lookups, alerts, device events,
  internet checks), review, then confirm. The confirmation expires, and an expired one
  deletes nothing. Your devices and settings are not touched.

A note for families: the lookup history shows which sites each device visited. That is
worth talking about openly with older kids, and shortening the history is a reasonable
choice.

## Quick answers

- **A site will not open.** Traffic, then "Check a website".
- **A device ignores the rules.** Check "Am I protected?", then the "Stop apps from
  skipping Home Radar" switches. A phone on mobile data is outside your network.
- **The grade dropped.** Open the Alerts page and any device marked "Needs review".
- **Everything is offline.** Check Internet health first.
