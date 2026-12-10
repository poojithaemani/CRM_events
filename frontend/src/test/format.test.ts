import { describe, expect, it } from "vitest";
import { formatDateOnly, formatDateTime, formatFieldValue, isHttpUrl, modeLabel, statusLabel } from "../lib/format";

const NY = "America/New_York";

describe("formatDateTime", () => {
  it("marks a bare date as time unknown", () => {
    expect(formatDateTime("2025-03-18", NY)).toBe("Mar 18, 2025 (time unknown)");
  });

  it("uses daylight time after the DST change", () => {
    const text = formatDateTime("2025-03-13T19:00:00Z", NY);
    expect(text).toContain("3:00 PM");
    expect(text).toContain("EDT");
  });

  it("uses standard time before the DST change", () => {
    const text = formatDateTime("2025-03-07T19:00:00Z", NY);
    expect(text).toContain("2:00 PM");
    expect(text).toContain("EST");
  });
});

describe("labels", () => {
  it("names modes and statuses in plain words", () => {
    expect(modeLabel("in_person")).toBe("In person");
    expect(modeLabel("virtual")).toBe("Virtual");
    expect(modeLabel(null)).toBe("Unknown");
    expect(statusLabel("cancelled")).toBe("Cancelled");
    expect(formatFieldValue("mode", "in_person", NY)).toBe("In person");
    expect(formatFieldValue("is_recurring", true, NY)).toBe("Yes");
    expect(formatFieldValue("notes", null, NY)).toBe("—");
    expect(formatFieldValue("attendees", ["a@x.io"], NY)).toEqual(["a@x.io"]);
  });

  it("formats date headings without a time-zone shift", () => {
    expect(formatDateOnly("2025-03-10", "heading")).toBe("Mon 10 Mar 2025");
  });
});

describe("isHttpUrl", () => {
  it("accepts only http(s) links", () => {
    expect(isHttpUrl("https://zoom.us/j/1")).toBe(true);
    expect(isHttpUrl("javascript:alert(1)")).toBe(false);
    expect(isHttpUrl("Zoom")).toBe(false);
  });
});
