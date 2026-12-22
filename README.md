# WattWeave

**English** · [简体中文](README.zh-CN.md)

WattWeave is a home energy assistant built with Deep Agents, LangGraph, and MCP. Ask how much electricity your solar panels generated, where that energy went, or when your battery charged and discharged. Compare electricity use and grid costs across days or weeks with interactive charts.

## Demo

![Home energy flows](docs/media/energy-flow.gif)

[<img src="docs/media/interaction.gif" width="380" alt="Battery charge levels and weekly electricity costs in chat">](docs/media/interaction.mp4)

## Quick start

Install Docker and Docker Compose v2, then run these commands.

```bash
git clone https://github.com/xiajiahang/wattweave-energy-agent.git
cd wattweave-energy-agent
docker compose up -d --build --wait
```

Open [WattWeave](http://127.0.0.1:8080/). The default `mock` mode streams scripted replies so you can try the chat interface without an API key.

### Analyze energy data with your own model

Choose an OpenAI-compatible model that supports tool calling. Add these settings to `.env` in the repository root.

```dotenv
WATTWEAVE_MODE=demo
MODEL_NAME=your-model
OPENAI_BASE_URL=https://your-provider.example/v1
LLM_API_KEY=your-api-key
```

Run `docker compose up -d --wait` and refresh the page. The agent now uses your model to query simulated household data through the built-in MCP server. Your model provider may charge for these requests.

Try asking “What are my solar and battery capacities?” The demo home has **5 kW** of solar panels and **10 kWh** of battery storage. Then ask “Show me a line chart of yesterday’s battery charge level.”

Demo conversations stay in memory and reset when the service restarts. Run `docker compose down` to stop the service.

## How it works

- The [main agent](src/wattweave_energy_agent/agent.py) interprets questions, selects tools, and delegates complex analyses to a specialist using the [energy analysis skill](skills/home-energy-analysis/SKILL.md).
- Seven [MCP tools](shared/home-energy/assets/tool-schemas.json) provide site details, current readings, configuration, time series, events, statistics, and diagnostics. The public version can read settings but cannot send device commands.
- The [chat interface](frontend/) streams responses and displays interactive charts alongside the text.

To connect an external energy system in `production` mode, provide an MCP server that implements the tool contract, PostgreSQL, and Redis. The app uses development credentials. Keep it off the public internet.

[Development and testing](CONTRIBUTING.md) · [Apache-2.0 license](LICENSE)
