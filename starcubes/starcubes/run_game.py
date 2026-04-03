"""CLI: run a single game between two agents (by URL)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

import httpx

from starcubes.engine.game import (
    build_game_end_payload,
    build_game_start_payload,
    build_turn_payload,
    create_game,
    resolve_turn,
)
from starcubes.replay.recorder import ReplayRecorder


async def run(
    agent1_url: str,
    agent2_url: str,
    output: str,
    grid_size: tuple[int, int, int] = (32, 32, 32),
    starting_cubes: int = 20,
    turn_limit: int = 200,
    num_hazards: int = 50,
    seed: int | None = None,
    timeout: float = 30.0,
) -> None:
    """Run a complete game and save the replay."""
    state = create_game(
        grid_size=grid_size,
        starting_cubes=starting_cubes,
        turn_limit=turn_limit,
        num_hazards=num_hazards,
        seed=seed,
    )

    recorder = ReplayRecorder(state.game_id, list(state.grid.size))
    agent_urls = {0: agent1_url, 1: agent2_url}

    print(f"Game {state.game_id} started")
    print(f"  Grid: {state.grid.size}, Cubes: {starting_cubes}, Hazards: {num_hazards}")
    print(f"  Agent 0: {agent1_url}")
    print(f"  Agent 1: {agent2_url}")

    async with httpx.AsyncClient(timeout=timeout) as client:
        # Game start
        p0_start = build_game_start_payload(state, 0)
        p1_start = build_game_start_payload(state, 1)

        try:
            await asyncio.gather(
                client.post(f"{agent_urls[0]}/game_start", json=p0_start),
                client.post(f"{agent_urls[1]}/game_start", json=p1_start),
            )
        except httpx.HTTPError as e:
            print(f"Error contacting agents: {e}", file=sys.stderr)
            sys.exit(1)

        # Game loop
        while not state.game_over:
            p0_payload = build_turn_payload(state, 0)
            p1_payload = build_turn_payload(state, 1)

            p0_thoughts = ""
            p1_thoughts = ""
            p0_moves: dict[str, str] = {}
            p1_moves: dict[str, str] = {}

            try:
                p0_resp, p1_resp = await asyncio.gather(
                    client.post(f"{agent_urls[0]}/turn", json=p0_payload),
                    client.post(f"{agent_urls[1]}/turn", json=p1_payload),
                )

                try:
                    p0_data = p0_resp.json()
                except Exception:
                    p0_data = {"moves": [], "thoughts": "Error parsing response"}
                try:
                    p1_data = p1_resp.json()
                except Exception:
                    p1_data = {"moves": [], "thoughts": "Error parsing response"}

                p0_thoughts = p0_data.get("thoughts", "")
                p1_thoughts = p1_data.get("thoughts", "")

                for move in p0_data.get("moves", []):
                    p0_moves[move["cube_id"]] = move["direction"]
                for move in p1_data.get("moves", []):
                    p1_moves[move["cube_id"]] = move["direction"]

            except httpx.TimeoutException:
                print(f"  Turn {state.turn}: agent timeout, all hold")
            except httpx.HTTPError as e:
                print(f"  Turn {state.turn}: HTTP error: {e}")

            resolve_turn(state, p0_moves, p1_moves)
            recorder.record_turn(state, p0_thoughts, p1_thoughts)

            if state.turn % 20 == 0:
                print(
                    f"  Turn {state.turn}: P0={state.player_cube_count(0)} "
                    f"P1={state.player_cube_count(1)}"
                )

        # Game end
        try:
            await asyncio.gather(
                client.post(f"{agent_urls[0]}/game_end", json=build_game_end_payload(state, 0)),
                client.post(f"{agent_urls[1]}/game_end", json=build_game_end_payload(state, 1)),
            )
        except httpx.HTTPError:
            pass

    recorder.record_end(state)
    recorder.save(output)

    winner_str = f"Player {state.winner}" if state.winner is not None else "Draw"
    print(f"\nGame over at turn {state.turn}: {winner_str} ({state.win_reason})")
    print(f"  P0: {state.player_cube_count(0)} cubes, P1: {state.player_cube_count(1)} cubes")
    print(f"  Replay saved to {output}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a StarCubes game between two agents")
    parser.add_argument("--agent1", required=True, help="URL of agent 1")
    parser.add_argument("--agent2", required=True, help="URL of agent 2")
    parser.add_argument("--output", default="replay.json", help="Output replay file")
    parser.add_argument("--grid-size", type=int, default=32, help="Grid size (cube)")
    parser.add_argument("--cubes", type=int, default=20, help="Starting cubes per player")
    parser.add_argument("--turns", type=int, default=200, help="Turn limit")
    parser.add_argument("--hazards", type=int, default=50, help="Number of hazards")
    parser.add_argument("--seed", type=int, default=None, help="Random seed")
    parser.add_argument("--timeout", type=float, default=30.0, help="Agent timeout in seconds")
    args = parser.parse_args()

    asyncio.run(run(
        agent1_url=args.agent1,
        agent2_url=args.agent2,
        output=args.output,
        grid_size=(args.grid_size, args.grid_size, args.grid_size),
        starting_cubes=args.cubes,
        turn_limit=args.turns,
        num_hazards=args.hazards,
        seed=args.seed,
        timeout=args.timeout,
    ))


if __name__ == "__main__":
    main()
