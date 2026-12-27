import { useState } from "react";
import { Link } from "react-router-dom";
import type { LawBill, LawRegulation, RegulationLink, RegulationRelation } from "../api/types";
import { cleanLawTitle } from "../lib/lawTitle";

/** Reading order in the reader's side column: what the regulation rests on, what it
 *  did to others, then what others did to it. */
const GROUPS: { relation: RegulationRelation; label: string }[] = [
  { relation: "enacted_as", label: "Varð að lögum" },
  { relation: "opinion_on", label: "Fjallar um frumvarp" },
  { relation: "has_opinion", label: "Nefndarálit" },
  { relation: "proposes_change", label: "Lög sem frumvarpið breytir" },
  { relation: "authorized_by", label: "Sett með stoð í" },
  { relation: "amends", label: "Breytir" },
  { relation: "repeals", label: "Fellir brott" },
  { relation: "amended_by", label: "Breytt með" },
  { relation: "repealed_by", label: "Felld brott með" },
];
const PREPARATORY = new Set<RegulationRelation>(["enacted_as", "opinion_on", "has_opinion", "proposes_change"]);
const SHOWN = 10;

const HEADING = "mb-3 text-micro font-medium uppercase tracking-[0.12em] text-ink-faint";

function Repealed({ inForce }: { inForce: boolean | null }) {
  return inForce === false ? <span className="ml-1 text-micro text-ink-faint">brottfallin</span> : null;
}

function LinkItem({ l }: { l: RegulationLink }) {
  const ref = l.is_law ? `Lög nr. ${l.case_number}`
    : l.source === "logskyringargogn" ? `Þskj. ${l.case_number}` : `Rg. ${l.case_number}`;
  return (
    <li className="text-meta">
      <Link
        to={l.is_law ? `/log/${l.document_id}` : `/domur/${l.document_id}`}
        className="text-accent hover:underline underline-offset-2"
      >
        {ref}
      </Link>
      <Repealed inForce={l.in_force} />
      {l.title && (
        <span className="block text-micro text-ink-soft line-clamp-2">
          {l.is_law ? cleanLawTitle(l.title) : l.title}
        </span>
      )}
    </li>
  );
}

function Group({ label, items }: { label: string; items: RegulationLink[] }) {
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, SHOWN);
  return (
    <div className="mb-4">
      <p className="mb-1 text-meta text-ink-faint">{label}</p>
      <ul className="space-y-1.5">
        {shown.map((l) => <LinkItem key={l.document_id} l={l} />)}
      </ul>
      {items.length > SHOWN && !all && (
        <button type="button" onClick={() => setAll(true)} className="mt-1 text-micro text-accent hover:underline">
          Sýna allar ({items.length})
        </button>
      )}
    </div>
  );
}

/** A regulation's amendments, repeals and legal basis, beside its text. */
export function RegulationLinks({ links }: { links: RegulationLink[] }) {
  const groups = GROUPS.map((g) => ({
    ...g,
    items: links
      .filter((l) => l.relation === g.relation)
      .sort((a, b) => (a.document_date ?? "").localeCompare(b.document_date ?? "")),
  })).filter((g) => g.items.length > 0);
  if (groups.length === 0) return null;
  return (
    <section className="mb-8">
      <h2 className={HEADING}>
        {groups.some((g) => PREPARATORY.has(g.relation)) ? "Ferill á Alþingi" : "Tengd fyrirmæli"}
      </h2>
      {groups.map((g) => <Group key={g.relation} label={g.label} items={g.items} />)}
    </section>
  );
}

function LawRegulationItem({ r }: { r: LawRegulation }) {
  return (
    <li className="text-meta">
      <Link to={`/domur/${r.document_id}`} className="text-accent hover:underline underline-offset-2">
        Rg. {r.case_number}
      </Link>
      {r.title && <span className="ml-2 text-ink-soft">{r.title}</span>}
    </li>
  );
}

/** On an act's page: the regulations made under it, those in force first. Repealed ones are folded
 *  away, and so are old ones from the printed volumes that nothing says the standing of. */
export function LawRegulations({ regulations }: { regulations: LawRegulation[] }) {
  if (regulations.length === 0) return null;
  const inForce = regulations.filter((r) => r.in_force === true);
  const folded = [
    { label: "Brottfallnar", items: regulations.filter((r) => r.in_force === false) },
    { label: "Óvíst hvort eru í gildi", items: regulations.filter((r) => r.in_force == null) },
  ].filter((g) => g.items.length > 0);
  return (
    <section className="mt-10 border-t border-border pt-6">
      <h2 className="mb-3 font-serif text-body font-medium text-ink">Reglugerðir settar með stoð í lögunum</h2>
      {inForce.length > 0 && (
        <ul className="space-y-1.5">
          {inForce.map((r) => <LawRegulationItem key={r.document_id} r={r} />)}
        </ul>
      )}
      {folded.map((g) => (
        <details key={g.label} className="mt-4">
          <summary className="cursor-pointer text-meta text-ink-faint">{g.label} ({g.items.length})</summary>
          <ul className="mt-2 space-y-1.5">
            {g.items.map((r) => <LawRegulationItem key={r.document_id} r={r} />)}
          </ul>
        </details>
      ))}
    </section>
  );
}

function BillItem({ b }: { b: LawBill }) {
  return (
    <li className="text-meta">
      <Link to={`/domur/${b.document_id}`} className="text-accent hover:underline underline-offset-2">
        Þskj. {b.case_number}
      </Link>
      {b.act && !b.original && <span className="ml-2 text-ink-faint">lög nr. {b.act}</span>}
      {b.title && <span className="ml-2 text-ink-soft">{b.title}</span>}
      {b.opinions.length > 0 && (
        <span className="block text-micro text-ink-faint">
          Nefndarálit:{" "}
          {b.opinions.map((o, i) => (
            <span key={o.document_id}>
              {i > 0 && ", "}
              <Link to={`/domur/${o.document_id}`} className="text-accent hover:underline underline-offset-2">
                þskj. {o.case_number}
              </Link>
            </span>
          ))}
        </span>
      )}
    </li>
  );
}

/** On an act's page: the bill it began as, the bills that amended it, and folded away
 *  those that were not passed. */
export function LawBills({ bills }: { bills: LawBill[] }) {
  if (bills.length === 0) return null;
  const groups = [
    { label: "Upphaflegt frumvarp", items: bills.filter((b) => b.original) },
    { label: "Frumvörp til breytingalaga", items: bills.filter((b) => !b.original && b.became_law) },
  ].filter((g) => g.items.length > 0);
  const failed = bills.filter((b) => !b.original && !b.became_law);
  return (
    <section className="mt-10 border-t border-border pt-6">
      <h2 className="mb-3 font-serif text-body font-medium text-ink">Lögskýringargögn</h2>
      {groups.map((g) => (
        <div key={g.label} className="mb-4">
          <h3 className="mb-1 text-meta text-ink-faint">{g.label}</h3>
          <ul className="space-y-1.5">{g.items.map((b) => <BillItem key={b.document_id} b={b} />)}</ul>
        </div>
      ))}
      {failed.length > 0 && (
        <details className="mt-4">
          <summary className="cursor-pointer text-meta text-ink-faint">
            Frumvörp sem ekki hafa orðið að lögum ({failed.length})
          </summary>
          <ul className="mt-2 space-y-1.5">{failed.map((b) => <BillItem key={b.document_id} b={b} />)}</ul>
        </details>
      )}
    </section>
  );
}
