import { fireEvent, screen } from "@testing-library/react";

// Opens a closed line such as "This week" on Home or "Advanced" in Settings (components/Fold.jsx),
// the way a person does. Answers with the line.
export async function openLine(name) {
  const heading = await screen.findByRole("heading", { name });
  const line = heading.closest("details");
  fireEvent.click(heading.closest("summary"));
  await screen.findByRole("heading", { name });
  if (!line.open) throw new Error(`"${name}" did not open`);
  return line;
}
