# ResearchMate

ResearchMate is a small literature workspace. You type a topic. It searches
four public paper sources, removes duplicates, checks every paper with a plain
Python validation matrix, and writes a structured research report with numbered citations.

## Features

- **Search four sources at the same time:** arXiv, OpenAlex, Hugging Face papers
  and Semantic Scholar (when its key is set). Only official APIs are used.
- **Deduplication:** the same DOI, arXiv ID or title is kept only once.
- **Focus areas:** optional comma-separated focus areas go to the agents and move matching papers to the top of the list.
- **Validation matrix:** 9 plain checks per paper give a status of authorised,
  partial or not authorised. A failed critical check blocks the paper from
  citations.
- **Three agents, one report:** a **Research Agent** collects key findings, a **Research Review Agent** checks them against the paper abstracts and validation matrix, and a **Report Writer Agent** writes the report. A LangChain editor fixes citations. The report has an executive summary, key research findings, benefits, challenges and future opportunities, conclusions, and a numbered reference list with links. Without a Groq key, a plain Python summary is shown instead.
- **Ask tab:** ask a question about the papers in one search. The answer cites
  papers as `[1]` and blocked papers are removed. Needs `GROQ_API_KEY`.
- **Papers tab:** table and card views, text search, source, status and year
  filters, sort, a details panel with every validation check, and a side-by-side
  PDF reader for arXiv papers.
- **Export:** download citations as `.bib` or `.ris`, and the report with a
  reference list as `.md`.
- **Saved history:** searches are saved in a SQLite file (`backend/data/research.db`)
  so they survive a server restart. The file keeps the newest 100 searches.
- **Shortcuts:** press `/` to focus the search box.

## Run locally

Backend (one worker, Python 3.11+):

```bash
cd backend
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Frontend (Node 18+):

```bash
cd frontend
npm install
npm run dev
```

Open http://127.0.0.1:5173. The Vite dev server sends `/api/*` to port 8000.

Run the backend tests:

```bash
cd backend
python -m pytest
```

## Environment variables

Copy `backend/.env.example` to `backend/.env` and fill in only the keys you have.
The app runs without keys: arXiv search, OpenAlex, Hugging Face papers, the
validation matrix and the automatic summary all work with no keys.

| Variable | Needed? | Use |
| --- | --- | --- |
| `GROQ_API_KEY` | For AI features | AI report and the Ask tab |
| `GROQ_MODEL` | No | Default `openai/gpt-oss-120b` |
| `SEMANTIC_SCHOLAR_API_KEY` | No | Turns on the Semantic Scholar source |
| `OPENALEX_API_KEY` | No | Larger OpenAlex daily budget |
| `OPENALEX_MAILTO` | No | Email for the OpenAlex polite pool |
| `HF_PAPERS_MONTH` | No | Hugging Face papers month, `YYYY-MM` |
| `RESEARCHMATE_DB` | No | Path of the SQLite history file |
| `FRONTEND_ORIGINS` | For deploy | Extra browser origins allowed by CORS, comma separated (for example `https://researchmate.vercel.app`). `https://*.vercel.app` is always allowed. |

The frontend uses one optional variable: `VITE_API_URL` (the backend URL, for example `https://my-backend.onrender.com`). When it is empty, the app calls relative `/api/*` paths.

## Deploy

The backend cannot run as one Vercel function: the Python bundle is larger than
the 500 MB limit, serverless functions lose the local SQLite file, and searches
take longer than the 10 s Hobby limit. Use two hosts:

1. **Backend on a host that runs a long-lived server** (for example Render,
   Railway or Fly.io). Use the `backend` folder as the root. Build command:
   `pip install -r requirements.txt`. Start command:
   `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1`.
   Set `GROQ_API_KEY` (and any other keys) in the host settings. Use one
   worker so the arXiv rate limiter is shared. Open `https://<backend>/api/health`
   to check that it runs.
2. **Frontend on Vercel.** Import this repo. Set **Root Directory** to
   `frontend`. Add the variable `VITE_API_URL` = your backend URL (no trailing
   slash and no `/api`). Deploy. The app then calls the backend directly, and
   the backend allows `https://*.vercel.app` origins. To also allow a custom
   domain, add it to `FRONTEND_ORIGINS` on the backend host.

## Notes

- The in-memory fallback is used when the SQLite file cannot be opened.
- The arXiv connector waits 3 s between requests. Run one Uvicorn worker.
- The Groq model can return HTTP 413 on very large prompts; the report then falls
  back to the direct writer, and then to the automatic summary.
- Searches are kept on the backend host. On a host with an ephemeral disk,
  they are lost when the host restarts.
