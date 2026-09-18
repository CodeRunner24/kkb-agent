"""Typed pieces passed between the engine steps (validated with Pydantic where the model writes them)."""
import json
import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, ValidationError, field_validator

from kkb_agent.tools.base import Workspace


SOURCES = ("lakehouse", "web", "analysis", "combine")


class PlanStep(BaseModel):
    tool: str = Field(description="Tool function name")
    goal: str = Field(description="What this step should find or compute")
    source: str | None = Field(None, description="Where this step's numbers come from: lakehouse, web, analysis "
                                                 "(computed from earlier results) or combine (joins web and lakehouse)")

    @field_validator("source", mode="before")
    @classmethod
    def known_source(cls, value):
        text = str(value or "").strip().lower()
        return text if text in SOURCES else None


class Plan(BaseModel):
    understanding: str = Field(description="The question restated as a standalone request: indicators, period, "
                                           "which earlier table it builds on, what is asked")
    steps: list[PlanStep] = Field(min_length=1, max_length=8)
    checks: list[str] = Field(default_factory=list, description="Pitfalls to watch (units, real vs nominal…)")
    output: str | None = Field(None, description="What the answer should lead with: text, table, chart or both")
    start: str | None = Field(None, description="First month the question asks about (YYYY-MM), if it names a period")
    end: str | None = Field(None, description="Last month the question asks about (YYYY-MM), if it names a period")

    @field_validator("start", "end", mode="before")
    @classmethod
    def month_or_none(cls, value):
        match = re.match(r"^\s*(\d{4})-(\d{2})", str(value or ""))
        return f"{match.group(1)}-{match.group(2)}" if match else None


class ClaimCheck(BaseModel):
    claim: str
    supported: bool
    evidence: str = ""
    problem: str = ""


class Review(BaseModel):
    claims: list[ClaimCheck] = Field(default_factory=list)

    @property
    def unsupported(self) -> list[ClaimCheck]:
        return [c for c in self.claims if not c.supported]


@dataclass
class NumberCheck:
    text: str
    value: float
    verified: bool
    result_id: str | None = None
    cited_match: bool = False   # found in the result the answer cites on that line
    derived: bool = False       # result of an inline calculation that code re-executed


@dataclass
class Event:
    kind: str       # plan | llm | tool | answer | review | revision | error
    title: str
    detail: str = ""
    seconds: float = 0.0


@dataclass
class Iteration:
    number: int
    name: str
    description: str
    plan: bool
    verify: bool
    meta_thinking: bool   # thinking always on for planning and review
    tools: bool = True    # False: iteration 0, the model alone (baseline)
    fast: bool = False    # True: the fast mode (engine.FAST_*): catalog searched by code, fewer tools and rounds


@dataclass
class RunResult:
    question: str
    iteration: Iteration
    thinking: bool
    workspace: Workspace = field(default_factory=Workspace)
    plan: Plan | None = None
    answer: str = ""
    draft_answer: str | None = None
    number_checks: list[NumberCheck] = field(default_factory=list)
    review: Review | None = None
    events: list[Event] = field(default_factory=list)
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0
    error: str | None = None
    context: str = ""                 # what was remembered from earlier turns
    output_intent: str = "text"       # text | table | chart | both
    main_result_id: str | None = None  # the table that answers the question
    chart: dict | None = None         # spec for the main table (kkb_agent.agents.output.chart_spec)
    table_id: str | None = None       # T# under which the main table was remembered
    known_numbers: list[float] = field(default_factory=list)  # numbers verified in earlier turns
    sources_check: object | None = None  # kkb_agent.agents.hybrid.SourcesCheck
    vision: bool = False               # visual page reading (view_page) offered to the model
    execution: dict = field(default_factory=dict)  # isolated experiment decisions/settings

    @property
    def main_result(self):
        return next((r for r in self.workspace.results if r.id == self.main_result_id), None)

    @property
    def verified_ratio(self) -> float | None:
        return (sum(c.verified for c in self.number_checks) / len(self.number_checks)) if self.number_checks else None

    @property
    def tools_used(self) -> list[str]:
        return [r.tool for r in self.workspace.results]

    def track(self, reply) -> None:
        self.llm_calls += 1
        self.prompt_tokens += reply.prompt_tokens
        self.completion_tokens += reply.completion_tokens


def parse_model_json(text: str, model: type[BaseModel]) -> BaseModel:
    """The first JSON object in the text (models sometimes wrap it in prose or code fences)."""
    match = re.search(r"\{.*\}", text or "", flags=re.DOTALL)
    if not match:
        raise ValueError("Yanıtta JSON nesnesi yok")
    try:
        return model.model_validate(json.loads(match.group(0)))
    except (json.JSONDecodeError, ValidationError) as error:
        raise ValueError(f"JSON geçersiz: {str(error)[:300]}") from None
