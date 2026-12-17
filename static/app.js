"use strict";

const find = (selector) => document.querySelector(selector);
const assistant = find("#assistant");
const runner = find("#runner");
const message = find("#message");
const original = find("#original");
const sql = find("#sql");
const conversation = find("#conversation");
const assistantStatus = find("#assistant-status");
const queryStatus = find("#query-status");
const results = find("#results");
const reset = find("#reset");

function add(parent, tag, value, className) {
  const element = document.createElement(tag);
  if (value !== undefined) element.textContent = value;
  if (className) element.className = className;
  parent.append(element);
  return element;
}

function status(element, text, error = false) {
  element.textContent = text;
  element.classList.toggle("error", error);
}

async function post(endpoint, data) {
  const response = await fetch(endpoint, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(data),
  });
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new Error(`The server returned HTTP ${response.status}. Try again.`);
  }
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "The request failed.");
  return payload;
}

function showPlan(parent, title, data) {
  const details = add(parent, "details");
  add(details, "summary", title);
  add(details, "pre", data.plan.join("\n") || "SQLite returned an empty plan.");
}

assistant.addEventListener("change", () => {
  const optimizing = new FormData(assistant).get("mode") === "optimize";
  find("#original-field").hidden = !optimizing;
  original.required = optimizing;
  message.required = !optimizing;
  find("#message-label").textContent = optimizing ? "Optimization goal (optional)" : "Ask a question or refine the last query";
  message.placeholder = optimizing ? "For example, reduce full table scans." : "What would you like to find?";
});

document.querySelectorAll(".example").forEach((button) => {
  button.addEventListener("click", () => {
    find('[value="generate"]').checked = true;
    assistant.dispatchEvent(new Event("change"));
    message.value = button.dataset.prompt;
    message.focus();
  });
});

message.required = true;
assistant.addEventListener("submit", async (event) => {
  event.preventDefault();
  const mode = new FormData(assistant).get("mode");
  const prompt = message.value;
  const inputSql = mode === "optimize" ? original.value : "";
  const send = assistant.querySelector('[type="submit"]');
  send.disabled = reset.disabled = true;
  status(assistantStatus, "Waiting for Ollama…");
  try {
    const reply = await post("/api/chat", {mode, message: prompt, sql: inputSql});
    const turn = add(conversation, "article");
    add(turn, "h2", mode === "optimize" ? "Optimize SQL" : "Your question");
    if (prompt.trim()) add(turn, "p", prompt);
    if (inputSql) add(turn, "pre", inputSql);
    add(turn, "p", reply.explanation);
    if (reply.sql) {
      add(turn, "pre", reply.sql);
      const use = add(turn, "button", "Use in editor", "secondary");
      use.type = "button";
      use.addEventListener("click", () => {
        sql.value = reply.sql;
        sql.focus();
      });
      sql.value = reply.sql;
    }
    if (reply.original) showPlan(turn, "Original query plan", reply.original);
    if (reply.candidate) showPlan(turn, "Suggested query plan", reply.candidate);
    if (message.value === prompt) message.value = "";
    status(assistantStatus, `Ollama responded in ${reply.llm_ms} ms.`);
  } catch (error) {
    status(assistantStatus, error.message, true);
  } finally {
    send.disabled = reset.disabled = false;
  }
});

reset.addEventListener("click", async () => {
  const send = assistant.querySelector('[type="submit"]');
  send.disabled = reset.disabled = true;
  try {
    await post("/api/reset", {});
    conversation.replaceChildren();
    assistant.reset();
    assistant.dispatchEvent(new Event("change"));
    status(assistantStatus, "New conversation started.");
    message.focus();
  } catch (error) {
    status(assistantStatus, error.message, true);
  } finally {
    send.disabled = reset.disabled = false;
  }
});

runner.addEventListener("submit", async (event) => {
  event.preventDefault();
  const run = runner.querySelector("button");
  run.disabled = true;
  results.replaceChildren();
  status(queryStatus, "Running query…");
  try {
    const result = await post("/api/query", {sql: sql.value});
    status(queryStatus, `${result.rows.length} rows shown · ${result.query_ms} ms${result.truncated ? " · More rows available" : ""}`);
    const table = add(add(results, "div", undefined, "table-wrap"), "table");
    const header = add(add(table, "thead"), "tr");
    result.columns.forEach((name) => { add(header, "th", name).scope = "col"; });
    const body = add(table, "tbody");
    result.rows.forEach((row) => {
      const tr = add(body, "tr");
      row.forEach((cell) => add(tr, "td", cell === null ? "NULL" : String(cell)));
    });
    showPlan(results, "Query plan", result);
  } catch (error) {
    status(queryStatus, error.message, true);
  } finally {
    run.disabled = false;
  }
});
