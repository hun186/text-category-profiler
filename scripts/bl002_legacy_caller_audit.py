"""Read-only candidate audit of the retained AI-specific review modules.

This scans committed Git blobs, not the running environment or external callers.
It never imports the inspected modules, reads taxonomy data, or approves removal.
"""
import ast
import json
from pathlib import Path, PurePosixPath
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
TARGETS = (
    "article_ollama_review", "article_relevance_review",
    "article_semantic_review", "article_text_review", "class_table_ai_proposals",
)
TOKEN = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(TARGETS) + r")(?![A-Za-z0-9_])")
SKIP_PREFIXES = ("BertScript/TRV_deploy/", "BertScript/Dash-by-Plotly-master/",
                 "BertScript/dash-cytoscape-master/", ".codex/archive/")
SKIP_PARTS = {"vendor", "node_modules", "__pycache__", ".venv"}
SUFFIXES = {".py", ".bat", ".cmd", ".ps1", ".sh", ".yml", ".yaml", ".toml", ".ini", ".cfg"}
MAX_FILE_BYTES = 2_000_000
MAX_FILES = 2000
LOADERS = {"__import__", "import_module", "run_module", "run_path",
           "spec_from_file_location"}
KNOWN_CONFIG_MODULES = {"VisParameters_DRN", "VisParameters_DRN_Sample"}
LIMITATIONS = [
    "Static candidates only; runtime resolution, aliases, generated and external/manual callers are unverified.",
    "Known third-party/deployment/archive paths and non-source data are excluded.",
    "Computed loader candidates do not establish a dependency on an AI review module.",
    "Optional-config wrapper candidates are name-based only; aliases, shadowing and actual module resolution are unverified.",
    "No-match evidence is not a removal authorization.",
]


def in_scope(path):
    p = PurePosixPath(path)
    if path.startswith(SKIP_PREFIXES) or SKIP_PARTS.intersection(p.parts):
        return False
    return (p.suffix.lower() in SUFFIXES or
            (p.suffix.lower() == ".md" and
             (len(p.parts) == 1 or p.parts[0] in {".codex", "docs"})))


def role(path):
    if path in {"BertScript/" + name + ".py" for name in TARGETS}:
        return "retained_provider"
    if path.startswith(("tests/", "experiments/")) or "tests" in PurePosixPath(path).parts:
        return "test_or_experiment"
    if path.startswith(".github/"):
        return "ci"
    if path.startswith(("scripts/", "tools/")):
        return "maintenance"
    if path.endswith(".md"):
        return "documentation"
    return "application_or_operator"


def optional_config_argument(call):
    """Return only an unambiguous syntactic argument, without evaluation."""
    if len(call.args) == 1 and not call.keywords:
        return call.args[0]
    if not call.args and len(call.keywords) == 1:
        keyword = call.keywords[0]
        if keyword.arg == "module_name":
            return keyword.value
    return None


def scan(path, source):
    rows = set()
    def add(line, kind, target):
        rows.add((line, kind, target))
    for line, value in enumerate(source.splitlines(), 1):
        for match in TOKEN.finditer(value):
            add(line, "text_candidate", match.group(1))
    error = None
    if path.endswith(".py"):
        try:
            tree = ast.parse(source, filename=path)
        except (SyntaxError, ValueError, RecursionError) as exc:
            error = type(exc).__name__
        else:
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    names = [module] + [
                        (module + "." if module else "") + a.name
                        for a in node.names
                    ]
                for name in names:
                    for match in TOKEN.finditer(name):
                        add(node.lineno, "import_candidate", match.group(1))
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    for match in TOKEN.finditer(node.value):
                        add(node.lineno, "string_candidate", match.group(1))
                if isinstance(node, ast.Call):
                    f = node.func
                    name = f.id if isinstance(f, ast.Name) else (
                        f.attr if isinstance(f, ast.Attribute) else "")
                    if name == "load_optional_module":
                        # Record only a known module name or a target token,
                        # never arbitrary caller-controlled literal contents.
                        # Ambiguous positional/keyword or unpacked calls
                        # stay unresolved; name matching is not binding proof.
                        arg = optional_config_argument(node)
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            if arg.value in KNOWN_CONFIG_MODULES:
                                add(node.lineno, "optional_config_known_literal", arg.value)
                            else:
                                targets = {m.group(1) for m in TOKEN.finditer(arg.value)}
                                if targets:
                                    for target in targets:
                                        add(node.lineno, "optional_config_ai_literal", target)
                                else:
                                    add(node.lineno, "optional_config_other_literal", "")
                        else:
                            add(node.lineno, "optional_config_unresolved", "")
                    if name in LOADERS:
                        index = 1 if name == "spec_from_file_location" else 0
                        arg = node.args[index] if len(node.args) > index else None
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            for match in TOKEN.finditer(arg.value):
                                add(node.lineno, "loader_literal_candidate", match.group(1))
                        else:
                            add(node.lineno, "unresolved_loader_candidate", "")
    return [
        {"path": path, "role": role(path), "line": line, "kind": kind, "target": target}
        for line, kind, target in sorted(rows)
    ], error


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=30).stdout


def audit(root=ROOT):
    # Pin one commit before enumeration; working-tree edits are not scanned.
    head = git(root, "rev-parse", "HEAD").decode("ascii").strip()
    entries = git(root, "ls-tree", "-rlz", head)
    selected, errors, rows = [], [], []
    excluded = 0
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        path = raw_path.decode("utf-8", errors="strict")
        mode, kind, oid, size = meta.decode("ascii").split()
        if not in_scope(path):
            excluded += 1
            continue
        selected.append((path, mode, kind, oid, size))
    if len(selected) > MAX_FILES:
        raise ValueError("source inventory exceeds audit file budget")
    scanned = 0
    for path, mode, kind, oid, size in sorted(selected):
        if kind != "blob" or mode not in {"100644", "100755"}:
            errors.append({"path": path, "error": "unsupported_entry"})
            continue
        if int(size) > MAX_FILE_BYTES:
            errors.append({"path": path, "error": "size_limit"})
            continue
        try:
            source = git(root, "cat-file", "blob", oid).decode("utf-8-sig")
        except (UnicodeError, subprocess.SubprocessError):
            errors.append({"path": path, "error": "blob_read_or_decode_failed"})
            continue
        scanned += 1
        found, error = scan(path, source)
        rows.extend(found)
        if error:
            errors.append({"path": path, "error": error})
    return {"schema_version": 1, "commit": head, "selected": len(selected),
            "scanned": scanned, "excluded": excluded, "errors": errors,
            "candidates": rows, "limitations": LIMITATIONS,
            "external_callers_verified": False, "removal_authorized": False}


if __name__ == "__main__":
    print(json.dumps(audit(), ensure_ascii=True, indent=2))
