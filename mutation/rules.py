"""Opt-in, deterministic source transformation candidates."""
from dataclasses import dataclass
import re
import io
import tokenize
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

RULES = ("cpp_unroll", "python_range_sum", "glsl_define", "cpp_define", "hlsl_define", "cpp_constexpr", "python_int", "glsl_lds_padding", "python_auto_range_sum", "python_auto_copy_len", "python_auto_invariant", "cpp_simd_hint", "cpp_cache_block", "cmake_compiler_option", "cmake_ipo", "cpp_unsigned_div_pow2", "cmake_pgo", "sdk_literal", "cmake_auto_native", "cpp_auto_unsigned_pow2", "cmake_auto_shader", "python_auto_stepped_sum", "cpp_auto_unsigned_mul_pow2", "python_auto_copy_membership")
CPP = {".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh"}

def _python_comments(text):
    """Only real full-line comment tokens can opt in Python source."""
    try:
        return {token.start[0] for token in tokenize.generate_tokens(io.StringIO(text).readline)
                if token.type == tokenize.COMMENT}
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return set()


def _integer_choices(marker, current):
    # Canonical positive decimal literals: no leading zero/octal ambiguity.
    literals = marker.split()
    if any(not re.fullmatch(r"[1-9][0-9]{0,4}", value) for value in literals):
        return ()
    values = sorted(set(map(int, literals)))
    if not 2 <= len(values) <= 16 or current not in values or values[-1] > 65536:
        return ()
    return tuple(value for value in values if value != current)


