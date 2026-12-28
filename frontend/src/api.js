async function call(path, options) {
  let response;
  try {
    response = await fetch(`/api${path}`, options);
  } catch {
    throw new Error("The app is not answering. Check that python server.py is still running in Terminal.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof body.detail === "string" ? body.detail : `Something went wrong (${response.status}).`);
  }
  return body;
}

// export_html.py puts finished results straight into the page, so nothing needs to be asked from the server.
export const saved = window.__SAVED__;

const live = {
  status: () => call("/status"),
  runs: () => call("/runs"),
  run: (id) => call(`/runs/${id}`),
  lead: (id, index) => call(`/runs/${id}/leads/${index}`),
  start: (id) => call(`/runs/${id}/start`, { method: "POST" }),
  stop: (id) => call(`/runs/${id}/stop`, { method: "POST" }),
  upload(file) {
    const form = new FormData();
    form.append("file", file);
    return call("/runs", { method: "POST", body: form });
  },
  reportUrl: (id, index) => `/api/runs/${id}/leads/${index}/report`,
  reportName: () => undefined,
};

const fromFile = saved && {
  run: async () => saved.run,
  lead: async (id, index) => saved.leads[index],
  reportUrl: (id, index) => `data:text/markdown;charset=utf-8,${encodeURIComponent(saved.reports[index].text)}`,
  reportName: (id, index) => saved.reports[index].name,
};

export const api = fromFile || live;

export function duration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  return s < 60 ? `${s} sec` : `${Math.floor(s / 60)} min ${s % 60} sec`;
}
