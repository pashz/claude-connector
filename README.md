# Claude Connector

A remote MCP server that lets an AI assistant search a catalog, look up one record, and ask for the three that fit a need best. It comes with a catalog of 411 domain names. Point it at another JSON file and the tools rename themselves to match.

MCP (Model Context Protocol) is the standard that Claude, ChatGPT and other assistants use to reach outside tools.

## The tools

| Tool | What it does |
|---|---|
| `search_domains` | Keyword search, with an optional category. Finds words inside names that have no spaces: "home loans" finds `homeloansltd.com` |
| `get_domain_details` | Everything stored about one name, or a clear "not in the list" |
| `recommend_domains` | Claude reads the whole list and returns up to three names with a reason each. Needs an Anthropic API key; the other two do not |

All three only read. They describe their inputs and outputs in full, and a failure comes back marked as an error that says what to do next.

## Run it

Python 3.12 or newer.

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python server.py
```

The server listens on `http://127.0.0.1:8000/mcp`. To try the tools by hand, run `npx @modelcontextprotocol/inspector` and connect to that address.

To use `recommend_domains`, copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY`.

## Connect an assistant

For Claude Code, against your own computer or a public address:

```bash
claude mcp add --transport http catalog http://127.0.0.1:8000/mcp
claude mcp add --transport http catalog https://your-app.onrender.com/mcp --header "Authorization: Bearer <key>"
```

Other clients need the same two things: the address ending in `/mcp`, and the key as a header when the server has one.

## Use your own data

Put your JSON file in `data/` and describe it in a small YAML file. `config.sample.yaml` does this for a product list:

```yaml
catalog:
  source_path: data/sample_catalog.json
  record_type: product
  plural: products
  fields:
    id: sku
    category: vertical
    tags: keywords
    include: [product_name, price_usd]
```

Set `DATA_CONFIG=config.sample.yaml` in `.env` and start the server. It then offers `search_products`, `get_product_details` and `recommend_products`. A mistake in the file or the data stops the server at the start, with a message that names the record.

## Put it online

`render.yaml` deploys it to Render. Set `MCP_API_KEY` there. Clients send it as `Authorization: Bearer <key>`, and without it they get a 401 before any tool runs. The server refuses to listen on a public address when no key is set.

One shared key suits one team or a demo. A server for many separate users needs OAuth, which this one does not have.

## How good is the search?

`evals/search_cases.json` holds 32 search phrases with the names a person would accept. I chose them by reading the list before I changed the search.

| | First version | Now |
|---|---|---|
| Finds at least one right name | 28% | 97% |
| The first result is right | 22% | 94% |
| Right names found, out of those wanted (first 10 results) | 23% | 78% |

The first version looked for the whole phrase as one piece of text, so most searches with two words found nothing. Run `python evals/search_eval.py` to see every case. The tests fail if the level drops.

**What this does not show:** one person wrote both the cases and the search, and the list is small. The categories in the data were assigned automatically and some are wrong, which costs the search some precision. The search matches words, not meaning, so "orthodontist" still misses `orthodontic.center`. That is what `recommend_domains` is for, and it is not scored yet.

**Can an assistant use it?** I gave the 16 tasks in `evals/assistant_cases.json` to Claude Haiku, once with the first version's tools and once with these. It solved 9 with the old tools and 13 with the new ones, without `recommend_domains`. Its searches came back empty 15 times out of 23 before, and 6 out of 21 now. One run each is a hint, not proof, and the script that ran it is not in this repository.

## Choices worth knowing

- **The catalog is cached in the prompt.** The full list is written to Claude's prompt cache for an hour. That pays off when several recommendations come within the hour; a single one costs a little more.
- **Claude's answer is checked.** It comes back in a fixed shape, and any name that is not in the catalog is dropped.
- **Spending has a limit.** The server makes at most 20 recommendations a minute (`RECOMMEND_PER_MINUTE`).
- **Errors stay private.** The caller gets a plain message. The details go to the server's log.

## Tests

```bash
pytest
```

They cover the search, bad data, the key check, the tools as a client sees them, and failures of the Claude API. They use no key and no network, and run on every push.

## License

MIT
