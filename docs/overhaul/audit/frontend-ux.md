# Audit: Product UX, visual design, copy and accessibility of the dashboard

The visual system is calm and consistent. It has light and dark themes, a clear headline hierarchy, plain-English alert explanations, and no horizontal overflow on a 390px phone. The biggest problems are trust and accessibility. The Home grade is "F, 15/100" with no breakdown of how to improve it. Every device shows a red "50" regardless of state. The "Why this trust score" factors don't add up to the shown score. The sidebar status line never resolves. The "threats blocked" count includes ad blocks. The device drawer and the report card are declared modal dialogs, but they have no Escape handling, no focus move and no focus trap. I confirmed this in Playwright. On a phone, Traffic is unreachable, the Live view map shows unlabeled identical icons, and the fixed bottom nav covers content. The visual-design upgrades that matter most are a proper device detail page, toast notifications, a DNS-setup onboarding step and a celebratory all-clear state. Non-text contrast (chart bars, dividers) is below WCAG 1.4.11, though text contrast mostly passes AA (muted text 4.7-4.9:1).

## UX-01 — Drawer and report dialogs: no Escape, no focus move, no focus trap

- **Kind:** accessibility · **Severity:** high · **Verification:** confirmed · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 276 (line numbers refer to main@f79f4ce)

**Problem.** The device drawer (role=dialog, aria-modal) and the report card (line 377) don't manage focus. After opening, focus stays on the row behind the backdrop. Escape does not close either one. Tab walks out of the drawer into the page underneath. Closing does not return focus to the trigger. A keyboard or screen-reader user can't use the drawer, and aria-modal=true makes a screen reader hide the content they are actually focused in.

**Suggested fix.** Extract a shared <Modal> component. On mount it focuses the close button or heading and records the opener. It handles Escape, traps Tab/Shift+Tab (or uses the native <dialog> or inert on the shell), and restores focus on unmount. Add tests in App.test.jsx.

**Verifier.** App.jsx:276 (drawer) and :377 (report) are role=dialog aria-modal=true. Grep of App.jsx finds no Escape/keydown handler and no .focus() call. The drawer closes only via backdrop click or the close button. No focus trap, no initial focus move and no focus restore exist. The reported Playwright behaviour matches the code.

**Implementation notes.** Both dialogs need the fix, so use one shared Modal. Backdrop click uses stopPropagation, so keep that behaviour. Restore focus to the opener on unmount, because the device row may re-render. Setting `inert` on the app shell is simpler than a manual Tab trap. Add tests in App.test.jsx.

## UX-02 — Trust score shown as red 50 on every device; factors don't add up

- **Kind:** ux · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `frontend/src/App.jsx` line 26 (line numbers refer to main@f79f4ce)

**Problem.** tone() colours any score under 65 red. Every demo device, including trusted ones, shows a red "50" in the list (line 102) and the drawer (line 284). The drawer's reasons list shows +8 +7 -4 and similar, which doesn't sum to 50 because the baseline is never shown. A family reads red 50 as danger on devices the app itself labels Trusted. The Alerts count and the trust number also disagree, because the score is ignored once a user authorizes a device.

**Suggested fix.** Show the baseline row ("Starting point: 50") followed by the signed factors, ending in a total line. Replace the bare number with a labelled band (Low, Fair, Good) and a small bar. Don't colour a user-authorized device red. Drop the number from the list view or use neutral grey when the device is Trusted. Fix the backend so a trusted state raises the score or the score is hidden.

## UX-03 — Sidebar says "Loading blocklists…" forever when none were downloaded

- **Kind:** ux · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 884 (line numbers refer to main@f79f4ce)

**Problem.** The line shows "Loading blocklists…" whenever blocklist_domains is 0. That is the permanent state when lists were never fetched, and also when the DNS proxy is off. The Settings page says "Blocklists haven't downloaded yet" and "DNS filtering off", but Home never mentions it. The user thinks the app is protecting them when it is not.

**Suggested fix.** Make three states. Loading: show a spinner and "Updating blocklists…" only while a fetch is in flight. Never fetched: show "Blocklists not downloaded. Update now" as a link to Settings. Ready: show "Blocking 123,456 domains". Surface "DNS filtering off" as a warning banner on Home with a Set up DNS link.

