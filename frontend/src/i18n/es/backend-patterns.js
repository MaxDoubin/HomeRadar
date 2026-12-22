// The parts of backend text whose Spanish a plain "{placeholder}" entry can't carry:
// stand-ins for a device without a name, and sentences whose grammar depends on several
// counts or on the hour. Used by translateBackend() (src/lib/backendText.js).
//
// `patterns` are tried after the dictionary entries: [regex, (match, helpers) => Spanish].
// A pattern may return null to say "not mine", and the text stays in English.
// Helpers: tr() translates a nested piece, all() a list of whole pieces (null if any is unknown),
// name() a device name (the backend's stand-ins are translated; real names are kept), type() a
// device type, clock() "9:05 PM" as the rest of the app writes it.
const n = (count, one, many) => `${count} ${Number(count) === 1 ? one : many}`;
const joined = (count) => `se ${Number(count) === 1 ? "conectó" : "conectaron"} ${n(count, "dispositivo nuevo", "dispositivos nuevos")}`;
// "las 9:05 p. m.", but "la 1:05 p. m."
const theHour = (text, clock) => `${/^1(\D|$)/.test(text) ? "la" : "las"} ${clock(text)}`;
// "around 3 AM" / "around noon" as the habit model words it.
const around = (hour, clock) => (hour === "midnight" ? "cerca de la medianoche" : hour === "noon" ? "cerca del mediodía" : `cerca de ${theHour(hour, clock)}`);

export default {
  "A device": "Un dispositivo",
  "a device": "un dispositivo",
  "a device on your network": "un dispositivo de tu red",
  "Unrecognized device": "Dispositivo no reconocido",
  "this appliance's IP address": "la dirección IP del equipo de Home Radar",
  "the whole household": "todo el hogar",
  "one device": "un dispositivo",
  "less than a minute": "menos de un minuto",
};

