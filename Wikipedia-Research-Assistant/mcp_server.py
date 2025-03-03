from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

import wikipedia
from mcp.server.fastmcp import FastMCP


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the MCP server."""

    suggested_titles_path: Path
    wikipedia_language: str
    log_level: str
    app_name: str = "WikipediaSearch"

    @staticmethod
    def from_env() -> "Settings":
        base_dir = Path(__file__).resolve().parent
        return Settings(
            suggested_titles_path=base_dir / "suggested_titles.txt",
            wikipedia_language=os.getenv("WIKIPEDIA_LANGUAGE", "en"),
            log_level=os.getenv("LOG_LEVEL", "INFO"),
        )


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


settings = Settings.from_env()
_configure_logging(settings.log_level)
logger = logging.getLogger("wikipedia-mcp")

wikipedia.set_lang(settings.wikipedia_language)

mcp = FastMCP(settings.app_name)


def _error(message: str) -> Dict[str, str]:
    """Return a consistent error payload."""
    return {"error": message}


def _safe_search(query: str) -> List[str]:
    """Run a Wikipedia search with basic validation."""
    if not query or not query.strip():
        raise ValueError("A search query is required.")
    return wikipedia.search(query)


def _load_page(topic: str) -> wikipedia.WikipediaPage:
    """Load a Wikipedia page with friendly error messages."""
    if not topic or not topic.strip():
        raise ValueError("A topic is required.")

    try:
        return wikipedia.page(topic)
    except wikipedia.DisambiguationError as exc:
        raise ValueError(
            f"Ambiguous topic. Try one of these: {', '.join(exc.options[:5])}"
        ) from exc
    except wikipedia.PageError as exc:
        raise ValueError(f"No Wikipedia page could be loaded for '{topic}'.") from exc


@mcp.prompt()
def highlight_sections_prompt(topic: str) -> str:
    """
    Identifies the most important sections from a Wikipedia article on the given topic.
    """
    return f"""
    The user is exploring the Wikipedia article on "{topic}".

    Given the list of section titles from the article, choose the 3–5 most important or interesting sections 
    that are likely to help someone learn about the topic.

    Return a bullet list of these section titles, along with 1-line explanations of why each one matters.
    """


@mcp.resource("file://suggested_titles")
def suggested_titles() -> list[str]:
    """
    Read and return suggested Wikipedia topics from a local file in the project root.
    """
    try:
        if not settings.suggested_titles_path.exists():
            return ["File not found"]
        return (
            settings.suggested_titles_path.read_text(encoding="utf-8")
            .strip()
            .splitlines()
        )
    except Exception as exc:
        logger.exception("Failed to read suggested titles file.")
        return [f"Error reading file: {str(exc)}"]


@mcp.resource("health")
def health() -> dict:
    """
    Lightweight health endpoint so orchestration systems can probe the server.
    """
    return {
        "status": "ok",
        "language": settings.wikipedia_language,
        "resource_available": settings.suggested_titles_path.exists(),
    }


@mcp.tool()
def fetch_wikipedia_info(query: str) -> dict:
    """
    Search Wikipedia for a topic and return title, summary, and URL of the best match.
    """
    try:
        search_results = _safe_search(query)
        if not search_results:
            return _error("No results found for your query.")

        best_match = search_results[0]
        page = _load_page(best_match)

        return {
            "title": page.title,
            "summary": page.summary,
            "url": page.url,
        }

    except ValueError as exc:
        return _error(str(exc))
    except Exception:
        logger.exception("Unexpected error while searching Wikipedia.", extra={"query": query})
        return _error("Unexpected error while searching Wikipedia.")


@mcp.tool()
def list_wikipedia_sections(topic: str) -> dict:
    """
    Return a list of section titles from the Wikipedia page of a given topic.
    """
    try:
        page = _load_page(topic)
        return {"sections": page.sections}
    except ValueError as exc:
        return _error(str(exc))
    except Exception:
        logger.exception("Failed to list sections.", extra={"topic": topic})
        return _error("Failed to retrieve sections for that topic.")


@mcp.tool()
def get_section_content(topic: str, section_title: str) -> dict:
    """
    Return the content of a specific section in a Wikipedia article.
    """
    try:
        page = _load_page(topic)
        content = page.section(section_title)
        if content:
            return {"content": content}
        return _error(f"Section '{section_title}' not found in article '{topic}'.")
    except ValueError as exc:
        return _error(str(exc))
    except Exception:
        logger.exception(
            "Failed to fetch section content.",
            extra={"topic": topic, "section": section_title},
        )
        return _error("Failed to fetch section content.")


if __name__ == "__main__":
    logger.info(
        "Starting MCP Wikipedia Server with multiple tools...",
        extra={"language": settings.wikipedia_language},
    )
    mcp.run(transport="stdio")
