"""The timeclock package must stay self-contained so it can be extracted: no aw_report imports
outside aw_report.timeclock itself."""

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[3] / "src" / "aw_report" / "timeclock"


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
    return modules


def test_the_package_exists():
    assert (PACKAGE / "__init__.py").exists()


def test_nothing_in_the_package_imports_the_rest_of_aw_report():
    for path in sorted(PACKAGE.glob("*.py")):
        for module in _imported_modules(path):
            if module.split(".")[0] == "aw_report":
                assert module.startswith("aw_report.timeclock"), f"{path.name} imports {module}"
