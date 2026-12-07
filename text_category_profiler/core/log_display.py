"""Small console display helpers for long-running TCF pipeline messages.

The project currently prints a lot of useful debugging details directly to the
terminal.  These helpers keep those details available while making the main
stage handoff messages easier to scan by humans.
"""

import hashlib
import os
import shlex
import sys
import textwrap
import threading


_WIDTH = 88


def _supports_color():
    """Return True when ANSI colors are likely to render correctly."""
    if os.environ.get("NO_COLOR"):
        return False
    return os.environ.get("TERM", "").lower() not in ("", "dumb")


_USE_COLOR = _supports_color()

_PRINT_ONCE_LOCK = threading.Lock()
_PRINTED_MESSAGES = set()


_COLORS = {
    "blue": "\033[94m",
    "green": "\033[92m",
    "yellow": "\033[93m",
    "red": "\033[91m",
    "dim": "\033[2m",
    "bold": "\033[1m",
    "reset": "\033[0m",
}


_STAGE_ICONS = {
    "DataConverter": "🧱",
    "RunClassfier": "🤖",
    "CombineTestResult": "🧩",
    "Test_result_Vis": "📊",
    "BackupAndClean": "🧹",
}


def _safe_print(message=""):
    """Print text, replacing characters unsupported by the active console."""
    try:
        print(message)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"
        fallback = str(message).encode(encoding, errors="replace").decode(encoding)
        print(fallback)


def colorize(text, color):
    if not _USE_COLOR:
        return text
    return f"{_COLORS.get(color, '')}{text}{_COLORS['reset']}"


def _is_main_process():
    """Return True unless this code is clearly running in a multiprocessing child."""
    try:
        import multiprocessing as mp
    except ImportError:
        return True
    return mp.current_process().name == "MainProcess"


def print_once(message, key=None, skip_child_process=True):
    """Print a repeated startup/status message once across parent/worker interpreters."""
    if skip_child_process and not _is_main_process():
        return False
    cache_key = key if key is not None else str(message)
    env_key = "TCF_PRINT_ONCE_" + hashlib.sha1(str(cache_key).encode("utf-8")).hexdigest()
    if os.environ.get(env_key) == "1":
        return False
    with _PRINT_ONCE_LOCK:
        if cache_key in _PRINTED_MESSAGES:
            return False
        _PRINTED_MESSAGES.add(cache_key)
        os.environ[env_key] = "1"
    _safe_print(message)
    return True


def rule(title=None, char="─", width=_WIDTH):
    if not title:
        return char * width
    label = f" {title} "
    side = max(width - len(label), 0)
    left = side // 2
    right = side - left
    return f"{char * left}{label}{char * right}"


def stage_banner(stage_name, status="START", detail=None):
    icon = _STAGE_ICONS.get(stage_name, "▶")
    heading = f"{icon} {stage_name} · {status}"
    lines = ["", colorize(rule(heading, "═"), "blue")]
    if detail:
        lines.append(colorize(detail, "dim"))
    _safe_print("\n".join(lines))


def stage_done(stage_name, elapsed=None):
    detail = f"完成，耗時 {elapsed:.2f} 秒" if elapsed is not None else "完成"
    _safe_print(colorize(f"✅ {stage_name} · {detail}", "green"))
    _safe_print(colorize(rule(char="═"), "blue"))


def stage_failed(stage_name, returncode, cmd):
    _safe_print(colorize(f"❌ {stage_name} · 失敗，exit code {returncode}", "red"))
    print_command(cmd, label="Failed command")


def print_args_summary(args):
    """Print a compact argparse Namespace summary with noisy empty values removed."""
    values = vars(args) if hasattr(args, "__dict__") else {}
    important = [
        "task", "train", "test", "TRVPort", "TRVWebHost", "ModelType",
        "MaxSeqLength", "ExecutionTime", "WorkPoolROOT", "BertDatasetSubDir", "modelDir",
        "TopicTreeDir", "TopicTreeFiles", "nProcess", "nProcessSPC",
    ]
    shown = []
    for key in important:
        value = values.get(key)
        if value not in (None, ""):
            shown.append(f"{key}={value}")
    if not shown:
        return
    _safe_print(colorize("設定摘要", "bold"))
    for chunk in textwrap.wrap(" | ".join(shown), width=_WIDTH):
        _safe_print(f"  {chunk}")


def _format_command_lines(parts, width=_WIDTH, indent="  "):
    """Return copyable shell lines with several args per row when possible."""
    quoted_parts = [shlex.quote(part) for part in parts]
    if not quoted_parts:
        return [""]

    lines = []
    current = quoted_parts[0]
    max_width = max(width - len(indent) - 2, 20)
    for part in quoted_parts[1:]:
        candidate = f"{current} {part}"
        if len(candidate) <= max_width:
            current = candidate
            continue
        lines.append(current)
        current = part
    lines.append(current)

    if len(lines) == 1:
        return lines
    return [f"{line} \\" for line in lines[:-1]] + [lines[-1]]


def print_command(cmd, label="Command"):
    """Pretty-print a compact, copyable shell command."""
    _safe_print(colorize(label, "bold"))
    if isinstance(cmd, (tuple, list)):
        # Display literal argv as Python representations, not a shell command.
        _safe_print(textwrap.indent("\n".join(repr(part) for part in cmd), "  "))
        return
    try:
        parts = shlex.split(cmd)
        formatted = "\n".join(_format_command_lines(parts))
    except ValueError:
        formatted = cmd
    _safe_print(textwrap.indent(formatted, "  "))


def info(message, icon="ℹ️"):
    for idx, line in enumerate(textwrap.wrap(str(message), width=_WIDTH) or [""]):
        prefix = f"{icon} " if idx == 0 else "  "
        _safe_print(prefix + line)


def warning(message):
    info(message, icon="⚠️")


def section(title, detail=None, icon="▶"):
    heading = f"{icon} {title}"
    lines = [colorize(rule(heading), "blue")]
    if detail:
        lines.append(colorize(str(detail), "dim"))
    _safe_print("\n".join(lines))


def key_values(title, items, icon="•"):
    shown = [(key, value) for key, value in items if value not in (None, "")]
    if not shown:
        return
    _safe_print(colorize(title, "bold"))
    key_width = min(max(len(str(key)) for key, _ in shown), 24)
    for key, value in shown:
        wrapped = textwrap.wrap(str(value), width=max(_WIDTH - key_width - 8, 20)) or [""]
        _safe_print(f"  {icon} {str(key):<{key_width}} : {wrapped[0]}")
        for line in wrapped[1:]:
            _safe_print(f"    {'':<{key_width}}   {line}")


def summarize_sequence(values, limit=5):
    values = list(values or [])
    if len(values) <= limit:
        return str(values)
    head = values[:limit]
    return f"{head} ... (+{len(values) - limit} more)"


def dataframe_summary(df, label="DataFrame", max_rows=6):
    shape = getattr(df, "shape", None)
    columns = list(getattr(df, "columns", []))
    key_values(label, [
        ("shape", shape),
        ("columns", summarize_sequence(columns, limit=8)),
    ], icon="·")
    if hasattr(df, "head"):
        preview = df.head(max_rows)
        _safe_print(textwrap.indent(str(preview), "  "))
