"""A remote MCP server that lets an AI assistant search a catalog and choose from it.

Which catalog: config.yaml. How to run it: README.md.
"""

import logging
import os
import sys
from typing import Annotated

from dotenv import load_dotenv
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse

from auth import APIKeyMiddleware
from catalog.loader import Catalog, CatalogError, load_catalog
from catalog.recommender import Recommendations, RecommendError, Recommender
from catalog.search import MAX_RESULTS, Record, SearchResult, as_record, search_records

VERSION = "2.0.0"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def create_server(catalog: Catalog, recommender: Recommender | None = None) -> FastMCP:
    """Builds the server. The tools are named after the catalog, so other data gives other names."""
    one, many = catalog.record_type, catalog.plural
    recommender = recommender or Recommender(catalog)
    example = catalog.records[0].id
    search_name, details_name, recommend_name = f"search_{many}", f"get_{one}_details", f"recommend_{many}"
    mcp = FastMCP(
        name=f"Catalog of {many}",
        version=VERSION,
        instructions=(
            f"Search and choose from a fixed list of {len(catalog.records)} {many}. Start with {search_name}. "
            f"Use {recommend_name} when the user describes a need in their own words. "
            f"Only {many} that a tool returned are in the list."
        ),
    )
    reads = {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False}

    @mcp.tool(name=search_name, title=f"Search {many}", annotations=reads, description=(
        f"Find {many} by keyword. Returns the best matches and how many there are in all. "
        f"It matches words, not meaning: use one to three plain keywords, and try a synonym if little comes back. "
        f"Categories: {', '.join(catalog.categories)}."))
    def search(
        query: Annotated[str, Field(description="Keywords, such as 'home loans'. An ending such as '.io' works too.", min_length=1, max_length=200)],
        category: Annotated[str | None, Field(description="Only this category. Leave it out to search all.")] = None,
        limit: Annotated[int, Field(description="How many to return.", ge=1, le=MAX_RESULTS)] = 10,
    ) -> SearchResult:
        try:
            return search_records(catalog, query, category, limit)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(name=details_name, title=f"Look up one {one}", annotations=reads, description=(
        f"Get everything stored about one {one}, or learn that it is not in the list. Needs the exact id."))
    def details(id: Annotated[str, Field(description=f"Exact id, such as '{example}'.", min_length=1, max_length=253)]) -> Record:
        record = catalog.records_by_id.get(id.strip().lower())
        if record is None:
            raise ToolError(f"'{id.strip()}' is not in the list. Use {search_name} to find what is.")
        return as_record(record)

    @mcp.tool(name=recommend_name, title=f"Recommend {many}", annotations={**reads, "idempotentHint": False, "openWorldHint": True}, description=(
        f"Get up to three {many} that fit a need described in plain words, each with a reason. "
        f"A second AI model reads the whole list, so it is slower than {search_name} and finds matches by meaning."))
    async def recommend(
        need: Annotated[str, Field(description="What it is for, in a sentence or two.", min_length=3, max_length=2000)],
    ) -> Recommendations:
        try:
            return await recommender.recommend(need)
        except RecommendError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "records": len(catalog.records), "record_type": one})

    @mcp.custom_route("/", methods=["GET"])
    async def home(_: Request) -> PlainTextResponse:
        return PlainTextResponse("MCP server. Connect at /mcp. Status at /health.")

    return mcp


def http_settings(env: dict[str, str]) -> dict:
    """Where to listen and with which key. Refuses to be open to the network without a key."""
    host = env.get("HOST") or ("0.0.0.0" if env.get("RENDER") else "127.0.0.1")
    key = env.get("MCP_API_KEY", "").strip()
    if not key and host not in LOCAL_HOSTS:
        raise SystemExit(f"Refusing to listen on {host} without a key. Set MCP_API_KEY, or HOST=127.0.0.1 for local use.")
    port = env.get("PORT") or "8000"
    if not port.isdigit():
        raise SystemExit(f"PORT must be a number, not '{port}'.")
    return {"host": host, "port": int(port),
            "middleware": [Middleware(APIKeyMiddleware, api_key=key)] if key else []}


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = http_settings(dict(os.environ))
    try:
        catalog = load_catalog()
    except CatalogError as exc:
        sys.exit(f"The catalog could not be loaded. {exc}")
    create_server(catalog).run(transport="http", stateless_http=True, **settings)


if __name__ == "__main__":
    main()
