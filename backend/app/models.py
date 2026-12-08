"""ORM 模型：所有时间字段均为逻辑日历日（Integer），不使用真实时间戳。"""
from sqlalchemy import (
    Integer, String, Text, Boolean, ForeignKey, UniqueConstraint, JSON,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import Optional, Any
from .database import Base


# ---- 枚举常量（字符串存储，便于 SQLite 与审计阅读） ----
MEMBERSHIP_PENDING = "pending"
MEMBERSHIP_APPROVED = "approved"
MEMBERSHIP_REJECTED = "rejected"
MEMBERSHIP_REMOVED = "removed"

ROLE_MEMBER = "member"
ROLE_MODERATOR = "moderator"

POST_ACTIVE = "active"
POST_DELETED = "deleted"

SHARE_PENDING = "pending"          # 本区尚未批准任何版本
SHARE_ACTIVE = "active"            # 已有批准版本，本区公开
SHARE_WITHDRAWN = "withdrawn"      # 作者撤回本区分享
SHARE_SUSPENDED = "suspended"      # 成员资格被撤，版务停用
SHARE_SOURCE_DELETED = "source_deleted"  # 来源共享稿被作者删除

REVIEW_PENDING = "pending"
REVIEW_APPROVED = "approved"
REVIEW_REJECTED = "rejected"
REVIEW_SUPERSEDED = "superseded"    # 作者又提交新版本，旧待审项作废
REVIEW_CANCELLED = "cancelled"      # 分享撤回/资格移除/源稿删除

REPLY_ACTIVE = "active"
REPLY_WITHDRAWN = "withdrawn"
REPLY_REMOVED = "removed"

REPORT_OPEN = "open"
REPORT_RESOLVED = "resolved"
REPORT_DISMISSED = "dismissed"


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(64))
    password_hash: Mapped[str] = mapped_column(String(256))
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False)