// Names the backend makes up from what it knows, for a device with none of its own.
// "Espressif IoT device" is one: nobody at home names a thing that. "Kids' tablet" could be a real name, so
// a maker followed by an everyday word is left alone.
export const names = [
  [/^Unnamed (.+) device$/, (m) => `Dispositivo ${m[1]} sin nombre`],
  [/^Device \(private address\)$/, () => "Dispositivo (dirección privada)"],
  [/^(.+) \(private address\)$/, (m, { type }) => `${type(m[1])} (dirección privada)`],
  [/^([^']+) (iot device|IoT device|smart device)$/, (m, { type }) => `${type(m[2] === "smart device" ? "iot device" : m[2])} ${m[1]}`],
];

// One reason from the habit model, e.g. "sent 48 MB around 3 AM, when it is usually almost idle (about 12 KB)".
const SIZE = "([\\d.]+ (?:GB|MB|KB|bytes))";
const HOUR = "(midnight|noon|\\d+ [AP]M)";
const HABIT_REASONS = [
  [new RegExp(`^sent ${SIZE} around ${HOUR}, when it is usually almost idle \\(about ${SIZE}\\)$`),
    (m, clock) => `envió ${m[1]} ${around(m[2], clock)}, cuando normalmente casi no hace nada (unos ${m[3]})`],
  [new RegExp(`^sent (\\d+)x more data than it usually does around ${HOUR} \\(${SIZE} vs\\. about ${SIZE}\\)$`),
    (m, clock) => `envió ${m[1]} veces más datos de lo habitual ${around(m[2], clock)} (${m[3]} frente a unos ${m[4]})`],
  [/^contacted (\d+) websites it has never used before$/, (m) => `visitó ${m[1]} sitios web que nunca había usado`],
  [/^had (\d+) requests blocked by your filters$/, (m) => `tuvo ${m[1]} solicitudes bloqueadas por tus filtros`],
  [new RegExp(`^made (\\d+) DNS requests around ${HOUR}, when it usually makes almost none$`),
    (m, clock) => `hizo ${m[1]} consultas DNS ${around(m[2], clock)}, cuando normalmente no hace casi ninguna`],
  [new RegExp(`^made (\\d+) DNS requests around ${HOUR}, about (\\d+)x its usual (\\d+)$`),
    (m, clock) => `hizo ${m[1]} consultas DNS ${around(m[2], clock)}, unas ${m[3]} veces sus ${m[4]} habituales`],
];
const habitReason = (text, clock) => {
  for (const [regex, render] of HABIT_REASONS) {
    const match = regex.exec(text);
    if (match) return render(match, clock);
  }
  return null;
};

export const patterns = [
  // A form check whose rule is a technical expression nobody needs to read.
  [/^String should match pattern '.+'$/, () => "El formato no es válido"],

  // Habit alerts: "Living room camera sent 48 MB around 3 AM, …, and contacted 4 websites …."
  [/^(.+?) ((?:sent|contacted|had|made) .+)\.$/, (m, { name, clock }) => {
    const reasons = m[2].split(/,? and (?=(?:contacted|had|made) \d)/).map((reason) => habitReason(reason, clock));
    return reasons.every(Boolean) ? `${name(m[1])} ${reasons.join(" y ")}.` : null;
  }],

  // Trust score: "Network exposure: telnet management exposed", and "Label: -3" from the score history.
  [/^Network exposure: (.+)$/, (m, { tr, upperFirst, lowerFirst }) => `Exposición en la red: ${lowerFirst(tr(upperFirst(m[1])))}`],
  [/^([^.]+): ([+-]\d+)$/, (m, { all }) => { const label = all([m[1]]); return label && `${label[0]}: ${m[2]}`; }],
  [/^Reason: (.+)\.$/, (m, { tr }) => `Motivo: ${m[1].split("; ").map(tr).join("; ")}.`],

  // Weekly summary headline
  [/^(\d+) dangerous connections? stopped this week(?:, and (\d+) new devices? joined)?\.$/,
    (m) => `Esta semana se ${Number(m[1]) === 1 ? "detuvo" : "detuvieron"} ${n(m[1], "conexión peligrosa", "conexiones peligrosas")}${m[2] ? ` y ${joined(m[2])}` : ""}.`],
  [/^This week: (?:(\d+) new devices? joined)?(?: and )?(?:(\d+) alerts? raised)?\.$/, (m) => {
    const parts = [m[1] && joined(m[1]), m[2] && `hubo ${n(m[2], "alerta", "alertas")}`].filter(Boolean);
    return parts.length ? `Esta semana ${parts.join(" y ")}.` : null;
  }],

  // Internet health: how long, and since when
  [/^Your internet was slow for (.+?) (?:starting )?at (\d.*)$/, (m, { tr, clock }) => `Tu internet estuvo lento durante ${tr(m[1])}, desde ${theHour(m[2], clock)}`],
  [/^Your internet was down for (.+?) at (\d.*)$/, (m, { tr, clock }) => `Tu internet estuvo caído durante ${tr(m[1])}, desde ${theHour(m[2], clock)}`],
  [/^Your internet has been down for (.+?) at (\d.*)$/, (m, { tr, clock }) => `Tu internet lleva ${tr(m[1])} caído, desde ${theHour(m[2], clock)}`],
  [/^(\d+) hours?(?: (\d+) minutes?)?$/, (m) => n(m[1], "hora", "horas") + (m[2] ? ` y ${n(m[2], "minuto", "minutos")}` : "")],
  [/^(\d+) minutes?$/, (m) => n(m[1], "minuto", "minutos")],

  // Bedtimes
  [/^Offline until (\d.*)$/, (m, { clock }) => `Sin internet hasta ${theHour(m[1], clock)}`],
  [/^Goes offline at (\d.*)$/, (m, { clock }) => `Se queda sin internet a ${theHour(m[1], clock)}`],
];
