# augenblicks-hackathon-backend

Backend pipeline and API for scraping global news and Reddit discussions, running geopolitical and supply-chain risk analysis locally with **Ollama**, and storing structured outputs in **Firebase Firestore**.

## What It Does

- **Scrapes news & discussions** from Kagi Kite (`World`, `Business`, `Defense`, `Diplomacy`, `Economy`), NewsAPI, and Reddit (`r/worldnews`, `r/geopolitics`, `r/economics`, `r/energy`, `r/supplychain`, `r/stocks`).
- **Analyzes events locally via Ollama** (`llama3.2` for extraction/classification/enrichment agents, `mistral-nemo` for the FastAPI simulation & chat server) using LangChain and LangGraph.
- **Computes cascading risk & simulations** across geopolitical events, industries, shipping routes, trade chokepoints, and commodity prices.
- **Serves an API** with FastAPI for scenario simulations and tool-calling conversational risk analysis.
- **Persists everything in Firestore** as structured collections for frontend consumption.

## Project Structure

### API Server
- `scenario_agent_fastapi.py` — FastAPI server (`mistral-nemo`) exposing `/api/simulate` and streaming `/api/chat` endpoints backed by LangGraph tools and Firestore.

### Scrapers & Data Ingestion
- `news_fetch_and_store.py` — Fetches categorized news from Kagi Kite and uploads to `news/latest`.
- `reddit_narrative_scraper_agent.py` — Scrapes hot posts from selected subreddits and extracts narratives with Ollama (`llama3.2`).

### Analysis Agents (Ollama + LangChain/LangGraph)
- `classifier_agent.py` — Extracts structured geopolitical events from `news/latest`, maps downstream system dependencies, and writes to `events`.
- `event_matcher_agent.py` — Matches incoming news articles to tracked `geopolitical_events` and stores matches in `event_updates`.
- `geopolitical_event_enrichment_agent.py` — Enriches tracked geopolitical events using NewsAPI context and Ollama (`llama3.2`).
- `narrative_assesment_agent.py` — Assesses narratives against systems, dependencies, and commodity prices using Ollama (`llama3.2`).
- `industry_risk_agent.py` — Propagates event risks across system dependencies and writes per-industry scores to `industry_risk`.
- `scenario_simulation_agent.py` — Standalone scenario simulation script using Ollama (`llama3.2`) and Firestore context.

### Seed & Upload Utilities
- `seed_geopolitical_events.py` — Seeds initial tracked conflicts/events into `geopolitical_events`.
- `data_upload_firestore.py` — Uploads `jsons/shipping_routes.json`, `trade_chokepoints.json`, and `logistics_hubs.json` to Firestore.
- `commodity_prices_upload.py` — Parses `commodities.csv` monthly series and uploads to `commodity_prices/{id}/prices`.
- `jsons/` — Static datasets (`shipping_routes.json`, `trade_chokepoints.json`, `logistics_hubs.json`, `dependencies.json`, `systems.json`, `commodities.csv`) and helper scripts (`shipping routes generator.py`, `shipping_data_simulation_upload.py`).

## Prerequisites

- **Python 3.12+**
- **Ollama** installed and running locally with the required models pulled:
  ```bash
  ollama pull llama3.2
  ollama pull mistral-nemo
  ```
- **Firebase project** with Firestore enabled and a service account key saved as `firebase-key.json` in the repo root (ignored by `.gitignore`).
- **NewsAPI key** (free tier works) for live news search/enrichment.

## Setup

1. Create and activate a virtual environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```
2. Install dependencies used by the scripts:
   ```bash
   pip install firebase-admin langchain-ollama langchain-core langgraph fastapi uvicorn pydantic requests pandas
   ```
3. Place your Firebase service account JSON at `./firebase-key.json`.
4. Ensure Ollama is running (`ollama serve` or the Ollama desktop app).

## Usage

### 1. Seed Reference Data (first run)
```bash
python seed_geopolitical_events.py
python data_upload_firestore.py
python jsons/shipping_data_simulation_upload.py
```
> Note: `commodity_prices_upload.py` reads `commodities.csv` from the current working directory (run from `jsons/` or point it to `jsons/commodities.csv`).

### 2. Scrape News & Run Analysis Pipeline
```bash
python news_fetch_and_store.py
python classifier_agent.py
python event_matcher_agent.py
python geopolitical_event_enrichment_agent.py
python reddit_narrative_scraper_agent.py
python narrative_assesment_agent.py
python industry_risk_agent.py
```

### 3. Run the Standalone Simulation Agent
```bash
python scenario_simulation_agent.py
```

### 4. Start the FastAPI Server
```bash
uvicorn scenario_agent_fastapi:app --reload
```

## API Endpoints

### `POST /api/simulate`
Runs a scenario simulation against cached Firestore context and saves the result to `simulations`.

```json
{
  "region": "Middle East",
  "industry": "Energy",
  "escalation_pct": 40,
  "scenario_description": "Escalation disrupts Red Sea shipping lanes"
}
```

### `POST /api/chat`
Streams responses from a LangGraph tool-calling risk analysis assistant (`search_world_news`, `search_latest_news`, `get_geopolitical_events`).

```json
{
  "message": "What are the latest shipping disruptions in the Red Sea?",
  "history": [
    { "role": "user", "content": "Give me a quick risk overview." },
    { "role": "assistant", "content": "..." }
  ]
}
```

## Firestore Collections

| Collection | Purpose |
|---|---|
| `news` | Latest scraped Kagi Kite news (`news/latest`) |
| `events` | Structured events extracted by `classifier_agent.py` |
| `geopolitical_events` | Tracked conflicts and enriched risk/radar metadata |
| `event_updates` | News-to-event matches from `event_matcher_agent.py` |
| `industry_risk` | Computed risk scores per industry |
| `systems` / `dependencies` | System graph for cascading impact propagation |
| `shipping_routes` / `trade_chokepoints` / `logistics_hubs` | Global maritime reference data |
| `route_disruptions` / `supply_chain_metrics` / `port_congestion` | Simulated shipping disruption metrics |
| `commodity_prices` | Monthly commodity price series (`prices` subcollection) |
| `simulations` | Saved scenario simulation outputs |

## Security Notes

- `firebase-key.json`, `.env*`, `.venv/`, and `__pycache__/` are excluded via `.gitignore` — never commit credentials.
- Set `NEWSAPI_KEY` as an environment variable before running `geopolitical_event_enrichment_agent.py` or `scenario_agent_fastapi.py` (e.g. `export NEWSAPI_KEY=your_key_here`).
