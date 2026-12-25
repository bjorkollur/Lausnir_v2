import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import BokasafnPage from "./BokasafnPage";

vi.mock("../hooks/useSources", () => ({
  useSources: () => ({
    data: { catalog: [{ key: "baekur", label: "Bækur og fræðiskrif", count: 4767, children: [
      { key: "logfraediritgerdir", count: 4332 }, { key: "logfraedibaekur", count: 241 }, { key: "eldri_logfraedirit", count: 194 },
    ] }] },
  }),
}));

describe("BokasafnPage", () => {
  it("links to the older law books beside the newer ones", () => {
    render(<MemoryRouter><BokasafnPage /></MemoryRouter>);
    const link = screen.getByRole("link", { name: /Eldri lögfræðirit/ });
    expect(link).toHaveAttribute("href", "/?scope=eldri_logfraedirit");
    expect(link).toHaveTextContent("194");
  });
});
