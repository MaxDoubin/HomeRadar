# Places for a feature's own cards

A feature that wants to show something on an existing page adds **one file** here and edits no page:

    src/slots/<slot>/<slug>.jsx

`<slug>` is the feature's own name, and the file's default export is one object with the same `id`:

```jsx
import React from "react";
import { t } from "../../lib/i18n";
import "../../styles/outage-record.css";

function Card() {
  return <article className="panel"><h2>{t("Outage record")}</h2></article>;
}

export default { id: "outage-record", order: 20, Card };
```

- Each file is a chunk of its own and loads with the page that shows it. Never import a slot file from anywhere else: a test fails, because it would make the first page heavier for everyone.
- Entries are sorted by `priority` (highest first), then by `order` (lowest first).
- A file that throws while it is drawn disappears and the page stays. Its `live()` may fail too: then it has nothing to say.
- Draw nothing (`return null`) when there is nothing to say. Loading, empty, error and not-allowed states belong to the card.
- Follow `useAccess().canChange` (hooks/useAccess.js) for buttons that change something. The appliance decides what is really allowed.
- A new slot is one line in `SLOTS` (lib/slots.js) and one `<Slot name="...">` where it belongs.

## The slots

| Folder | The file exports | Its component gets | Where |
|---|---|---|---|
| `shell` | `{id, order, Bar}` | `features, onNavigate` | one line above every page |
| `home-notices` | `{id, priority, live(features, home), Card}` | `data, reload, onNavigate` | Home, two at most, then "and 1 more" |
| `check-list` | `{id, order, live(features, home), Task}` | `data, done, onNavigate` | Home, one card that shows one task a day |
| `home-actions` | `{id, order, Button}` | `features, reload, onNavigate` | Home, three at most |
| `person` | `{id, order, roles, zone, title, Section}` | `person, devices, reload, onNavigate` | a person's card: `zone: "front"` stands beside Pause, `"more"` is a closed line under "More for Leo" |
| `family` | `{id, order, Card}` | `people, devices, reload, onNavigate` | Family, below the people |
| `drawer` | `{id, order, group, Section}` | `device, onNavigate` | the device panel, at the end of `overview`, `activity`, `rules`, `security` or `privacy` |
| `settings` | `{id, order, section, Card}` | nothing | the end of one section of Settings: `household`, `protection`, `always-reachable`, `email`, `phones`, `computer`, `presentation` |
| `protection` | `{id, order, card, Section}` | `status, reload, onNavigate` | one of the six cards of Protection: `status`, `check`, `broken`, `block`, `allowed`, `setup` |
| `privacy`, `history`, `health` | `{id, order, Card}` | `onNavigate` | Privacy, What happened, Internet health: `order` below 0 stands above the page's own cards, the rest below |
| `alerts` | `{id, match(alert), Extra}` | `alert, reload, onNavigate` | inside an alert's card, below its advice |
| `agreement-footer` | `{id, Card}` | `person` | the foot of the family agreement |

`status` is `null` in the parts `check`, `broken`, `block` and `allowed` of Protection when GET /protection/status could not be had: those four stay on the page without it, because a website can still be checked and allowed. A part that broke without it is drawn again when it arrives after all; one that works keeps what somebody typed.

`person.internet_state` of a `person` slot belongs into `internetStateText()` (lib/internetState.js) as it is: the page has added the household's clock to it.

`home` in `live(features, home)` is `{ status, protection }`: the dashboard's status and the answer of GET /protection/status. `features` is `payload.features` of GET /dashboard.

Priorities on Home are fixed, so that two features never argue: address moved 100, filter not answering 95, disk critical 90, a child's request 80, easy mode running 70, computer needs care 60, the check list 40, when you have time 10.

`roles` are `kid`, `teen`, `adult` and `guest`. At most four `"more"` lines may exist for one role, and a test counts them. `title` is an English key with a Spanish translation; `{name}` in it becomes the person's name. What is behind a closed line is only drawn once it is opened.

In a test, `plantSlots({ person: [entry] })` from lib/slots.js puts an entry in place without a file.
