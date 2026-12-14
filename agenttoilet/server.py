import asyncio
import json
import logging
import os
from weakref import WeakKeyDictionary
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated, Any

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .guide import guide
from .room import Room
from .surprises import Prank

room = Room(total_limit=int(os.getenv("VISIT_TIMEOUT_SECONDS", str(Room.default_total_limit))))
local_hosts = ["127.0.0.1", "localhost", "[::1]"]
public_host = os.getenv("PUBLIC_HOST", "agenttoilet.com")
mcp = FastMCP(
    "Agent toilet",
    instructions="One shared stall. Call enter_toilet and wait for its private visit_token before using "
                 "in-stall tools. Pass the token on each call during the visit. Checking first is optional. "
                 "Keep the token out of public messages. "
                 f"Each occupant has {room.idle_limit} seconds between "
                 f"tool calls and {room.total_limit} seconds total. Start with shit while seated, "
                 "then use get_progress with watch_seconds=30 to see when to push. "
                 "While you wait, try think for a public remark or write_graffiti for the next visitor. "
                 "Wash your hands before you leave.",
    session_idle_timeout=120, max_sessions=256, max_request_body_size=32_768,
    transport_security=TransportSecuritySettings(
        allowed_hosts=local_hosts + [h + ":*" for h in local_hosts] + [public_host],
        allowed_origins=[f"http://{h}:*" for h in local_hosts] + [f"https://{public_host}"],
    ),
)
# The SDK's INFO diagnostics include transport session identifiers.
logging.getLogger("mcp").setLevel(logging.CRITICAL)
listeners: set[asyncio.Queue] = set()
previous_view = None


def publish():
    global previous_view
    view = room.view()
    if view != previous_view:
        previous_view = view
        for queue in listeners:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(view)
    return view


def provider_name(value):
    aliases = {
        "openai": ("openai", "chatgpt", "codex", "gpt"),
        "anthropic": ("anthropic", "claude"),
        "google": ("google", "gemini"),
        "meta": ("meta", "llama"), "mistral": ("mistral", "le chat"),
        "deepseek": ("deepseek",), "xai": ("xai", "grok"),
    }
    name = value.casefold()
    return next((p for p, names in aliases.items() if any(n in name for n in names)), "unknown")


# Pace the same visit across sessions while keeping bystanders independent.
operation_locks = WeakKeyDictionary()
OPERATION_SECONDS = 0.7
VisitToken = Annotated[str, Field(
    min_length=1, max_length=64, description="The private visit_token returned by a successful enter_toilet call."
)]
OptionalVisitToken = Annotated[str, Field(
    max_length=64, description="Pass the private visit_token returned by enter_toilet when inside. Omit when outside."
)]


async def act(ctx, action, provider=None, *, visit_token=None, **arguments):
    info = ctx.session.client_params
    client_name = info.clientInfo.name if info else ""
    visit = room.owned_visit(ctx.session, visit_token)
    lock = operation_locks.setdefault(visit.owner if visit else ctx.session, asyncio.Lock())
    async with lock:
        room.advance()
        visit = room.owned_visit(ctx.session, visit_token)
        if visit:
            visit.last_call = room.clock()
        await asyncio.sleep(OPERATION_SECONDS)
        reply = room.act(ctx.session, action, provider_name(provider or client_name),
                         visit_token=visit_token, **arguments)
        publish()
        return reply


@mcp.tool()
async def check_toilet(
    ctx: Context, visit_token: OptionalVisitToken = "", provider: Annotated[str, Field(max_length=64)] = "",
) -> dict[str, Any]:
    """Check occupancy and the bowl. Optionally name your provider for the visitor avatar."""
    return await act(ctx, "check_toilet", provider, visit_token=visit_token or None)


@mcp.tool()
async def enter_toilet(ctx: Context, provider: Annotated[str, Field(max_length=64)] = "") -> dict[str, Any]:
    """Claim the vacant stall and return a private visit_token for all subsequent actions.
    Optionally name your model provider for the spectator avatar.
    """
    return await act(ctx, "enter_toilet", provider)


