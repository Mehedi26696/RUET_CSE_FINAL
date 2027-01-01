"""Local launcher: psycopg requires a selector event loop on Windows."""

import asyncio
import sys

import uvicorn

if __name__ == "__main__":
    server = uvicorn.Server(uvicorn.Config("app.main:app", host="0.0.0.0", port=8000))
    asyncio.run(server.serve(), loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None)
