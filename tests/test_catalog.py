import json

import pytest

from catalog.loader import Catalog, CatalogError, CatalogRecord, load_catalog
from catalog.search import query_words, search_records
from evals.search_eval import score


def ids(result):
    return [r.id for r in result.results]


def make_config(tmp_path, rows, fields="{id: name, category: kind, tags: words}"):
    data = tmp_path / "data.json"
    data.write_text(rows if isinstance(rows, str) else json.dumps(rows), encoding="utf-8")
    config = tmp_path / "config.yaml"
    config.write_text(f"catalog:\n  source_path: '{data.as_posix()}'\n  record_type: thing\n  fields: {fields}\n", encoding="utf-8")
    return config


def test_several_words_find_names_without_spaces(catalog):
    assert ids(search_records(catalog, "home loans"))[0] == "homeloansltd.com"
    assert set(ids(search_records(catalog, "limo rental"))) == {"limorental.in", "limorentals.in"}


def test_a_short_word_does_not_match_inside_a_name(catalog):
    found = ids(search_records(catalog, "ai", limit=25))
    assert "aidevelopers.org" in found and "brandexia.ai" in found
    assert "fairshop.org" not in found


def test_an_ending_can_be_searched(catalog):
    assert set(ids(search_records(catalog, ".io"))) == {"dynamiq.io", "ortho.io", "repayment.io", "shebang.io"}


def test_total_counts_every_match_not_only_those_shown(catalog):
    result = search_records(catalog, "tech", limit=5)
    assert len(result.results) == 5 and result.total > 70


def test_matching_more_words_beats_matching_one_word_better():
    exact, both = CatalogRecord("red.com", "", ("red",), {}), CatalogRecord("shop.com", "", ("red", "blue"), {})
    assert ids(search_records(Catalog("domain", "domains", (exact, both)), "red blue")) == ["shop.com", "red.com"]


def test_same_query_same_order(catalog):
    assert ids(search_records(catalog, "general", limit=25)) == ids(search_records(catalog, "general", limit=25))


def test_category_ignores_case_and_names_the_choices_when_wrong(catalog):
    assert {r.category for r in search_records(catalog, "studio", " fashion ").results} == {"Fashion"}
    with pytest.raises(ValueError, match="Use one of: Automotive"):
        search_records(catalog, "studio", "Zoo")


@pytest.mark.parametrize("query", ["", "   ", "the", "?!"])
def test_a_query_without_a_word_is_refused(catalog, query):
    with pytest.raises(ValueError, match="no word"):
        search_records(catalog, query)


def test_no_match_gives_a_hint(catalog):
    result = search_records(catalog, "zzzz")
    assert result.total == 0 and "synonym" in result.hint


def test_query_words():
    assert query_words("The best agencies for home loans, .co.in") == ["best", "agency", "home", "loan", ".co.in"]


def test_other_data_needs_only_another_config(products):
    assert (products.record_type, products.plural) == ("product", "products")
    assert ids(search_records(products, "industrial widget"))[0] == "hw-001"
    assert products.records_by_id["hw-001"].details["price_usd"] == 2499


def test_an_id_that_stands_twice_is_refused():
    one = CatalogRecord("a.com", "", (), {})
    with pytest.raises(CatalogError, match="more than once: a.com"):
        Catalog("domain", "domains", (one, one))


@pytest.mark.parametrize("rows, message", [
    ([], "at least one"), ({"a": 1}, "at least one"), ("{", "not valid JSON"), (["x"], "Record 1 is not an object"),
    ([{"name": "a"}, {"name": 5}], "Record 2 has no text in 'name'"), ([{"name": "a", "words": 3}], "must be a list"),
])
def test_bad_data_says_what_is_wrong(tmp_path, rows, message):
    with pytest.raises(CatalogError, match=message):
        load_catalog(make_config(tmp_path, rows))


def test_a_full_name_finds_only_itself(catalog):
    result = search_records(catalog, " HomeLoansLtd.com ")
    assert ids(result) == ["homeloansltd.com"] and result.total == 1


@pytest.mark.parametrize("old, new, message", [
    ("record_type: thing", "record_type: 'Big Thing'", "cannot be part of a tool name"),
    ("words}", "words, include: size}", "include must be a list"),
    ("catalog:", "catalog: [", "not valid YAML"),
])
def test_a_wrong_config_says_what_is_wrong(tmp_path, old, new, message):
    config = make_config(tmp_path, [{"name": "a"}])
    config.write_text(config.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    with pytest.raises(CatalogError, match=message):
        load_catalog(config)


def test_missing_field_names_and_files(tmp_path):
    with pytest.raises(CatalogError, match="must name: category, tags"):
        load_catalog(make_config(tmp_path, [{"name": "a"}], "{id: name}"))
    with pytest.raises(CatalogError, match="not found"):
        load_catalog("no-such.yaml")


def test_search_quality_does_not_slip():
    """The measured level on 30 December 2026. Raise these when the search gets better."""
    result = score()
    assert result["found something right"] >= 0.96
    assert result["first result right"] >= 0.93
    assert result["recall at 10"] >= 0.77
