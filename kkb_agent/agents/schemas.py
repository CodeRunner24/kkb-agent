"""Typed pieces passed between the engine steps (validated with Pydantic where the model writes them)."""
import json
import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, ValidationError

from kkb_agent.tools.base import Workspace


class PlanStep(BaseModel):
    tool: str = Field(description="Tool function name")
    goal: str = Field(description="What this step should find or compute")


class Plan(BaseModel):
    understanding: str = Field(description="The question restated: indicators, period, what is asked")
    steps: list[PlanStep] = Field(min_length=1, max_length=8)
    checks: list[str] = Field(default_factory=list, description="Pitfalls to watch (units, real vs nominal…)")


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
