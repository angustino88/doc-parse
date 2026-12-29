"""Whether two containers say the same. A number can be written in several ways."""

from collections import Counter, defaultdict
from collections.abc import Callable

from app.arxml import ids
from app.arxml.document import Container

BOOLEAN = {"true": True, "false": False}


def parts_of(root: Container) -> dict[tuple[str, int], Container]:
    """This one and all in it, by their kind. Several of a kind have a number too."""
    count: Counter[str] = Counter()
    found = {}
    for one in root.all():
        found[one.kind, count[one.kind]] = one
        count[one.kind] += 1
    return found


def texts_of(container: Container, column: str) -> list[str]:
    return [v.text for v in container.of(column)]


def equal(a: dict[str, list[str]], b: dict[str, list[str]]) -> bool:
    return a.keys() == b.keys() and all(alike(texts, b[column]) for column, texts in a.items())


def normal(text: str) -> str:
    return str(number) if (number := ids.number(text)) is not None else text


def name_of(container: Container) -> str:
    return container.name


def by(containers: list[Container], key: Callable) -> dict:
    found = defaultdict(list)
    for container in containers:
        found[key(container)].append(container)
    return found


def alike(a: list[str], b: list[str]) -> bool:
    return a == b or (len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b)))


def _same(a: str, b: str) -> bool:
    if a == b:
        return True
    if a.lower() in BOOLEAN or b.lower() in BOOLEAN:
        words = BOOLEAN | {"1": True, "0": False}
        return words.get(a.lower(), a) == words.get(b.lower(), b)
    one, other = ids.number(a), ids.number(b)
    if one is not None and other is not None:
        return one == other
    try:
        return float(a) == float(b)
    except ValueError:
        return False
