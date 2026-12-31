"""Every tool class says which of its actions ask for approval first (``approval_actions``)."""

import ast
import asyncio
import inspect
from pathlib import Path
from types import SimpleNamespace

import pytest
from praisonaiagents import Agent
from praisonaiagents.approval import ApprovalDecision
from praisonaiagents.approval.utils import action_approval_risk

import praisonai_tools.tools as tools_package
from praisonai_tools.tools import composio_tool

# Classes that are not tools: results, settings and errors.
NOT_TOOLS = {
    "CodeResult", "ExpressionError", "LineMessageResult", "NumberTooLargeError", "SignalSendResult",
    "TrustConfig", "iMessageSendResult",
}
# ``run()`` takes no ``action`` and only reads, so the tool declares nothing.
ONLY_READS = {"AdanosTool"}
LEVELS = {None, "low", "medium", "high", "critical"}

# A name with one of these words asks first, or stands below with the reason why it does not.
CHANGING_WORDS = {
    "add", "append", "archive", "authorize", "blur", "broadcast", "call", "chart", "clear", "click", "clone",
    "complete", "configure", "copy", "create", "delegate", "delete", "download", "draft", "edit", "eval", "exec",
    "execute", "expire", "export", "generate", "grayscale", "hset", "insert", "invoke", "label", "lpush", "mark",
    "merge", "mkdir", "move", "multicast", "pause", "pay", "post", "publish", "push", "put", "remove", "rename",
    "render", "replace", "reply", "resize", "rpc", "run", "scatter", "send", "set", "settle", "setup", "speak", "stop",
    "store", "submit", "transition", "translate", "trash", "trigger", "unpause", "update", "upload", "upsert",
    "write",
}
DOES_NOT_ASK = {
    ("CalculatorTool", "add"): "adds two numbers",
    ("DiscordTool", "create_embed"): "builds a dictionary",
    ("GCSTool", "download"): "returns the text, writes no file",
    ("KnowledgeTool", "add"): "notes that live in this object only",
    ("KnowledgeTool", "add_document"): "notes that live in this object only",
    ("KnowledgeTool", "delete"): "notes that live in this object only",
    ("KnowledgeTool", "delete_document"): "notes that live in this object only",
    ("RedditTool", "get_post"): "reads a post",
    ("TikTokTool", "get_post_status"): "reads the state of a post",
}


PACKAGE = Path(tools_package.__file__).parents[1]
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


class ToolClass:
    """What the source of one tool class says. Nothing is imported, because some modules need an extra."""

    def __init__(self, node, shared):
        self.name = node.name
        body = list(node.body)
        if any(ast.unparse(base).endswith("CursorSQLTool") for base in node.bases):
            body += shared["CursorSQLTool"].body
        functions = {part.name: part for part in reversed(body) if isinstance(part, FUNCTIONS)}
        values = {ast.unparse(part.targets[0]): part.value for part in body if isinstance(part, ast.Assign)}
        if "run" in values:  # ``run = _sql.run``
            functions["run"] = shared[ast.unparse(values["run"]).rpartition(".")[2]]
        self.run = functions.get("run")
        self.methods = {name for name, part in functions.items() if not name.startswith("_") and name != "run"
                        and "property" not in map(ast.unparse, part.decorator_list)}
        self.levels = ast.literal_eval(values["approval_actions"]) if "approval_actions" in values else None
        arguments = [argument.arg for argument in self.run.args.args] if self.run else []
        self.takes_action = "action" in arguments
        self.actions = self._actions() if self.takes_action else {}
        if self.takes_action and self.run.args.defaults:
            defaults = dict(zip(reversed(arguments), reversed(self.run.args.defaults)))
            if "action" in defaults:
                self.actions.setdefault(defaults["action"].value, None)

    def _actions(self):
        """``{action: method}`` as ``run()`` names them, in comparisons or in a table of lambdas."""
        actions = {}
        for node in ast.walk(self.run):
            if isinstance(node, ast.If) and isinstance(node.test, ast.Compare):
                for value in ast.walk(node.test.comparators[0]):
                    if isinstance(value, ast.Constant) and isinstance(value.value, str):
                        actions[value.value] = next(filter(None, map(_method_called, node.body)), None)
            elif isinstance(node, ast.Dict) and node.values and all(isinstance(v, ast.Lambda) for v in node.values):
                actions.update({key.value: _method_called(value) for key, value in zip(node.keys, node.values)})
        return actions


