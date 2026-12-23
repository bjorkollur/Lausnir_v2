import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "../test/renderWithProviders";
import { RegulationLinks, LawRegulations } from "./RegulationLinks";
import type { RegulationLink } from "../api/types";

const link = (over: Partial<RegulationLink>): RegulationLink => ({
  relation: "amended_by", document_id: "x", source: "reglugerdir", is_law: false,
  case_number: "1/2021", title: "Reglugerð um breytingu.", document_date: "2021-01-01", in_force: true, ...over,
});

describe("RegulationLinks", () => {
  it("groups by relation, acts to the law page and regulations to the reader", () => {
    renderWithProviders(<RegulationLinks links={[
      link({ relation: "authorized_by", is_law: true, document_id: "law1", case_number: "71/2008", title: "Lög um fiskeldi" }),
      link({ document_id: "r1", case_number: "34/2020" }),
      link({ relation: "repeals", document_id: "r2", case_number: "401/2012", title: "Reglugerð um fiskeldi.", in_force: false }),
    ]} />);
    expect(screen.getByText("Sett með stoð í")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Lög nr\. 71\/2008/ })).toHaveAttribute("href", "/log/law1");
    expect(screen.getByText("Breytt með")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Rg\. 34\/2020/ })).toHaveAttribute("href", "/domur/r1");
    expect(screen.getByText("Fellir brott")).toBeInTheDocument();
    expect(screen.getByText("brottfallin")).toBeInTheDocument();
  });

  it("shows the first ten of a long list and the rest on request", async () => {
    const many = Array.from({ length: 14 }, (_, i) => link({ document_id: `r${i}`, case_number: `${i + 1}/2020` }));
    renderWithProviders(<RegulationLinks links={many} />);
    expect(screen.getAllByRole("link")).toHaveLength(10);
    await userEvent.click(screen.getByRole("button", { name: "Sýna allar (14)" }));
    expect(screen.getAllByRole("link")).toHaveLength(14);
  });

  it("renders nothing without links", () => {
    const { container } = renderWithProviders(<RegulationLinks links={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("LawRegulations", () => {
  it("lists regulations in force, and the repealed ones apart", () => {
    renderWithProviders(<LawRegulations regulations={[
      { document_id: "a", case_number: "540/2020", title: "Reglugerð um fiskeldi.", document_date: "2020-06-03", in_force: true },
      { document_id: "b", case_number: "401/2012", title: "Reglugerð um fiskeldi.", document_date: "2012-05-03", in_force: false },
    ]} />);
    expect(screen.getByRole("heading", { name: "Reglugerðir settar með stoð í lögunum" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Rg\. 540\/2020/ })).toHaveAttribute("href", "/domur/a");
    expect(screen.getByText("Brottfallnar (1)")).toBeInTheDocument();
  });
});
