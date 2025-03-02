# Wikipedia MCP Research Assistant

A Model Context Protocol (MCP) server and CLI client for exploring Wikipedia with LangGraph and OpenAI. The server exposes tools for searching, inspecting sections, and reading individual section content. The client wires those tools into a conversational agent and provides convenience commands for prompts and resources.

## Features
- **MCP server tools**: search Wikipedia, list sections, read specific section content.
- **Prompt helper**: `highlight_sections_prompt` suggests the most useful sections for a topic.
- **Resource example**: optional `suggested_titles.txt` file served at `file://suggested_titles`.
- **Structured error handling & logging** for safer production usage.

## Requirements
- Python 3.10+
- OpenAI API key with access to the chosen model
- Internet access for Wikipedia and OpenAI calls

## Setup
```bash
cd "Wikipedia research assistant"
python -m venv .venv
source .venv/bin/activate  # On Windows use .venv\Scripts\activate
pip install -r requirements.txt
```

Set required environment variables:
```bash
export OPENAI_API_KEY="sk-..."
# Optional: override the default model (defaults to gpt-4o-mini)
export OPENAI_MODEL="gpt-4o-mini"
```

If you want to expose a resource of suggested topics, create `suggested_titles.txt` next to the code with one topic per line.

## Running the agent
Start the CLI assistant (it will launch the MCP server automatically in the same directory):
```bash
python mcp_client.py
```

Available commands inside the CLI:
- Direct questions: describe what you want to explore on Wikipedia.
- `/prompts` — list available prompts.
- `/prompt <name> "arg1" ...` — run a specific prompt (e.g., `highlight_sections_prompt "Quantum computing"`).
- `/resources` — list server resources.
- `/resource <name>` — read a resource (e.g., `file://suggested_titles`).
- `exit`, `quit`, or `q` — terminate the session.

## Configuration
- `OPENAI_API_KEY` (required): OpenAI auth token.
- `OPENAI_MODEL` (optional): defaults to `gpt-4o-mini`.
- `OPENAI_BASE_URL` (optional): point to a private OpenAI-compatible endpoint if needed.
- `LOG_LEVEL` (optional): default `INFO`.
- `WIKIPEDIA_LANGUAGE` (optional): default `en`.
- `suggested_titles.txt` (optional): one topic per line for the `file://suggested_titles` resource.

## Demo (sample input/output)
```
$ python mcp_client.py
Wikipedia MCP agent is ready.
Type a question or use the following templates:
  /prompts                - to list available prompts
  /prompt <name> "args"   - to run a specific prompt
  /resources              - to list available resources
  /resource <name>        - to read a resource
  exit | quit | q         - to close the agent

You: Tell me about the James Webb Space Telescope
AI: The James Webb Space Telescope (JWST) is NASA’s flagship infrared observatory...

You: /prompt highlight_sections_prompt "Large language model"
=== Prompt Result ===
- History — explains how LLMs evolved from earlier neural language models...
- Architecture — describes transformer-based architectures and training approaches...
- Applications — covers real-world uses such as chatbots, code generation, and search...

You: /resources
Available Resources:
[1] file://suggested_titles

You: /resource file://suggested_titles
=== Resource Text ===
Quantum computing
Climate change
James Webb Space Telescope
```

## Testing & reliability
- **Smoke test**: after installing deps and setting env vars, run `python mcp_client.py`, ask a simple question (e.g., "What is quantum computing?"), then call `/prompts` and `/resources` to confirm all surfaces work.
- **Determinism**: responses depend on Wikipedia content and the OpenAI model; expect some variability. Use lower `temperature` in `mcp_client.py` (already 0) if you need more stable phrasing.
- **Error handling**: server validates inputs, surfaces disambiguation/page errors, and logs unexpected exceptions. Client blocks startup without `OPENAI_API_KEY` and exits cleanly on EOF/Ctrl+C.
- **Resource file**: `suggested_titles.txt` is optional; if missing, the resource returns `["File not found"]`. Add one topic per line to populate the resource.
- **Accuracy expectations**: the app reports summaries/sections directly from Wikipedia and the LLM; accuracy is bounded by Wikipedia correctness and the model’s summarization quality. For critical use-cases, cross-check sources manually.

## Production notes
- The server now validates inputs, returns consistent error payloads, and logs unexpected exceptions.
- The client requires `OPENAI_API_KEY` at startup and resolves paths relative to the project folder for reliable deployment.
- Update `requirements.txt` with version pins once you settle on tested versions for your environment.
- There is a lightweight `health` resource you can poll from orchestration systems.

## Deploying to AWS (container-friendly)
1) Build a small image:
```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir -r requirements.txt
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["python", "mcp_client.py"]
```
2) Provide env vars at runtime (e.g., ECS task definition or Lambda container) for `OPENAI_API_KEY` and any overrides (model, base URL, log level, Wikipedia language).
3) Add a simple health command to your container definition: `python - <<'PY'\nfrom mcp_server import health; print(health())\nPY` to let AWS know the service is ready.

For enterprise controls, ensure outbound egress policies allow Wikipedia and OpenAI endpoints, set `LOG_LEVEL=INFO` or `WARN` for production noise, and prefer private OpenAI-compatible gateways via `OPENAI_BASE_URL` if direct internet access is restricted.