class Community(Base):
    __tablename__ = "communities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    # 本社区明示审核规则，审核页原样展示
    rules: Mapped[str] = mapped_column(Text, default="")
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    is_private: Mapped[bool] = mapped_column(Boolean, default=False)
    created_day: Mapped[int] = mapped_column(Integer)


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("community_id", "user_id", name="uq_membership"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    community_id: Mapped[int] = mapped_column(ForeignKey("communities.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(16), default=ROLE_MEMBER)
    status: Mapped[str] = mapped_column(String(16), default=MEMBERSHIP_PENDING, index=True)
    applied_day: Mapped[int] = mapped_column(Integer)
    decided_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    decided_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    decision_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class AppState(Base):
    """单行表，保存逻辑日历当前日。"""
    __tablename__ = "app_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    current_day: Mapped[int] = mapped_column(Integer, default=1)


class AuthToken(Base):
    __tablename__ = "auth_tokens"
    token: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_day: Mapped[int] = mapped_column(Integer)


class Post(Base):
    """共享稿（作者正文的唯一来源，多个社区分享同一份正文）。"""
    __tablename__ = "posts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(256))
    created_day: Mapped[int] = mapped_column(Integer)
    source_status: Mapped[str] = mapped_column(String(16), default=POST_ACTIVE, index=True)
    deleted_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    delete_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # 已确认旧稿有误时的“待更正”状态：对所有尚未批到修复版本的社区立即生效
    error_notice_active: Mapped[bool] = mapped_column(Boolean, default=False)
    error_notice_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_notice_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    fix_version_id: Mapped[Optional[int]] = mapped_column(ForeignKey("post_versions.id"), nullable=True)

    versions: Mapped[list["PostVersion"]] = relationship(
        back_populates="post", order_by="PostVersion.version_no",
        foreign_keys="PostVersion.post_id",
    )
    shares: Mapped[list["Share"]] = relationship(back_populates="post")


class PostVersion(Base):
    """共享稿的一次成稿（commit）。作者只改这一份，各社区分别审批。"""
    __tablename__ = "post_versions"
    __table_args__ = (UniqueConstraint("post_id", "version_no", name="uq_version_no"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(256))
    body: Mapped[str] = mapped_column(Text)
    author_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 本版本声明修复已确认错误（触发待更正说明）
    supersedes_error: Mapped[bool] = mapped_column(Boolean, default=False)
    created_day: Mapped[int] = mapped_column(Integer)

    post: Mapped[Post] = relationship(back_populates="versions",
                                      foreign_keys=[post_id])


class Share(Base):
    """共享稿在某一社区的分区分享记录，各保本区讨论与审批。"""
    __tablename__ = "shares"
    __table_args__ = (UniqueConstraint("post_id", "community_id", name="uq_share"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id"), index=True)
    community_id: Mapped[int] = mapped_column(ForeignKey("communities.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default=SHARE_PENDING, index=True)
    created_day: Mapped[int] = mapped_column(Integer)
    status_day: Mapped[int] = mapped_column(Integer)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    post: Mapped[Post] = relationship(back_populates="shares")
    review_items: Mapped[list["ReviewItem"]] = relationship(
        back_populates="share", order_by="ReviewItem.id"
    )


class ReviewItem(Base):
    """逐区、逐版本审批项。snapshot 字段固定提交时实际文本，审批以该文本为准。"""
    __tablename__ = "review_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    share_id: Mapped[int] = mapped_column(ForeignKey("shares.id"), index=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id"), index=True)
    community_id: Mapped[int] = mapped_column(ForeignKey("communities.id"), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("post_versions.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default=REVIEW_PENDING, index=True)
    submitted_day: Mapped[int] = mapped_column(Integer)
    decided_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    decided_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    snapshot_title: Mapped[str] = mapped_column(String(256))
    snapshot_body: Mapped[str] = mapped_column(Text)

    share: Mapped[Share] = relationship(back_populates="review_items")


class Reply(Base):
    """分区讨论回复，只在所属社区可见。"""
    __tablename__ = "replies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    share_id: Mapped[int] = mapped_column(ForeignKey("shares.id"), index=True)
    community_id: Mapped[int] = mapped_column(ForeignKey("communities.id"), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    body: Mapped[str] = mapped_column(Text)
    created_day: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default=REPLY_ACTIVE, index=True)
    status_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    quote: Mapped[Optional["ReplyQuote"]] = relationship(
        back_populates="reply", uselist=False, cascade="all, delete-orphan",
        foreign_keys="ReplyQuote.reply_id",
    )


class ReplyQuote(Base):
    """对某条回复的引用。读取时按当前读者对来源社区的权限决定是否给正文。"""
    __tablename__ = "reply_quotes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    reply_id: Mapped[int] = mapped_column(ForeignKey("replies.id"), unique=True)
    source_reply_id: Mapped[int] = mapped_column(ForeignKey("replies.id"), index=True)
    source_community_id: Mapped[int] = mapped_column(ForeignKey("communities.id"))
    snapshot_body: Mapped[str] = mapped_column(Text)
    snapshot_author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_day: Mapped[int] = mapped_column(Integer)

    reply: Mapped[Reply] = relationship(back_populates="quote",
                                        foreign_keys=[reply_id])


class Report(Base):
    """举报。原因与举报人仅本社区必要版务可见。"""
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    community_id: Mapped[int] = mapped_column(ForeignKey("communities.id"), index=True)
    reporter_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    target_type: Mapped[str] = mapped_column(String(16))   # share / reply
    target_id: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(256))
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_day: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default=REPORT_OPEN, index=True)
    handled_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    handled_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    mod_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class Notification(Base):
    """按用户私有通知；只可能来自该用户有权限的社区或其本人内容。"""
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    community_id: Mapped[Optional[int]] = mapped_column(ForeignKey("communities.id"), nullable=True)
    type: Mapped[str] = mapped_column(String(48))
    text: Mapped[str] = mapped_column(Text)
    ref_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    ref_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_day: Mapped[int] = mapped_column(Integer)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)


class AuditEvent(Base):
    """通用版务/系统审计，保证作者承诺、审核理由与处置均可追查。"""
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    community_id: Mapped[Optional[int]] = mapped_column(ForeignKey("communities.id"), nullable=True, index=True)
    actor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    day: Mapped[int] = mapped_column(Integer, index=True)
    post_id: Mapped[Optional[int]] = mapped_column(ForeignKey("posts.id"), nullable=True)
    share_id: Mapped[Optional[int]] = mapped_column(ForeignKey("shares.id"), nullable=True)


class ReadEvent(Base):
    """普通成员实际读取记录：读到的是哪个分享的哪个批准版本。"""
    __tablename__ = "read_events"
    __table_args__ = (UniqueConstraint("user_id", "share_id", "version_id", name="uq_read"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    share_id: Mapped[int] = mapped_column(ForeignKey("shares.id"), index=True)
    version_id: Mapped[Optional[int]] = mapped_column(ForeignKey("post_versions.id"), nullable=True)
    day: Mapped[int] = mapped_column(Integer)


class PostingRestriction(Base):
    """171-4 复核台：按社区对某作者生效的、相互独立的投稿限制（如甲区 P、Q，乙区 R）。

    每条限制对应一份“裁定原文”资产（original_key 指向 c1/c2 全文）。
    撤销只改变本条状态，绝不影响同区其他限制或其他社区的限制；
    投稿闸门实时汇总该作者在当前社区的全部 active 限制，不允许因前端少加载而跳过判断。
    """
    __tablename__ = "posting_restrictions"
    __table_args__ = (
        UniqueConstraint("community_id", "user_id", "code", name="uq_restriction_code"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    community_id: Mapped[int] = mapped_column(ForeignKey("communities.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    # 限制代号：甲区 P / Q，乙区 R（同一社区内彼此独立）
    code: Mapped[str] = mapped_column(String(16))
    # 关联裁定编号，如 Q-17、R-24、P-09
    ruling_no: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(256))
    # 紧凑的关键裁定条款（复核台列表/投稿拒绝原因直接使用，不需要下载原文）
    summary: Mapped[str] = mapped_column(Text)
    # 裁定原文资产键：c1=甲区整份原文，c2=乙区整份原文（按需才请求）
    original_key: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)  # active / revoked
    created_day: Mapped[int] = mapped_column(Integer)
    revoked_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    revoked_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    revoke_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
