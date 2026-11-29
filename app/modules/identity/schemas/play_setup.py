from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.progression.schemas.content import CharacterPreview


class PlaySetup(BaseModel):
    display_name: str
    display_name_required: bool
    character_id: str | None
    season_id: UUID | None
    season_title: str | None
    season_cast: tuple[CharacterPreview, ...]


class SavePlaySetup(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    character_id: str = Field(min_length=1, max_length=40)
    season_id: UUID | None
    display_name: str | None = Field(default=None, min_length=2, max_length=40)
