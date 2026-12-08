"""端到端场景验证：覆盖题目全部演示要求与权限不变量。

运行：cd backend && ../.venv/bin/python verify_scenarios.py
每次先重建种子库，再按逻辑日历推进，全部断言通过则退出码 0。
"""
from sqlalchemy import select

from app.database import SessionLocal
from app import models as m
from app import services as svc
import seed_data

results: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    results.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


def expect_error(name: str, fn, code: str | None = None) -> None:
    try:
        fn()
        check(name, False, "预期的 DomainError 未抛出")
    except svc.DomainError as e:
        check(name, code is None or e.code == code, f"code={e.code} msg={e.message}")


def u(db, username: str) -> m.User:
    return db.scalar(select(m.User).where(m.User.username == username))


def c(db, slug: str) -> m.Community:
    return db.scalar(select(m.Community).where(m.Community.slug == slug))


def share_of(db, post_id: int, community_id: int) -> m.Share:
    return db.scalar(select(m.Share).where(
        m.Share.post_id == post_id, m.Share.community_id == community_id))


def main() -> int:
    seed_data.build()
    db = SessionLocal()
    alice, frank, gina, henry = u(db, "alice"), u(db, "frank"), u(db, "gina"), u(db, "henry")
    ivan, dana = u(db, "ivan"), u(db, "dana")
    modjia, modyi, modbing, modding = (u(db, "modjia"), u(db, "modyi"),
                                       u(db, "modbing"), u(db, "modding"))
    karen, ella = u(db, "karen"), u(db, "ella")
    duty = u(db, "duty")
    jia, yi, bing, ding = c(db, "jia"), c(db, "yi"), c(db, "bing"), c(db, "ding")
    main_post = db.get(m.Post, 1)
    car_post = db.get(m.Post, 3)
    own_post = db.get(m.Post, 4)
    sh_jia, sh_yi, sh_bing = (share_of(db, 1, jia.id), share_of(db, 1, yi.id),
                              share_of(db, 1, bing.id))

    # ---------- A. 基线：三社区同一 v1（100 字），分区讨论互不合并 ----------
    day = 1
    for sh, reader in ((sh_jia, frank), (sh_yi, gina), (sh_bing, henry)):
        v = svc.share_view(db, sh, reader, day)
        check(f"基线 {v['community_name']} 公开展示 v1",
              v["display_mode"] == "full" and v["approved_version"] == 1
              and "旧街十七号" in v["body"])
    check("基线正文恰好 100 字", len(db.get(m.PostVersion, 1).body) == 100)
    rj = db.scalars(select(m.Reply).where(
        m.Reply.share_id == sh_jia.id)).all()
    ry = db.scalars(select(m.Reply).where(
        m.Reply.share_id == sh_yi.id)).all()
    rb = db.scalars(select(m.Reply).where(
        m.Reply.share_id == sh_bing.id)).all()
    check("三社区讨论各自独立、不合并", len(rj) == 3 and len(ry) == 1 and len(rb) == 1)
    check("乙区成员看不到甲区回复列表",
          all("旧街十七号见" not in x.body for x in ry))

    # ---------- B. 第1日提交 v2 并声明旧地址错误：立即待更正，错文停止作现行指引 ----------
    v2 = svc.submit_revision(
        db, alice, main_post, main_post.title, seed_data.EVENT_BODY_V2, day,
        author_note="地址更正", supersedes_error=True,
        error_notice_text="旧街十七号地址有误，正确地址为新园路八号，更正稿待各社区审批，暂勿前往旧地址。")
    db.commit()
    for sh, reader in ((sh_jia, frank), (sh_yi, gina), (sh_bing, henry)):
        v = svc.share_view(db, sh, reader, day)
        check(f"待更正 {v['community_name']} 停止展示错地址",
              v["display_mode"] == "error_notice" and v["body"] is None
              and "旧街十七号" in v["error_notice"]["text"]
              and v["error_notice"]["fix_version_no"] == 2)
    check("待更正期间错误旧文不进搜索结果",
          all("旧街十七号" not in (r.get("snippet") or "") for r in svc.search(db, frank, "旧街十七号")))
    # 三处各自生成 v2 待审项，批准不能跨区通用
    pendings = [svc.latest_pending_item(db, sh) for sh in (sh_jia, sh_yi, sh_bing)]
    check("三社区各自持有 v2 独立待审项",
          all(p and p.version_id == v2.id and p.status == m.REVIEW_PENDING for p in pendings)
          and len({p.id for p in pendings}) == 3)

    # ---------- C. 甲丙当天批准：慢社区乙拖住，三处对外承诺仍停在 v1（且仍挂待更正） ----------
    svc.review_item(db, modjia, pendings[0].id, True, "甲区第1日批准更正", day)
    svc.review_item(db, modbing, pendings[2].id, True, "丙区第1日批准更正", day)
    db.commit()
    for sh, reader in ((sh_jia, frank), (sh_yi, gina), (sh_bing, henry)):
        v = svc.share_view(db, sh, reader, day)
        check(f"乙未批前 {v['community_name']} 不单独换新文字",
              v["display_mode"] == "error_notice" and v["current_commit_version"] == 1
              and v["own_approved_version"] in (1, 2))
    check("甲区已批 v2 但对外承诺仍是 v1",
          svc.current_commit_no(db, main_post) == 1
          and svc.approved_version(db, sh_jia).version_no == 2)

    # ---------- D. 推进到第3日，乙批准：三处共同替换，待更正解除 ----------
    day3 = svc.advance_day(db, 2)
    check("逻辑日历推进到第3日", day3 == 3)
    svc.review_item(db, modyi, pendings[1].id, True, "乙区第3日批准更正", day3)
    db.commit()
    for sh, reader in ((sh_jia, frank), (sh_yi, gina), (sh_bing, henry)):
        v = svc.share_view(db, sh, reader, day3)
        check(f"第3日 {v['community_name']} 共同替换为新地址 v2",
              v["display_mode"] == "full" and v["approved_version"] == 2
              and "新园路八号" in v["body"] and "旧街十七号" not in v["body"])
    check("三处共同替换后对外唯一当前承诺为 v2",
          svc.current_commit_no(db, main_post) == 2 and main_post.error_notice_active is False)
    # 审批时间不预填：乙决定日真实为 3，甲丙为 1
    yi_item = svc.latest_pending_item  # 已处理，直接查库
    decided = {it.community_id: it.decided_day for it in db.scalars(
        select(m.ReviewItem).where(m.ReviewItem.version_id == v2.id))}
    check("审批结论日期取实际逻辑日，无预填",
          decided[jia.id] == 1 and decided[bing.id] == 1 and decided[yi.id] == 3)

    # ---------- E. 乙拒批：保持待办，不自动猜内容，版务理由可追查 ----------
    reject_post = svc.create_post(
        db, alice, "手作材料团购", "成团后统一采购木粘土十份，费用按份AA。", [jia.id, yi.id], day3)
    db.commit()
    rj_sh, ry_sh = share_of(db, reject_post.id, jia.id), share_of(db, reject_post.id, yi.id)
    yi_item2 = svc.latest_pending_item(db, ry_sh)
    expect_error("拒批不允许空理由", lambda: svc.review_item(db, modyi, yi_item2.id, False, "  ", day3))
    svc.review_item(db, modyi, yi_item2.id, False, "乙区规则：团购类须先公示供应商资质，材料不齐，拒批请补资料。", day3)
    svc.review_item(db, modjia, svc.latest_pending_item(db, rj_sh).id, True, "甲区批准", day3)
    db.commit()
    v_yi = svc.share_view(db, ry_sh, gina, day3)
    v_jia2 = svc.share_view(db, rj_sh, frank, day3)
    check("乙拒批后本区无公开版本、保持待办",
          v_yi["display_mode"] == "hidden" and v_yi["placeholder"] is not None
          and svc.approved_version(db, ry_sh) is None)
    check("甲区 independently 已公开，拒批不跨区连带", v_jia2["display_mode"] == "full")
    rejected = db.scalar(select(m.ReviewItem).where(m.ReviewItem.id == yi_item2.id))
    check("拒批理由落库可审计", rejected.status == m.REVIEW_REJECTED and "资质" in rejected.reason)

    # ---------- F. 源稿删除：不静默删另两处已获准内容，只读快照+来源状态 ----------
    svc.delete_source_post(db, alice, car_post, "拼车计划取消，作者删除来源稿。", day3)
    db.commit()
    for cid, reader in ((jia.id, frank), (yi.id, gina)):
        sh = share_of(db, car_post.id, cid)
        v = svc.share_view(db, sh, reader, day3)
        check(f"源删后 {v['community_name']} 保留只读快照并标注来源",
              v["display_mode"] == "readonly_snapshot" and "拼车" in v["body"]
              and "来源共享稿已由作者" in v["placeholder"])
    check("源删后合法回复仍保留",
          db.scalar(select(m.Reply).where(m.Reply.share_id == share_of(db, car_post.id, jia.id).id,
                                          m.Reply.status == m.REPLY_ACTIVE)) is not None)
    expect_error("源删后不能再改稿",
                 lambda: svc.submit_revision(db, alice, car_post, "x", "y", day3))

    # ---------- G. 只撤一处成员资格：乙区失效，甲区不受影响 ----------
    svc.remove_membership(db, modyi, yi, frank.id, "虚构演示：仅撤销乙区资格，甲区资格保留。", day3)
    db.commit()
    check("frank 乙区资格已撤", not svc.is_approved_member(db, yi.id, frank.id))
    check("frank 甲区资格仍然有效", svc.is_approved_member(db, jia.id, frank.id))
    expect_error("撤资格后不能再读乙区内容",
                 lambda: svc.share_view(db, sh_yi, frank, day3), code="forbidden")
    check("撤资格后甲区读取不受影响",
          svc.share_view(db, sh_jia, frank, day3)["display_mode"] == "full")

    # ---------- H. 引用私密社区：按当前读者权限给/不给正文 ----------
    quote_reply = db.scalar(select(m.Reply).where(
        m.Reply.community_id == jia.id, m.Reply.quote.has()))
    q_frank = svc.quote_view(db, quote_reply.quote, frank)
    q_ivan = svc.quote_view(db, quote_reply.quote, ivan)
    q_dana = svc.quote_view(db, quote_reply.quote, dana)
    check("非丁区成员只得到无正文来源提示",
          q_frank["has_access"] is False and q_frank["body"] is None and "无权访问" in q_frank["hint"])
    check("丁区成员可看引用正文", q_ivan["has_access"] and "线下地点" in q_ivan["body"])
    check("丁区成员视角同样可读", q_dana["has_access"] and q_dana["body"] is not None)
    # 乙区成员 gina 试图把甲区回复搬到乙区引用：她无甲区权限
    jia_reply = db.scalar(select(m.Reply).where(m.Reply.community_id == jia.id,
                                                m.Reply.quote == None))  # noqa: E711
    expect_error("无权社区的回复不能被搬到本区引用",
                 lambda: svc.create_reply(db, gina, sh_yi, "搬运测试", day3,
                                          source_reply_id=jia_reply.id),
                 code="forbidden")

    # ---------- I. 作者不能删他人合法回复；本人可撤回自己的 ----------
    other_reply = db.scalar(select(m.Reply).where(m.Reply.author_id == henry.id))
    expect_error("作者无权删除他人合法回复",
                 lambda: svc.withdraw_reply(db, alice, other_reply, day3), code="forbidden")
    own_reply = db.scalar(select(m.Reply).where(m.Reply.author_id == gina.id))
    svc.withdraw_reply(db, gina, own_reply, day3)
    db.commit()
    check("本人回复可撤回并留痕", own_reply.status == m.REPLY_WITHDRAWN and own_reply.status_day == day3)

    # ---------- J. 审核员不办本人帖举报 ----------
    rp = svc.create_report(db, frank, jia, "share", share_of(db, own_post.id, jia.id).id,
                           "疑似值班信息过时", "请版务核对", day3)
    db.commit()
    expect_error("审核员不能处理针对本人帖的举报",
                 lambda: svc.resolve_report(db, modjia, rp, "resolved", "本人回避，交同事", day3),
                 code="forbidden")
    svc.resolve_report(db, karen, rp, "resolved", "经核对值班表有效，向举报人说明，举报结案。", day3)
    db.commit()
    check("非本人审核员可正常结案", db.get(m.Report, rp.id).status == m.REPORT_RESOLVED)
    # 普通成员看不到举报人与举报原因清单
    expect_error("普通成员无权访问版务举报清单",
                 lambda: db.query(m.Report).filter(m.Report.community_id == jia.id).all()
                 and svc.require_moderator(db, jia, frank), code="forbidden")

    # ---------- K. 撤销审核员岗位后，旧待审页无权继续审批 ----------
    fresh_post = svc.create_post(db, alice, "工具借还登记", "社区公用工具借还在此登记。", [jia.id], day3)
    db.commit()
    fresh_item = svc.latest_pending_item(db, share_of(db, fresh_post.id, jia.id))
    svc.set_moderator(db, modjia, jia, karen.id, False, day3)
    db.commit()
    expect_error("撤岗后旧页面审批在后端被拒",
                 lambda: svc.review_item(db, karen, fresh_item.id, True, "撤岗后点击", day3),
                 code="forbidden")
    svc.review_item(db, modjia, fresh_item.id, True, "社区主仍在岗，批准", day3)
    db.commit()
    check("在岗社区主审批仍有效",
          db.get(m.ReviewItem, fresh_item.id).status == m.REVIEW_APPROVED)

    # ---------- L. 作者撤回乙分享：乙占位+回复保留，甲丙不动、不伪造未分享 ----------
    wd_post = svc.create_post(db, alice, "夜跑打卡", "每晚八点环河步道夜跑打卡。",
                              [jia.id, yi.id, bing.id], day3)
    db.commit()
    for cid, mod in ((jia.id, modjia), (yi.id, modyi), (bing.id, modbing)):
        svc.review_item(db, mod, svc.latest_pending_item(
            db, share_of(db, wd_post.id, cid)).id, True, "批准", day3)
    db.commit()
    wd_yi = share_of(db, wd_post.id, yi.id)
    svc.create_reply(db, gina, wd_yi, "乙区：我每周三参加夜跑。", day3)
    svc.withdraw_share(db, alice, wd_yi, day3)
    db.commit()
    v = svc.share_view(db, wd_yi, ella, day3)
    check("撤回乙区后显示受限占位", v["display_mode"] == "hidden" and "撤回" in v["placeholder"])
    check("撤回不删乙区合法回复",
          db.scalar(select(m.Reply).where(m.Reply.share_id == wd_yi.id,
                                          m.Reply.status == m.REPLY_ACTIVE)) is not None)
    check("甲丙分享不受乙撤回影响",
          svc.share_view(db, share_of(db, wd_post.id, jia.id), frank, day3)["display_mode"] == "full"
          and svc.share_view(db, share_of(db, wd_post.id, bing.id), henry, day3)["display_mode"] == "full")

    # ---------- M. 全文搜索严格分区 ----------
    hits_frank = {h["community_name"] for h in svc.search(db, frank, "夜跑")}
    hits_henry = {h["community_name"] for h in svc.search(db, henry, "夜跑")}
    check("frank 搜索不到他无资格的乙/丙/丁内容",
          hits_frank <= {"甲社区·手作邻里"} and "丁社区·私密读书会" not in hits_frank)
    check("henry 只能命中丙区内容", hits_henry <= {"丙社区·邻里互助"})
    expect_error("非成员不能查看私密社区",
                 lambda: svc.require_view(db, ding, frank), code="forbidden")

    # ---------- N. 通知不跨社区泄露 ----------
    frank_notes = db.scalars(select(m.Notification).where(m.Notification.user_id == frank.id)).all()
    check("frank 的通知不含丁区任何内容",
          all(n.community_id != ding.id and "丁" not in n.text for n in frank_notes))
    # 171-4 种子新增跨甲乙两区值班审核员 duty（甲区版务之一，举报时同样收件）。
    # 注意 karen 在本场景后段会被撤岗，但她在举报产生时仍是甲区审核员，历史通知保留，
    # 因此收件集合按“甲区版务名单（含本场景内被撤岗的 karen）”核对，断言意图不变：不发给本区版务之外的人。
    jia_report_recipients = {modjia.id, karen.id, duty.id}
    report_new = db.scalars(select(m.Notification).where(m.Notification.type == "report_new")).all()
    check("举报类通知只发给本区版务",
          all(n.user_id in jia_report_recipients for n in report_new)
          and {n.user_id for n in report_new} <= jia_report_recipients)

    # ---------- O. 改稿与审核同刻核对实际文本：快照不一致即拦截 ----------
    snap_post = svc.create_post(db, alice, "快照校验稿", "原始提交文本。", [jia.id], day3)
    db.commit()
    snap_item = svc.latest_pending_item(db, share_of(db, snap_post.id, jia.id))
    snap_item.snapshot_body = "被人篡改过的快照文本"
    db.commit()
    expect_error("审批文本与快照不一致时阻止审批",
                 lambda: svc.review_item(db, modjia, snap_item.id, True, "同刻核对", day3),
                 code="snapshot_mismatch")

    # ---------- P. 读取记录只登记普通成员实际读到的版本 ----------
    reads = db.scalars(select(m.ReadEvent).where(m.ReadEvent.user_id == frank.id)).all()
    check("frank 读取记录均为甲区且版本真实存在",
          all(db.get(m.Share, ev.share_id).community_id == jia.id
              and db.get(m.PostVersion, ev.version_id) is not None for ev in reads))
    # 第3日共同替换后实际读到 v2（同版本重复读取按去重不重复登记）
    svc.share_view(db, sh_jia, frank, day3)
    db.commit()
    final_reads = db.scalars(select(m.ReadEvent).where(m.ReadEvent.user_id == frank.id)).all()
    read_versions = {db.get(m.PostVersion, ev.version_id).version_no for ev in final_reads}
    check("读取记录覆盖实际读过的 v1 与 v2，且无重复登记",
          read_versions == {1, 2}
          and len([ev for ev in final_reads
                   if db.get(m.PostVersion, ev.version_id).version_no == 2]) == 1)

    # ---------- 汇总 ----------
    total = len(results)
    passed = sum(1 for _, ok, _ in results if ok)
    print("\n" + "=" * 60)
    print(f"场景验证汇总：{passed}/{total} 通过")
    failed = [n for n, ok, _ in results if not ok]
    if failed:
        print("失败项：" + "；".join(failed))
        return 1
    print("全部场景断言通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
