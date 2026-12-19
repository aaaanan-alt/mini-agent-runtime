import pytest
from httpx import ASGITransport, AsyncClient

from mini_agent.main import create_app


@pytest.mark.asyncio
async def test_windows(store):
    app = create_app(store.settings)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
    ):
        assert (await c.get("/sessions")).status_code == 401
        c.headers["X-User-ID"] = "alice"
        assert (await c.get("/sessions")).status_code == 401
        account = {"username": "alice", "password": "test-password"}
        registered = await c.post("/auth/register", json=account)
        assert registered.status_code == 200
        assert (await c.post("/auth/register", json=account)).status_code == 409
        c.headers["Authorization"] = "Bearer " + registered.json()["token"]

        async def window():
            r = await c.post("/sessions", json={})
            assert r.status_code == 201
            return "/sessions/" + r.json()["session_id"]

        a, b = await window(), await window()

        async def submit(path, text, key):
            r = await c.post(
                path + "/runs", headers={"Idempotency-Key": key}, json={"message": text}
            )
            assert r.status_code == 202, r.text
            return "/runs/" + r.json()["run_id"]

        q = "查广州明天天气，如果下雨提醒我带伞"
        first = await submit(a, q, "1")
        assert first == await submit(a, q, "1")
        assert (
            await c.post(
                a + "/runs", headers={"Idempotency-Key": "1"}, json={"message": "其他"}
            )
        ).status_code == 409
        assert (await c.post(a + "/runs", json={"message": " "})).status_code == 422
        await submit(b, "写周报，添加待办提交周报", "1")
        ra, rb = await submit(a, "刚才记了什么", "2"), await submit(b, "列出待办", "2")
        await app.state.queue.idle()
        for path, expected, excluded in [(ra, "带伞", "周报"), (rb, "周报", "带伞")]:
            answer = (await c.get(path)).json()
            assert answer["status"] == "COMPLETED", answer
            assert expected in answer["answer"] and excluded not in answer["answer"]
        assert len((await c.get("/sessions")).json()) == 2
        assert len((await c.get(a + "/runs")).json()) == 2
        assert (await c.get(a + "/messages")).json()[0]["content"] == q
        events = (await c.get(first + "/steps")).json()
        assert [x["step_index"] for x in events] == list(range(1, len(events) + 1))
        assert [
            x["metadata"]["tool"] for x in events if x["event_type"] == "TOOL_FINISHED"
        ] == ["weather", "todo"]
        assert q not in str(events)
        await submit(a, "我叫小许", "3")
        name = await submit(a, "我叫什么", "4")
        missing = await submit(b, "我叫什么", "4")
        city = await submit(a, "深圳呢", "5")
        await app.state.queue.idle()
        assert "小许" in (await c.get(name)).json()["answer"]
        assert "小许" not in (await c.get(missing)).json()["answer"]
        assert "晴" in (await c.get(city)).json()["answer"]
        assert (await c.get(a)).status_code == 200
        assert (await c.post("/auth/logout")).status_code == 204
        assert (await c.get("/sessions")).status_code == 401
        assert (
            await c.post("/auth/login", json={**account, "password": "wrong-password"})
        ).status_code == 401
        login = await c.post("/auth/login", json=account)
        c.headers["Authorization"] = "Bearer " + login.json()["token"]
        assert (await c.get(a)).status_code == 200
        other = await c.post("/auth/register", json={**account, "username": "bob"})
        c.headers["Authorization"] = "Bearer " + other.json()["token"]
        assert (await c.get("/sessions")).json() == []
        for path in [a, a + "/messages", a + "/runs", first, first + "/steps"]:
            assert (await c.get(path)).status_code == 404
        assert (await c.post(a + "/runs", json={"message": "越权"})).status_code == 404
