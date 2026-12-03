import { NextRequest, NextResponse } from "next/server";
import { buildProxyHeaders, parseChatBody } from "@/lib/chat-proxy";

export const maxDuration = 60;

const RAG_API_URL = process.env.RAG_API_URL;

function sseError(message: string) {
  return new Response(
    `data: ${JSON.stringify({ error: message })}\n\ndata: [DONE]\n\n`,
    { headers: { "Content-Type": "text/event-stream" } }
  );
}

export async function POST(req: NextRequest) {
  if (!RAG_API_URL) {
    return sseError("The assistant backend isn't configured yet.");
  }

  let raw: unknown;
  try {
    raw = await req.json();
  } catch {
    return NextResponse.json({ error: "Invalid request body" }, { status: 400 });
  }

  const parsed = parseChatBody(raw);
  if (!parsed.ok) {
    return NextResponse.json(
      { error: parsed.error },
      { status: parsed.status }
    );
  }

  try {
    const upstream = await fetch(`${RAG_API_URL}/chat/stream`, {
      method: "POST",
      headers: buildProxyHeaders(req),
      body: JSON.stringify({
        message: parsed.body.message,
        history: parsed.body.history,
        page: parsed.body.page,
      }),
    });

    if (!upstream.ok) {
      if (upstream.status === 429) {
        return NextResponse.json(
          {
            error:
              "I'm getting a lot of questions right now - give it a minute and try again.",
          },
          {
            status: 429,
            headers: {
              "Retry-After": upstream.headers.get("retry-after") ?? "60",
            },
          }
        );
      }

      if (upstream.status === 401) {
        return NextResponse.json(
          {
            error:
              "The assistant is temporarily unavailable. Please try again later.",
          },
          { status: 401 }
        );
      }

      return NextResponse.json(
        { error: "The assistant hit an error. Try again in a moment." },
        { status: upstream.status }
      );
    }

    if (!upstream.body) {
      return sseError("No stream received from the assistant backend.");
    }

    return new Response(upstream.body, {
      headers: {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache, no-transform",
        Connection: "keep-alive",
      },
    });
  } catch {
    return sseError(
      "Couldn't reach the assistant backend - it may be waking up from idle."
    );
  }
}