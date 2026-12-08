"""171-4 甲乙复核台专项验证：P/Q 独立限制、R 跨区独立、按需原文、真实投稿闸门与裁定推进。

运行：cd backend && ../.venv/bin/python verify_171_4.py
每次先重建种子库（含 ben 与 P/Q/R），再经 FastAPI TestClient 走完整 HTTP 契约。
"""
from fastapi.testclient import TestClient

from app.main import app
import seed_data

seed_data.build()
client = TestClient(app)
fails: list[str] = []
checks = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global checks
    checks += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        fails.append(name)


def login(username: str) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": "pass1234"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


h_modjia = login("modjia")
h_karen = login("karen")
h_modyi = login("modyi")
h_ben = login("ben")
h_alice = login("alice")

# ---- 1. 复核区元数据：c1=甲(jia) P/Q，c2=乙(yi) R ----
r = client.get("/api/console/zones", headers=h_modjia)
check("GET /console/zones 200", r.status_code == 200, r.text)
zones = {z["key"]: z for z in r.json()}
check("两个复核区 c1/c2", set(zones) == {"c1", "c2"}, str(zones.keys()))
check("c1 对应甲社区 jia", zones["c1"]["community_slug"] == "jia" and zones["c1"]["community_id"] == 1)
check("c2 对应乙社区 yi", zones["c2"]["community_slug"] == "yi" and zones["c2"]["community_id"] == 2)
check("甲区初始生效限制 P、Q（顺序稳定）", zones["c1"]["active_codes"] == ["P", "Q"],
      str(zones["c1"]["active_codes"]))
check("乙区初始生效限制仅 R", zones["c2"]["active_codes"] == ["R"], str(zones["c2"]["active_codes"]))
check("modjia 是 c1 审核员", zones["c1"]["is_moderator"] is True)
check("modjia 不是 c2 审核员", zones["c2"]["is_moderator"] is False)

# ---- 2. 紧凑状态：不含原文 clauses，records 含已提交裁定 ----
r = client.get("/api/console/zones/c1/state", headers=h_modjia)
check("c1 state 200", r.status_code == 200, r.text)
st1 = r.json()
check("state 不携带整份原文 clauses", "clauses" not in st1 and all("clauses" not in a for a in st1["active"]))
check("c1 闸门初始 blocked P+Q", [b["code"] for b in st1["gate"]["blockers"]] == ["P", "Q"])
check("已办记录包含种子已提交裁定(review_decision)",
      any(rec["kind"] == "review_decision" and rec["original_key"] == "c1" for rec in st1["records"]),
      str([(x["kind"], x.get("action_label")) for x in st1["records"]]))
check("已办记录每条都指向当前区原文键 c1", all(rec["original_key"] == "c1" for rec in st1["records"]))

# ---- 3. 裁定原文按需获取：内容/规模与冻结复现一致，且受审核员权限保护 ----
r = client.get("/api/console/zones/c1/ruling?delay_ms=0", headers=h_modjia)
check("c1 原文 200", r.status_code == 200, r.text)
doc1 = r.json()
check("c1 原文 1800 条", doc1["clause_count"] == 1800 and len(doc1["clauses"]) == 1800)
check("c1 首条关键内容 Q-17", "甲区裁定 Q-17" in doc1["clauses"][0] and "撤销 P 后，Q 仍限制" in doc1["clauses"][0],
      doc1["clauses"][0][:80])
check("c1 原文响应体约 187KiB", 180_000 < len(r.content) < 200_000, str(len(r.content)))
r = client.get("/api/console/zones/c2/ruling?delay_ms=0", headers=h_modyi)
doc2 = r.json()
check("c2 原文首条关键内容 R-24", "乙区裁定 R-24" in doc2["clauses"][0] and "不受甲区复核影响" in doc2["clauses"][0],
      doc2["clauses"][0][:80])
check("ben（被限制作者）不能打开复核台原文 403",
      client.get("/api/console/zones/c1/ruling?delay_ms=0", headers=h_ben).status_code == 403)
