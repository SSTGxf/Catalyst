"""Offscreen Qt construction, project persistence and empty-dashboard rendering."""
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QProcess
from studio.app import Studio, STYLE, NAV_ITEMS
app=QApplication([])
app.setStyleSheet(STYLE)
with tempfile.TemporaryDirectory() as td:
    w=Studio(td)
    w.show()
    app.processEvents()
    assert w.metrics["Best Time"].text()=="—"
    assert "Pinyon" not in NAV_ITEMS
    assert "Tutorial" in NAV_ITEMS
    assert w.account_button.isEnabled()
    assert len(w.summary_cards)==4
    assert len(w.tutorial_checks)==6
    import json
    native=Path(td)/"Catalyst-Pinyon-old"/"report.json"
    native.parent.mkdir()
    native.write_text(json.dumps({"mode":"pinyon_native","status":"baseline_only","version":"0.9.5","backend":"vulkan","baseline":[{"present_hz":49.0,"median_frame_us":20000,"p95_frame_us":30000,"p99_frame_us":40000}],"baseline_build":{"cpu_baseline":"fma"}}),encoding="utf-8")
    w.reload_results()
    assert w.results_table.rowCount()==1
    assert w.selected_result()["mode"]=="Legacy native"
    assert w.result_metrics.item(0,0).text()=="Presentation rate"
    assert w.result_metrics.item(0,2).text()=="—"
    w.projects=[{"id":"test","name":"Fixture","repo":td,"config":"","mutations":""}]
    w.save_projects()
    w.refresh_projects(0)
    assert w.project["name"]=="Fixture"
    assert w.atlas_button.isEnabled()
    assert w.cortex_button.isEnabled()
    assert w.forge_button.isEnabled()
    assert w.autonomous_button.isEnabled()
    assert w.physical_start.isEnabled()==(os.name=="nt")
    assert w.grab().width()>0
    for name in NAV_ITEMS:
        w.nav[name].click()
        app.processEvents()
        assert w.stack.currentWidget() is w.pages[name], name
    w.nav['Dashboard'].click()
    from studio.app import NAV_GROUPS
    assert sorted(n for _, names in NAV_GROUPS for n in names)==sorted(NAV_ITEMS)
    assert not w.dashboard_details.isVisible()
    w.details_toggle.click()
    app.processEvents()
    assert w.dashboard_details.isVisible()
    w.details_toggle.click()
    app.processEvents()
    assert not w.dashboard_details.isVisible()
    w.resize(960,600)
    for name,button in w.dashboard_actions.items():
        w.navigate("Dashboard")
        button.click()
        app.processEvents()
        assert w.stack.currentWidget() is w.pages[name], name
        assert sum(b.isChecked() for b in w.nav.values())==1
    w.navigate("Dashboard")
    assert not w.windowIcon().isNull()
    assert w.strategy.count()==4
    assert w.autopilot_mode.findText("Evolution")>=0
    from studio.workbench import parse_commands,render_commands
    commands=[["C:/path with spaces/app.exe","--test"],["{python}","script.py"]]
    assert parse_commands(render_commands(commands))==commands
    assert not w.stop_button.isEnabled()
    assert not w.resume_button.isEnabled()
    # Force a hardware process in flight and verify automatic launch.
    import time
    for probe in (w.inventory,w.gpu_process):
        if probe.state()!=QProcess.ProcessState.NotRunning:
            probe.waitForFinished(25000)
    w.gpu_process.start(sys.executable,["-c","import time; time.sleep(0.5); print('{}')"])
    assert w.gpu_process.waitForStarted(5000)
    w.launch("Smoke",["--version"])
    assert w.pending_launch
    deadline=time.monotonic()+15
    while w.mode and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(0.02)
    assert w.mode is None and not w.pending_launch
    assert "Engine ready" in w.status.text(), w.log.toPlainText()
    source=Path(td)/"standalone.py"
    source.write_text("print(42)\n",encoding="utf-8")
    w.begin_project_import({"name":"File fixture","source":str(source),"config":"","mutations":""})
    deadline=time.monotonic()+60
    while (w.mode or not (w.project or {}).get("auto_configuration")) and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(0.02)
    assert w.mode is None and w.project["source_kind"]=="file",w.log.toPlainText()
    assert (Path(w.project["repo"])/source.name).read_text()=="print(42)\n"
    assert not w.project["config"]
    assert any(r["mode"]=="Import" and r["state"]=="Completed" for r in w.result_entries)
    assert not w.project["auto_configuration"]["ready"]
    assert not w.optimizer_button.isEnabled()
    w.close()
