from typing import Literal

from pydantic import BaseModel, Field

TonePreset = Literal["professional", "friendly", "concise"]


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    tone_preset: TonePreset | None = None
