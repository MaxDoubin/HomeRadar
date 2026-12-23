import { fireEvent, screen, waitFor } from "@testing-library/react";

// Opens a closed line such as "This week and in total" on Home or "Advanced" in Settings (components/Fold.jsx),
// the way a person does. Answers with the line.
export async function openLine(name) {
  const heading = await screen.findByRole("heading", { name });
  const line = heading.closest("details");
  fireEvent.click(heading.closest("summary"));
  // The browser reports the opening a moment later, and only then is the content drawn.
  await waitFor(() => { if (!line.querySelector(".fold-body")) throw new Error(`"${name}" did not open`); });
  return line;
}
