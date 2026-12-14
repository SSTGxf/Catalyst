"""Native GitHub repository picker. Network operations never run on the GUI thread."""
import os
import queue
import threading
import webbrowser
from pathlib import Path
import re
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QApplication,QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
    QLineEdit,QComboBox,QPlainTextEdit,QDialogButtonBox,QInputDialog)
from integration import github_native as gh

class GitHubDialog(QDialog):
    def __init__(self,parent=None,store=None):
        super().__init__(parent)
        self.setWindowTitle("GitHub account and repositories"); self.resize(720,540)
        self.rows=[]; self.mode=None; self.events=queue.Queue(); self.cancel=threading.Event()
        self.store=Path(store) if store else None
        self.client=gh.client_id()
        if self.store and (self.store/"oauth-client-id.txt").is_file():
            try:
                override=(self.store/"oauth-client-id.txt").read_text(encoding="utf-8").strip()
                if re.fullmatch(r"[A-Za-z0-9_]{10,128}",override): self.client=override
            except OSError: pass
        layout=QVBoxLayout(self)
        self.account=QLabel(""); layout.addWidget(self.account)
        hint=QLabel("Connect directly to GitHub. Credentials stay in Windows Credential Manager. Choose a trusted repository and branch to clone; builds require review.")
        hint.setWordWrap(True); layout.addWidget(hint)
        row=QHBoxLayout()
        self.login=QPushButton("Sign in through browser"); self.login.clicked.connect(self.sign_in); row.addWidget(self.login)
        self.pat=QPushButton("Connect with access token"); self.pat.clicked.connect(self.token_login); row.addWidget(self.pat)
        self.logout_button=QPushButton("Sign out locally"); self.logout_button.clicked.connect(self.sign_out); row.addWidget(self.logout_button)
        layout.addLayout(row)
        self.configure_client=QPushButton("Maintainer OAuth setup"); self.configure_client.clicked.connect(self.set_client); layout.addWidget(self.configure_client)
        self.configure_client.setVisible(not bool(self.client))
        self.device_label=QLabel(""); self.device_label.setWordWrap(True); layout.addWidget(self.device_label)
        self.refresh=QPushButton("Refresh repositories"); self.refresh.clicked.connect(self.list_repos); layout.addWidget(self.refresh)
        self.filter=QLineEdit(); self.filter.setPlaceholderText("Search accessible repositories"); self.filter.textChanged.connect(self.render); layout.addWidget(self.filter)
        self.repos=QComboBox(); self.repos.currentIndexChanged.connect(self.choose); layout.addWidget(self.repos)
        row=QHBoxLayout()
        self.branch=QLineEdit(); self.branch.setPlaceholderText("Branch"); row.addWidget(self.branch,1)
        self.branch_list=QPushButton("List branches"); self.branch_list.clicked.connect(self.list_branches); row.addWidget(self.branch_list); layout.addLayout(row)
        self.log=QPlainTextEdit(); self.log.setReadOnly(True); layout.addWidget(self.log,1)
        self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        self.ok=self.buttons.button(QDialogButtonBox.StandardButton.Ok); self.ok.setText("Clone selected repository")
        self.buttons.accepted.connect(self.accept); self.buttons.rejected.connect(self.reject); layout.addWidget(self.buttons)
        self.timer=QTimer(self); self.timer.timeout.connect(self.drain); self.timer.start(100)
        self.state()
        if gh.account_name(): self.list_repos()
        elif not self.client: self.log.setPlainText("Catalyst OAuth client ID is not configured in this build. Browser sign-in requires registering the official OAuth app and enabling device flow. You can connect using a repository-scoped personal access token meanwhile; no GitHub CLI is needed.")
    def state(self):
        busy=self.mode is not None; signed=bool(gh.account_name()); windows=os.name=="nt"
        self.account.setText("Signed in as "+gh.account_name() if signed else "Not signed in")
        self.login.setEnabled(windows and not busy and bool(self.client))
        self.configure_client.setEnabled(windows and not busy and self.store is not None)
        self.pat.setEnabled(windows and not busy)
        self.logout_button.setEnabled(windows and signed and not busy)
        self.refresh.setEnabled(signed and not busy)
        selected=self.repos.currentData() is not None
        self.ok.setEnabled(signed and not busy and selected)
        self.branch_list.setEnabled(signed and not busy and selected)
        self.repos.setEnabled(not busy); self.filter.setEnabled(not busy)
    def start(self,mode,fn):
        if self.mode: return
        self.mode=mode; self.cancel.clear(); self.log.clear(); self.state()
        def work():
            try: self.events.put(("done",fn()))
            except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc: self.events.put(("error",str(exc)))
        threading.Thread(target=work,daemon=True).start()
    def set_client(self):
        value,ok=QInputDialog.getText(self,"Catalyst OAuth app","Public OAuth client ID (not the client secret). Enable device flow in the GitHub app settings.",text=self.client)
        if not ok: return
        value=value.strip()
        if not re.fullmatch(r"[A-Za-z0-9_]{10,128}",value): self.log.setPlainText("Invalid public client ID."); return
        try:
            (self.store/"oauth-client-id.txt").write_text(value,encoding="utf-8")
            self.client=value; self.configure_client.hide(); self.log.setPlainText("OAuth client ID configured. Select Sign in through browser."); self.state()
        except OSError as exc: self.log.setPlainText(str(exc))
    def sign_in(self):
        def flow():
            device=gh.start_device(self.client)
            self.events.put(("code",device["user_code"]))
            access=gh.poll_device(self.client,device,self.cancel)
            if self.cancel.is_set(): raise ValueError("Cancelled")
            return gh.validate_and_save(access)
        self.start("login",flow)
    def token_login(self):
        access,ok=QInputDialog.getText(self,"Connect GitHub","Paste your own GitHub access token (repository-scoped where possible). It will be saved in Windows Credential Manager.",QLineEdit.EchoMode.Password)
        if ok and access.strip(): self.start("login",lambda:gh.validate_and_save(access.strip()))
    def sign_out(self):
        try:
            gh.logout(); self.rows=[]; self.render(); self.device_label.clear()
            self.log.setPlainText("Signed out locally. Revoke the authorization on GitHub if desired.")
        except (OSError,RuntimeError) as exc: self.log.setPlainText(str(exc))
        self.state()
    def list_repos(self):
        self.start("list",lambda:gh.pages("/user/repos?per_page=100&affiliation=owner,collaborator,organization_member&sort=updated"))
    def list_branches(self):
        r=self.repos.currentData()
        if r: self.start("branches",lambda:gh.pages("/repos/"+r["full_name"]+"/branches?per_page=100"))
    def drain(self):
        while True:
            try: event,value=self.events.get_nowait()
            except queue.Empty: break
            if event=="code":
                self.device_label.setText("Enter this code on GitHub: "+str(value))
                QApplication.clipboard().setText(str(value))
                webbrowser.open("https://github.com/login/device")
                continue
            mode=self.mode; self.mode=None; self.state()
            if event=="error": self.log.setPlainText(value); continue
            if mode=="login":
                self.device_label.clear(); self.list_repos()
            elif mode=="list":
                self.rows=[r for r in value if isinstance(r,dict) and r.get("full_name") and r.get("default_branch")]
                self.render(); self.log.setPlainText(str(len(self.rows))+" accessible repositories.")
            elif mode=="branches":
                branches=[r["name"] for r in value if isinstance(r,dict) and r.get("name")]
                if branches:
                    branch,ok=QInputDialog.getItem(self,"Choose branch","Branch",branches,0,False)
                    if ok: self.branch.setText(branch)
                else: self.log.setPlainText("No branches returned.")
    def render(self,*_):
        term=self.filter.text().strip().casefold(); self.repos.clear()
        for r in self.rows:
            if term in r["full_name"].casefold(): self.repos.addItem(r["full_name"]+(" (private)" if r.get("private") else ""),r)
        self.choose()
    def choose(self,*_):
        r=self.repos.currentData(); self.branch.setText(r["default_branch"] if r else ""); self.state()
    def selection(self):
        r=self.repos.currentData()
        return (r["full_name"],self.branch.text().strip() or r["default_branch"]) if r else ("","")
    def reject(self):
        self.cancel.set(); self.timer.stop(); super().reject()
