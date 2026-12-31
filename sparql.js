"use strict";

// Keep parsing and joins off the UI thread. The same file is the worker entry point.
if (typeof document === "undefined") {
  let engine;
  let store;

  self.onmessage = async ({ data: { rdf, query } }) => {
    try {
      if (!engine) {
        importScripts(
          "https://cdn.jsdelivr.net/npm/n3@1.26.0/browser/n3.min.js",
          "https://rdf.js.org/comunica-browser/versions/v5/engines/query-sparql/comunica-browser.js"
        );
        engine = new Comunica.QueryEngine();
      }

      const baseIRI = new URL("fight-graph.ttl", self.location.href).href;
      if (rdf !== undefined) {
        store = new N3.Store(new N3.Parser({ format: "Turtle", baseIRI }).parse(rdf));
        self.postMessage({ triples: store.size });
      }

      const start = performance.now();
      const result = await engine.query(query, {
        sources: [store],
        baseIRI,
        fetch: async () => { throw new Error("Remote datasets are disabled."); },
      });
      if (!["bindings", "boolean"].includes(result.resultType)) {
        throw new Error("Use SELECT or ASK for SPARQL JSON results.");
      }
      const { data } = await engine.resultToString(result, "application/sparql-results+json");
      let json = "";
      for await (const chunk of data) json += chunk;
      self.postMessage({ json, elapsed: Math.round(performance.now() - start) });
    } catch (error) {
      self.postMessage({ error: error.message || String(error) });
    }
  };
} else {
  const byId = id => document.getElementById(id);
  const run = byId("run");
  const reset = byId("reset");
  const copy = byId("copy");
  const summary = byId("summary");
  const results = byId("results");
  const graphStatus = byId("graph-status");
  const examples = [...document.querySelectorAll("#examples button")];
  const originals = new Map();
  const drafts = new Map();
  let current;
  let rdf, query, output;
  let worker;
  let running = false;
  let graphChanged = true;

  function editor(id, mode, label, readOnly = false) {
    return CodeMirror(byId(id), {
      mode, readOnly, screenReaderLabel: label, lineNumbers: true,
      lineWrapping: id === "query-string",
      tabSize: 2, indentUnit: 2,
    });
  }

  function message(text, isError = false) {
    output?.setValue("");
    copy.disabled = true;
    summary.textContent = isError ? "Error" : "";
    const note = document.createElement("p");
    note.textContent = text;
    if (isError) {
      note.className = "error";
      note.role = "alert";
    }
    results.replaceChildren(note);
  }

  function render(json, elapsed) {
    const data = JSON.parse(json);
    output.setValue(JSON.stringify(data, null, 2));
    copy.disabled = false;
    const isAsk = "boolean" in data;
    const variables = isAsk ? ["boolean"] : data.head.vars;
    const rows = isAsk ? [{ boolean: { value: data.boolean } }] : data.results.bindings;
    const table = document.createElement("table");
    const header = table.createTHead().insertRow();
    for (const variable of variables) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = isAsk ? "Answer" : "?" + variable;
      header.append(th);
    }
    const body = table.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      for (const variable of variables) {
        tr.insertCell().textContent = row[variable]?.value ?? "";
      }
    }
    if (!rows.length) {
      const cell = body.insertRow().insertCell();
      cell.colSpan = variables.length;
      cell.textContent = "No matching results.";
    }
    results.replaceChildren(table);
    results.scrollTo(0, 0);
    summary.textContent = rows.length.toLocaleString("en-US") +
      (rows.length === 1 ? " row" : " rows") + " · " + elapsed + " ms";
  }

  function setRunning(value) {
    running = value;
    run.classList.toggle("running", value);
    run.querySelector("span").textContent = value ? "Stop" : "Run query";
    run.title = value ? "Stop query" : "Run query (Ctrl or Cmd + Enter)";
  }

  function stop() {
    if (!running) return;
    worker.terminate();
    worker = null;
    graphChanged = true;
    setRunning(false);
    message("Query stopped.");
  }

  function execute() {
    stop();
    if (!worker) {
      worker = new Worker("sparql.js");
      worker.onerror = event => {
        stop();
        message(event.message || "Could not start the query engine.", true);
      };
      worker.onmessage = ({ data }) => {
        if ("triples" in data) {
          graphChanged = false;
          graphStatus.classList.add("ready");
          graphStatus.textContent = data.triples.toLocaleString("en-US") +
            (data.triples === 1 ? " triple" : " triples");
          return;
        }
        setRunning(false);
        if (data.error) {
          if (graphChanged) graphStatus.textContent = "Graph unavailable";
          message(data.error, true);
        } else {
          render(data.json, data.elapsed);
        }
      };
    }
    setRunning(true);
    message("Running query…");
    worker.postMessage({
      rdf: graphChanged ? rdf.getValue() : undefined,
      query: query.getValue(),
    });
  }

  function selectExample(button) {
    if (current) drafts.set(current, query.getValue());
    current = button;
    for (const example of examples) {
      example.setAttribute("aria-pressed", example === button);
    }
    byId("query-file").textContent = button.dataset.file;
    query.setValue(drafts.get(button) ?? originals.get(button));
    query.clearHistory();
    execute();
  }

  async function load(file) {
    const response = await fetch(file);
    if (!response.ok) {
      throw new Error("Could not load " + file + " (HTTP " + response.status + "). " +
        (file === "fight-graph.ttl" ? "Generate it with python fight_to_rdf.py fight.yaml fight-graph.ttl." : ""));
    }
    return response.text();
  }

  async function start() {
    if (location.protocol === "file:") {
      throw new Error("In fight/, run python -m http.server 8000 --bind 127.0.0.1 and open http://127.0.0.1:8000/.");
    }
    if (!window.CodeMirror) throw new Error("Could not load CodeMirror. Check your connection and reload.");
    rdf = editor("rdf-input", "text/turtle", "RDF input in Turtle");
    query = editor("query-string", "application/sparql-query", "SPARQL query");
    output = editor("output", "application/json", "JSON output", true);
    const [graph] = await Promise.all([
      load("fight-graph.ttl"),
      ...examples.map(async button => originals.set(button, await load("rq/" + button.dataset.file))),
    ]);
    rdf.setValue(graph);
    rdf.clearHistory();
    for (const button of examples) {
      button.onclick = () => selectExample(button);
    }
    for (const input of [query, rdf]) {
      input.on("change", () => {
        stop();
        if (input === rdf) {
          graphChanged = true;
          graphStatus.classList.remove("ready");
          graphStatus.textContent = "RDF edited";
        }
        message("Run the query to see updated results.");
      });
    }
    run.disabled = reset.disabled = false;
    run.onclick = () => running ? stop() : execute();
    reset.onclick = () => {
      rdf.setValue(graph);
      rdf.clearHistory();
      query.setValue(originals.get(current));
      query.clearHistory();
      execute();
    };
    document.addEventListener("keydown", event => {
      if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        event.preventDefault();
        if (!running) execute();
      }
    });
    copy.onclick = async () => {
      const label = copy.querySelector("span");
      try {
        await navigator.clipboard.writeText(output.getValue());
        label.textContent = "Copied";
      } catch {
        output.focus();
        output.execCommand("selectAll");
        label.textContent = "Press Ctrl/Cmd+C";
      }
      setTimeout(() => { label.textContent = "Copy JSON"; }, 2000);
    };
    if (document.fullscreenEnabled) {
      for (const bar of document.querySelectorAll(".bar")) {
        const section = bar.parentElement;
        const button = byId("expand").content.firstElementChild.cloneNode(true);
        const label = "Expand " + bar.querySelector("h2").textContent;
        button.title = button.ariaLabel = label;
        button.onclick = () => document.fullscreenElement ? document.exitFullscreen() : section.requestFullscreen();
        section.onfullscreenchange = () => {
          button.title = button.ariaLabel = document.fullscreenElement ? "Exit full screen" : label;
          section.querySelector(".CodeMirror")?.CodeMirror.refresh();
        };
        bar.append(button);
      }
    }
    selectExample(examples[0]);
  }

  start().catch(error => {
    graphStatus.textContent = "Unavailable";
    message(error.message, true);
  });
}
