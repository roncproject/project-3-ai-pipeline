// Embedded React Input/Output Dashboard (Project 3 System Desk).
// Implements ai-consumer-app-design v1.1.0 section 3, wired to the real consumer API.
import { useCallback, useEffect, useRef, useState } from "react";
import { apiCall, formatPct, loadKey, normalizeResult, parseLabels, saveKey } from "./api.js";

const DEFAULT_LABELS = "monument, sight, art, complaint";
const STATUS_POLL_MS = 15000;

function useDebounced(value, ms) {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

function StatusBar({ apiKey, refreshToken }) {
  const [state, setState] = useState({ kind: "loading" });

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const s = await apiCall("/api/status", { key: apiKey });
        if (alive) setState({ kind: "ok", data: s });
      } catch (e) {
        if (alive) setState({ kind: e.status === 401 || e.status === 403 ? "locked" : "error", message: e.message });
      }
    };
    load();
    const t = setInterval(load, STATUS_POLL_MS);
    return () => { alive = false; clearInterval(t); };
  }, [apiKey, refreshToken]);

  if (state.kind === "loading") return <div className="status" role="status">ENGINE LINK: checking...</div>;
  if (state.kind === "locked") return <div className="status warn" role="status">ENGINE LINK: locked. Enter a valid X-API-Key.</div>;
  if (state.kind === "error") return <div className="status bad" role="status">ENGINE LINK: {state.message}</div>;
  const { engines, ready, jobs } = state.data;
  return (
    <div className="status" role="status" data-testid="status">
      ENGINE LINK:{" "}
      {Object.entries(engines).map(([name, e]) => (
        <span key={name} className={`chip ${e.ok ? "ok" : "bad"}`}>{name}: {e.status}</span>
      ))}
      <span className="chip">queue {jobs.queued}/{jobs.capacity}</span>
      {!ready && <span className="hint">First boot downloads the models and can take a few minutes.</span>}
    </div>
  );
}

function ScoreBars({ scores }) {
  const entries = Object.entries(scores);
  if (!entries.length) return null;
  return (
    <div className="scores" aria-label="Label probabilities">
      {entries.map(([label, p]) => (
        <div className="score" key={label}>
          <span className="score-label" title={label}>{label}</span>
          <span className="bar"><span style={{ width: `${Math.max(0, Math.min(1, p)) * 100}%` }} /></span>
          <span className="score-val">{formatPct(p)}</span>
        </div>
      ))}
    </div>
  );
}

