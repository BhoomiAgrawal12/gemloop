import asyncio

from fastmcp import Client

from gemloop.server import GemloopServer


def test_tool_surface_and_progressive_disclosure():
    async def go():
        async with Client(GemloopServer().mcp) as c:
            default = {t.name for t in await c.list_tools()}
            assert "assess_model" in default and "run_fba" not in default
            await c.call_tool("enable_toolset", {"name": "analysis"})
            assert "run_fba" in {t.name for t in await c.list_tools()}
            await c.call_tool("load_model", {"source": "textbook", "model_id": "tb"})
            res = await c.call_tool(
                "apply_patches",
                {
                    "model_id": "tb",
                    "patches": [{"op": "set_bounds", "reaction_id": "NOPE", "lower_bound": 0, "upper_bound": 1}],
                    "rationale": "x",
                },
            )
            assert res.data["applied"] is False and "not in model" in res.data["verification"]["notes"][0]

    asyncio.run(go())


def test_paths_outside_allowed_roots_are_refused():
    async def go():
        async with Client(GemloopServer().mcp) as c:
            res = await c.call_tool("load_model", {"source": "/etc/passwd"}, raise_on_error=False)
            assert res.is_error

    asyncio.run(go())