## UX-04 — "Threats blocked today" counts ads and trackers; the grade is opaque and not actionable

- **Kind:** ux · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `frontend/src/App.jsx` line 183 (line numbers refer to main@f79f4ce)

**Problem.** The headline stat uses traffic.blocked, which includes ad and tracker blocks, so 160+ "threats" are mostly ads. A real threat count would be single digits. The security grade shows "F, Score 15 of 100" with no breakdown. A family can't tell what moves it, how much each alert costs, or what would earn a B. 5 alerts producing a 15 feels unfair and discouraging. The Home page is also alarmist, with a red F beside a demo-labelled "Simulated" list.

**Suggested fix.** Split the stat into "ads & trackers blocked" and "threats stopped" (malicious-domain blocks only). Make the grade card expandable: "-30 unknown devices, -20 router vulnerabilities..." with a button that fixes each item. Show "+X points if you resolve these 3 alerts". Cap the penalty so a handful of new-device alerts doesn't produce an F.

## UX-05 — Phone: Traffic page is unreachable and the bottom nav covers content

- **Kind:** ux · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `frontend/src/styles.css` line 510 (line numbers refer to main@f79f4ce)

**Problem.** At 900px and below, nav .nav-secondary is display:none, so Traffic has no entry on a phone. Nothing else links to it. The fixed bottom bar is 54px+ tall and the content padding is calc(100px + ...) but the bar overlays the end of lists in fullPage captures and at 200% zoom (720px wide). It sits over "View report card" and the first alert rows.

**Suggested fix.** Add a More tab that opens a sheet with Traffic, Report card and Settings, or reduce to 5 tabs and put Traffic under Privacy or Devices. Add an overlay-safe scroll-padding-bottom. Test at 200% zoom.

## UX-06 — Live view with many devices: identical unlabeled icons on mobile; no way to see hidden devices

- **Kind:** ux · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `frontend/src/LiveView.jsx` line 125 (line numbers refer to main@f79f4ce)

**Problem.** With 17 devices the map shows 13 nodes and a "+3 more devices" chip that does nothing when clicked. All 13 nodes use the same chip icon and are all named "Espressif" on desktop. On phones the CSS hides .node-label and .node-meta for non-focus nodes, so nodes have no visible name and no accessible name. The buttons contain only an icon and have no aria-label. Fan-out lines from the router also overlap into a hairball. A tap target of 40px is OK, but the user can't tell which device is which.

**Suggested fix.** Put aria-label on each node button (name, state). Group by type or room with collapsible clusters. Make the "+N more" chip open the Devices page filtered to pending. Use an initial letter or custom name in the circle. Show the name on tap. Fall back to a sorted list view on phones and for screen readers.

## UX-07 — Device detail is a long scrolling drawer with 10+ sections

- **Kind:** design · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** large
- **Where:** `frontend/src/App.jsx` line 276 (line numbers refer to main@f79f4ce)

**Problem.** The drawer stacks facts, actions, habits, trust score, bedtime, internet access, vulnerabilities, privacy, exposure and recent websites. The key actions (Authorize, Block, Reset) have no explanation. Authorize and Block act instantly with no confirmation or undo. Block cuts off a device and Reset is unlabeled. The drawer scrolls well past the fold and the user loses context. On a phone it fills the screen with no sticky header.

**Suggested fix.** Make a routed device page (/devices/:id) with tabs (Overview, Activity, Privacy, Controls). Rename Reset to "Mark as needs review". Add an undo toast after Block or Authorize. Add a rename and room field. Keep the drawer as a quick-look summary only.

## UX-08 — No toast or snackbar system; feedback is inline text that disappears or is easy to miss

- **Kind:** ux · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `frontend/src/App.jsx` line 457 (line numbers refer to main@f79f4ce)

**Problem.** Save results appear as small green text beside buttons ("Saved" at line 661, setSaved in the drawer). Errors are inline or inside a role=status notice. Scan results use topbarMessage, which is hidden on phones (.scan-result display:none at 900px). A phone user who taps Run scan gets no confirmation at all.