export default function AIConsumerConsole() {
  const [inputText, setInputText] = useState("");
  const [customLabels, setCustomLabels] = useState(DEFAULT_LABELS);
  const [apiKey, setApiKey] = useState(loadKey);
  const [rememberKey, setRememberKey] = useState(true);
  const [isLoading, setIsLoading] = useState(false);
  const [pipelineOutput, setPipelineOutput] = useState(null);
  const [systemAlert, setSystemAlert] = useState("");
  const [refreshToken, setRefreshToken] = useState(0);
  const inFlight = useRef(null);
  const statusKey = useDebounced(apiKey, 600); // don't hit /api/status on every keystroke

  useEffect(() => { saveKey(apiKey, rememberKey); }, [apiKey, rememberKey]);

  const executePipelineInference = useCallback(async () => {
    if (!inputText.trim() || isLoading) return;
    setIsLoading(true);
    setSystemAlert("");
    setPipelineOutput(null);
    const controller = new AbortController();
    inFlight.current = controller;
    try {
      const data = await apiCall("/api/process", {
        method: "POST",
        key: apiKey,
        body: { text: inputText, labels: parseLabels(customLabels), generate: true },
        fetchImpl: (url, opts) => fetch(url, { ...opts, signal: controller.signal }),
      });
      setPipelineOutput(normalizeResult(data));
    } catch (err) {
      setSystemAlert(err.name === "AbortError" ? "Request cancelled."
        : err.message || "Failed to complete pipeline request routing execution.");
    } finally {
      inFlight.current = null;
      setIsLoading(false);
      setRefreshToken((n) => n + 1);
    }
  }, [inputText, customLabels, apiKey, isLoading]);

  const onKeyDown = (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); executePipelineInference(); }
  };

  const out = pipelineOutput;
  const labelCount = parseLabels(customLabels).length;

  return (
    <div className="desk">
      <header className="desk-header">
        <h1>🛰️ PROJECT 3 SYSTEM DESK: AI PIPELINE CONTROL</h1>
        <p className="muted">Target: SmolLM2-360M + ModernBERT-base via Local Private Host</p>
      </header>

      <div className="keyrow">
        <label htmlFor="apikey">🔐 CACHED IDENTITY KEY: </label>
        <input id="apikey" type="password" placeholder="Enter X-API-Key..." autoComplete="off"
               value={apiKey} onChange={(e) => setApiKey(e.target.value.trim())} />
        <label className="remember">
          <input type="checkbox" checked={rememberKey} onChange={(e) => setRememberKey(e.target.checked)} />
          remember on this device
        </label>
      </div>

      <StatusBar apiKey={statusKey} refreshToken={refreshToken} />

      <div className="grid">
        <div>
          <label htmlFor="prompt" className="field-label">📝 TEXT INPUT PROMPT:</label>
          <textarea id="prompt" rows={5} value={inputText} maxLength={4000}
                    onChange={(e) => setInputText(e.target.value)} onKeyDown={onKeyDown}
                    placeholder="Type context string to process through decision matrix..." />
          <div className="muted small">{inputText.length}/4000 · Ctrl+Enter to run</div>
        </div>
        <div>
          <label htmlFor="labels" className="field-label">🏷️ LAYA RE-ROUTE CANDIDATE LABELS (COMMA SEPARATED):</label>
          <input id="labels" type="text" value={customLabels} onChange={(e) => setCustomLabels(e.target.value)} />
          <div className={`small ${labelCount > 10 ? "bad" : "muted"}`}>
            {labelCount} label{labelCount === 1 ? "" : "s"}{labelCount > 10 ? " (max 10)" : " · empty = server defaults"}
          </div>
          <button className="run" disabled={isLoading || !inputText.trim() || labelCount > 10}
                  onClick={executePipelineInference}>
            {isLoading ? "PROCESSING PIPELINE INFERENCE..." : "🚀 EXECUTE DUAL-ENGINE ROUTING"}
          </button>
          {isLoading && (
            <button className="cancel" onClick={() => inFlight.current && inFlight.current.abort()}>CANCEL</button>
          )}
        </div>
      </div>

      {systemAlert && <div className="alert" role="alert">⚠️ {systemAlert}</div>}

      {out && (
        <div className="grid" data-testid="output">
          <section className="panel">
            <h3>🧠 SYSTEM 1 PROBABILISTIC LOGS (LAYA AI)</h3>
            <p><strong>Identified Route Decision:</strong> <span className="route">{out.route}</span></p>
            <p><strong>Decision Confidence score:</strong> {formatPct(out.confidence)}</p>
            <ScoreBars scores={out.scores} />
            <details>
              <summary>raw classification</summary>
              <pre>{JSON.stringify(out.classification, null, 2)}</pre>
            </details>
          </section>
          <section className="panel">
            <h3>💬 SYSTEM 2 GENERATIVE INFERENCE OUTPUT (SMOLLM2)</h3>
            <div className="reply">{out.response || "No text generation returned."}</div>
            {out.errors.length > 0 && (
              <ul className="errors" aria-label="Pipeline warnings">
                {out.errors.map((e, i) => <li key={i}>⚠️ {e}</li>)}
              </ul>
            )}
            <p className="metrics">
              Status: {out.status} · Latency: decision {out.timings.decision ?? "n/a"} ms ·
              generation {out.timings.generation ?? "n/a"} ms · total {out.timings.total ?? "n/a"} ms
            </p>
          </section>
        </div>
      )}
    </div>
  );
}
