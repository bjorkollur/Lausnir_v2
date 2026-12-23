import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithProviders } from "../test/renderWithProviders";
import { StatusBanner, statusTag } from "./DocStatus";
import type { RegulationLink } from "../api/types";

const link = (over: Partial<RegulationLink>): RegulationLink => ({
  relation: "amended_by", document_id: "x", source: "reglugerdir", is_law: false,
  case_number: "1/2021", title: null, document_date: null, in_force: true, ...over,
});

describe("StatusBanner", () => {
  it("says nothing for a ruling or a regulation with every amendment worked in", () => {
    const { container } = renderWithProviders(<StatusBanner inForce={null} textStatus={null} kind="regulation" />);
    expect(container).toBeEmptyDOMElement();
    renderWithProviders(<StatusBanner inForce textStatus="consolidated" kind="regulation" />);
    expect(screen.queryByTestId("status-repealed")).toBeNull();
  });

  it("marks a repealed regulation and links the one that repealed it", () => {
    renderWithProviders(<StatusBanner inForce={false} textStatus="unamended" kind="regulation"
      links={[link({ relation: "repealed_by", document_id: "r9", case_number: "540/2020" })]} />);
    expect(screen.getByText("Reglugerðin er fallin úr gildi")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "540/2020" })).toHaveAttribute("href", "/domur/r9");
  });

  it("marks a repealed act", () => {
    renderWithProviders(<StatusBanner inForce={false} kind="law" />);
    expect(screen.getByText("Lögin eru fallin úr gildi")).toBeInTheDocument();
  });

  it("names the amendments not worked in, linked when they are in the collection", () => {
    renderWithProviders(<StatusBanner inForce textStatus="pending" pending={["504/2025", "1152/2025"]} kind="regulation"
      links={[link({ document_id: "a1", case_number: "504/2025" })]} />);
    expect(screen.getByTestId("status-pending")).toHaveTextContent(
      "Ekki er búið að færa allar breytingar inn í textann");
    expect(screen.getByRole("link", { name: "504/2025" })).toHaveAttribute("href", "/domur/a1");
    expect(screen.getByText("1152/2025")).toBeInTheDocument();
  });

  it("calls published text with amendments a frumtexti and lists them", () => {
    renderWithProviders(<StatusBanner inForce textStatus="original" kind="regulation"
      links={[link({ document_id: "a2", case_number: "12/2003" }), link({ relation: "authorized_by", is_law: true })]} />);
    expect(screen.getByTestId("status-original")).toHaveTextContent("Frumtexti");
    expect(screen.getByRole("link", { name: "12/2003" })).toBeInTheDocument();
  });
});

describe("StatusBanner long lists", () => {
  it("names the first twelve and the rest on request", async () => {
    const { default: userEvent } = await import("@testing-library/user-event");
    const many = Array.from({ length: 20 }, (_, i) => `${i + 1}/2024`);
    renderWithProviders(<StatusBanner inForce textStatus="pending" pending={many} kind="regulation" />);
    expect(screen.queryByText("13/2024")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "og 8 til viðbótar" }));
    expect(screen.getByText("20/2024")).toBeInTheDocument();
  });
});

describe("statusTag", () => {
  it("gives repeal precedence and nothing for ordinary text", () => {
    expect(statusTag(false, "pending")).toBe("brottfallin");
    expect(statusTag(true, "pending")).toBe("breytingar ófærðar");
    expect(statusTag(true, "original")).toBe("frumtexti");
    expect(statusTag(true, "consolidated")).toBeNull();
    expect(statusTag(null, null)).toBeNull();
  });
});
