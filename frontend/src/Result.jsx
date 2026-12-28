import { useEffect, useState } from "react";
import { api } from "./api.js";

const QUESTIONS = [["project", "Right project?"], ["company", "Right company?"], ["person", "Right person?"], ["build", "Will it be built?"]];
const plain = (s) => String(s || "").replaceAll("_", " ");
const web = (u) => /^https?:\/\//i.test(u || "");

function Link({ url, children }) {
  return web(url) ? <a href={url} target="_blank" rel="noreferrer noopener">{children}</a> : <>{children}</>;
}

function site(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; }
}

function Contact({ c }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(c.value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch { /* the value can still be selected by hand */ }
  }
  return (
    <li>
      <span className="value">{c.value}</span>
      {navigator.clipboard && <button className="quiet" onClick={copy} aria-label={`Copy ${c.value}`}>{copied ? "Copied" : "Copy"}</button>}
      <span className="about">
        {c.who} ({c.type}). <Link url={c.url}>Source</Link>
        {c.note && <em>Check first: {c.note}.</em>}
      </span>
    </li>
  );
}

function Proof({ items, empty }) {
  if (!items.length) return <p className="hint">{empty}</p>;
  return (
    <ul className="proof">
      {items.map((e, i) => (
        <li key={i}>
          {e.claim}
          {e.quote && <q>{e.quote}</q>}
          {e.url && (
            <span className="from">
              <Link url={e.url}>{plain(e.doc_type)} on {site(e.url)}</Link>
              {e.date && `, ${e.date}`}{e.preview && ", seen only in a search preview"}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

function Row({ name, children }) {
  return children ? <div><dt>{name}</dt><dd>{children}</dd></div> : null;
}

export default function Result({ runId, index }) {
  const [r, setR] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    api.lead(runId, index).then((x) => live && setR(x), (e) => live && setError(e.message));
    return () => { live = false; };
  }, [runId, index]);

  if (error) return <p className="notice bad" role="alert">{error}</p>;
  if (!r) return <p className="hint">Opening the result</p>;
  const { lead, answer: a } = r;
  const company = a.real_company || a.developer;
  const ownerOnly = !a.developer && a.landowner;

  return (
    <article>
      <h2 className="project">{lead.project || lead.address}</h2>
      <p className="where">{[lead.address, lead.city, `${lead.state} ${lead.zip}`].filter(Boolean).join(", ")}</p>
      <p className="planned">{lead.description}</p>

      <section className="answer">
        <div className="who">
          <h3>{a.contact_person || (a.developer || a.landowner ? "No person found" : "Not found")}</h3>
          {a.contact_role && <p>{a.contact_role}</p>}
          {company && company !== a.contact_person && <p className="company">{company}</p>}
          {ownerOnly && <p className="company">{a.landowner} (owner, not confirmed as developer)</p>}
        </div>
        <div className="contacts">
          {r.contacts.length ? <ul>{r.contacts.slice(0, 5).map((c) => <Contact key={c.value} c={c} />)}</ul>
            : <p>No contact details found.</p>}
        </div>
        <p className="next"><strong>{r.action}.</strong> {r.action_detail}</p>
      </section>

      <section>
        <h3>How sure is this?</h3>
        <dl className="scores">
          {QUESTIONS.map(([k, q]) => (
            <div key={k} className={`score ${a.scores[k].score.toLowerCase().replace(" ", "-")}`}>
              <dt>{q}</dt>
              <dd><strong>{a.scores[k].score}</strong>{a.scores[k].reason}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section>
        <h3>Project details</h3>
        <dl className="facts">
          <Row name="Status">{r.status}{a.status_text && `. ${a.status_text}`}</Row>
          <Row name="Next date">{a.next_date}</Row>
          <Row name="Developer">{a.developer}</Row>
          <Row name="Company behind it">{a.real_company && `${a.real_company} (link ${r.link})`}</Row>
          <Row name="Applicant">{a.applicant}</Row>
          <Row name="Landowner">{a.landowner}</Row>
          <Row name="Why this person">{a.contact_why}</Row>
          <Row name="Backup person">{a.backup_person && `${a.backup_person}${a.backup_role ? `, ${a.backup_role}` : ""}`}</Row>
          <Row name="Ownership change">{a.ownership_change}</Row>
          <Row name="Builder">{a.builder ? `${a.builder} (${plain(a.builder_level)})` : "None found"}</Row>
        </dl>
      </section>

      <section><h3>Evidence for</h3><Proof items={r.evidence_for} empty="No evidence was found." /></section>
      <section><h3>Evidence against, or uncertain</h3><Proof items={r.evidence_against} empty="Nothing was found against this answer." /></section>

      {a.rejected.length > 0 && (
        <details>
          <summary>Other names, and why they were not chosen ({a.rejected.length})</summary>
          <dl className="facts">{a.rejected.map((n) => <Row key={n.name} name={n.name}>{n.reason}</Row>)}</dl>
        </details>
      )}
      {r.not_checked.length > 0 && (
        <details>
          <summary>Not checked ({r.not_checked.length})</summary>
          <ul className="plain">{r.not_checked.map((n) => <li key={n}>{n}</li>)}</ul>
        </details>
      )}
      {r.removed.length > 0 && (
        <details>
          <summary>Removed because the source did not support it ({r.removed.length})</summary>
          <ul className="plain">{r.removed.map((n) => <li key={n}>{n}</li>)}</ul>
        </details>
      )}
      <details>
        <summary>Documents read ({r.documents.length})</summary>
        <ul className="plain">
          {r.documents.map((d, i) => (
            <li key={i}>
              <Link url={d.url}>{d.title || d.url}</Link>{" "}
              <span className="from">{d.preview && "preview of "}{plain(d.doc_type)}{d.date && `, ${d.date}`}{d.same_project && ", about this project"}</span>
            </li>
          ))}
        </ul>
      </details>
      <details>
        <summary>Searches ({r.searches.length})</summary>
        <ul className="plain">
          {r.searches.map((s) => (
            <li key={s.n}>{s.query} <span className="from">{s.useful} of {s.total} useful{s.found && ", found the project"}</span></li>
          ))}
        </ul>
      </details>
      <p className="hint">
        {r.run.date}: {r.run.searches} searches, {r.run.pages} pages opened, {r.run.failed_pages} failed{r.run.cost_usd >= 0.005 && `, about $${r.run.cost_usd.toFixed(2)}`}.{" "}
        <a href={api.reportUrl(runId, index)} download={api.reportName(runId, index)}>Download report</a>
      </p>
    </article>
  );
}