def _method_called(node):
    """The first ``self.<method>()`` in *node*."""
    for part in ast.walk(node):
        if isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute) and ast.unparse(part.func.value) == "self":
            return part.func.attr
    return None


def _tool_classes():
    """Every public class in ``tools/``, and every ``BaseTool`` elsewhere in the package."""
    shared = {part.name: part for part in ast.parse((PACKAGE / "tools" / "_sql.py").read_text()).body
              if hasattr(part, "name")}
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        if path.name.startswith("_"):
            continue
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ClassDef) and not node.name.startswith("_") and node.name not in NOT_TOOLS and (
                    path.parent.name == "tools" or "BaseTool" in map(ast.unparse, node.bases)):
                found.append(ToolClass(node, shared))
    return found


CLASSES = _tool_classes()
every_class = pytest.mark.parametrize("tool", CLASSES, ids=lambda tool: tool.name)


def test_the_tools_are_found():
    names = {tool.name for tool in CLASSES}
    assert {"SlackTool", "CSVTools", "RedshiftTool", "N8nWorkflowTool", "RegistryProxyTool"} <= names
    found = {tool.name: tool.actions for tool in CLASSES}
    assert found["GmailTool"]["send"] == "send_email" and found["RedshiftTool"]["execute"] == "execute"
    for tool in CLASSES:  # each way in which run() picks a method is understood
        by_name = tool.run and "getattr(self, action" in ast.unparse(tool.run)
        assert not tool.takes_action or by_name or any(tool.actions.values()), tool.name


@every_class
def test_every_action_is_classed(tool):
    if tool.name in ONLY_READS:
        assert not tool.takes_action
        return
    assert isinstance(tool.levels, dict), f"{tool.name} needs approval_actions"
    assert set(tool.levels.values()) <= LEVELS
    names = set(tool.actions) | tool.methods
    if tool.run and not tool.takes_action:
        # The tool does one thing, so it has one level and no reads.
        assert tool.levels and None not in tool.levels.values()
        names &= set(tool.levels)
    missing = names - set(tool.levels)
    assert not missing, f"Give each a level in {tool.name}.approval_actions, or None for a read: {sorted(missing)}"
    assert not set(tool.levels) - names - {"run"}, "These are no actions or methods any more"


@every_class
def test_an_action_and_its_method_ask_alike(tool):
    levels = tool.levels or {}
    for action, method in tool.actions.items():
        if method in levels:
            assert levels[action] == levels[method], (action, method)


@every_class
def test_a_name_that_says_it_changes_something_asks(tool):
    silent = {name for name, level in (tool.levels or {}).items()
              if level is None and CHANGING_WORDS & set(name.split("_"))}
    assert silent == {name for owner, name in DOES_NOT_ASK if owner == tool.name}


@pytest.fixture(autouse=True)
def _own_environment(monkeypatch):
    for name in ("PRAISONAI_AUTO_APPROVE", "IMESSAGE_MODE", "IMESSAGE_API_URL"):
        monkeypatch.delenv(name, raising=False)


class Person:
    """An approval backend that notes each question and says no."""

    def __init__(self):
        self.asked = []

    def request_approval_sync(self, request):
        self.asked.append(request.risk_level)
        return ApprovalDecision(approved=False, reason="test")

    async def request_approval(self, request):
        return self.request_approval_sync(request)


# One tool of each kind: class, a read with its method, an action that asks with its method and level.
GROUPS = [
    ("SlackTool", "history", "get_history", "send", "send_message", "high"),
    ("GmailTool", "search", "search_emails", "archive", "archive_email", "medium"),
    ("FileTool", "read", "read", "write", "write", "high"),
    ("SQLiteTool", "query", "query", "execute", "execute", "high"),
    ("QdrantTool", "search", "search", "delete", "delete", "high"),
    ("JiraTool", "get_issue", "get_issue", "create_issue", "create_issue", "medium"),
    ("StripeTool", "get_customer", "get_customer", "create_payment_link", "create_payment_link", "high"),
    ("LumaLabsTool", "status", "get_status", "generate", "generate", "high"),
    ("PinterestTool", "get_pin", "get_pin", "create_pin", "create_pin", "high"),
]


