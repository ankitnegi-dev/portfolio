export type ChatMessage = { role: "user" | "assistant"; content: string };

export type ChatBody = {
  message: string;
  history: ChatMessage[];
  page?: string;
};

export type ChatBodyResult =
  | { ok: true; body: ChatBody }
  | { ok: false; status: number; error: string };

export const MAX_MESSAGE_LENGTH = 500;
export const MAX_HISTORY_TURNS = 6;
export const MAX_HISTORY_CONTENT_LENGTH = 1000;

export function getClientIp(req: Request): string {
  const forwardedFor = req.headers.get("x-forwarded-for");
  return (
    forwardedFor?.split(",")[0]?.trim() ||
    req.headers.get("x-real-ip") ||
    "unknown"
  );
}

export function buildProxyHeaders(req: Request): Record<string, string> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Client-IP": getClientIp(req),
  };

  const secret = process.env.PROXY_SECRET;
  if (secret) headers["X-Proxy-Secret"] = secret;

  return headers;
}

function isChatMessage(turn: unknown): turn is ChatMessage {
  if (typeof turn !== "object" || turn === null) return false;
  const candidate = turn as { role?: unknown; content?: unknown };
  return (
    (candidate.role === "user" || candidate.role === "assistant") &&
    typeof candidate.content === "string"
  );
}

export function parseChatBody(raw: unknown): ChatBodyResult {
  if (typeof raw !== "object" || raw === null) {
    return { ok: false, status: 400, error: "Invalid request body" };
  }

  const body = raw as { message?: unknown; history?: unknown; page?: unknown };

  if (!body.message || typeof body.message !== "string") {
    return { ok: false, status: 400, error: "Missing 'message'" };
  }

  if (body.message.length > MAX_MESSAGE_LENGTH) {
    return {
      ok: false,
      status: 400,
      error: `Message must be ${MAX_MESSAGE_LENGTH} characters or fewer`,
    };
  }

  const history = (Array.isArray(body.history) ? body.history : [])
    .filter(isChatMessage)
    .slice(-MAX_HISTORY_TURNS)
    .map((turn) => ({
      role: turn.role,
      content: turn.content.slice(0, MAX_HISTORY_CONTENT_LENGTH),
    }));

  return {
    ok: true,
    body: {
      message: body.message,
      history,
      ...(typeof body.page === "string" ? { page: body.page } : {}),
    },
  };
}
