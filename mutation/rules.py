"""Opt-in, deterministic source transformation candidates."""
from dataclasses import dataclass
import re
from pathlib import PurePosixPath

@dataclass(frozen=True)
class Mutation:
    path: str
    rule: str
    line: int
    replacement: bytes

@dataclass(frozen=True)
class Edit:
    """Half-open line span in the original UTF-8 source, never a shifted offset."""
    path: str
    rule: str
    line: int
    start: int
    stop: int
    replacement_lines: tuple

RULES = ("cpp_unroll", "python_range_sum", "glsl_define", "cpp_define", "hlsl_define")
CPP = {".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh"}

def generate_edits(path, original, rules):
    """Yield compact, baseline-relative edits at explicitly marked sites."""
    suffix = PurePosixPath(path).suffix.lower()
    try:
        text = original.decode("utf-8")
    except UnicodeDecodeError:
        return
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines[:-1]):
        ending = "\r\n" if line.endswith("\r\n") else "\n"
        define_rule=("glsl_define" if suffix in {".comp",".glsl",".vert",".frag"} else
                     "hlsl_define" if suffix in {".hlsl",".hlsli"} else
                     "cpp_define" if suffix in CPP else None)
        if define_rule and define_rule in rules:
            mark=re.fullmatch(r"[ \t]*// catalyst:define ([0-9]+(?: [0-9]+){1,15})[ \t]*",line.rstrip("\r\n"))
            definition=re.fullmatch(r"([ \t]*#define[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]+)([0-9]+)([ \t]*(?:\r?\n)?)",lines[i+1])
            if mark and definition:
                choices=sorted(set(int(v) for v in mark[1].split()))
                current=int(definition[3])
                if current in choices and all(1<=v<=65536 for v in choices):
                    for value in choices:
                        if value==current:
                            continue
                        yield Edit(path,f"{define_rule}_{definition[2]}_{value}",i+1,i+1,i+2,
                                   (definition[1]+str(value)+definition[4],))
        if "cpp_unroll" in rules and suffix in CPP:
            match = re.fullmatch(r"([ \t]*)// catalyst:unroll[ \t]*", line.rstrip("\r\n"))
            if match and re.match(r"\s*for\s*\(", lines[i+1]):
                indent = match[1]
                for count in (2, 4, 8):
                    block = [
                        "#if defined(__clang__)",
                        f"#pragma clang loop unroll_count({count})",
                        "#elif defined(__GNUC__)",
                        f"#pragma GCC unroll {count}",
                        "#endif",
                    ]
                    insert = "".join(indent + s + ending for s in block)
                    yield Edit(path,f"cpp_unroll_{count}",i+1,i+1,i+1,(insert,))
        if "python_range_sum" in rules and suffix == ".py":
            # Explicit opt-in contract: built-in sum and range; standard integer n.
            match = re.fullmatch(r"([ \t]*)# catalyst:range-sum[ \t]*", line.rstrip("\r\n"))
            if not match:
                continue
            indent = match[1]
            # Only an exact canonical expression; no arbitrary AST rewrites.
            expr = re.fullmatch(re.escape(indent) + r"return sum\(range\(([A-Za-z_][A-Za-z0-9_]*)\)\)[ \t]*(\r?\n)?", lines[i+1])
            if expr:
                n = expr[1]
                yield Edit(path,"python_range_sum_formula",i+1,i+1,i+1,(
                    f"{indent}if type({n}) is int and {n} >= 0:{ending}",
                    f"{indent}    return {n} * ({n} - 1) // 2{ending}",
                ))

def apply_edits(original, edits):
    """Apply non-overlapping spans in reverse order to preserve baseline offsets."""
    lines=original.decode("utf-8").splitlines(keepends=True)
    previous=len(lines)+1
    for edit in sorted(edits,key=lambda e:(e.start,e.stop),reverse=True):
        if not 0<=edit.start<=edit.stop<=len(lines) or edit.stop>previous or edit.start==previous:
            raise ValueError("Conflicting or invalid source edits")
        lines[edit.start:edit.stop]=edit.replacement_lines
        previous=edit.start
    return "".join(lines).encode("utf-8")

def generate(path, original, rules):
    """Backwards-compatible single-site mutation API."""
    for edit in generate_edits(path,original,rules):
        yield Mutation(path,edit.rule,edit.line,apply_edits(original,[edit]))
