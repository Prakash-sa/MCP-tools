from __future__ import annotations

import asyncio
import logging
import os
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, List

from typing_extensions import TypedDict

from langchain_core.messages import HumanMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import AnyMessage, add_messages
from langgraph.prebuilt import ToolNode, tools_condition
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_THREAD_ID = "wiki-session"


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the MCP client."""

    api_key: str
    model: str
    api_base: str | None
    log_level: str

    @staticmethod
    def from_env() -> "Settings":
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is required. Set it in your environment before running the client."
            )

        return Settings(
            api_key=api_key,
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            api_base=os.getenv("OPENAI_BASE_URL"),
            log_level=os.getenv("LOG_LEVEL", "INFO"),
        )


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


server_params = StdioServerParameters(
    command=sys.executable,
    args=[str(BASE_DIR / "mcp_server.py")],
    cwd=str(BASE_DIR),
)


class State(TypedDict):
    messages: Annotated[List[AnyMessage], add_messages]


def create_agent(tools, settings: Settings):
    llm = ChatOpenAI(
        model=settings.model,
        temperature=0,
        openai_api_key=settings.api_key,
        base_url=settings.api_base,
    )
    llm_with_tools = llm.bind_tools(tools)

    prompt_template = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                "You are a helpful assistant that uses tools to explore Wikipedia.",
            ),
            MessagesPlaceholder("messages"),
        ]
    )

    def chat_node(state: State) -> State:
        state["messages"] = (prompt_template | llm_with_tools).invoke(
            {"messages": state["messages"]}
        )
        return state

    graph = StateGraph(State)
    graph.add_node("chat_node", chat_node)
    graph.add_node("tool_node", ToolNode(tools=tools))
    graph.add_edge(START, "chat_node")
    graph.add_conditional_edges(
        "chat_node",
        tools_condition,
        {
            "tools": "tool_node",
            "__end__": END,
        },
    )
    graph.add_edge("tool_node", "chat_node")

    return graph.compile(checkpointer=MemorySaver())


async def list_resources(session: ClientSession) -> None:
    try:
        response = await session.list_resources()
        if not response or not response.resources:
            print("No resources found on the server.")
            return

        print("\nAvailable Resources:")
        for i, resource in enumerate(response.resources, 1):
            print(f"[{i}] {resource.name}")
        print("\nUse: /resource <name> to view its content.")
    except Exception as exc:
        print("Failed to list resources:", exc)


async def handle_resource(session: ClientSession, command: str) -> None:
    parts = shlex.split(command.strip())
    if len(parts) < 2:
        print("Usage: /resource <name>")
        return

    resource_id = parts[1]

    try:
        response = await session.list_resources()
        resources = response.resources
        resource_map = {str(i + 1): resource.name for i, resource in enumerate(resources)}

        resource_name = resource_map.get(resource_id, resource_id)
        match = next((resource for resource in resources if resource.name == resource_name), None)

        if not match:
            print(f"Resource '{resource_id}' not found.")
            return

        result = await session.read_resource(match.uri)

        for content in result.contents:
            if hasattr(content, "text"):
                print("\n=== Resource Text ===")
                print(content.text)

    except Exception as exc:
        print("Resource fetch failed:", exc)


async def list_prompts(session: ClientSession) -> None:
    prompt_response = await session.list_prompts()

    if not prompt_response or not prompt_response.prompts:
        print("No prompts found on the server.")
        return

    print("\nAvailable Prompts and Argument Structure:")
    for prompt in prompt_response.prompts:
        print(f"\nPrompt: {prompt.name}")
        if prompt.arguments:
            for arg in prompt.arguments:
                print(f"  - {arg.name}")
        else:
            print("  - No arguments required.")
    print("\nUse: /prompt <prompt_name> \"arg1\" \"arg2\" ...")


async def handle_prompt(
    session: ClientSession, command: str, agent
) -> None:
    parts = shlex.split(command.strip())
    if len(parts) < 2:
        print("Usage: /prompt <name> \"args>\"")
        return

    prompt_name = parts[1]
    args = parts[2:]

    try:
        prompt_def = await session.list_prompts()
        match = next((p for p in prompt_def.prompts if p.name == prompt_name), None)
        if not match:
            print(f"Prompt '{prompt_name}' not found.")
            return

        if len(args) != len(match.arguments):
            expected = ", ".join([a.name for a in match.arguments])
            print(f"Expected {len(match.arguments)} arguments: {expected}")
            return

        arg_values = {arg.name: val for arg, val in zip(match.arguments, args)}
        response = await session.get_prompt(prompt_name, arg_values)
        prompt_text = response.messages[0].content.text

        agent_response = await agent.ainvoke(
            {"messages": [HumanMessage(content=prompt_text)]},
            config={"configurable": {"thread_id": DEFAULT_THREAD_ID}},
        )
        print("\n=== Prompt Result ===")
        print(agent_response["messages"][-1].content)

    except Exception as exc:
        print("Prompt invocation failed:", exc)


async def main() -> None:
    try:
        settings = Settings.from_env()
    except RuntimeError as exc:
        print(exc)
        return

    _configure_logging(settings.log_level)
    logger = logging.getLogger("wikipedia-mcp-client")
    logger.info("Starting client with model %s", settings.model)

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await load_mcp_tools(session)
            agent = create_agent(tools, settings)

            print("Wikipedia MCP agent is ready.")
            print("Type a question or use the following templates:")
            print("  /prompts                - to list available prompts")
            print("  /prompt <name> \"args\"   - to run a specific prompt")
            print("  /resources              - to list available resources")
            print("  /resource <name>        - to read a resource")
            print("  exit | quit | q         - to close the agent")

            while True:
                try:
                    user_input = input("\nYou: ").strip()
                except (EOFError, KeyboardInterrupt):
                    print("\nSession closed.")
                    break

                if user_input.lower() in {"exit", "quit", "q"}:
                    break
                if user_input.startswith("/prompts"):
                    await list_prompts(session)
                    continue
                if user_input.startswith("/prompt"):
                    await handle_prompt(session, user_input, agent)
                    continue
                if user_input.startswith("/resources"):
                    await list_resources(session)
                    continue
                if user_input.startswith("/resource"):
                    await handle_resource(session, user_input)
                    continue
                if not user_input:
                    continue

                try:
                    response = await agent.ainvoke(
                        {"messages": user_input},
                        config={"configurable": {"thread_id": DEFAULT_THREAD_ID}},
                    )
                    print("AI:", response["messages"][-1].content)
                except Exception as exc:
                    logger.exception("Error while handling user input", exc_info=exc)
                    print("Error:", exc)


if __name__ == "__main__":
    asyncio.run(main())