check("未登录访问原文 401",
      client.get("/api/console/zones/c1/ruling?delay_ms=0").status_code == 401)

# ---- 4. 真实投稿闸门：P+Q 同时拦截，错误列出全部限制 ----
r = client.post("/api/posts", headers=h_ben, json={
    "title": "1714 初始投稿（应被 P/Q 拦）", "body": "甲区活动公告栏投稿正文，用于验证独立限制闸门。",
    "community_ids": [1]})
check("撤销前 ben 投甲区被 403", r.status_code == 403, f"{r.status_code} {r.text}")
detail = r.json()["detail"]
check("拒绝原因同时列出 P 与 Q", "P" in detail and "Q" in detail and "Q-17" in detail, detail[:200])

# 乙区 R 同期生效，ben 投乙同样被拦
r = client.post("/api/posts", headers=h_ben, json={
    "title": "1714 乙区投稿（应被 R 拦）", "body": "乙区读书讨论栏投稿正文。", "community_ids": [2]})
check("ben 投乙区被 R 拦截 403", r.status_code == 403 and "R-24" in r.json()["detail"], r.text[:200])

# ---- 5. 撤销 P：只影响 P；Q 仍拒绝；c2 R 不受影响 ----
r = client.post("/api/console/zones/c1/restrictions/P/revoke", headers=h_modjia, json={"reason": "测试：仅撤销 P"})
check("modjia 撤销 P 200", r.status_code == 200, r.text)
after_p = r.json()
check("撤销 P 后 active 仅剩 Q", [a["code"] for a in after_p["active"]] == ["Q"],
      str([a["code"] for a in after_p["active"]]))
check("撤销响应闸门仍 allowed=false 且 blockers=[Q]",
      after_p["gate"]["allowed"] is False and [b["code"] for b in after_p["gate"]["blockers"]] == ["Q"])
r = client.post("/api/console/zones/c1/posting-check", headers=h_modjia)
check("posting-check 仍因 Q 拒绝", r.status_code == 200 and [b["code"] for b in r.json()["blockers"]] == ["Q"])
r = client.post("/api/posts", headers=h_ben, json={
    "title": "1714 撤P后投稿（应仍被 Q 拦）", "body": "验证撤销 P 不跳过 Q 判断。", "community_ids": [1]})
check("撤 P 后 ben 投甲区仍被 Q 拒绝", r.status_code == 403 and "Q" in r.json()["detail"], r.text[:200])

# 重复撤销 P → 409
r = client.post("/api/console/zones/c1/restrictions/P/revoke", headers=h_modjia, json={})
check("重复撤销 P 返回 409", r.status_code == 409, str(r.status_code))
# 非审核员不能撤销
r = client.post("/api/console/zones/c1/restrictions/Q/revoke", headers=h_ben, json={})
check("ben 无权撤销限制 403", r.status_code == 403, str(r.status_code))
# modjia 不能操作乙区（跨区权限隔离）
r = client.post("/api/console/zones/c2/restrictions/R/revoke", headers=h_modjia, json={})
check("modjia 不能撤销乙区 R（403）", r.status_code == 403, str(r.status_code))

# 乙区状态：R 仍 active
r = client.get("/api/console/zones/c2/state", headers=h_modyi)
check("甲区撤 P 后乙区 R 仍生效", [a["code"] for a in r.json()["active"]] == ["R"])

# ---- 6. 撤销 Q（karen 也可操作，甲区审核员）→ 甲区闸门放开，真实投稿送审 ----
r = client.post("/api/console/zones/c1/restrictions/Q/revoke", headers=h_karen, json={"reason": "测试：Q 也撤销"})
check("karen 撤销 Q 200", r.status_code == 200, r.text)
check("Q 撤销后甲区 active 为空", r.json()["active"] == [])
check("Q 撤销后闸门 allowed=true（可送审）", r.json()["gate"]["allowed"] is True)

r = client.post("/api/posts", headers=h_ben, json={
    "title": "1714 撤Q后本方投稿（应送审）",
    "body": "P 与 Q 均已撤销，这篇甲区活动公告栏投稿应进入审核队列。",
    "community_ids": [1]})
