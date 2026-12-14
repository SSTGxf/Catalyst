"""Structured workload editor and independent baseline profiling configuration."""
import copy
from pathlib import Path
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QLabel,QPlainTextEdit,QFormLayout,QSpinBox,QDialogButtonBox,QMessageBox)

def profile_config(config, source_path):
    if not isinstance(config,dict) or not config.get("test") or not config.get("benchmark"):
        raise ValueError("Save a reviewed test and benchmark workload first.")
    cfg=copy.deepcopy(config)
    prof=cfg.setdefault("profiling",{})
    prof["telemetry"]=True
    argv=prof.get("command",cfg["benchmark"])
    if len(argv)>=2 and argv[0]=="{python}" and (not argv[1].startswith("-") or argv[1]=="-m" and len(argv)>=3):
        prof["python"]=True
    exp=prof.get("windows",{}).get("export",{})
    if exp.get("profile") and not Path(exp["profile"]).is_absolute():
        exp["profile"]=str((Path(source_path).resolve().parent/exp["profile"]).resolve())
    return cfg

def render_commands(commands):
    return "\n\n".join("\n".join(cmd) for cmd in commands)

def parse_commands(text):
    # One token per line means spaces in paths/arguments do not require shell escaping.
    result=[]; command=[]
    for line in text.splitlines():
        if line.strip():
            if "\x00" in line: raise ValueError("NUL in command argument")
            command.append(line.strip())
        elif command:
            result.append(command); command=[]
    if command: result.append(command)
    return result

class WorkloadDialog(QDialog):
    def __init__(self,parent,config):
        super().__init__(parent)
        self.cfg=copy.deepcopy(config)
        self.setWindowTitle("Configure project workload")
        self.resize(760,760)
        layout=QVBoxLayout(self)
        hint=QLabel("Enter one executable or argument per line, with a blank line between commands. Paths containing spaces need no quotes. Use {python} for the selected interpreter. All commands must be trusted and project-relative where appropriate. The benchmark must complete a fixed workload and exit.")
        hint.setWordWrap(True); layout.addWidget(hint)
        self.fields={}
        for title,key,default in (("Build commands (optional)","build",[]),("Correctness tests (required)","test",[]),("Benchmark command (exactly one)","benchmark",[])):
            layout.addWidget(QLabel(title))
            value=config.get(key,default)
            if key=="benchmark": value=[value] if value else []
            editor=QPlainTextEdit(render_commands(value))
            self.fields[key]=editor; layout.addWidget(editor,1)
        form=QFormLayout()
        self.samples=QSpinBox(); self.samples.setRange(5,100); self.samples.setValue(max(5,min(100,config.get("samples",9))))
        self.warmups=QSpinBox(); self.warmups.setRange(0,20); self.warmups.setValue(min(20,config.get("warmups",2)))
        self.timeout=QSpinBox(); self.timeout.setRange(1,86400); self.timeout.setValue(min(86400,config.get("timeout_seconds",300)))
        form.addRow("Samples",self.samples); form.addRow("Warmups",self.warmups); form.addRow("Timeout per command (s)",self.timeout); layout.addLayout(form)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.check); buttons.rejected.connect(self.reject); layout.addWidget(buttons)
    def configuration(self):
        cfg=copy.deepcopy(self.cfg)
        for key,editor in self.fields.items():
            cmds=parse_commands(editor.toPlainText())
            if key=="benchmark":
                if len(cmds)!=1: raise ValueError("Exactly one benchmark command is required.")
                cfg[key]=cmds[0]
            else:
                if key=="test" and not cmds: raise ValueError("At least one correctness test is required.")
                cfg[key]=cmds
        cfg.update(samples=self.samples.value(),warmups=self.warmups.value(),timeout_seconds=self.timeout.value())
        return cfg
    def check(self):
        try: self.configuration()
        except ValueError as exc: QMessageBox.warning(self,"Workload",str(exc)); return
        self.accept()