def generate_edits(path, original, rules):
    """Yield compact, baseline-relative edits at explicitly marked sites."""
    suffix = PurePosixPath(path).suffix.lower()
    try:
        text = original.decode("utf-8")
    except UnicodeDecodeError:
        return
    lines = text.splitlines(keepends=True)
    if "cmake_auto_native" in rules:
        from .native_auto import sites as native_sites
        yield from native_sites(path,text,Edit)
    if "cmake_auto_shader" in rules:
        from .native_auto import shader_sites
        yield from shader_sites(path,text,Edit)
    if suffix in CPP and "cpp_auto_unsigned_mul_pow2" in rules:
        from .clang_rules import unsigned_div_sites
        yield from unsigned_div_sites(path,text,Edit,automatic=True,multiply=True)
    if suffix in CPP and "cpp_auto_unsigned_pow2" in rules:
        from .clang_rules import unsigned_div_sites
        yield from unsigned_div_sites(path,text,Edit,automatic=True)
    if suffix in CPP and "cpp_unsigned_div_pow2" in rules:
        from .clang_rules import unsigned_div_sites
        yield from unsigned_div_sites(path,text,Edit)
    if suffix==".py" and "python_auto_copy_membership" in rules:
        from .semantic_python import copy_membership_sites
        yield from copy_membership_sites(path,text,Edit)
    if suffix==".py" and "python_auto_stepped_sum" in rules:
        from .semantic_python import sites as stepped_sites
        yield from stepped_sites(path,text,Edit)
    if suffix==".py" and "python_auto_range_sum" in rules:
        from .automatic import range_sum_sites
        yield from range_sum_sites(path,text,Edit)
    if suffix==".py":
        from .redundancy import sites
        yield from sites(path,text,Edit,rules)
    # Only the recognized GEMM layout; do not alter dispatch geometry or
    # macro defaults overridden by compiler arguments. Padding is a hypothesis.
    if "glsl_lds_padding" in rules and suffix==".comp" and all(s in text for s in (
            "layout(local_size_x=8,local_size_y=8) in;",
            "shared float sa[TILE_M][17];","shared float sb[16][33];",
            "sa[ly+i*8u][j]","sb[j][lx+24u]","j<16u","i<512u","q=i%32u")):
        for i,line in enumerate(lines):
            match=re.fullmatch(r"(shared float (sa|sb)\[(?:TILE_M|16)\]\[)(17|33)(\];[ \t]*(?:\r?\n)?)",line)
            if match:
                current=int(match[3])
                for value in (current-1,current+1,current+3):
                    yield Edit(path,f"glsl_lds_padding_{match[2]}_{value}",i+1,i,i+1,
                               (match[1]+str(value)+match[4],))
    # Explicitly marked single compiler option, no arbitrary CMake command changes.
    if "cmake_compiler_option" in rules and PurePosixPath(path).name=="CMakeLists.txt":
        gcc={"-O2","-O3","-Os","-Og"}
        msvc={"/O1","/O2","/Ox"}
        for i,line in enumerate(lines[:-1]):
            marker=re.fullmatch(r"[ \t]*# catalyst:compiler ([^\r\n]+)",line.rstrip("\r\n"))
            target=re.fullmatch(r"([ \t]*target_compile_options\([A-Za-z0-9_.+-]+[ \t]+PRIVATE[ \t]+)([^ \t)]+)(\)[ \t]*(?:\r?\n)?)",lines[i+1])
            if marker and target:
                choices=marker[1].split()
                current=target[2]
                if len(set(choices))>=2 and current in choices and (set(choices)<=gcc or set(choices)<=msvc):
                    for option in sorted(set(choices)-{current}):
                        yield Edit(path,"cmake_compiler_option_"+option[1:],i+1,i+1,i+2,(target[1]+option+target[3],))
    if "cmake_ipo" in rules and PurePosixPath(path).name=="CMakeLists.txt":
        for i,line in enumerate(lines[:-1]):
            if line.strip()!="# catalyst:ipo": continue
            match=re.fullmatch(r"([ \t]*set_property\(TARGET[ \t]+[A-Za-z0-9_.+-]+[ \t]+PROPERTY[ \t]+INTERPROCEDURAL_OPTIMIZATION[ \t]+)(ON|OFF)(\)[ \t]*(?:\r?\n)?)",lines[i+1])
            if match:
                value="OFF" if match[2]=="ON" else "ON"
                yield Edit(path,"cmake_ipo_"+value,i+1,i+1,i+2,(match[1]+value+match[3],))
    if "cmake_pgo" in rules and PurePosixPath(path).name=="CMakeLists.txt":
        from integration.pgo import switch
        if "# catalyst:pgo" in text:
            try: enabled=switch(text)
            except ValueError: enabled=None
            if enabled is not None:
                i=next(i for i,line in enumerate(lines[:-1]) if line.strip()=="# catalyst:pgo")
                value="OFF" if enabled else "ON"
                updated=re.sub(r"\b(ON|OFF)\b",value,lines[i+1],count=1)
                yield Edit(path,"cmake_pgo_"+value,i+1,i+1,i+2,(updated,))
    python_comments = _python_comments(text) if suffix == ".py" else set()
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
        if "cpp_constexpr" in rules and suffix in CPP:
            mark = re.fullmatch(r"[ \t]*// catalyst:constexpr ([0-9]+(?: [0-9]+){1,15})[ \t]*", line.rstrip("\r\n"))
            declaration = re.fullmatch(r"([ \t]*(?:static[ \t]+)?constexpr[ \t]+(?:unsigned[ \t]+int|int|std::size_t|size_t)[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]*=[ \t]*)([1-9][0-9]{0,4})([ \t]*;[ \t]*(?:\r?\n)?)", lines[i+1])
            if mark and declaration:
                for value in _integer_choices(mark[1], int(declaration[3])):
                    yield Edit(path, f"cpp_constexpr_{declaration[2]}_{value}", i+1, i+1, i+2,
                               (declaration[1] + str(value) + declaration[4],))
        if "python_int" in rules and suffix == ".py" and i+1 in python_comments:
            mark = re.fullmatch(r"([ \t]*)# catalyst:int ([0-9]+(?: [0-9]+){1,15})[ \t]*", line.rstrip("\r\n"))
            if mark:
                assignment = re.fullmatch(re.escape(mark[1]) + r"([A-Za-z_][A-Za-z0-9_]*)([ \t]*=[ \t]*)([1-9][0-9]{0,4})([ \t]*(?:\r?\n)?)", lines[i+1])
                if assignment:
                    for value in _integer_choices(mark[2], int(assignment[3])):
                        yield Edit(path, f"python_int_{assignment[1]}_{value}", i+1, i+1, i+2,
                                   (mark[1] + assignment[1] + assignment[2] + str(value) + assignment[4],))
        if "cpp_cache_block" in rules and suffix in CPP:
            marker=re.fullmatch(r"[ \t]*// catalyst:cache-block ([1-9][0-9]{0,5}) ([0-9]+(?: [0-9]+){1,15})[ \t]*",line.rstrip("\r\n"))
            declaration=re.fullmatch(r"([ \t]*(?:static[ \t]+)?constexpr[ \t]+(?:int|std::size_t|size_t)[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]*=[ \t]*)([1-9][0-9]{0,4})([ \t]*;[ \t]*(?:\r?\n)?)",lines[i+1])
            if marker and declaration:
                per_item=int(marker[1])
                for value in _integer_choices(marker[2],int(declaration[3])):
                    yield Edit(path,f"cpp_cache_block_{declaration[2]}_{value}_bytes_{value*per_item}",i+1,i+1,i+2,
                               (declaration[1]+str(value)+declaration[4],))
        if "cpp_simd_hint" in rules and suffix in CPP:
            marker=re.fullmatch(r"([ \t]*)// catalyst:simd[ \t]*",line.rstrip("\r\n"))
            if marker and re.match(r"\s*for\s*\(",lines[i+1]):
                indent=marker[1]
                for width in (2,4,8,16):
                    block=["#if defined(__clang__)",f"#pragma clang loop vectorize_width({width})","#endif"]
                    yield Edit(path,f"cpp_simd_hint_{width}",i+1,i+1,i+1,
                               ("".join(indent+s+ending for s in block),))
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
        if "python_range_sum" in rules and suffix == ".py" and i+1 in python_comments:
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
