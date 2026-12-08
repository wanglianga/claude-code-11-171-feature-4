"""Pydantic 请求/响应模式。"""
from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    token: str
    user: "UserOut"


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str
    is_platform_admin: bool


class CommunityOut(BaseModel):
    id: int
    slug: str
    name: str
    description: str
    rules: str
    owner_id: int
    is_private: bool
    created_day: int
    my_membership: dict | None = None
    my_role: str | None = None


class ApplyIn(BaseModel):
    reason: str | None = None


class MembershipDecisionIn(BaseModel):
    user_id: int
    approve: bool
    reason: str | None = None


class ModeratorIn(BaseModel):
    user_id: int
    make_mod: bool


class RemoveMembershipIn(BaseModel):
    user_id: int
    reason: str = Field(min_length=2)


class PostCreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    body: str = Field(min_length=1)
    community_ids: list[int] = Field(min_length=1)
    author_note: str | None = None


class ShareExistingIn(BaseModel):
    community_id: int


class RevisionIn(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    body: str = Field(min_length=1)
    author_note: str | None = None
    supersedes_error: bool = False
    error_notice_text: str | None = None


class ReviewIn(BaseModel):
    approve: bool
    reason: str | None = None


class WithdrawIn(BaseModel):
    reason: str | None = None


class DeletePostIn(BaseModel):
    reason: str = Field(min_length=2)


class ReplyIn(BaseModel):
    body: str = Field(min_length=1)
    source_reply_id: int | None = None


class ReplyRemoveIn(BaseModel):
    reason: str = Field(min_length=2)


class ReportIn(BaseModel):
    target_type: str = Field(pattern="^(share|reply)$")
    target_id: int
    reason: str = Field(min_length=2)
    detail: str | None = None


class ReportResolveIn(BaseModel):
    outcome: str = Field(pattern="^(resolved|dismissed)$")
    mod_note: str = Field(min_length=2)


class SearchIn(BaseModel):
    keyword: str = Field(min_length=1)


class DayAdvanceIn(BaseModel):
    days: int = Field(default=1, ge=1, le=30)


class ConsoleRevokeIn(BaseModel):
    reason: str | None = None


TokenOut.model_rebuild()
