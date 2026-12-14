"""Bounded marker-free CMake C++ compiler hypotheses, never fast-math or ISA assumptions."""
import re
from pathlib import PurePosixPath

TARGET=re.compile(r"\s*add_executable\(([A-Za-z_][A-Za-z0-9_.+-]*)\s+([A-Za-z0-9_./+ -]+)\)\s*",re.I)
def targets(text):
    # Refuse bracket strings/comments, which require a full CMake parser.
    if re.search(r"\[=*\[",text): return
    for i,line in enumerate(text.splitlines(keepends=True)):
        m=TARGET.fullmatch(line.rstrip("\r\n"))
        if not m: continue
        sources=m[2].split()
        if not sources or not all(PurePosixPath(x).suffix.lower() in (".cpp",".cc",".cxx",".c",".h",".hpp",".hh") for x in sources): continue
        if not any(PurePosixPath(x).suffix.lower() in (".cpp",".cc",".cxx") for x in sources): continue
        yield i,m[1],line

def sites(path,text,Edit):
    if PurePosixPath(path).name!="CMakeLists.txt": return
    for i,target,line in targets(text):
        ending="\r\n" if line.endswith("\r\n") else "\n"
        base=line.rstrip("\r\n")+ending
        options=(
            ("size","-Os","/O1"),
            ("speed","-O3","/O2"),
            ("inline","-finline-functions","/Ob2"),
            ("unroll","-funroll-loops",None))
        for name,gcc,msvc in options:
            args=['"$<$<COMPILE_LANG_AND_ID:CXX,GNU,Clang,AppleClang>:'+gcc+'>"']
            if msvc: args.append('"$<$<COMPILE_LANG_AND_ID:CXX,MSVC>:'+msvc+'>"')
            command="target_compile_options("+target+" PRIVATE "+" ".join(args)+")"+ending
            yield Edit(path,"cmake_auto_native_"+name,i+1,i,i+1,(base,command))
        # Guard IPO using the toolchain's own support check.
        commands=("include(CheckIPOSupported)"+ending,
                  "check_ipo_supported(RESULT catalyst_ipo_supported LANGUAGES CXX)"+ending,
                  "if(catalyst_ipo_supported)"+ending,
                  "  set_property(TARGET "+target+" PROPERTY INTERPROCEDURAL_OPTIMIZATION TRUE)"+ending,
                  "endif()"+ending)
        yield Edit(path,"cmake_auto_native_ipo",i+1,i,i+1,(base,*commands))
