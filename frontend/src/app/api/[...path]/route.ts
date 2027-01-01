import { NextRequest } from "next/server";
export const dynamic = "force-dynamic";
async function proxy(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  const { path } = await context.params;
  if (path.some((p) => !/^[a-zA-Z0-9_-]+$/.test(p)))
    return Response.json({ detail: "Invalid path" }, { status: 400 });
  if (!["auth", "portal", "admin", "debug"].includes(path[0]))
    return Response.json({ detail: "Not found" }, { status: 404 });
  const origin = request.headers.get("origin");
  if (
    request.method !== "GET" &&
    origin &&
    new URL(origin).host !== request.headers.get("host")
  )
    return Response.json({ detail: "Invalid origin" }, { status: 403 });
  try {
    const response = await fetch(
      `${process.env.BACKEND_URL || "http://localhost:8000"}/api/${path.join("/")}${request.nextUrl.search}`,
      {
        method: request.method,
        cache: "no-store",
        redirect: "error",
        headers: {
          "Content-Type": "application/json",
          Cookie: request.headers.get("cookie") || "",
        },
        body: ["GET", "HEAD"].includes(request.method)
          ? undefined
          : await request.text(),
      },
    );
    const headers = new Headers({
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
    });
    response.headers
      .getSetCookie()
      .forEach((cookie) =>
        headers.append(
          "Set-Cookie",
          process.env.NODE_ENV === "production" &&
            (request.headers.get("x-forwarded-proto") === "https" ||
              request.nextUrl.protocol === "https:")
            ? `${cookie}; Secure`
            : cookie,
        ),
      );
    return new Response(response.body, { status: response.status, headers });
  } catch {
    return Response.json(
      { detail: "Backend unavailable. Check the service status." },
      { status: 502 },
    );
  }
}
export {
  proxy as GET,
  proxy as POST,
  proxy as PUT,
  proxy as PATCH,
  proxy as DELETE,
};
