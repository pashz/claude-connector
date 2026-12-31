import anthropic
import httpx2
import pytest
from fastmcp import Client
from pydantic import ValidationError
from starlette.testclient import TestClient

from auth import APIKeyMiddleware
from catalog.recommender import Pick, Picks, Recommender
from server import create_server, http_settings

HELLO = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
ACCEPT = {"Accept": "application/json, text/event-stream"}


class FakeClaude:
    """Stands in for the API: keeps the request, gives back what the test wants."""

    def __init__(self, *picks, stop_reason="end_turn", error=None):
        self.picks, self.stop_reason, self.error, self.requests = picks, stop_reason, error, []
        self.messages = self

    async def parse(self, **request):
        self.requests.append(request)
        if self.error:
            raise self.error
        usage = type("Usage", (), {"input_tokens": 9, "cache_read_input_tokens": 0, "output_tokens": 9})
        parsed = Picks(picks=[Pick(id=i, reason="fits") for i in self.picks]) if self.picks else None
        return type("Response", (), {"usage": usage, "stop_reason": self.stop_reason, "parsed_output": parsed})


def unreadable():
    """What the SDK raises when the answer was cut off, or is prose instead of the fixed shape."""
    try:
        Picks.model_validate_json('{"picks": [{"id": "river')
    except ValidationError as exc:
        return exc


async def call(catalog, tool, args, claude=None, **settings):
    recommender = Recommender(catalog, claude, **settings) if claude or settings else None
    async with Client(create_server(catalog, recommender)) as client:
        return await client.call_tool(tool, args, raise_on_error=False)


async def test_tools_describe_themselves(catalog):
    async with Client(create_server(catalog)) as client:
        tools = {t.name: t.model_dump(by_alias=True) for t in await client.list_tools()}
    assert set(tools) == {"search_domains", "get_domain_details", "recommend_domains"}
    for tool in tools.values():
        assert tool["annotations"]["readOnlyHint"] is True and tool["outputSchema"]
        assert all(p.get("description") for p in tool["inputSchema"]["properties"].values())


async def test_tools_are_named_after_the_data(products):
    async with Client(create_server(products)) as client:
        assert {t.name for t in await client.list_tools()} == {"search_products", "get_product_details", "recommend_products"}
        assert (await client.call_tool("get_product_details", {"id": "SW-101"})).structured_content["details"]["product_name"] == "PayFlow API"


async def test_search_returns_structured_results(catalog):
    result = await call(catalog, "search_domains", {"query": "home loans", "limit": 1})
    assert not result.is_error
    assert result.structured_content["total"] == 4 and result.structured_content["results"][0]["id"] == "homeloansltd.com"


@pytest.mark.parametrize("tool, args, message", [
    ("search_domains", {"query": "the"}, "no word"),
    ("search_domains", {"query": "studio", "category": "Zoo"}, "Use one of"),
    ("search_domains", {"query": "studio", "limit": 26}, "less than or equal to 25"),
    ("get_domain_details", {"id": "no-such.com"}, "Use search_domains"),
    ("recommend_domains", {"need": "a cafe by the river"}, "not set up"),
    ("recommend_domains", {"need": "x" * 2001}, "at most 2000"),
])
async def test_failures_are_marked_as_errors_and_say_what_to_do(catalog, tool, args, message):
    result = await call(catalog, tool, args)
    assert result.is_error and message in result.content[0].text


async def test_recommend_keeps_only_real_ids_once_and_at_most_three(catalog):
    claude = FakeClaude("River.cafe", "made-up.com", "river.cafe", "crepe.in", "zestyswig.com", "roasting.in")
    result = await call(catalog, "recommend_domains", {"need": "a cafe by the river"}, claude)
    assert [r["record"]["id"] for r in result.structured_content["recommendations"]] == ["river.cafe", "crepe.in", "zestyswig.com"]


async def test_recommend_caches_the_catalog_and_keeps_the_need_apart(catalog):
    claude = FakeClaude("river.cafe")
    await call(catalog, "recommend_domains", {"need": "a cafe by the river"}, claude)
    request = claude.requests[0]
    assert request["system"][0]["cache_control"]["type"] == "ephemeral"
    assert "homeloansltd.com" in request["system"][0]["text"] and "by the river" not in request["system"][0]["text"]
    assert request["messages"] == [{"role": "user", "content": "a cafe by the river"}]


@pytest.mark.parametrize("claude, message", [
    (FakeClaude("made-up.com"), "nothing from the catalog"),
    (FakeClaude("river.cafe", stop_reason="refusal"), "no usable answer"),
    (FakeClaude("river.cafe", stop_reason="max_tokens"), "no usable answer"),
    (FakeClaude(), "no usable answer"),
    (FakeClaude(error=unreadable()), "no usable answer"),
    (FakeClaude(error=anthropic.APIConnectionError(message="secret-host refused", request=httpx2.Request("POST", "https://x"))), "could not be reached"),
])
async def test_recommend_failures_tell_the_caller_no_internals(catalog, claude, message):
    result = await call(catalog, "recommend_domains", {"need": "a cafe by the river"}, claude)
    assert result.is_error and message in result.content[0].text and "secret-host" not in result.content[0].text


async def test_recommend_stops_at_its_limit_per_minute(catalog):
    claude = FakeClaude("river.cafe")
    async with Client(create_server(catalog, Recommender(catalog, claude, per_minute=2))) as client:
        results = [await client.call_tool("recommend_domains", {"need": "a cafe"}, raise_on_error=False) for _ in range(3)]
    assert [r.is_error for r in results] == [False, False, True] and len(claude.requests) == 2


@pytest.fixture
def web(catalog):
    app = create_server(catalog).http_app(stateless_http=True, middleware=http_settings({"MCP_API_KEY": "right"})["middleware"])
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        yield client


@pytest.mark.parametrize("header", [None, "right", "Bearer wrong", "Bearer ", "Basic right", "Bearer ü".encode()])
def test_without_the_right_key_nothing_runs(web, header):
    answer = web.post("/mcp", json=HELLO, headers={**ACCEPT, **({"Authorization": header} if header else {})})
    assert answer.status_code == 401 and answer.headers["www-authenticate"] == "Bearer"


def test_with_the_right_key_the_tools_are_listed(web):
    answer = web.post("/mcp", json=HELLO, headers={**ACCEPT, "Authorization": "bearer right"})
    assert answer.status_code == 200 and "search_domains" in answer.text


def test_status_needs_no_key(web):
    assert web.get("/health").json() == {"status": "ok", "records": 411, "record_type": "domain"}
    assert web.get("/").status_code == 200


def test_the_server_is_never_open_to_the_network_by_accident():
    assert http_settings({})["host"] == "127.0.0.1"
    for env in ({"HOST": "0.0.0.0"}, {"RENDER": "true"}, {"RENDER": "true", "MCP_API_KEY": "  "}):
        with pytest.raises(SystemExit, match="without a key"):
            http_settings(env)
    assert http_settings({"RENDER": "true", "MCP_API_KEY": "k", "PORT": "10000"})["port"] == 10000
    with pytest.raises(SystemExit, match="must be a number"):
        http_settings({"PORT": "abc"})
    with pytest.raises(ValueError):
        APIKeyMiddleware(None, "")
