"""Architecture rules, checked on the syntax tree without importing the code.

1. The generator must not reach the engine, detectors or semantic packages, directly or through
   another module. Ground-truth labels have to be independent of the detectors they evaluate.
2. Runtime code must not import training-only or heavyweight ML libraries.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
LABEL_INDEPENDENCE = ("callguard.engine", "callguard.detectors", "callguard.semantic")
BANNED_LIBRARIES = {"torch", "sklearn", "scipy", "onnx", "huggingface_hub"}
DYNAMIC_IMPORTS = {"import_module", "__import__"}


def module_files(src: Path) -> dict[str, Path]:
    """Map dotted module name to file for every module under ``src``."""
    modules = {}
    for path in sorted(src.rglob("*.py")):
        parts = path.relative_to(src).with_suffix("").parts
        modules[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = path
    return modules


def imported_names(module: str, path: Path) -> Iterator[str]:
    """Yield the absolute dotted name of every import in a file, including lazy ones.

    ``from a import b`` yields both ``a`` and ``a.b`` because ``b`` may be a submodule.
    """
    package = module.split(".") if path.name == "__init__.py" else module.split(".")[:-1]
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            anchor = package[: len(package) - node.level + 1] if node.level else []
            base = ".".join([*anchor, *([node.module] if node.module else [])])
            yield base
            yield from (f"{base}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Call) and node.args:
            called = getattr(node.func, "attr", getattr(node.func, "id", None))
            target = node.args[0]
            if (
                called in DYNAMIC_IMPORTS
                and isinstance(target, ast.Constant)
                and isinstance(target.value, str)
            ):
                yield target.value


def is_within(name: str, package: str) -> bool:
    """Return whether a dotted name is the package itself or something inside it."""
    return name == package or name.startswith(f"{package}.")


def forbidden_paths(src: Path, start: str, forbidden: tuple[str, ...]) -> list[str]:
    """Return an import chain for each forbidden module reachable from package ``start``."""
    modules = module_files(src)
    # Start from the package's modules and its parents: importing a.b always runs a/__init__.py.
    queue = [(name, name) for name in modules if is_within(name, start) or is_within(start, name)]
    seen = {name for name, _ in queue}
    violations = []
    while queue:
        name, chain = queue.pop(0)
        for target in sorted(set(imported_names(name, modules[name]))):
            # Importing a.b.c also runs a/__init__.py and a/b/__init__.py.
            parts = target.split(".")
            for prefix in (".".join(parts[: i + 1]) for i in range(len(parts))):
                if prefix not in modules or prefix in seen:
                    continue
                seen.add(prefix)
                step = f"{chain} -> {prefix}"
                if any(is_within(prefix, package) for package in forbidden):
                    violations.append(step)
                else:
                    queue.append((prefix, step))
    return violations


def banned_library_imports(src: Path) -> list[str]:
    """Return ``module imports library`` for every banned third-party import under ``src``."""
    return [
        f"{name} imports {target}"
        for name, path in module_files(src).items()
        for target in sorted(set(imported_names(name, path)))
        if target.split(".")[0] in BANNED_LIBRARIES
    ]


def test_source_tree_is_found() -> None:
    """Guard against the rules passing only because no files were scanned."""
    modules = module_files(SRC)
    for package in ("callguard.generator", *LABEL_INDEPENDENCE):
        assert package in modules


def test_generator_is_independent_of_detection_code() -> None:
    assert forbidden_paths(SRC, "callguard.generator", LABEL_INDEPENDENCE) == []


def test_generator_uses_nothing_of_callguard_but_itself_and_the_schema() -> None:
    """Not even number parsing or vocabulary: shared mistakes would be invisible in the results."""
    modules = module_files(SRC)
    used = {
        target
        for name in modules
        if is_within(name, "callguard.generator")
        for target in imported_names(name, modules[name])
        if is_within(target, "callguard") and target != "callguard"
    }
    allowed = ("callguard.generator", "callguard.schema")
    assert {t for t in used if not any(is_within(t, package) for package in allowed)} == set()


def test_runtime_does_not_import_banned_libraries() -> None:
    assert banned_library_imports(SRC) == []


def write_package(root: Path, files: dict[str, str]) -> Path:
    """Create a small fake ``callguard`` tree for checking the checker."""
    defaults = dict.fromkeys(
        ["__init__.py", *(f"{p}/__init__.py" for p in ("generator", "engine", "detectors"))], ""
    )
    for relative, source in {**defaults, **files}.items():
        path = root / "callguard" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return root


@pytest.mark.parametrize(
    "files",
    [
        {"generator/build.py": "import callguard.engine"},
        {"generator/build.py": "from callguard import engine"},
        {"generator/build.py": "from callguard.detectors import anything"},
        {"generator/build.py": "from .. import engine"},
        {"generator/build.py": "from ..engine import verdict"},
        {"generator/__init__.py": "from ..engine import verdict"},
        {"generator/build.py": "def f():\n    from callguard import engine"},
        {"generator/build.py": "import importlib\nimportlib.import_module('callguard.engine')"},
        {"generator/build.py": "import callguard.schema", "schema.py": "import callguard.engine"},
        {"generator/build.py": "import json", "__init__.py": "from . import engine"},
    ],
    ids=[
        "absolute",
        "from-package",
        "from-module",
        "relative-package",
        "relative-module",
        "relative-in-init",
        "lazy",
        "dynamic",
        "transitive",
        "root-init",
    ],
)
def test_checker_catches_generator_violation(tmp_path: Path, files: dict[str, str]) -> None:
    src = write_package(tmp_path, files)
    assert forbidden_paths(src, "callguard.generator", LABEL_INDEPENDENCE)


def test_checker_allows_shared_modules_and_lookalike_names(tmp_path: Path) -> None:
    src = write_package(
        tmp_path,
        {
            "generator/build.py": "from callguard import schema, engine_notes",
            "schema.py": "import json",
            "engine_notes.py": "",
        },
    )
    assert forbidden_paths(src, "callguard.generator", LABEL_INDEPENDENCE) == []


@pytest.mark.parametrize(
    "source",
    ["import torch", "from sklearn.svm import SVC", "def f():\n    import scipy.stats"],
)
def test_checker_catches_banned_library(tmp_path: Path, source: str) -> None:
    assert banned_library_imports(write_package(tmp_path, {"schema.py": source}))


def test_checker_allows_onnxruntime(tmp_path: Path) -> None:
    src = write_package(tmp_path, {"schema.py": "import onnxruntime"})
    assert banned_library_imports(src) == []
