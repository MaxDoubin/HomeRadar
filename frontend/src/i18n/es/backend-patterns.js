// The parts of backend text whose Spanish a plain "{placeholder}" entry can't carry:
// stand-ins for a device without a name, and sentences whose grammar depends on several
// counts or on the hour. Used by translateBackend() (src/lib/backendText.js).
//
// `patterns` are tried after the dictionary entries: [regex, (match, helpers) => Spanish].
// A pattern may return null to say "not mine", and the text stays in English.
// Helpers: tr() translates a nested piece, all() a list of whole pieces (null if any is unknown),
// name() a device name (only what the backend made up itself is translated), type() a device type,
// clock() "9:05 PM" as the rest of the app writes it.
const n = (count, one, many) => `${count} ${Number(count) === 1 ? one : many}`;
const joined = (count) => `se ${Number(count) === 1 ? "conectó" : "conectaron"} ${n(count, "dispositivo nuevo", "dispositivos nuevos")}`;
// "las 9:05 p.m.", but "la 1:05 p.m."
const theHour = (text, clock) => `${/^1(\D|$)/.test(text) ? "la" : "las"} ${clock(text)}`;
// "around 3 AM" / "around noon" as the habit model words it.
const around = (hour, clock) => (hour === "midnight" ? "cerca de la medianoche" : hour === "noon" ? "cerca del mediodía" : `cerca de ${theHour(hour, clock)}`);

export default {
  "A device": "Un dispositivo",
  "everyone at home": "todos en casa",
  "A device on your network": "Un dispositivo de tu red",
  "a device on your network": "un dispositivo de tu red",
  "this appliance's IP address": "la dirección IP del equipo de Home Radar",
  "one device": "un dispositivo",
  "less than a minute": "menos de un minuto",
};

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

const REASON_LEADS = { Reason: "Motivo", Reasons: "Motivos", "Still lowering it": "Lo que todavía le resta puntos" };

// A description put inside a sentence needs its article: "la puntuación del dispositivo
// Nintendo", "en la impresora HP". Only for descriptions of ours, never for a real name.
const FEMININE = /^(?:impresora|cámara|computadora|consola|laptop|tableta|máquina|bocina)\b/i;
export const withArticle = (preposition, words) => (
  /^(?:un|una|el|la|todos?)\b/i.test(words) ? `${preposition} ${words}` // it has one: "de un dispositivo"
    : FEMININE.test(words) ? `${preposition} la ${words}` : preposition === "de" ? `del ${words}` : preposition === "a" ? `al ${words}` : `${preposition} el ${words}`
);

export const patterns = [
  // A form check whose rule is a technical expression nobody needs to read.
  [/^String should match pattern '.+'$/, () => "El formato no es válido"],

  // Habit alerts: "Living room camera sent 48 MB around 3 AM, …, and contacted 4 websites …."
  [/^(.+?) ((?:sent|contacted|had|made) .+)\.$/, (m, { name, clock }) => {
    const reasons = m[2].split(/,? and (?=(?:contacted|had|made) \d)/).map((reason) => habitReason(reason, clock));
    return reasons.every(Boolean) ? `${name(m[1])} ${reasons.join(" y ")}.` : null;
  }],

  // Trust score: "Network exposure: telnet management exposed", "Label: -3" as the score
  // lists its reasons, and the reasons for a change on the timeline.
  [/^Network exposure: (.+)$/, (m, { tr, upperFirst, lowerFirst }) => `Exposición en la red: ${lowerFirst(tr(upperFirst(m[1])))}`],
  [/^([^.]+): ([+-]\d+)$/, (m, { all }) => { const label = all([m[1]]); return label && `${label[0]}: ${m[2]}`; }],
  [/^(Reasons?|Still lowering it): (.+)\.$/, (m, { tr, lowerFirst }) => `${REASON_LEADS[m[1]]}: ${m[2].split("; ").map((part) => {
    const [, label, points] = /^(.+) \((\d+) points? off\)$/.exec(part) || [];
    if (!label) return tr(part);
    const spanish = tr(label);
    return `${spanish === label ? label : lowerFirst(spanish)} (${n(points, "punto menos", "puntos menos")})`;
  }).join("; ")}.`],

  // Weekly summary headline
  [/^(\d+) lookups? of (?:a )?dangerous websites? stopped this week(?:, and (\d+) new devices? joined)?\.$/,
    (m) => `Esta semana se ${Number(m[1]) === 1 ? "detuvo" : "detuvieron"} ${n(m[1], "consulta de un sitio web peligroso", "consultas de sitios web peligrosos")}${m[2] ? ` y ${joined(m[2])}` : ""}.`],
  [/^This week: (?:(\d+) new devices? joined)?(?: and )?(?:(\d+) alerts? raised)?\.$/, (m) => {
    const parts = [m[1] && joined(m[1]), m[2] && `hubo ${n(m[2], "alerta", "alertas")}`].filter(Boolean);
    return parts.length ? `Esta semana ${parts.join(" y ")}.` : null;
  }],

  // Internet health: how long, and since when
  [/^Your internet was slow for (.+?) (?:starting )?at (\d.*)$/, (m, { tr, clock }) => `Tu internet estuvo lento durante ${tr(m[1])}, desde ${theHour(m[2], clock)}`],
  [/^Your internet was down for (.+?) (?:starting )?at (\d.*)$/, (m, { tr, clock }) => `Tu internet estuvo caído durante ${tr(m[1])}, desde ${theHour(m[2], clock)}`],
  [/^Your internet has been down for (.+?), since (\d.*)$/, (m, { tr, clock }) => `Tu internet lleva ${tr(m[1])} caído, desde ${theHour(m[2], clock)}`],
  [/^(\d+) hours?(?: (\d+) minutes?)?$/, (m) => n(m[1], "hora", "horas") + (m[2] ? ` y ${n(m[2], "minuto", "minutos")}` : "")],
  [/^(\d+) minutes?$/, (m) => n(m[1], "minuto", "minutos")],

  // Bedtimes
  [/^Bedtime until (\d.*)$/, (m, { clock }) => `Hora de dormir hasta ${theHour(m[1], clock)}`],
  [/^Bedtime starts at (\d.*)$/, (m, { clock }) => `La hora de dormir empieza a ${theHour(m[1], clock)}`],
];
