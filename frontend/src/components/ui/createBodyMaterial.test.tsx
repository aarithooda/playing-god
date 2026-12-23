import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CreateBodyPanel } from "./CreateBodyPanel";

afterEach(cleanup);

const ok = async (..._args: unknown[]) => ({ ok: true }) as const;

/** D-072: a body without a chosen material gets one assumed from its type when it hits something. The form sends only a real choice, and
 *  otherwise SHOWS what will be assumed: the assumption is never silent. */
describe("CreateBodyPanel material", () => {
  async function create(role: string | null, material: string | null) {
    const onCreate = vi.fn(ok);
    render(<CreateBodyPanel disabled={false} onCreate={onCreate} />);
    fireEvent.click(screen.getByText("Add body…"));
    if (role) fireEvent.change(screen.getByLabelText("Physics role"), { target: { value: role } });
    if (material !== null) fireEvent.change(screen.getByLabelText("Material"), { target: { value: material } });
    fireEvent.click(screen.getByText("Create"));
    await waitFor(() => expect(onCreate).toHaveBeenCalledTimes(1));
    return onCreate.mock.calls[0]![0] as Record<string, unknown>;
  }

  it.each([null, "star", "planet"])("sends no material when none was chosen (role %s)", async (role) => {
    const payload = await create(role, null);
    expect(payload).not.toHaveProperty("material");
  });

  it("sends exactly the material the user chose", async () => {
    const payload = await create("star", "iron");
    expect(payload.material).toEqual({ profileId: "iron", layers: null });
  });

  it.each([["planet", "Assumed: Silicate rock"], ["star", "Assumed: Gas (hydrogen-helium)"]])("shows what is assumed for a %s", (role, label) => {
    render(<CreateBodyPanel disabled={false} onCreate={ok} />);
    fireEvent.click(screen.getByText("Add body…"));
    fireEvent.change(screen.getByLabelText("Physics role"), { target: { value: role } });
    const select = screen.getByLabelText("Material") as HTMLSelectElement;
    expect(select.value).toBe("");
    expect(select.options[0]!.textContent).toBe(label);
  });
});
