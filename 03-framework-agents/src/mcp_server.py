"""MCP server (stdio) with the agent's tools: a read-only SQL database and Wikipedia.

The agent starts this file itself as a subprocess. Any other MCP client can use it the same way.
Self-check:  make test   (or: uv run src/mcp_server.py test)
"""

import asyncio
import json
import logging
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from typing import Literal

from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

MAX_ROWS = 50  # rows returned to the model per query
SQL_TIMEOUT = 2  # seconds, a runaway query is interrupted
MAX_CHARS = 2000  # length of a Wikipedia intro returned to the model

# The schema is also the description of the run_sql tool, so the model always sees the current one.
SCHEMA = """
CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT NOT NULL, born INTEGER NOT NULL);
CREATE TABLE books (id INTEGER PRIMARY KEY, author_id INTEGER NOT NULL REFERENCES authors(id),
                    title TEXT NOT NULL, published INTEGER NOT NULL, price_eur REAL NOT NULL);
CREATE TABLE sales (id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES books(id),
                    sold_on TEXT NOT NULL,  -- YYYY-MM-DD
                    quantity INTEGER NOT NULL);
"""

# Authors, books and years are real. Prices and sales are made up for the demo.
DATA = """
INSERT INTO authors (id, name, born) VALUES
  (1, 'Karel Čapek', 1890), (2, 'George Orwell', 1903), (3, 'Stanisław Lem', 1921), (4, 'Isaac Asimov', 1920),
  (5, 'Margita Figuli', 1909), (6, 'Franz Kafka', 1883), (7, 'J. R. R. Tolkien', 1892),
  (8, 'Antoine de Saint-Exupéry', 1900);
INSERT INTO books (id, author_id, title, published, price_eur) VALUES
  (1, 1, 'R.U.R.', 1920, 9.5), (2, 1, 'Vojna s mlokmi', 1936, 12.5), (3, 1, 'Biela nemoc', 1937, 8.5),
  (4, 2, 'Zvieracia farma', 1945, 10.5), (5, 2, '1984', 1949, 13.5),
  (6, 3, 'Solaris', 1961, 14.5), (7, 3, 'Kyberiáda', 1965, 15.0),
  (8, 4, 'Ja, robot', 1950, 13.0), (9, 4, 'Nadácia', 1951, 16.5),
  (10, 5, 'Tri gaštanové kone', 1940, 11.0),
  (11, 6, 'Premena', 1915, 7.5), (12, 6, 'Proces', 1925, 11.5),
  (13, 7, 'Hobit', 1937, 17.5), (14, 8, 'Malý princ', 1943, 12.0);
INSERT INTO sales (book_id, sold_on, quantity) VALUES
  (5, '2026-01-08', 6), (13, '2026-01-12', 4), (1, '2026-01-15', 3), (14, '2026-01-21', 7), (9, '2026-01-27', 2),
  (2, '2026-02-03', 5), (5, '2026-02-10', 8), (6, '2026-02-14', 3), (11, '2026-02-19', 4), (13, '2026-02-25', 5),
  (4, '2026-03-02', 6), (10, '2026-03-06', 2), (8, '2026-03-11', 4), (14, '2026-03-17', 9), (1, '2026-03-24', 5),
  (5, '2026-04-01', 7), (12, '2026-04-07', 3), (7, '2026-04-13', 2), (9, '2026-04-20', 4), (3, '2026-04-28', 3),
  (13, '2026-05-05', 6), (2, '2026-05-11', 4), (14, '2026-05-18', 5), (6, '2026-05-22', 2), (4, '2026-05-29', 4),
  (5, '2026-06-03', 5), (10, '2026-06-09', 3), (8, '2026-06-15', 3), (1, '2026-06-22', 4), (13, '2026-06-29', 3);
"""

mcp = FastMCP("bookshop")


def _read_only(action: int, *_) -> int:
    """SQLite authorizer: allows reading, denies everything else (INSERT, DROP, PRAGMA, ATTACH...)."""
    allowed = action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION)
    return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY


