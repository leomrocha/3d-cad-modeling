"""List tests that import changed modules, including packaged copies."""

import argparse
import ast
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
# These suites run without optional CAD providers in the pull-request job.
OFFLINE = {
    "test_component_tools",
    "test_model_inventory",
    "test_model_automation",
    "test_skill_package_build",
    "test_operation_catalogue",
    "test_source_variant_table",
}


def affected(files):
    graph = {}
    tests = set()
    for folder in (
        "scripts",
        "format_translation",
        "translator",
        "skills/material-catalogue/scripts",
        "tests",
    ):
        for path in (ROOT / folder).rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            if folder == "tests" and path.name.startswith("test_"):
                tests.add(path.stem)
            dependencies = graph.setdefault(path.stem, set())
            for node in ast.walk(ast.parse(path.read_bytes(), str(path))):
                if isinstance(node, ast.ImportFrom) and node.module:
                    dependencies.add(node.module.split(".")[-1])
                if isinstance(node, (ast.ImportFrom, ast.Import)):
                    dependencies.update(name.name.split(".")[-1] for name in node.names)
                if (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and node.value.endswith(".py")
                ):
                    dependencies.add(Path(node.value).stem)
    changed = {Path(path).stem for path in files}
    if "conversion_routes" in changed:
        changed.add("routes")
    if any(path.startswith("skills/") for path in files):
        changed.add("test_skill_package_build")
    while True:
        consumers = {name for name, deps in graph.items() if deps & changed}
        if consumers <= changed:
            return sorted(tests & changed)
        changed.update(consumers)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="HEAD")
    parser.add_argument("--run-offline", action="store_true")
    args = parser.parse_args()
    files = subprocess.check_output(
        ["git", "diff", "--name-only", "-z", args.base, "--"], cwd=ROOT, text=True
    ).split("\0")
    suites = affected(files)
    print("Affected modules", *suites, flush=True)
    failed = []
    if args.run_offline:
        for name in suites:
            if name in OFFLINE:
                run = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-m",
                        "unittest",
                        "discover",
                        "-s",
                        "tests",
                        "-p",
                        name + ".py",
                    ],
                    cwd=ROOT,
                )
                if run.returncode:
                    failed.append(name)
    if failed:
        sys.exit("Failed suites " + ", ".join(failed))
