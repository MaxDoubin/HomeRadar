"""The weekly email in Spanish.

The dashboard translates in the browser, and an email is written when no browser is
open. So the digest is composed once, in English, by ``email_digest``, and ``to_spanish``
puts it into Spanish line by line, in the words the dashboard uses. A name somebody
chose is never translated; a line nobody has translated stays as it is.
tests/test_digest_spanish.py fails when the digest gains such a line, or the backend an
alert title that is missing here.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable

from backend.insights.naming import TYPE_NOUNS, UNKNOWN_NAME, compute_display_name, has_own_name

_NOUNS = {
    "access point": "punto de acceso Wi-Fi", "camera": "cámara", "computer": "computadora",
    "doorbell": "timbre con video", "game console": "consola de videojuegos", "laptop": "laptop",
    "media server": "servidor multimedia", "NAS": "NAS", "network switch": "conmutador de red",
    "phone": "teléfono", "printer": "impresora", "router": "router", "server": "servidor",
    "smart device": "dispositivo inteligente", "smart home hub": "centro de casa inteligente",
    "smart plug": "enchufe inteligente", "smart speaker": "bocina inteligente",
    "streaming device": "dispositivo de streaming", "tablet": "tableta", "thermostat": "termostato",
    "TV": "smart TV", "virtual machine": "computadora virtual", "wearable": "reloj o pulsera inteligente",
    "device": "dispositivo",
}
_SEVERITY = {"CRITICAL": "AMENAZA", "WARNING": "ADVERTENCIA", "INFO": "INFORMACIÓN"}


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _described(device: dict) -> str:
    """The description Home Radar made up for a device, in Spanish."""
    name = compute_display_name(device)
    if name == UNKNOWN_NAME:
        return "Dispositivo desconocido"
    if hidden := re.fullmatch(r"(.+) \(private address\)", name):
        noun = next((n for n in _NOUNS if n.lower() == hidden[1].lower()), "device")
        return f"{_capital(_NOUNS[noun])} (dirección privada)"
    noun = TYPE_NOUNS.get(str(device.get("device_type") or "").lower(), "device")
    if name.lower() == noun.lower():
        return _capital(_NOUNS[noun])
    return f"{_capital(_NOUNS[noun])} {name.removesuffix(' ' + noun)}"


def _count(number: str, one: str, many: str) -> str:
    return f"{number} {one if number == '1' else many}"


_NAMED = Callable[[str], str]
_RULE = tuple[re.Pattern[str], str | Callable[[re.Match[str], _NAMED], str]]


def _rules(rows: dict[str, str | Callable[[re.Match[str], _NAMED], str]]) -> list[_RULE]:
    return [(re.compile(pattern, re.S), spanish) for pattern, spanish in rows.items()]


def _joined(m: re.Match[str], named: _NAMED) -> str:
    """"3 new devices joined your network: Den TV, Espressif smart device ×2, and 1 more."""
    text = f"Se {'conectó' if m[1] == '1' else 'conectaron'} {_count(m[1], 'dispositivo nuevo', 'dispositivos nuevos')} a tu red"
    if not m[2]:
        return text + "."
    names = []
    for item in m[2].split(", "):
        name, times = re.fullmatch(r"(.+?)( ×\d+)?", item, re.S).groups()  # type: ignore[union-attr]
        names.append(named(name) + (times or ""))
    return f"{text}: {', '.join(names)}{f' y {m[3]} más' if m[3] else ''}."


def _headline(m: re.Match[str], _named: _NAMED) -> str:
    parts = []
    if m[1]:
        parts.append(f"se {'detuvo' if m[1] == '1' else 'detuvieron'} {_count(m[1], 'consulta de un sitio web peligroso', 'consultas de sitios web peligrosos')}")
    if joined := m[2] or m[3]:
        parts.append(f"se {'conectó' if joined == '1' else 'conectaron'} {_count(joined, 'dispositivo nuevo', 'dispositivos nuevos')}")
    if m[4]:
        parts.append(f"hubo {_count(m[4], 'alerta', 'alertas')}")
    return f"Esta semana {' y '.join(parts)}."


