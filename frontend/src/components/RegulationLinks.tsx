import { useState } from "react";
import { Link } from "react-router-dom";
import type { LawRegulation, RegulationLink, RegulationRelation } from "../api/types";
import { cleanLawTitle } from "../lib/lawTitle";

/** Reading order in the reader's side column: what the regulation rests on, what it
 *  did to others, then what others did to it. */
const GROUPS: { relation: RegulationRelation; label: string }[] = [
  { relation: "authorized_by", label: "Sett með stoð í" },
  { relation: "amends", label: "Breytir" },
  { relation: "repeals", label: "Fellir brott" },
  { relation: "amended_by", label: "Breytt með" },
  { relation: "repealed_by", label: "Felld brott með" },
];
const SHOWN = 10;

const HEADING = "mb-3 text-micro font-medium uppercase tracking-[0.12em] text-ink-faint";

function Repealed({ inForce }: { inForce: boolean | null }) {
  return inForce === false ? <span className="ml-1 text-micro text-ink-faint">brottfallin</span> : null;
}

function LinkItem({ l }: { l: RegulationLink }) {
  const ref = l.is_law ? `Lög nr. ${l.case_number}` : `Rg. ${l.case_number}`;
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
      <h2 className={HEADING}>Tengd fyrirmæli</h2>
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

/** On an act's page: the regulations made under it, in force first, repealed ones
 *  folded away. */
export function LawRegulations({ regulations }: { regulations: LawRegulation[] }) {
  if (regulations.length === 0) return null;
  const inForce = regulations.filter((r) => r.in_force !== false);
  const repealed = regulations.filter((r) => r.in_force === false);
  return (
    <section className="mt-10 border-t border-border pt-6">
      <h2 className="mb-3 font-serif text-body font-medium text-ink">Reglugerðir settar með stoð í lögunum</h2>
      {inForce.length > 0 && (
        <ul className="space-y-1.5">
          {inForce.map((r) => <LawRegulationItem key={r.document_id} r={r} />)}
        </ul>
      )}
      {repealed.length > 0 && (
        <details className="mt-4">
          <summary className="cursor-pointer text-meta text-ink-faint">Brottfallnar ({repealed.length})</summary>
          <ul className="mt-2 space-y-1.5">
            {repealed.map((r) => <LawRegulationItem key={r.document_id} r={r} />)}
          </ul>
        </details>
      )}
    </section>
  );
}
