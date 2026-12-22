// Spanish strings for the trust score: bands, the "why this score" breakdown and how well
// a device is identified. The factor texts themselves come from the backend and are
// translated in backend-text.js.
export default {
  // A device's score is "Bueno"; a passing internet check is "Bien".
  "trust|Good": "Bueno",
  "Fair": "Aceptable",
  // The band on one device; "Needs attention" elsewhere heads a list of several things.
  "trust|Needs attention": "Necesita atención",
  "Not scored yet": "Sin puntuar aún",
  "No problems seen": "Sin problemas a la vista",
  "Minor issues": "Problemas menores",
  "No problems seen so far ({score} / 100), but nobody has approved this device.":
    "Hasta ahora no se han visto problemas ({score} / 100), pero nadie ha aprobado este dispositivo.",
  "Starting point": "Punto de partida",
  "{score} / 100": "{score} / 100",
  "No problems seen, so nothing was taken off": "No se han visto problemas, así que no se restó nada",
  "Scores stay between 0 and 100": "La puntuación se mantiene entre 0 y 100",
  "The score only counts problems Home Radar has seen. It can't tell whose device this is.":
    "La puntuación solo cuenta los problemas que Home Radar ha visto. No puede saber de quién es este dispositivo.",
  "Well identified": "Bien identificado",
  "Partly identified": "Identificado en parte",
  "Not identified yet": "Sin identificar todavía",
  "{label} ({percent}% confident)": "{label} ({percent}% de certeza)",
};