@mcp.tool(
    description="Run one read-only SQL SELECT (SQLite dialect) on the bookshop database and return "
    f"the rows as JSON, at most {MAX_ROWS}. Revenue = quantity * price_eur. Schema:\n{SCHEMA}"
)
def run_sql(query: str) -> str:
    # ponytail: the database is rebuilt in memory on every call (a few ms for this data);
    # switch to a file opened with mode=ro when the data grows.
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(SCHEMA + DATA)
        # The query is written by the model, so the limits live here, not in the prompt.
        conn.set_authorizer(_read_only)
        deadline = time.monotonic() + SQL_TIMEOUT
        conn.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
        cursor = conn.execute(query)
        columns = [column[0] for column in cursor.description or []]
        rows = [dict(zip(columns, row)) for row in cursor.fetchmany(MAX_ROWS)]
    except sqlite3.Error as e:  # goes back to the model, which can fix its query
        raise ToolError(f"SQL error: {e}") from e
    finally:
        conn.close()
    return json.dumps(rows, ensure_ascii=False)


@mcp.tool
def wikipedia(query: str, lang: Literal["sk", "cs", "en"] = "sk") -> str:
    """Search Wikipedia and return the intro of the best matching article: title, text and URL.
    Use it for facts that are not in the database, for example who an author was."""
    params = {
        "action": "query", "format": "json", "generator": "search", "gsrsearch": query, "gsrlimit": 1,
        "prop": "extracts|info", "exintro": 1, "explaintext": 1, "inprop": "url", "redirects": 1,
    }
    request = urllib.request.Request(
        f"https://{lang}.wikipedia.org/w/api.php?{urllib.parse.urlencode(params)}",
        headers={"User-Agent": "robotdreams-homework-agent/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            pages = json.load(response).get("query", {}).get("pages", {})
    except OSError as e:
        raise ToolError(f"Wikipedia is not available: {e}") from e
    if not pages:
        return f"No article found on {lang}.wikipedia.org for: {query}"
    page = next(iter(pages.values()))
    return f"{page['title']}\n{page.get('extract', '')[:MAX_CHARS]}\n{page['fullurl']}"


async def self_check() -> None:
    """Calls the tools through the MCP protocol (in-process client), the same way the agent does."""
    async with Client(mcp) as client:

        async def call(name: str, **args) -> tuple[bool, str]:
            result = await client.call_tool(name, args, raise_on_error=False)
            return result.is_error, result.content[0].text

        assert {tool.name for tool in await client.list_tools()} == {"run_sql", "wikipedia"}

        assert await call("run_sql", query="SELECT count(*) AS n FROM books") == (False, '[{"n": 14}]')
        _, top = await call(
            "run_sql",
            query="SELECT a.name, sum(s.quantity * b.price_eur) AS revenue FROM sales s JOIN books b ON b.id = s.book_id "
            "JOIN authors a ON a.id = b.author_id GROUP BY a.id ORDER BY revenue DESC LIMIT 1",
        )
        assert json.loads(top) == [{"name": "George Orwell", "revenue": 456.0}], top

        for query in (
            "INSERT INTO authors (name, born) VALUES ('x', 1)",
            "UPDATE books SET price_eur = 0",
            "DROP TABLE sales",
            "PRAGMA table_info(books)",
            "SELECT 1; DELETE FROM sales",
            "SELECT nonsense FROM books",
        ):
            is_error, text = await call("run_sql", query=query)
            assert is_error and text.startswith("SQL error"), (query, text)

        _, rows = await call("run_sql", query="SELECT a.id FROM sales a, sales b")
        assert len(json.loads(rows)) == MAX_ROWS
        is_error, text = await call("run_sql", query="SELECT count(*) FROM sales a, sales b, sales c, sales d, sales e, sales f")
        assert is_error and "interrupted" in text, text

        is_error, text = await call("wikipedia", query="Karel Čapek")
        assert not is_error and "Čapek" in text and "sk.wikipedia.org" in text, text
        assert (await call("wikipedia", query="x", lang="../evil"))[0]  # lang is an enum, anything else is rejected

    print("tools OK")


if __name__ == "__main__":
    if sys.argv[1:] == ["test"]:
        logging.disable()  # the self-check provokes tool errors on purpose, keep them out of the output
        asyncio.run(self_check())
    else:
        mcp.run(show_banner=False)