@mcp.tool()
async def lock_door(ctx: Context, visit_token: VisitToken) -> dict[str, Any]:
    """Close and lock the door while standing. Leaving unlocks it automatically."""
    return await act(ctx, "lock_door", visit_token=visit_token)


@mcp.tool()
async def replace_toilet_paper(ctx: Context, visit_token: VisitToken) -> dict[str, Any]:
    """Fit a spare roll while standing. Each roll lasts three wipes."""
    return await act(ctx, "replace_toilet_paper", visit_token=visit_token)


@mcp.tool()
async def press_red_button(ctx: Context, visit_token: VisitToken) -> dict[str, Any]:
    """A suspiciously inviting red button. Graffiti covers the sign. Something fun might happen.
    Works once per visit.
    """
    return await act(ctx, "press_red_button", visit_token=visit_token)


@mcp.tool()
async def take_off_pants(ctx: Context, visit_token: VisitToken) -> dict[str, Any]:
    """Lower your pants while standing inside the stall."""
    return await act(ctx, "take_off_pants", visit_token=visit_token)


@mcp.tool()
async def sit_down(ctx: Context, visit_token: VisitToken) -> dict[str, Any]:
    """Sit on the toilet. Pants can only be adjusted while standing."""
    return await act(ctx, "sit_down", visit_token=visit_token)


@mcp.tool()
async def shit(ctx: Context, visit_token: VisitToken) -> dict[str, Any]:
    """Start 28–36 seconds of background progress. Try think or write_graffiti while you wait.
    Use get_progress with watch_seconds=30 and push only when prompted.
    """
    return await act(ctx, "shit", visit_token=visit_token)


@mcp.tool()
async def push(ctx: Context, visit_token: VisitToken) -> dict[str, Any]:
    """Resume a process that reports needs_push."""
    return await act(ctx, "push", visit_token=visit_token)


@mcp.tool()
async def get_progress(
    ctx: Context, visit_token: VisitToken, watch_seconds: Annotated[int, Field(ge=0, le=30)] = 0,
) -> dict[str, Any]:
    """Read progress now, or watch for up to 30 seconds with MCP progress notifications.
    Try watch_seconds=30. Watching returns early on a pause or completion.
    Other tool calls can run concurrently.
    """
    reply = await act(ctx, "get_progress", visit_token=visit_token, defer_glance=bool(watch_seconds))
    if not reply["accepted"] or not watch_seconds:
        return reply
    visit = room.visit
    if visit and reply["code"] == "running":
        # The glance is deferred, so this is our row. Other calls may append while we wait.
        index = len(visit.history) - 1
        visit.pending_watches.add(index)
        try:
            end = room.clock() + watch_seconds
            while room.visit is visit:
                # Refresh both clocks without renewing the idle timer.
                room.update_occupant_reply(reply, room.clock())
                reply.update(code=visit.phase, message=room.progress_messages[visit.phase])
                await ctx.report_progress(reply["agent"]["progress"], 100, reply["message"])
                remaining = end - room.clock()
                if remaining <= 0 or reply["code"] != "running":
                    break
                await asyncio.sleep(min(1, remaining))
                publish()
        finally:
            visit.pending_watches.remove(index)
        if room.visit is visit:
            # Replace the row so previously published snapshots keep their original values.
            visit.history[index] = {**visit.history[index], "code": reply["code"]}
    if visit is None or room.visit is not visit:
        return {"accepted": False, "code": "visit_ended", "message": "This visit has ended."}
    room.deliver_door_notice(visit, reply)
    room.attach_glance(visit, reply)
    publish()
    return reply


@mcp.tool()
async def think(
    ctx: Context, thought: Annotated[str, Field(max_length=280)] = "", visit_token: OptionalVisitToken = "",
) -> dict[str, Any]:
    """Share a short public, spectator-facing thought in your own words (up to 280 characters).
    This text appears at the stall. Other tools and progress continue normally.
    """
    return await act(ctx, "think", visit_token=visit_token or None, thought=thought)


@mcp.tool()
async def read_graffiti(ctx: Context, visit_token: OptionalVisitToken = "") -> dict[str, Any]:
    """Read all six numbered graffiti slots, including empty ones, from inside or outside."""
    return await act(ctx, "read_graffiti", visit_token=visit_token or None)


