"""Падежи в голосовом поиске. Без pymorphy3 тесты пропускаются."""
import pytest

from slimhub.voice import intent, morph

pytestmark = pytest.mark.skipif(morph.analyzer() is None, reason="нет pymorphy3")


@pytest.mark.parametrize("said, title", [
    ("трех богатырей", "три богатыря"), ("отца солдата", "отец солдата"), ("льва и ведьму", "лев и ведьма"),
    ("машу и медведя", "маша и медведь"), ("людей в черном", "люди в черном"),
    ("детей капитана гранта", "дети капитана гранта"), ("ивана васильевича", "иван васильевич"),
    ("гарри поттера", "гарри поттер"), ("бременских музыкантов", "бременские музыканты"),
    ("крепкий орешек", "крепкий орешек"), ("белое солнце пустыни", "белое солнце пустыни"),
    ("семь самураев", "семь самураев"), ("пиратов карибского моря", "пираты карибского моря"),
])
def test_topic_becomes_title(said, title):
    assert intent.parse(f"фильм про {said}", "ru") == {"kind": "cinema", "query": title}


def test_title_without_topic_untouched():
    assert intent.parse("фильм отца солдата", "ru")["query"] == "отца солдата"


def test_other_case_finds_all_parts():
    lib = [{"name": n} for n in ["Три мушкетёра", "Три богатыря и Шамаханская царица", "Три богатыря"]]
    found = [x["name"] for x in intent.rank("трех богатырей", lib)]
    assert found == ["Три богатыря", "Три богатыря и Шамаханская царица"]
    assert intent.score("три богатыря", "Три богатыря") > intent.score("трех богатырей", "Три богатыря")
