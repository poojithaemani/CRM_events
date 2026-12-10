import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Conflict } from "../api/types";
import { ConflictList } from "../components/ConflictList";
import { meetingWithModeConflict } from "./fixtures";

const NY = "America/New_York";

describe("ConflictList", () => {
  it("formats start times like the field table", () => {
    const start: Conflict = {
      field: "start",
      related_fields: [],
      severity: "high",
      crm: "2025-03-13T14:00:00-04:00",
      calendar: "2025-03-13T15:00:00-04:00",
      shown: "2025-03-13T15:00:00-04:00",
      newer_source: null,
      message: "start differs by 60 min",
    };
    render(<ConflictList conflicts={[start]} timeZone={NY} />);
    expect(screen.getByText("Mar 13, 2025, 2:00 PM EDT")).toBeTruthy();
    expect(screen.getAllByText("Mar 13, 2025, 3:00 PM EDT")).toHaveLength(2); // calendar and shown
    expect(screen.queryByText(/T14:00/)).toBeNull();
  });

  it("names fields with their display labels", () => {
    render(<ConflictList conflicts={meetingWithModeConflict.conflicts} timeZone={NY} />);
    expect(screen.getByText("Mode")).toBeTruthy();
    expect(screen.getByText("(also affects: Location)")).toBeTruthy();
  });
});
