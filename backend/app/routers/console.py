"""171-4 甲/乙复核台路由。

设计要点（对应题面修复要求）：
- 复核台首屏只下发“紧凑状态”：当前社区、被限制作者、各独立限制代号/摘要、已办记录；
  绝不随首屏下发或预取任何社区的整份裁定原文（每份约 187 KiB / 1800 条）。
- 裁定原文只在用户**显式点击**原文入口（或从已办记录点原文）时按区请求，
  服务端按区配置不同应答延迟（c1=750ms、c2=110ms 的配套延迟可由环境变量/query 复现）。
- 撤销单条限制只改该条；投稿核对复用 services.posting_gate，实时汇总当前社区全部 active 限制。
"""
from __future__ import annotations

import json
import os
import time
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, load_community
from .. import models as m
from .. import services as svc
from ..schemas import ConsoleRevokeIn
from ..serializers import user_out

router = APIRouter(prefix="/console", tags=["171-4 甲乙复核台"])

# 复核台两个区：c1=甲社区(jia)，c2=乙社区(yi)；本方演示作者统一为 ben。
ZONES: dict[str, dict] = {
    "c1": {"slug": "jia", "label": "甲区", "subject": "ben", "doc": "c1.json",
           "delay_env": "CONSOLE_RULING_DELAY_C1_MS", "default_delay_ms": 750},
    "c2": {"slug": "yi", "label": "乙区", "subject": "ben", "doc": "c2.json",
           "delay_env": "CONSOLE_RULING_DELAY_C2_MS", "default_delay_ms": 110},
}

_RULINGS_DIR = Path(__file__).resolve().parent.parent / "rulings"


@lru_cache(maxsize=None)
def _load_doc(key: str) -> dict:
    cfg = ZONES[key]
    path = _RULINGS_DIR / cfg["doc"]
    return json.loads(path.read_text(encoding="utf-8"))


def _zone_or_404(zone_key: str) -> dict:
    cfg = ZONES.get(zone_key)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"未知复核区：{zone_key}（仅支持 c1 甲区 / c2 乙区）")
    return cfg


def _zone_community(db: Session, cfg: dict) -> m.Community:
    community = db.scalar(select(m.Community).where(m.Community.slug == cfg["slug"]))
    if community is None:
        raise HTTPException(status_code=404, detail=f"种子社区 {cfg['slug']} 不存在，请先执行 seed_data")
    return community


def _subject_user(db: Session, cfg: dict) -> m.User:
    user = db.scalar(select(m.User).where(m.User.username == cfg["subject"]))
    if user is None:
        raise HTTPException(status_code=404, detail=f"本方演示账号 {cfg['subject']} 不存在，请重新播种")
    return user


def _require_zone_mod(db: Session, cfg: dict, user: m.User) -> m.Community:
    community = _zone_community(db, cfg)
    try:
        svc.require_moderator(db, community, user)
    except svc.DomainError as e:
        raise HTTPException(status_code=e.status, detail=e.message)
    return community


def _records_out(db: Session, community: m.Community, zone_key: str,
                 subject_id: int) -> list[dict]:
    """已办记录：本台撤销过的限制 + 本社区已提交的历史裁定（审核决定）。

    每条记录都带 original_key=当前区，前端“查看原文”一律打开**当前社区**的裁定原文。
    """
    records: list[dict] = []
    revoked = db.scalars(select(m.PostingRestriction).where(
        m.PostingRestriction.community_id == community.id,
        m.PostingRestriction.user_id == subject_id,
        m.PostingRestriction.status == svc.RESTRICTION_REVOKED,
    ).order_by(m.PostingRestriction.revoked_day.desc(), m.PostingRestriction.id.desc())).all()
    for r in revoked:
        actor = db.get(m.User, r.revoked_by_id) if r.revoked_by_id else None
        records.append({
            "kind": "restriction_revoked",
            "id": f"restriction-{r.id}",
            "code": r.code,
            "ruling_no": r.ruling_no,
            "title": r.title,
            "day": r.revoked_day,
            "actor": user_out(actor) if actor else None,
            "reason": r.revoke_reason,
            "original_key": zone_key,
            "action_label": f"已撤销限制 {r.code}",
        })

    items = db.scalars(select(m.ReviewItem).where(
        m.ReviewItem.community_id == community.id,
        m.ReviewItem.decided_by_id.is_not(None),
    ).order_by(m.ReviewItem.decided_day.desc(), m.ReviewItem.id.desc()).limit(50)).all()
    for it in items:
        decider = db.get(m.User, it.decided_by_id) if it.decided_by_id else None
        version = db.get(m.PostVersion, it.version_id)
        records.append({
            "kind": "review_decision",
            "id": f"review-{it.id}",
            "item_id": it.id,
            "code": None,
            "ruling_no": None,
            "title": f"《{it.snapshot_title}》v{version.version_no if version else '?'}",
            "review_status": it.status,
            "day": it.decided_day,
            "actor": user_out(decider) if decider else None,
            "reason": it.reason,
            "original_key": zone_key,
            "action_label": "已批准" if it.status == m.REVIEW_APPROVED else (
                "已拒批" if it.status == m.REVIEW_REJECTED else it.status),
        })
    return records


