/* SHMARQL query page: CodeMirror editor, profile autocomplete, result rendering. */
(function () {
  "use strict";

  const i18n =
    window.SHMARQL_I18N || {
      running: "Running…",
      rows: "{count} rows",
      as_subject: "Show as subject",
      as_predicate: "Show as predicate",
      as_object: "Show as object",
      download: "Download as:",
    };
  // RDF results (CONSTRUCT queries) offer the same downloads as the /spo graph browser.
  const RDF_DOWNLOADS = [
    { key: "turtle", name: "Turtle" },
    { key: "json-ld", name: "JSON-LD" },
    { key: "xml", name: "RDF/XML" },
  ];
  const RESULTS_DOWNLOADS = [
    { key: "csv", name: "CSV" },
    { key: "tsv", name: "TSV" },
    { key: "json", name: "JSON" },
  ];
  const profiles = JSON.parse(document.getElementById("profiles-data").textContent || "[]");
  const namespacesScript = document.getElementById("shmarql-namespaces");
  const namespaces = namespacesScript ? JSON.parse(namespacesScript.textContent || "{}") : {};
  const form = document.getElementById("query-form");
  const input = document.getElementById("profile-input");
  const keyField = document.getElementById("profile-key");
  const optionsList = document.getElementById("profile-options");
  const endpointLabel = document.getElementById("profile-endpoint");
  const statusEl = document.getElementById("query-status");
  const resultsEl = document.getElementById("query-results");
  const runButton = document.getElementById("run-query");
  let downloadsEl = null;

  // ---------------------------------------------------------------- editor
  const editor = SHmarqlSparqlEditor.create(document.getElementById("query-editor"), {
    hint: SHmarqlSparqlEditor.prefixHint,
    onChange: scheduleAutocomplete,
    onRun: () => runQuery(),
  });

  // ------------------------------------------- autocomplete: popup trigger on typing
  let prefixHintTimer = null;
  function scheduleAutocomplete() {
    if (prefixHintTimer) clearTimeout(prefixHintTimer);
    prefixHintTimer = setTimeout(() => {
      prefixHintTimer = null;
      CodeMirror.commands.autocomplete(editor);
    }, 150);
  }
  let selected = profiles.find((p) => p.key === keyField.value) || null;
  window.SHmarqlProfiles.createPicker({
    input,
    keyField,
    optionsList,
    endpointLabel,
    profiles,
    onChange: (profile) => {
      selected = profile;
      updateUrl();
    },
  });

  // ---------------------------------------------------------------- running queries
  function endpoint() {
    return selected ? selected.sparql : "/sparql";
  }

  function updateUrl() {
    const params = new URLSearchParams();
    if (selected) params.set("profile", selected.key);
    params.set("query", editor.getValue());
    history.replaceState(null, "", "/query?" + params.toString());
  }

  function shortValue(value) {
    return value.length > 200 ? value.slice(0, 200) + "…" : value;
  }

  function shortenUri(uri, namespaces) {
    if (!uri || uri.startsWith("_:")) return { prefix: "", local: uri, uri };
    let best = null;
    for (const prefix of Object.keys(namespaces || {})) {
      const namespace = namespaces[prefix];
      if (uri.startsWith(namespace) && (best === null || namespace.length >= best[1].length)) {
        best = [prefix, namespace];
      }
    }
    if (best) return { prefix: best[0] + ":", local: uri.slice(best[1].length), uri };
    return { prefix: "", local: uri, uri };
  }

  function spoCell(value) {
    const span = document.createElement("span");
    span.className = "spo-cell";
    for (const pos of ["s", "p", "o"]) {
      const a = document.createElement("a");
      a.className = "spo-link spo-" + pos;
      const params = new URLSearchParams();
      params.set(pos, value);
      if (selected) params.set("profile", selected.key);
      a.href = "/spo?" + params.toString();
      a.textContent = pos.toUpperCase();
      a.title = i18n["as_" + pos];
      span.appendChild(a);
    }
    return span;
  }

  function renderCell(binding) {
    const td = document.createElement("td");
    if (!binding) return td;
    if (binding.type === "uri") {
      const a = document.createElement("a");
      const params = new URLSearchParams({ uri: binding.value });
      if (selected) params.set("profile", selected.key);
      a.href = "/entity?" + params.toString();
      const short = shortenUri(binding.value, namespaces);
      if (short.prefix) {
        const prefix = document.createElement("span");
        prefix.className = "prefix";
        prefix.textContent = short.prefix;
        a.appendChild(prefix);
      }
      a.appendChild(document.createTextNode(short.local));
      a.title = binding.value;
      td.appendChild(a);
      td.appendChild(spoCell(binding.value));
    } else if (binding.type === "bnode") {
      td.textContent = "_:" + binding.value;
      td.className = "bnode";
    } else {
      td.textContent = shortValue(binding.value);
      if (binding.value.length > 200) td.title = binding.value;
      if (binding["xml:lang"]) {
        const tag = document.createElement("span");
        tag.className = "language-tag";
        tag.textContent = "@" + binding["xml:lang"];
        td.appendChild(tag);
      } else if (binding.datatype) {
        td.dataset.datatype = binding.datatype;
      }
    }
    return td;
  }

  function renderSelect(json) {
    const vars = (json.head && json.head.vars) || [];
    const bindings = (json.results && json.results.bindings) || [];
    const table = document.createElement("table");
    table.className = "sparql-results";
    const thead = table.createTHead().insertRow();
    const rowTh = document.createElement("th");
    rowTh.className = "rownum";
    rowTh.textContent = "";
    thead.appendChild(rowTh);
    vars.forEach((v) => {
      const th = document.createElement("th");
      th.textContent = v;
      thead.appendChild(th);
    });
    const tbody = table.createTBody();
    bindings.forEach((row, index) => {
      const tr = tbody.insertRow();
      const rowTd = tr.insertCell();
      rowTd.className = "rownum";
      rowTd.textContent = String(index + 1);
      vars.forEach((v) => tr.appendChild(renderCell(row[v])));
    });
    statusEl.textContent = i18n.rows.replace("{count}", bindings.length);
    resultsEl.replaceChildren(table);
  }

  function renderText(text) {
    const pre = document.createElement("pre");
    pre.className = "sparql-text-result";
    pre.textContent = text;
    resultsEl.replaceChildren(pre);
  }

  function renderError(message) {
    const p = document.createElement("pre");
    p.className = "sparql-error";
    p.textContent = message;
    resultsEl.replaceChildren(p);
  }

  function downloadHref(format) {
    const params = new URLSearchParams({ query: editor.getValue(), format });
    if (selected) params.set("profile", selected.key);
    return "/query?" + params.toString();
  }

  function renderDownloads(formats) {
    if (downloadsEl) {
      downloadsEl.remove();
      downloadsEl = null;
    }
    const block = document.createElement("div");
    block.className = "ldview";
    const formatsEl = document.createElement("div");
    formatsEl.className = "formats";
    const row = document.createElement("div");
    row.className = "formats-row";
    const label = document.createElement("div");
    label.className = "formats-label";
    label.textContent = i18n.download;
    const buttons = document.createElement("div");
    buttons.className = "formats-buttons";
    formats.forEach((format) => {
      const link = document.createElement("a");
      link.href = downloadHref(format.key);
      link.textContent = format.name;
      buttons.appendChild(link);
    });
    row.appendChild(label);
    row.appendChild(buttons);
    formatsEl.appendChild(row);
    block.appendChild(formatsEl);
    downloadsEl = block;
    resultsEl.appendChild(block);
  }

  function isRdfResult(contentType) {
    return /(?:^|[;/])\s*(?:[a-z+\-.]+\/)?(?:turtle|rdf\+xml|ld\+json|n-triples|trig|n-quads)(?:[;\s]|$)/i.test(
      contentType
    );
  }

  // A query with a chart view directive (``# shmarql-view: barchart`` or
  // ``# shmarql-view: piechart``) or a ``# shmarql-label:`` comment is executed
  // by the /shmarql/fragments/sparql endpoint, which returns the plotly figure
  // HTML (for chart views) or the results table with the label above it.
  function hasChartDirective(query) {
    return (
      /#\s*shmarql-view:\s*(barchart|piechart)/.test(query) ||
      /#\s*shmarql-label\s*:/.test(query)
    );
  }

  function renderHtml(html) {
    resultsEl.innerHTML = html;
    // Execute scripts in the inserted HTML (e.g. the Plotly.newPlot call).
    const scripts = resultsEl.querySelectorAll("script");
    scripts.forEach((script) => {
      const newScript = document.createElement("script");
      if (script.src) {
        newScript.src = script.src;
        newScript.async = false;
      } else {
        newScript.textContent = script.textContent;
      }
      document.body.appendChild(newScript);
      document.body.removeChild(newScript);
    });
  }

  async function runQuery() {
    const query = editor.getValue();
    updateUrl();
    runButton.disabled = true;
    statusEl.textContent = i18n.running;
    const started = performance.now();
    const chartDirective = hasChartDirective(query);
    try {
      let response;
      if (chartDirective) {
        const params = new URLSearchParams({ query });
        if (selected) params.set("profile", selected.key);
        response = await fetch("/shmarql/fragments/sparql", {
          method: "POST",
          headers: { "Content-Type": "application/x-www-form-urlencoded" },
          body: params.toString(),
        });
      } else {
        response = await fetch(endpoint(), {
          method: "POST",
          headers: {
            "Content-Type": "application/x-www-form-urlencoded",
            Accept: "application/sparql-results+json, text/turtle;q=0.9, */*;q=0.1",
          },
          body: new URLSearchParams({ query }).toString(),
        });
      }
      const contentType = response.headers.get("content-type") || "";
      const text = await response.text();
      const seconds = ((performance.now() - started) / 1000).toFixed(2);
      if (!response.ok) {
        statusEl.textContent = "HTTP " + response.status + " · " + seconds + "s";
        renderError(text || response.statusText);
        return;
      }
      if (chartDirective) {
        statusEl.textContent = seconds + "s";
        renderHtml(text);
        return;
      }
      if (contentType.includes("json")) {
        const json = JSON.parse(text);
        if (typeof json.boolean === "boolean") {
          statusEl.textContent = seconds + "s";
          renderText(String(json.boolean));
        } else if (json.head) {
          renderSelect(json);
          statusEl.textContent += " · " + seconds + "s";
          renderDownloads(RESULTS_DOWNLOADS);
        } else {
          statusEl.textContent = seconds + "s";
          renderText(JSON.stringify(json, null, 2));
        }
      } else {
        statusEl.textContent = seconds + "s";
        renderText(text);
        if (isRdfResult(contentType)) {
          renderDownloads(RDF_DOWNLOADS);
        }
      }
    } catch (err) {
      statusEl.textContent = "";
      renderError(String(err));
    } finally {
      runButton.disabled = false;
    }
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    runQuery();
  });
})();
