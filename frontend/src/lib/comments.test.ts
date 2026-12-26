import { describe, expect, it } from "vitest";
import { showPageMarks } from "./comments";

describe("showPageMarks", () => {
  it("shows where a printed page begins", () => {
    expect(showPageMarks("nær yfir <!-- bls. 11 -->á næstu síðu")).toBe("nær yfir [bls. 11] á næstu síðu");
  });
  it("leaves a mark on its own line on its own line", () => {
    expect(showPageMarks("Lok.\n\n<!-- bls. 12 -->\nUpphaf")).toBe("Lok.\n\n[bls. 12]\nUpphaf");
  });
  it("drops the other comments of the generated markdown", () => {
    expect(showPageMarks("Texti.\n\n<!-- VERDICT -->\n## Dómsorð\n\n<!-- lægra dómstig -->\n\n# Dómur")).toBe(
      "Texti.\n\n\n## Dómsorð\n\n\n\n# Dómur",
    );
  });
  it("leaves other text alone, also what looks like a tag", () => {
    expect(showPageMarks("a < b og <Nafn Nafnsson>")).toBe("a < b og <Nafn Nafnsson>");
  });
});
