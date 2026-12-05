"""AST and static code analyzer for supported repositories."""

from __future__ import annotations

import ast
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from app.config import RepositorySpec
from app.schemas.models import (
    ClassInfo,
    DependencyEdge,
    FunctionInfo,
    ModuleInfo,
    RepositoryAnalysis,
    SourceInventoryItem,
)

_IGNORED_DIRS = {
    ".git",
    ".genix_venv",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "build",
    "dist",
    ".tox",
}


def _classify_file(rel_path: str, spec: RepositorySpec) -> str:
    lower = rel_path.lower().replace("\\", "/")
    for test_dir in spec.test_dirs:
        norm = test_dir.strip("/").lower()
        if lower.startswith(norm + "/") or f"/{norm}/" in lower:
            return "test"
    if Path(lower).name.startswith("test_") or Path(lower).name.endswith((".test.ts", ".spec.ts", "_test.cpp")):
        return "test"
    for src_dir in spec.source_dirs:
        norm = src_dir.strip("/").lower()
        if lower.startswith(norm + "/") or lower == norm:
            return "source"
    if lower.endswith((".md", ".rst", ".txt")):
        return "doc"
    return "config"


def _unparse_safe(node: Optional[ast.AST]) -> Optional[str]:
    if node is None:
        return None
    try:
        return ast.unparse(node)
    except Exception:
        return None


def _extract_python_function(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    rel_path: str,
    qual_prefix: str = "",
) -> FunctionInfo:
    args: List[str] = []
    for arg in node.args.posonlyargs:
        args.append(arg.arg)
    for arg in node.args.args:
        args.append(arg.arg)
    if node.args.vararg:
        args.append(f"*{node.args.vararg.arg}")
    for arg in node.args.kwonlyargs:
        args.append(arg.arg)
    if node.args.kwarg:
        args.append(f"**{node.args.kwarg.arg}")

    decorators = [_unparse_safe(d) or "" for d in node.decorator_list]
    qualname = f"{qual_prefix}.{node.name}" if qual_prefix else node.name
    return FunctionInfo(
        name=node.name,
        qualname=qualname,
        file_path=rel_path,
        line_start=node.lineno,
        line_end=getattr(node, "end_lineno", node.lineno),
        args=args,
        returns=_unparse_safe(node.returns),
        docstring=(ast.get_docstring(node) or "")[:400] or None,
        is_async=isinstance(node, ast.AsyncFunctionDef),
        is_public=not node.name.startswith("_"),
        decorators=[d for d in decorators if d],
    )


def _extract_all_exports(tree: ast.Module) -> List[str]:
    exports: List[str] = []
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    if isinstance(stmt.value, (ast.List, ast.Tuple, ast.Set)):
                        for elt in stmt.value.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                exports.append(elt.value)
    return exports


def _module_name_from_path(rel_path: str, spec: RepositorySpec) -> str:
    norm = rel_path.replace("\\", "/")
    for src_dir in spec.source_dirs:
        prefix = src_dir.strip("/") + "/"
        if norm.startswith(prefix):
            # Keep top package name if src/<pkg>/...
            if prefix.startswith("src/"):
                norm = norm[len("src/") :]
            break
    if norm.endswith("/__init__.py"):
        norm = norm[: -len("/__init__.py")]
    elif norm.endswith(".py"):
        norm = norm[: -len(".py")]
    return norm.replace("/", ".")


