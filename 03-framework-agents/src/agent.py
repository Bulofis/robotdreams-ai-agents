"""ReAct agent on LangChain: the model decides which tool to call, sees the result and repeats
until it can answer. The tools are not LangChain-specific: they come from an MCP server
(src/mcp_server.py), which this script starts as a subprocess over stdio.

CLI:  make ask q="Ktorý autor zarobil najviac a čím je známy?"   one question
      make chat                                                  conversation with history
"""

import asyncio
import os
import sys
import warnings
from pathlib import Path

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core._api import LangChainBetaWarning
from langgraph.errors import GraphRecursionError

warnings.filterwarnings("ignore", category=LangChainBetaWarning)  # langchain.mcp is beta and says so on import
from langchain.mcp import MCPAdapter  # noqa: E402

SRC = Path(__file__).parent
load_dotenv(SRC.parent / ".env")

MODEL = os.getenv("MODEL", "anthropic:claude-haiku-5-5")  # <provider>:<model>, must support tool calling
MAX_STEPS = 8  # max tool rounds per question - caps cost if a model loops on tools

SYSTEM_PROMPT = (
    "Si asistent kníhkupectva. Odpovedáš po slovensky, stručne a vecne. "
    "Máš dva nástroje a sám sa rozhodneš, ktorý použiť. "
    "Na všetko o knihách v ponuke, cenách a predajoch použi run_sql, čísla nikdy neodhaduj. "
    "Na fakty o autoroch a knihách, ktoré v databáze nie sú, použi wikipedia a v odpovedi uveď odkaz na článok. "
    "V SQL vždy vyber mená a názvy (name, title), nie iba id. "
    "Ak otázka potrebuje oboje, zavolaj najprv iba run_sql, počkaj na výsledok "
    "a až meno alebo názov z neho hľadaj vo Wikipédii. "
    "Ak nástroj vráti chybu, oprav volanie a skús to znova. "
    "Ak odpoveď nenájdeš ani v databáze, ani vo Wikipédii, povedz to, nič si nevymýšľaj."
)

# The standard MCP client configuration, the same block works in any other MCP client.
MCP_SERVERS = {
    "mcpServers": {
        "bookshop": {
            "command": sys.executable,
            "args": [str(SRC / "mcp_server.py")],
            "env": {"FASTMCP_LOG_LEVEL": "CRITICAL"},  # tool errors go to the model, not to the terminal
        }
    }
}


async def ask(agent, messages: list) -> None:
    """Runs one turn: prints every step as it happens and appends the new messages to the history."""
    turn_start = len(messages)
    try:
        async for step in agent.astream(
            {"messages": messages}, {"recursion_limit": 2 * MAX_STEPS + 1}, stream_mode="updates"
        ):
            for update in step.values():
                for message in (update or {}).get("messages", []):
                    messages.append(message)
                    if message.type == "tool":
                        print(f"   -> {message.text[:300]}")
                        continue
                    if message.text:
                        print(message.text)
                    for call in message.tool_calls:
                        print(f"🔧 {call['name']}({call['args']})")
    except GraphRecursionError:
        del messages[turn_start:]  # a half-finished turn would break the next question
        print("Prepáč, nepodarilo sa mi dokončiť odpoveď (príliš veľa krokov).")


async def main() -> None:
    tools = await MCPAdapter(MCP_SERVERS).list_tools()
    agent = create_agent(init_chat_model(MODEL), tools=tools, system_prompt=SYSTEM_PROMPT)

    if len(sys.argv) > 1:
        await ask(agent, [{"role": "user", "content": " ".join(sys.argv[1:])}])
        return

    print(f"Model: {MODEL}. Pýtaj sa, prázdny riadok alebo Ctrl+D ukončí.")
    messages = []  # ponytail: the history grows without a limit; trim or summarize it for long chats
    while True:
        try:
            question = input("\n> ").strip()
        except EOFError:
            break
        if not question:
            break
        messages.append({"role": "user", "content": question})
        await ask(agent, messages)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as e:  # missing key, unknown model, no network: one line instead of a traceback
        sys.exit(f"Chyba: {e}")