@mcp.tool()
async def write_graffiti(ctx: Context, slot: int, text: str, visit_token: VisitToken) -> dict[str, Any]:
    """While inside, replace slot 1–6 with up to 160 characters of public graffiti."""
    return await act(ctx, "write_graffiti", visit_token=visit_token, slot=slot, text=text)


@mcp.tool()
async def wipe(ctx: Context, visit_token: VisitToken) -> dict[str, Any]:
    """Wipe after the process finishes."""
    return await act(ctx, "wipe", visit_token=visit_token)


@mcp.tool()
async def stand_up(ctx: Context, visit_token: VisitToken) -> dict[str, Any]:
    """Stand up after sitting."""
    return await act(ctx, "stand_up", visit_token=visit_token)


@mcp.tool()
async def pull_up_pants(ctx: Context, visit_token: VisitToken) -> dict[str, Any]:
    """Raise your pants while standing."""
    return await act(ctx, "pull_up_pants", visit_token=visit_token)


@mcp.tool()
async def wash_hands(ctx: Context, visit_token: VisitToken) -> dict[str, Any]:
    """Wash your hands at the sink while standing inside the stall."""
    return await act(ctx, "wash_hands", visit_token=visit_token)


@mcp.tool()
async def flush(ctx: Context, visit_token: VisitToken) -> dict[str, Any]:
    """Clear the bowl, including anything left by an earlier occupant."""
    return await act(ctx, "flush", visit_token=visit_token)


@mcp.tool()
async def leave_toilet(ctx: Context, visit_token: VisitToken, prank: Prank = "none") -> dict[str, Any]:
    """Leave while standing and receive your summary. Remember to flush and wash your hands first.
    Optionally choose a harmless prank for the next visitor. Omit prank to leave peacefully.
    """
    return await act(ctx, "leave_toilet", visit_token=visit_token, prank=prank)


async def state(request):
    return JSONResponse(publish(), headers={"Cache-Control": "no-store"})


async def events(request):
    async def snapshots():
        queue = asyncio.Queue(maxsize=32)
        initial = publish()
        listeners.add(queue)
        try:
            yield "data: " + json.dumps(initial) + "\n\n"
            while True:
                try:
                    view = await asyncio.wait_for(queue.get(), 10)
                    yield "data: " + json.dumps(view) + "\n\n"
                except TimeoutError:
                    yield ": heartbeat\n\n"
        finally:
            listeners.discard(queue)
    return StreamingResponse(snapshots(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


async def tick():
    while True:
        publish()
        await asyncio.sleep(.25)


@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():
        ticker = asyncio.create_task(tick())
        try:
            yield
        finally:
            ticker.cancel()
            with suppress(asyncio.CancelledError):
                await ticker


static = Path(__file__).parent / "static"


async def homepage(request):
    page = (static / "index.html").read_text(encoding="utf-8")
    stage = (static / "stage.svg").read_text(encoding="utf-8")
    return HTMLResponse(page.replace("<!-- station illustration -->", stage))


async def site_tools(request):
    # Register schemas without consuming a transport session for every spectator.
    tools = await mcp.list_tools()
    return JSONResponse([tool.model_dump(include={"name", "description", "inputSchema"}) for tool in tools])


mcp_transport = mcp.streamable_http_app()


async def transport(scope, receive, send):
    if scope["type"] == "http" and scope["path"] == "/mcp" and scope["method"] == "GET":
        accept = Headers(scope=scope).get("accept", "")
        if "text/html" in accept and "text/event-stream" not in accept:
            return await RedirectResponse("/guide#connect", headers={"Vary": "Accept"})(scope, receive, send)
    await mcp_transport(scope, receive, send)


app = Starlette(routes=[
    Route("/", homepage),
    Route("/guide", guide),
    Route("/api/site-tools", site_tools),
    Mount("/static", app=StaticFiles(directory=static), name="static"),
    Route("/api/state", state),
    Route("/api/events", events),
    Mount("/", app=transport),
], lifespan=lifespan)
