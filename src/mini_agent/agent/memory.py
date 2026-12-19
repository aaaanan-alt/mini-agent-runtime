import re
from itertools import groupby

from sqlalchemy import or_, select

from mini_agent.db.models import messages as m
from mini_agent.db.models import runs as r
from mini_agent.db.models import sessions as s
from mini_agent.db.repositories.messages import message_dict
from mini_agent.db.repositories.sessions import owned

TOPICS = {
    "学校": ("学校", "大学", "学院", "就读", "毕业于"),
    "口味": ("口味", "喜欢吃", "不吃", "忌口", "过敏", "偏好"),
    "名字": ("我叫", "叫我", "改名", "名字", "姓名"),
    "项目": ("项目", "推荐", "仓库"),
}


def keywords(text):
    related = []
    for label, aliases in TOPICS.items():
        if label in text or (label == "名字" and "叫什么" in text):
            related.extend(aliases)

    if not related and not re.search(
        r"我的|上回|原来|曾经|建议过|推荐过|刚刚|之前|以前|上次|还记得|最早|刚才|曾经|哪天|我叫|叫什么|\d{4}-",
        text,
    ):
        return []
    words = re.findall(r"\d{4}-\d\d-\d\d|[a-zA-Z0-9]{2,}|[\u4e00-\u9fff]{2,}", text)
    terms = [
        w
        for word in words
        for w in (
            [word]
            if word.isascii()
            else [word[i : i + 2] for i in range(len(word) - 1)]
        )
    ]
    return list(
        dict.fromkeys(
            w
            for w in related + terms
            if w
            not in {
                "我的",
                "你给",
                "之前",
                "以前",
                "还记",
                "记得",
                "什么",
                "上次",
                "刚才",
            }
        )
    )[:10]


def rank_refs(rows, terms):
    def score(row):
        content = row["content"]
        correction = row["role"] == "user" and re.search(
            "更正|改成|改名|现在叫|改为|不再", content
        )
        return (
            sum(k in content for k in terms) + (2 if correction else 0),
            row["sequence"],
        )

    top = sorted(rows, key=score, reverse=True)[:3]
    refs = []
    for row in sorted(top, key=lambda r: r["sequence"]):
        content = row["content"]
        start = max(
            0, min((content.find(k) for k in terms if k in content), default=0) - 50
        )
        role = "用户" if row["role"] == "user" else "助手回答（未经核实）"
        refs.append(
            f"{role} 消息 {row['sequence']}（UTC {row['created_at']}） {content[start : start + 180]}"
        )
    return refs


async def load(store, run, user):
    sid = run["session_id"]
    async with store.read() as db:
        session = await owned(db, user, sid)
        boundary = session["summarized_until"]
        stmt = (
            select(m)
            .join(r, m.c.run_id == r.c.id)
            .where(
                m.c.session_id == sid,
                r.c.status == "COMPLETED",
                r.c.sequence < run["sequence"],
            )
        )
        rows = (
            await db.execute(stmt.where(m.c.sequence > boundary).order_by(m.c.sequence))
        ).mappings()
        groups = []
        for _, items in groupby(rows, key=lambda x: x["run_id"]):
            rows_in_run = list(items)
            groups.append(
                (rows_in_run[-1]["sequence"], [message_dict(x) for x in rows_in_run])
            )
        terms = keywords(run["user_input"])
        refs = []
        # 本轮可能首次触发压缩，先覆盖即将被移出窗口的旧消息。
        recent = store.settings.recent_runs
        cutoff = groups[-recent - 1][0] if len(groups) > recent else boundary
        if terms and cutoff:
            found = (
                await db.execute(
                    stmt.where(
                        m.c.sequence <= cutoff,
                        m.c.role.in_(("user", "assistant")),
                        m.c.tool_calls.is_(None),
                        or_(*(m.c.content.contains(k, autoescape=True) for k in terms)),
                    )
                    .order_by(m.c.sequence.desc())
                    .limit(20)
                )
            ).mappings()
            refs = rank_refs(list(found), terms)
    return groups, session["summary"] or "", boundary, refs


async def save(store, run, old, end, summary):
    async with store.write() as db:
        updated = await db.execute(
            s.update()
            .where(s.c.id == run["session_id"], s.c.summarized_until == old)
            .values(summary=summary, summarized_until=end)
        )
        if not updated.rowcount:
            raise RuntimeError("会话摘要已变更")
