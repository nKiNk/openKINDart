from dataclasses import dataclass
import json


@dataclass(frozen=True)
class ToolResult:
    content: str
    is_error: bool = False

    @classmethod
    def from_data(cls, data):
        return cls(json.dumps(data, ensure_ascii=False),
                   isinstance(data, dict) and data.get('ok') is False)
