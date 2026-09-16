"""One verification check: how many values were compared and how many disagreed."""
from dataclasses import asdict, dataclass, field


@dataclass
class Check:
    stage: str            # "1 Raw", "2 Raw → Bronze", ...
    name: str
    checked: int
    errors: int
    method: str
    examples: list = field(default_factory=list)   # up to 10 disagreeing rows
    review: int = 0       # not an error, but a human should look (e.g. a source revision)
    note: str = ""

    @property
    def status(self) -> str:
        if self.errors:
            return "HATA"
        return "İNCELE" if self.review else "TAMAM"

    def to_dict(self) -> dict:
        return {**asdict(self), "status": self.status}


def examples(frame, limit: int = 10) -> list[dict]:
    return frame.head(limit).astype(str).to_dict("records") if len(frame) else []
