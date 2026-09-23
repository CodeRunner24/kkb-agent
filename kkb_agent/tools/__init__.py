"""The six tools of the KKB brief, as plain Python functions the engine can call.

| Brief tool            | Functions                              | Module      |
| Lakehouse Tool        | search_catalog, get_series, run_sql    | lakehouse   |
| Web Search Tool       | web_search                             | web         |
| Web URL Agent Tool    | read_url                               | web         |
| Anomali Tool          | detect_anomalies                       | analysis    |
| Change Detection Tool | detect_changes                         | analysis    |
| Causality Tool        | test_causality                         | analysis    |
"""
from kkb_agent.tools import analysis, lakehouse, web
from kkb_agent.tools.bddk_live import TOOL as BDDK_MONTHLY_TOOL
from kkb_agent.tools.base import Result, Source, Tool, ToolError, ToolOutput, Workspace

TOOLS: dict[str, Tool] = {tool.name: tool for tool in [*lakehouse.TOOLS, *web.TOOLS, *analysis.TOOLS]}
TOOLS[BDDK_MONTHLY_TOOL.name] = BDDK_MONTHLY_TOOL

# The six tools as the kick-off brief names them, in its order. Every screen shows these names (tests check that
# each function belongs to one of them); a single call is shown as "Group · function".
GROUPS = ("Lakehouse Tool", "Web Search Tool", "Web URL Agent Tool", "Anomali Tool", "Change Detection Tool",
          "Causality Tool")


def functions_of(group: str) -> list[str]:
    return [tool.name for tool in TOOLS.values() if tool.group == group]


def tool_name(function: str) -> str:
    """'read_url' -> 'Web URL Agent Tool · read_url'; a name the model made up stays as it is."""
    from kkb_agent.tools.browser import TOOLS as BROWSER_TOOLS   # iteration 8's own tools, named the same way
    tool = TOOLS.get(function) or next((t for t in BROWSER_TOOLS if t.name == function), None)
    return f"{tool.group} · {function}" if tool else function


def group_name(group: str) -> str:
    """'Web URL Agent Tool' -> 'Web URL Agent Tool (read_url, view_page, to_monthly)'."""
    functions = functions_of(group)
    return f"{group} ({', '.join(functions)})" if functions else group


VISION_TOOLS = ("view_page",)   # offered only when the user turns on visual reading


def schemas(vision: bool = False) -> list[dict]:
    return [tool.schema() for tool in TOOLS.values() if vision or tool.name not in VISION_TOOLS]


__all__ = ["GROUPS", "TOOLS", "Result", "Source", "Tool", "ToolError", "ToolOutput", "Workspace", "functions_of",
           "group_name", "schemas", "tool_name"]