**Suggested fix.** Add a ToastProvider with an aria-live region (polite for success, assertive for errors), auto-dismiss and an Undo action. Route every save, scan, block and authorize outcome through it.

## UX-09 — Onboarding doesn't teach the one setup step that makes the product work: pointing devices at Home Radar's DNS

- **Kind:** ux · **Severity:** high · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `frontend/src/App.jsx` line 446 (line numbers refer to main@f79f4ce)

**Problem.** The wizard asks only for a household name. It never explains that blocking and tracker stats only work once the router (or each device) uses this computer as its DNS server. Settings shows "DNS filtering off" in a small status line. A new family will finish setup, see devices, and get zero blocking without knowing why. There is no verify step or test button.

**Suggested fix.** Add a wizard step showing this machine's LAN IP, router-specific instructions (Netgear, TP-Link, Eero, ISP gateway) with copy buttons, and a Test now button that waits for the first DNS query from another device and celebrates. Keep a persistent "DNS not set up" banner on Home until it passes.

## UX-10 — Severity and state are conveyed by colour dot alone; chart and divider contrast fail non-text 3:1

- **Kind:** accessibility · **Severity:** low · **Verification:** plausible · **Effort:** small
- **Where:** `frontend/src/styles.css` line 186 (line numbers refer to main@f79f4ce)