check("Q 撤销后 ben 投甲区成功 200", r.status_code == 200, r.text[:300])
new_post = r.json()
jia_share = next((s for s in new_post["shares"] if s["community_id"] == 1), None)
check("成功投稿在甲区生成 pending 分享", jia_share is not None and jia_share["status"] == "pending")

# 该稿确实进入既有稿件审核队列，modjia 可推进裁定（当前社区=甲）
q = client.get("/api/communities/1/review-queue", headers=h_modjia).json()
item = next((x for x in q if x["post_id"] == new_post["id"] and x["status"] == "pending"), None)
check("新稿出现在甲区审核队列（待审）", item is not None)
r = client.post(f"/api/review-items/{item['id']}/decision", headers=h_modjia,
                json={"approve": True, "reason": "1714 验证：限制解除后批准"})
check("modjia 在甲区推进裁定（批准）200", r.status_code == 200 and r.json()["status"] == "approved", r.text[:200])
sh = client.get(f"/api/shares/{jia_share['share_id']}", headers=h_modjia).json()
check("甲区分享随批准公开 active", sh["status"] == "active" and sh["display_mode"] == "full")

# ---- 7. 乙区 R 始终未撤销：ben 投乙仍被拦；modyi 可在乙区推进一条既有/新待审裁定 ----
r = client.post("/api/posts", headers=h_ben, json={
    "title": "1714 乙区仍被R拦", "body": "R 同期仍生效。", "community_ids": [2]})
check("全流程后 ben 投乙区仍被 R 拒绝", r.status_code == 403 and "R-24" in r.json()["detail"])

# gina（乙区成员、无限制）投乙区 → modyi 在当前社区乙区推进裁定
h_gina = login("gina")
r = client.post("/api/posts", headers=h_gina, json={
    "title": "1714 乙区读书分享会预告", "body": "本周四晚线上共读《街角书店》第四章，欢迎乙区邻居参加。",
    "community_ids": [2]})
check("gina 投乙区成功（无限制账号不受影响）", r.status_code == 200, r.text[:200])
gina_post = r.json()
yi_share = next(s for s in gina_post["shares"] if s["community_id"] == 2)
q2 = client.get("/api/communities/2/review-queue", headers=h_modyi).json()
item2 = next(x for x in q2 if x["post_id"] == gina_post["id"] and x["status"] == "pending")
r = client.post(f"/api/review-items/{item2['id']}/decision", headers=h_modyi,
                json={"approve": True, "reason": "1714 验证：乙区当前社区裁定推进"})
check("modyi 在乙区批准 gina 稿件（当前社区隔离正确）",
      r.status_code == 200 and r.json()["status"] == "approved", r.text[:200])

# ---- 8. 既有基线不被新机制破坏：alice 投甲区仍成功 ----
r = client.post("/api/posts", headers=h_alice, json={
    "title": "1714 基线回归-alice甲区发帖", "body": "既有作者 alice 无投稿限制，应照常送审。",
    "community_ids": [1]})
check("既有账号 alice 甲区发帖不受限制功能影响", r.status_code == 200, r.text[:200])

# ---- 9. 已办记录可追溯撤销留痕 ----
r = client.get("/api/console/zones/c1/state", headers=h_modjia)
recs = r.json()["records"]
revoked_recs = [x for x in recs if x["kind"] == "restriction_revoked"]
check("c1 已办记录含 P、Q 两条撤销留痕",
      {x["code"] for x in revoked_recs} == {"P", "Q"}, str([(x["code"], x["day"]) for x in revoked_recs]))
check("撤销记录带处理人与理由", all(x["actor"] and x["reason"] for x in revoked_recs))

print(f"\n171-4 专项验证：{checks - len(fails)}/{checks} 通过")
if fails:
    print("失败项：")
    for f in fails:
        print(" -", f)
    raise SystemExit(1)
print("ALL_171_4_CHECKS_PASSED")