@router.get("/zones")
def list_zones(db: Session = Depends(get_db), user: m.User = Depends(get_current_user)):
    """复核区切换器所需的紧凑元数据（不含任何裁定原文）。"""
    out = []
    for key, cfg in ZONES.items():
        community = _zone_community(db, cfg)
        subject = _subject_user(db, cfg)
        active = svc.active_restrictions(db, community.id, subject.id)
        out.append({
            "key": key,
            "label": cfg["label"],
            "community_id": community.id,
            "community_slug": community.slug,
            "community_name": community.name,
            "subject": user_out(subject),
            "active_codes": [r.code for r in active],
            "is_moderator": svc.is_moderator(db, community.id, user.id)
            or community.owner_id == user.id,
        })
    return out


@router.get("/zones/{zone_key}/state")
def zone_state(zone_key: str, db: Session = Depends(get_db),
               user: m.User = Depends(get_current_user)):
    cfg = _zone_or_404(zone_key)
    community = _require_zone_mod(db, cfg, user)
    subject = _subject_user(db, cfg)
    active = svc.active_restrictions(db, community.id, subject.id)
    revoked = db.scalars(select(m.PostingRestriction).where(
        m.PostingRestriction.community_id == community.id,
        m.PostingRestriction.user_id == subject.id,
    ).order_by(m.PostingRestriction.id)).all()
    return {
        "zone": {"key": zone_key, "label": cfg["label"],
                 "community_id": community.id, "community_slug": community.slug,
                 "community_name": community.name},
        "subject": user_out(subject),
        "day": svc.current_day(db),
        "active": [svc.restriction_blocker_view(r) | {"id": r.id} for r in active],
        "restrictions": [
            {
                "id": r.id, "code": r.code, "ruling_no": r.ruling_no, "title": r.title,
                "summary": r.summary, "original_key": r.original_key, "status": r.status,
                "created_day": r.created_day, "revoked_day": r.revoked_day,
                "revoke_reason": r.revoke_reason,
                "revoked_by": user_out(db.get(m.User, r.revoked_by_id)) if r.revoked_by_id else None,
            } for r in revoked
        ],
        "records": _records_out(db, community, zone_key, subject.id),
        "gate": svc.posting_gate(db, community, subject),
    }


@router.post("/zones/{zone_key}/restrictions/{code}/revoke")
def revoke_restriction(zone_key: str, code: str, payload: ConsoleRevokeIn | None = None,
                       db: Session = Depends(get_db), user: m.User = Depends(get_current_user)):
    cfg = _zone_or_404(zone_key)
    community = _require_zone_mod(db, cfg, user)
    subject = _subject_user(db, cfg)
    reason = payload.reason if payload is not None else None
    try:
        r = svc.revoke_restriction(db, user, community, subject.id, code.upper(),
                                   reason, svc.current_day(db))
        db.commit()
    except svc.DomainError as e:
        raise HTTPException(status_code=e.status, detail=e.message)
    # 撤销后立即返回本区最新紧凑状态（前端据此刷新限制列表与投稿核对）
    state = zone_state(zone_key, db=db, user=user)
    state["revoked"] = {
        "code": r.code, "status": r.status, "revoked_day": r.revoked_day,
    }
    return state


@router.post("/zones/{zone_key}/posting-check")
def posting_check(zone_key: str, db: Session = Depends(get_db),
                  user: m.User = Depends(get_current_user)):
    """核对“本方”在当前区的投稿结果：服务端汇总全部 active 限制，绝不短路人。"""
    cfg = _zone_or_404(zone_key)
    community = _require_zone_mod(db, cfg, user)
    subject = _subject_user(db, cfg)
    return svc.posting_gate(db, community, subject)


@router.get("/zones/{zone_key}/ruling")
def get_ruling(zone_key: str,
               delay_ms: int | None = Query(default=None, ge=0, le=5000),
               db: Session = Depends(get_db),
               user: m.User = Depends(get_current_user)):
    """显式打开才请求的整份裁定原文。

    延迟：不显式传 delay_ms 时使用配套差异延迟（c1 默认 750ms、c2 默认 110ms，
    可用环境变量 CONSOLE_RULING_DELAY_C1_MS / _C2_MS 覆盖，设 0 关闭）；
    显式传 delay_ms=0 表示立即返回（自动化快速测试用）。
    同步端点运行在 FastAPI 线程池，sleep 不阻塞事件循环。
    """
    cfg = _zone_or_404(zone_key)
    _require_zone_mod(db, cfg, user)
    if delay_ms is None:
        delay_ms = int(os.environ.get(cfg["delay_env"], cfg["default_delay_ms"]) or 0)
    if delay_ms:
        time.sleep(delay_ms / 1000.0)
    doc = _load_doc(zone_key)
    # 不缓存响应（实验室要求 no-store 语义），内容本身来自只读数据文件
    from fastapi.responses import JSONResponse
    return JSONResponse(content=doc, headers={"Cache-Control": "no-store"})
