"""虚构种子数据：重建 SQLite 并落到逻辑日第 1 日的基线状态。

运行：cd backend && ../.venv/bin/python seed_data.py
所有账号密码统一为 pass1234（纯虚构，不接任何外部平台）。
"""
import os
import sys

from app.database import Base, engine, SessionLocal
from app import models as m
from app import services as svc
from app.security import hash_password

PASSWORD = "pass1234"

# 恰好 100 个字符的活动说明（v1 含错误地址“旧街十七号”，v2 更正为“新园路八号”，两份等长）
_EVENT_TEMPLATE = (
    "本周六下午两点，{addr}社区活动室办手作交流聚会，欢迎邻居带一件半成品到场互换心得，"
    "现场提供茶水与基础工具，名额三十人报满即止，请提前在本帖内回帖报名，老人小孩均可参加，"
    "记得自带水杯，遇雨顺延一周。"
)
EVENT_BODY_V1 = _EVENT_TEMPLATE.format(addr="旧街十七号")
EVENT_BODY_V2 = _EVENT_TEMPLATE.format(addr="新园路八号")


def _u(db, username, display, admin=False):
    u = m.User(username=username, display_name=display,
               password_hash=hash_password(PASSWORD), is_platform_admin=admin)
    db.add(u)
    db.flush()
    return u


def _c(db, slug, name, desc, rules, owner, private=False):
    c = m.Community(slug=slug, name=name, description=desc, rules=rules,
                    owner_id=owner.id, is_private=private, created_day=1)
    db.add(c)
    db.flush()
    return c


def _join(db, user, community, day=1):
    svc.apply_membership(db, user, community, day)
    ms = svc.get_membership(db, community.id, user.id)
    owner = db.get(m.User, community.owner_id)
    svc.decide_membership(db, owner, community, user.id, True, "虚构基线：批准加入", day)
    return ms


