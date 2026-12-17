# VerbaDeliver

VerbaDeliver is a local SQL assistant built with Flask, Python, LangChain, SQLite,
and Ollama. Ask a question in English, refine a previous query in conversation,
or paste existing SQL to get a suggested rewrite and compare SQLite query plans.

## Run with Docker Compose

```sh
docker compose up --build
```

Open <http://localhost:8000>. The first startup pulls the default Qwen2.5-Coder 7B
model into a persistent Docker volume. Ollama serves it locally without an API
key or per-request API fees. To use a smaller model, run
`OLLAMA_MODEL=qwen2.5-coder:3b docker compose up --build`.

## Run locally

With Python 3.12 and [Ollama](https://ollama.com/download) installed, start Ollama
with its desktop app or `ollama serve`. Then run:

```sh
ollama pull qwen2.5-coder:7b
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
flask --app app run --port 8000
```

## Try it

1. Click **Revenue by region** and send the question to Ollama.
2. Ask “Only show regions with at least 100 paid orders.” The assistant receives
   the last four successful exchanges from the current browser conversation.
3. Review the SQL in the query editor and click **Run query** to see the first
   100 rows, preview timing, and SQLite query plan.
4. Select **Optimize SQL**, paste an existing SQLite query, and send it. Review
   the proposed SQL and the two query plans, then run both queries separately
   to check that they return equivalent results for your data. Query plans show
   SQLite's chosen access paths. Preview timing only covers the bounded result
   fetch and can vary between runs.

The sample database contains 100 customers and 3,000 orders dated in 2025.
Set `SQLITE_PATH` to use an existing SQLite file. The app reads its schema at
startup and opens the database read-only. For Docker, mount the file read-only
and set `SQLITE_PATH` inside the container.

## Settings and logs

| Variable | Default | Purpose |
| --- | --- | --- |
| `OLLAMA_MODEL` | `qwen2.5-coder:7b` | Model available through the Ollama API |
| `OLLAMA_BASE_URL` | Local port 11434, or the Ollama service in Compose | Ollama API endpoint |
| `SQLITE_PATH` | Bundled sample database, generated on startup | SQLite database file |
| `APP_PORT` | `8000` | Compose host port |

Watch events with `docker compose logs -f app`, or read the Flask terminal
when running locally. Logs include model latency, plan lookup time, execution
time, row counts, truncation, and failures. They omit prompts, SQL, and query
results.

Conversation memory stores LangChain messages in memory for each browser
session. **New conversation** clears it. It also clears on server
restart. The container uses one Gunicorn worker so its request threads share
conversation state.
