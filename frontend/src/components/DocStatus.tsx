import { useState, type ReactElement } from "react";
import { Link } from "react-router-dom";
import type { RegulationLink, TextStatus } from "../api/types";

/** What a statute's or regulation's text is: repealed, or not yet showing every
 *  amendment. Everything else (rulings, theses) has neither and gets nothing. */
interface Status {
  inForce?: boolean | null;
  textStatus?: TextStatus | null;
  pending?: string[];
  /** The regulation's links: amendments and repeals are named and linked from them. */
  links?: RegulationLink[];
  kind: "law" | "regulation";
}

function RegRef({ number, links }: { number: string; links: RegulationLink[] }) {
  const l = links.find((x) => !x.is_law && x.case_number === number);
  return l ? (
    <Link to={`/domur/${l.document_id}`} className="text-accent hover:underline underline-offset-2">
      {number}
    </Link>
  ) : (
    <span>{number}</span>
  );
}

/** A regulation can have dozens of amendments not worked in (580/2021: 75);
 *  the banner names the first few and the rest on request. */
const SHOWN = 12;

function RefList({ numbers, links }: { numbers: string[]; links: RegulationLink[] }) {
  const [all, setAll] = useState(false);
  const shown = all ? numbers : numbers.slice(0, SHOWN);
  return (
    <>
      {shown.map((n, i) => (
        <span key={n}>
          {i > 0 && ", "}
          <RegRef number={n} links={links} />
        </span>
      ))}
      {numbers.length > SHOWN && !all && (
        <>
          {" "}
          <button type="button" onClick={() => setAll(true)} className="text-accent hover:underline">
            og {numbers.length - SHOWN} til viðbótar
          </button>
        </>
      )}
    </>
  );
}

/** Above the text, where nobody can miss it: a repealed act is not the law, and a
 *  regulation with amendments not worked in does not read as in force. */
export function StatusBanner({ inForce, textStatus, pending = [], links = [], kind }: Status) {
  const repealedBy = links.filter((l) => l.relation === "repealed_by").map((l) => l.case_number ?? "");
  const amendedBy = links.filter((l) => l.relation === "amended_by").map((l) => l.case_number ?? "");
  const notes: ReactElement[] = [];

  if (inForce === false) {
    notes.push(
      <div key="repealed" data-testid="status-repealed"
           className="rounded-md border border-danger/30 bg-danger-soft px-4 py-3 text-meta text-ink">
        <p className="font-semibold text-danger">
          {kind === "law" ? "Lögin eru fallin úr gildi" : "Reglugerðin er fallin úr gildi"}
        </p>
        <p className="mt-0.5">
          Textinn er ekki gildandi réttur.
          {repealedBy.length > 0 && (
            <> Felld brott með <RefList numbers={repealedBy.filter(Boolean)} links={links} />.</>
          )}
        </p>
      </div>,
    );
  }
  if (textStatus === "pending" || textStatus === "original") {
    const numbers = textStatus === "pending" ? pending : amendedBy.filter(Boolean);
    notes.push(
      <div key="text" data-testid={`status-${textStatus}`}
           className="rounded-md border border-border-strong bg-surface-sunken px-4 py-3 text-meta text-ink">
        <p className="font-semibold">
          {textStatus === "pending"
            ? "Ekki er búið að færa allar breytingar inn í textann"
            : "Frumtexti: breytingar hafa ekki verið færðar inn"}
        </p>
        {numbers.length > 0 && (
          <p className="mt-0.5">
            {textStatus === "pending" ? "Ófærðar breytingar" : "Breytt með"}: <RefList numbers={numbers} links={links} />.
          </p>
        )}
      </div>,
    );
  }
  if (notes.length === 0) return null;
  return <div className="mt-6 space-y-2">{notes}</div>;
}

/** A short word for the results list: the same facts as the banner, at a glance. */
export function statusTag(inForce?: boolean | null, textStatus?: TextStatus | null): string | null {
  if (inForce === false) return "brottfallin";
  if (textStatus === "pending") return "breytingar ófærðar";
  if (textStatus === "original") return "frumtexti";
  return null;
}
