import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App.jsx";
import { apiCall, errorFor, normalizeResult, parseLabels } from "./api.js";

const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const STATUS = { ready: true, engines: { "laya-engine": { ok: true, status: "ready" }, "llama-engine": { ok: true, status: "ok" } },
  jobs: { queued: 0, capacity: 100 } };
const RESULT = {
  input: "x", route: "monument", status: "ok", errors: [],
  decision: { label: "monument", confidence: 0.8123, scores: { monument: 0.8123, art: 0.1877 }, model: "onnx:test" },
  generation: { text: "The Rijksmuseum is a national museum." },
  timings_ms: { decision: 120.5, generation: 2300.1, total: 2420.6 },
};

describe("api helpers", () => {
  it("parses and dedupes labels", () => {
    expect(parseLabels(" monument, sight,,art , Monument ")).toEqual(["monument", "sight", "art"]);
    expect(parseLabels("")).toEqual([]);
  });

  it("normalizes the real consumer response", () => {
    const n = normalizeResult(RESULT);
    expect(n).toMatchObject({ route: "monument", confidence: 0.8123, response: "The Rijksmuseum is a national museum." });
    expect(n.classification.scores.art).toBe(0.1877);
  });

  it("accepts the flat spec aliases and survives partial results", () => {
    expect(normalizeResult({ route: "art", confidence: 0.5, classification: { scores: {} }, response: "hi" }).response).toBe("hi");
    const partial = normalizeResult({ route: "unclassified", decision: null, generation: null, errors: ["laya down"], status: "partial" });
    expect(partial.confidence).toBeNull();
    expect(partial.response).toBe("");
    expect(partial.errors).toEqual(["laya down"]);
  });

  it("maps HTTP errors to messages", () => {
    expect(errorFor(401)).toMatch(/X-API-Key/);
    expect(errorFor(429)).toMatch(/Rate limit/);
    expect(errorFor(503, "API key not configured")).toMatch(/API key not configured/);
  });

  it("sends the key header and rejects non-JSON (WAF) pages", async () => {
    const f = vi.fn().mockResolvedValue(json(200, { ok: 1 }));
    await apiCall("/api/x", { method: "POST", body: { a: 1 }, key: "k1", fetchImpl: f });
    expect(f.mock.calls[0][1].headers["X-API-Key"]).toBe("k1");
    const html = vi.fn().mockResolvedValue(new Response("<html>challenge</html>", { status: 200, headers: { "content-type": "text/html" } }));
    await expect(apiCall("/api/x", { fetchImpl: html })).rejects.toThrow(/non-JSON/);
  });
});

describe("dashboard", () => {
  let fetchMock;
  beforeEach(() => {
    localStorage.clear();
    fetchMock = vi.fn(async (url, opts = {}) => {
      if (url === "/api/status") return opts.headers["X-API-Key"] === "good" ? json(200, STATUS) : json(401, { detail: "Missing or invalid X-API-Key" });
      if (url === "/api/process") {
        if (opts.headers["X-API-Key"] !== "good") return json(401, { detail: "Missing or invalid X-API-Key" });
        return json(200, RESULT);
      }
      return json(404, {});
    });
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("renders the spec layout with default labels", () => {
    render(<App />);
    expect(screen.getByText(/PROJECT 3 SYSTEM DESK/)).toBeInTheDocument();
    expect(screen.getByLabelText(/CANDIDATE LABELS/)).toHaveValue("monument, sight, art, complaint");
    expect(screen.getByRole("button", { name: /EXECUTE DUAL-ENGINE ROUTING/ })).toBeDisabled(); // empty input
  });

  it("shows the security alert on 401", async () => {
    render(<App />);
    fireEvent.change(screen.getByLabelText(/TEXT INPUT PROMPT/), { target: { value: "Where is the Rijksmuseum?" } });
    fireEvent.click(screen.getByRole("button", { name: /EXECUTE/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/invalid or missing X-API-Key/);
  });

  it("runs the pipeline and renders both engine panels", async () => {
    render(<App />);
    fireEvent.change(screen.getByLabelText(/CACHED IDENTITY KEY/), { target: { value: "good" } });
    fireEvent.change(screen.getByLabelText(/TEXT INPUT PROMPT/), { target: { value: "Where is the Rijksmuseum?" } });
    fireEvent.click(screen.getByRole("button", { name: /EXECUTE/ }));
    const out = await screen.findByTestId("output");
    expect(out).toHaveTextContent("monument");
    expect(out).toHaveTextContent("81.23%");
    expect(out).toHaveTextContent("The Rijksmuseum is a national museum.");
    expect(out).toHaveTextContent("total 2420.6 ms");
    const body = JSON.parse(fetchMock.mock.calls.find(([u]) => u === "/api/process")[1].body);
    expect(body).toEqual({ text: "Where is the Rijksmuseum?", labels: ["monument", "sight", "art", "complaint"], generate: true });
    expect(localStorage.getItem("X-API-Key")).toBe("good");
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("laya-engine: ready"));
  });

  it("does not persist the key when 'remember' is off", () => {
    render(<App />);
    fireEvent.click(screen.getByLabelText(/remember on this device/));
    fireEvent.change(screen.getByLabelText(/CACHED IDENTITY KEY/), { target: { value: "good" } });
    expect(localStorage.getItem("X-API-Key")).toBeNull();
  });

  it("blocks more than 10 labels", () => {
    render(<App />);
    fireEvent.change(screen.getByLabelText(/TEXT INPUT PROMPT/), { target: { value: "x" } });
    fireEvent.change(screen.getByLabelText(/CANDIDATE LABELS/), { target: { value: "a,b,c,d,e,f,g,h,i,j,k" } });
    expect(screen.getByRole("button", { name: /EXECUTE/ })).toBeDisabled();
    expect(screen.getByText(/max 10/)).toBeInTheDocument();
  });
});