# Alert titles, up to their first ": " (the email leaves out the address or website after it).
_ALERTS = _rules({
    r"New device connected": "Se conectó un dispositivo nuevo",
    r"Home Radar's address changed": "La dirección de Home Radar cambió",
    r"New device waiting for approval": "Un dispositivo nuevo espera tu aprobación",
    r"Type your email password again": "Escribe otra vez la contraseña de tu correo",
    r"Home Radar found (\d+) devices? on your network":
        lambda m, _: f"Home Radar encontró {_count(m[1], 'dispositivo', 'dispositivos')} en tu red",
    r"Many unknown devices appeared at once": "Aparecieron muchos dispositivos desconocidos a la vez",
    r"Suspicious connection": "Conexión sospechosa",
    r"Many Wi-Fi disconnect frames seen": "Se detectaron muchos intentos de desconexión del Wi-Fi",
    r"Blocked a dangerous website": "Se bloqueó un sitio web peligroso",
    r"This device may be using its own encrypted DNS": "Este dispositivo podría estar usando su propio DNS cifrado",
    r"This device tried to use its own encrypted DNS": "Este dispositivo intentó usar su propio DNS cifrado",
    r"Busier than usual online": "Más actividad en internet de lo habitual",
    r"Contacting more websites than usual": "Visita más sitios web de lo habitual",
    r"Sending more data than usual": "Envía más datos de lo habitual",
    r"Unusual activity from (.+)": lambda m, named: f"Actividad inusual: {named(m[1])}",
    r"Your internet was (down|slow) for (.+?) (?:starting )?at (.+)": lambda m, _:
        f"Tu internet estuvo {'caído' if m[1] == 'down' else 'lento'} durante {_duration(m[2])}, desde {_clock(m[3])}",
})


def _duration(text: str) -> str:
    if text == "less than a minute":
        return "menos de un minuto"
    hours, minutes = (re.search(rf"(\d+) {unit}", text) for unit in ("hour", "minute"))
    parts = [hours and _count(hours[1], "hora", "horas"), minutes and _count(minutes[1], "minuto", "minutos")]
    return " y ".join(part for part in parts if part)


def _clock(text: str) -> str:
    text = text.replace("AM", "a.m.").replace("PM", "p.m.")
    return f"{'la' if text.startswith('1:') else 'las'} {text}"


def _alert(m: re.Match[str], named: _NAMED) -> str:
    title, who = m[2], m[3]
    spanish = _apply(_ALERTS, title, named)
    if spanish is None and who:  # "(…)" may belong to the title itself
        spanish = _apply(_ALERTS, f"{title} ({who})", named)
        who = None if spanish else who
    return f"- [{_SEVERITY.get(m[1], m[1])}] {spanish or title}{f' ({named(who)})' if who else ''}"


def _new_device(m: re.Match[str], named: _NAMED) -> str:
    return f"- {named(m[1])} ({_NOUNS[m[2]]})"


