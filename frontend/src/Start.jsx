import { useRef, useState } from "react";
import { api } from "./api.js";

const STATE = { ready: "Not started", running: "Working", stopped: "Stopped", done: "Finished" };

export default function Start({ runs, onOpen }) {
  const input = useRef(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function upload(file) {
    if (!file || busy) return;
    setBusy(true);
    setError("");
    try {
      onOpen((await api.upload(file)).id);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }

  return (
    <main className="start">
      <h1>Find who is really building each project</h1>
      <p className="lead-in">
        Add your Excel file of leads. For each one, you get the developer, the person in charge, how to reach them, and the proof.
      </p>
      <div
        className={over ? "drop over" : "drop"}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); upload(e.dataTransfer.files[0]); }}
      >
        <button className="main" onClick={() => input.current.click()} disabled={busy}>
          {busy ? "Reading the file" : "Choose Excel file"}
        </button>
        <span>or drop it here</span>
        <input ref={input} type="file" accept=".xlsx,.xlsm" hidden aria-label="Excel file"
          onChange={(e) => { upload(e.target.files[0]); e.target.value = ""; }} />
      </div>
      {error && <p className="notice bad" role="alert">{error}</p>}
      <p className="hint">
        The first sheet needs these headings: Lead, Project, Street address, City, State, ZIP, What is planned.
      </p>

      {runs.length > 0 && (
        <section>
          <h2>Your files</h2>
          <ul className="files">
            {runs.map((r) => (
              <li key={r.id}>
                <button onClick={() => onOpen(r.id)}>
                  <strong>{r.file}</strong>
                  <span>{r.done} of {r.total} leads finished</span>
                  <span className={`state ${r.state}`}>{STATE[r.state]}</span>
                  <time>{new Date(r.created * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}</time>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}
