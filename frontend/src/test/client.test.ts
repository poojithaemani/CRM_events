import { describe, expect, it } from "vitest";
import { ApiError, buildQuery } from "../api/client";

describe("buildQuery", () => {
  it("leaves out empty values and false flags", () => {
    expect(buildQuery({ source: "both", has_conflicts: true, has_issues: false, q: "", status: undefined })).toBe(
      "?source=both&has_conflicts=true",
    );
    expect(buildQuery({})).toBe("");
  });
});

describe("ApiError.fromBody", () => {
  it("uses a string detail as is", () => {
    const error = ApiError.fromBody(503, "Service Unavailable", { detail: "No successful sync yet: not run" });
    expect(error.status).toBe(503);
    expect(error.detail).toBe("No successful sync yet: not run");
  });

  it("joins validation messages", () => {
    const body = { detail: [{ msg: "date_to must be on or after date_from" }, { msg: "bad source" }] };
    expect(ApiError.fromBody(422, "Unprocessable Content", body).detail).toBe(
      "date_to must be on or after date_from; bad source",
    );
  });

  it("falls back to the status text", () => {
    expect(ApiError.fromBody(500, "Internal Server Error", "oops").detail).toBe("Internal Server Error");
  });
});
