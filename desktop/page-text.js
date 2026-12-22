"use strict";
// Words for loading.html and error.html, which show while the dashboard (and its own
// translations) is not there yet. The page follows the computer's language.
const PAGE_TEXT = {
  en: {
    loadingTitle: "Starting Home Radar…",
    loadingBody: "Getting your network protection ready. The first launch can take a little longer, especially on an older computer.",
    loadingHint: "The dashboard opens automatically. No action needed.",
    loadingLabel: "Starting",
    errorTitle: "Home Radar couldn't start",
    crashedTitle: "Home Radar keeps stopping",
    problems: {
      stopped: "The part that watches your network stopped before it was ready.",
      timeout: "Home Radar took too long to start. The computer may be very busy.",
      crashed: "Home Radar stopped several times in a few minutes, so it is waiting for you before it tries again.",
      missing: "Part of Home Radar is missing. An antivirus program may have removed it. Install Home Radar again.",
      "newer-data": "Your Home Radar data was saved by a newer version. Install the newest version to open it. Nothing was changed.",
      "disk-full": "This computer's disk is full. Free some space, then try again.",
    },
    thingsToTry: "Things to try",
    steps: [
      "Quit Home Radar and open it again.",
      "Restart your computer, then try once more.",
      "If it keeps happening, share the details below when you ask for help.",
    ],
    retry: "Try again",
    openLog: "Open log folder",
    details: "Technical details",
    noDetails: "No diagnostic output was captured.",
    fullLog: "Full log:",
    noLog: "There is no log yet.",
  },
  es: {
    loadingTitle: "Iniciando Home Radar…",
    loadingBody: "Preparando la protección de tu red. El primer inicio puede tardar un poco más, sobre todo en un equipo antiguo.",
    loadingHint: "El panel se abre solo. No tienes que hacer nada.",
    loadingLabel: "Iniciando",
    errorTitle: "Home Radar no pudo iniciarse",
    crashedTitle: "Home Radar se detiene una y otra vez",
    problems: {
      stopped: "La parte que vigila tu red se detuvo antes de estar lista.",
      timeout: "Home Radar tardó demasiado en iniciarse. Puede que el equipo esté muy ocupado.",
      crashed: "Home Radar se detuvo varias veces en pocos minutos, así que espera a que tú decidas antes de volver a intentarlo.",
      missing: "Falta una parte de Home Radar. Puede que un antivirus la haya eliminado. Vuelve a instalar Home Radar.",
      "newer-data": "Tus datos de Home Radar se guardaron con una versión más nueva. Instala la versión más reciente para abrirlos. No se cambió nada.",
      "disk-full": "El disco de este equipo está lleno. Libera espacio y vuelve a intentarlo.",
    },
    thingsToTry: "Qué puedes probar",
    steps: [
      "Cierra Home Radar y vuelve a abrirlo.",
      "Reinicia el equipo e inténtalo otra vez.",
      "Si sigue pasando, comparte los detalles de abajo cuando pidas ayuda.",
    ],
    retry: "Intentar de nuevo",
    openLog: "Abrir la carpeta del registro",
    details: "Detalles técnicos",
    noDetails: "No se capturó información de diagnóstico.",
    fullLog: "Registro completo:",
    noLog: "Todavía no hay registro.",
  },
};

function pickLanguage(locale) {
  return String(locale || "").toLowerCase().startsWith("es") ? "es" : "en";
}

function fillPage(document, locale) {
  const language = pickLanguage(locale);
  const text = PAGE_TEXT[language];
  document.documentElement.lang = language;
  for (const element of document.querySelectorAll("[data-t]")) element.textContent = text[element.dataset.t];
  for (const element of document.querySelectorAll("[data-t-label]")) {
    element.setAttribute("aria-label", text[element.dataset.tLabel]);
  }
  return text;
}

if (typeof module !== "undefined") module.exports = { PAGE_TEXT, fillPage, pickLanguage };
