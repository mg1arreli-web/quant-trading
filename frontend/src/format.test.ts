import { describe, expect, it } from "vitest";
import { pct, shortHash } from "./format";

describe("format helpers", () => {
  it("formats percentages", () => {
    expect(pct(0.2849)).toBe("28.49%");
  });

  it("shortens hashes", () => {
    expect(shortHash("abcdef0123456789", 8)).toBe("abcdef01…");
  });
});
