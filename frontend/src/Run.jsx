import { useCallback, useEffect, useRef, useState } from "react";
import { api, duration } from "./api.js";
import Result from "./Result.jsx";

const STEPS = [
  "Read the lead", "Search the web, the town's agendas and the owner", "Open the best documents", "Choose the main candidate",
  "Find who is behind it", "Check the newest records", "Choose the person", "Find contact details and a builder",
  "Challenge the answer", "Fill gaps", "Write the report",
];

export default function Run({ id, status, onChange }) {
  const [run, setRun] = useState(null);
  const [picked, setPicked] = useState(null);      // null follows the lead being worked on
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const last = useRef("");
  const sheet = useRef(null);

  const load = useCallback(async () => {
    try {
      const now = await api.run(id);
      setRun(now);
      setError("");
      if (last.current && last.current !== now.state) onChange();
      last.current = now.state;
    } catch (e) {
      setError(e.message);
    }
  }, [id, onChange]);

  useEffect(() => { load(); }, [load]);
  const running = run?.state === "running";
  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(load, 2000);
    return () => clearInterval(timer);
  }, [running, load]);

  function pick(i) {
    setPicked(i);
    // Start at the top of the lead. On a phone the sheet sits below the list, so go down to it.
    const box = sheet.current.getBoundingClientRect();
    window.scrollTo(0, box.left > 0 ? 0 : box.top + window.scrollY);
  }

  async function act(what) {
    setBusy(true);
    try {
      await what(id);
      await load();
      onChange();
    } catch (e) {
      setError(e.message);
    }
    setBusy(false);
  }

  if (!run) return <main className="start">{error ? <p className="notice bad" role="alert">{error}</p> : <p>Opening the file</p>}</main>;

  const working = run.leads.findIndex((x) => x.state === "running");
  const shown = picked ?? (working >= 0 ? working : Math.max(0, run.leads.findIndex((x) => x.state === "done")));
  const done = run.leads.filter((x) => x.state === "done").length;
  const left = run.leads.length - done;
  const blocked = status.active_run && status.active_run !== id;

  return (
    <div className="run">
      <aside>
        <div className="file">
          <h1>{run.file}</h1>
          <p>{done} of {run.leads.length} leads finished</p>
          {running ? (
            <button className="quiet strong" disabled={busy || run.stopping} onClick={() => act(api.stop)}>
              {run.stopping ? "Stopping after this step" : "Stop"}
            </button>
          ) : left > 0 && (
            <button className="main" disabled={busy || blocked || status.missing_keys.length > 0} onClick={() => act(api.start)}>
              {done ? `Continue with ${left} ${left === 1 ? "lead" : "leads"}` : `Start ${left} ${left === 1 ? "lead" : "leads"}`}
            </button>
          )}
          {!running && left > 0 && (
            <p className="hint">
              {blocked ? "Another file is being processed. Wait for it to finish, or stop it first."
                : "Each lead takes about 10 to 20 minutes. Leads run one after another. A browser window may open; you can leave it alone."}
            </p>
          )}
          {(error || run.error) && <p className="notice bad" role="alert">{error || run.error}</p>}
        </div>
        <ol className="leads">
          {run.leads.map((x, i) => (
            <li key={i}>
              <button className={`${x.state}${i === shown ? " open" : ""}`} aria-current={i === shown} onClick={() => pick(i)}>
                <span className="number">{x.lead.number}</span>
                <span className="what">
                  <strong>{x.lead.project || x.lead.address}</strong>
                  <span>{x.lead.city}, {x.lead.state}</span>
                  <Line item={x} />
                </span>
              </button>
            </li>
          ))}
        </ol>
      </aside>
      <main className="sheet" ref={sheet}><Sheet run={run} index={shown} /></main>
    </div>
  );
}

function Line({ item }) {
  if (item.state === "done") return <span className="found">{item.headline}</span>;
  if (item.state === "failed") return <span className="failed-text">Failed</span>;
  if (item.state === "running") {
    return (
      <span className="now">
        Step {item.step} of 11
        <span className="track"><span style={{ width: `${(item.step / 11) * 100}%` }} /></span>
      </span>
    );
  }
  return <span className="waiting-text">Waiting</span>;
}

function Sheet({ run, index }) {
  const item = run.leads[index];
  const { lead } = item;
  if (item.state === "done") return <Result key={`${run.id}-${index}-${item.finished}`} runId={run.id} index={index} />;
  return (
    <>
      <h2 className="project">{lead.project || lead.address}</h2>
      <p className="where">{[lead.address, lead.city, `${lead.state} ${lead.zip}`].filter(Boolean).join(", ")}</p>
      <p className="planned">{lead.description}</p>
      {item.state === "failed" && (
        <p className="notice bad" role="alert">This lead failed: {item.error}. Use Continue to try it again. Pages already read are reused.</p>
      )}
      {item.state === "running" && (
        <>
          <p className="elapsed">Working for {duration(run.now - item.started)}</p>
          <ol className="steps" aria-live="polite">
            {STEPS.map((name, i) => (
              <li key={name} className={i + 1 < item.step ? "past" : i + 1 === item.step ? "current" : ""}>
                {name}
                {i + 1 === item.step && <span>{item.message}</span>}
              </li>
            ))}
          </ol>
        </>
      )}
      {item.state === "waiting" && <p className="hint">This lead has not been processed yet.</p>}
    </>
  );
}