def _analyze_python_file(
    file_path: Path, rel_path: str, spec: RepositorySpec
) -> Tuple[ModuleInfo, List[Tuple[str, str]]]:
    source = file_path.read_text(encoding="utf-8", errors="replace")
    lines = source.splitlines()
    mod_name = _module_name_from_path(rel_path, spec)
    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError:
        return (
            ModuleInfo(
                module_name=mod_name,
                file_path=rel_path,
                line_count=len(lines),
            ),
            [],
        )

    imports: List[str] = []
    raw_edges: List[Tuple[str, str]] = []
    classes: List[ClassInfo] = []
    functions: List[FunctionInfo] = []

    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                imports.append(alias.name)
                raw_edges.append((alias.name, "import"))
        elif isinstance(stmt, ast.ImportFrom):
            base = stmt.module or ""
            if stmt.level and mod_name:
                parts = mod_name.split(".")
                if rel_path.endswith("__init__.py"):
                    prefix_parts = parts[: max(0, len(parts) - (stmt.level - 1))]
                else:
                    prefix_parts = parts[: max(0, len(parts) - stmt.level)]
                resolved_base = ".".join([p for p in prefix_parts if p] + ([base] if base else []))
            else:
                resolved_base = base
            if resolved_base:
                imports.append(resolved_base)
                raw_edges.append((resolved_base, "from_import"))
        elif isinstance(stmt, ast.ClassDef):
            methods: List[FunctionInfo] = []
            for item in stmt.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.append(_extract_python_function(item, rel_path, qual_prefix=stmt.name))
            classes.append(
                ClassInfo(
                    name=stmt.name,
                    file_path=rel_path,
                    line_start=stmt.lineno,
                    line_end=getattr(stmt, "end_lineno", stmt.lineno),
                    bases=[_unparse_safe(b) or "" for b in stmt.bases if _unparse_safe(b)],
                    docstring=(ast.get_docstring(stmt) or "")[:400] or None,
                    methods=methods,
                    is_public=not stmt.name.startswith("_"),
                )
            )
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(_extract_python_function(stmt, rel_path))

    exports = _extract_all_exports(tree)
    if not exports:
        exports = [c.name for c in classes if c.is_public] + [f.name for f in functions if f.is_public]

    return (
        ModuleInfo(
            module_name=mod_name,
            file_path=rel_path,
            line_count=len(lines),
            docstring=(ast.get_docstring(tree) or "")[:400] or None,
            imports=sorted(set(imports)),
            classes=classes,
            functions=functions,
            public_exports=exports,
        ),
        raw_edges,
    )


_TS_EXPORT_RE = re.compile(r"export\s+(?:async\s+)?(?:function|class|const|type|interface|enum)\s+([A-Za-z0-9_]+)")
_TS_IMPORT_RE = re.compile(r"import\s+.*?\s+from\s+[\"']([^\"']+)[\"']")
_CPP_CLASS_RE = re.compile(r"\b(?:class|struct)\s+([A-Za-z0-9_]+)")
_CPP_INCLUDE_RE = re.compile(r"#include\s+[<\"]([^>\"]+)[>\"]")


def _analyze_generic_source(
    file_path: Path, rel_path: str, language: str
) -> Tuple[ModuleInfo, List[Tuple[str, str]]]:
    text = file_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    mod_name = rel_path.replace("\\", "/")
    imports: List[str] = []
    edges: List[Tuple[str, str]] = []
    exports: List[str] = []
    classes: List[ClassInfo] = []

    if language == "typescript":
        for match in _TS_IMPORT_RE.finditer(text):
            target = match.group(1)
            imports.append(target)
            edges.append((target, "import"))
        for match in _TS_EXPORT_RE.finditer(text):
            exports.append(match.group(1))
    elif language == "cpp":
        for match in _CPP_INCLUDE_RE.finditer(text):
            target = match.group(1)
            imports.append(target)
            edges.append((target, "include"))
        for match in _CPP_CLASS_RE.finditer(text):
            cname = match.group(1)
            classes.append(
                ClassInfo(
                    name=cname,
                    file_path=rel_path,
                    line_start=1,
                    line_end=len(lines),
                    is_public=True,
                )
            )
            exports.append(cname)

    return (
        ModuleInfo(
            module_name=mod_name,
            file_path=rel_path,
            line_count=len(lines),
            imports=sorted(set(imports)),
            classes=classes,
            public_exports=sorted(set(exports)),
        ),
        edges,
    )


def _detect_architectural_patterns(modules: List[ModuleInfo], spec: RepositorySpec) -> List[str]:
    patterns: List[str] = []
    all_classes = [c for m in modules for c in m.classes]
    all_funcs = [f for m in modules for f in m.functions] + [meth for c in all_classes for meth in c.methods]

    if any(c.bases for c in all_classes):
        patterns.append("Object-Oriented Inheritance Hierarchy")
    if any(f.decorators for f in all_funcs):
        patterns.append("Decorator-Driven API Composition")
    if any("context" in m.module_name.lower() or "context" in c.name.lower() for m in modules for c in m.classes):
        patterns.append("Execution Context Propagation")
    if any("exception" in m.module_name.lower() or "error" in c.name.lower() for m in modules for c in m.classes):
        patterns.append("Structured Domain Exception Hierarchy")
    if any("__init__" in m.file_path and m.public_exports for m in modules):
        patterns.append("Explicit Facade Package Exports (__all__)")
    if spec.language == "typescript":
        patterns.append("Composable Type-Safe Schema Builders")
    elif spec.language == "cpp":
        patterns.append("Header/Implementation Separation with CMake Targets")
    return patterns or ["Modular Package Architecture"]


