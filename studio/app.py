"""Catalyst Studio: Qt dashboard and local experiment launcher."""
import json
import os
import sys
import uuid
import shutil
import time
import tempfile
from datetime import datetime
from pathlib import Path

import psutil
from PySide6.QtCore import Qt, QProcess, QTimer, QStandardPaths, QPointF, QProcessEnvironment
from PySide6.QtGui import QColor, QPainter, QPen, QFont, QTextCharFormat, QTextCursor, QPolygonF, QPixmap, QIcon
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QVBoxLayout,
    QHBoxLayout, QGridLayout, QComboBox, QProgressBar, QTableWidget, QTableWidgetItem,
    QHeaderView, QPlainTextEdit, QFileDialog, QDialog, QDialogButtonBox, QFormLayout,
    QLineEdit, QMessageBox, QScrollArea, QSizePolicy, QMenu, QStackedWidget, QSpinBox, QCheckBox
)
from .model import read_json, load_run, patch_text, visual_parity
from .github_browser import GitHubDialog
from integration.github_native import account_name
from .autopilot import PRESETS, apply_preset, load_queue, save_queue
from .workbench import WorkloadDialog
from . import results as dashboard_results

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
FROZEN = getattr(sys, "frozen", False)

def engine_command(args):
    if FROZEN:
        return str(ROOT / "CatalystEngine.exe"), list(args)
    if args == ["--telemetry"]:
        return sys.executable, ["-m","studio.hardware"]
    if args == ["--inventory"]:
        return sys.executable, ["-c", "import json; from profiling.gpu.inventory import inventory; print(json.dumps(inventory()))"]
    return sys.executable, [str(ROOT/"catalyst.py"), *args]

def configure_engine(process, args, settings=None):
    args=list(args)
    settings=settings or {}
    if args[:1]!=["--v1"] and args not in (["--inventory"],["--telemetry"],["--version"]):
        for key,flag in (("CATALYST_GIT","--git"),("CATALYST_CMAKE","--cmake"),("CATALYST_PYTHON","--python")):
            if settings.get(key): args.extend([flag,settings[key]])
    program, argv = engine_command(args)
    process.setProgram(program)
    process.setArguments(argv)
    process.setWorkingDirectory(str(ROOT))
    env = QProcessEnvironment.systemEnvironment()
    for key in ("CATALYST_GIT","CATALYST_CMAKE","CATALYST_PYTHON"):
        if key in settings:
            if settings[key]: env.insert(key,settings[key])
            else: env.remove(key)
    if FROZEN:
        env.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
        for key,relative in (("CATALYST_GIT","mingit/cmd/git.exe"),("CATALYST_PYTHON","python-runtime/python.exe")):
            bundled=ROOT/relative
            if not settings.get(key) and bundled.is_file(): env.insert(key,str(bundled))
    process.setProcessEnvironment(env)

ORANGE = "#ff6b22"
GREEN = "#37ef72"
MUTED = "#a1a1aa"
STYLE = """
QMainWindow,QWidget { background:#101113; color:#f1f1f3; font-family:'Segoe UI'; font-size:13px; }
QFrame#panel { background:#181a1e; border:1px solid #34363c; border-radius:8px; }
QFrame#sidebar { background:#151619; border-right:1px solid #383940; }
QLabel { background:transparent; }
QLabel#muted { color:#a1a1aa; } QLabel#title { font-size:27px; font-weight:700; }
QLabel#section { font-size:15px; font-weight:650; } QLabel#metric { font-size:17px; font-weight:700; }
QLabel#navgroup { color:#a1a1aa; font-size:11px; font-weight:700; padding:4px 8px 1px; }
QLabel#cardcaption { color:#a1a1aa; font-size:12px; }
QPushButton { background:#191a1e; border:1px solid #45464c; border-radius:5px; padding:8px 12px; text-align:left; }
QPushButton:hover { border-color:#ff6b22; } QPushButton:disabled { color:#666; }
QPushButton#primary { background:#db4f0a; border:1px solid #ff8b48; font-weight:700; text-align:center; }
QPushButton#nav { border:1px solid transparent; background:transparent; padding:4px 8px; }
QPushButton#nav:hover { background:#24252a; border-color:#414249; }
QPushButton:focus { border-color:#ff8b48; }
QPushButton#nav:checked, QPushButton#project:checked { background:#572b18; border:1px solid #ff6b22; }
QComboBox,QLineEdit,QPlainTextEdit { background:#0d0e11; border:1px solid #414249; border-radius:4px; padding:5px; }
QPlainTextEdit { font-family:Consolas,monospace; font-size:12px; }
QTableWidget { background:#101114; alternate-background-color:#15161a; gridline-color:#28292d; border:0; }
QHeaderView::section { background:#1a1b1f; border:0; padding:5px; color:#b8b8c0; }
QTableWidget::item:selected { background:#69351e; color:white; }
QProgressBar { background:#303137; border:0; border-radius:3px; text-align:right; color:white; }
QProgressBar::chunk { background:#31cd61; border-radius:3px; }
QScrollArea { border:0; }
QScrollBar:vertical { background:#111215; width:10px; margin:0; }
QScrollBar::handle:vertical { background:#45464c; min-height:24px; border-radius:4px; }
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height:0; }
"""
NAV_ITEMS = ("Dashboard","Projects","Benchmarks","Runtime","Discovery","Optimizer","Live Monitor","Validation","Patch Review","Experiment Log","Hardware","Settings","Tutorial")
NAV_ICONS = ("⌂","▱","◷","▶","⌕","⚒","⌁","✓","〈/〉","▤","▣","⚙","?")
NAV_GROUPS = (
    ("WORKSPACE", ("Dashboard", "Projects")),
    ("OPTIMIZE", ("Discovery", "Optimizer")),
    ("BENCHMARK", ("Benchmarks", "Runtime")),
    ("RESULTS", ("Live Monitor", "Validation", "Patch Review", "Experiment Log")),
    ("SYSTEM", ("Hardware", "Settings", "Tutorial")),
)
NAV_HINTS = {
    "Dashboard": "All measured results and performance progression",
    "Projects": "Import and configure a project",
    "Discovery": "Scan committed source for opportunities",
    "Optimizer": "Configure and run a project optimization",
    "Benchmarks": "Compare finite executable workloads",
    "Runtime": "Record and compare game replays",
    "Live Monitor": "Engine output and active experiment progress",
    "Validation": "Inspect correctness and visual parity",
    "Patch Review": "Review and export verified patches",
    "Experiment Log": "Inspect previous project runs",
    "Hardware": "CPU, memory and adapter information",
    "Settings": "Toolchain and storage settings",
    "Tutorial": "Interactive setup and first optimization guide",
}

def catalyst_icon():
    pix = QPixmap(64,64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    def poly(color, points):
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(x,y) for x,y in points]))
    poly("#ff731d", [(7,19),(31,5),(53,15),(45,25),(31,19),(19,26),(16,39),(7,46)])
    poly("#bf430c", [(7,19),(19,26),(16,39),(7,46)])
    poly("#ff6b22", [(7,46),(16,39),(31,46),(45,39),(56,46),(33,59)])
    poly("#e9560b", [(7,46),(31,46),(33,59)])
    poly("#ff873b", [(48,29),(55,25),(60,29),(55,33)])
    p.end()
    return pix

def label(text="", name=None):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    if name: w.setObjectName(name)
    return w

def panel(title):
    frame = QFrame()
    frame.setObjectName("panel")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(12, 9, 12, 9)
    layout.setSpacing(7)
    layout.addWidget(label(title, "section"))
    return frame, layout

