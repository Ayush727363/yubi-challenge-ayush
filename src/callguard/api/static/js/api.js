// Thin wrappers around the CallGuard API. Every function throws an Error whose message says what
// happened and how to fix it.

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("The CallGuard server cannot be reached. Start it with `make demo` and reload.");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body && body.detail;
    const text = Array.isArray(detail) ? detail.map((d) => d.msg || d).join("; ") : detail;
    throw new Error(text || `The server answered ${response.status}.`);
  }
  return body;
}

const json = (body) => ({
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify(body),
});

export const health = () => request("/v1/healthz");
export const metrics = () => request("/v1/metrics");
export const audit = (call) => request("/v1/audit", json(call));
export const guard = (context, proposedText) =>
  request("/v1/guard", json({ context, proposed_text: proposedText }));
export const policies = () => request("/v1/policies");
export const validatePolicy = (files) => request("/v1/policies/validate", json({ files }));
export const previewPolicy = (files) => request("/v1/policies/shadow-diff", json({ files }));
export const applyPolicy = (files) => request("/v1/policies/apply", json({ files }));

// Opens the live stream; calls onEvent for each decision and onEnd when the run ends.
export function stream(calls, speed, language, onEvent, onEnd) {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${scheme}://${location.host}/v1/stream?n=${calls}&speed=${speed}&lang=${language}`);
  socket.onmessage = (message) => {
    // The server sends batches: everything decided since its last message.
    for (const event of JSON.parse(message.data)) {
      if (event.done) onEnd(event.summary);
      else onEvent(event);
    }
  };
  socket.onerror = () => onEnd(null, "The live stream was interrupted. Check that the server runs.");
  return socket;
}
