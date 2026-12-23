"""Names Home Radar made up for itself, all under ``homeradar.home.arpa``.

A phone or tablet asks for one of them to find out whether its lookups come here:

* ``alive.homeradar.home.arpa`` is answered with 127.0.0.1;
* ``<token>.check.homeradar.home.arpa`` is answered "no such name". That the lookup arrived
  is what the features want to know (the ``observe`` hook);
* every other name with this ending is answered "no such name".

They are answered before any rule is looked at, and never written down, counted, kept or
sent on. After "no such name" a computer tries again with the network's own ending
(``....homeradar.home.arpa.lan``), so the ending counts anywhere in the name, as whole labels.
The missing arrival of a token proves nothing: the phone may be using mobile data.
"""
from __future__ import annotations

ENDING = "homeradar.home.arpa"
ALIVE = "alive"
ALIVE_ADDRESS = "127.0.0.1"
CHECK = ".check"
_LABELS = f".{ENDING}."


def ours(domain: str) -> str | None:
    """What stands before our ending: ``alive``, ``<token>.check``.

    "" when nothing stands before it, or anything behind it. None when the name is not ours.
    """
    labels = f".{domain.lower().rstrip('.')}."
    at = labels.find(_LABELS)
    if at < 0:
        return None
    return labels[1:at] if labels.endswith(_LABELS) and at + len(_LABELS) == len(labels) else ""


def check_token(name: str | None) -> str | None:
    """The token of ``<token>.check``, as ``ours`` returned it, else None."""
    return name[: -len(CHECK)] or None if name and name.endswith(CHECK) else None
