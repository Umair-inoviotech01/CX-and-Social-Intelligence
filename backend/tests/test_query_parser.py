import pytest

from app.query_parser import QueryParseError, compile_listening_query


def test_compile_and_or_not_parentheses_and_phrase() -> None:
    compiled = compile_listening_query('("table for two" OR coffee) AND shop NOT decaf')
    assert compiled == "(((('table' <-> 'for' <-> 'two') | 'coffee') & 'shop') & !('decaf'))"


def test_implicit_and_between_terms() -> None:
    assert compile_listening_query("coffee shop") == "('coffee' & 'shop')"


def test_rejects_sql_and_tsquery_metacharacters() -> None:
    with pytest.raises(QueryParseError):
        compile_listening_query("coffee; drop table mentions")
    with pytest.raises(QueryParseError):
        compile_listening_query("coffee & shop")
    with pytest.raises(QueryParseError):
        compile_listening_query("")


def test_rejects_unbalanced_parentheses() -> None:
    with pytest.raises(QueryParseError):
        compile_listening_query("(coffee OR tea")
