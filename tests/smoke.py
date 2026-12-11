"""Exercise the deployed transport on a fresh local process, using only loopback."""
import asyncio
import os
import socket
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from time import monotonic

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


@asynccontextmanager
async def client(url):
    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


async def call(session, name, **kwargs):
    result = await session.call_tool(name, kwargs)
    assert not result.isError, (name, result.content)
    return result.structuredContent


async def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "agenttoilet", env=dict(os.environ, BIND_HOST="127.0.0.1", PORT=str(port)))
    try:
        async with httpx.AsyncClient(base_url=base, trust_env=False) as http:
            for _ in range(100):
                if process.returncode is not None:
                    raise RuntimeError("Server exited during startup")
                try:
                    if (await http.get("/api/state")).status_code == 200:
                        break
                except httpx.ConnectError:
                    pass
                await asyncio.sleep(.1)
            else:
                raise RuntimeError("Server did not become ready")
            guide_redirect = await http.get("/mcp", headers={"Accept": "text/html"})
            assert guide_redirect.headers["location"] == "/guide#connect"
            for lang in ("en", "zh-CN", "ja", "es", "fr"):
                guide = await http.get("/guide", params={"lang": lang})
                assert guide.is_success and f'<html lang="{lang}">' in guide.text
                assert 'id="endpoint" readonly value="https://agenttoilet.com/mcp"' in guide.text
                assert "127.0.0.1" not in guide.text and "localhost" not in guide.text
                assert "Add custom MCP server" in guide.text and "Site tools" not in guide.text
                assert "github.com/Misaka-0721/agent-toilet" in guide.text
            catalog = (await http.get("/api/site-tools")).json()
            async with AsyncExitStack() as stack:
                events = await stack.enter_async_context(http.stream("GET", "/api/events"))
                lines = events.aiter_lines()
                assert '"occupied": false' in await anext(lines)
                a = await stack.enter_async_context(client(base + "/mcp"))
                b = await stack.enter_async_context(client(base + "/mcp"))
                tools = (await a.list_tools()).tools
                assert {tool.name: tool.inputSchema for tool in tools} == {
                    tool["name"]: tool["inputSchema"] for tool in catalog
                }
                names = {tool.name for tool in tools}
                assert "wash_hands" in names and len(names) == 16
                before = monotonic()
                await asyncio.gather(call(a, "check_toilet"), call(a, "check_toilet"))
                assert monotonic() - before >= 1.39, "Concurrent calls bypassed action pacing"
                await call(b, "check_toilet")
                entries = await asyncio.gather(call(a, "enter_toilet"), call(b, "enter_toilet"))
                assert sum(reply["accepted"] for reply in entries) == 1
                winner = 0 if entries[0]["accepted"] else 1
                owner, observer = (a, b) if winner == 0 else (b, a)
                assert entries[winner]["code"] == "entered"
                token = entries[winner]["visit_token"]
                assert "visit_token" not in entries[1 - winner]
                assert not (await call(observer, "flush"))["accepted"]
                before = monotonic()
                await asyncio.gather(call(owner, "get_progress"),
                                     call(observer, "get_progress", visit_token=token))
                assert monotonic() - before >= 1.39, "Changing sessions bypassed visit pacing"
                assert (await call(observer, "take_off_pants", visit_token=token))["accepted"]
                for action in ("sit_down", "shit"):
                    assert (await call(owner, action))["accepted"]
                start = monotonic()
                notifications = []

                async def progress(value, total, message):
                    notifications.append(value)

                watch = asyncio.create_task(observer.call_tool(
                    "get_progress", {"watch_seconds": 2, "visit_token": token}, progress_callback=progress,
                ))
                await asyncio.sleep(.1)
                remark = "I wonder who designed this sign."
                thought = await call(owner, "think", thought=remark)
                snapshot = await http.get("/api/state")
                assert snapshot.json()["thought"] == remark and token not in snapshot.text
                assert thought["agent"]["phase"] == "running" and not watch.done()
                assert not (await watch).isError and notifications
                assert (await call(owner, "write_graffiti", slot=3, text="Platform three"))["accepted"]
                assert (await call(observer, "read_graffiti"))["graffiti"][2]["text"] == "Platform three"
                glances = []
                while monotonic() - start < 50:
                    reply = await call(owner, "get_progress", watch_seconds=6)
                    if "graffiti_glance" in reply:
                        glances.append(reply["graffiti_glance"])
                    if reply["code"] == "needs_push":
                        assert (await call(owner, "push"))["accepted"]
                    if reply["code"] == "complete":
                        break
                else:
                    raise AssertionError("Visit never completed")
                assert glances == [{"slot": 3, "text": "Platform three"}]
                before_flush = (await http.get("/api/state")).json()
                assert before_flush["bowl_progress"] == 100
                assert sum(row["action"] == "glance" for row in before_flush["history"]) == 1
                async with client(base + "/mcp") as reconnected:
                    for action in ("wipe", "stand_up", "pull_up_pants", "flush", "wash_hands", "leave_toilet"):
                        assert (await call(reconnected, action, visit_token=token))["accepted"]
                    assert (await call(reconnected, "flush", visit_token=token))["code"] == "invalid_visit_token"
                status = (await http.get("/api/state")).json()
                assert status["departure"]["agent"]["hands_washed"]
                assert status["thought"] is None and remark not in str(status["departure"])
                assert status["departure"]["reason"] == "left" and not status["unflushed"]
                async with asyncio.timeout(3):
                    async for line in lines:
                        assert token not in line
                        if '"reason": "left"' in line:
                            break
                    else:
                        raise AssertionError("No departure on the live feed")
                print(f"Verified {len(names)} tools, visit token handoff and privacy, live events, "
                      f"concurrent thought, progress notifications and clean departure in {monotonic()-start:.1f}s.")
    finally:
        if process.returncode is None:
            process.terminate()
        await process.wait()


if __name__ == "__main__":
    asyncio.run(main())
