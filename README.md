# Polymath AI

An agentic assistant built with LangGraph, MCP, Gemini and Streamlit, containerized with Docker and deployed to AWS EC2 using GitHub Actions. It combines a job application tracker, PDF Q&A, live web/weather/stock data and more behind one chat interface.

## Features

- Job application tracker built as a custom MCP server (FastMCP), with a dashboard
- Human approval before deleting a saved application
- Web search (Tavily), current weather (OpenWeather), stock prices (Alpha Vantage), calculator
- PDF Q&A with a separate FAISS index per conversation and page citations
- Human-in-the-loop approval for simulated stock purchases
- User accounts with private, persistent conversations (SQLite), each one renameable and deletable
- Lint and tests in CI before every deployment

## Project structure

```
app.py          Streamlit UI
src/config.py   Environment-based settings
src/db.py       Users and conversation ownership
src/graph.py    LangGraph agent
src/rag.py      PDF ingestion and retrieval
src/tools.py    Calculator, weather, stock tools
src/mcp_client.py               Connects the MCP server to LangGraph
src/mcp_servers/job_tracker.py  Job tracker MCP server
tests/          Pytest tests (no API keys needed)
```

## Run locally

Create a `.env` file:

```
GOOGLE_API_KEY=
TAVILY_API_KEY=
OPENWEATHER_API_KEY=
ALPHA_VANTAGE_API_KEY=
LLM_MODEL=gemini-3.5-flash-lite
EMBEDDING_MODEL=gemini-embedding-001
SIGNUP_CODE=
```

Then:

```bash
pip install -r requirements.txt
streamlit run app.py
```

Open http://localhost:8501, create an account and log in.

## Tests

```bash
pip install -r requirements-dev.txt
ruff check .
pytest
```

## Run with Docker

```bash
docker build -t agentic-chatbot .
docker run -p 8501:8501 --env-file .env -v stapp-data:/app/data agentic-chatbot
```

## Deploy to AWS EC2

1. Create an IAM user and launch an Ubuntu EC2 instance. Allow inbound port 8501.
2. Install Docker on the instance:
   ```bash
   curl -fsSL https://get.docker.com -o get-docker.sh
   sudo sh get-docker.sh
   sudo usermod -aG docker ubuntu
   newgrp docker
   ```
3. Register the instance as a self-hosted runner: GitHub repo > Settings > Actions > Runners > New self-hosted runner.
4. Add these repository secrets under Settings > Secrets and variables > Actions:
   - `DOCKER_USERNAME`, `DOCKER_PASSWORD` (access token), `IMAGE_NAME`
   - `GOOGLE_API_KEY`, `TAVILY_API_KEY`, `OPENWEATHER_API_KEY`, `ALPHA_VANTAGE_API_KEY`
   - `LANGSMITH_TRACING`, `LANGSMITH_ENDPOINT`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`
   - `SIGNUP_CODE` (recommended, so strangers can't sign up and use your API keys)
5. Push to `main`. The workflow lints, tests, builds the image, pushes it to Docker Hub and deploys it. Data is kept in the `stapp-data` volume across deployments.

## License

Apache 2.0, see [LICENSE](LICENSE).