_NUMBER = r"([\d,]+)"
_LINES = _rules({
    r"(.*) Home Radar digest: security score (\d+)": lambda m, _: f"{m[1]}: resumen semanal de Home Radar, seguridad {m[2]} de 100",
    r"(.*) weekly security digest": lambda m, _: f"{m[1]}: resumen semanal de seguridad",
    r"Home Radar test email": "Correo de prueba de Home Radar",
    r"This is a test email from Home Radar\. Your email settings work\.":
        "Este es un correo de prueba de Home Radar. Tus ajustes de correo funcionan.",
    r"Household security score: (\d+/100)": r"Puntuación de seguridad del hogar: \1",
    rf"Website lookups checked: {_NUMBER}": r"Consultas de sitios web revisadas: \1",
    rf"Dangerous website lookups stopped: {_NUMBER}": r"Consultas de sitios web peligrosos detenidas: \1",
    rf"Ads and trackers blocked: {_NUMBER}": r"Anuncios y rastreadores bloqueados: \1",
    rf"New devices: {_NUMBER}": r"Dispositivos nuevos: \1",
    r"New devices": "Dispositivos nuevos",
    r"- None": "- Nada esta semana",
    r"- Others were removed from your list since": "- Otros ya se quitaron de tu lista",
    r"- and (\d+) more": r"- y \1 más",
    r"Recent alerts": "Alertas recientes",
    r"- \[(\w+)\] (.+?)(?: \(([^\n]+)\))?": _alert,
    r"Open Home Radar to see the details\.": "Abre Home Radar para ver los detalles.",
    rf"- (.+) \(({'|'.join(_NOUNS)})\)": _new_device,
    r"- (.+)": lambda m, named: f"- {named(m[1])}",
    r"This week at a glance": "Tu semana de un vistazo",
    r"\(([\d-]+) to ([\d-]+)\)": r"(del \1 al \2)",
    r"Highlights": "Lo más importante",
    r"The week in numbers": "La semana en números",
    r"This week's action": "Qué hacer esta semana",
    r"Review pending devices and resolve open alerts\.": "Revisa los dispositivos pendientes y atiende las alertas abiertas.",
    r"Your network looks healthy\. Keep device software and router firmware updated\.":
        "Tu red se ve bien. Mantén actualizados los dispositivos y el firmware del router.",
    r"Open Home Radar: (.+)": r"Abrir Home Radar: \1",
    r"A quiet week: nothing needed your attention\.": "Una semana tranquila: nada necesitó tu atención.",
    r"(\d+) lookups? of (?:a )?dangerous websites? stopped this week(?:, and (\d+) new devices? joined)?()()\.": _headline,
    r"This week: ()()(?:(\d+) new devices? joined)?(?: and )?(?:(\d+) alerts? raised)?\.": _headline,
})
_HIGHLIGHTS = _rules({
    r"Home Radar stopped (\d+) lookups? of (?:a )?dangerous websites?\.(?: Most came from (.+)\.)?": lambda m, named:
        f"Home Radar detuvo {_count(m[1], 'consulta de un sitio web peligroso', 'consultas de sitios web peligrosos')}."
        + (f" De dónde vino la mayoría: {named(m[2])}." if m[2] else ""),
    r"(\d+) new devices? joined your network(?:: (.+?)(?:, and (\d+) more)?)?\.": _joined,
    r"You blocked (\d+) devices?\.": lambda m, _: f"Bloqueaste {_count(m[1], 'dispositivo', 'dispositivos')}.",
    r"(\d+) alerts? raised, all handled\.":
        lambda m, _: f"{_count(m[1], 'alerta, ya atendida', 'alertas, todas atendidas')}.",
    r"(\d+) alerts? raised, (\d+) still open\.":
        lambda m, _: f"{_count(m[1], 'alerta', 'alertas')}, {_count(m[2], 'sigue abierta', 'siguen abiertas')}.",
    r"Protection settings were changed (\d+) times?\.":
        lambda m, _: f"Los ajustes de protección se cambiaron {_count(m[1], 'vez', 'veces')}.",
    r"Internet was paused (\d+) times?\.": lambda m, _: f"El internet se pausó {_count(m[1], 'vez', 'veces')}.",
    r"(\d+) changes? in device trust scores worth a look\.": lambda m, _:
        f"Hubo {_count(m[1], 'cambio', 'cambios')} en las puntuaciones de confianza de los dispositivos que conviene mirar.",
    r"1 ad or tracking request was blocked\.": "Se bloqueó 1 solicitud de anuncios o rastreo.",
    rf"{_NUMBER} ad and tracking requests were blocked\.": r"Se bloquearon \1 solicitudes de anuncios y rastreo.",
})
# The table at the end: "  New devices:          3".
_TABLE = {
    "New devices": "Dispositivos nuevos", "Devices approved": "Dispositivos aprobados",
    "Devices blocked": "Dispositivos bloqueados", "Alerts raised": "Alertas nuevas",
    "Alerts resolved": "Alertas atendidas", "Threats stopped": "Amenazas detenidas",
    "Trackers blocked": "Rastreadores bloqueados", "Protection changes": "Cambios de protección",
    "Pauses": "Pausas de internet", "Trust score changes": "Cambios de puntuación",
}
_TABLE_WIDTH = max(map(len, _TABLE.values())) + 2


def _apply(rules: list[_RULE], text: str, named: _NAMED) -> str | None:
    for pattern, spanish in rules:
        if match := pattern.fullmatch(text):
            return match.expand(spanish) if isinstance(spanish, str) else spanish(match, named)
    return None


def _line(line: str, named: _NAMED) -> str | None:
    if line.startswith("  - "):
        shown = _apply(_HIGHLIGHTS, line[4:], named)
        return None if shown is None else f"  - {shown}"
    if row := re.fullmatch(r"  (\D+): +(\d+)", line):
        return f"  {_TABLE[row[1]] + ':':<{_TABLE_WIDTH}}{row[2]}" if row[1] in _TABLE else None
    return _apply(_LINES, line, named)


def to_spanish(text: str, devices: Iterable[dict] = ()) -> str:
    """``text``, a digest or its subject, in Spanish. ``devices`` are those it may name."""
    descriptions: dict[str, str] = {}
    chosen: set[str] = set()
    for device in devices:
        name = compute_display_name(device)
        if has_own_name(device):
            chosen.add(name)
        else:
            descriptions[name] = _described(device)

    def named(name: str) -> str:
        return name if name in chosen else descriptions.get(name, name)

    out: list[str] = []
    for line in text.split("\n"):
        if re.fullmatch(r"-{4,}", line) and out:
            out.append("-" * len(out[-1]))  # the rule under a heading fits it
            continue
        shown = _line(line, named)
        out.append(line if shown is None else shown)
    return "\n".join(out)
