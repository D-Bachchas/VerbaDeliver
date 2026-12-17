import json
import logging
import os
import sqlite3
from collections import OrderedDict
from threading import Lock
from time import perf_counter
from uuid import uuid4

import httpx
from flask import Flask, jsonify, render_template, request, session
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_ollama import ChatOllama
from ollama import ResponseError
from pydantic import BaseModel, ValidationError

from database import SAMPLE, describe, evaluate, initialize_sample


class Suggestion(BaseModel):
    sql: str
    explanation: str


PROMPT = ChatPromptTemplate.from_messages([
    ("system", """You are a SQLite query assistant. Use only the tables and columns in the schema.
Return JSON with sql and explanation fields. Return a single read-only SELECT or WITH query,
without Markdown or EXPLAIN. If the request is ambiguous, unrelated, or needs missing columns,
return an empty sql string and explain what is needed.
For optimization, preserve result semantics, including duplicates, NULL handling, and ordering.
Use the original plan and indexes to guide changes. In SQLite, a covering index SCAN
can still visit every index entry. Prefer direct equality or range comparisons on indexed columns
when the storage format and query semantics make them equivalent. SQLite may still scan for LIKE
patterns, depending on collation. Explain expected effects without claiming measured speedups.
Put optional index suggestions in explanation only.
Use conversation history to resolve follow-up requests.
<schema>
{schema}
</schema>"""),
    MessagesPlaceholder("history"),
    ("human", "{task}"),
])


def create_app():
    app = Flask(__name__)
    app.config.update(SECRET_KEY=os.getenv("SECRET_KEY") or os.urandom(32),
                      MAX_CONTENT_LENGTH=64 * 1024, SESSION_COOKIE_SAMESITE="Lax")
    app.logger.setLevel(logging.INFO)
    path = os.getenv("SQLITE_PATH") or SAMPLE
    if path == SAMPLE:
        initialize_sample()
    schema = describe(path)
    model = os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b")
    chain = PROMPT | ChatOllama(
        model=model, base_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
        temperature=0, num_ctx=8192, num_predict=2048,
        format=Suggestion.model_json_schema(), client_kwargs={"timeout": 120},
    )
    histories = OrderedDict()
    memory_lock = Lock()

    def log(event, **fields):
        app.logger.info(json.dumps({"event": event, **fields}))

    @app.get("/")
    def index():
        return render_template("index.html", model=model, schema=schema, demo=path == SAMPLE)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/api/reset")
    def reset():
        with memory_lock:
            histories.pop(session.pop("conversation", None), None)
        return {"status": "ok"}

    @app.post("/api/chat")
    def chat():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return {"error": "Send a JSON object."}, 400
        mode = body.get("mode")
        message = body.get("message", "")
        original = body.get("sql", "")
        if (mode not in ("generate", "optimize") or not isinstance(message, str)
                or not isinstance(original, str) or len(message) > 4000 or len(original) > 12000):
            return {"error": "Invalid mode or input length."}, 400
        original = original.strip()
        message = message.strip()
        if (mode == "generate" and not message) or (mode == "optimize" and not original):
            return {"error": "Enter a question or paste SQL to optimize."}, 400

        baseline = None
        if mode == "optimize":
            try:
                baseline = evaluate(path, original)
            except sqlite3.Error as exc:
                log("sql_rejected", source="original")
                return {"error": f"Original SQL: {exc}"}, 400

        conversation = session.setdefault("conversation", uuid4().hex)
        with memory_lock:
            history = histories.setdefault(conversation, [])
            histories.move_to_end(conversation)
            if len(histories) > 128:
                histories.popitem(last=False)
            previous_messages = history[-8:]
        task = message
        if baseline is not None:
            task = (f"Optimize this SQLite query. Goal: {message or 'Improve performance'}"
                    f"\nOriginal SQL:\n{original}\nOriginal plan:\n" + "\n".join(baseline["plan"]))
        started = perf_counter()
        try:
            answer = chain.invoke({"schema": schema, "history": previous_messages, "task": task})
            suggestion = Suggestion.model_validate_json(answer.content)
        except (httpx.HTTPError, ResponseError) as exc:
            log("ollama_error", model=model, error_type=type(exc).__name__)
            return {"error": f"Could not complete the Ollama request. Check that Ollama is running and {model} is installed."}, 503
        except (ValidationError, TypeError):
            log("invalid_model_response", model=model)
            return {"error": "Ollama returned an invalid response. Try rephrasing your request."}, 502

        llm_ms = round((perf_counter() - started) * 1000, 2)
        sql = suggestion.sql.strip()
        try:
            candidate = evaluate(path, sql) if sql else None
        except sqlite3.Error as exc:
            log("sql_rejected", source="model", llm_ms=llm_ms)
            return {"error": f"The suggested SQL could not be validated: {exc}. Try refining your request."}, 422

        with memory_lock:
            history.extend([HumanMessage(content=task), AIMessage(content=answer.content)])
            del history[:-8]
        log("assistant_response", mode=mode, model=model, llm_ms=llm_ms,
            original_plan_ms=baseline["plan_ms"] if baseline else None,
            plan_ms=candidate["plan_ms"] if candidate else None)
        return jsonify(sql=sql, explanation=suggestion.explanation, original=baseline,
                       candidate=candidate, llm_ms=llm_ms)

    @app.post("/api/query")
    def query():
        body = request.get_json(silent=True)
        sql = body.get("sql") if isinstance(body, dict) else None
        if not isinstance(sql, str) or not sql.strip() or len(sql) > 12000:
            return {"error": "Enter SQL up to 12,000 characters."}, 400
        try:
            result = evaluate(path, sql.strip(), execute=True)
        except sqlite3.Error as exc:
            log("sql_rejected", source="run")
            return {"error": str(exc)}, 400
        log("query_execution", rows=len(result["rows"]), truncated=result["truncated"],
            query_ms=result["query_ms"], plan_ms=result["plan_ms"])
        return jsonify(result)

    return app
