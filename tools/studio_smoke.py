"""Offscreen Qt construction, project persistence and empty-dashboard rendering."""
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication
from studio.app import Studio, STYLE, NAV_ITEMS
app=QApplication([])
app.setStyleSheet(STYLE)
with tempfile.TemporaryDirectory() as td:
    w=Studio(td)
    w.show()
    app.processEvents()
    assert w.metrics["Best Time"].text()=="—"
    w.projects=[{"id":"test","name":"Fixture","repo":td,"config":"","mutations":""}]
    w.save_projects()
    w.refresh_projects(0)
    assert w.project["name"]=="Fixture"
    assert w.grab().width()>0
    for name in NAV_ITEMS:
        w.nav[name].click()
        app.processEvents()
        assert w.stack.currentWidget() is w.pages[name], name
    w.nav['Dashboard'].click()
    assert not w.windowIcon().isNull()
    assert w.strategy.count()==4
    assert not w.stop_button.isEnabled()
    assert not w.resume_button.isEnabled()
    w.close()
