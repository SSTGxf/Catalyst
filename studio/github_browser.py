"""GitHub repository picker using external gh authentication. No tokens handled by Studio."""
import json
import shutil
from PySide6.QtCore import QProcess, QProcessEnvironment
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
    QLineEdit,QComboBox,QPlainTextEdit,QDialogButtonBox,QInputDialog)

class GitHubDialog(QDialog):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setWindowTitle("GitHub repositories")
        self.resize(720,520)
        self.gh=shutil.which("gh")
        self.rows=[]
        self.mode=None
        self.process=QProcess(self)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)
        self.process.readyReadStandardOutput.connect(self.output)
        self.process.readyReadStandardError.connect(self.errors)
        self.buffer=bytearray()
        layout=QVBoxLayout(self)
        hint=QLabel("Sign in using GitHub CLI in your browser. Studio does not store your token. Select a trusted repository and branch to clone; no project commands run until you review them.")
        hint.setWordWrap(True); layout.addWidget(hint)
        row=QHBoxLayout()
        self.login=QPushButton("Sign in to GitHub"); self.login.clicked.connect(self.sign_in); row.addWidget(self.login)
        self.refresh=QPushButton("List repositories"); self.refresh.clicked.connect(self.list_repos); row.addWidget(self.refresh)
        self.continue_button=QPushButton("Continue browser login"); self.continue_button.clicked.connect(lambda:self.process.write(b"\n")); row.addWidget(self.continue_button)
        layout.addLayout(row)
        self.filter=QLineEdit(); self.filter.setPlaceholderText("Search accessible repositories"); self.filter.textChanged.connect(self.render); layout.addWidget(self.filter)
        self.repos=QComboBox(); self.repos.currentIndexChanged.connect(self.choose); layout.addWidget(self.repos)
        branch_row=QHBoxLayout()
        self.branch=QLineEdit(); self.branch.setPlaceholderText("Default branch or another branch name"); branch_row.addWidget(self.branch,1)
        self.branch_list=QPushButton("List branches"); self.branch_list.clicked.connect(self.list_branches); branch_row.addWidget(self.branch_list)
        layout.addLayout(branch_row)
        self.log=QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumBlockCount(200); layout.addWidget(self.log,1)
        self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        self.ok=self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("Clone selected repository")
        self.buttons.accepted.connect(self.accept); self.buttons.rejected.connect(self.reject); layout.addWidget(self.buttons)
        self.state()
        if self.gh: self.list_repos()
        else: self.log.setPlainText("GitHub CLI (gh) is required. Install it from https://cli.github.com/ and reopen Catalyst.")
    def state(self):
        busy=self.mode is not None
        self.login.setEnabled(bool(self.gh) and not busy)
        self.refresh.setEnabled(bool(self.gh) and not busy)
        self.continue_button.setEnabled(self.mode=="login")
        self.ok.setEnabled(not busy and self.repos.currentData() is not None)
        self.branch_list.setEnabled(not busy and self.repos.currentData() is not None)
        self.repos.setEnabled(not busy); self.filter.setEnabled(not busy)
    def start(self,mode,args):
        if not self.gh or self.mode: return
        self.mode=mode; self.buffer.clear(); self.log.clear()
        env=QProcessEnvironment.systemEnvironment()
        env.insert("GH_HOST","github.com")
        # Use the user's existing gh credential store, not app-managed tokens.
        if mode!="login": env.insert("GH_PROMPT_DISABLED","1")
        else: env.remove("GH_PROMPT_DISABLED")
        self.process.setProcessEnvironment(env)
        self.state()
        self.process.start(self.gh,args)
    def sign_in(self):
        self.start("login",["auth","login","--hostname","github.com","--git-protocol","https","--web"])
    def list_repos(self):
        self.start("list",["api","--hostname","github.com","--paginate",
            "user/repos?per_page=100&affiliation=owner,collaborator,organization_member&sort=updated",
            "--jq",".[] | {full_name,default_branch,private}"])
    def list_branches(self):
        r=self.repos.currentData()
        if r: self.start("branches",["api","--hostname","github.com","--paginate","repos/"+r["full_name"]+"/branches?per_page=100","--jq",".[].name"])
    def output(self):
        data=bytes(self.process.readAllStandardOutput())
        if self.mode in ("list","branches"):
            if len(self.buffer)+len(data)>8*1024*1024: self.process.kill(); return
            self.buffer.extend(data)
        else: self.log.insertPlainText(data.decode("utf-8",errors="replace"))
    def errors(self):
        self.log.insertPlainText(bytes(self.process.readAllStandardError()).decode("utf-8",errors="replace"))
    def failed(self,error):
        if error==QProcess.ProcessError.FailedToStart:
            self.log.appendPlainText("GitHub CLI could not start.")
            self.mode=None; self.state()
    def finished(self,code,status):
        self.output(); self.errors()
        mode=self.mode; self.mode=None
        if mode=="list" and code==0:
            try:
                rows=[json.loads(line) for line in self.buffer.decode("utf-8").splitlines() if line.strip()]
                self.rows=[r for r in rows if isinstance(r,dict) and r.get("full_name") and r.get("default_branch")]
                self.render()
                self.log.appendPlainText(f"{len(self.rows)} accessible repositories.")
            except (ValueError,UnicodeError,TypeError):
                self.log.appendPlainText("Repository response could not be parsed.")
        elif mode=="branches" and code==0:
            branches=[line for line in self.buffer.decode("utf-8",errors="replace").splitlines() if line.strip()]
            if branches:
                branch,ok=QInputDialog.getItem(self,"Select branch","Repository branch",branches,0,False)
                if ok: self.branch.setText(branch)
            else: self.log.appendPlainText("No branches returned.")
        elif code!=0:
            self.log.appendPlainText("GitHub CLI failed. Sign in or inspect the error above.")
        self.state()
        if mode=="login" and code==0: self.list_repos()
    def render(self,*_):
        term=self.filter.text().strip().casefold()
        self.repos.clear()
        for r in self.rows:
            if term in r["full_name"].casefold():
                self.repos.addItem(r["full_name"]+(" (private)" if r.get("private") else ""),r)
        self.choose()
    def choose(self,*_):
        r=self.repos.currentData()
        self.branch.setText(r["default_branch"] if r else "")
        self.state()
    def selection(self):
        r=self.repos.currentData()
        return (r["full_name"],self.branch.text().strip() or r["default_branch"]) if r else ("","")
    def reject(self):
        self.mode=None
        if self.process.state()!=QProcess.ProcessState.NotRunning:
            self.process.kill(); self.process.waitForFinished(1000)
        super().reject()