**Problem.** The .sev dot on alert rows carries severity by colour only (aria-hidden, no text). Activity chart bars (#c5d5ca on white) measure 1.53:1 and in dark mode (#3a4b40 on #1c1d1a) 1.82:1, below the 3:1 non-text contrast requirement. Card borders (#e5e3dc on white) measure 1.28:1. The disabled primary button (opacity .58) is about 2.6:1. The chart svg has an aria-label but no data table or text summary.

**Suggested fix.** Add a visually hidden severity label ("Critical:") and a shape or icon per severity. Darken --chart to at least 3:1 against the surface. Provide a summary sentence ("Peak hour 8 PM, 120 lookups") and an optional table. Use line-strong for control borders.

**Verifier.** The CSS values match the finding: --chart #c5d5ca in light mode and #3a4b40 in dark, --line #e5e3dc and #2f302b, and --line-strong #d2d0c8. The color-only severity dot is consistent with the finding (not re-checked in the markup). Those colours are low-contrast against the surfaces. I did not recompute the exact ratios. The claim of 1.28:1 for card borders is a design choice. WCAG 1.4.11 applies to UI component boundaries needed to identify a control, not to decorative card dividers, so that part is overstated. The sev-dot and chart parts are valid.

**Implementation notes.** Split the finding. Priority is a text label for severity (the alert row probably already has text, so check) and a chart text summary. Darkening card borders is optional. Disabled controls are exempt from contrast requirements, so drop the disabled-button claim.

## UX-11 — Landmarks and skip navigation missing; focus not moved on page change

- **Kind:** accessibility · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `frontend/src/App.jsx` line 883 (line numbers refer to main@f79f4ce)

**Problem.** There is no skip-to-content link. The nav is a bare <nav> with no aria-label. Navigating between pages swaps content without moving focus or announcing the new page, and the document title stays "Home Radar". Alerts badge uses aria-label on a <b> with no role. Inputs in the drawer such as the blocked websites field don't tie to error messages with aria-describedby.

**Suggested fix.** Add a skip link, aria-label="Primary" on nav, set document.title per page, and focus the page h1 (tabIndex -1) on navigate. Use aria-describedby for field errors.

**Verifier.** App.jsx:883 shows a bare <nav> with no aria-label. No skip link or document.title assignment exists in App.jsx. index.html:17 has a static <title>Home Radar</title>. navigate() does no focus management. The alerts badge is a <b> with aria-label and no role, so the label is unreliable on a generic element. Everything the finding states is accurate.

**Implementation notes.** Add aria-label to <nav> and a skip link to the main region. Set document.title in an effect keyed on page. Move focus to the page h1 on navigate, but not on the initial load. Replace the badge aria-label with visually hidden text. Existing tests that query by role 'navigation' may need the new name.

## UX-12 — Settings mixes many unrelated concerns in one long page and uses odd labels

- **Kind:** ux · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `frontend/src/App.jsx` line 641 (line numbers refer to main@f79f4ce)

**Problem.** Eight groups are stacked (Household, Protection, Weekly email, Phones, This computer, Presentation mode) in one 1,800px column with 12+ buttons. Technical terms like "Upstream DNS" appear without explanation. Weekly email address sits in two places. "Regenerate token" (sign out every phone) is destructive and has no confirmation. Demo scenarios appear in a real household's Settings. The save button covers only the first card, and other cards save instantly with no feedback pattern.

**Suggested fix.** Use a left sub-nav or tabs (General, Protection, Notifications, Devices & apps, System, Demo). Hide demo tools unless demo mode is on. Confirm destructive actions with a dialog that names the consequence. Explain "Upstream DNS" with a dropdown (Cloudflare, Google, Quad9, custom).

## UX-13 — Long device names truncate badly; names are not editable in the list

- **Kind:** ux · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `frontend/src/styles.css` line 520 (line numbers refer to main@f79f4ce)

**Problem.** On phones the row grid is 40px | 1fr | auto. "Private / randomized MAC" truncates to "Private / randomiz…" and the subtitle (type, vendor, IP) is cut too. The unknown-device name itself is unhelpful. Nothing prompts the user to name it. Many devices are all called "Espressif".

**Suggested fix.** Let the name wrap to two lines on phones. Show a friendly default ("Unknown device (Apple?)"). Add a rename pencil and a "Who's this?" prompt in the row. Append a short suffix such as the last 4 MAC characters to disambiguate.

## UX-14 — Report card: print layout lists only the first alerts, repeats identical text and has no trend

- **Kind:** ux · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `frontend/src/App.jsx` line 377 (line numbers refer to main@f79f4ce)

**Problem.** The printed report repeats the same "New device connected (simulated)" paragraph four times and the repeated "What to do" text. It has no date range, no grade explanation, no change since last week, and no per-device table by default. It prints as a plain list on one page with a small logo mark.

**Suggested fix.** Group identical alerts ("4 new devices"). Add a week-over-week delta, a device table and a "What went well" section. Add a header with the household name and the generation date. Offer PDF download.

## UX-15 — No celebratory or reassuring states; Home leads with fear

- **Kind:** feature · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `frontend/src/App.jsx` line 161 (line numbers refer to main@f79f4ce)

**Problem.** The hero headline is "Home Radar caught something. N alerts need you." even when the alerts are "new device connected". When the network is clear the hero is plain text and an empty-state sentence. There is no streak, week summary, or positive reinforcement ("7 days with no threats"). Eero, Firewalla and Fing all lead with a reassuring status.

**Suggested fix.** Make the hero a status banner with severity-matched copy. Use a green check animation when no open alerts, a "quiet for N days" streak and a weekly highlights card ("Blocked 1,203 trackers, 0 threats"). Respect prefers-reduced-motion.

## UX-16 — Alerts have no bulk actions, filtering or grouping; repeated alerts flood the list

- **Kind:** ux · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `frontend/src/App.jsx` line 132 (line numbers refer to main@f79f4ce)

**Problem.** Five identical Wi-Fi deauth or new-device alerts show as separate cards. A family can't "mark all as known", filter by severity or device, or snooze. The Home list shows the same title three times in a row.

**Suggested fix.** Group by kind and device with a count ("Wi-Fi deauth x3, last 1m ago"). Add Resolve all, Snooze 24h and a severity filter. Show a per-alert timeline.

## UX-17 — Dark mode follows the OS only; no in-app theme toggle, and accent buttons lose depth

- **Kind:** docs · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `frontend/src/styles.css` line 497 (line numbers refer to main@f79f4ce)

**Problem.** Dark theme works well through prefers-color-scheme, but there is no manual switch (data-theme exists in CSS but nothing sets it in the UI). Dashboard tablets and kiosk displays often need an explicit override. Charts in dark mode are low contrast (see UX-10).

**Suggested fix.** Add a Theme selector (System, Light, Dark) in Settings that sets data-theme and persists it in localStorage. Add a large-text option for kiosk or TV use.

