from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class FinalsStanding(BaseModel):
    player_id: UUID
    display_name: str
    played: int
    # 1 is winning every finals match, 0 is never escaping.
    average: float
    firsts: int
    # False until the player has played enough finals matches.
    ranked: bool
    champion: bool


class FinalsView(BaseModel):
    title: str
    opens_at: datetime
    closes_at: datetime
    open: bool
    online_points: int
    online_target: int
    chapters_cleared: int
    chapters_total: int
    qualified: bool
    min_matches: int
    standings: list[FinalsStanding]


class Champion(BaseModel):
    season_id: UUID
    title: str
    player_id: UUID
    display_name: str