def table(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.verticalHeader().hide()
    t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    return t

def fill(t, rows):
    t.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            t.setItem(i, j, item)

def fmt(value, suffix=""):
    return "—" if value is None else f"{value:.2f}{suffix}"

class Plot(QWidget):
    def __init__(self):
        super().__init__()
        self.data = {}
        self.setMinimumHeight(125)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(48, 20, -15, -30)
        rows = self.data.get("rows", [])
        baseline = self.data.get("baseline")
        values = [x["result"] for x in rows if x["result"] is not None]
        if baseline is None or not values:
            p.setPen(QColor(MUTED))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No measured candidates yet")
            return
        lo, hi = min(values + [baseline]), max(values + [baseline])
        pad = max((hi-lo)*.15, hi*.02, .001)
        lo, hi = max(0, lo-pad), hi+pad
        def y(v): return r.bottom() - (v-lo)/(hi-lo)*r.height()
        def x(i): return r.left() + i/max(1,len(rows))*r.width()
        for i in range(5):
            v = lo+(hi-lo)*i/4
            p.setPen(QColor("#36373d"))
            p.drawLine(QPointF(r.left(), y(v)), QPointF(r.right(), y(v)))
            p.setPen(QColor(MUTED))
            p.drawText(2, int(y(v))+4, f"{v:.2f}")
        p.setPen(QPen(QColor("#a2a3a8"), 2, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(r.left(), y(baseline)), QPointF(r.right(), y(baseline)))
        p.setPen(QPen(QColor(ORANGE), 2))
        prev = QPointF(x(0), y(baseline))
        best = baseline
        for i, row in enumerate(rows, 1):
            if row["decision"] == "review_required" and row["result"] is not None:
                best = min(best, row["result"])
            nxt = QPointF(x(i), y(best))
            p.drawLine(prev, QPointF(nxt.x(), prev.y()))
            p.drawLine(QPointF(nxt.x(), prev.y()), nxt)
            prev = nxt
        p.setPen(QColor(MUTED))
        p.drawText(r.left(), self.height()-7, "Completed candidates · best reviewable measured time (ms)")

class SelectedPlot(Plot):
    """Dashboard plots actual measurements and keeps rejected candidates visible."""
    def paintEvent(self,event):
        series=self.data.get("series")
        if not series: return super().paintEvent(event)
        points=[(i,x) for i,x in enumerate(series) if x.get("value") is not None]
        if not points: return super().paintEvent(event)
        p=QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r=self.rect().adjusted(52,18,-18,-40)
        vals=[item["value"] for _,item in points]
        low,high=min(vals),max(vals)
        pad=max((high-low)*.12,abs(high)*.025,.001); low,high=low-pad,high+pad
        def y(v): return r.bottom()-(v-low)/(high-low)*r.height()
        def x(i): return r.left()+i/max(1,len(series)-1)*r.width()
        for k in range(4):
            v=low+(high-low)*k/3
            p.setPen(QColor("#373a41")); p.drawLine(QPointF(r.left(),y(v)),QPointF(r.right(),y(v)))
            p.setPen(QColor(MUTED)); p.drawText(2,int(y(v))+4,f"{v:.2f}")
        if series[0].get("value") is not None:
            p.setPen(QPen(QColor(MUTED),1,Qt.PenStyle.DashLine))
            p.drawLine(QPointF(r.left(),y(series[0]["value"])),QPointF(r.right(),y(series[0]["value"])))
        prev=None
        for i,item in points:
            pt=QPointF(x(i),y(item["value"]))
            if prev is not None:
                p.setPen(QPen(QColor(ORANGE),2)); p.drawLine(prev,pt)
            prev=pt
            p.setPen(QPen(QColor("#101113"),1))
            p.setBrush(QColor(ORANGE if item.get("confirmed") else MUTED)); p.drawEllipse(pt,4,4)
            if len(series)<=8:
                p.setPen(QColor(MUTED)); p.drawText(int(pt.x())-12,r.bottom()+17,item["label"][:8])
        p.setPen(QColor(MUTED))
        p.drawText(r.left(),self.height()-7,self.data.get("caption","Measured values"))

class Tree(QWidget):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.setMinimumHeight(145)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.rows:
            p.setPen(QColor(MUTED))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No evaluated configurations")
            return
        # A star from the common baseline is honest: these are not inferred parent-child relationships.
        rows = self.rows[-18:]
        origin = QPointF(18, self.height()/2)
        p.setPen(QPen(QColor("#d4d4d8"), 2))
        p.drawEllipse(origin, 6, 6)
        for i, row in enumerate(rows):
            col, index = divmod(i, 6)
            end = QPointF(65+col*max(36,(self.width()-90)/3), 12+index*(self.height()-24)/5)
            color = GREEN if row["decision"] == "review_required" else "#eb5555"
            if "deferred" in row["decision"]: color = MUTED
            p.setPen(QPen(QColor("#43454a"), 1))
            p.drawLine(origin,end)
            p.setPen(QPen(QColor(color),2))
            p.setBrush(QColor("#141518"))
            p.drawEllipse(end,5,5)

class ProjectDialog(QDialog):
    def __init__(self, parent, project=None):
        super().__init__(parent)
        self.setWindowTitle("Catalyst project")
        self.resize(780,300)
        form = QFormLayout(self)
        self.fields = {}
        for key, caption in (("name","Project name"),("source","Trusted project source"),
                             ("config","Reviewed experiment JSON"),("mutations","Reviewed mutation JSON")):
            edit = QLineEdit((project or {}).get(key,(project or {}).get("repo","") if key=="source" else ""))
            self.fields[key] = edit
            row = QHBoxLayout()
            row.addWidget(edit)
            if key == "source":
                edit.setPlaceholderText("Folder, ZIP, source file or https://github.com/owner/repo")
                for caption_text,which in (("Folder","folder"),("File / ZIP","file")):
                    b=QPushButton(caption_text)
                    b.clicked.connect(lambda checked=False,k=which: self.browse(k))
                    row.addWidget(b)
            elif key != "name":
                b=QPushButton("Browse")
                b.clicked.connect(lambda checked=False,k=key: self.browse(k))
                row.addWidget(b)
            form.addRow(caption,row)
        self.refresh_source=QCheckBox("Re-import source to create a fresh snapshot")
        if project: form.addRow(self.refresh_source)
        hint=QLabel("Imports do not build or run project code. Review experiment and mutation configurations before optimization.")
        hint.setWordWrap(True)
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def browse(self, key):
        if key=="folder":
            path=QFileDialog.getExistingDirectory(self,"Select Git repository or source folder")
        elif key=="file":
            path=QFileDialog.getOpenFileName(self,"Select ZIP or source file","","ZIP archives (*.zip);;Source files (*.py *.cpp *.c *.h *.hpp *.rs *.cs *.js *.ts *.hlsl *.glsl *.comp);;All files (*)")[0]
        else:
            path=QFileDialog.getOpenFileName(self,"JSON configuration","","JSON (*.json)")[0]
        if path: self.fields["source" if key in ("folder","file") else key].setText(path)
    def data(self):
        return {k:v.text().strip() for k,v in self.fields.items()}

class Studio(QMainWindow):
    def __init__(self, data_dir=None):
        super().__init__()
        self.setWindowTitle("CATALYST STUDIO")
        self.resize(1440, 850)
        self.setMinimumSize(960,600)
        self.store = Path(data_dir or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        self.store.mkdir(parents=True,exist_ok=True)
        self.projects = read_json(self.store/"projects.json",[]) or []
        self.settings = read_json(self.store/"settings.json",{}) or {}
        for key in ("CATALYST_GIT","CATALYST_CMAKE","CATALYST_PYTHON"):
            if self.settings.get(key): os.environ[key]=self.settings[key]
        self.project = None
        self.folder = None
        self.discovery = {}
        self.run_data = {}
        self.result_entries=[]
        self.active_result=None
        self.result_warning=""
        self.queue=load_queue(self.store)
        self.queue_running=False
        self.auto_scan_after_import=False
        self.selected_id = None
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self.log_output)
        self.proc.finished.connect(self.finished)
        self.proc.errorOccurred.connect(self.process_error)
        self.mode = None
        self.pending_launch=False
        self.pending_import=None
        self.started_at=None
        self.last_gpu_sample=time.monotonic()
        self.gpu_process=QProcess(self)
        self.gpu_process.finished.connect(self.gpu_done)
        self.active_plan = None
        self.inventory = QProcess(self)
        self.inventory.finished.connect(self.inventory_done)
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0,0,0,0)
        top = QHBoxLayout()
        emblem=catalyst_icon()
        self.setWindowIcon(QIcon(emblem))
        logo=label()
        logo.setPixmap(emblem.scaled(52,52,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        top.addWidget(logo)
        brandbox=QVBoxLayout()
        brandbox.setSpacing(0)
        brandbox.addWidget(label("CATALYST STUDIO","title"))
        brandbox.addWidget(label("Optimization Engine for High-Performance Computing","muted"))
        top.addLayout(brandbox)
        top.addStretch()
        top.addWidget(label("v0.9.9.2-dev  •  Studio","muted"))
        top.setContentsMargins(12,4,12,4)
        outer.addLayout(top)
        body = QHBoxLayout()
        outer.addLayout(body,1)
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(218)
        sidebar = QVBoxLayout(side)
        sidebar.setContentsMargins(8,8,8,8)
        sidebar.setSpacing(3)
        sidebar.addWidget(label("ACTIVE PROJECT","navgroup"))
        self.combo = QComboBox()
        self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(12)
        self.combo.currentIndexChanged.connect(self.select_project)
        sidebar.addWidget(self.combo)
        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_content = QWidget()
        nav_scroll.setWidget(nav_content)
        nav_layout = QVBoxLayout(nav_content)
        nav_layout.setContentsMargins(0,0,0,0)
        nav_layout.setSpacing(0)
        self.nav = {}
        icons = dict(zip(NAV_ITEMS,NAV_ICONS))
        for group, names in NAV_GROUPS:
            nav_layout.addWidget(label(group,"navgroup"))
            for name in names:
                b = QPushButton(icons[name]+"   "+name)
                b.setObjectName("nav")
                b.setMinimumHeight(27)
                b.setAccessibleName(name)
                b.setToolTip(NAV_HINTS[name])
                b.setCheckable(True)
                b.clicked.connect(lambda checked=False,n=name:self.navigate(n))
                nav_layout.addWidget(b)
                self.nav[name] = b
        self.nav["Dashboard"].setChecked(True)
        nav_layout.addStretch()
        sidebar.addWidget(nav_scroll,1)
        self.nav_scroll = nav_scroll
        sidebar.addWidget(label("GITHUB ACCOUNT","navgroup"))
        self.account_button=QPushButton("Sign in to GitHub")
        self.account_button.clicked.connect(self.browse_github)
        sidebar.addWidget(self.account_button)
        self.update_account()
        self.status = label("● Engine ready")
        self.status.setWordWrap(True)
        sidebar.addWidget(self.status)
        body.addWidget(side)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        scroll.setWidget(content)
        self.stack=QStackedWidget()
        body.addWidget(self.stack,1)
        self.pages={"Dashboard":scroll}
        self.stack.addWidget(scroll)
        main = QVBoxLayout(content)
        main.setContentsMargins(14,10,14,10)
        head = QHBoxLayout()
        h = QVBoxLayout()
        h.addWidget(label("Dashboard","title"))
        subtitle=label("Performance overview · all projects and test types","muted")
        subtitle.setWordWrap(True)
        h.addWidget(subtitle)
        head.addLayout(h)
        head.addStretch()
        self.start = QPushButton("Start project optimization")
        self.start.setObjectName("primary")
        self.start.clicked.connect(lambda:self.optimize())
        head.addWidget(self.start)
        main.addLayout(head)
        quick = QGridLayout()
        self.dashboard_actions = {}
        for i,(caption,name) in enumerate((
                ("Import / manage projects","Projects"),("Configure optimization","Optimizer"),
                ("Application benchmarks","Benchmarks"),("Runtime comparison","Runtime"),
                ("Live progress","Live Monitor"),("Previous project runs","Experiment Log"))):
            button = QPushButton(caption)
            button.setToolTip(NAV_HINTS[name])
            button.clicked.connect(lambda checked=False,n=name:self.navigate(n))
            quick.addWidget(button,i//3,i%3)
            self.dashboard_actions[name] = button
        self.summary_cards={}
        cards=QGridLayout()
        for i,(key,title) in enumerate((("change","Performance change"),("original","Original"),("candidate","Optimized / candidate"),("validation","Validation"))):
            card=QFrame(); card.setObjectName("panel")
            box=QVBoxLayout(card); box.setContentsMargins(12,9,12,9)
            box.addWidget(label(title,"cardcaption"))
            value=label("—","metric"); value.setWordWrap(True)
            box.addWidget(value)
            note=label("No measured result selected","muted"); note.setWordWrap(True); box.addWidget(note)
            self.summary_cards[key]=(value,note)
            cards.addWidget(card,i//2,i%2)
        main.addLayout(cards)
        split=QHBoxLayout(); split.setSpacing(10)
        main.addLayout(split)
        left=QVBoxLayout(); right=QVBoxLayout()
        split.addLayout(left,3); split.addLayout(right,2)
        progression, graph_layout=panel("Performance progression")
        self.graph_hint=label("Selected experiment · measured candidate history","muted")
        self.graph_hint.setWordWrap(True); graph_layout.addWidget(self.graph_hint)
        self.selected_plot=SelectedPlot(); self.selected_plot.setMinimumHeight(180)
        graph_layout.addWidget(self.selected_plot,1)
        left.addWidget(progression)
        results_panel, rl=panel("Experiment history")
        self.results_status=label("All projects and standalone tests · newest first","muted")
        self.results_status.setWordWrap(True)
        rl.addWidget(self.results_status)
        controls=QHBoxLayout()
        self.results_filter=QComboBox()
        self.results_filter.addItems(["All tests",*dashboard_results.MODES])
        self.results_filter.currentIndexChanged.connect(self.filter_results)
        controls.addWidget(self.results_filter,1)
        self.results_search=QLineEdit(); self.results_search.setPlaceholderText("Search tests or projects")
        self.results_search.textChanged.connect(self.filter_results)
        rl.addWidget(self.results_search)
        reload_results=QPushButton("Refresh results")
        reload_results.clicked.connect(lambda:self.reload_results())
        controls.addWidget(reload_results)
        rl.addLayout(controls)
        self.results_table=table(["When","Test","Target","Execution"])
        self.results_table.setMinimumHeight(225)
        self.results_table.setMaximumHeight(370)
        self.results_table.currentCellChanged.connect(lambda *_:self.show_result())
        rl.addWidget(self.results_table,1)
        right.addWidget(results_panel,1)
        selected_panel, sl=panel("Selected experiment")
        self.result_outcome=label("Select a test to inspect its measurements.","metric")
        self.result_outcome.setWordWrap(True)
        sl.addWidget(self.result_outcome)
        self.result_metrics=table(["Metric / candidate","Original","Candidate","Change %","Evidence / decision"])
        self.result_metrics.setMinimumHeight(200)
        sl.addWidget(self.result_metrics)
        actions=QHBoxLayout()
        self.result_report_button=QPushButton("View full report / test evidence")
        self.result_report_button.clicked.connect(self.view_result_report)
        actions.addWidget(self.result_report_button)
        self.result_log_button=QPushButton("View engine output")
        self.result_log_button.clicked.connect(self.view_result_log)
        actions.addWidget(self.result_log_button)
        self.pr_button=QPushButton("PR status"); self.pr_button.clicked.connect(self.check_pr); actions.addWidget(self.pr_button)
        sl.addLayout(actions)
        left.addWidget(selected_panel)
        main.addLayout(quick)
        grid = QGridLayout()
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        performance, pl = panel("Project optimization results")
        self.dashboard_project = label("No project selected","muted")
        self.dashboard_project.setWordWrap(True)
        pl.addWidget(self.dashboard_project)
        metrics = QGridLayout()
        self.metrics = {}
        for i,title in enumerate(("Performance Gain","Best Time","Experiments","Validation","Status")):
            card = QFrame()
            card.setObjectName("panel")
            layout = QVBoxLayout(card)
            layout.setContentsMargins(10,8,10,8)
            layout.addWidget(label(title,"cardcaption"))
            value = label("—","metric")
            value.setWordWrap(True)
            layout.addWidget(value)
            self.metrics[title] = value
            metrics.addWidget(card,i//3,i%3,1,2 if i==4 else 1)
        pl.addLayout(metrics)
        self.plot = Plot()
        self.plot.setMinimumHeight(140)
        pl.addWidget(self.plot,1)
        self.details_toggle = QPushButton("Show detailed diagnostics")
        self.details_toggle.setCheckable(True)
        main.addWidget(self.details_toggle)
        self.dashboard_details = QWidget()
        details_layout = QVBoxLayout(self.dashboard_details)
        details_layout.setContentsMargins(0,0,0,0)
        details_layout.addWidget(performance)
        details_layout.addLayout(grid)
        main.addWidget(self.dashboard_details)
        self.dashboard_details.hide()
        self.details_toggle.toggled.connect(self.dashboard_details.setVisible)
        self.details_toggle.toggled.connect(lambda shown:self.details_toggle.setText(
            "Hide detailed diagnostics" if shown else "Show detailed diagnostics"))
        self.hardware, hl = panel("▣  System Status")
        self.hw = {}
        for name in ("GPU","CPU","RAM","VRAM"):
            row = QHBoxLayout()
            row.addWidget(label(name))
            value = label("Unavailable","muted")
            value.setWordWrap(True)
            row.addWidget(value,1)
            bar = QProgressBar()
            bar.setRange(0,100)
            bar.setFixedWidth(100)
            bar.setFixedHeight(12)
            bar.hide()
            row.addWidget(bar)
            hl.addLayout(row)
            self.hw[name]=(value,bar)
        grid.addWidget(self.hardware,0,1)
        self.discovery_panel, dl = panel("⌕  Discovery")
        self.opportunities = table(["Language / rule","Opportunity","Evidence"])
        self.opportunities.setMinimumHeight(80)
        dl.addWidget(self.opportunities)
        discover_button = QPushButton("Scan committed project")
        discover_button.clicked.connect(self.discover)
        dl.addWidget(discover_button)
        grid.addWidget(self.discovery_panel,0,0)
        lower = QHBoxLayout()
        self.tree_panel, tl = panel("⑂  Optimization Tree")
        self.tree = Tree()
        self.tree.setMinimumHeight(105)
        tl.addWidget(self.tree)
        self.tree_status=label("Improved 0  •  Rejected 0  •  Deferred 0","muted")
        tl.addWidget(self.tree_status)
        lower.addWidget(self.tree_panel,2)
        self.patch_panel, ptl = panel("〈/〉  Patch Review")
        self.patch = QPlainTextEdit()
        self.patch.setReadOnly(True)
        self.patch.setPlaceholderText("Select a reviewable candidate")
        self.patch.setMinimumHeight(95)
        ptl.addWidget(self.patch)
        lower.addWidget(self.patch_panel,3)
        self.intel_panel, il = panel("✦  Intelligence")
        self.intel = label("No measured optimization evidence yet.","muted")
        self.intel.setWordWrap(True)
        self.intel.setAlignment(Qt.AlignmentFlag.AlignTop)
        il.addWidget(self.intel,1)
        lower.addWidget(self.intel_panel,2)
        details_layout.addLayout(lower)
        self.history_panel, hsl = panel("♧  Experiment History")
        self.history = table(["#","Configuration","Change","Result (ms)","Δ vs. baseline","Validation","Status"])
        self.history.setMinimumHeight(85)
        self.history.cellClicked.connect(self.choose_candidate)
        hsl.addWidget(self.history)
        details_layout.addWidget(self.history_panel)
        main.addStretch()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(3000)
        self.build_pages()
        self.refresh_projects()
        self.reload_results()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1500)
        self.watch_timer=QTimer(self); self.watch_timer.timeout.connect(self.poll_remote); self.watch_timer.start(300000)
        self.refresh()
        configure_engine(self.inventory, ["--inventory"])
        self.inventory.start()
        self.sample_gpu()

    def sample_gpu(self):
        if self.mode or self.gpu_process.state()!=QProcess.ProcessState.NotRunning: return
        self.last_gpu_sample=time.monotonic()
        configure_engine(self.gpu_process,["--telemetry"])
        self.gpu_process.start()

    def gpu_done(self,*args):
        try:
            data=json.loads(bytes(self.gpu_process.readAllStandardOutput()).decode())
            if self.mode: return
            usage=data.get("busy_percent")
            dedicated=data.get("dedicated_bytes")
            shared=data.get("shared_bytes")
            self.hw["VRAM"][0].setText(f"Dedicated {dedicated/2**30:.2f} GiB · Shared {shared/2**30:.2f} GiB" if dedicated is not None and shared is not None else "Unavailable")
            self.hw["GPU"][1].setVisible(usage is not None)
            if usage is not None: self.hw["GPU"][1].setValue(round(usage))
        except (ValueError,TypeError,UnicodeError):
            if self.mode: return
            self.hw["GPU"][1].hide()
            self.hw["VRAM"][0].setText("Unavailable")

    def inventory_done(self,*args):
        try:
            obj=json.loads(bytes(self.inventory.readAllStandardOutput()).decode())
            devices=obj.get("devices",[])
            names=[d.get("Name") or d.get("adapter") or "Unknown adapter" for d in devices]
            self.hw["GPU"][0].setText(", ".join(names) or "Unavailable")
        except (ValueError,UnicodeError):
            self.hw["GPU"][0].setText("Unavailable")

    def refresh_projects(self, selected=None):
        self.combo.blockSignals(True)
        self.combo.clear()
        for p in self.projects: self.combo.addItem(p["name"])
        self.combo.blockSignals(False)
        self.select_project(selected if selected is not None else self.combo.currentIndex())

    def select_project(self,index):
        if self.mode or self.proc.state()!=QProcess.ProcessState.NotRunning:
            self.combo.blockSignals(True)
            self.combo.setCurrentIndex(self.projects.index(self.project) if self.project in self.projects else -1)
            self.combo.blockSignals(False)
            return
        self.project=self.projects[index] if 0<=index<len(self.projects) else None
        self.use_profile.setChecked(False)
        self.remote_watch.setChecked(False)
        self.remote_status.setText((self.project or {}).get("remote_status","Remote status not checked"))
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(index)
        self.combo.blockSignals(False)
        self.selected_id=None
        self.discovery={}
        self.active_plan=None
        self.folder=None
        if self.project:
            root=self.store/"runs"/self.project["id"]
            runs=sorted(root.glob("*")) if root.exists() else []
            self.folder=runs[-1] if runs else None
            discovery_root=self.store/"discovery"/self.project["id"]
            self.discovery=read_json(discovery_root/"latest.json",{}) or {}
            plans=sorted(discovery_root.glob("*/discovery.json"), key=lambda p:p.stat().st_mtime)
            self.active_plan=plans[-1].parent if plans else None
        self.baseline_input.setText((self.project or {}).get("auto_configuration",{}).get("baseline") or (self.project or {}).get("import_baseline") or self.discovery.get("baseline","HEAD"))
        self.render_discovery()
        self.refresh()
        self.refresh_page_context()

    def save_projects(self):
        temp=self.store/"projects.tmp"
        temp.write_text(json.dumps(self.projects,indent=2),encoding="utf-8")
        temp.replace(self.store/"projects.json")

    def add_project(self,edit=False):
        if self.mode or self.queue_running or self.proc.state()!=QProcess.ProcessState.NotRunning:
            return
        previous=self.project if edit else None
        dialog=ProjectDialog(self,previous)
        if dialog.exec()!=QDialog.DialogCode.Accepted: return
        p=dialog.data()
        if not p["name"] or not p["source"]:
            QMessageBox.warning(self,"Project","Provide a name and a source folder, ZIP, file or GitHub HTTPS URL.")
            return
        for key in ("config","mutations"):
            if p[key]:
                path=Path(p[key]).expanduser().resolve()
                if not path.is_file():
                    QMessageBox.warning(self,"Project","Configuration file does not exist: "+str(path))
                    return
                p[key]=str(path)
        if previous and previous.get("source")==p["source"] and not dialog.refresh_source.isChecked() and Path(previous["repo"]).is_dir():
            previous.update(p)
            self.save_projects()
            self.refresh_projects(self.projects.index(previous))
            return
        if QMessageBox.question(self,"Import trusted project",
                "Catalyst will prepare the selected source. GitHub URLs require network access. Folder, ZIP and file imports create independent snapshots; your original source is not edited. No build or test command is run during import. Continue?")!=QMessageBox.StandardButton.Yes:
            return
        self.begin_project_import(p,previous)

    def source_workbench(self):
        if not self.project or self.mode or self.queue_running: return
        from .source_workbench import files_at,source_at,draft_patch
        repo=self.project["repo"]
        try: sha,entries=files_at(repo,self.baseline_input.text().strip() or "HEAD")
        except (OSError,ValueError,RuntimeError) as exc:
            QMessageBox.warning(self,"Source unavailable",str(exc)); return
        dialog=QDialog(self); dialog.setWindowTitle("Source Workbench · "+sha[:12]); dialog.resize(1100,760)
        layout=QVBoxLayout(dialog)
        hint=label("Committed source is read-only. Edits are drafts; exporting a patch never modifies the repository and does not imply validation.","muted")
        hint.setWordWrap(True); layout.addWidget(hint)
        picker=QComboBox(); picker.addItems(sorted(entries)); layout.addWidget(picker)
        split=QHBoxLayout(); original=QPlainTextEdit(); original.setReadOnly(True)
        draft=QPlainTextEdit(); draft.setPlaceholderText("Select a source file")
        for title,editor in (("Original committed source",original),("Draft changes",draft)):
            col=QVBoxLayout(); col.addWidget(label(title,"section")); col.addWidget(editor,1); split.addLayout(col,1)
        layout.addLayout(split,1)
        current={"path":"","text":""}
        def open_file(*_):
            name=picker.currentText()
            current.update(path="",text="")
            original.clear(); draft.clear()
            if not name: return
            try:
                value=source_at(repo,entries[name][0])
                current.update(path=name,text=value); original.setPlainText(value); draft.setPlainText(value)
            except (OSError,ValueError,RuntimeError) as exc: original.setPlainText(str(exc))
        def export():
            try:
                if not current["path"]: return
                patch=draft_patch(current["path"],current["text"],draft.toPlainText())
                if not patch: raise ValueError("No draft changes.")
                dest=QFileDialog.getSaveFileName(dialog,"Export unverified draft","draft.patch","Patch (*.patch)")[0]
                if dest: Path(dest).write_text(patch,encoding="utf-8")
            except (OSError,ValueError) as exc: QMessageBox.warning(dialog,"Draft patch",str(exc))
        picker.currentIndexChanged.connect(open_file); open_file()
        row=QHBoxLayout(); row.addStretch()
        button=QPushButton("Export unverified draft patch"); button.clicked.connect(export); row.addWidget(button)
        close=QPushButton("Close"); close.clicked.connect(dialog.reject); row.addWidget(close); layout.addLayout(row)
        dialog.exec()

    def browse_github(self):
        if self.mode or self.queue_running: return
        dialog=GitHubDialog(self, self.store)
        accepted=dialog.exec()==QDialog.DialogCode.Accepted
        self.update_account()
        if not accepted: return
        repo,branch=dialog.selection()
        if not repo: return
        self.auto_scan_after_import=True
        self.begin_project_import({"name":repo,"source":"https://github.com/"+repo,
            "github_auth":True,"github_branch":branch,"config":"","mutations":""})

    def sync_github(self):
        if self.mode or self.queue_running or not self.project: return
        p=self.project
        if p.get("source_kind")!="github": return
        if QMessageBox.question(self,"Refresh repository",
            "Create a fresh clone of the selected remote branch? Existing results remain. Review a new plan for the new commit.")!=QMessageBox.StandardButton.Yes: return
        fresh=dict(p,config="",mutations="",profile_report="")
        self.auto_scan_after_import=True
        self.begin_project_import(fresh,p)

    def begin_project_import(self,p,previous=None):
        if self.mode or self.proc.state()!=QProcess.ProcessState.NotRunning: return
        destination=self.store/"imports"/uuid.uuid4().hex
        self.pending_import=(dict(p),previous,destination)
        self.auto_scan_after_import=not (p.get("config") and p.get("mutations"))
        self.navigate("Live Monitor")
        args=["--import-source",p["source"],"--import-dir",str(destination)]
        if p.get("github_auth"): args+=["--import-github-auth"]
        if p.get("github_branch"): args+=["--import-branch",p["github_branch"]]
        self.launch("Import",args)

    def complete_project_import(self,code):
        pending=self.pending_import
        self.pending_import=None
        if not pending or code!=0:
            self.status.setText("● Import failed — see log")
            return None
        p,previous,destination=pending
        receipt=read_json(destination/"import.json",{}) or {}
        if not receipt.get("repo") or not Path(receipt["repo"]).is_dir() or not receipt.get("baseline"):
            self.status.setText("● Import receipt invalid — project not saved")
            return None
        p.update(source=receipt["source"],repo=receipt["repo"],source_kind=receipt["kind"],
                 import_baseline=receipt["baseline"],import_receipt=str(destination/"import.json"))
        if receipt.get("kind")=="github" and receipt.get("branch"):
            p["github_branch"]=receipt["branch"]
        p.pop("auto_configuration",None)
        if previous is not None:
            previous.pop("auto_configuration",None)
            previous.update(p)
            i=self.projects.index(previous)
        else:
            p["id"]=uuid.uuid4().hex
            self.projects.append(p)
            i=len(self.projects)-1
        self.save_projects()
        self.baseline_input.setText(receipt["baseline"])
        self.log.appendPlainText("\nImported "+receipt["kind"]+" source. Review configurations before running.")
        for warning in receipt.get("warnings",[]): self.log.appendPlainText(warning)
        for kind,paths in receipt.get("suggestions",{}).items():
            for path in paths: self.log.appendPlainText("Suggested "+kind+" (review before selecting): "+path)
        self.status.setText("● Project imported — review configuration")
        return i

    def build_pages(self):
        self.context_labels={}
        def page(name, description):
            widget=QWidget()
            layout=QVBoxLayout(widget)
            layout.setContentsMargins(18,14,18,14)
            layout.setSpacing(8)
            layout.addWidget(label(name,"title"))
            description_label=label(description,"muted")
            description_label.setWordWrap(True)
            layout.addWidget(description_label)
            if name in ("Projects","Discovery","Optimizer","Validation","Patch Review","Experiment Log"):
                context=label("No project selected","muted")
                context.setWordWrap(True)
                self.context_labels[name]=context
                layout.addWidget(context)
            scroll=QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(widget)
            self.pages[name]=scroll
            self.stack.addWidget(scroll)
            return layout
        def action(layout,title,handler):
            b=QPushButton(title)
            b.clicked.connect(handler)
            layout.addWidget(b)
            return b
        def columns(parent,left_title,right_title):
            row=QHBoxLayout(); row.setSpacing(10)
            a,al=panel(left_title); b,bl=panel(right_title)
            row.addWidget(a,3); row.addWidget(b,2); parent.addLayout(row,1)
            return al,bl
        projects=page("Projects","Import local repositories and manage reviewed experiment settings.")
        self.project_table=table(["Project","Source / type","Experiment configuration","Mutation configuration"])
        self.project_table.cellClicked.connect(lambda row,col:self.combo.setCurrentIndex(row))
        projects.addWidget(self.project_table,1)
        actions=QHBoxLayout()
        action(actions,"+ Import repository",lambda:self.add_project(False))
        self.edit_button=action(actions,"Edit selected project",lambda:self.add_project(True))
        self.open_button=action(actions,"Open previous run",self.open_run)
        projects.addLayout(actions)
        github_row=QHBoxLayout()
        self.github_button=action(github_row,"Connect / browse GitHub",self.browse_github)
        self.github_sync=action(github_row,"Refresh selected GitHub snapshot",self.sync_github)
        projects.addLayout(github_row)
        self.source_button=action(projects,"Open source workbench",self.source_workbench)
        self.project_overview=label("Select a project to inspect readiness.","muted"); self.project_overview.setWordWrap(True)
        projects.addWidget(self.project_overview)
        self.remote_button=action(projects,"Check remote revision",self.check_remote)
        self.remote_watch=QCheckBox("Watch selected GitHub branch while Studio is open (read-only)")
        projects.addWidget(self.remote_watch)
        self.remote_status=label("Remote status not checked","muted"); self.remote_status.setWordWrap(True); projects.addWidget(self.remote_status)
        bench_page=page("Benchmarks","Benchmark trusted finite application workloads without source code.")
        benches,bench_results=columns(bench_page,"Workload configuration","Measured evidence")
        self.app_baseline=QLineEdit(); self.app_candidate=QLineEdit()
        self.app_baseline.setPlaceholderText("Absolute executable path")
        self.app_candidate.setPlaceholderText("Optional second version")
        for field,title in ((self.app_baseline,"Baseline executable"),(self.app_candidate,"Candidate executable")):
            benches.addWidget(label(title))
            row=QHBoxLayout(); row.addWidget(field,1)
            action(row,"Browse",lambda checked=False,f=field:f.setText(QFileDialog.getOpenFileName(self,"Select executable")[0] or f.text()))
            benches.addLayout(row)
        self.app_args=QLineEdit("[]"); self.app_candidate_args=QLineEdit("[]")
        for field,title in ((self.app_args,"Baseline argv (JSON array)"),(self.app_candidate_args,"Candidate argv (JSON array)")):
            benches.addWidget(label(title)); benches.addWidget(field)
        self.app_samples=QSpinBox(); self.app_samples.setRange(3,31); self.app_samples.setValue(9); self.app_samples.setPrefix("Samples: ")
        benches.addWidget(self.app_samples)
        self.app_warmups=QSpinBox(); self.app_warmups.setRange(0,8); self.app_warmups.setValue(2); self.app_warmups.setPrefix("Warmups: ")
        self.app_timeout=QSpinBox(); self.app_timeout.setRange(1,3600); self.app_timeout.setValue(120); self.app_timeout.setPrefix("Timeout per run (s): ")
        timing_row=QHBoxLayout(); timing_row.addWidget(self.app_warmups); timing_row.addWidget(self.app_timeout); benches.addLayout(timing_row)
        self.app_telemetry=QCheckBox("Collect process CPU/RAM telemetry in separate runs")
        benches.addWidget(self.app_telemetry)
        self.app_hardware=QCheckBox("Collect host per-core CPU, clocks and available temperature sensors")
        benches.addWidget(self.app_hardware)
        self.app_gpu=QComboBox(); self.app_gpu.addItems(["Disabled","windows_cim","nvidia_smi","linux_amdgpu"])
        self.app_gpu_adapter=QLineEdit(); self.app_gpu_adapter.setPlaceholderText("Explicit adapter ID (LUID, GPU UUID or cardN)")
        gpu_row=QHBoxLayout(); gpu_row.addWidget(self.app_gpu); gpu_row.addWidget(self.app_gpu_adapter,1); benches.addLayout(gpu_row)
        self.app_metric=QLineEdit(); self.app_metric.setPlaceholderText('Optional metric JSON: {"name":"fps","unit":"fps","direction":"higher","work_key":"frames"}')
        benches.addWidget(self.app_metric)
        self.app_reproduce=QCheckBox("Independently repeat benchmark")
        benches.addWidget(self.app_reproduce)
        self.app_start=action(benches,"Run application benchmark",self.benchmark_application)
        self.app_start.setObjectName("primary")
        bench_results.addWidget(label("Output and previous runs","section"))
        self.app_result=QPlainTextEdit(); self.app_result.setReadOnly(True)
        bench_results.addWidget(self.app_result,1)
        self.app_history=table(["Baseline","Candidate","Baseline ms","Candidate ms","Speedup","Reproduced"])
        self.app_history.cellClicked.connect(self.open_benchmark_history)
        bench_results.addWidget(self.app_history,1)
        h=QHBoxLayout(); action(h,"Refresh history",self.refresh_benchmark_history); action(h,"Export CSV",self.export_benchmark_history); bench_results.addLayout(h)
        self.refresh_benchmark_history()
        runtime_page=page("Runtime","Record a finite foreground Windows game workload, then replay and compare builds.")
        runtime,runtime_results=columns(runtime_page,"Replay configuration","Runtime evidence")
        self.car_base=QLineEdit(); self.car_candidate=QLineEdit(); self.car_pm=QLineEdit(); self.car_plan=QLineEdit()
        if (ROOT/"PresentMon.exe").is_file(): self.car_pm.setText(str(ROOT/"PresentMon.exe"))
        for field,title in ((self.car_base,"Original game EXE"),(self.car_candidate,"Optional modified game EXE"),(self.car_pm,"PresentMon EXE"),(self.car_plan,"Replay JSON (existing for comparison)")):
            runtime.addWidget(label(title))
            row=QHBoxLayout(); row.addWidget(field,1)
            action(row,"Browse",lambda checked=False,f=field:f.setText(QFileDialog.getOpenFileName(self,"Select file")[0] or f.text()))
            runtime.addLayout(row)
        self.car_args=QLineEdit("[]"); runtime.addWidget(label("Game arguments (JSON array)")); runtime.addWidget(self.car_args)
        self.car_seconds=QSpinBox(); self.car_seconds.setRange(5,180); self.car_seconds.setValue(30)
        self.car_warmup=QSpinBox(); self.car_warmup.setRange(0,177); self.car_warmup.setValue(10)
        self.car_startup=QSpinBox(); self.car_startup.setRange(1,60); self.car_startup.setValue(5)
        self.car_captures=QSpinBox(); self.car_captures.setRange(3,9); self.car_captures.setValue(5)
        form=QFormLayout()
        for field,title in ((self.car_seconds,"Total replay seconds"),(self.car_warmup,"Navigation / warmup seconds"),(self.car_startup,"Startup delay seconds"),(self.car_captures,"Timing captures per version")): form.addRow(title,field)
        self.car_pixel=QSpinBox(); self.car_pixel.setRange(0,255); self.car_pixel.setValue(0)
        self.car_changed=QSpinBox(); self.car_changed.setRange(0,10000); self.car_changed.setValue(0)
        form.addRow("Pixel channel tolerance (0–255)",self.car_pixel)
        form.addRow("Allowed changed pixels (basis points; 100 = 1%)",self.car_changed)
        runtime.addLayout(form)
        runtime_hint=label("Windowed mode, same initial state and resolution. F12 aborts. Do not switch windows during replay.","muted")
        runtime_hint.setWordWrap(True)
        runtime.addWidget(runtime_hint)
        row=QHBoxLayout()
        self.car_record=action(row,"Record new replay",self.record_runtime)
        self.car_compare=action(row,"Run baseline / comparison",self.compare_runtime)
        runtime.addLayout(row)
        runtime.addWidget(label("Physical revision qualification · development","section"))
        self.physical_config=QLineEdit()
        self.physical_config.setPlaceholderText("Reviewed physical build-comparison JSON")
        row=QHBoxLayout(); row.addWidget(self.physical_config,1)
        action(row,"Browse",lambda checked=False:self.physical_config.setText(QFileDialog.getOpenFileName(self,"Select reviewed build-comparison JSON",filter="JSON (*.json)")[0] or self.physical_config.text()))
        runtime.addLayout(row)
        self.physical_start=action(runtime,"Review and run physical comparison",self.run_physical)
        self.car_result=QPlainTextEdit(); self.car_result.setReadOnly(True); runtime_results.addWidget(self.car_result,1)
        discovery_page=page("Discovery","Inspect committed source and review proposed optimization opportunities.")
        findings,discovery=columns(discovery_page,"Discovered opportunities","Reviewed workload")
        self.discovery_detail=table(["Rule / type","Source / blocker","Evidence"])
        findings.addWidget(self.discovery_detail,1)
        self.build_choice=QComboBox()
        self.build_choice.addItems(["Auto-detect","cmake","python","cargo","msbuild","make"])
        discovery.addWidget(self.build_choice)
        self.benchmark_input=QLineEdit()
        self.benchmark_input.setPlaceholderText('Optional benchmark argument array: ["./benchmark","--iterations","100"]')
        discovery.addWidget(self.benchmark_input)
        self.compiler_cache=QCheckBox("Use verified ccache for initial CMake builds (confirmation bypasses cache)")
        discovery.addWidget(self.compiler_cache)
        findings.addWidget(label("Dependencies and toolchain","section"))
        self.dependencies_view=QPlainTextEdit(); self.dependencies_view.setReadOnly(True)
        self.dependencies_view.setPlaceholderText("Dependency and toolchain readiness appears after discovery.")
        self.dependencies_view.setMaximumHeight(145)
        findings.addWidget(self.dependencies_view)
        self.use_saved_config=QCheckBox("Use existing reviewed experiment instead of automatic plan")
        discovery.addWidget(self.use_saved_config)
        self.discovery_button=action(discovery,"Auto-configure / rescan project",self.discover)
        self.atlas_button=action(discovery,"Index committed source (Atlas preview)",self.run_atlas)
        self.cortex_button=action(discovery,"Review and run Cortex session",self.run_cortex)
        self.forge_button=action(discovery,"Review and run Forge transformations",self.run_forge)
        self.review_button=action(discovery,"Review and save proposed configuration",self.review_configuration)
        self.workload_button=action(discovery,"Edit workload commands (no JSON required)",self.edit_workload)
        self.profile_button=action(discovery,"Measure and profile reviewed baseline",self.profile_baseline)
        self.use_profile=QCheckBox("Use last measured profile to prioritize eligible sites")
        discovery.addWidget(self.use_profile)
        self.discovery_path=label("No discovery report yet.","muted")
        self.discovery_path.setWordWrap(True)
        discovery.addWidget(self.discovery_path)
        optimizer_page=page("Optimizer","Run the real Catalyst search using reviewed configurations.")
        optimizer,optimizer_results=columns(optimizer_page,"AutoPilot configuration","Queue and progression")
        self.optimizer_info=label("")
        self.optimizer_info.setWordWrap(True)
        optimizer.addWidget(self.optimizer_info)
        opts=QFormLayout()
        self.autopilot_mode=QComboBox(); self.autopilot_mode.addItems(list(PRESETS)); self.autopilot_mode.setCurrentText("Balanced")
        opts.addRow("AutoPilot profile",self.autopilot_mode)
        self.memory_key=QLineEdit(); self.memory_key.setPlaceholderText("Optional toolchain / driver / workload identity")
        opts.addRow("Optimization memory key",self.memory_key)
        self.strategy=QComboBox(); self.strategy.addItems(["Manifest default","adaptive","random","exhaustive"])
        opts.addRow("Search strategy",self.strategy)
        self.candidate_limit=QSpinBox(); self.candidate_limit.setRange(0,100); self.candidate_limit.setSpecialValueText("Manifest default")
        opts.addRow("Candidate budget",self.candidate_limit)
        self.time_limit=QSpinBox(); self.time_limit.setRange(0,86400); self.time_limit.setSpecialValueText("Manifest default")
        opts.addRow("Wall budget (seconds)",self.time_limit)
        self.baseline_input=QLineEdit("HEAD"); opts.addRow("Baseline revision",self.baseline_input)
        optimizer.addLayout(opts)
        action(optimizer,"Review / edit experiment and mutation configuration",self.review_configuration)
        self.resume_button=action(optimizer,"Resume selected run",lambda:self.optimize(resume=True))
        self.optimizer_button=action(optimizer,"Optimize",lambda:self.optimize())
        self.optimizer_button.setObjectName("primary")
        self.autonomous_button=action(optimizer,"Run fully autonomously",self.run_autonomous)
        self.autonomous_button.setToolTip("Catalyst configures, optimizes, verifies and repeats without further approvals")
        optimizer_results.addWidget(label("Experiment queue","section"))
        queue_row=QHBoxLayout()
        self.enqueue_button=action(queue_row,"Queue reviewed project",self.enqueue_project)
        self.queue_start=action(queue_row,"Run queue",self.run_queue)
        self.queue_clear=action(queue_row,"Clear queue",self.clear_queue)
        optimizer_results.addLayout(queue_row)
        self.queue_info=label("Queue empty","muted"); self.queue_info.setWordWrap(True)
        optimizer_results.addWidget(self.queue_info)
        self.optimizer_plot=Plot()
        optimizer_results.addWidget(self.optimizer_plot,1)
        live=page("Live Monitor","Engine output and completed candidate progress.")
        self.live_status=label("Engine ready")
        live.addWidget(self.live_status)
        self.progress_info=label("No active run","muted")
        live.addWidget(self.progress_info)
        self.stop_button=action(live,"Stop after current candidate",self.request_stop)
        live.addWidget(self.log,1)
        validation=page("Validation","Inspect actual candidate decisions and test evidence.")
        validation.addWidget(label("Independent validation and confirmation","section"))
        self.validation_table=table(["Candidate","Configured tests","Initial","Confirmation","Finalist","Visual parity","Decision"])
        validation.addWidget(self.validation_table,1)
        patch=page("Patch Review","Inspect exported reviewable changes; nothing is applied automatically.")
        self.patch_picker=QComboBox()
        self.patch_picker.currentIndexChanged.connect(self.pick_patch)
        patch.addWidget(self.patch_picker)
        self.patch_detail=QPlainTextEdit()
        self.patch_detail.setReadOnly(True)
        self.patch_detail.setPlaceholderText("No reviewable candidate selected")
        patch.addWidget(self.patch_detail,1)
        self.export_patch_button=action(patch,"Export selected verified patch",self.export_patch)
        self.publish_button=action(patch,"Publish candidate to new GitHub branch / PR",self.publish_candidate)
        self.artifact_button=action(patch,"Rebuild, revalidate and export artifact",self.export_artifact)
        history=page("Experiment Log","Browse measured candidate results and earlier runs.")
        history.addWidget(label("Candidate history for selected run","section"))
        self.history_detail=table(["#","Configuration","Change","Result (ms)","Δ vs. baseline","Validation","Status"])
        self.history_detail.cellClicked.connect(self.choose_candidate)
        history.addWidget(self.history_detail,1)
        action(history,"Open previous run",self.open_run)
        action(history,"Export completed JSON report",self.export_report)
        self.compare_reports_button=action(history,"Compare two saved baseline reports",self.compare_saved_reports)
        self.portability_button=action(history,"Compare matching verified candidates",lambda:self.compare_saved_reports(portability=True))
        action(history,"Open run folder",self.open_folder)
        hardware=page("Hardware","Live CPU and RAM readings; adapter inventory where available.")
        hardware.addWidget(label("Measured utilization and adapter inventory","section"))
        self.hardware_detail=table(["Component","Reading","Utilization"])
        hardware.addWidget(self.hardware_detail,1)
        action(hardware,"Refresh adapter inventory",self.refresh_inventory)
        settings=page("Settings","Configure local toolchain executable paths.")
        settings.addWidget(label("Toolchain overrides · optional","section"))
        form=QFormLayout()
        self.setting_fields={}
        for key,title in (("CATALYST_GIT","Git executable"),("CATALYST_CMAKE","CMake executable"),("CATALYST_PYTHON","Target Python executable")):
            field=QLineEdit(self.settings.get(key,os.environ.get(key,"")))
            field.setPlaceholderText("Automatic detection")
            form.addRow(title,field)
            self.setting_fields[key]=field
        settings.addLayout(form)
        action(settings,"Save settings",self.save_settings)
        self.release_button=action(settings,"Check official release",self.check_release)
        self.settings_status=label("Storage: "+str(self.store),"muted")
        self.settings_status.setWordWrap(True)
        settings.addWidget(self.settings_status)
        settings.addStretch()
        self.build_tutorial(page,action)

    def build_tutorial(self,page,action):
        tutorial=page("Tutorial","Set up Catalyst and complete your first verified optimization.")
        self.tutorial_checks=[]
        stages=(
            ("Connect GitHub or import a local project","Sign in using the GitHub account button, or import a trusted source folder, ZIP or repository.","Projects"),
            ("Check your tools","Review detected Git, Python, compilers and SDKs. Only install trusted project dependencies.","Settings"),
            ("Automatic configuration","After cloning, Catalyst selects a pinned local plan when supported. Resolve any clearly listed blockers in Discovery.","Discovery"),
            ("Optimize","Click Optimize and approve the displayed build, test and benchmark commands. No JSON editing is needed for supported projects.","Optimizer"),
            ("Monitor the experiment","Watch candidate build, validation and benchmark evidence. Stop at a safe boundary if necessary.","Live Monitor"),
            ("Review and publish","Compare original and candidate results on Dashboard. Export a verified patch or explicitly publish a new branch and pull request.","Patch Review"))
        saved=read_json(self.store/"tutorial.json",[]) or []
        self.tutorial_progress=label("","metric"); tutorial.addWidget(self.tutorial_progress)
        for i,(title,description,dest) in enumerate(stages):
            card,layout=panel(str(i+1)+" · "+title)
            detail=label(description,"muted"); detail.setWordWrap(True); layout.addWidget(detail)
            row=QHBoxLayout()
            check=QCheckBox("Completed"); check.setChecked(i in saved)
            self.tutorial_checks.append(check)
            check.toggled.connect(self.save_tutorial)
            row.addWidget(check); row.addStretch()
            action(row,"Open "+dest,lambda checked=False,n=dest:self.navigate(n))
            layout.addLayout(row); tutorial.addWidget(card)
        tutorial.addStretch()
        self.save_tutorial()

    def save_tutorial(self,*_):
        done=[i for i,c in enumerate(self.tutorial_checks) if c.isChecked()]
        self.tutorial_progress.setText(f"{len(done)} of 6 setup steps complete")
        try: (self.store/"tutorial.json").write_text(json.dumps(done),encoding="utf-8")
        except OSError: self.tutorial_progress.setText("Setup progress could not be saved")

    def update_account(self):
        name=account_name()
        self.account_button.setText("GitHub · "+name if name else "Sign in to GitHub")
        self.account_button.setToolTip("Signed in as "+name if name else "Connect your GitHub account")

    def save_settings(self):
        if self.mode or self.proc.state()!=QProcess.ProcessState.NotRunning:
            self.settings_status.setText("Wait for the active experiment to finish.")
            return
        values={k:v.text().strip() for k,v in self.setting_fields.items()}
        for key,value in values.items():
            if value and (not Path(value).is_absolute() or not Path(value).is_file()):
                self.settings_status.setText(key+" must be an existing absolute executable path.")
                return
        self.settings=values
        (self.store/"settings.json").write_text(json.dumps(values,indent=2),encoding="utf-8")
        for key,value in values.items():
            if value: os.environ[key]=value
            else: os.environ.pop(key,None)
        self.settings_status.setText("Settings saved. Storage: "+str(self.store))

    def refresh_inventory(self):
        if not self.mode and self.inventory.state()==QProcess.ProcessState.NotRunning:
            configure_engine(self.inventory,["--inventory"])
            self.inventory.start()

    def refresh_page_context(self):
        p=self.project or {}
        self.dashboard_project.setText("Project: "+p.get("name","No project selected"))
        auto=p.get("auto_configuration",{})
        readiness=("Ready to optimize" if auto.get("ready") else "Blocked: "+"; ".join(auto.get("blockers",[]))) if auto else "Configure selected project"
        if not auto and p.get("config") and p.get("mutations"): readiness="Manual configuration · preflight required"
        self.project_overview.setText("Revision: "+str(p.get("import_baseline","Not pinned"))+" · Branch: "+str(p.get("github_branch","Local"))+" · "+readiness)
        for context in self.context_labels.values():
            context.setText("Workspace: "+p.get("name","No project selected"))
        fill(self.project_table,[(x["name"],(x.get("source_kind","git")+": "+x.get("source",x["repo"])),x.get("config",""),x.get("mutations","")) for x in self.projects])
        if self.project: self.project_table.selectRow(self.projects.index(self.project))
        self.optimizer_info.setText("Source: "+p.get("source",p.get("repo","Import a project first"))+"\nRepository: "+p.get("repo","Import a project first")+"\nExperiment: "+p.get("config","Not configured")+"\nMutations: "+p.get("mutations","Not configured"))
        self.discovery_path.setText("Discovery plan: "+str(self.active_plan) if self.active_plan else "Scan the selected project to generate a plan.")
        deps=self.discovery.get("dependencies",[])
        tools=self.discovery.get("toolchain_readiness",[])
        self.dependencies_view.setPlainText("\n".join([f"{t['tool']}: {t['status']} {t.get('path','')}" for t in tools]+[f"{d['name']} ({d['kind']}) · {d['evidence']} · review/install if required" for d in deps]))
        self.refresh_page_state()

    def refresh_page_state(self):
        busy=bool(self.mode) or self.proc.state()!=QProcess.ProcessState.NotRunning
        ready=bool(self.project and all(self.project.get(k) and Path(self.project[k]).is_file() for k in ("config","mutations")))
        self.start.setEnabled(ready and not busy and not self.queue_running)
        self.github_button.setEnabled(not busy and not self.queue_running)
        self.account_button.setEnabled(not busy and not self.queue_running)
        self.github_sync.setEnabled(not busy and not self.queue_running and bool(self.project and self.project.get("source_kind")=="github"))
        self.enqueue_button.setEnabled(not busy and not self.queue_running and ready)
        self.queue_start.setEnabled(not busy and not self.queue_running and bool(self.queue))
        self.queue_clear.setEnabled(not self.queue_running and bool(self.queue))
        self.queue_info.setText(("Queue running · " if self.queue_running else "Queue · ")+str(len(self.queue))+" waiting: "+", ".join(j["name"] for j in self.queue) if self.queue or self.queue_running else "Queue empty")
        self.app_start.setEnabled(not busy and not self.queue_running)
        self.car_record.setEnabled(not busy and not self.queue_running and os.name=="nt")
        self.car_compare.setEnabled(not busy and not self.queue_running and os.name=="nt")
        self.physical_start.setEnabled(not busy and not self.queue_running and os.name=="nt")
        self.atlas_button.setEnabled(bool(self.project) and not busy and not self.queue_running)
        self.cortex_button.setEnabled(bool(self.project) and not busy and not self.queue_running)
        self.forge_button.setEnabled(bool(self.project) and not busy and not self.queue_running)
        self.autonomous_button.setEnabled(bool(self.project) and not busy and not self.queue_running)
        self.edit_button.setEnabled(bool(self.project) and not busy and not self.queue_running)
        self.open_button.setEnabled(bool(self.project) and not busy and not self.queue_running)
        self.source_button.setEnabled(bool(self.project) and not busy and not self.queue_running)
        can_remote=bool(self.project and self.project.get("github_auth") and self.project.get("github_branch")) and not busy and not self.queue_running
        self.remote_button.setEnabled(can_remote); self.remote_watch.setEnabled(can_remote)
        self.release_button.setEnabled(not busy and not self.queue_running)
        self.artifact_button.setEnabled(bool(self.run_data.get("completed") and self.run_data.get("best")) and not busy and not self.queue_running)
        self.compare_reports_button.setEnabled(not busy and not self.queue_running)
        self.portability_button.setEnabled(not busy and not self.queue_running)
        self.discovery_button.setEnabled(bool(self.project) and not busy and not self.queue_running)
        self.optimizer_button.setEnabled(ready and not busy and not self.queue_running)
        self.start.setToolTip("Start configured optimization" if ready else "Scan project and resolve configuration blockers in Discovery")
        self.optimizer_button.setToolTip(self.start.toolTip())
        self.review_button.setEnabled(bool(self.project) and not busy and not self.queue_running)
        self.workload_button.setEnabled(bool(self.project) and not busy and not self.queue_running)
        self.profile_button.setEnabled(bool(self.project and self.project.get("config")) and not busy and not self.queue_running)
        self.use_profile.setEnabled(bool(self.project and self.project.get("profile_report")) and not busy)
        self.resume_button.setEnabled(bool(self.folder and (self.folder/"patches"/"recovery-state.json").is_file() and (self.folder/"run.json").is_file()) and not busy and not self.queue_running)
        stop_path=(self.folder/"stop.request") if self.mode=="Optimization" and self.folder is not None else getattr(self,"cortex_stop",None) if self.mode in ("Cortex","Forge","Autonomous") else None
        self.stop_button.setEnabled(busy and not self.pending_launch and stop_path is not None and not stop_path.exists())
        self.export_patch_button.setEnabled(bool(self.run_data.get("completed")) and not busy)
        self.publish_button.setEnabled(bool(self.run_data.get("completed") and self.project and
            self.project.get("source_kind")=="github" and self.project.get("github_branch") and self.project.get("github_auth")) and not busy and not self.queue_running)
        budget=self.run_data.get("report",{}).get("budget",{})
        elapsed=int(time.monotonic()-self.started_at) if self.started_at and busy else int(budget.get("elapsed_seconds",0))
        stage=read_json(self.folder/"patches"/"stage.json",{}) if self.folder and self.mode=="Optimization" else {}
        stage=stage or {}
        stage_name=stage.get("stage",self.mode or "Idle")
        self.progress_info.setText(f"{stage_name} · {len(self.run_data.get('rows',[])) if self.mode=='Optimization' else 0} candidates completed · Elapsed: {elapsed}s")
        self.live_status.setText(self.status.text())
        if self.mode:
            self.results_status.setText(self.status.text()+" · "+str(elapsed)+"s · "+self.result_warning)
        else:
            self.results_status.setText("All projects and standalone tests · newest first"+(" · "+self.result_warning if self.result_warning else ""))
        self.optimizer_plot.data=self.run_data
        self.optimizer_plot.update()
        fill(self.hardware_detail,[(name,value.text(),str(bar.value())+"%" if not bar.isHidden() else "Unavailable") for name,(value,bar) in self.hw.items()])

    def pick_patch(self,index):
        if index>=0:
            self.selected_id=self.patch_picker.itemData(index)
            self.render_patch()

    def navigate(self,name):
        self.stack.setCurrentWidget(self.pages[name])
        for n,b in self.nav.items(): b.setChecked(n==name)
        self.nav_scroll.ensureWidgetVisible(self.nav[name],0,12)
        self.refresh_page_context()
        if name=="Hardware": self.refresh_inventory()
        if name=="Dashboard" and not self.mode: self.reload_results()

    def open_run(self):
        if self.mode or self.proc.state()!=QProcess.ProcessState.NotRunning or not self.project: return
        folder=QFileDialog.getExistingDirectory(self,"Open existing Catalyst Studio run",str(self.store/"runs"/self.project["id"]))
        if folder:
            self.folder=Path(folder)
            self.selected_id=None
            self.refresh()

    def launch(self,mode,args):
        self.mode=mode
        self.started_at=time.monotonic()
        self.log.clear()
        if mode in dashboard_results.MODES:
            try:
                self.active_result=dashboard_results.begin(self.store,mode,args,self.project or {})
                self.results_filter.setCurrentIndex(0)
                self.results_search.clear()
                self.reload_results(self.active_result["id"])
            except OSError as exc:
                self.result_warning="Could not save dashboard history: "+str(exc)
        if self.folder and mode=="Optimization":
            (self.folder/"engine.log").write_text("",encoding="utf-8")
            self.hw["GPU"][1].hide()
            self.hw["VRAM"][0].setText("Sampling paused during benchmarks")
        if mode=="Optimization": args=[*args,"--log-toolchain"]
        configure_engine(self.proc, args, self.settings)
        self.start.setEnabled(False)
        self.combo.setEnabled(False)
        self.pending_launch=True
        self.launch_deadline=time.monotonic()+35
        self.start_after_hardware()

    def start_after_hardware(self):
        """Drain bounded hardware probes before benchmarking; never require another click."""
        if not self.pending_launch: return
        if any(p.state()!=QProcess.ProcessState.NotRunning for p in (self.inventory,self.gpu_process)):
            if time.monotonic()>=self.launch_deadline:
                self.pending_launch=False
                self.pending_import=None
                self.auto_scan_after_import=False
                self.queue_running=False
                message="Hardware probe did not finish within 35 seconds. Experiment was not started; retry after the probe exits."
                self.log.appendPlainText(message)
                if self.folder and self.mode=="Optimization":
                    (self.folder/"engine.log").write_text(message,encoding="utf-8")
                self.status.setText("● Hardware probe timeout — experiment not started")
                self.finish_dashboard_result(-1,"Not started — hardware probe timeout")
                self.mode=None
                self.start.setEnabled(True)
                self.combo.setEnabled(True)
                self.refresh_page_state()
                return
            self.status.setText("● Waiting for hardware sample — starts automatically")
            self.refresh_page_state()
            QTimer.singleShot(150,self.start_after_hardware)
            return
        self.pending_launch=False
        self.status.setText("● "+self.mode+" running")
        self.proc.start()
        self.refresh_page_state()

    def reload_results(self, selected=None):
        self.result_entries=dashboard_results.history(self.store,self.projects,
            self.active_result["id"] if self.active_result else None)
        self.filter_results(selected=selected)

    def selected_result(self):
        i=self.results_table.currentRow()
        return self.visible_results[i] if 0<=i<len(getattr(self,"visible_results",[])) else None

    def filter_results(self,*_,selected=None):
        old=self.selected_result()
        selected=selected or (old["id"] if old else None)
        kind=self.results_filter.currentText()
        term=self.results_search.text().strip().casefold()
        self.visible_results=[r for r in self.result_entries if (kind=="All tests" or r["mode"]==kind) and
            (not term or term in " ".join(str(r.get(k,"")) for k in ("mode","target","path","state")).casefold())]
        self.results_table.blockSignals(True)
        fill(self.results_table,[(datetime.fromtimestamp(r["timestamp"]).strftime("%Y-%m-%d %H:%M"),
             r["mode"],r.get("target") or Path(r.get("path","")).parent.name,r["state"]) for r in self.visible_results])
        if self.visible_results:
            i=next((i for i,r in enumerate(self.visible_results) if r["id"]==selected),0)
            self.results_table.setCurrentCell(i,0)
        self.results_table.blockSignals(False)
        self.show_result()

    def show_result(self):
        entry=self.selected_result()
        self.result_report_button.setEnabled(bool(entry and entry.get("path")))
        self.pr_button.setEnabled(bool(entry and entry.get("mode")=="Publish" and not self.mode))
        self.result_log_button.setEnabled(bool(entry and (entry.get("log") or
            (self.active_result and entry["id"]==self.active_result["id"]) or
            (entry["mode"]=="Optimization" and entry.get("path") and
             (Path(entry["path"]).parent/"engine.log").is_file()))))
        if not entry:
            self.result_outcome.setText("No tests recorded yet.")
            self.update_summary(None,[],None)
            fill(self.result_metrics,[])
            return
        try:
            outcome,rows,report=dashboard_results.details(entry)
        except (OSError,ValueError,TypeError,AttributeError,KeyError) as exc:
            outcome="Report unavailable: "+str(exc)
            rows=[]; report=None
        self.update_summary(entry,rows,report)
        self.result_outcome.setText(entry["mode"]+" · "+outcome+" · "+entry["state"])
        fill(self.result_metrics,rows)

    def update_summary(self,entry,rows,report):
        summary=dashboard_results.presentation(entry,rows,report)
        for key,(value,note) in self.summary_cards.items():
            value.setText(summary[key][0]); note.setText(summary[key][1])
            value.setStyleSheet("color:"+GREEN if key=="change" and summary["confirmed"] else "")
        self.selected_plot.data=summary["plot"]; self.selected_plot.update()
        self.graph_hint.setText(summary["graph_hint"])

    def finish_dashboard_result(self,code,state=None):
        if not self.active_result: return
        entry=self.active_result
        self.active_result=None
        try:
            dashboard_results.finish(self.store,entry,code,self.log.toPlainText(),state)
            self.reload_results(entry["id"])
        except OSError as exc:
            self.result_warning="Could not save dashboard history: "+str(exc)

    def result_dialog(self,title,text):
        dialog=QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(980,680)
        layout=QVBoxLayout(dialog)
        editor=QPlainTextEdit()
        editor.setReadOnly(True)
        editor.setPlainText(text)
        layout.addWidget(editor)
        close=QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(dialog.reject)
        layout.addWidget(close)
        dialog.exec()

    def view_result_report(self):
        entry=self.selected_result()
        if not entry: return
        try:
            _,_,report=dashboard_results.details(entry)
            text=json.dumps(report,indent=2,ensure_ascii=False) if report is not None else "No report was produced."
            if len(text)>2_000_000:
                text=text[:2_000_000]+"\n[Preview limited. Full evidence remains at the path above.]"
            self.result_dialog("Test evidence","Report: "+entry.get("path","")+"\n\n"+text)
        except (OSError,ValueError,TypeError,AttributeError,KeyError) as exc:
            self.result_dialog("Test evidence",str(exc))

    def view_result_log(self):
        entry=self.selected_result()
        if not entry: return
        if self.active_result and entry["id"]==self.active_result["id"]:
            text=self.log.toPlainText()
        else:
            path=entry.get("log") or str(Path(entry.get("path","")).parent/"engine.log")
            try:
                with Path(path).open("rb") as f:
                    f.seek(max(0,Path(path).stat().st_size-250000))
                    text=f.read().decode("utf-8",errors="replace")
            except OSError: text="No saved engine output is available."
        self.result_dialog("Engine output",text)

    def refresh_benchmark_history(self):
        from benchmarking.history import history
        self.app_history_rows=history(self.store/"benchmarks")
        fill(self.app_history,[(Path(r["baseline"]).name,Path(r["candidate"]).name,fmt(r["baseline_ms"]),fmt(r["candidate_ms"]),fmt(r["speedup"]),r["reproduced"]) for r in self.app_history_rows])

    def open_benchmark_history(self,row,column):
        if self.mode or not 0<=row<len(self.app_history_rows): return
        try: self.app_result.setPlainText(Path(self.app_history_rows[row]["path"]).read_text(encoding="utf-8"))
        except OSError as exc: self.app_result.setPlainText(str(exc))

    def export_benchmark_history(self):
        from benchmarking.history import export_csv
        path=QFileDialog.getSaveFileName(self,"Export benchmark history","benchmarks.csv","CSV (*.csv)")[0]
        if path:
            try: export_csv(self.store/"benchmarks",path)
            except OSError as exc: self.app_result.setPlainText(str(exc))

    def runtime_consent(self):
        return QMessageBox.question(self,"Interactive Windows replay","Catalyst will launch the selected trusted game, record or inject limited game controls only while its window is foreground, and close the launched process. Use an offline test copy and disposable save/profile. Keep the desktop unlocked, do not touch controls during playback, and press F12 to abort. Continue?")==QMessageBox.StandardButton.Yes

    def record_runtime(self):
        if self.mode or os.name!="nt": return
        try:
            exe=Path(self.car_base.text())
            if not exe.is_absolute() or not exe.is_file(): raise ValueError("Select the actual game EXE")
            argv=json.loads(self.car_args.text())
            if not isinstance(argv,list) or any(not isinstance(x,str) for x in argv): raise ValueError("Arguments must be a JSON string array")
            if self.car_warmup.value()>self.car_seconds.value()-3: raise ValueError("Leave at least three seconds after warmup")
            if not self.runtime_consent(): return
            path=QFileDialog.getSaveFileName(self,"Save new replay","game-replay.json","JSON (*.json)")[0]
            if not path: return
            if Path(path).exists(): raise ValueError("Choose a new replay filename")
            self.car_plan.setText(path)
            self.car_result.setPlainText("Select the launched game window if needed. Recording starts after startup delay; F12 aborts.")
            self.launch("Runtime",["--runtime-record",path,"--runtime-exe",str(exe),"--runtime-args",json.dumps(argv),"--runtime-seconds",str(self.car_seconds.value()),"--runtime-warmup",str(self.car_warmup.value()),"--runtime-startup",str(self.car_startup.value())])
        except (OSError,ValueError) as exc: self.car_result.setPlainText(str(exc))

    def compare_runtime(self):
        if self.mode or os.name!="nt": return
        try:
            cfg={"baseline":self.car_base.text(),"plan":self.car_plan.text(),"presentmon":self.car_pm.text(),"args":json.loads(self.car_args.text()),"captures":self.car_captures.value(),"pixel_tolerance":self.car_pixel.value(),"max_changed_fraction":self.car_changed.value()/10000}
            if self.car_candidate.text().strip(): cfg["candidate"]=self.car_candidate.text()
            for key in ("baseline","plan","presentmon","candidate"):
                if key in cfg and (not Path(cfg[key]).is_absolute() or not Path(cfg[key]).is_file()): raise ValueError("Select a valid "+key+" file")
            if not self.runtime_consent(): return
            folder=self.store/"runtime"/uuid.uuid4().hex; folder.mkdir(parents=True)
            config=folder/"config.json"; report=folder/"report.json"
            config.write_text(json.dumps(cfg),encoding="utf-8")
            self.car_result.setPlainText("Running baseline repeatability and gameplay captures. F12 aborts. Report: "+str(report))
            self.launch("Runtime",["--runtime-compare",str(config),"--report",str(report)])
        except (OSError,ValueError) as exc: self.car_result.setPlainText(str(exc))

    def run_autonomous(self):
        """One confirmation starts the whole session; the engine needs no scan or configuration first."""
        if self.mode or self.queue_running or not self.project or self.proc.state()!=QProcess.ProcessState.NotRunning: return
        p=self.project
        try:
            from integration.discovery import tree
            sha,_,_=tree(p["repo"],self.baseline_input.text().strip() or "HEAD")
            if QMessageBox.question(self,"Start autonomous session",p["name"]+" · "+sha[:12]+"\n\nCatalyst will run this project's own build, test and benchmark commands with your permissions, "
                "choose and verify changes, and repeat until nothing improves. It works in a private copy and never pushes or edits your files. Only start this for code you trust.")!=QMessageBox.StandardButton.Yes: return
            folder=self.store/"autonomy"/p["id"];folder.mkdir(parents=True,exist_ok=True)
            run=uuid.uuid4().hex
            self.cortex_stop=folder/(run+".stop")
            args=["--v1","auto",p["repo"],"--revision",sha,"--output",str(folder/sha[:12]),"--stop-file",str(self.cortex_stop),"--report",str(folder/(run+".json"))]
            if self.time_limit.value(): args+=["--max-wall-seconds",str(max(60,self.time_limit.value()))]
            self.navigate("Live Monitor")
            self.launch("Autonomous",args)
        except (OSError,ValueError,RuntimeError,KeyError) as exc:
            QMessageBox.warning(self,"Autonomous session not started",str(exc))

    def run_forge(self):
        if self.mode or self.queue_running or not self.project: return
        try:
            from mutation.forge_runner import digest
            name=QFileDialog.getOpenFileName(self,"Select Forge transformation plan",filter="JSON (*.json)")[0]
            if not name: return
            path=Path(name)
            if path.stat().st_size>2*1024*1024: raise ValueError("Forge plan exceeds size limit")
            spec=json.loads(path.read_text(encoding="utf-8"))
            spec=spec.get("plan",spec)
            if Path(spec["repo"]).resolve()!=Path(self.project["repo"]).resolve():
                raise ValueError("Forge repository must match selected project")
            approval=digest(spec)
            dialog=QDialog(self);dialog.setWindowTitle("Review Forge transformations")
            dialog.resize(840,640);layout=QVBoxLayout(dialog)
            warning=label("Forge executes trusted local compiler, build and test commands. Candidates are isolated and validation must pass twice; no automatic merge. Stop is cooperative between trials.")
            warning.setWordWrap(True);layout.addWidget(warning)
            view=QPlainTextEdit();view.setReadOnly(True);view.setPlainText(json.dumps(spec,indent=2));layout.addWidget(view,1)
            hash_label=label("Approval SHA-256: "+approval);hash_label.setWordWrap(True);layout.addWidget(hash_label)
            buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
            if dialog.exec()!=QDialog.DialogCode.Accepted: return
            folder=self.store/"forge"/uuid.uuid4().hex;folder.mkdir(parents=True)
            snapshot=folder/"plan.json";snapshot.write_text(json.dumps(spec),encoding="utf-8")
            self.cortex_stop=folder/"stop.request";report=folder/"report.json"
            self.launch("Forge",["--v1","forge-run",str(snapshot),str(folder/"evidence"),
                                 "--approve-sha256",approval,"--stop-file",str(self.cortex_stop),"--report",str(report)])
        except (OSError,ValueError,RuntimeError,TypeError,KeyError,AttributeError) as exc:
            QMessageBox.warning(self,"Forge plan not started",str(exc))

    def run_cortex(self):
        if self.mode or self.queue_running or not self.project: return
        try:
            from analysis.cortex_session import validate,digest
            name=QFileDialog.getOpenFileName(self,"Select reviewed Cortex session plan",filter="JSON (*.json)")[0]
            if not name: return
            path=Path(name)
            if path.stat().st_size>2*1024*1024: raise ValueError("Session plan exceeds size limit")
            spec=validate(json.loads(path.read_text(encoding="utf-8")))
            if Path(spec["repo"]).resolve()!=Path(self.project["repo"]).resolve():
                raise ValueError("Session repository must match the selected project")
            if "physical_compare" in spec["jobs"] and os.name!="nt":
                raise ValueError("Physical comparison requires Windows")
            approval=digest(spec)
            dialog=QDialog(self);dialog.setWindowTitle("Review Cortex execution")
            dialog.resize(840,640);layout=QVBoxLayout(dialog)
            warning=label("Cortex will run only the included approved experiment adapters. Trusted build/test commands execute with your permissions. Stop is cooperative between experiments. No automatic merge or publication.")
            warning.setWordWrap(True);layout.addWidget(warning)
            view=QPlainTextEdit();view.setReadOnly(True);view.setPlainText(json.dumps(spec,indent=2));layout.addWidget(view,1)
            hash_label=label("Approval SHA-256: "+approval);hash_label.setWordWrap(True);layout.addWidget(hash_label)
            buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
            if dialog.exec()!=QDialog.DialogCode.Accepted: return
            if "physical_compare" in spec["jobs"] and not self.runtime_consent(): return
            folder=self.store/"cortex"/uuid.uuid4().hex;folder.mkdir(parents=True)
            snapshot=folder/"plan.json";snapshot.write_text(json.dumps(spec),encoding="utf-8")
            self.cortex_stop=folder/"stop.request";report=folder/"report.json"
            self.launch("Cortex",["--v1","cortex-run",str(snapshot),str(folder/"evidence"),str(self.store/"cortex-memory.sqlite"),
                                  "--approve-sha256",approval,"--stop-file",str(self.cortex_stop),"--report",str(report)])
        except (OSError,ValueError,RuntimeError,TypeError) as exc:
            QMessageBox.warning(self,"Cortex plan not started",str(exc))

    def run_atlas(self):
        if self.mode or self.queue_running or not self.project: return
        folder=self.store/"atlas"/uuid.uuid4().hex
        try:
            folder.mkdir(parents=True)
            report=folder/"report.json"
            self.launch("Code Intelligence",["--v1","index",self.project["repo"],"--revision",self.baseline_input.text() or "HEAD","--cache",str(self.store/"atlas-cache.sqlite"),"--report",str(report)])
        except (OSError,ValueError) as exc: self.log.appendPlainText(str(exc))

    def run_physical(self):
        if self.mode or self.queue_running or os.name!="nt": return
        try:
            import hashlib
            from runtime.revision_build import configure_build
            source=Path(self.physical_config.text()); plan=Path(self.car_plan.text())
            if not source.is_absolute() or not plan.is_absolute(): raise ValueError("Select absolute configuration and replay paths")
            if source.stat().st_size>1024*1024 or plan.stat().st_size>2*1024*1024:
                raise ValueError("Configuration or replay exceeds input limit")
            raw=source.read_bytes(); replay=plan.read_bytes()
            spec=configure_build(json.loads(raw),json.loads(replay))
            dialog=QDialog(self);dialog.setWindowTitle("Review physical execution")
            dialog.resize(840,640); layout=QVBoxLayout(dialog)
            warning=label("Trusted local build/test commands will execute with your permissions. Use a dedicated offline test copy, disposable save and unlocked desktop. Windows job-object cleanup is required, but is not a security sandbox. Physical qualification is incomplete.")
            warning.setWordWrap(True);layout.addWidget(warning)
            view=QPlainTextEdit();view.setReadOnly(True);view.setPlainText(json.dumps(spec,indent=2));layout.addWidget(view,1)
            digest=hashlib.sha256(raw+bytes(1)+replay).hexdigest()
            digest_label=label("Replay: "+str(plan)+" | Approval SHA-256: "+digest)
            digest_label.setWordWrap(True);layout.addWidget(digest_label)
            buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
            if dialog.exec()!=QDialog.DialogCode.Accepted or not self.runtime_consent(): return
            folder=self.store/"physical"/uuid.uuid4().hex;folder.mkdir(parents=True)
            config=folder/"config.json"; replay_path=folder/"replay.json"; report=folder/"report.json"
            config.write_bytes(raw);replay_path.write_bytes(replay)
            self.physical_report=report
            self.car_result.setPlainText("Building pinned revisions and running approved physical comparison. F12 aborts active replay. Report: "+str(report))
            self.launch("Physical Validation",["--v1","build-compare",str(config),str(replay_path),str(folder/"evidence"),"--approve-sha256",digest,"--report",str(report)])
        except (OSError,ValueError,RuntimeError) as exc: self.car_result.setPlainText(str(exc))

    def benchmark_application(self):
        if self.mode or self.proc.state()!=QProcess.ProcessState.NotRunning: return
        try:
            def target(field,args):
                path=Path(field.text()).expanduser()
                values=json.loads(args.text())
                if not path.is_absolute() or not path.is_file() or not isinstance(values,list) or any(not isinstance(v,str) or not v for v in values):
                    raise ValueError("Select an executable and a JSON array of argument strings")
                return {"argv":[str(path),*values],"cwd":str(path.parent)}
            cfg={"baseline":target(self.app_baseline,self.app_args),"samples":self.app_samples.value(),"warmups":self.app_warmups.value(),"timeout_seconds":self.app_timeout.value(),"telemetry":self.app_telemetry.isChecked(),"hardware":self.app_hardware.isChecked()}
            cfg["reproduce"]=self.app_reproduce.isChecked()
            if self.app_metric.text().strip(): cfg["metric"]=json.loads(self.app_metric.text())
            if self.app_gpu.currentText()!="Disabled": cfg["gpu"]={"backend":self.app_gpu.currentText(),"adapter":self.app_gpu_adapter.text().strip()}
            if self.app_candidate.text().strip(): cfg["candidate"]=target(self.app_candidate,self.app_candidate_args)
            if QMessageBox.question(self,"Trusted workloads only","These programs run with your account privileges. Confirm finite, equivalent workloads and trusted executables.")!=QMessageBox.StandardButton.Yes: return
            folder=self.store/"benchmarks"/uuid.uuid4().hex
            folder.mkdir(parents=True)
            config=folder/"config.json"; self.app_report=folder/"report.json"
            config.write_text(json.dumps(cfg),encoding="utf-8")
            self.app_result.setPlainText("Running finite workload. Report: "+str(self.app_report))
            self.launch("Benchmark",["--app-benchmark",str(config),"--report",str(self.app_report)])
        except (OSError,ValueError) as exc:
            self.app_result.setPlainText(str(exc))

    def discover(self):
        if not self.project or self.mode or self.proc.state()!=QProcess.ProcessState.NotRunning: return
        root=self.store/"discovery"/self.project["id"]
        root.mkdir(parents=True,exist_ok=True)
        self.active_plan=root/uuid.uuid4().hex
        args=["--repo",self.project["repo"],"--discover","--plan-dir",str(self.active_plan),"--auto-configure"]
        if self.project.get("import_receipt"): args+=["--managed-receipt",self.project["import_receipt"]]
        if self.build_choice.currentIndex() or self.benchmark_input.text().strip():
            if self.build_choice.currentIndex(): args+=["--build-system",self.build_choice.currentText()]
            if self.benchmark_input.text().strip():
                try:
                    command=json.loads(self.benchmark_input.text())
                    if not isinstance(command,list) or not command or not all(isinstance(x,str) and x for x in command): raise ValueError()
                except ValueError:
                    QMessageBox.warning(self,"Benchmark","Enter a nonempty JSON array of argument strings."); return
                args+=["--benchmark-json",json.dumps(command)]
        elif self.use_saved_config.isChecked() and self.project.get("config"): args+=["--config",self.project["config"]]
        if self.compiler_cache.isChecked() and "--config" not in args: args+=["--compiler-cache"]
        if self.use_profile.isChecked() and self.project.get("profile_report"): args+=["--profile-report",self.project["profile_report"]]
        args+=["--baseline",self.baseline_input.text().strip() or "HEAD"]
        self.launch("Discovery",args)

    def edit_workload(self):
        if not self.project or self.mode or self.queue_running: return
        p=self.project
        cfg=self.discovery.get("proposed_config") or (read_json(p["config"],{}) if p.get("config") else {}) or {}
        dialog=WorkloadDialog(self,cfg)
        if dialog.exec()!=QDialog.DialogCode.Accepted: return
        try:
            config=dialog.configuration()
            from catalyst import load_config
            root=self.store/"configurations"/p["id"]/uuid.uuid4().hex
            root.mkdir(parents=True)
            path=root/"config.json"
            path.write_text(json.dumps(config,indent=2),encoding="utf-8")
            load_config(path)
            p["config"]=str(path)
            self.save_projects()
            self.use_saved_config.setChecked(True)
            self.refresh_page_context()
            self.status.setText("● Workload saved — scan or profile before approving mutations")
        except (ValueError,OSError,TypeError) as exc:
            QMessageBox.warning(self,"Invalid workload",str(exc))

    def profile_baseline(self):
        if not self.project or self.mode or self.queue_running: return
        p=self.project
        from .workbench import profile_config
        try:
            config_path=Path(p.get("config",""))
            cfg=profile_config(read_json(config_path),config_path)
            if QMessageBox.question(self,"Profile trusted workload",
                "Run the selected project's reviewed build, tests and benchmark plus separate profiling passes? These commands run with your privileges. No source changes will be applied.")!=QMessageBox.StandardButton.Yes: return
            folder=self.store/"profiles"/p["id"]/uuid.uuid4().hex
            folder.mkdir(parents=True)
            config=folder/"config.json"; self.profile_report=folder/"report.json"
            config.write_text(json.dumps(cfg,indent=2),encoding="utf-8")
            args=["--repo",p["repo"],"--config",str(config),"--baseline",self.baseline_input.text().strip() or "HEAD",
                  "--report",str(self.profile_report)]
            if "windows" in cfg["profiling"]: args+=["--trace-dir",str(folder/"trace")]
            self.navigate("Live Monitor")
            self.launch("Profile",args)
        except (OSError,ValueError,TypeError) as exc:
            QMessageBox.warning(self,"Baseline profile",str(exc))

    def review_configuration(self):
        if not self.project or self.mode or self.proc.state()!=QProcess.ProcessState.NotRunning: return
        p=self.project
        receipt=read_json(p["import_receipt"],{}) if p.get("import_receipt") else {}
        suggestions=(receipt or {}).get("suggestions",{})
        def suggestion(key):
            paths=suggestions.get(key,[])
            return read_json(paths[0],{}) if paths else {}
        cfg=(read_json(p["config"],{}) if self.use_saved_config.isChecked() and p.get("config") else None) or self.discovery.get("proposed_config") or (read_json(p["config"],{}) if p.get("config") else None) or suggestion("config") or {}
        manifest=self.discovery.get("proposed_manifest") or (read_json(p["mutations"],{}) if p.get("mutations") else None) or suggestion("mutations") or {}
        dialog=QDialog(self); dialog.setWindowTitle("Review trusted experiment and mutations"); dialog.resize(900,650)
        layout=QVBoxLayout(dialog)
        warning=label("Review build commands, correctness tests, GPU identity and explicitly listed mutation alternatives. Saving approves the plan but does not execute commands.","muted"); warning.setWordWrap(True); layout.addWidget(warning)
        editors=[]
        for title,obj in (("Experiment configuration",cfg),("Mutation configuration",manifest)):
            layout.addWidget(label(title,"section"))
            edit=QPlainTextEdit(json.dumps(obj,indent=2)); layout.addWidget(edit,1); editors.append(edit)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject); layout.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted: return
        try:
            cfg,manifest=[json.loads(x.toPlainText()) for x in editors]
            if not isinstance(cfg,dict) or not cfg.get("test") or not cfg.get("benchmark") or not isinstance(manifest,dict) or not manifest.get("files") or not manifest.get("rules"):
                raise ValueError("Real test and benchmark commands, files and mutation rules are required.")
            native=cfg.get("profiling",{}).get("windows",{}).get("export",{})
            if native.get("profile") and not Path(native["profile"]).is_absolute():
                raise ValueError("Use an absolute Windows profile path before saving.")
            root=self.store/"configurations"/p["id"]/uuid.uuid4().hex
            root.mkdir(parents=True)
            for key,obj in (("config",cfg),("mutations",manifest)):
                path=root/(key+".json")
                path.write_text(json.dumps(obj,indent=2,allow_nan=False),encoding="utf-8")
                p[key]=str(path)
            if self.discovery.get("baseline") and self.discovery.get("proposed_manifest"):
                self.baseline_input.setText(self.discovery["baseline"])
            from integration.autoconfig import validate_plan
            sha=validate_plan(p["repo"],self.baseline_input.text().strip() or "HEAD",p["config"],p["mutations"])
            p["auto_configuration"]={"ready":True,"baseline":sha,"blockers":[],"manual":True}
            self.baseline_input.setText(sha)
            self.save_projects(); self.refresh_page_context()
            self.status.setText("● Reviewed configuration saved; ready to optimize")
        except (ValueError,OSError,TypeError,AttributeError) as exc:
            QMessageBox.warning(self,"Configuration not saved",str(exc))

    def request_stop(self):
        if self.mode in ("Cortex","Forge","Autonomous") and getattr(self,"cortex_stop",None):
            try: self.cortex_stop.touch()
            except OSError as exc:
                QMessageBox.warning(self,"Stop request failed",str(exc));return
            self.status.setText("● Stop requested — finishing current experiment")
            self.refresh_page_state()
            return
        if self.mode=="Optimization" and self.folder:
            self.queue_running=False
            try: (self.folder/"stop.request").touch()
            except OSError as exc:
                QMessageBox.warning(self,"Stop request failed",str(exc)); return
            self.status.setText("● Stop requested — finishing current candidate")
            self.refresh_page_state()

    def poll_remote(self):
        if self.remote_watch.isChecked() and not self.mode and not self.queue_running: self.check_remote()

    def check_remote(self):
        p=self.project or {}
        if self.mode or self.queue_running or not p.get("github_auth") or not p.get("github_branch"): return
        root=self.store/"repository-checks"/uuid.uuid4().hex; root.mkdir(parents=True)
        self.remote_report=root/"report.json"
        self.launch("Repository",["--github-status",p["source"],p["github_branch"],p.get("import_baseline",""),"--report",str(self.remote_report)])

    def check_release(self):
        if self.mode or self.queue_running: return
        root=self.store/"release-checks"/uuid.uuid4().hex; root.mkdir(parents=True)
        self.navigate("Live Monitor")
        self.launch("Release",["--check-release","--report",str(root/"report.json")])

    def check_pr(self):
        entry=self.selected_result()
        if self.mode or self.queue_running or not entry or entry.get("mode")!="Publish": return
        report=read_json(entry.get("path",""),{}) or {}
        url=report.get("pull_request")
        if not url:
            QMessageBox.information(self,"PR status","No pull request was created for this publication."); return
        root=self.store/"pr-checks"/uuid.uuid4().hex; root.mkdir(parents=True)
        self.launch("PR Status",["--github-pr",url,"--report",str(root/"report.json")])

    def export_artifact(self):
        if self.mode or self.queue_running or not self.folder or not self.run_data.get("completed"): return
        item=next((r for r in self.run_data.get("rows",[]) if r["id"]==self.selected_id),None) or self.run_data.get("best")
        if not item or item.get("decision")!="review_required": return
        from PySide6.QtWidgets import QInputDialog
        artifact,ok=QInputDialog.getText(self,"Rebuild verified candidate","Relative benchmark executable (e.g. catalyst-build/Release/app.exe)")
        if not ok or not artifact.strip(): return
        dest=QFileDialog.getSaveFileName(self,"Export revalidated artifact","candidate.zip","ZIP (*.zip)")[0]
        if not dest: return
        if QMessageBox.question(self,"Approve isolated rebuild","Rebuild the original and selected candidate twice using the measured configuration. Export only if fresh paired validation and performance confirmation pass. No change is applied to the original repository.")!=QMessageBox.StandardButton.Yes: return
        root=self.store/"artifact-exports"/uuid.uuid4().hex; root.mkdir(parents=True)
        self.navigate("Live Monitor")
        self.launch("Artifact",["--export-build",str(self.folder),item["id"],artifact.strip(),dest,"--report",str(root/"report.json")])

    def compare_saved_reports(self,portability=False):
        if self.mode or self.queue_running: return
        original=QFileDialog.getOpenFileName(self,"Select earlier validated baseline or optimization report",str(self.store),"JSON (*.json)")[0]
        if not original: return
        new=QFileDialog.getOpenFileName(self,"Select newer report from the same project and workload",str(self.store),"JSON (*.json)")[0]
        if not new: return
        if QMessageBox.question(self,"Historical evidence comparison","Confirm both reports are from the same project and equivalent workload. Different hardware is descriptive, not a revision regression.")!=QMessageBox.StandardButton.Yes: return
        folder=self.store/"comparisons"/uuid.uuid4().hex; folder.mkdir(parents=True)
        self.navigate("Live Monitor")
        args=["--compare-reports",original,new,"--report",str(folder/"report.json")]
        if portability: args.append("--compare-candidates")
        self.launch("Comparison",args)

    def export_report(self):
        if not self.folder or not (self.folder/"report.json").is_file(): return
        destination=QFileDialog.getSaveFileName(self,"Export report","catalyst-report.json","JSON (*.json)")[0]
        if destination:
            try: shutil.copyfile(self.folder/"report.json",destination)
            except OSError as exc: QMessageBox.warning(self,"Export failed",str(exc))

    def export_patch(self):
        if not self.folder or not self.run_data.get("completed") or self.mode: return
        item=next((r for r in self.run_data.get("rows",[]) if r["id"]==self.selected_id),None) or self.run_data.get("best")
        if not item or item["decision"]!="review_required": return
        from .model import verified_patch
        try: source=verified_patch(self.folder,item)
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self,"Patch unavailable",str(exc)); return
        destination=QFileDialog.getSaveFileName(self,"Export verified patch",item["id"]+".patch","Patch (*.patch)")[0]
        if destination:
            try: shutil.copyfile(source,destination)
            except OSError as exc: QMessageBox.warning(self,"Export failed",str(exc))

    def publish_candidate(self):
        if not self.folder or not self.project or self.mode or self.queue_running: return
        p=self.project
        if not p.get("github_auth") or p.get("source_kind")!="github" or not p.get("github_branch"): return
        item=next((r for r in self.run_data.get("rows",[]) if r["id"]==self.selected_id),None) or self.run_data.get("best")
        if not self.run_data.get("completed") or not item or item["decision"]!="review_required": return
        from .model import verified_patch
        try:
            verified_patch(self.folder,item)
            from integration.project_import import github_url
            url=github_url(p["source"])
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self,"Publication unavailable",str(exc)); return
        base=p["github_branch"]
        message=("Publish "+item["id"]+" to a new branch of "+url+" and open a pull request targeting "+base+
                 "? The remote base must still match the measured commit. Catalyst never merges the PR or updates the base branch.")
        if QMessageBox.question(self,"Approve GitHub publication",message)!=QMessageBox.StandardButton.Yes: return
        folder=self.store/"publications"/uuid.uuid4().hex
        folder.mkdir(parents=True)
        self.navigate("Live Monitor")
        self.launch("Publish",["--publish-run",str(self.folder),"--publish-candidate",item["id"],"--publish-repository",url,
            "--publish-base",base,"--report",str(folder/"report.json")])

    def open_folder(self):
        if self.folder:
            from PySide6.QtGui import QDesktopServices
            from PySide6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))

    def enqueue_project(self):
        if self.mode or self.queue_running or not self.project: return
        from .autopilot import prepare_job
        p=self.project
        try:
            manifest=read_json(p.get("mutations",""))
            manifest=apply_preset(manifest,self.autopilot_mode.currentText(),self.store,p["id"],self.memory_key.text().strip())
            if self.strategy.currentIndex():
                manifest["strategy"]=self.strategy.currentText()
                if manifest["strategy"]!="adaptive": manifest["iterative_refinement"]=False
            if self.candidate_limit.value():
                manifest["max_candidates"]=self.candidate_limit.value()
                manifest["pool_size"]=max(manifest.get("pool_size",128),manifest["max_candidates"])
            if self.time_limit.value(): manifest["max_wall_seconds"]=self.time_limit.value()
            job=prepare_job(self.store,p,manifest,self.baseline_input.text().strip() or "HEAD")
        except (ValueError,OSError,RuntimeError,TypeError) as exc:
            QMessageBox.warning(self,"Queue requires reviewed plan",str(exc)); return
        if QMessageBox.question(self,"Approve queued experiment",
            "Queue "+job["name"]+" at "+job["baseline"]+"? Its saved build, test and benchmark commands will run with your privileges when you start the queue. No patch will be applied automatically.")!=QMessageBox.StandardButton.Yes: return
        self.queue.append(job)
        if not self.persist_queue(): self.queue.pop()
        self.refresh_page_state()

    def persist_queue(self):
        try:
            save_queue(self.store,self.queue); return True
        except (OSError,ValueError) as exc:
            QMessageBox.warning(self,"Queue could not be saved",str(exc)); return False

    def clear_queue(self):
        if not self.queue_running:
            previous=self.queue[:]
            self.queue.clear()
            if not self.persist_queue(): self.queue=previous
            self.refresh_page_state()

    def run_queue(self):
        if self.mode or self.queue_running or not self.queue: return
        if QMessageBox.question(self,"Run reviewed queue",f"Run {len(self.queue)} saved experiment(s) with the pinned configurations? Only run trusted workloads.")!=QMessageBox.StandardButton.Yes: return
        self.queue_running=True
        self.start_next_job()

    def start_next_job(self):
        if not self.queue_running or self.mode: return
        if not self.queue:
            self.queue_running=False
            self.refresh_page_state()
            return
        job=self.queue.pop(0)
        index=next((i for i,p in enumerate(self.projects) if p["id"]==job["project_id"] and p["repo"]==job["repo"]),None)
        if index is None:
            self.queue.insert(0,job); self.queue_running=False
            QMessageBox.warning(self,"Queue paused","The reviewed project source changed. Clear and re-queue this job.")
            self.refresh_page_state(); return
        self.select_project(index)
        self.folder=self.store/"runs"/job["project_id"]/(datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:8])
        try:
            self.folder.mkdir(parents=True)
            (self.folder/"mutations.json").write_text(json.dumps(job["manifest"],indent=2),encoding="utf-8")
            config=self.folder/"config.json"
            config.write_text(json.dumps(job["config"],indent=2),encoding="utf-8")
            (self.folder/"run.json").write_text(json.dumps({"baseline":job["baseline"],"config":str(config),"repo":job["repo"]}),encoding="utf-8")
        except (OSError,ValueError) as exc:
            self.queue.insert(0,job); self.queue_running=False
            QMessageBox.warning(self,"Queue paused",str(exc)); self.refresh_page_state(); return
        if not self.persist_queue():
            self.queue.insert(0,job); self.queue_running=False; self.refresh_page_state(); return
        self.selected_id=None
        self.navigate("Live Monitor")
        self.launch("Optimization",["--repo",job["repo"],"--config",str(config),"--mutations",str(self.folder/"mutations.json"),
            "--baseline",job["baseline"],"--patch-dir",str(self.folder/"patches"),"--report",str(self.folder/"report.json"),"--stop-file",str(self.folder/"stop.request")])

    def optimize(self,resume=False):
        if self.mode or self.queue_running or self.proc.state()!=QProcess.ProcessState.NotRunning: return
        if not self.project:
            self.add_project()
            return
        p=self.project
        if not all(p.get(k) and Path(p[k]).is_file() for k in ("config","mutations")):
            QMessageBox.warning(self,"Review required","Import reviewed experiment and mutation JSON files in Projects. Discovery proposals are not approved automatically.")
            return
        previous=self.folder if resume else None
        if previous and not (previous/"patches"/"recovery-state.json").is_file(): return
        manifest=read_json(previous/"mutations.json" if previous else p["mutations"],None)
        if not isinstance(manifest,dict):
            QMessageBox.warning(self,"Mutation configuration","Invalid or missing mutation JSON."); return
        if not previous:
            try:
                manifest=apply_preset(manifest,self.autopilot_mode.currentText(),self.store,p["id"],self.memory_key.text().strip())
            except ValueError as exc:
                QMessageBox.warning(self,"AutoPilot profile",str(exc)); return
            if self.strategy.currentIndex():
                manifest["strategy"]=self.strategy.currentText()
                if manifest["strategy"]!="adaptive": manifest["iterative_refinement"]=False
            if self.candidate_limit.value():
                manifest["max_candidates"]=self.candidate_limit.value()
                manifest["pool_size"]=max(manifest.get("pool_size",128),manifest["max_candidates"])
            if self.time_limit.value(): manifest["max_wall_seconds"]=self.time_limit.value()
        meta=read_json(previous/"run.json",{}) if previous else {}
        baseline=meta.get("baseline",self.baseline_input.text().strip() or "HEAD")
        if previous: baseline=(read_json(previous/"patches"/"plan.json",{}) or {}).get("baseline",baseline)
        config=meta.get("config",p["config"])
        if previous and meta.get("repo")!=p["repo"]:
            QMessageBox.warning(self,"Recovery","Selected repository does not match the original run."); return
        try:
            from integration.autoconfig import validate_plan
            with tempfile.TemporaryDirectory() as td:
                mp=Path(td)/"mutations.json"; mp.write_text(json.dumps(manifest),encoding="utf-8")
                baseline=validate_plan(p["repo"],baseline,config,mp)
            manifest["expected_baseline"]=baseline
            workload=read_json(config,{}) or {}
        except (OSError,ValueError,RuntimeError,TypeError) as exc:
            QMessageBox.warning(self,"Configuration blocked",str(exc)+"\nRescan the selected repository."); self.navigate("Discovery"); return
        if QMessageBox.question(self,"Approve optimization",p["name"]+" · "+baseline[:12]+"\nBuild: "+json.dumps(workload.get("build",[]))+"\nTests: "+json.dumps(workload.get("test",[]))+"\nBenchmark: "+json.dumps(workload.get("benchmark",[]))+"\n\nRun these trusted commands with your account privileges? Worktrees are not a sandbox. No patch is applied automatically.")!=QMessageBox.StandardButton.Yes: return
        self.folder=self.store/"runs"/p["id"]/(datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:8])
        self.folder.mkdir(parents=True)
        config_snapshot=self.folder/"config.json"
        config_snapshot.write_text(json.dumps(workload,indent=2),encoding="utf-8")
        config=str(config_snapshot)
        (self.folder/"mutations.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
        (self.folder/"run.json").write_text(json.dumps({"baseline":baseline,"config":config,"repo":p["repo"]}),encoding="utf-8")
        self.selected_id=None
        args=["--repo",p["repo"],"--config",config,"--mutations",str(self.folder/"mutations.json"),"--baseline",baseline,
              "--patch-dir",str(self.folder/"patches"),"--report",str(self.folder/"report.json"),"--stop-file",str(self.folder/"stop.request")]
        if previous: args+=["--resume-from",str(previous/"patches")]
        self.navigate("Live Monitor")
        self.launch("Optimization",args)

    def log_output(self):
        text=bytes(self.proc.readAllStandardOutput()).decode("utf-8",errors="replace")
        self.log.moveCursor(QTextCursor.MoveOperation.End)
        self.log.insertPlainText(text)
        if self.mode=="Optimization" and self.folder:
            with (self.folder/"engine.log").open("a",encoding="utf-8") as log: log.write(text)

    def process_error(self,error):
        self.log.appendPlainText(self.proc.errorString())
        if error==QProcess.ProcessError.FailedToStart:
            self.finished(-1,QProcess.ExitStatus.CrashExit)

    def finished(self,code,status):
        self.log_output()
        if self.mode=="Import":
            index=self.complete_project_import(code)
            self.finish_dashboard_result(code if index is not None else -1)
            self.mode=None
            self.start.setEnabled(True)
            self.combo.setEnabled(True)
            self.last_gpu_sample=0
            if index is not None: self.refresh_projects(index)
            scan=self.auto_scan_after_import and index is not None
            self.auto_scan_after_import=False
            self.refresh_page_context()
            self.refresh()
            if scan:
                self.navigate("Discovery")
                self.build_choice.setCurrentIndex(0)
                self.benchmark_input.clear()
                self.use_saved_config.setChecked(False)
                self.baseline_input.setText(self.project["import_baseline"])
                QTimer.singleShot(0,self.discover)
            return
        if self.mode=="Runtime":
            self.car_result.setPlainText(self.log.toPlainText())
        if self.mode=="Physical Validation":
            result=read_json(self.physical_report,{}) or {}
            self.car_result.setPlainText(("Report: "+str(self.physical_report)+"\n"+json.dumps(result,indent=2)) if result else self.log.toPlainText())
        if self.mode=="Benchmark":
            self.refresh_benchmark_history()
            self.app_result.setPlainText(("Report: "+str(self.app_report)+"\n"+self.app_report.read_text(encoding="utf-8")) if code==0 and self.app_report.is_file() else self.log.toPlainText())
        if self.mode=="Repository" and self.project:
            remote=read_json(self.remote_report,{}) or {}
            text=("Remote branch: "+remote.get("status","unknown")+" · "+str(remote.get("remote_commit",""))[:12]) if code==0 else "Remote check failed — see engine output"
            self.project["remote_status"]=text; self.remote_status.setText(text); self.save_projects()
        if self.mode=="Profile" and code==0 and self.project:
            evidence=read_json(self.profile_report,{}) or {}
            sha=evidence.get("revisions",{}).get("baseline",{}).get("commit")
            if evidence.get("benchmark_status")=="completed" and evidence.get("configured_tests_passed") is True and sha:
                self.project["profile_report"]=str(self.profile_report)
                self.baseline_input.setText(sha)
                self.use_profile.setChecked(True)
                self.use_saved_config.setChecked(True)
                self.save_projects()
        if self.mode=="Discovery" and code!=0 and self.project:
            self.project.update(config="",mutations="",auto_configuration={"ready":False,"blockers":["Automatic configuration failed; inspect engine output and rescan."]})
            self.save_projects()
        if self.mode=="Discovery" and self.active_plan and code==0:
            self.discovery=read_json(self.active_plan/"discovery.json",{}) or {}
            (self.active_plan.parent/"latest.json").write_text(json.dumps(self.discovery),encoding="utf-8")
            auto=self.discovery.get("auto_configuration",{})
            if self.project and auto:
                self.project["auto_configuration"]=auto
                self.project["config"]=auto.get("files",{}).get("experiment.json","") if auto.get("ready") else ""
                self.project["mutations"]=auto.get("files",{}).get("mutations.json","") if auto.get("ready") else ""
                self.baseline_input.setText(auto["baseline"])
                self.save_projects()
                self.log.appendPlainText("\n"+("Ready to optimize · local configuration selected" if auto.get("ready") else "Configuration blocked: "+"; ".join(auto.get("blockers",[]))))
            self.render_discovery()
            self.log.appendPlainText("\nReview proposals in: "+str(self.active_plan))
        stopped=self.mode=="Optimization" and self.folder and (self.folder/"stop.request").exists()
        if code!=0 and self.mode=="Optimization" and self.folder:
            failure=read_json(self.folder/"patches"/"baseline-failure.json",{}) or {}
            detail=failure.get("failure",{}).get("error")
            if detail:
                self.log.appendPlainText("\nBaseline failure: "+str(detail))
                with (self.folder/"engine.log").open("a",encoding="utf-8") as log: log.write("\nBaseline failure: "+str(detail))
        advance=self.queue_running and self.mode=="Optimization" and code==0 and not stopped
        if not advance: self.queue_running=False
        self.finish_dashboard_result(code,"Stopped" if stopped and code==0 else None)
        self.status.setText("● Stopped safely — review report" if stopped and code==0 else ("● Engine ready" if code==0 else f"● Run failed (exit {code}) — see log"))
        if self.mode=="Discovery" and code==0:
            self.status.setText("● Ready to optimize" if self.discovery.get("auto_configuration",{}).get("ready") else "● Configuration blocked — see Discovery")
        self.refresh_page_context()
        self.start.setEnabled(True)
        self.combo.setEnabled(True)
        self.mode=None
        self.last_gpu_sample=0
        self.refresh()
        if advance: QTimer.singleShot(0,self.start_next_job)

    def render_discovery(self):
        rows=[(r["rule"],r["path"]+":"+str(r["line"]),"Marked") for r in self.discovery.get("marked_sites",[])]
        rows += [(r["rule"],r["path"]+":"+str(r["line"]),"Automatic — review") for r in self.discovery.get("automatic_sites",[])]
        rows += [(r["kind"],r["path"]+":"+str(r["line"]),"Static hint") for r in self.discovery.get("static_suggestions",[])]
        rows += [("Blocker",b,"Resolve") for b in dict.fromkeys(self.discovery.get("blockers",[])+self.discovery.get("auto_configuration",{}).get("blockers",[]))]
        fill(self.opportunities,rows)
        fill(self.discovery_detail,rows)
        if self.active_plan: self.discovery_path.setText("Discovery plan: "+str(self.active_plan))

    def choose_candidate(self,row,column):
        rows=self.run_data.get("rows",[])
        if row<len(rows):
            self.selected_id=rows[-1-row]["id"]
            self.render_patch()

    def render_patch(self):
        rows=self.run_data.get("rows",[])
        item=next((r for r in rows if r["id"]==self.selected_id),None) or self.run_data.get("best")
        text=patch_text(self.folder,item) if self.folder else ""
        for editor in (self.patch,self.patch_detail):
            if text!=editor.toPlainText():
                editor.clear()
                cursor=editor.textCursor()
                for line in text.splitlines(True):
                    f=QTextCharFormat()
                    if line.startswith("+") and not line.startswith("+++"): f.setForeground(QColor(GREEN))
                    elif line.startswith("-") and not line.startswith("---"): f.setForeground(QColor("#ff7777"))
                    cursor.insertText(line,f)
                editor.moveCursor(QTextCursor.MoveOperation.Start)
        if item:
            self.intel.setText(f"Configuration: {item['rule']}\n\nDecision: {item['decision']}\n\nMeasured reduction: {fmt(item['reduction'],'%')}\n\nConfigured tests: {item['validated']}\n\nOnly confirmed candidates are reviewable. No automatic patch application.")
        else: self.intel.setText("No measured optimization evidence yet.")

    def refresh(self):
        cpu=psutil.cpu_percent()
        mem=psutil.virtual_memory()
        for name,text,value in (("CPU",f"{psutil.cpu_count()} logical cores · {cpu:.0f}%",cpu),
                               ("RAM",f"{mem.used/2**30:.1f} / {mem.total/2**30:.1f} GiB",mem.percent)):
            l,b=self.hw[name]; l.setText(text); b.setValue(int(value)); b.show()
        if not self.mode and time.monotonic()-self.last_gpu_sample>=10: self.sample_gpu()
        self.run_data=load_run(self.folder) if self.folder else {}
        rows=self.run_data.get("rows",[])
        best=self.run_data.get("best") or {}
        self.plot.data=self.run_data; self.plot.update()
        self.tree.rows=rows; self.tree.update()
        winners=sum(r["decision"]=="review_required" for r in rows)
        deferred=sum("deferred" in r["decision"] for r in rows)
        self.tree_status.setText(f"Improved {winners}  •  Rejected {len(rows)-winners-deferred}  •  Deferred {deferred}")
        self.metrics["Performance Gain"].setText(fmt(best.get("reduction"),"%"))
        self.metrics["Best Time"].setText(fmt(best.get("result")," ms"))
        budget=self.run_data.get("report",{}).get("budget",{})
        self.metrics["Experiments"].setText(str(budget.get("experiments_used",len(rows))) + ("" if budget else " candidates"))
        self.metrics["Validation"].setText("Tests passed" if best.get("validated") is True else ("Candidate tests passed" if rows and all(r["validated"] is True for r in rows) else "—"))
        self.metrics["Status"].setText("Reviewable" if winners else ("Running" if self.mode=="Optimization" else ("No approved candidate" if self.run_data.get("completed") else "Idle")))
        self.metrics["Performance Gain"].setStyleSheet("color:"+GREEN if winners else "")
        if getattr(self,"_last_rows",None)!=rows:
            history_rows=[(r["id"],r["rule"],r["path"],fmt(r["result"]),fmt(r["reduction"],"%"),
                           "Tests passed" if r["validated"] is True else ("Failed" if r["validated"] is False else "—"),r["decision"]) for r in reversed(rows)]
            fill(self.history,history_rows)
            fill(self.history_detail,history_rows)
            fill(self.validation_table,[(r["id"],str(r["validated"]),r["raw"].get("initial",{}).get("decision","—"),
                 r["raw"].get("confirmation",{}).get("decision","—"),r["raw"].get("finalist",{}).get("decision","—"),visual_parity(r),r["decision"]) for r in rows])
            self.patch_picker.blockSignals(True)
            self.patch_picker.clear()
            self.patch_picker.addItem("Best reviewable candidate",None)
            for r in rows:
                if r["decision"]=="review_required": self.patch_picker.addItem(r["id"],r["id"])
            i=self.patch_picker.findData(self.selected_id)
            self.patch_picker.setCurrentIndex(max(0,i))
            self.patch_picker.blockSignals(False)
            self._last_rows=rows
            selected=self.selected_result()
            if self.active_result and self.mode=="Optimization" and selected and selected["id"]==self.active_result["id"]:
                self.show_result()
        self.render_patch()
        self.refresh_page_state()

    def closeEvent(self,event):
        if self.mode or self.proc.state()!=QProcess.ProcessState.NotRunning:
            QMessageBox.warning(self,"Experiment running","Allow the engine to finish before closing. Abrupt termination may leave child processes.")
            event.ignore()
        else:
            if self.gpu_process.state()!=QProcess.ProcessState.NotRunning:
                self.gpu_process.kill()
                self.gpu_process.waitForFinished(1000)
            if self.inventory.state()!=QProcess.ProcessState.NotRunning:
                self.inventory.kill()
                self.inventory.waitForFinished(1000)
            event.accept()

def main():
    smoke = len(sys.argv) == 3 and sys.argv[1] == "--smoke-test"
    if smoke:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app=QApplication([sys.argv[0]] if smoke else sys.argv)
    app.setApplicationName("Catalyst Studio")
    app.setOrganizationName("Catalyst")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    if smoke:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            window=Studio(td)
            window.show()
            app.processEvents()
            assert window.grab().width() > 0
            for name in NAV_ITEMS:
                window.nav[name].click()
                app.processEvents()
                assert window.stack.currentWidget() is window.pages[name], name
            window.nav["Dashboard"].click()
            process=QProcess()
            configure_engine(process, ["--version"])
            process.start()
            if not process.waitForStarted(30000) or not process.waitForFinished(60000):
                process.kill()
                process.waitForFinished(5000)
                raise RuntimeError("Bundled engine failed to start or finish")
            version=bytes(process.readAllStandardOutput()).decode("utf-8").strip()
            if process.exitCode()!=0 or not version.startswith("0."):
                raise RuntimeError("Bundled engine version check failed: "+version)
            if FROZEN:
                configure_engine(process,["--doctor"],{})
                process.start()
                if not process.waitForStarted(30000) or not process.waitForFinished(60000): raise RuntimeError("Bundled runtime doctor failed")
                bundled_info=json.loads(bytes(process.readAllStandardOutput()).decode("utf-8"))
                assert bundled_info["git"]["status"]=="ok" and "mingit" in bundled_info["git"]["executable"].lower(),bundled_info
                assert bundled_info["python"]["status"]=="ok" and "python-runtime" in bundled_info["python"]["executable"].lower(),bundled_info
            target=os.environ.get("CATALYST_SMOKE_PYTHON")
            if target:
                # Exercise the exact saved-setting -> GUI -> frozen worker route.
                window.setting_fields["CATALYST_PYTHON"].setText(target)
                window.save_settings()
                assert window.settings.get("CATALYST_PYTHON")==target
                configure_engine(process,["--doctor"],window.settings)
                process.start()
                if not process.waitForStarted(30000) or not process.waitForFinished(60000):
                    process.kill(); process.waitForFinished(5000)
                    raise RuntimeError("Bundled toolchain check failed to finish")
                info=json.loads(bytes(process.readAllStandardOutput()).decode("utf-8"))
                assert info["python"]["status"]=="ok",info
                assert Path(info["python"]["executable"]).resolve()==Path(target).resolve(),info
            import zipfile
            archive=Path(td)/"smoke.zip"
            with zipfile.ZipFile(archive,"w") as z:
                z.writestr("fixture-main/app.py","print(42)\n")
            window.begin_project_import({"name":"ZIP fixture","source":str(archive),"config":"","mutations":""})
            deadline=time.monotonic()+90
            while (window.mode or not (window.project or {}).get("auto_configuration")) and time.monotonic()<deadline:
                app.processEvents()
                time.sleep(0.02)
            assert window.mode is None and window.project and window.project["source_kind"]=="zip",window.log.toPlainText()
            assert (Path(window.project["repo"])/"app.py").is_file()
            assert Path(window.project["import_receipt"]).is_file()
            assert not window.project["config"] and not window.project["mutations"]
            window.close()
            Path(sys.argv[2]).write_text(version,encoding="utf-8")
            return 0
    window=Studio()
    window.show()
    return app.exec()

if __name__=="__main__":
    raise SystemExit(main())
