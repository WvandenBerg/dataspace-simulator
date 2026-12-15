"""How the agent ends its own run."""

from typing import Any

from .registry import Tool, ToolContext, ToolError


class Finish(Tool):
    name = "finish"

    async def definition(self, ctx: ToolContext) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": (
                "End your run with your answer to the mission. Call it once the mission is "
                "done, or once you conclude it cannot be done, and say why. Nothing you write "
                "outside this answer reaches the user."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "answer": {
                        "type": "string",
                        "description": "Your answer: what you found, and who offers it.",
                    }
                },
                "required": ["answer"],
            },
        }

    async def run(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        answer = args.get("answer")
        if not isinstance(answer, str) or not answer.strip():
            raise ToolError("Give your 'answer' as text.")
        return {"answer": answer.strip()}
