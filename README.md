# PraisonAI Tools

Base classes for creating **custom tools** for [PraisonAI Agents](https://github.com/MervinPraison/PraisonAI).

[![PyPI version](https://badge.fury.io/py/praisonai-tools.svg)](https://badge.fury.io/py/praisonai-tools)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)

## What is this package?

This package provides **base classes** (`BaseTool`, `@tool` decorator) for creating custom tools that work with PraisonAI Agents.

> **Note:** Web search (Tavily, Exa, You.com, DuckDuckGo, SearxNG), web crawling, file, code and shell tools are **already built into `praisonaiagents`**. You don't need this package for those - just use them directly from `praisonaiagents.tools`. Wikipedia, arXiv, news, data file, calculator, finance and database tools are in this package: see [Built-in Tools](#2-built-in-tools).

## Installation

```bash
pip install praisonai-tools
```

---

# All Ways to Add Tools to PraisonAI Agents

PraisonAI Agents supports **8 different ways** to add tools. Choose the method that best fits your use case:

| Method | Best For | Complexity |
|--------|----------|------------|
| [1. Plain Python Functions](#1-plain-python-functions) | Quick custom tools | ⭐ Easy |
| [2. Built-in Tools](#2-built-in-tools) | Common operations | ⭐ Easy |
| [3. @tool Decorator](#3-tool-decorator) | Custom tools with metadata | ⭐ Easy |
| [4. BaseTool Class](#4-basetool-class) | Complex tools with state | ⭐⭐ Medium |
| [5. Pydantic Class with run()](#5-pydantic-class-with-run) | Validated tools | ⭐⭐ Medium |
| [6. LangChain Tools](#6-langchain-tools) | LangChain ecosystem | ⭐⭐ Medium |
| [7. CrewAI Tools](#7-crewai-tools) | CrewAI ecosystem | ⭐⭐ Medium |
| [8. MCP Tools](#8-mcp-model-context-protocol-tools) | External services | ⭐⭐⭐ Advanced |

---

## 1. Plain Python Functions

The simplest way - just write a function with type hints and docstring:

```python
from praisonaiagents import Agent
from praisonai_tools import CalculatorTool

def search_web(query: str, max_results: int = 5) -> list:
    """Search the web for information.
    
    Args:
        query: The search query
        max_results: Maximum number of results to return
    """
    # Your implementation
    return [{"title": "Result 1", "url": "https://..."}]

def calculate(expression: str) -> dict:
    """Evaluate a mathematical expression."""
    return CalculatorTool().evaluate(expression)

# Just pass the functions!
agent = Agent(
    instructions="You are a helpful assistant",
    tools=[search_web, calculate]
)

agent.start("Search for Python tutorials and calculate 15 * 7")
```

**How it works:** PraisonAI automatically:
- Extracts function name as tool name
- Uses docstring as description
- Generates JSON schema from type hints
- Parses Args section for parameter descriptions

---

## 2. Built-in Tools

Use pre-built tools from `praisonaiagents.tools`:

```python
from praisonaiagents import Agent
from praisonaiagents.tools import (
    # Search
    tavily_search,
    exa_search,
    internet_search,  # DuckDuckGo
    
    # Web pages
    scrape_page,
    
    # Files
    read_file,
    write_file,
    
    # Code
    execute_code,
    
    # And many more...
)

agent = Agent(
    instructions="You are a research assistant",
    tools=[tavily_search, scrape_page, write_file]
)

agent.start("Search for AI news and save a summary to a file")
```

### Available Built-in Tools

| Category | Tools |
|----------|-------|
| **Search** | `tavily_search`, `exa_search`, `ydc_search`, `internet_search`, `searxng_search` |
| **Web Crawling** | `crawl4ai`, `scrape_page`, `extract_links`, `extract_text` |
| **Files** | `read_file`, `write_file`, `list_files`, `copy_file`, `move_file`, `delete_file` |
| **Code** | `execute_code`, `analyze_code`, `format_code`, `lint_code` |
| **Shell** | `execute_command`, `list_processes`, `kill_process`, `get_system_info` |

### Tool Functions in `praisonai-tools`

These functions are in this package, not in `praisonaiagents`. Import them from their module and install the package that the module needs:

```python
from praisonaiagents import Agent
from praisonai_tools.tools.wikipedia_tools import wiki_search, wiki_summary

agent = Agent(
    instructions="You answer questions with facts from Wikipedia",
    tools=[wiki_search, wiki_summary]
)
```

| Category | Module in `praisonai_tools.tools` | Functions | Install |
|----------|-----------------------------------|-----------|---------|
| **Wikipedia** | `wikipedia_tools` | `wiki_search`, `wiki_summary`, `wiki_page`, `wiki_random` | `pip install wikipedia` |
| **arXiv** | `arxiv_tools` | `search_arxiv`, `get_arxiv_paper`, `get_papers_by_author`, `get_papers_by_category` | `pip install arxiv` |
| **News** | `newspaper_tools` | `get_article`, `get_news_sources`, `get_articles_from_source`, `get_trending_topics` | `pip install newspaper3k lxml_html_clean` |
| **CSV** | `csv_tools` | `read_csv`, `write_csv`, `merge_csv` | `pip install pandas` |
| **JSON** | `json_tools` | `read_json`, `write_json`, `merge_json` | nothing |
| **Excel** | `excel_tools` | `read_excel`, `write_excel`, `merge_excel` | `pip install pandas openpyxl` |
| **YAML** | `yaml_tools` | `read_yaml`, `write_yaml`, `merge_yaml` | `pip install pyyaml jsonschema` |
| **XML** | `xml_tools` | `read_xml`, `write_xml`, `transform_xml` | `pip install lxml` |
| **Calculator** | `calculator_tools` | `evaluate`, `solve_equation`, `convert_units`, `calculate_statistics` | `pip install sympy pint` |
| **Finance** | `yfinance_tool` | `get_stock_price` | `pip install yfinance` |
| **DuckDB** | `duckdb_tools` | `execute_query`, `load_csv`, `export_csv` | `pip install duckdb pandas` |
| **MongoDB** | `mongodb_tools` | `insert_document`, `find_documents`, `vector_search` | `pip install pymongo` |

---

## 3. @tool Decorator

Use the `@tool` decorator for custom tools with metadata:

```python
from praisonaiagents import Agent
from praisonai_tools import tool

@tool
def get_weather(location: str, units: str = "celsius") -> dict:
    """Get current weather for a location.
    
    Args:
        location: City name or coordinates
        units: Temperature units (celsius/fahrenheit)
    """
    # Your implementation
    return {"temp": 22, "condition": "sunny", "location": location}

@tool(name="custom_search", description="Search with custom parameters")
def my_search(query: str, limit: int = 10) -> list:
    """Custom search implementation."""
    return [{"result": query}]

agent = Agent(
    instructions="You are a weather assistant",
    tools=[get_weather, my_search]
)

agent.start("What's the weather in London?")
```

---

## 4. BaseTool Class

For complex tools with state, validation, or multiple methods:

```python
from praisonaiagents import Agent
from praisonai_tools import BaseTool

class DatabaseTool(BaseTool):
    name = "database_query"
    description = "Query a database and return results"
    
    def __init__(self, connection_string: str):
        self.connection_string = connection_string
        self._connection = None
        super().__init__()
    
    def run(self, query: str, limit: int = 100) -> list:
        """Execute a database query.
        
        Args:
            query: SQL query to execute
            limit: Maximum rows to return
        """
        # Your implementation
        return [{"id": 1, "name": "Example"}]

# Create instance with configuration
db_tool = DatabaseTool(connection_string="postgresql://...")

agent = Agent(
    instructions="You are a data analyst",
    tools=[db_tool]
)

agent.start("Query the users table for active users")
```

---

## 5. Pydantic Class with run()

Use Pydantic for validated tools with type checking:

```python
from praisonaiagents import Agent
from pydantic import BaseModel, Field
from typing import Optional
import requests

class APISearchTool(BaseModel):
    """Search tool using an external API."""
    
    api_url: str = "https://api.example.com/search"
    api_key: Optional[str] = None
    max_results: int = Field(default=10, ge=1, le=100)
    
    def run(self, query: str) -> dict:
        """Execute search query.
        
        Args:
            query: Search query string
        """
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        response = requests.get(
            self.api_url,
            params={"q": query, "limit": self.max_results},
            headers=headers
        )
        return response.json()

# Pass the class (not instance) - PraisonAI will instantiate it
agent = Agent(
    instructions="You are a search assistant",
    tools=[APISearchTool]
)

agent.start("Search for machine learning tutorials")
```

---

## 6. LangChain Tools

Use any LangChain tool directly:

```python
from praisonaiagents import Agent
from langchain_community.tools import YouTubeSearchTool, DuckDuckGoSearchRun
from langchain_community.utilities import WikipediaAPIWrapper

# Method 1: Pass LangChain tool classes directly
agent = Agent(
    instructions="You are a research assistant",
    tools=[YouTubeSearchTool, WikipediaAPIWrapper]
)

agent.start("Find YouTube videos about Python and search Wikipedia for its history")
```

### Wrapping LangChain Tools

For more control, wrap LangChain tools in functions:

```python
from praisonaiagents import Agent
from langchain_community.tools import YouTubeSearchTool
from langchain_community.utilities import WikipediaAPIWrapper

def youtube_search(query: str, max_results: int = 5) -> str:
    """Search YouTube for videos.
    
    Args:
        query: Search query
        max_results: Number of results
    """
    yt = YouTubeSearchTool()
    return yt.run(f"{query}, {max_results}")

def wikipedia_search(query: str) -> str:
    """Search Wikipedia for information.
    
    Args:
        query: Search query
    """
    wiki = WikipediaAPIWrapper()
    return wiki.run(query)

agent = Agent(
    instructions="You are a research assistant",
    tools=[youtube_search, wikipedia_search]
)

agent.start("Find videos about AI and get Wikipedia info on machine learning")
```

### Using LangChain Toolkits

```python
from praisonaiagents import Agent
from langchain_agentql.tools import ExtractWebDataTool

def extract_web_data(url: str, query: str) -> dict:
    """Extract structured data from a webpage.
    
    Args:
        url: URL to extract from
        query: What data to extract
    """
    tool = ExtractWebDataTool()
    return tool.invoke({"url": url, "prompt": query})

agent = Agent(
    instructions="You are a web scraping assistant",
    tools=[extract_web_data]
)

agent.start("Extract product names and prices from https://example.com/products")
```

---

## 7. CrewAI Tools

Use CrewAI tools (classes with `_run` method):

```python
from praisonaiagents import Agent

# CrewAI-style tool class
class CrewAISearchTool:
    """A CrewAI-compatible search tool."""
    
    name = "web_search"
    description = "Search the web for information"
    
    def _run(self, query: str) -> str:
        """Execute the search.
        
        Args:
            query: Search query
        """
        # Your implementation
        return f"Results for: {query}"

# Pass the class - PraisonAI detects _run method
agent = Agent(
    instructions="You are a search assistant",
    tools=[CrewAISearchTool]
)

agent.start("Search for latest tech news")
```

---

## 8. MCP (Model Context Protocol) Tools

Use external tools via MCP servers:

### Filesystem MCP

```python
from praisonaiagents import Agent, MCP

agent = Agent(
    instructions="You are a file manager assistant",
    tools=MCP("npx -y @modelcontextprotocol/server-filesystem", 
              args=["/Users/username/Documents"])
)

agent.start("List all Python files in the Documents folder")
```

### Time MCP

```python
from praisonaiagents import Agent, MCP

agent = Agent(
    instructions="You are a time assistant",
    tools=MCP("python -m mcp_server_time --local-timezone=America/New_York")
)

agent.start("What time is it in New York? Convert to UTC.")
```

### GitHub MCP

```python
from praisonaiagents import Agent, MCP
import os

agent = Agent(
    instructions="You are a GitHub assistant",
    tools=MCP("npx -y @modelcontextprotocol/server-github",
              env={"GITHUB_PERSONAL_ACCESS_TOKEN": os.environ["GITHUB_TOKEN"]})
)

agent.start("List my recent repositories")
```

### Multiple MCP Servers

```python
from praisonaiagents import Agent, MCP

agent = Agent(
    instructions="You are a multi-capable assistant",
    tools=[
        MCP("npx -y @modelcontextprotocol/server-filesystem", args=["/tmp"]),
        MCP("python -m mcp_server_time"),
        my_custom_function,  # Can mix with other tool types!
    ]
)

agent.start("Create a file with the current timestamp")
```

---

## Combining Multiple Tool Types

You can mix and match all tool types:

```python
from praisonaiagents import Agent, MCP
from praisonaiagents.tools import tavily_search, scrape_page
from praisonai_tools import tool, BaseTool, CalculatorTool
from langchain_community.tools import YouTubeSearchTool

# Plain function
def calculate(expression: str) -> dict:
    """Calculate a math expression."""
    return CalculatorTool().evaluate(expression)

# @tool decorator
@tool
def format_output(data: dict) -> str:
    """Format data as a nice string."""
    return str(data)

# BaseTool class
class CustomTool(BaseTool):
    name = "custom"
    description = "A custom tool"
    def run(self, input: str) -> str:
        return f"Processed: {input}"

# Combine everything!
agent = Agent(
    instructions="You are a super assistant with many capabilities",
    tools=[
        # Built-in tools
        tavily_search,
        scrape_page,
        
        # Plain function
        calculate,
        
        # Decorated function
        format_output,
        
        # BaseTool instance
        CustomTool(),
        
        # LangChain tool
        YouTubeSearchTool,
        
        # MCP server
        MCP("python -m mcp_server_time"),
    ]
)

agent.start("Search for AI news, find related YouTube videos, and calculate 2**10")
```

---

## Creating Distributable Tool Packages

To create a pip-installable tool package:

### 1. Create your tool module

```python
# my_tools/weather.py
from praisonai_tools import BaseTool

class WeatherTool(BaseTool):
    name = "get_weather"
    description = "Get weather for a location"
    
    def run(self, location: str) -> dict:
        # Implementation
        return {"temp": 22, "location": location}

# Convenience instance
weather_tool = WeatherTool()
```

### 2. Create pyproject.toml

```toml
[project]
name = "my-weather-tools"
version = "0.1.0"
dependencies = ["praisonai-tools"]

[project.entry-points."praisonai.tools"]
weather = "my_tools.weather:WeatherTool"
```

### 3. Users can then:

```python
from praisonaiagents import Agent
from my_tools.weather import weather_tool

agent = Agent(
    instructions="Weather assistant",
    tools=[weather_tool]
)
```

### How `praisonai-tools` registers its own tools

The bundled tools in this package are **discovered automatically**. Every
module under `praisonai_tools/tools/` is scanned (at import time, without
executing the module) and its public top-level classes and functions become
importable directly:

```python
from praisonai_tools.tools import WeatherTool, get_weather   # discovered
from praisonai_tools import WeatherTool                       # same symbol
```

Adding a new tool therefore means **adding one file** to
`praisonai_tools/tools/` — there is no import map or `__all__` to edit, and
imports stay lazy (a tool module and its optional dependencies are only loaded
the first time one of its symbols is accessed).

By default the discovered public surface is the module's top-level classes and
functions. If a module exposes tools through module-level aliases
(e.g. `read_yaml = _yaml_tools.read_yaml`), declare a standard `__all__` in that
module and the listed names are exported verbatim. Modules and names starting
with `_` are treated as private and never exported. If the functions exist only
with an optional package, as in `yaml_tools.py`, also add the module to
`_FUNCTIONS_NEED` in `tools/__init__.py`, so that `from praisonai_tools import *`
works without that package.

The scan result is memoised in a small on-disk cache next to the package, so
import stays fast; the cache is rebuilt automatically whenever a tool file is
added, removed, or edited.

External packages that want their tools discovered by `praisonaiagents` and by
`praisonai-tools list` should use the `[project.entry-points."praisonai.tools"]`
group shown above. The older group name `praisonaiagents.tools` is deprecated:
`praisonaiagents` still reads it, `praisonai-tools list` does not.

---

## 9. Video Editing Tools

```bash
python -m praisonai_tools.video probe input.mp4
```

```bash
python -m praisonai_tools.video transcribe input.mp4 --output transcript.srt
```

```bash
python -m praisonai_tools.video edit input.mp4 --output edited.mp4 --preset podcast
```

```bash
python -m praisonai_tools.video edit input.mp4 --output edited.mp4 --preset podcast -v
```

```bash
python -m praisonai_tools.video render input.mp4 --timeline plan.json --output output.mp4
```

| Feature | Code Docs | CLI Docs |
|---------|-----------|----------|
| Video Module | [docs/video-module.md](docs/video-module.md) | [docs/video-cli.md](docs/video-cli.md) |

---

## 10. Ready-to-Use Tools from praisonai-tools

This package also includes ready-to-use tools for common integrations:

`AdanosTool` queries market sentiment via [Adanos](https://adanos.com), a commercial, plan-limited provider.
Install `praisonai-tools[adanos]` and configure `ADANOS_API_KEY`, then call `AdanosTool()(source="news_stocks")`.

### Communication Tools

```python
from praisonai_tools import EmailTool, SlackTool, DiscordTool

# Email (Gmail, Outlook, Yahoo)
email = EmailTool(provider="gmail")
email.send(to="user@example.com", subject="Hello", body="Message")
emails = email.read(limit=10)

# Slack
slack = SlackTool()  # Uses SLACK_TOKEN env var
slack.send_message(channel="#general", text="Hello from AI!")
channels = slack.list_channels()

# Discord (webhook or bot)
discord = DiscordTool(webhook_url="https://discord.com/api/webhooks/...")
discord.send_webhook(content="Hello!", embed=DiscordTool.create_embed(title="Alert"))
```

### Developer Tools

```python
from praisonai_tools import GitHubTool

github = GitHubTool()  # Uses GITHUB_TOKEN env var
repos = github.search_repos("machine learning python", limit=10)
github.create_issue(repo="owner/repo", title="Bug", body="Description")
prs = github.list_pull_requests(repo="owner/repo")
```

### AI/Media Tools

```python
from praisonai_tools import ImageTool, TTSTool, YouTubeTool

# Image Generation (OpenAI)
img = ImageTool(model="gpt-image-2.5-flare", quality="high")
result = img.generate("A sunset over mountains")

# Text-to-Speech (OpenAI or ElevenLabs)
tts = TTSTool(provider="openai", voice="nova")
tts.speak("Hello world!", output_path="output.mp3")

# YouTube
yt = YouTubeTool()  # Uses YOUTUBE_API_KEY env var
videos = yt.search("python tutorial", limit=5)
transcript = yt.get_transcript("dQw4w9WgXcQ")
```

### Meeting Intelligence Tools

```python
from praisonai_tools import FirefliesTool

# Fireflies.ai meeting intelligence (curated GraphQL operations)
fireflies = FirefliesTool()  # Uses FIREFLIES_API_KEY env var
meetings = fireflies.list_recent_meetings(limit=5)
meetings = fireflies.list_recent_meetings(limit=5, after="5")  # cursor pagination
transcript = fireflies.get_transcript(meeting_id="abc123")
results = fireflies.search(keywords="roadmap")
```

`FirefliesTool` distinguishes a missing key (`{"error": "FIREFLIES_API_KEY required"}`)
from a rejected key (HTTP 401/403), and surfaces `retry_after` on rate limits.
Set `FIREFLIES_API_URL` to override the endpoint (previews/proxies).

### Search Tools

```python
from praisonai_tools import LinkUpTool, linkup_search, linkup_fetch

# LinkUp web search and page fetch (https://docs.linkup.so)
linkup = LinkUpTool()  # Uses LINKUP_API_KEY env var
results = linkup.search("latest AI news", depth="standard")
answer = linkup.search("Who won the 2024 Nobel Prize in Physics?", output_type="sourcedAnswer")
page = linkup.fetch("https://example.com", render_js=False)  # {"url": ..., "markdown": ...}
```

`linkup_search` and `linkup_fetch` are plain functions that can be passed directly to an agent's `tools`.
Get an API key at [app.linkup.so](https://app.linkup.so).

### Data Tools

```python
from praisonai_tools import WeatherTool

weather = WeatherTool(units="metric")  # Uses OPENWEATHER_API_KEY env var
current = weather.get_current("London")
forecast = weather.get_forecast("New York", days=5)
air = weather.get_air_quality("Tokyo")
```

### Shell, Python and Docker Tools

```python
from praisonaiagents import Agent
from praisonai_tools import ShellTool

agent = Agent(instructions="You look after this project", tools=[ShellTool()])
agent.start("How large is this folder?")  # asks you before it runs a command
```

An agent asks for approval before it runs `ShellTool`, `PythonTool`, `DockerTool`, `shell_execute`, `python_execute`
or `run_docker_container` (`praisonaiagents` 1.8.4 or later; earlier versions run them without asking).

A script that runs without a person has to say that the tools may run, or each call is refused. Set
`PRAISONAI_AUTO_APPROVE=true` in its environment, or use `Agent(approval=True, ...)`. The variable
approves every tool in that process, `approval=True` every tool of that agent. Calls from your own code, such as `ShellTool().execute("ls")`, do not ask.

### Tools That Send, Write, Delete or Pay

```python
from praisonaiagents import Agent
from praisonai_tools import SlackTool

agent = Agent(instructions="You look after our channel", tools=[SlackTool()])
agent.start("Read the last messages in #team and post a summary")  # reads at once, asks before it posts
```

`approval_actions` of a tool class gives each action the level at which an agent asks first, or `None` for a read,
which does not ask. An action that is not listed asks. A method passed as a tool (`tools=[SlackTool().send_message]`)
follows the same list. `DockerTool` asks at every call. In a subclass whose own `run()` only reads, set
`approval_actions = None`. The module functions, such as `send_slack_message`, keep their behaviour.
Needs `praisonaiagents` 1.12.0 or later.

In a script that runs without a person, use `Agent(approval=True, ...)` or `PRAISONAI_AUTO_APPROVE=true`. On the
`praisonai` command line, `--allow slack` lets that tool run, with all its actions. A rule in
`Agent(approval={"permissions": ...})` does not answer the question.

### Environment Variables

| Tool | Required Environment Variable |
|------|------------------------------|
| EmailTool | `EMAIL_USERNAME`, `EMAIL_PASSWORD` |
| SlackTool | `SLACK_TOKEN` |
| DiscordTool | `DISCORD_BOT_TOKEN` or `DISCORD_WEBHOOK_URL` |
| GitHubTool | `GITHUB_TOKEN` |
| ImageTool | `OPENAI_API_KEY` |
| TTSTool | `OPENAI_API_KEY` or `ELEVENLABS_API_KEY` |
| YouTubeTool | `YOUTUBE_API_KEY` |
| WeatherTool | `OPENWEATHER_API_KEY` |
| FirefliesTool | `FIREFLIES_API_KEY` (optional `FIREFLIES_API_URL`) |
| SerperTool | `SERPER_API_KEY` (optional `SERPER_BASE_URL` for a Serper-compatible endpoint; base URL without `/search`, defaults to `https://google.serper.dev`) |
| LinkUpTool | `LINKUP_API_KEY` |
| GmailTool, GoogleCalendarTool, GoogleDocsTool, GoogleDriveTool, GoogleSheetsTool | `GOOGLE_SERVICE_ACCOUNT_FILE` on a server, or a `credentials.json` for browser sign-in (files set for one tool win). On Google Cloud the default credentials work without a file. `GOOGLE_CALENDAR_ID` picks a shared calendar, `GOOGLE_DOCS_FOLDER_ID` the Drive folder for new documents. Install with `pip install "praisonai-tools[google-workspace]"` |
| SwarmScoreTool | None (uses public API) |

### Using with PraisonAI Agents

```python
from praisonaiagents import Agent
from praisonai_tools import EmailTool, SlackTool, GitHubTool, WeatherTool, SwarmScoreTool

agent = Agent(
    instructions="You are a helpful assistant with access to email, slack, github, weather, and trust ratings",
    tools=[
        EmailTool(provider="gmail"),
        SlackTool(),
        GitHubTool(),
        WeatherTool(),
        SwarmScoreTool(),
    ]
)

agent.start("Check the weather in London and send a Slack message about it")  # asks before it sends
```

---

## Composio Integration

Load 250+ managed app integrations (GitHub, Slack, Gmail, Jira, etc.) as agent-callable tools:

```bash
pip install praisonai-tools[composio]
export COMPOSIO_API_KEY=your_api_key
```

```python
from praisonaiagents import Agent
from praisonai_tools import composio_tools, composio_list_apps

print(composio_list_apps()[:5])  # ["github", "slack", ...]

agent = Agent(name="dev", tools=composio_tools(apps=["github"]))
agent.start("Star the praisonai/PraisonAI repository")
```

For explicit action execution, use `ComposioTool` or `composio_execute()`.

---

## Contributing

We welcome contributions! To add a new tool:

1. Fork this repository
2. Create your tool using `BaseTool` or `@tool` decorator
3. Add tests in `tests/`
4. Submit a pull request

---

## Testing

```bash
pip install -e ".[dev]"
pytest
```

A plain `pytest` runs every test that needs no key, no account and no network.
It takes API keys and tokens out of its own environment, so that no test spends money by accident.

Tests marked `live` call real services with your keys. Some cost money, and the
Jira test creates a ticket. Run them one file at a time:

```bash
pytest -m live tests/test_marketplace_agentic_agentfolio.py
```

The `dev` extra installs the video/motion-graphics render deps
(`playwright`, `imageio-ffmpeg`) so the full suite runs. To render a real video
you also need the Chromium browser: `playwright install chromium`.

If you use a minimal install without those deps, the video tests under
`tests/unit/video/` are skipped automatically rather than failing.

---

## License

MIT License - see [LICENSE](LICENSE) for details.

## Author

**Mervin Praison** - [GitHub](https://github.com/MervinPraison)

## Links

- [PraisonAI Documentation](https://docs.praison.ai)
- [PraisonAI Agents](https://github.com/MervinPraison/PraisonAI)
- [PyPI](https://pypi.org/project/praisonai-tools/)
- [GitHub](https://github.com/MervinPraison/PraisonAI-Tools)
- [Issues](https://github.com/MervinPraison/PraisonAI-Tools/issues)