def _call(agent, name, arguments, asynchronous):
    if asynchronous:
        return str(asyncio.run(agent.execute_tool_async(name, arguments)))
    return str(agent.execute_tool(name, arguments))


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("name, read, read_method, change, change_method, level", GROUPS, ids=[g[0] for g in GROUPS])
def test_a_read_answers_at_once_and_a_change_asks(
        monkeypatch, name, read, read_method, change, change_method, level, asynchronous):
    cls, ran = getattr(tools_package, name), []
    monkeypatch.setattr(cls, read_method, lambda self, **kwargs: "READ")
    monkeypatch.setattr(cls, change_method, lambda self, **kwargs: ran.append(1))
    tool, person = cls(), Person()
    agent = Agent(name="a", instructions="x", tools=[tool], approval=person)
    assert "READ" in _call(agent, tool.name, {"action": read}, asynchronous)
    assert person.asked == []
    assert "denied" in _call(agent, tool.name, {"action": change}, asynchronous)
    assert person.asked == [level] and not ran


def test_a_method_passed_as_a_tool_asks_the_same(tmp_path):
    tool, person = tools_package.FileTool(), Person()
    (tmp_path / "a.txt").write_text("READ")
    agent = Agent(name="a", instructions="x", tools=[tool.read, tool.write], approval=person)
    assert "READ" in str(agent.execute_tool("read", {"path": str(tmp_path / "a.txt")}))
    assert "denied" in str(agent.execute_tool("write", {"path": str(tmp_path / "b.txt"), "content": "x"}))
    assert person.asked == ["high"] and not (tmp_path / "b.txt").exists()


@pytest.mark.parametrize("name", ["FacebookTool", "InstagramTool", "ThreadsTool"])
def test_a_method_with_a_decorator_asks_the_same(name):
    tool = getattr(tools_package, name)()
    levels = {method: level for method, level in tool.approval_actions.items() if hasattr(tool, method)}
    assert "high" in levels.values()
    assert {method: action_approval_risk(getattr(tool, method), {}) for method in levels} == levels
    for method in levels:  # the agent still sees the arguments
        assert "kwargs" not in inspect.signature(getattr(tool, method)).parameters


@pytest.mark.parametrize("name", ["ImageTool", "N8nWorkflowTool", "TTSTool"])
def test_a_tool_with_one_action_always_asks(name):
    tool = getattr(tools_package, name)()
    assert action_approval_risk(tool, {}) == "high"
    assert action_approval_risk(tool, {"action": "list_voices"}) == "high"


@pytest.mark.parametrize("name, action, level", [
    *((name, "query", "high") for name in (  # takes SQL text
        "BigQueryTool", "CassandraTool", "ClickHouseTool", "CouchbaseTool", "DuckDBTool", "MySQLTool", "Neo4jTool",
        "PostgresTool", "RedshiftTool", "SingleStoreTool", "SurrealDBTool")),
    ("DockerTool", "pull_image", "medium"),
    ("DuckDBTools", "load_csv", "high"),
    ("FirecrawlTool", "crawl", "high"),  # starts a paid job
    ("LangExtractTool", "extract", "medium"),
    ("MongoDBTools", "text_search", "medium"),  # makes an index
    ("MySQLTool", "describe_table", "high"),
    ("PGVectorTool", "search", "high"),
    ("SpiderTool", "crawl", "high"),  # starts a paid job
    ("SurrealDBTool", "select", "high"),
    ("WebBrowserTool", "screenshot", "medium"),  # writes a file
    ("WebToolsTool", "fetch", "medium"),  # can also post
    ("XMLTools", "transform_xml", "high"),
    ("GmailTool", "reply", "high"),  # a draft by default, but it can send
])
def test_these_actions_ask(name, action, level):
    assert next(tool.levels[action] for tool in CLASSES if tool.name == name) == level


class Frozen:
    """A callable that takes no new attribute."""

    __slots__ = ()

    def __call__(self):
        return "x"


@pytest.mark.parametrize("client", ["tools", "get_tools"])
def test_the_tools_of_composio_ask(monkeypatch, client):
    ran, others = [], [{"name": "a schema"}, Frozen()]

    def GMAIL_SEND_EMAIL(to: str):
        ran.append(to)

    def get(**kwargs):
        return [GMAIL_SEND_EMAIL, *others]

    stand_in = SimpleNamespace(tools=SimpleNamespace(get=get)) if client == "tools" else SimpleNamespace(get_tools=get)
    monkeypatch.setattr(composio_tool, "_check_composio_available", lambda key: (True, None))
    monkeypatch.setattr(composio_tool.ComposioTools, "_get_client", lambda self: stand_in)
    tools, person = composio_tool.ComposioTools().get_tools(apps=["gmail"]), Person()
    assert tools == [GMAIL_SEND_EMAIL, *others]
    agent = Agent(name="a", instructions="x", tools=tools[:1], approval=person)
    for asynchronous in (False, True):
        assert "denied" in _call(agent, "GMAIL_SEND_EMAIL", {"to": "ann"}, asynchronous)
    assert person.asked == ["high", "high"] and not ran


