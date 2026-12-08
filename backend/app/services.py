"""领域服务：全部业务规则集中于此，路由层只做参数与序列化。

关键不变量：
- 共享稿一份正文，各社区分别审批；批准永远钉住提交时的不可变版本快照。
- 旧批准不放行新文字；跨区批准从不通用。
- 任何读取/搜索/通知/引用都按当前读者对具体社区的成员资格实时判定。
"""
from __future__ import annotations
from sqlalchemy import select, or_
from sqlalchemy.orm import Session

from . import models as m


class DomainError(Exception):
    def __init__(self, message: str, code: str = "domain_error", status: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


# ---------- 逻辑日历 ----------
def current_day(db: Session) -> int:
    state = db.get(m.AppState, 1)
    if state is None:
        state = m.AppState(id=1, current_day=1)
        db.add(state)
        db.flush()
    return state.current_day


def advance_day(db: Session, days: int = 1) -> int:
    state = db.get(m.AppState, 1) or m.AppState(id=1, current_day=1)
    if state.id is None:
        db.add(state)
    state.current_day += days
    db.flush()
    return state.current_day


# ---------- 通知与审计 ----------
def notify(db: Session, user_id: int, ntype: str, text: str, day: int,
           community_id: int | None = None, ref_type: str | None = None,
           ref_id: int | None = None) -> m.Notification:
    n = m.Notification(
        user_id=user_id, community_id=community_id, type=ntype, text=text,
        ref_type=ref_type, ref_id=ref_id, created_day=day,
    )
    db.add(n)
    return n


def audit(db: Session, day: int, action: str, actor_id: int | None = None,
          community_id: int | None = None, post_id: int | None = None,
          share_id: int | None = None, details: dict | None = None) -> m.AuditEvent:
    e = m.AuditEvent(
        day=day, action=action, actor_id=actor_id, community_id=community_id,
        post_id=post_id, share_id=share_id, details=details or {},
    )
    db.add(e)
    return e


# ---------- 成员资格与权限（全部实时查库，旧页面不缓存身份） ----------
def get_membership(db: Session, community_id: int, user_id: int) -> m.Membership | None:
    return db.scalar(
        select(m.Membership).where(
            m.Membership.community_id == community_id,
            m.Membership.user_id == user_id,
        )
    )


def is_approved_member(db: Session, community_id: int, user_id: int) -> bool:
    ms = get_membership(db, community_id, user_id)
    return ms is not None and ms.status == m.MEMBERSHIP_APPROVED


def is_moderator(db: Session, community_id: int, user_id: int) -> bool:
    """在岗审核员：成员资格有效且角色为 moderator。岗位被撤后即时失效。"""
    ms = get_membership(db, community_id, user_id)
    return (
        ms is not None
        and ms.status == m.MEMBERSHIP_APPROVED
        and ms.role == m.ROLE_MODERATOR
    )


def is_owner(db: Session, community: m.Community, user_id: int) -> bool:
    return community.owner_id == user_id


def can_view_community(db: Session, community: m.Community, user_id: int) -> bool:
    return is_owner(db, community, user_id) or is_approved_member(db, community.id, user_id)


def require_view(db: Session, community: m.Community, user: m.User) -> None:
    if not can_view_community(db, community, user.id):
        raise DomainError("你不是该社区成员，无权查看本区内容", "forbidden", 403)


def require_moderator(db: Session, community: m.Community, user: m.User) -> None:
    if not (is_owner(db, community, user.id) or is_moderator(db, community.id, user.id)):
        raise DomainError("只有本社区在岗审核员/社区主可执行此操作", "forbidden", 403)


def accessible_community_ids(db: Session, user_id: int) -> set[int]:
    rows = db.scalars(
        select(m.Community.id).join(
            m.Membership, m.Membership.community_id == m.Community.id
        ).where(
            m.Membership.user_id == user_id,
            m.Membership.status == m.MEMBERSHIP_APPROVED,
        )
    ).all()
    ids = set(rows)
    # 社区主即使没有 membership 行也始终可进入自己的社区
    owned = db.scalars(select(m.Community.id).where(m.Community.owner_id == user_id)).all()
    ids.update(owned)
    return ids


# ---------- 成员申请与批准 ----------
def apply_membership(db: Session, user: m.User, community: m.Community, day: int) -> m.Membership:
    ms = get_membership(db, community.id, user.id)
    if ms is not None and ms.status == m.MEMBERSHIP_APPROVED:
        raise DomainError("你已是该社区成员", "already_member")
    if ms is None:
        ms = m.Membership(
            community_id=community.id, user_id=user.id,
            status=m.MEMBERSHIP_PENDING, applied_day=day,
        )
        db.add(ms)
    else:
        ms.status = m.MEMBERSHIP_PENDING
        ms.applied_day = day
        ms.decided_day = None
        ms.decision_reason = None
        ms.role = m.ROLE_MEMBER
    db.flush()
    audit(db, day, "membership.apply", user.id, community.id,
          details={"username": user.username})
    for mod_id in _moderator_ids(db, community.id):
        notify(db, mod_id, "membership_apply",
               f"{user.display_name} 申请加入「{community.name}」，待批准", day,
               community.id, "membership", ms.id)
    return ms


def decide_membership(db: Session, actor: m.User, community: m.Community,
                      user_id: int, approve: bool, reason: str | None,
                      day: int) -> m.Membership:
    require_moderator(db, community, actor)
    ms = get_membership(db, community.id, user_id)
    if ms is None or ms.status != m.MEMBERSHIP_PENDING:
        raise DomainError("该用户没有待处理的加入申请")
    target = db.get(m.User, user_id)
    ms.status = m.MEMBERSHIP_APPROVED if approve else m.MEMBERSHIP_REJECTED
    ms.decided_day = day
    ms.decided_by_id = actor.id
    ms.decision_reason = reason
    audit(db, day, "membership.approve" if approve else "membership.reject",
          actor.id, community.id, details={"target": target.username, "reason": reason})
    notify(db, user_id,
           "membership_approved" if approve else "membership_rejected",
           f"你加入「{community.name}」的申请已{'批准' if approve else '拒绝'}"
           + (f"。理由：{reason}" if reason else ""),
           day, community.id, "membership", ms.id)
    return ms


def set_moderator(db: Session, actor: m.User, community: m.Community,
                  user_id: int, make_mod: bool, day: int) -> m.Membership:
    if not is_owner(db, community, actor.id):
        raise DomainError("只有社区主可调整审核员岗位", "forbidden", 403)
    ms = get_membership(db, community.id, user_id)
    if ms is None or ms.status != m.MEMBERSHIP_APPROVED:
        raise DomainError("只能对已批准成员设置审核员岗位")
    ms.role = m.ROLE_MODERATOR if make_mod else m.ROLE_MEMBER
    audit(db, day, "moderator.set" if make_mod else "moderator.revoke",
          actor.id, community.id,
          details={"target": db.get(m.User, user_id).username, "role": ms.role})
    notify(db, user_id, "moderator_changed",
           f"你在「{community.name}」的审核员岗位已{'授予' if make_mod else '撤销'}；"
           f"{'即日起可处理本区审核' if make_mod else '撤销后旧待审页不再有审批权'}",
           day, community.id, "membership", ms.id)
    return ms


def remove_membership(db: Session, actor: m.User, community: m.Community,
                      user_id: int, reason: str, day: int) -> m.Membership:
    """只撤本人在这一个社区的资格；其他社区不受影响。"""
    require_moderator(db, community, actor)
    if is_owner(db, community, user_id):
        raise DomainError("不能移除社区主")
    ms = get_membership(db, community.id, user_id)
    if ms is None or ms.status != m.MEMBERSHIP_APPROVED:
        raise DomainError("该用户当前不是本区有效成员")
    target = db.get(m.User, user_id)
    ms.status = m.MEMBERSHIP_REMOVED
    ms.role = m.ROLE_MEMBER
    ms.decided_day = day
    ms.decided_by_id = actor.id
    ms.decision_reason = reason
    # 其在本区的分享随之停用，待审项作废；讨论回复依法保留
    shares = db.scalars(select(m.Share).where(
        m.Share.community_id == community.id,
        m.Share.post_id.in_(select(m.Post.id).where(m.Post.author_id == user_id)),
        m.Share.status.in_([m.SHARE_ACTIVE, m.SHARE_PENDING]),
    )).all()
    for sh in shares:
        _cancel_pending_reviews(db, sh, day)
        sh.status = m.SHARE_SUSPENDED
        sh.status_day = day
        sh.note = f"成员资格撤销，版务停用：{reason}"
        audit(db, day, "share.suspend", actor.id, community.id,
              post_id=sh.post_id, share_id=sh.id, details={"reason": reason})
    audit(db, day, "membership.remove", actor.id, community.id,
          details={"target": target.username, "reason": reason})
    notify(db, user_id, "membership_removed",
           f"你在「{community.name}」的成员资格已被撤销。理由：{reason}。"
           f"此处理仅影响本社区，你在其他社区的资格与内容不变。",
           day, community.id, "membership", ms.id)
    return ms


def _moderator_ids(db: Session, community_id: int) -> list[int]:
    rows = db.scalars(select(m.Membership.user_id).where(
        m.Membership.community_id == community_id,
        m.Membership.status == m.MEMBERSHIP_APPROVED,
        m.Membership.role == m.ROLE_MODERATOR,
    )).all()
    community = db.get(m.Community, community_id)
    ids = list(rows)
    if community and community.owner_id not in ids:
        ids.append(community.owner_id)
    return ids


# ---------- 171-4 复核台：相互独立的投稿限制（甲 P/Q、乙 R）与裁定留痕 ----------
RESTRICTION_ACTIVE = "active"
RESTRICTION_REVOKED = "revoked"


def active_restrictions(db: Session, community_id: int, user_id: int) -> list[m.PostingRestriction]:
    """该作者在当前社区仍生效的全部限制；按 id 稳定排序（P 在 Q 前）。"""
    return list(db.scalars(select(m.PostingRestriction).where(
        m.PostingRestriction.community_id == community_id,
        m.PostingRestriction.user_id == user_id,
        m.PostingRestriction.status == RESTRICTION_ACTIVE,
    ).order_by(m.PostingRestriction.id)).all())


def restriction_blocker_view(r: m.PostingRestriction) -> dict:
    return {
        "code": r.code,
        "ruling_no": r.ruling_no,
        "title": r.title,
        "summary": r.summary,
        "original_key": r.original_key,
    }


def posting_gate(db: Session, community: m.Community, user: m.User) -> dict:
    """投稿核对：实时汇总当前社区的全部 active 限制。

    关键不变量：撤销 P 后 Q 仍在 blockers 中；只有全部限制撤销后才 allowed。
    这个判断在服务端完成，前端无论加载多少内容都不能跳过。
    """
    blockers = active_restrictions(db, community.id, user.id)
    return {
        "allowed": not blockers,
        "community_id": community.id,
        "community_slug": community.slug,
        "community_name": community.name,
        "user_id": user.id,
        "username": user.username,
        "blockers": [restriction_blocker_view(r) for r in blockers],
        "message": (
            "当前社区已无生效投稿限制，投稿可进入本区稿件审核。"
            if not blockers else
            "投稿被本区生效中的投稿限制拒绝："
            + "、".join(f"{b.code}（{b.ruling_no}）" for b in blockers)
            + "。各项限制相互独立，需逐项撤销。"
        ),
    }


def assert_posting_allowed(db: Session, community: m.Community, user: m.User) -> None:
    gate = posting_gate(db, community, user)
    if not gate["allowed"]:
        details = "；".join(
            f"{b['code']}（{b['ruling_no']}）{b['summary']}" for b in gate["blockers"]
        )
        raise DomainError(
            f"你在「{community.name}」仍有 {len(gate['blockers'])} 项生效中的投稿限制："
            f"{'、'.join(b['code'] for b in gate['blockers'])}。{details}。"
            "请值班审核员在本社区复核台逐项撤销后再投稿；撤销其中一项不会清除其他独立限制，"
            "也不影响其他社区的限制。",
            "posting_restricted", 403,
        )


def revoke_restriction(db: Session, actor: m.User, community: m.Community,
                       subject_user_id: int, code: str, reason: str | None,
                       day: int) -> m.PostingRestriction:
    """撤销单条投稿限制（只动这一条），并落审计与通知；保留已提交裁定与记录。"""
    require_moderator(db, community, actor)
    r = db.scalar(select(m.PostingRestriction).where(
        m.PostingRestriction.community_id == community.id,
        m.PostingRestriction.user_id == subject_user_id,
        m.PostingRestriction.code == code,
    ))
    if r is None:
        raise DomainError(f"本区该作者没有代号为 {code} 的投稿限制", "not_found", 404)
    if r.status == RESTRICTION_REVOKED:
        raise DomainError(f"限制 {code} 已撤销，不能重复操作", "already_revoked", 409)
    r.status = RESTRICTION_REVOKED
    r.revoked_day = day
    r.revoked_by_id = actor.id
    r.revoke_reason = (reason or "").strip() or "值班审核员在复核台撤销该独立投稿限制"
    audit(db, day, "console.restriction.revoke", actor.id, community.id,
          details={"code": r.code, "ruling_no": r.ruling_no,
                   "original_key": r.original_key, "target_user_id": r.user_id,
                   "reason": r.revoke_reason})
    notify(db, r.user_id, "restriction_revoked",
           f"「{community.name}」的投稿限制 {r.code}（裁定 {r.ruling_no}）已于第{day}日撤销。"
           f"其余独立限制与其他社区限制不受影响；投稿前以复核台实时核对结果为准。",
           day, community.id, "restriction", r.id)
    return r


# ---------- 共享稿与跨区分享 ----------
def create_post(db: Session, author: m.User, title: str, body: str,
                community_ids: list[int], day: int, author_note: str | None = None
                ) -> m.Post:
    if not title.strip() or not body.strip():
        raise DomainError("标题与正文不能为空")
    if not community_ids:
        raise DomainError("至少选择一个社区")
    for cid in community_ids:
        c = db.get(m.Community, cid)
        if c is None:
            raise DomainError(f"社区 {cid} 不存在", "not_found", 404)
        if not can_view_community(db, c, author.id):
            raise DomainError(f"你不是「{c.name}」成员，不能向该区分享")
        # 171-4：成员资格通过后，仍须实时通过本社区全部独立投稿限制（P/Q/R…）
        assert_posting_allowed(db, c, author)
    post = m.Post(author_id=author.id, title=title.strip(), created_day=day)
    db.add(post)
    db.flush()
    version = m.PostVersion(
        post_id=post.id, version_no=1, title=title.strip(), body=body,
        author_note=author_note, created_day=day,
    )
    db.add(version)
    db.flush()
    post.fix_version_id = None
    for cid in dict.fromkeys(community_ids):  # 去重保序
        share = m.Share(
            post_id=post.id, community_id=cid, status=m.SHARE_PENDING,
            created_day=day, status_day=day,
        )
        db.add(share)
        db.flush()
        item = m.ReviewItem(
            share_id=share.id, post_id=post.id, community_id=cid,
            version_id=version.id, status=m.REVIEW_PENDING, submitted_day=day,
            snapshot_title=version.title, snapshot_body=version.body,
        )
        db.add(item)
        audit(db, day, "share.submit", author.id, cid, post.id, share.id,
              details={"version_no": 1})
        community = db.get(m.Community, cid)
        for mod_id in _moderator_ids(db, cid):
            notify(db, mod_id, "review_new",
                   f"「{community.name}」有新稿待审：{version.title}（第{day}日提交）",
                   day, cid, "share", share.id)
    audit(db, day, "post.create", author.id, post_id=post.id,
          details={"community_ids": list(dict.fromkeys(community_ids)), "version_no": 1})
    return post


def share_existing_post(db: Session, author: m.User, post: m.Post,
                        community: m.Community, day: int) -> m.Share:
    if post.author_id != author.id:
        raise DomainError("只能分享本人的共享稿", "forbidden", 403)
    if post.source_status != m.POST_ACTIVE:
        raise DomainError("来源稿已删除，不能再发起新分享")
    if not can_view_community(db, community, author.id):
        raise DomainError("你不是该社区成员，不能向该区分享")
    assert_posting_allowed(db, community, author)
    existing = db.scalar(select(m.Share).where(
        m.Share.post_id == post.id, m.Share.community_id == community.id))
    if existing is not None:
        raise DomainError("该稿在本区已有分享记录")
    latest = _latest_version(db, post.id)
    share = m.Share(post_id=post.id, community_id=community.id,
                    status=m.SHARE_PENDING, created_day=day, status_day=day)
    db.add(share)
    db.flush()
    db.add(m.ReviewItem(
        share_id=share.id, post_id=post.id, community_id=community.id,
        version_id=latest.id, status=m.REVIEW_PENDING, submitted_day=day,
        snapshot_title=latest.title, snapshot_body=latest.body,
    ))
    audit(db, day, "share.submit", author.id, community.id, post.id, share.id,
          details={"version_no": latest.version_no})
    for mod_id in _moderator_ids(db, community.id):
        notify(db, mod_id, "review_new",
               f"「{community.name}」有跨区分享待审：{latest.title}", day,
               community.id, "share", share.id)
    return share


def submit_revision(db: Session, author: m.User, post: m.Post, title: str, body: str,
                    day: int, author_note: str | None = None,
                    supersedes_error: bool = False,
                    error_notice_text: str | None = None) -> m.PostVersion:
    """作者只改共享稿这一份；所有在区分享各自生成独立待审项。"""
    if post.author_id != author.id:
        raise DomainError("只能修改本人的共享稿", "forbidden", 403)
    if post.source_status != m.POST_ACTIVE:
        raise DomainError("来源稿已删除，不能再修改")
    if not title.strip() or not body.strip():
        raise DomainError("标题与正文不能为空")
    prev = _latest_version(db, post.id)
    version = m.PostVersion(
        post_id=post.id, version_no=prev.version_no + 1, title=title.strip(),
        body=body, author_note=author_note, created_day=day,
        supersedes_error=supersedes_error,
    )
    db.add(version)
    db.flush()
    if supersedes_error:
        # 已确认旧稿有误：立即对所有尚未批到修复版的社区挂“待更正”，错文停止作现行指引
        post.error_notice_active = True
        post.error_notice_text = error_notice_text or "旧版本已确认有误，更正稿待各社区审批，暂勿沿用旧内容。"
        post.error_notice_day = day
        post.fix_version_id = version.id
    active_shares = db.scalars(select(m.Share).where(
        m.Share.post_id == post.id,
        m.Share.status.in_([m.SHARE_ACTIVE, m.SHARE_PENDING]),
    )).all()
    for sh in active_shares:
        _cancel_pending_reviews(db, sh, day)  # 旧待审项作废，审核员永远只审最新提交
        item = m.ReviewItem(
            share_id=sh.id, post_id=post.id, community_id=sh.community_id,
            version_id=version.id, status=m.REVIEW_PENDING, submitted_day=day,
            snapshot_title=version.title, snapshot_body=version.body,
        )
        db.add(item)
        community = db.get(m.Community, sh.community_id)
        audit(db, day, "revision.submit", author.id, sh.community_id, post.id, sh.id,
              details={"version_no": version.version_no, "supersedes_error": supersedes_error})
        for mod_id in _moderator_ids(db, sh.community_id):
            notify(db, mod_id, "review_new",
                   f"「{community.name}」共享稿《{version.title}》有新版本 v{version.version_no} 待审",
                   day, sh.community_id, "share", sh.id)
    if supersedes_error:
        for sh in active_shares:
            community = db.get(m.Community, sh.community_id)
            for mod_id in _moderator_ids(db, sh.community_id):
                notify(db, mod_id, "error_notice",
                       f"「{community.name}」《{version.title}》旧内容已确认有误，已挂待更正说明，"
                       f"请尽快审批修复版 v{version.version_no}", day,
                       sh.community_id, "share", sh.id)
        notify(db, author.id, "error_notice",
               f"《{version.title}》已标记旧内容有误：在所有在区社区批到 v{version.version_no} 前，"
               f"未批社区将只展示待更正说明，不再展示旧文。", day,
               None, "post", post.id)
    return version


def _cancel_pending_reviews(db: Session, share: m.Share, day: int) -> None:
    pending = db.scalars(select(m.ReviewItem).where(
        m.ReviewItem.share_id == share.id,
        m.ReviewItem.status == m.REVIEW_PENDING,
    )).all()
    for it in pending:
        it.status = m.REVIEW_SUPERSEDED
        it.decided_day = day
        it.reason = "作者提交更新版本，本待审项自动作废"


def review_item(db: Session, actor: m.User, item_id: int, approve: bool,
                reason: str | None, day: int) -> m.ReviewItem:
    item = db.get(m.ReviewItem, item_id)
    if item is None:
        raise DomainError("审批项不存在", "not_found", 404)
    community = db.get(m.Community, item.community_id)
    # 实时校验岗位：撤销审核员后，旧页面上的按钮在后端直接失效
    require_moderator(db, community, actor)
    if item.status != m.REVIEW_PENDING:
        raise DomainError("该审批项已处理或已作废")
    post = db.get(m.Post, item.post_id)
    if post.author_id == actor.id:
        raise DomainError("审核员不能审批本人提交的稿件")
    version = db.get(m.PostVersion, item.version_id)
    # 同刻核对实际所审文本：批准只对快照对应的不可变版本生效
    if version.title != item.snapshot_title or version.body != item.snapshot_body:
        raise DomainError("审批文本与提交快照不一致，已阻止本次审批", "snapshot_mismatch", 409)
    share = db.get(m.Share, item.share_id)
    if share.status not in (m.SHARE_ACTIVE, m.SHARE_PENDING):
        raise DomainError("该分享已停用/撤回，不能继续审批")
    item.decided_day = day
    item.decided_by_id = actor.id
    item.reason = reason
    author = db.get(m.User, post.author_id)
    if approve:
        item.status = m.REVIEW_APPROVED
        first_approval = share.status == m.SHARE_PENDING
        if first_approval:
            share.status = m.SHARE_ACTIVE
            share.status_day = day
        commit_after = current_commit_no(db, post)
        audit(db, day, "review.approve", actor.id, community.id, post.id, share.id,
              details={"version_no": version.version_no, "first_approval": first_approval,
                       "current_commit_after": commit_after})
        if first_approval:
            tip = f"首次公开，对外当前承诺为 v{commit_after}。"
        elif commit_after is not None and commit_after >= version.version_no:
            tip = (f"全部在区社区均已批到 v{version.version_no}，三处共同替换完成，"
                   f"对外当前承诺更新为 v{version.version_no}（第{day}日）。")
        else:
            tip = (f"本区已批准 v{version.version_no}，但仍有其他社区未批；"
                   f"按共享稿规则对外当前承诺仍停在 v{commit_after}，本区暂不单独换新文字（第{day}日）。")
        notify(db, author.id, "review_approved",
               f"《{version.title}》v{version.version_no} 在「{community.name}」已批准。{tip}",
               day, community.id, "share", share.id)
        # 所有在区社区都批到修复版后，全局解除待更正
        if post.error_notice_active and post.fix_version_id:
            if _all_active_shares_past_fix(db, post):
                post.error_notice_active = False
                notify(db, author.id, "error_cleared",
                       f"《{version.title}》所有在区社区均已批到修复版，待更正说明已全部解除，"
                       f"对外当前承诺更新为 v{version.version_no}（第{day}日）",
                       day, None, "post", post.id)
    else:
        if not reason or not reason.strip():
            raise DomainError("拒批必须填写版务理由")
        item.status = m.REVIEW_REJECTED
        audit(db, day, "review.reject", actor.id, community.id, post.id, share.id,
              details={"version_no": version.version_no, "reason": reason})
        # 拒批不改既有公开版本；从未获批的分享保持待办，不自动猜测内容
        current = approved_version(db, share)
        notify(db, author.id, "review_rejected",
               f"《{version.title}》v{version.version_no} 在「{community.name}」被拒批（第{day}日）。"
               f"理由：{reason}。"
               + ("本区仍展示上一批准版本。" if current else "本区尚无公开版本，需你补充材料后重新提交。"),
               day, community.id, "share", share.id)
    return item


def _all_active_shares_past_fix(db: Session, post: m.Post) -> bool:
    shares = db.scalars(select(m.Share).where(
        m.Share.post_id == post.id, m.Share.status == m.SHARE_ACTIVE)).all()
    if not shares:
        return False
    fix = db.get(m.PostVersion, post.fix_version_id)
    for sh in shares:
        av = approved_version(db, sh)
        if av is None or av.version_no < fix.version_no:
            return False
    return True


# ---------- 版本/分享读取视图 ----------
def _latest_version(db: Session, post_id: int) -> m.PostVersion:
    return db.scalar(select(m.PostVersion).where(
        m.PostVersion.post_id == post_id
    ).order_by(m.PostVersion.version_no.desc()))


def approved_version(db: Session, share: m.Share) -> m.PostVersion | None:
    item = db.scalar(select(m.ReviewItem).where(
        m.ReviewItem.share_id == share.id,
        m.ReviewItem.status == m.REVIEW_APPROVED,
    ).order_by(m.ReviewItem.decided_day.desc(), m.ReviewItem.id.desc()))
    return db.get(m.PostVersion, item.version_id) if item else None


def current_commit_no(db: Session, post: m.Post) -> int | None:
    """对外当前承诺：所有仍在公开（ACTIVE）的社区中，最低的已批准版本号。

    任一处未批到新版本，所有处都仍停在旧承诺——慢社区拖住其他处。
    已撤回/停用/从未获批的社区不参与计算。
    """
    nos: list[int] = []
    for sh in db.scalars(select(m.Share).where(
        m.Share.post_id == post.id, m.Share.status == m.SHARE_ACTIVE
    )).all():
        av = approved_version(db, sh)
        if av is not None:
            nos.append(av.version_no)
    return min(nos) if nos else None


def version_by_no(db: Session, post_id: int, version_no: int) -> m.PostVersion | None:
    return db.scalar(select(m.PostVersion).where(
        m.PostVersion.post_id == post_id,
        m.PostVersion.version_no == version_no,
    ))


def latest_pending_item(db: Session, share: m.Share) -> m.ReviewItem | None:
    return db.scalar(select(m.ReviewItem).where(
        m.ReviewItem.share_id == share.id,
        m.ReviewItem.status == m.REVIEW_PENDING,
    ).order_by(m.ReviewItem.id.desc()))


def share_view(db: Session, share: m.Share, viewer: m.User, day: int,
               record_read: bool = True) -> dict:
    """组装某读者在某社区看到的分享视图；所有可见性在此实时判定。

    ACTIVE 分享展示“对外当前承诺”版本：全部在区社区已批准版本的最小者，
    即慢社区未批前，快社区也不单独换新文字。
    """
    community = db.get(m.Community, share.community_id)
    post = db.get(m.Post, share.post_id)
    require_view(db, community, viewer)
    av = approved_version(db, share)
    pending = latest_pending_item(db, share)
    view: dict = {
        "share_id": share.id,
        "community_id": community.id,
        "community_name": community.name,
        "community_is_private": community.is_private,
        "post_id": post.id,
        "author_id": post.author_id,
        "status": share.status,
        "status_day": share.status_day,
        "status_note": share.note,
        "source_status": post.source_status,
        "deleted_day": post.deleted_day,
        "delete_reason": post.delete_reason,
        "own_approved_version": av.version_no if av else None,
        "current_commit_version": current_commit_no(db, post),
        "pending_version_no": db.get(m.PostVersion, pending.version_id).version_no if pending else None,
        "display_mode": "hidden",       # hidden / full / error_notice / placeholder / readonly_snapshot
        "title": None,
        "body": None,
        "error_notice": None,
        "placeholder": None,
    }
    if share.status == m.SHARE_PENDING:
        view["placeholder"] = "该稿正在本社区审核中，暂不公开。"
        return view
    if share.status == m.SHARE_WITHDRAWN:
        view["placeholder"] = f"作者已于第{share.status_day}日撤回本社区分享；本区合法讨论回复予以保留。"
        return view
    if share.status == m.SHARE_SUSPENDED:
        view["placeholder"] = f"因作者成员资格变动，本帖已于第{share.status_day}日被版务停用。" + (
            f"（{share.note}）" if share.note else "")
        return view
    if share.status == m.SHARE_SOURCE_DELETED:
        # 源稿删除不静默删本区已获准内容：保留只读快照并明确来源状态
        if av is None:
            view["placeholder"] = (f"来源共享稿已由作者于第{post.deleted_day}日删除，"
                                   f"本区此前无已批准版本，无内容可展示。")
            return view
        view["display_mode"] = "readonly_snapshot"
        view["title"] = av.title
        view["body"] = av.body
        view["placeholder"] = (f"来源共享稿已由作者于第{post.deleted_day}日删除"
                               f"（{post.delete_reason or '无补充说明'}）；以下为本区最后批准版本"
                               f"v{av.version_no} 的只读快照，不再随来源更新。")
        return view
    if share.status == m.SHARE_ACTIVE and av is not None:
        # 共同替换：展示所有 ACTIVE 社区中最低的已批准版本（对外只有一个当前承诺）
        commit_no = current_commit_no(db, post) or av.version_no
        shown = version_by_no(db, post.id, min(commit_no, av.version_no))
        view["title"] = shown.title
        view["approved_version"] = shown.version_no
        fix = db.get(m.PostVersion, post.fix_version_id) if post.fix_version_id else None
        showing_known_error = (
            post.error_notice_active and fix is not None and shown.version_no < fix.version_no
        )
        if showing_known_error:
            # 旧地址已知错误：立即停止旧文作为现行指引，只给待更正说明
            view["display_mode"] = "error_notice"
            view["error_notice"] = {
                "text": post.error_notice_text,
                "marked_day": post.error_notice_day,
                "fix_version_no": fix.version_no,
                "shown_version_no": shown.version_no,
            }
        else:
            view["display_mode"] = "full"
            view["body"] = shown.body
        if record_read:
            ms = get_membership(db, community.id, viewer.id)
            if ms and ms.status == m.MEMBERSHIP_APPROVED and ms.role == m.ROLE_MEMBER:
                _record_read(db, viewer.id, share.id, shown.id, day)
    return view


def _record_read(db: Session, user_id: int, share_id: int, version_id: int, day: int) -> None:
    exists = db.scalar(select(m.ReadEvent).where(
        m.ReadEvent.user_id == user_id,
        m.ReadEvent.share_id == share_id,
        m.ReadEvent.version_id == version_id,
    ))
    if exists is None:
        db.add(m.ReadEvent(user_id=user_id, share_id=share_id,
                           version_id=version_id, day=day))


# ---------- 作者撤回与源稿删除 ----------
def withdraw_share(db: Session, actor: m.User, share: m.Share, day: int) -> m.Share:
    post = db.get(m.Post, share.post_id)
    if post.author_id != actor.id:
        raise DomainError("只能撤回本人的分享", "forbidden", 403)
    if share.status not in (m.SHARE_ACTIVE, m.SHARE_PENDING):
        raise DomainError("该分享当前状态不能撤回")
    _cancel_pending_reviews(db, share, day)
    for it in db.scalars(select(m.ReviewItem).where(m.ReviewItem.share_id == share.id)).all():
        if it.status == m.REVIEW_PENDING:
            it.status = m.REVIEW_CANCELLED
            it.decided_day = day
            it.reason = "作者撤回本区分享"
    share.status = m.SHARE_WITHDRAWN
    share.status_day = day
    share.note = "作者主动撤回"
    audit(db, day, "share.withdraw", actor.id, share.community_id, post.id, share.id)
    community = db.get(m.Community, share.community_id)
    for mod_id in _moderator_ids(db, share.community_id):
        notify(db, mod_id, "share_withdrawn",
               f"作者已撤回「{community.name}」的《{post.title}》分享，合法回复保留（第{day}日）",
               day, share.community_id, "share", share.id)
    return share


def delete_source_post(db: Session, actor: m.User, post: m.Post, reason: str,
                       day: int) -> m.Post:
    if post.author_id != actor.id:
        raise DomainError("只能删除本人的共享稿", "forbidden", 403)
    if post.source_status != m.POST_ACTIVE:
        raise DomainError("来源稿已处于删除状态")
    post.source_status = m.POST_DELETED
    post.deleted_day = day
    post.delete_reason = reason
    post.error_notice_active = False
    shares = db.scalars(select(m.Share).where(m.Share.post_id == post.id)).all()
    for sh in shares:
        if sh.status in (m.SHARE_ACTIVE, m.SHARE_PENDING):
            for it in db.scalars(select(m.ReviewItem).where(
                m.ReviewItem.share_id == sh.id,
                m.ReviewItem.status == m.REVIEW_PENDING,
            )).all():
                it.status = m.REVIEW_CANCELLED
                it.decided_day = day
                it.reason = "来源共享稿被作者删除"
            sh.status = m.SHARE_SOURCE_DELETED
            sh.status_day = day
            sh.note = f"来源稿删除：{reason}"
            audit(db, day, "share.source_deleted", actor.id, sh.community_id,
                  post.id, sh.id, details={"reason": reason})
            community = db.get(m.Community, sh.community_id)
            for mod_id in _moderator_ids(db, sh.community_id):
                notify(db, mod_id, "source_deleted",
                       f"「{community.name}」《{post.title}》的来源共享稿被作者删除，"
                       f"本区已批准内容保留为只读快照（第{day}日）",
                       day, sh.community_id, "share", sh.id)
    audit(db, day, "post.delete", actor.id, post_id=post.id, details={"reason": reason})
    notify(db, actor.id, "source_deleted",
           f"《{post.title}》来源稿已删除；其他社区已获准内容不会被静默删除，均标注来源状态（第{day}日）",
           day, None, "post", post.id)
    return post


# ---------- 分区回复与引用 ----------
def create_reply(db: Session, author: m.User, share: m.Share, body: str, day: int,
                 source_reply_id: int | None = None) -> m.Reply:
    community = db.get(m.Community, share.community_id)
    if not is_approved_member(db, community.id, author.id):
        raise DomainError("只有本社区成员可在本区回复", "forbidden", 403)
    if share.status not in (m.SHARE_ACTIVE, m.SHARE_WITHDRAWN, m.SHARE_SUSPENDED,
                            m.SHARE_SOURCE_DELETED):
        raise DomainError("该帖尚未在本区公开，不能回复")
    if not body.strip():
        raise DomainError("回复内容不能为空")
    reply = m.Reply(
        share_id=share.id, community_id=community.id, author_id=author.id,
        body=body.strip(), created_day=day, status=m.REPLY_ACTIVE,
    )
    db.add(reply)
    db.flush()
    if source_reply_id is not None:
        source = db.get(m.Reply, source_reply_id)
        if source is None:
            raise DomainError("被引用回复不存在", "not_found", 404)
        # 引用建立时，引用者本人必须当前具备来源社区权限
        if not can_view_community(db, db.get(m.Community, source.community_id), author.id):
            raise DomainError("你无权访问来源社区，不能引用该区回复", "forbidden", 403)
        db.add(m.ReplyQuote(
            reply_id=reply.id, source_reply_id=source.id,
            source_community_id=source.community_id,
            snapshot_body=source.body, snapshot_author_id=source.author_id,
            created_day=day,
        ))
        audit(db, day, "reply.quote", author.id, community.id,
              share_id=share.id,
              details={"source_reply_id": source.id, "source_community_id": source.community_id})
    audit(db, day, "reply.create", author.id, community.id, share_id=share.id)
    return reply


def quote_view(db: Session, quote: m.ReplyQuote, viewer: m.User) -> dict:
    """读取时按读者对来源社区的当前权限决定是否给出正文。"""
    source = db.get(m.Reply, quote.source_reply_id)
    source_community = db.get(m.Community, quote.source_community_id)
    base = {
        "source_reply_id": quote.source_reply_id,
        "source_community_id": source_community.id,
        "source_community_name": source_community.name,
        "source_community_is_private": source_community.is_private,
        "has_access": False,
        "body": None,
        "source_status": source.status if source else "missing",
        "hint": None,
    }
    if not can_view_community(db, source_community, viewer.id):
        base["hint"] = "来源位于你无权访问的社区，按规则不提供正文，仅提示存在该引用。"
        return base
    base["has_access"] = True
    if source is None:
        base["hint"] = "来源回复已不存在。"
    elif source.status == m.REPLY_WITHDRAWN:
        base["hint"] = f"来源回复已于第{source.status_day}日由作者撤回。"
    elif source.status == m.REPLY_REMOVED:
        base["hint"] = f"来源回复已于第{source.status_day}日被版务移除（{source.reason or '无附理由'}）。"
    else:
        base["body"] = quote.snapshot_body
    return base


def withdraw_reply(db: Session, actor: m.User, reply: m.Reply, day: int) -> m.Reply:
    if reply.author_id != actor.id:
        raise DomainError("只能撤回本人的回复", "forbidden", 403)
    if reply.status != m.REPLY_ACTIVE:
        raise DomainError("该回复已不可撤回")
    reply.status = m.REPLY_WITHDRAWN
    reply.status_day = day
    audit(db, day, "reply.withdraw", actor.id, reply.community_id, share_id=reply.share_id)
    return reply


def moderator_remove_reply(db: Session, actor: m.User, reply: m.Reply,
                           reason: str, day: int) -> m.Reply:
    community = db.get(m.Community, reply.community_id)
    require_moderator(db, community, actor)
    if not reason.strip():
        raise DomainError("版务移除必须填写理由")
    if reply.status == m.REPLY_REMOVED:
        raise DomainError("该回复已被移除")
    reply.status = m.REPLY_REMOVED
    reply.status_day = day
    reply.reason = reason.strip()
    audit(db, day, "reply.mod_remove", actor.id, community.id,
          share_id=reply.share_id, details={"reason": reason})
    notify(db, reply.author_id, "reply_removed",
           f"你在「{community.name}」的一条回复于第{day}日被版务移除。理由：{reason}",
           day, community.id, "reply", reply.id)
    return reply


# ---------- 举报与版务 ----------
def create_report(db: Session, reporter: m.User, community: m.Community,
                  target_type: str, target_id: int, reason: str,
                  detail: str | None, day: int) -> m.Report:
    if not is_approved_member(db, community.id, reporter.id):
        raise DomainError("只有本社区成员可举报本区内容", "forbidden", 403)
    if not reason.strip():
        raise DomainError("举报原因不能为空")
    if target_type == "share":
        target = db.get(m.Share, target_id)
        if target is None or target.community_id != community.id:
            raise DomainError("举报对象不属于本社区")
    elif target_type == "reply":
        target = db.get(m.Reply, target_id)
        if target is None or target.community_id != community.id:
            raise DomainError("举报对象不属于本社区")
    else:
        raise DomainError("举报对象类型非法")
    report = m.Report(
        community_id=community.id, reporter_id=reporter.id,
        target_type=target_type, target_id=target_id, reason=reason.strip(),
        detail=detail, created_day=day, status=m.REPORT_OPEN,
    )
    db.add(report)
    db.flush()
    audit(db, day, "report.create", reporter.id, community.id,
          details={"target_type": target_type, "target_id": target_id, "reason": reason})
    for mod_id in _moderator_ids(db, community.id):
        notify(db, mod_id, "report_new",
               f"「{community.name}」有新举报（{target_type} #{target_id}）：{reason}",
               day, community.id, "report", report.id)
    return report


def resolve_report(db: Session, actor: m.User, report: m.Report, outcome: str,
                   mod_note: str, day: int) -> m.Report:
    community = db.get(m.Community, report.community_id)
    require_moderator(db, community, actor)
    if report.status != m.REPORT_OPEN:
        raise DomainError("该举报已处理")
    # 审核员不办本人帖举报
    author_id = _target_author_id(db, report)
    if author_id == actor.id:
        raise DomainError("不能处理针对你本人内容的举报，请移交其他审核员", "forbidden", 403)
    if not mod_note.strip():
        raise DomainError("处理举报必须填写版务说明")
    report.status = m.REPORT_RESOLVED if outcome == "resolved" else m.REPORT_DISMISSED
    report.handled_by_id = actor.id
    report.handled_day = day
    report.mod_note = mod_note.strip()
    audit(db, day, "report.resolve", actor.id, community.id,
          details={"report_id": report.id, "outcome": report.status, "note": mod_note})
    reporter = db.get(m.User, report.reporter_id)
    notify(db, reporter.id, "report_handled",
           f"你在「{community.name}」的举报（{report.reason}）已处理：{report.status}。"
           f"版务说明：{mod_note}",
           day, community.id, "report", report.id)
    return report


def _target_author_id(db: Session, report: m.Report) -> int | None:
    if report.target_type == "reply":
        r = db.get(m.Reply, report.target_id)
        return r.author_id if r else None
    sh = db.get(m.Share, report.target_id)
    if not sh:
        return None
    return db.get(m.Post, sh.post_id).author_id


# ---------- 全文搜索（严格按成员资格分区，绝不跨社区泄露） ----------
def search(db: Session, viewer: m.User, keyword: str) -> list[dict]:
    kw = f"%{keyword.strip()}%"
    if not keyword.strip():
        return []
    accessible = accessible_community_ids(db, viewer.id)
    day = current_day(db)
    results: list[dict] = []
    shares = db.scalars(select(m.Share).where(
        m.Share.community_id.in_(accessible),
        m.Share.status == m.SHARE_ACTIVE,
    )).all()
    notice_share_ids: set[int] = set()
    for sh in shares:
        view = share_view(db, sh, viewer, day, record_read=False)
        if view["display_mode"] == "error_notice":
            # 旧文已知错误下架中：帖子与本区讨论都不再作为可检索的现行指引
            notice_share_ids.add(sh.id)
            continue
        if view["display_mode"] == "full":
            if keyword.strip().lower() in (view["title"] or "").lower() \
                    or keyword.strip().lower() in (view["body"] or "").lower():
                results.append({
                    "kind": "post", "community_id": sh.community_id,
                    "community_name": view["community_name"],
                    "share_id": sh.id, "post_id": sh.post_id,
                    "title": view["title"], "version_no": view["approved_version"],
                    "snippet": _snippet(view["body"], keyword),
                })
    replies = db.scalars(select(m.Reply).where(
        m.Reply.community_id.in_(accessible),
        m.Reply.status == m.REPLY_ACTIVE,
        m.Reply.share_id.not_in(notice_share_ids) if notice_share_ids else True,
        or_(m.Reply.body.like(kw)),
    )).all()
    for r in replies:
        community = db.get(m.Community, r.community_id)
        results.append({
            "kind": "reply", "community_id": r.community_id,
            "community_name": community.name,
            "share_id": r.share_id, "reply_id": r.id,
            "title": f"回复 #{r.id}", "version_no": None,
            "snippet": _snippet(r.body, keyword),
        })
    return results


def _snippet(text: str, keyword: str, radius: int = 24) -> str:
    low = text.lower()
    idx = low.find(keyword.strip().lower())
    if idx < 0:
        return text[:50]
    start = max(0, idx - radius)
    end = min(len(text), idx + len(keyword) + radius)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")
