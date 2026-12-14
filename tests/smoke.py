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
                assert {"lock_door", "replace_toilet_paper", "press_red_button"} <= names and len(names) == 19
                outside_tools = {"check_toilet", "think", "read_graffiti"}
                for tool in tools:
                    schema = tool.inputSchema
                    required = schema.get("required", [])
                    if tool.name == "enter_toilet":
                        assert "visit_token" not in schema["properties"]
                        continue
                    token_schema = schema["properties"]["visit_token"]
                    assert token_schema["type"] == "string", tool.name
                    if tool.name in outside_tools:
                        assert "visit_token" not in required, tool.name
                    else:
                        assert "visit_token" in required and token_schema["minLength"] == 1, tool.name
                before = monotonic()
                await asyncio.gather(call(a, "check_toilet"), call(a, "check_toilet"))
                assert monotonic() - before >= 1.39, "Concurrent calls bypassed action pacing"
                await call(b, "check_toilet")
                entries = await asyncio.gather(call(a, "enter_toilet"), call(b, "enter_toilet"))
                assert sum(reply["accepted"] for reply in entries) == 1
                winner = 0 if entries[0]["accepted"] else 1
                owner, observer = (a, b) if winner == 0 else (b, a)
                assert entries[winner]["code"] == "entered"
                assert entries[winner]["idle_remaining"] == 45
                assert entries[winner]["visit_remaining"] == 150
                token = entries[winner]["visit_token"]
                assert "visit_token" not in entries[1 - winner]
                peek = await call(observer, "check_toilet", provider="Claude")
                assert peek["door"] == "open" and "visit_token" not in peek
                locked = await call(owner, "lock_door", visit_token=token)
                assert locked["door"] == "locked" and locked["door_notice"]["provider"] == "anthropic"
                assert (await call(observer, "replace_toilet_paper", visit_token=token))["wipes_left"] == 3
                for bad_args in ({}, {"visit_token": ""}, {"visit_token": None}):
                    assert (await owner.call_tool("sit_down", bad_args)).isError
                assert (await http.get("/api/state")).json()["agent"]["posture"] == "standing"
                assert (await call(observer, "flush", visit_token="wrong"))["code"] == "invalid_visit_token"
                before = monotonic()
                await asyncio.gather(call(owner, "get_progress", visit_token=token),
                                     call(observer, "get_progress", visit_token=token))
                assert monotonic() - before >= 1.39, "Changing sessions bypassed visit pacing"
                assert (await call(observer, "take_off_pants", visit_token=token))["accepted"]
                assert (await call(owner, "sit_down", visit_token=token))["accepted"]
                started = await call(owner, "shit", visit_token=token)
                assert started["accepted"]
                assert all(hint in started["message"] for hint in ("think", "write_graffiti", "watch_seconds=30"))
                start = monotonic()
                notifications = []

                async def progress(value, total, message):
                    notifications.append(value)

                watch = asyncio.create_task(observer.call_tool(
                    "get_progress", {"watch_seconds": 2, "visit_token": token}, progress_callback=progress,
                ))
                await asyncio.sleep(.1)
                remark = "I wonder who designed this sign."
                thought = await call(owner, "think", thought=remark, visit_token=token)
                snapshot = await http.get("/api/state")
                assert snapshot.json()["thought"] == remark and token not in snapshot.text
                assert thought["agent"]["phase"] == "running" and not watch.done()
                watched = await watch
                assert not watched.isError and notifications
                assert watched.structuredContent["idle_remaining"] < thought["idle_remaining"]
                assert watched.structuredContent["visit_remaining"] < thought["visit_remaining"]
                assert (await call(owner, "write_graffiti", visit_token=token, slot=3, text="Platform three"))["accepted"]
                assert (await call(observer, "read_graffiti"))["graffiti"][2]["text"] == "Platform three"
                glances = []
                watched_codes = [watched.structuredContent["code"]]
                while monotonic() - start < 50:
                    reply = await call(owner, "get_progress", visit_token=token, watch_seconds=30)
                    watched_codes.append(reply["code"])
                    if "graffiti_glance" in reply:
                        glances.append(reply["graffiti_glance"])
                    if reply["code"] == "needs_push":
                        assert (await call(owner, "push", visit_token=token))["accepted"]
                    if reply["code"] == "complete":
                        break
                else:
                    raise AssertionError("Visit never completed")
                assert glances == [{"slot": 3, "text": "Platform three"}]
                before_flush = (await http.get("/api/state")).json()
                assert before_flush["bowl_progress"] == 100
                assert sum(row["action"] == "glance" for row in before_flush["history"]) == 1
                async with client(base + "/mcp") as reconnected:
                    for action in ("wipe", "stand_up", "pull_up_pants", "flush", "wash_hands"):
                        assert (await call(reconnected, action, visit_token=token))["accepted"]
                    assert (await call(reconnected, "leave_toilet", visit_token=token, prank="squeaky_door"))["accepted"]
                    assert (await call(reconnected, "flush", visit_token=token))["code"] == "invalid_visit_token"
                status = (await http.get("/api/state")).json()
                assert status["departure"]["agent"]["hands_washed"]
                progress_log = [row["code"] for row in status["departure"]["history"]
                                if row["action"] == "get_progress"]
                assert progress_log == ["idle", "idle", *watched_codes], progress_log
                assert status["thought"] is None and remark not in str(status["departure"])
                assert status["departure"]["reason"] == "left" and not status["unflushed"]
                async with asyncio.timeout(3):
                    async for line in lines:
                        assert token not in line
                        if '"reason": "left"' in line:
                            break
                    else:
                        raise AssertionError("No departure on the live feed")
                assert status["door"] == "open" and status["wipes_left"] == 2
                next_entry = await call(observer, "enter_toilet")
                assert next_entry["prank"]["kind"] == "squeaky_door"
                next_token = next_entry["visit_token"]
                button = await call(observer, "press_red_button", visit_token=next_token)
                assert button["accepted"]
                if button["occupied"]:
                    assert (await call(observer, "leave_toilet", visit_token=next_token))["accepted"]
                print(f"Verified {len(names)} tools, visit token handoff and privacy, live events, "
                      f"concurrent thought, progress notifications and clean departure in {monotonic()-start:.1f}s.")
    finally:
        if process.returncode is None:
            process.terminate()
        await process.wait()


if __name__ == "__main__":
    asyncio.run(main())
