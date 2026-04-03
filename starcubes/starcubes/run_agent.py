"""CLI: start the random reference agent."""

from __future__ import annotations

import argparse

import uvicorn

from agents.random_agent import app


def main() -> None:
    parser = argparse.ArgumentParser(description="Start the StarCubes random reference agent")
    parser.add_argument("--port", type=int, default=8080, help="Port to listen on")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="Host to bind to")
    args = parser.parse_args()

    print(f"Starting random agent on {args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
