import { NextRequest, NextResponse } from "next/server";
import { buildProxyHeaders, parseChatBody } from "@/lib/chat-proxy";

const RAG_API_URL = process.env.RAG_API_URL;

export async function POST(req: NextRequest) {
  if (!RAG_API_URL) {
    return NextResponse.json(
      {
        reply:
          "The assistant backend isn't configured yet. Set RAG_API_URL in the environment to connect it.",
      },
      { status: 200 }
    );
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
    const upstream = await fetch(`${RAG_API_URL}/chat`, {
      method: "POST",
      headers: buildProxyHeaders(req),
      body: JSON.stringify({
        message: parsed.body.message,
        history: parsed.body.history,
      }),
      // Render free tier can cold-start slowly - give it real time.
      signal: AbortSignal.timeout(45_000),
    });

    if (upstream.status === 429) {
      return NextResponse.json(
        { reply: "Too many questions - try again in a minute." },
        { status: 200 }
      );
    }

    if (!upstream.ok) {
      const detail = await upstream.text().catch(() => "");
      return NextResponse.json(
        { reply: "The assistant hit an error. Try again in a moment.", detail },
        { status: 200 }
      );
    }

    const data = await upstream.json();
    return NextResponse.json({ reply: data.reply as string });
  } catch {
    return NextResponse.json(
      {
        reply:
          "Couldn't reach the assistant backend - it may be waking up from idle. Try again in a few seconds.",
      },
      { status: 200 }
    );
  }
}