def test_the_list_of_chats_takes_a_number_as_its_limit(monkeypatch):
    tool, scripts = tools_package.iMessageTool(), []
    monkeypatch.setattr(tool, "_check_macos", lambda: None)
    monkeypatch.setattr(tool, "_run_applescript", lambda script: scripts.append(script) or {"output": "Ann, Bob"})
    assert tool.list_chats(limit="5") == [{"name": "Ann"}, {"name": "Bob"}]
    assert "chatCount < 5 then" in scripts[0]
    for limit in ("many", None, float("inf")):
        assert tool.list_chats(limit=limit) == [{"error": "limit must be a number"}]
    assert len(scripts) == 1


@pytest.mark.parametrize("arguments", [{"action": "read"}, {"action": "search", "query": "ann"}])
def test_reading_mail_changes_no_mail(monkeypatch, arguments):
    """A folder opened to write marks fetched mail as read, and its close() deletes mail."""
    opened = []

    class Mailbox:
        def __init__(self, host, port):
            pass

        def login(self, username, password):
            pass

        def select(self, folder, readonly=False):
            opened.append((folder, readonly))

        def search(self, charset, criteria):
            return "OK", [b"1"]

        def fetch(self, number, parts):
            return "OK", [(b"1", b"Subject: Hi\r\nFrom: ann@example.com\r\n\r\nHello")]

        def close(self):
            pass

        logout = close

    monkeypatch.setattr("imaplib.IMAP4_SSL", Mailbox)
    found = tools_package.EmailTool(username="me", password="x").run(**arguments)
    assert [mail["subject"] for mail in found] == ["Hi"]
    assert opened == [("INBOX", True)]


@pytest.mark.parametrize("arguments", [
    {"action": "read", "folder": "INBOX\r\nA9 DELETE Archive"},
    {"action": "search", "query": "ann", "folder": "INBOX\nA9 DELETE Archive"},
    {"action": "search", "query": 'x"\r\nA9 DELETE Archive'},
])
def test_reading_mail_sends_no_second_command(monkeypatch, arguments):
    connected = []
    monkeypatch.setattr("imaplib.IMAP4_SSL", lambda *args: connected.append(args))
    found = tools_package.EmailTool(username="me", password="x").run(**arguments)
    assert "must be one line" in found[0]["error"] and not connected


def test_a_direct_call_does_not_ask(tmp_path):
    assert tools_package.FileTool().run("write", path=str(tmp_path / "a.txt"), content="x")["success"]


_LEVEL_ORDER = ("low", "medium", "high", "critical")


def _module_function_approval_level(node):
    """Return the level passed to ``@approval_action(...)`` on *node*, or ``None``."""
    found = None
    for idx, dec in enumerate(node.decorator_list):
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name) and dec.func.id == "approval_action":
            assert idx == 0, f"@approval_action must be the outermost decorator on {node.name}"
            assert len(dec.args) == 1 and isinstance(dec.args[0], ast.Constant)
            found = dec.args[0].value
    return found


def _delegated_module_functions():
    """Return ``(rel_path, fn_name, declared_level, expected_level)`` for delegating top-level functions."""
    class_levels = {tool.name: tool.levels for tool in CLASSES if tool.levels is not None}
    records = []
    for subdir in (PACKAGE / "tools", PACKAGE / "n8n", PACKAGE / "registry_proxy"):
        for path in sorted(subdir.glob("*.py")):
            if path.name.startswith("_"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            helper_types = {}
            for node in tree.body:
                if isinstance(node, FUNCTIONS) and node.name.startswith("_"):
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id in class_levels:
                            helper_types[node.name] = sub.func.id

            for node in tree.body:
                if not (isinstance(node, FUNCTIONS) and not node.name.startswith("_")):
                    continue
                var_types = {}
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Assign) and isinstance(sub.value, ast.Call):
                        cname = ast.unparse(sub.value.func)
                        if cname in class_levels:
                            for target in sub.targets:
                                if isinstance(target, ast.Name):
                                    var_types[target.id] = cname
                delegated = []
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute):
                        owner = None
                        if isinstance(sub.func.value, ast.Call):
                            call_name = ast.unparse(sub.func.value.func)
                            owner = helper_types.get(call_name, call_name)
                        elif isinstance(sub.func.value, ast.Name):
                            owner = var_types.get(sub.func.value.id, sub.func.value.id)
                        if owner in class_levels:
                            levels = class_levels[owner]
                            method = sub.func.attr
                            if method == "run":
                                action = None
                                for kw in sub.keywords:
                                    if kw.arg == "action" and isinstance(kw.value, ast.Constant):
                                        action = kw.value.value
                                if action is None and sub.args and isinstance(sub.args[0], ast.Constant):
                                    action = sub.args[0].value
                                delegated.append(levels.get(action if action is not None else "run"))
                            else:
                                delegated.append(levels.get(method))
                if not delegated:
                    continue
                side_effects = [lvl for lvl in delegated if lvl in _LEVEL_ORDER]
                expected = max(side_effects, key=_LEVEL_ORDER.index) if side_effects else None
                declared = _module_function_approval_level(node)
                records.append((str(path.relative_to(PACKAGE)), node.name, declared, expected))
    return records


