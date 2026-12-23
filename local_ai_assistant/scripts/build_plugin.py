#!/usr/bin/env python3
"""Build the single-file ``local_ai_assistant.plugin`` distribution.

exteraGram accepts two plugin shapes:

* structured Elyx archives (``.elyx`` / ``.eaf``) — see ``build_elyx.sh``;
* single Python files renamed to ``.plugin`` — sent to Saved Messages and
  tapped to install. This is what most community plugins use.

The single file is generated from the modular sources in ``plugin/src``
(the source of truth, covered by ``tests/``), so the two distributions
cannot drift apart. The builder concatenates the pure modules first and
``main.py`` last, strips inter-module imports, and injects the top-level
metadata that single-file plugins require (``__id__`` etc., parsed by AST
by the loader).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "plugin" / "src"
OUTPUT = ROOT / "local_ai_assistant.plugin"

# Pure modules first (no local imports), then the plugin shell.
MODULE_ORDER = [
    "storage.py",
    "assistant.py",
    "style.py",
    "model_catalog.py",
    "native_lib.py",
    "llama_engine.py",
    "history.py",
    "main.py",
]

# Imports that only make sense between separate files; dropped in one file.
# Matches both flat (`from assistant import ...`) and relative
# (`from .assistant import ...`) forms.
_LOCAL_IMPORT_RE = re.compile(
    r"^(?:from|import)\s+\.? ?(assistant|style|llama_engine|model_catalog|history|storage)\b"
)

_HEADER = '''\
"""Local AI Assistant for exteraGram (single-file plugin).

Drafts replies in the account owner's style with a fully local GGUF model
(libllama.so via ctypes, llama.cpp b6583). Per contact: disabled / drafts /
auto-reply. Auto-reply is OFF by default and never answers sensitive
topics without review. No message content leaves the device and nothing
is logged. See the modular sources in plugin/src (same code, split).
"""

from __future__ import annotations
'''


# Metadata is emitted at the END of the generated file on purpose: the
# loader parses it statically with AST (position does not matter), but a
# top-level ``__name__ = "Local AI Assistant"`` would clobber the module's
# own ``__name__`` during execution and break dataclass annotation
# resolution. Keeping metadata last is harmless for the AST parser.
_METADATA = '''

# ---------------------------------------------------------------------------
# Single-file plugin metadata (parsed statically by the loader via AST)
# ---------------------------------------------------------------------------
__id__ = "local_ai_assistant"
__name__ = "Local AI Assistant"
__description__ = (
    "Local AI assistant: drafts replies in the account owner's style. "
    "Models run entirely on-device (GGUF via libllama). Per-contact modes: "
    "disabled, drafts only, or auto-reply. Auto-reply is off by default."
)
__author__ = "taipuha"
__version__ = "1.0.0"
__icon__ = "exteraPlugins/1"
__app_version__ = ">=12.5.1"
__sdk_version__ = ">=1.4.4.3"
__category__ = ["integrations", "chats"]
__requirements__ = []
'''

# Lines in main.py that only exist for the modular layout.
_DROP_PATTERNS = [
    re.compile(r"^sys\.path\.insert\(.*$"),  # sibling-import bootstrap
    re.compile(r"^# Sibling modules.*$"),
]


def _drop_import_try_blocks(text: str) -> str:
    """Remove a top-level try/except whose bodies hold only local imports.

    main.py wraps sibling imports in try/except (relative vs flat). Once
    concatenated, both branches are dead code; leaving an empty try body
    is a SyntaxError, so drop the whole construct.
    """
    out: list[str] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if lines[i] == "try:":
            # Find matching except at column 0; check bodies are only
            # local imports / blanks.
            j = i + 1
            body_ok = True
            while j < len(lines) and not lines[j].startswith("except "):
                if lines[j].strip() and not _LOCAL_IMPORT_RE.match(lines[j].strip()):
                    body_ok = False
                    break
                j += 1
            if body_ok and j < len(lines):
                k = j + 1
                while k < len(lines) and (not lines[k].strip() or lines[k].startswith((" ", "\t"))):
                    if lines[k].strip() and not _LOCAL_IMPORT_RE.match(lines[k].strip()):
                        body_ok = False
                        break
                    k += 1
                if body_ok:
                    i = k
                    continue
        out.append(lines[i])
        i += 1
    return "\n".join(out).rstrip() + "\n"


def _clean_module(path: Path) -> str:
    lines = []
    skipping_parenthesised_import = False
    skipping_file_guard_block = False
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if skipping_file_guard_block:
            # Drop the whole `if "__file__" in globals():` fallback block
            # (unneeded once modules are concatenated).
            if stripped and not line.startswith((" ", "\t")):
                skipping_file_guard_block = False
            else:
                continue
        if stripped == 'if "__file__" in globals():':
            skipping_file_guard_block = True
            continue
        if skipping_parenthesised_import:
            if ")" in stripped:
                skipping_parenthesised_import = False
            continue
        if stripped == "from __future__ import annotations":
            continue
        if _LOCAL_IMPORT_RE.match(stripped):
            if stripped.endswith("(") and ")" not in stripped:
                skipping_parenthesised_import = True
            continue
        if any(pattern.match(stripped) for pattern in _DROP_PATTERNS):
            continue
        lines.append(line)
    return _drop_import_try_blocks("\n".join(lines).rstrip() + "\n")


def build() -> Path:
    parts = [_HEADER]
    for name in MODULE_ORDER:
        parts.append(f"\n# =====================================================================\n"
                     f"# {name}\n# =====================================================================\n")
        parts.append(_clean_module(SRC / name))
    parts.append(_METADATA)
    OUTPUT.write_text("\n".join(parts), encoding="utf-8")
    return OUTPUT


if __name__ == "__main__":
    print(f"Built: {build()}")
