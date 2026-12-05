import React, { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Modal } from "./Modal";

function Harness({ closeOnEscape = true, closeOnBackdrop = false }) {
  const [open, setOpen] = useState(false);
  return <>
    <main><button onClick={() => setOpen(true)}>Open</button><button>Behind</button></main>
    {open && <Modal label="Example" backdropClassName="bd" className="dlg" closeOnEscape={closeOnEscape} closeOnBackdrop={closeOnBackdrop} onClose={() => setOpen(false)}>
      <button>First</button><input aria-label="Name" /><button>Last</button>
    </Modal>}
  </>;
}

describe("Modal", () => {
  it("moves focus in, traps Tab both ways, closes on Escape and restores focus", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const opener = screen.getByRole("button", { name: "Open" });
    await user.click(opener);
    const dialog = screen.getByRole("dialog", { name: "Example" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(screen.getByRole("button", { name: "First" })).toHaveFocus();
    expect(document.body).toHaveClass("modal-open");
    expect(document.querySelector("main").parentElement.hasAttribute("inert") || document.querySelector("main").parentElement.inert).toBe(true);

    await user.tab();
    await user.tab();
    expect(screen.getByRole("button", { name: "Last" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("button", { name: "First" })).toHaveFocus();
    await user.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Last" })).toHaveFocus();

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
    expect(document.body).not.toHaveClass("modal-open");
  });

  it("ignores Escape when closeOnEscape is false but still traps focus", async () => {
    const user = userEvent.setup();
    render(<Harness closeOnEscape={false} />);
    await user.click(screen.getByRole("button", { name: "Open" }));
    await user.keyboard("{Escape}");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Last" })).toHaveFocus();
  });

  it("closes on a backdrop click only when asked to, never on a click inside", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<Harness />);
    await user.click(screen.getByRole("button", { name: "Open" }));
    await user.click(document.querySelector(".bd"));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    unmount();

    render(<Harness closeOnBackdrop />);
    await user.click(screen.getByRole("button", { name: "Open" }));
    await user.click(screen.getByRole("button", { name: "First" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.click(document.querySelector(".bd"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("only the topmost modal reacts to Escape", async () => {
    const user = userEvent.setup();
    const outer = vi.fn();
    const inner = vi.fn();
    render(<><Modal label="Outer" onClose={outer}><button>A</button></Modal><Modal label="Inner" onClose={inner}><button>B</button></Modal></>);
    await user.keyboard("{Escape}");
    expect(inner).toHaveBeenCalledTimes(1);
    expect(outer).not.toHaveBeenCalled();
  });

  it("leaves the keyboard alone while the pairing screen is on top", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<Modal label="Under" onClose={onClose}><button>A</button></Modal>);
    const gate = document.createElement("div");
    gate.className = "hr-pairing-gate";
    gate.innerHTML = '<input aria-label="Code" /><button>Pair</button>';
    document.body.appendChild(gate);
    const code = screen.getByLabelText("Code");
    code.focus();
    await user.tab();
    expect(screen.getByRole("button", { name: "Pair" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(onClose).not.toHaveBeenCalled();
    gate.remove();
  });
});
