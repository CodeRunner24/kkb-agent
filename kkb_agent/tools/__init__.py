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
from kkb_agent.tools.base import Result, Source, Tool, ToolError, ToolOutput, Workspace

TOOLS: dict[str, Tool] = {tool.name: tool for tool in [*lakehouse.TOOLS, *web.TOOLS, *analysis.TOOLS]}


VISION_TOOLS = ("view_page",)   # offered only when the user turns on visual reading


def schemas(vision: bool = False) -> list[dict]:
    return [tool.schema() for tool in TOOLS.values() if vision or tool.name not in VISION_TOOLS]


__all__ = ["TOOLS", "Result", "Source", "Tool", "ToolError", "ToolOutput", "Workspace", "schemas"]
