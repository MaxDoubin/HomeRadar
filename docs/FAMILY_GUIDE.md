# Home Radar family guide

A plain-language guide for parents. No networking background needed.
Leer en español: [Guía familiar](es/GUIA_FAMILIAR.md).

Everything here describes what Home Radar 2.0 does today, with the names you see on the
screen. What it cannot do is said too, under "Honest limits".

## The one idea to understand first

Home Radar protects a device when that device asks Home Radar to look up websites (this
lookup service is called DNS). Blocking, bedtimes, pauses and safe search all work by
answering, or refusing to answer, those lookups. Three things follow:

- A device that does not use Home Radar for lookups is not filtered. See
  [Am I protected?](#am-i-protected-and-dns-setup).
- A device that does use it needs it. If the Home Radar computer is off, websites stop
  opening on that device. See [Quick answers](#quick-answers) for what to do.
- Home Radar sees the *names* of websites (for example `youtube.com`), not the pages,
  messages or videos themselves.

## The security grade

**Each device has a trust score from 0 to 100, which shows how healthy it is.** Every device
starts at 100, and points come off only for a specific problem you can do something about:

| What Home Radar saw (last 24 hours, or still open) | Points off |
|---|---|
| Tried to reach a known malware or phishing site and was blocked | 3 each time, up to 25 |
| Reached a site that threat intelligence flags | 7 each time, up to 35 |
| Contacted more than 150 different sites in a day | 10 |
| An open warning or critical alert about the device | 10 each, up to 30 |
| Behaving out of character compared with its usual day | 10 |
| An open "Security checks" finding (a risky service left open) | 12 for a critical one, 5 for a warning, up to 25 |

Blocked ads and trackers, bedtimes, pauses and sites you blocked yourself never lower a
score. Whether you trust a device is shown as its status (trusted, needs attention, not
reviewed yet, blocked) and does not change the number.

**Your home has one grade, from A+ to F.** It is a score out of 100 made of six parts:

| Part | Points | You get full points when |
|---|---|---|
| Devices reviewed | 30 | You have marked every device as trusted or blocked |
| Open threats | 25 | No warning or critical alerts are waiting (12 off per critical, 3 per warning, at most 10 off for warnings) |
| Risky services | 15 | No open "Security checks" findings (6 off per critical, 2 per warning) |
| Known-vulnerable makers | 10 | No device maker has actively exploited flaws in the U.S. government's catalog (3 off per device) |
| Website filtering | 12 | Your devices are really using Home Radar for lookups |
| Block lists | 8 | A list is loaded and was updated in the last 14 days |

97 and up is an A+, 90 an A, 80 a B, 70 a C, 60 a D, anything lower an F. Until you have
reviewed your first device, and as long as nothing is wrong, Home says "No grade yet"
instead of giving you a letter.

A few things that are deliberate:

- Ads and trackers never lower the grade, however many are blocked.
- A device you blocked can never cost you points. Blocking an intruder only helps.
- "New device connected" is a request to review the device, not a threat.
- A flood of small warnings cannot outweigh one real threat.

A low grade means "look at this and read the reasons", never "you have been hacked".

**How to raise it**

1. **Review your devices.** This is the biggest part. Open each one and choose "Trust this
   device" or "Block this device".
2. **Deal with open alerts.** Open an alert, read the advice, then resolve it.
3. **Fix what "Security checks" finds.**
4. **Make sure devices use Home Radar.** See
   [Am I protected?](#am-i-protected-and-dns-setup).
5. **Keep the block lists fresh.** If the lists have not updated in two weeks, check the
   appliance's internet connection.

Open any device and read "Why this trust score" to see its exact reasons. Scores are
recalculated every 5 minutes by default. Full details: [TRUST_SCORE.md](TRUST_SCORE.md).

![The panel of a simulated kids' tablet: score 91, and under "Why this trust score" the reason: it was blocked from known malware sites 3 times, which costs 9 points, with what to do about it.](images/device-en-dark.webp)

## Reviewing new devices

New devices appear on the **Devices** page marked "Needs review". Open one and use
"Decide about this device":

- **Trust this device** if it is yours.
- **Block this device** to stop websites and most apps on it (for devices using Home
  Radar). It stays on your Wi-Fi. To take a stranger's device off completely, change your
  Wi-Fi password.
- **Reset decision** puts it back on your review list.

Not sure what it is? Check the maker, device type and "Recent websites" in the same panel.
A phone that shows a private (randomized) hardware address may show up as a new device
again.

## Approve-before-access and guest passes

Home Radar can hold brand-new devices until you approve them. The household setting has
three choices:

| Your choice in Settings | What a new device gets |
|---|---|
| Let new devices online right away (to begin with) | Normal access. You review it when you like. |
| Hold new devices until I approve them | No website lookups until you approve it. |
| Let them online, and ask me to review | Access until you review it. In this version only the device's own rules (pause, blocked websites, bedtime) apply; a stricter guest filter is planned. |

Things to know:

- Holding is **off by default**, because a device that suddenly has no internet can lock a
  family out of smart-home or work equipment.
- Turning it on only affects devices first seen **after** you turn it on. Devices already
  on your network, the Home Radar computer and your router are never held. An extra access
  point or mesh unit counts as a new device, so approve it once.
- Marking a device as trusted releases it. Going back to "Let new devices online right
  away" releases every held device at once.
- A **guest pass** lets a waiting device online for 1 hour, 4 hours or 1 day. When it runs
  out, the device goes back to waiting. You can end a pass early.
- You get a "New device waiting for approval" alert.
- Home Radar recognises a device by its network (MAC) address, which can be copied.
  Approval stops ordinary guests, not a determined person. If you are unsure, change the
  Wi-Fi password.

**Where to find it:** **Settings**, in the Protection section, under "New device
approval". Waiting devices are listed there with **Approve**, **Block** and guest pass
buttons. The "New device waiting for approval" alert has its own Approve and Block buttons.

## Family profiles

A profile groups one person's devices so a rule applies to all of them. Each person has a
name (up to 40 characters), an optional emoji and colour, and a role: kid, teen, adult or
guest. A device belongs to one person at a time; assigning it to someone else moves it.

A profile also gives you a "today" summary for that person, including an estimate of active
time. It is an estimate: Home Radar counts the 5-minute stretches of the day in which one
of the person's devices looked up a website, so background chatter can overcount and long
reading sessions can undercount.

Removing a device from a person removes the bedtime, the pause and the choices of what to
block that came from that person.

**Where to find it:** the **Family** page (under **More** on a phone). Add a person, pick
their devices, and use the pause and bedtime controls described in the next section. **What
to block** on the person's card is explained [below](#blocking-kinds-of-websites).

## Pausing the internet and bedtimes

**In the dashboard (one device at a time)** - open a device, then "Rules & bedtime":

- **Internet access**: turn it off to pause that device's website lookups until you turn it
  back on.
- **Bedtime**: set "Bedtime starts" and "Bedtime ends" to pause the device every night
  automatically, for example 9:00 PM to 7:00 AM. Windows can cross midnight.
  Websites on your [always-allowed list](#always-allowed-websites-and-check-a-website)
  still open at bedtime.
- **Blocked websites**: a comma-separated list blocked for just that device.

The Home page lists your bedtimes in one place: open "This week and in total".

**On the Family page (one person, all of their devices)**

- **Timed pauses**: 15 minutes, 1 hour, "Until tomorrow" or "Until I resume". "Until
  tomorrow" ends at the household wake-up time (7:00 AM unless you change it under
  "Household clock" in Settings); a pause started at 2 AM ends at 7 AM the same morning.
  Timed pauses end on their own.
- **School-night and weekend bedtimes**: each person can have two windows. School nights
  are Sunday to Thursday evenings; weekend nights are Friday and Saturday. A night is named
  for the evening it starts, so 2 AM on Saturday still belongs to Friday night, and a
  weekend bedtime of 12:30 AM covers the nights after Friday and Saturday evening. Each
  window needs both a start and an end.
- Pausing a person, or changing their bedtimes, is copied to every device assigned to them
  and is recorded in the household activity log.
- Bedtimes and pauses follow the household clock. Set your time zone under "Household
  clock" in Settings, especially if Home Radar runs in Docker, which otherwise uses UTC.

**Pause or bedtime?** During a bedtime, always-allowed websites still open, which is handy
for a homework or music site. During a pause nothing new opens, allowed or not,
except [help that is always reachable](#help-that-is-always-reachable).

**Honest limits.** A pause or bedtime stops new website lookups. An app that is already connected, or
a video that is already playing, can carry on for a little while. A phone that switches to
mobile data is no longer on your network at all.

**Phones with a mobile plan.** A phone tests now and then whether your Wi-Fi works, and it may
use mobile data when it thinks the Wi-Fi is broken. So a pause or bedtime leaves two names
alone: the one iPhones use for this test (`captive.apple.com`) and the first of the two that
Android uses (`connectivitycheck.gstatic.com`). They open nothing else. Android's second test
goes to Google's own website, which a pause does close, so an Android phone may still switch.
If your child's phone has a mobile plan, set limits on the phone as well: Screen Time on an
iPhone, Family Link on an Android phone.

## Help that is always reachable

A child in trouble must be able to reach help, even when their phone is paused, in bedtime
or filtered. So a short list of names always works: the 988 crisis line, Crisis Text Line,
help with abuse at home or in dating, child abuse, sexual assault, runaway and missing
children, support for LGBTQ young people, human trafficking, poison control, veterans,
911.gov, Nevada 211 and SafeVoice, and the names phones use for Wi-Fi calling. See the full
list, with phone numbers and Spanish options, under **Settings**, "Always reachable".

**You can't turn it off.** Sometimes the person who runs the home network is the person
someone needs help from. Every family gets the same list, and nobody can shorten it.

**It is never written down.** These visits do not appear in Website lookups, alerts, "What
happened", the weekly email or a download of your data. We tell you this openly so that
nobody is surprised: if you see nothing, that does not mean nothing happened. The best
protection is a child who knows they can talk to you. Tell everyone at home that this works.

**Honest limits**

- It may not cover every service or chat window. Some chats run on another company's
  system, which follows your normal rules. Calling or texting is the surest way.
- The browser's own history and your internet provider can still show a visit, and parts of
  a help page that come from other companies are recorded as usual. Backups made before you
  updated can still hold older visits.
- Mobile data works too, without your Wi-Fi.
- A help site that lands on the list of known malware and phishing sites is blocked. Settings
  shows which ones are on that list. It can't show every case, so if a help site won't open,
  call or text. The phone numbers still work.
- A device you blocked, or one still waiting for approval, can only use Wi-Fi calling, so a
  phone can still call 911. With "Limited guest access" it can reach the help sites too.
- 911.gov only explains how 911 works. In an emergency, call 911.

## Blocking kinds of websites

Home Radar sorts blocked sites into categories, so you can decide by kind instead of site
by site.

| Category | To begin with | What it covers |
|---|---|---|
| Malware & phishing | Always on, cannot be switched off | Sites known to spread viruses or steal passwords |
| Ads & trackers | On | Advertising and tracking servers |
| Adult content | Off | Pornography and other adult-only sites |
| Gambling | Off | Online casinos, betting and poker |
| Social media | Off | Facebook, Instagram, TikTok, Snapchat, X, Reddit, Discord and similar |
| Gaming | Off | Game stores and online game services such as Steam, Roblox and Xbox |
| Streaming | Off | Video and music streaming such as Netflix, YouTube and Spotify |

![The What to block panel with a switch for each kind of website. Malware and phishing is always on, ads and trackers are blocked, the rest is allowed. Simulated data.](images/what-to-block-en-light.webp)

**Where to find it:**

- **For everyone at home:** the **Protection** page, under **What to block**. Each kind has a
  switch that says "Blocked" or "Allowed", with who has a different choice and how many
  website lookups were blocked in the last 24 hours (opening one site can cause several).
  A change is saved right away. If a list has not been downloaded yet, the panel says so
  at the top and offers an **Update lists** button.
- **For one person:** the **Family** page, **What to block** on their card. Each kind can be
  "Same as home", "Block" or "Allow". It applies to all of that person's devices, including
  ones you add later.
- **For one device:** open the device, then **What to block** under "Rules & bedtime".

You can start from an age and change anything afterwards:

| Starting point | Blocks | Everything else |
|---|---|---|
| Kid | Ads & trackers, adult content, gambling, social media | Same as home |
| Teen | Adult content, gambling | Same as home |
| Adult | Nothing extra | Same as home |

**Which choice counts?** The nearest one: the device's own, then the person's, then the
home's. Between a person and their device, the later choice wins. If you allow social media
on Mia's tablet after blocking it for Mia, the tablet keeps it until you change social media
for Mia again. Her card says when a device is different, and **What to block** on it lists
what differs. When a device leaves a person, or you remove the person, the device goes back
to what it had before.

Honest limits:

- The lists come from volunteer projects. They miss some sites and occasionally block one
  they should not. Use [Check a website](#always-allowed-websites-and-check-a-website) to
  see why a site is blocked and to allow it.
- Gaming and streaming use a short built-in list of the major services only, so smaller ones
  may still open.
- Only a block in "Malware & phishing" is ever described as a threat. Everything else is
  your family's choice and is counted separately.
- The big lists are downloaded onto your own Home Radar computer from their publishers; a
  category you start blocking, for the home, a person or a device, begins downloading its
  list within seconds. Until it is here, which can take a few minutes, only the best-known
  sites of that kind are blocked, and the page says so. The lists and
  their licences are named in the [README](../README.md#block-lists-and-their-licences).
- Blocking social media, gaming or streaming can also stop apps that share the same
  servers. If something you need breaks, choose "Allow" for that person or device.
- Choices are saved even when protection is off, but nothing is blocked until it is on.

## SafeSearch and YouTube Restricted Mode

Find these in **Settings**, in the Protection section.

- **Safe search for search engines** hides adult and explicit results. Home Radar handles
  exactly three: Google (google.com and 65 country sites such as google.co.uk and
  google.com.mx), Bing and DuckDuckGo.
- **YouTube Restricted Mode** has three levels: off (videos play as usual), moderate (hides
  most videos meant for adults) and strict (hides more, including some mature topics; best
  for younger kids).

Both are off by default and apply to every device using Home Radar. You can set a different
choice for one device in that device's details. It works in every browser and app with
nothing to install, because Home Radar sends the device to the search engine's own "safe"
address. If that safe address cannot be reached, the search site fails to load rather than
quietly opening unfiltered.

Other search engines (Yahoo, Brave, Yandex and so on) are not covered, and a device that
skips Home Radar's lookups skips this too. For YouTube, the addresses the YouTube apps
use are covered as well as the website.

## Always-allowed websites and "Check a website"

When a site will not open, go to **Protection** and use **Check a website**. Type the address
and Home Radar tells you what it would do and why: which rule matched, whether it is on
your always-allowed list, or that nothing in Home Radar is stopping it (in which case the
problem is probably the site itself or your connection). **Show how this was decided** lists
every question Home Radar asked, also for [another time of the day](guide/engine-frame.md).

If it is blocked, **Allow this website** adds it to your always-allowed list:

- For the whole household or for one device.
- For good, or for a set time (from 1 minute to 1 year).
- If the site is on a list of known malware, phishing or scam sites, Home Radar warns you
  and asks you to confirm that you understand the risk first. Choose "Keep it blocked"
  unless you are sure.
- An allowed website opens even at bedtime, and even if it is on that device's own
  "Blocked websites" list. Remove it here if you want bedtime to stop it too.
- If an allowed website turns up on the list of dangerous sites later, it is blocked again
  until you confirm the warning. The list shows it as "Still blocked".
- Some blocks cannot be overridden by an allow rule. Allowing a site also will not help a
  device you have blocked or whose internet is paused; lift that first. (Help that is
  [always reachable](#help-that-is-always-reachable) works anyway.)

Review or remove entries under "Always allowed websites" on the **Protection** page. A change may take
a moment for devices to notice.

## The weekly email

A short summary of the week sent to one inbox: your score, new devices, the week's alerts
and what was blocked.
Set it up in **Settings** under "Messages", "Weekly email":

1. Enter the address under "Send the summary to", choose the language of the email (English
   or Spanish), and save. With no address the email stays
   off.
2. Home Radar sends through your own mail provider, so it needs that provider's server
   details. Fill in "Email server" in the same section (your provider's help pages list the
   server address, port and password to use) and press **Send test email**. Until the
   server details are added, the weekly email is off.
3. Under "Weekly schedule" choose the day and time, or switch automatic sending off.
4. Under "Security summary" you can preview what this week's email would say, or send it
   now.

It goes out weekly, on Sunday at 6:00 PM household time unless you change the schedule. If
a send fails, Home Radar tries again no sooner than an hour later and never sends the same
week twice. The same summary is on the Home page: open "This week and in total".

## "Am I protected?" and DNS setup

Open **Protection** in the menu (under **More** on a phone). The page is titled "Am I
protected?" and answers one question: is each device actually using Home Radar? It shows how
many devices are protected, and **Test my protection** asks for one normal website and one
that should be blocked and checks both answers. It takes a few seconds.

**Set up protection** gives you one address to type in as the DNS server, with a copy
button:

- **Best way: change your router once.** This covers nearly every device, including ones
  you cannot change yourself. A device with its own DNS setting or a VPN can still skip
  Home Radar. Write down the DNS setting your router has now before you change it.
- **Or set it on one device.** Steps are included for Windows, Mac, iPhone/iPad, Android,
  Chromebook and game consoles.
- **Print setup instructions** gives you a one-page sheet to take to the router.

**Print the rescue card first.** Once your router uses Home Radar, websites stop opening at
home if this computer is off. The rescue card is one page for the fridge, in English or
Spanish: how to tell whether Home Radar is the cause, how to put the router back, and room
for your old DNS value and the name and phone number of someone who can help.

**Keep this address.** The router sends everyone to this computer's address, so that address
must not change. The guide shows how to reserve it in your router and gives you a green tick
when it is steady. If it changes anyway, you get one alert with the old address, the new
one and the steps to fix it. [More about that](TROUBLESHOOTING.md#home-radars-address-changed-websites-stopped-opening-at-home).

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
lookups through a private route Home Radar cannot see. Two switches close the most common
ones, and a third tells you who is trying:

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

The **Privacy** tab of the **Protection** page has two parts.

**Who's tracking you?** lists the advertising and analytics companies your devices contact
and how many of those requests Home Radar blocked.

**Your data** covers what Home Radar itself keeps:

- **Outside connections**: every outside service Home Radar talks to, what it sends, how
  to turn it off, and what Home Radar never sends.
- **How long to keep history**: website lookups (30 days by default), alerts (180 days)
  and internet checks (14 days). Change the number of days or choose "Use recommended".
  Older history is cleared about once an hour. Open alerts stay until someone handles
  them or they expire (notes after 30 days, warnings after 90).
- **Download my data**: a copy of what is stored (devices, family members and rules, alerts,
  website lookups and settings, up to the newest 200,000 entries of each kind) as JSON or
  as spreadsheets in a ZIP. Passwords and keys are never included.
- **Delete history**: choose what to delete (website lookups, alerts, the "What happened"
  activity, internet checks), review, then confirm. The confirmation expires, and an
  expired one deletes nothing. Leave the box for older backups ticked so the history
  disappears from them too. Without it, earlier backups still hold the history until newer
  ones replace them (Home Radar keeps the newest seven, about a week). Copies you saved
  elsewhere are yours to delete. Your devices and settings are not touched.

A note for families: the lookup history shows which sites each device visited. That is
worth talking about openly with older kids, and shortening the history is a reasonable
choice.

## Quick answers

- **Can my child reach a crisis line during a pause?** Yes, always. See
  [Help that is always reachable](#help-that-is-always-reachable).
- **A site will not open.** Protection, then "Check a website".
- **I want Spanish.** Use the language picker at the bottom of the side menu, or in
  Settings. Dark mode is next to it.
- **A device ignores the rules.** Open **Protection** in the menu, then check the "Stop apps
  from skipping Home Radar" switches in Settings. A phone on mobile data is outside your network.
- **The grade dropped.** Open the Alerts page and any device marked "Needs review".
- **No websites open anywhere.** First check that the Home Radar computer is on: devices
  that use it for lookups cannot open websites without it. If you cannot get it running,
  put the router's old DNS setting back, then turn Wi-Fi off and on. If Home Radar is
  running, look at Internet health.
