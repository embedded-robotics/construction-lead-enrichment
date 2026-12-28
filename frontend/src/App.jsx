import { useCallback, useEffect, useState } from "react";
import { api, saved } from "./api.js";
import Start from "./Start.jsx";
import Run from "./Run.jsx";

const fromAddress = () => decodeURIComponent(window.location.hash.slice(1));

export default function App() {
  return saved ? <Saved /> : <Live />;
}

const nothing = () => {};

function Saved() {
  return (
    <>
      <header className="bar"><span className="brand">Lead enrichment</span></header>
      <Run id="saved" status={{ missing_keys: [], active_run: null }} onChange={nothing} />
    </>
  );
}

function Live() {
  const [runId, setRunId] = useState(fromAddress);
  const [runs, setRuns] = useState([]);
  const [status, setStatus] = useState({ missing_keys: [], active_run: null });
  const [problem, setProblem] = useState("");

  const refresh = useCallback(async () => {
    try {
      const [list, now] = await Promise.all([api.runs(), api.status()]);
      setRuns(list);
      setStatus(now);
      setProblem("");
    } catch (e) {
      setProblem(e.message);
    }
  }, []);

  useEffect(() => {
    refresh();
    const onHash = () => setRunId(fromAddress());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [refresh]);

  const open = (id) => {
    window.location.hash = id;
    refresh();
  };

  return (
    <>
      <header className="bar">
        <button className="brand" onClick={() => open("")}>Lead enrichment</button>
        {runId && <button className="quiet" onClick={() => open("")}>All files</button>}
      </header>
      {problem && <p className="notice bad" role="alert">{problem}</p>}
      {status.missing_keys.length > 0 && (
        <p className="notice" role="alert">
          Add {status.missing_keys.join(" and ")} to the .env file in the project folder, then restart the app. You can still look at finished results.
        </p>
      )}
      {runId ? <Run key={runId} id={runId} status={status} onChange={refresh} /> : <Start runs={runs} onOpen={open} />}
    </>
  );
}
