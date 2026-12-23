import { useEffect, useState } from "react";
import { flushSync } from "react-dom";

// Prints one sheet instead of the whole page. The caller renders its sheet directly under
// <body> while `printing` is true, and the stylesheet hides everything else while `className`
// is on <body>.
export function usePrintSheet(className) {
  const [printing, setPrinting] = useState(false);
  useEffect(() => {
    if (!printing) return undefined;
    const done = () => setPrinting(false);
    document.body.classList.add(className);
    window.addEventListener("afterprint", done);
    return () => { document.body.classList.remove(className); window.removeEventListener("afterprint", done); };
  }, [printing, className]);
  const print = () => {
    // The sheet must be in the page before the (blocking) print dialog opens.
    flushSync(() => setPrinting(true));
    document.body.classList.add(className);
    try {
      window.print();
    } catch {
      setPrinting(false);
    }
  };
  return [printing, print];
}