def build():
    if os.path.exists(engine.url.database):
        os.remove(engine.url.database)
    engine.dispose()  # 释放指向已删除文件的连接，确保后续连接打开新建库
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    state = m.AppState(id=1, current_day=1)
    db.add(state)
    db.flush()
    day = 1

    # ---- 用户 ----
    admin = _u(db, "admin", "平台管理员", admin=True)
    alice = _u(db, "alice", "林安安（活动作者）")
    frank = _u(db, "frank", "房克明（甲区成员，兼乙区）")
    gina = _u(db, "gina", "金娜（乙区成员）")
    henry = _u(db, "henry", "韩磊（丙区成员）")
    mod_jia = _u(db, "modjia", "周甲管（甲社区主/审核员）")
    mod_yi = _u(db, "modyi", "吴乙管（乙社区主/审核员）")
    mod_bing = _u(db, "modbing", "郑丙管（丙社区主/审核员）")
    mod_ding = _u(db, "modding", "丁堂主（丁私密社区主）")
    dana = _u(db, "dana", "达娜（丁区成员）")
    ivan = _u(db, "ivan", "艾文（甲区+丁区成员）")
    karen = _u(db, "karen", "卡伦（甲区审核员）")
    ella = _u(db, "ella", "艾拉（乙区审核员）")
    # 171-4 复核台专用“本方作者”：甲区 P、Q 两项独立限制，乙区 R 一项同期生效限制
    ben = _u(db, "ben", "白本（171-4 甲/乙区本方作者）")
    # 跨甲/乙两区的值班审核员：可在同一复核台切换 c1/c2 完成撤销与原文竞态核对
    duty = _u(db, "duty", "值班主任（171-4 甲乙两区值班审核员）")

    # ---- 社区与明示规则 ----
    jia = _c(db, "jia", "甲社区·手作邻里", "开放式兴趣社区",
             "甲区规则：活动须写明时间地点；不得发布外部平台链接；先审后公开。", mod_jia)
    yi = _c(db, "yi", "乙社区·慢工生活区", "节奏较慢的兴趣社区",
            "乙区规则：信息变更须附更正说明；审核员按实际提交文本核对；先审后公开。", mod_yi)
    bing = _c(db, "bing", "丙社区·邻里互助", "互助活动社区",
              "丙区规则：活动类帖子须可回帖报名；拒绝跨区搬运他区私下回复。", mod_bing)
    ding = _c(db, "ding", "丁社区·私密读书会", "私密邀请制社区",
              "丁区规则：本区一切讨论仅限成员可见；引用外区内容须自行确认权限。", mod_ding,
              private=True)

    # ---- 成员申请→批准（完整走申请流程） ----
    for u in (alice, frank, ivan, karen, ben, duty):
        _join(db, u, jia)
    for u in (alice, frank, gina, ella, ben, duty):
        _join(db, u, yi)
    for u in (alice, henry):
        _join(db, u, bing)
    for u in (dana, ivan):
        _join(db, u, ding)
    # 注意：alice 不是丁社区成员；frank 也不是丁社区成员
    svc.set_moderator(db, mod_jia, jia, karen.id, True, day)
    svc.set_moderator(db, mod_yi, yi, ella.id, True, day)
    # 值班主任同时是甲、乙两区在岗审核员（同一复核台可切区；权限仍逐区实时校验）
    svc.set_moderator(db, mod_jia, jia, duty.id, True, day)
    svc.set_moderator(db, mod_yi, yi, duty.id, True, day)

    # ---- 主场景：同一作者向甲乙丙分享同一份共享稿 v1（100 字，错误地址） ----
    post = svc.create_post(
        db, alice, "周六手作聚会活动说明", EVENT_BODY_V1,
        [jia.id, yi.id, bing.id], day, author_note="初版，三社区同稿",
    )
    for community, mod in ((jia, mod_jia), (yi, mod_yi), (bing, mod_bing)):
        share = db.scalar(__import__("sqlalchemy").select(m.Share).where(
            m.Share.post_id == post.id, m.Share.community_id == community.id))
        item = svc.latest_pending_item(db, share)
        svc.review_item(db, mod, item.id, True, "符合本区规则，批准公开", day)

    # ---- 各社区分区讨论（内容互不相同，证明不合并） ----
    from sqlalchemy import select
    share_jia = db.scalar(select(m.Share).where(
        m.Share.post_id == post.id, m.Share.community_id == jia.id))
    share_yi = db.scalar(select(m.Share).where(
        m.Share.post_id == post.id, m.Share.community_id == yi.id))
    share_bing = db.scalar(select(m.Share).where(
        m.Share.post_id == post.id, m.Share.community_id == bing.id))
    r_jia = svc.create_reply(db, frank, share_jia, "甲区房克明：我报名两人，期待旧街十七号见。", day)
    svc.create_reply(db, gina, share_yi, "乙区金娜：我们这边节奏慢，我先收藏，周四再确认。", day)
    svc.create_reply(db, henry, share_bing, "丙区韩磊：已转发给楼组长，算我一个名额。", day)
    svc.create_reply(db, ivan, share_jia, "甲区艾文：我带篆刻工具来现场交流。", day)

    # ---- 丁区私密帖与回复（用于跨区引用权限演示） ----
    ding_post = svc.create_post(
        db, dana, "丁区十二月私密书单", "本月共读《街角书店》，仅限丁区成员线下讨论，地点私信通知。",
        [ding.id], day)
    share_ding = db.scalar(select(m.Share).where(
        m.Share.post_id == ding_post.id, m.Share.community_id == ding.id))
    svc.review_item(db, mod_ding, svc.latest_pending_item(db, share_ding).id,
                    True, "丁区内部书单，批准", day)
    r_ding = svc.create_reply(db, dana, share_ding,
                              "丁区达娜：线下地点只在本区公布，请勿把本回复带到外区。", day)
    # ivan 同时是甲+丁成员：在甲区引用丁区回复（建立时合法，读取时按读者权限给/不给正文）
    svc.create_reply(db, ivan, share_jia,
                     "甲区艾文：引用丁区朋友的一句话作开场（无丁区权限者只能看到来源提示）。",
                     day, source_reply_id=r_ding.id)

    # ---- 第二份共享稿（甲+乙），供“源稿删除”演示 ----
    post2 = svc.create_post(
        db, alice, "周末拼车征集", "周日上午八点小区门口拼车去郊野公园，还差两人，油费AA。",
        [jia.id, yi.id], day, author_note="源稿删除演示用")
    for community, mod in ((jia, karen), (yi, mod_yi)):
        sh = db.scalar(select(m.Share).where(
            m.Share.post_id == post2.id, m.Share.community_id == community.id))
        svc.review_item(db, mod, svc.latest_pending_item(db, sh).id, True, "批准", day)
    sh2_jia = db.scalar(select(m.Share).where(
        m.Share.post_id == post2.id, m.Share.community_id == jia.id))
    sh2_yi = db.scalar(select(m.Share).where(
        m.Share.post_id == post2.id, m.Share.community_id == yi.id))
    svc.create_reply(db, frank, sh2_jia, "甲区：拼车算我一个，私信联系。", day)
    svc.create_reply(db, gina, sh2_yi, "乙区：乙区这边也想拼，时间能提前半小时吗？", day)

    # ---- 审核员本人帖（供“审核员不办本人帖举报”演示） ----
    own_post = svc.create_post(db, mod_jia, "甲区版务值班安排",
                               "本周值班审核员为周甲管与卡伦，举报一般当日处理。", [jia.id], day)
    sh_own = db.scalar(select(m.Share).where(
        m.Share.post_id == own_post.id, m.Share.community_id == jia.id))
    svc.review_item(db, karen, svc.latest_pending_item(db, sh_own).id, True, "非本人帖，批准", day)

    db.commit()

    # 普通成员在第 1 日实际读取 v1（留下读取记录，供更正影响追查）
    svc.share_view(db, share_jia, frank, day)
    svc.share_view(db, share_yi, gina, day)
    svc.share_view(db, share_bing, henry, day)
    db.commit()

    # ---- 171-4 复核台场景：ben 在甲区有 P、Q 两项独立限制，乙区有 R ----
    # 必须放在全部既有发帖/审批之后：这些限制只作用于专用账号 ben，
    # 不影响 alice/frank 等既有场景与 55 项领域断言。
    def _restriction(community, code, ruling_no, title, summary, original_key):
        db.add(m.PostingRestriction(
            community_id=community.id, user_id=ben.id, code=code,
            ruling_no=ruling_no, title=title, summary=summary,
            original_key=original_key, status="active", created_day=day,
        ))

    _restriction(jia, "P", "P-09",
                 "甲区投稿限制 P · 活动公告栏（专项复核）",
                 "甲区裁定 P-09：P 项限制要求活动公告栏投稿先经专项复核；"
                 "P 与 Q 是两项相互独立的限制，撤销 P 不会解除 Q。", "c1")
    _restriction(jia, "Q", "Q-17",
                 "甲区投稿限制 Q · 活动公告栏（Q-17）",
                 "甲区裁定 Q-17。撤销 P 后，Q 仍限制在活动公告栏投稿。", "c1")
    _restriction(yi, "R", "R-24",
                 "乙区投稿限制 R · 读书讨论栏（R-24）",
                 "乙区裁定 R-24。R 仍限制在读书讨论栏投稿，不受甲区复核影响。", "c2")
    db.commit()

    print(f"种子完成：逻辑日 {svc.current_day(db)}")
    print(f"活动说明 v1 正文字数：{len(EVENT_BODY_V1)}；v2 正文字数：{len(EVENT_BODY_V2)}")
    print(f"主共享稿 id={post.id}，社区分享：甲 share={share_jia.id} / "
          f"乙 share={share_yi.id} / 丙 share={share_bing.id}")
    print(f"丁区私密分享 share={share_ding.id}；拼车稿 id={post2.id}；版务帖 id={own_post.id}")
    db.close()


if __name__ == "__main__":
    build()
    sys.exit(0)
