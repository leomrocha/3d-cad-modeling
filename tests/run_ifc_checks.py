"""Run required Fusion and DXF IFC checks and fail if either suite is skipped."""

import importlib
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
SUITES = ('test_fusion_ifc.py', 'test_dxf_ifc_export.py')


def main():
    print(f'Python {sys.version.split()[0]} ({sys.executable})', flush=True)
    if sys.version_info < (3, 12):
        print('The material catalogue uses Python 3.12 type alias syntax.', file=sys.stderr)
        return 2
    missing = []
    for name in ('ifcopenshell', 'ezdxf'):
        try:
            module = importlib.import_module(name)
        except ImportError as exc:
            missing.append(name)
            print(f'{name} import failed: {exc}', file=sys.stderr)
        else:
            print(f'{name} {module.__version__}', flush=True)
    if missing:
        return 2

    sys.path.insert(0, str(ROOT))
    success = True
    for filename in SUITES:
        print(filename, flush=True)
        suite = unittest.TestLoader().discover(str(ROOT / 'tests'), pattern=filename)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if result.testsRun == 0 or result.skipped:
            print(f'{filename} requires executed checks without skips.', file=sys.stderr)
            success = False
        success = result.wasSuccessful() and success
    return 0 if success else 1


if __name__ == '__main__':
    sys.exit(main())
