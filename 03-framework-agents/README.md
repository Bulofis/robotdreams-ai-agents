# Agent s nástrojmi vo frameworku

Agent kníhkupectva pre príkazový riadok. Odpovedá na otázky o knihách a predajoch z SQL databázy, fakty o autoroch dohľadá vo Wikipédii a oba zdroje vie spojiť v jednej odpovedi. Sám sa rozhodne, či a ktorý nástroj zavolá.

| Zadanie | Riešenie |
|:--|:--|
| Framework | [LangChain](https://docs.langchain.com/oss/python/langchain/overview) 1.x (`create_agent`, beží na LangGraphe) |
| Typ agenta | ReAct: model zavolá nástroj, uvidí výsledok a opakuje, kým nevie odpovedať |
| Nástroje | cez [MCP](https://modelcontextprotocol.io/) namiesto nástrojov viazaných na framework: vlastný MCP server `src/mcp_server.py` |

| Nástroj | Typ | Použitie |
|:--|:--|:--|
| `run_sql` | databáza (SQL) | dopyt `SELECT` nad databázou kníhkupectva, iba na čítanie |
| `wikipedia` | Wikipedia | úvod článku s odkazom, po slovensky, česky alebo anglicky |

## Požiadavky

| Požiadavka | Účel | Inštalácia |
|:--|:--|:--|
| make | spúšťanie príkazov projektu | macOS: `xcode-select --install` |
| uv | Python a závislosti | automaticky cez `make init` |
| API kľúč | prístup k modelu, stačí jeden poskytovateľ | [Anthropic](https://console.anthropic.com/) · [OpenAI](https://platform.openai.com/api-keys) |

Docker ani žiadna ďalšia služba nie je potrebná. Databáza je súčasťou MCP servera a Wikipedia nepotrebuje kľúč.

## Inštalácia

```bash
make init
```

Príkaz nainštaluje závislosti a z `.env.example` vytvorí súbor `.env` (ak ešte neexistuje). Do `.env` doplň kľúč:

| Premenná | Popis | Predvolená hodnota |
|:--|:--|:--|
| `MODEL` | model v tvare `<poskytovateľ>:<model>` | `anthropic:claude-haiku-5-5` |
| `ANTHROPIC_API_KEY` | API kľúč Anthropic | |
| `OPENAI_API_KEY` | API kľúč OpenAI, pre `MODEL=openai:...` | |
| `OPENAI_BASE_URL` | nepovinné: adresa iného servera s OpenAI API (Ollama, LiteLLM, OpenRouter) | |

Model musí podporovať volanie nástrojov (tool calling).

## Používanie

Jedna otázka:

```bash
make ask q="Ktorý autor zarobil najviac a čím je známy?"
```

```
🔧 run_sql({'query': 'SELECT a.name AS autor, ROUND(SUM(s.quantity * b.price_eur), 2) AS vyber_eur FROM authors a JOIN books b ON b.author_id = a.id JOIN sales s ON s.book_id = b.id GROUP BY a.id, a.name ORDER BY vyber_eur DESC LIMIT 1;'})
   -> [{"autor": "George Orwell", "vyber_eur": 456.0}]
🔧 wikipedia({'query': 'George Orwell', 'lang': 'sk'})
   -> George Orwell
Eric Arthur Blair (* 25. jún 1903, Motihari, India – † 21. január 1950, Londýn, Spojené kráľovstvo), známy pod literárnym pseudonymom George Orwell, bol britský novinár a spisovateľ. ...
Autorom, ktorý zarobil najviac, je George Orwell, z jeho kníh je obrat 456,00 €. ...
```

Riadky `🔧` sú volania nástrojov, `->` ich výsledky, nakoniec odpoveď agenta.

Konverzácia, v ktorej si agent pamätá predošlé otázky:

```bash
make chat
```

### Čo sa opýtať

| Otázka | Nástroje |
|:--|:--|
| Ktorá kniha sa predala v najväčšom počte kusov? | `run_sql` |
| Kto bol Stanisław Lem? | `wikipedia` |
| Ktorý autor zarobil najviac a čím je známy? | `run_sql`, potom `wikipedia` |
| Aké tržby boli v jednotlivých mesiacoch? | `run_sql` |
| Koľko stojí kniha Duna? | `run_sql`, agent odpovie, že v ponuke nie je |

## Príkazy

| Príkaz | Popis |
|:--|:--|
| `make init` | nainštaluje závislosti a vytvorí `.env` |
| `make test` | otestuje nástroje cez MCP, bez API kľúča (Wikipedia potrebuje internet) |
| `make ask q="..."` | jedna otázka agentovi |
| `make chat` | konverzácia s históriou |

## Konfigurácia

| Čo | Kde |
|:--|:--|
| API kľúč a model | `.env` (šablóna: `.env.example`) |
| Systémový prompt agenta | `SYSTEM_PROMPT` v `src/agent.py` |
| Limit krokov na otázku | `MAX_STEPS` v `src/agent.py` |
| MCP servery agenta | `MCP_SERVERS` v `src/agent.py` |
| Nástroje, schéma a dáta | `src/mcp_server.py` |
| Limity nástrojov | `MAX_ROWS`, `SQL_TIMEOUT`, `MAX_CHARS` v `src/mcp_server.py` |

**Zmena modelu:** uprav `MODEL` v `.env`, napr. `MODEL=openai:gpt-5.4-nano`. Lokálny model cez [Ollamu](https://ollama.com/): `MODEL=openai:<model>`, `OPENAI_BASE_URL=http://localhost:11434/v1` a ľubovoľný neprázdny `OPENAI_API_KEY`.

**Pridanie nástroja:** doplň funkciu s `@mcp.tool` do `src/mcp_server.py`. Agent si zoznam nástrojov načíta zo servera pri štarte, v `src/agent.py` sa nič nemení.

**Pridanie MCP servera:** doplň záznam do `MCP_SERVERS` (lokálny príkaz alebo URL). Je to štandardný formát konfigurácie MCP klientov, rovnaký blok funguje napr. v Claude Desktop.

## Dáta

Databáza SQLite vzniká v pamäti zo skriptu v `src/mcp_server.py`.

| Tabuľka | Obsah | Riadkov |
|:--|:--|:--|
| `authors` | meno a rok narodenia | 8 |
| `books` | názov, autor, rok prvého vydania, cena v eurách | 14 |
| `sales` | predaje: kniha, dátum, počet kusov (január až jún 2026) | 30 |

Autori, knihy a roky sú skutočné. Ceny a predaje sú vymyslené pre účely úlohy.

## Architektúra

```
make ask ──► agent.py ──► model (Anthropic / OpenAI / ...)
             (LangChain)
                 │ MCP cez stdio
                 ▼
             mcp_server.py ──► SQLite v pamäti
             (FastMCP)     ──► Wikipedia API
```

| Súbor | Popis |
|:--|:--|
| `src/agent.py` | ReAct agent. Spustí MCP server ako podproces, načíta z neho nástroje (`langchain.mcp.MCPAdapter`) a odovzdá ich do `create_agent`. Priebežne vypisuje každý krok. |
| `src/mcp_server.py` | MCP server s nástrojmi `run_sql` a `wikipedia`. O LangChaine nevie nič, použije ho ktorýkoľvek MCP klient. Schéma databázy je v popise nástroja `run_sql`, takže ju model vidí vždy aktuálnu. |

Chyba nástroja (napr. chybný SQL dopyt) sa vráti modelu ako výsledok, model dopyt opraví a skúsi to znova.

## Bezpečnosť

SQL píše model, preto sa naň nedá spoliehať. Ochrana je v nástroji, nie v prompte:

| Opatrenie | Popis |
|:--|:--|
| Iba čítanie | SQLite authorizer povolí len čítanie. `INSERT`, `UPDATE`, `DELETE`, `DROP`, `PRAGMA` ani `ATTACH` neprejdú, nech model napíše čokoľvek. Overuje to `make test`. |
| Jeden príkaz | viac príkazov v jednom volaní SQLite odmietne. |
| Limit výsledku a času | najviac 50 riadkov, dopyt sa po 2 sekundách preruší. |
| Wikipedia | jazyk je výber z troch hodnôt, model nevie zmeniť adresu servera. Úvod článku sa skráti na 2000 znakov. |
| Limit krokov | najviac 8 kôl nástrojov na otázku, potom agent skončí. |
| Tajomstvá | API kľúč je len v `.env`, ktorý sa necommituje. MCP server ho nedostane. |

## Riešenie problémov

| Problém | Riešenie |
|:--|:--|
| `authentication failed: no API key` alebo `AuthenticationError` | v `.env` chýba kľúč poskytovateľa z `MODEL`. Doplň ho |
| `NotFoundError` / `model not found` | názov v `MODEL` neexistuje. Oprav ho v `.env` |
| `Unable to infer model provider` | `MODEL` nemá tvar `<poskytovateľ>:<model>` |
| „Wikipedia is not available“ | počítač nie je online alebo Wikipedia neodpovedá. Otázky nad databázou fungujú ďalej |
| „príliš veľa krokov“ | model sa zacyklil na nástrojoch. Polož otázku konkrétnejšie alebo zvýš `MAX_STEPS` |
| agent hľadá vo Wikipédii skôr, než má výsledok z databázy | slabší model volá oba nástroje naraz. Použi silnejší model |
