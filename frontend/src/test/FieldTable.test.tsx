import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { FieldTable } from "../components/FieldTable";
import { meetingWithModeConflict } from "./fixtures";

function row(label: string): HTMLElement {
  const header = screen.getByRole("rowheader", { name: label });
  return header.closest("tr") as HTMLElement;
}

describe("FieldTable", () => {
  it("shows both sources, the shown value and a labelled status", () => {
    render(<FieldTable meeting={meetingWithModeConflict} timeZone="America/New_York" />);
    const mode = within(row("Mode"));
    expect(mode.getByText("In person")).toBeTruthy();
    expect(mode.getAllByText("Virtual")).toHaveLength(2); // calendar value and shown value
    expect(mode.getByText("conflict")).toBeTruthy();
    expect(mode.getByText("in person vs virtual")).toBeTruthy();
  });

  it("points a related field at the conflict that explains it", () => {
    render(<FieldTable meeting={meetingWithModeConflict} timeZone="America/New_York" />);
    expect(within(row("Location")).getByText("see mode conflict")).toBeTruthy();
  });

  it("renders only http(s) meeting links as links", () => {
    render(<FieldTable meeting={meetingWithModeConflict} timeZone="America/New_York" />);
    const link = within(row("Meeting link")).getAllByRole("link")[0];
    expect(link?.getAttribute("href")).toBe("https://zoom.us/j/1");
    expect(link?.getAttribute("rel")).toBe("noopener noreferrer");
  });
});
