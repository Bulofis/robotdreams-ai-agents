q ?= Ktorý autor zarobil najviac a čím je známy?

.PHONY: help init test ask chat

help:
	@echo "Available targets: init test ask chat"
	@echo "  make init              install uv + Python deps, create .env"
	@echo "  make test              self-check of the tools (no API key needed)"
	@echo "  make ask q=\"...\"       ask the agent one question"
	@echo "  make chat              talk to the agent, it remembers the conversation"

# Creates .env from .env.example if it does not exist. An existing .env is never touched.
init:
	@command -v uv >/dev/null || brew install uv
	uv sync
	@[ -f .env ] || { cp .env.example .env; echo "Created .env - fill in your API key"; }

test:
	uv run src/mcp_server.py test

# Usage: make ask q="Ktorá kniha sa predáva najlepšie a o čom je?"
ask:
	@uv run src/agent.py "$(q)"

chat:
	@uv run src/agent.py
