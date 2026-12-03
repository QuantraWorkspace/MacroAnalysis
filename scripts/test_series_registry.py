"""Model/analytics code must reference FRED IDs through series_registry, not string literals."""
import ast
import pathlib
import unittest

import series_registry as reg

IDS = {v for k, v in vars(reg).items() if k.isupper() and isinstance(v, str)}
# Modules that are themselves descriptive series tables (or the registry/config).
TABLES = {'series_registry', 'config', 'live_data', 'indicators', 'market_context'}


class SeriesRegistryTest(unittest.TestCase):
    def test_no_literal_ids_in_code(self):
        offenders = []
        here = pathlib.Path(__file__).resolve().parent
        for path in [*here.glob('*.py'), *(here.parent / 'py' / 'macro_terminal').rglob('*.py')]:   # scripts/ shims + moved modules
            if path.stem in TABLES or path.stem.startswith('test_'):
                continue
            tree = ast.parse(path.read_text())
            docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
                    and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and node.value in IDS and id(node) not in docs:
                    offenders.append(f'{path.name}:{node.lineno} {node.value}')
        self.assertEqual(offenders, [])


if __name__ == '__main__':
    unittest.main()