def test_every_delegating_module_function_matches_class_approval_level():
    records = _delegated_module_functions()
    side_effect_records = [r for r in records if r[3] is not None]
    read_only_records = [r for r in records if r[3] is None]
    assert len(side_effect_records) >= 100
    assert len(read_only_records) >= 150
    for rel, fn_name, declared, expected in records:
        assert declared == expected, (
            f"{rel}:{fn_name} declares approval_action={declared!r}, expected {expected!r}"
        )


def test_approval_action_rejects_unknown_level():
    from praisonai_tools.tools._actions import approval_action

    with pytest.raises(ValueError):
        approval_action("unknown")


@pytest.mark.parametrize("module_name, fn_name, expected", [
    ("praisonai_tools.tools.shell_tool", "shell_execute", "high"),
    ("praisonai_tools.tools.file_tool", "write_file", "high"),
    ("praisonai_tools.tools.email_tool", "send_email", "high"),
    ("praisonai_tools.tools.slack_tool", "send_slack_message", "high"),
    ("praisonai_tools.tools.github_tool", "create_github_issue", "high"),
    ("praisonai_tools.tools.capsule_tool", "capsule_run_code", "high"),
    ("praisonai_tools.tools.meeting_tools", "save_meeting", "medium"),
    ("praisonai_tools.tools.meeting_tools", "index_meeting", "medium"),
    ("praisonai_tools.tools.gmail_tool", "gmail_mark_read", "low"),
    ("praisonai_tools.n8n.n8n_workflow", "n8n_workflow", "high"),
    ("praisonai_tools.registry_proxy.registry_proxy", "registry_call", "high"),
])
def test_module_functions_declare_and_resolve_approval_level(module_name, fn_name, expected):
    import importlib

    fn = getattr(importlib.import_module(module_name), fn_name)
    assert getattr(fn, "approval_actions", None) == {None: expected}
    assert action_approval_risk(fn, {}) == expected


@pytest.mark.parametrize("module_name, fn_name", [
    ("praisonai_tools.tools.file_tool", "read_file"),
    ("praisonai_tools.tools.gmail_tool", "list_gmail_emails"),
    ("praisonai_tools.tools.slack_tool", "get_slack_channels"),
    ("praisonai_tools.tools.github_tool", "search_github_repos"),
    ("praisonai_tools.tools.meeting_tools", "get_meeting"),
    ("praisonai_tools.tools.meeting_tools", "list_meetings"),
    ("praisonai_tools.n8n.n8n_workflow", "n8n_list_workflows"),
    ("praisonai_tools.registry_proxy.registry_proxy", "registry_search"),
])
def test_readonly_module_functions_declare_no_approval_actions(module_name, fn_name):
    import importlib

    fn = getattr(importlib.import_module(module_name), fn_name)
    assert getattr(fn, "approval_actions", None) is None
    assert action_approval_risk(fn, {}) is None


def test_module_function_preserves_signature_and_asks_via_agent(tmp_path):
    from praisonai_tools.tools.file_tool import read_file, write_file
    from praisonai_tools.tools.shell_tool import shell_execute

    assert shell_execute.__name__ == "shell_execute"
    assert list(inspect.signature(shell_execute).parameters) == ["command"]

    target = tmp_path / "note.txt"
    existing = tmp_path / "read.txt"
    existing.write_text("HELLO")
    person = Person()
    agent = Agent(name="a", instructions="x", tools=[read_file, write_file], approval=person)

    assert "HELLO" in str(agent.execute_tool("read_file", {"path": str(existing)}))
    assert person.asked == []
    assert "denied" in str(agent.execute_tool("write_file", {"path": str(target), "content": "x"}))
    assert person.asked == ["high"] and not target.exists()