def analyze_repository_structure(
    repo_dir: Path,
    spec: RepositorySpec,
    commit_hash: str,
) -> RepositoryAnalysis:
    """Perform full AST / static analysis of a checked-out repository."""
    directory_tree: List[str] = []
    inventory: List[SourceInventoryItem] = []
    modules: List[ModuleInfo] = []
    raw_dep_edges: List[Tuple[str, str, str]] = []

    for path in sorted(repo_dir.rglob("*")):
        if any(part in _IGNORED_DIRS for part in path.relative_to(repo_dir).parts):
            continue
        rel = path.relative_to(repo_dir).as_posix()
        if path.is_dir():
            if len(path.relative_to(repo_dir).parts) <= 3:
                directory_tree.append(rel + "/")
            continue

        directory_tree.append(rel)
        kind = _classify_file(rel, spec)
        size_bytes = path.stat().st_size
        try:
            line_count = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        except Exception:
            line_count = 0

        symbols_count = 0
        if kind == "source":
            if spec.language == "python" and rel.endswith(".py"):
                mod_info, edges = _analyze_python_file(path, rel, spec)
                modules.append(mod_info)
                symbols_count = len(mod_info.classes) + len(mod_info.functions)
                for tgt, imp_type in edges:
                    raw_dep_edges.append((mod_info.module_name, tgt, imp_type))
            elif spec.language == "typescript" and rel.endswith((".ts", ".tsx", ".js")):
                mod_info, edges = _analyze_generic_source(path, rel, "typescript")
                modules.append(mod_info)
                symbols_count = len(mod_info.public_exports)
                for tgt, imp_type in edges:
                    raw_dep_edges.append((mod_info.module_name, tgt, imp_type))
            elif spec.language == "cpp" and rel.endswith((".cpp", ".cc", ".h", ".hpp")):
                mod_info, edges = _analyze_generic_source(path, rel, "cpp")
                modules.append(mod_info)
                symbols_count = len(mod_info.classes)
                for tgt, imp_type in edges:
                    raw_dep_edges.append((mod_info.module_name, tgt, imp_type))

        inventory.append(
            SourceInventoryItem(
                path=rel,
                kind=kind,
                language=spec.language if kind in ("source", "test") else "other",
                size_bytes=size_bytes,
                line_count=line_count,
                symbols_count=symbols_count,
            )
        )

    known_modules: Set[str] = {m.module_name for m in modules}
    dep_edges: List[DependencyEdge] = []
    seen_edges: Set[Tuple[str, str, str]] = set()
    for src, tgt, imp_type in raw_dep_edges:
        # Keep internal module edges + top-level external packages
        resolved_tgt = tgt if tgt in known_modules else tgt.split(".")[0]
        if resolved_tgt == src:
            continue
        key = (src, resolved_tgt, imp_type)
        if key not in seen_edges:
            seen_edges.add(key)
            dep_edges.append(DependencyEdge(source=src, target=resolved_tgt, import_type=imp_type))

    public_apis: List[str] = []
    for m in modules:
        for exp in m.public_exports:
            public_apis.append(f"{m.module_name}.{exp}")
    public_apis = sorted(set(public_apis))

    source_count = sum(1 for item in inventory if item.kind == "source")
    test_count = sum(1 for item in inventory if item.kind == "test")
    total_lines = sum(item.line_count for item in inventory)
    patterns = _detect_architectural_patterns(modules, spec)

    return RepositoryAnalysis(
        repository_id=spec.id,
        repository_name=spec.name,
        commit_hash=commit_hash,
        language=spec.language,
        total_files=len(inventory),
        source_file_count=source_count,
        test_file_count=test_count,
        total_lines=total_lines,
        public_apis=public_apis,
        architectural_patterns=patterns,
        directory_tree=directory_tree[:400],
        modules=modules,
        dependencies=dep_edges,
        source_inventory=inventory,
        architecture_summary="",
        analyzed_at=datetime.now(timezone.utc),
    )
