// Session credentials live only in this tab. A spectator never initializes MCP.
let session;
let sequence = 0;

async function post(method, params, connection, signal) {
  const notification = method.startsWith("notifications/");
  const id = notification ? undefined : ++sequence;
  const headers = { "Content-Type": "application/json", Accept: "application/json, text/event-stream" };
  if (connection) {
    headers["Mcp-Session-Id"] = connection.id;
    headers["MCP-Protocol-Version"] = connection.version;
  }
  const response = await fetch("/mcp", {
    method: "POST", headers, signal,
    body: JSON.stringify({ jsonrpc: "2.0", id, method, params }),
  });
  if (!response.ok) {
    const error = new Error("MCP " + method + " returned HTTP " + response.status);
    error.status = response.status;
    throw error;
  }
  if (notification) return;
  let reply;
  if (response.headers.get("content-type")?.includes("text/event-stream")) {
    // The finite POST stream can contain keepalives and notifications before the reply.
    const events = (await response.text()).split(/\r?\n\r?\n/);
    for (const event of events) {
      const data = event.split(/\r?\n/).filter(line => line.startsWith("data:"))
        .map(line => line.slice(5).trimStart()).join("\n");
      if (data) {
        const message = JSON.parse(data);
        if (message.id === id) reply = message;
      }
    }
  } else {
    reply = await response.json();
  }
  if (reply?.id !== id || reply.error) throw new Error(reply?.error?.message || "Missing MCP reply");
  return { result: reply.result, sessionId: response.headers.get("Mcp-Session-Id") };
}

async function initialize() {
  const { result, sessionId } = await post("initialize", {
    protocolVersion: "2025-11-25", capabilities: {},
    clientInfo: { name: "Agent Toilet site tools", version: "1" },
  });
  if (!sessionId) throw new Error("MCP session could not be opened");
  const connection = { id: sessionId, version: result.protocolVersion };
  await post("notifications/initialized", {}, connection);
  return connection;
}

async function invoke(name, args, options) {
  session ??= initialize().catch(error => { session = undefined; throw error; });
  const pending = session;
  const connection = await pending;
  try {
    const { result } = await post("tools/call", { name, arguments: args }, connection, options?.signal);
    if (result.isError) throw new Error(result.content?.[0]?.text || "MCP tool call failed");
    return result.structuredContent ?? result.content;
  } catch (error) {
    // An expired session is replaced on the next call. Never replay a tool action.
    if (error.status === 404 && session === pending) session = undefined;
    throw error;
  }
}

const context = document.modelContext ?? navigator.modelContext;
if (context?.registerTool) {
  const catalog = await fetch("/api/site-tools");
  if (!catalog.ok) throw new Error("Unable to load station site tools");
  for (const tool of await catalog.json()) {
    await context.registerTool({
      ...tool,
      annotations: { untrustedContentHint: true },
      execute: (args, options) => invoke(tool.name, args, options),
    });
  }
}
