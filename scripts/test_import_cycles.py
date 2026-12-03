"""Fails on any import cycle among the backend modules, counting imports inside functions too.

Covers scripts/*.py and py/macro_terminal/**.py. Compatibility shims (scripts/<name>.py that alias a py/macro_terminal module) are
skipped in favour of the real module. Code under `if __name__ == '__main__':` is a script entry point, not part of the
module, so it is not counted. Module names are unique across both trees, so a module is keyed by its file stem.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _is_shim(text):
    return 'sys.modules[__name__] =' in text


def _modules():
    files = {}
    for path in sorted((ROOT / 'py' / 'macro_terminal').rglob('*.py')):
        if path.stem != '__init__':
            files[path.stem] = path
    for path in sorted((ROOT / 'scripts').glob('*.py')):
        if path.stem.startswith('test_') or path.stem in files:
            continue
        if not _is_shim(path.read_text()):
            files[path.stem] = path
    return files


def _main_guard(node):
    t = node.test
    return (isinstance(node, ast.If) and isinstance(t, ast.Compare) and isinstance(t.left, ast.Name)
            and t.left.id == '__name__' and any(isinstance(c, ast.Constant) and c.value == '__main__' for c in t.comparators))


def _imports(path, known):
    tree = ast.parse(path.read_text())
    found = set()

    def visit(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.If) and _main_guard(child):
                continue
            if isinstance(child, ast.Import):
                for alias in child.names:
                    found.add(alias.name.split('.')[-1] if alias.name.startswith('macro_terminal.') else alias.name.split('.')[0])
            elif isinstance(child, ast.ImportFrom):
                mod = child.module or ''
                if child.level or mod.startswith('macro_terminal'):
                    if mod and mod.split('.')[-1] in known:
                        found.add(mod.split('.')[-1])
                    else:                       # `from . import x` / `from macro_terminal.core import x`
                        found.update(a.name for a in child.names)
                else:
                    found.add(mod.split('.')[0])
            visit(child)
    visit(tree)
    return {m for m in found if m in known and m != path.stem}


def _cycles(graph):
    index, low, stack, on, out, counter = {}, {}, [], set(), [], [0]

    def strong(v):
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on.add(v)
        for w in sorted(graph[v]):
            if w not in index:
                strong(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            group = []
            while True:
                w = stack.pop()
                on.discard(w)
                group.append(w)
                if w == v:
                    break
            if len(group) > 1:
                out.append(sorted(group))
    for v in sorted(graph):
        if v not in index:
            strong(v)
    return out


def import_graph():
    files = _modules()
    return {name: _imports(path, files) for name, path in files.items()}


def test_graph_sees_function_level_imports():
    graph = import_graph()
    assert 'config' in graph and 'economic_calendar' in graph
    assert 'surprise_index' in graph['economic_calendar']       # imported inside save_calendar()


def test_no_import_cycles():
    graph = import_graph()
    cycles = _cycles(graph)
    detail = ['%s: %s' % (' <-> '.join(c), '; '.join(f'{m} -> {sorted(graph[m] & set(c))}' for m in c)) for c in cycles]
    assert not cycles, 'Import cycles:\n' + '\n'.join(detail)


def test_detector_finds_a_cycle():
    assert _cycles({'a': {'b'}, 'b': {'c'}, 'c': {'a'}, 'd': set()}) == [['a', 'b', 'c']]
