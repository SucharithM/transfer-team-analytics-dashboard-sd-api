import os
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from playwright.sync_api import sync_playwright

from workflow_dashboard import desktop
from workflow_dashboard.config import DashboardConfig

from .test_desktop_recovery import WORKFLOW, Root, Variable, Widget


class _LazyReportCache:
    """Render immutable scenario HTML reports at most once per worker session."""

    def __init__(self, root: Path, builder):
        self._root = root
        self._builder = builder
        self._paths: dict[str, Path] = {}

    def __getitem__(self, scenario: str) -> Path:
        path = self._paths.get(scenario)
        if path is None:
            path = self._builder(self._root / f"{scenario}.html", scenario)
            self._paths[scenario] = path
        return path


@pytest.fixture(scope="session")
def cached_report_paths(tmp_path_factory):
    from .test_dashboard_pdf import _report

    root = tmp_path_factory.mktemp("cached_reports")
    return _LazyReportCache(root, _report)


@pytest.fixture(scope="session")
def cached_trend_report_path(tmp_path_factory):
    from .test_trend_years import _report as trend_report

    root = tmp_path_factory.mktemp("cached_trend_report")
    return trend_report(root / "trend_years.html")


@pytest.fixture(scope="session")
def cached_staff_report_path(tmp_path_factory):
    from .test_submission_activity import _render_report as render_staff_report

    root = tmp_path_factory.mktemp("cached_staff_report")
    _, path = render_staff_report(root)
    return path


@pytest.fixture(scope="session")
def browser():
    channel = os.environ.get("DASHBOARD_PDF_BROWSER")
    if not channel:
        pytest.skip(
            "Set DASHBOARD_PDF_BROWSER=chrome or msedge to run real browser checks"
        )
    with sync_playwright() as playwright:
        launch_options = {
            "channel": channel,
            "chromium_sandbox": True,
            "ignore_default_args": ["--hide-scrollbars"],
        }
        if channel == "msedge":
            launch_options["args"] = ["--enable-automation"]
        instance = playwright.chromium.launch(**launch_options)
        try:
            yield instance
        finally:
            instance.close()


@pytest.fixture
def page(browser):
    with browser.new_context(
        viewport={"width": 1440, "height": 1000}, offline=True
    ) as context:
        value = context.new_page()
        errors = []
        value.on("pageerror", lambda error: errors.append(str(error)))
        value.add_init_script(
            "window.printCalls = 0; window.print = () => { window.printCalls++; };"
        )
        yield value
        assert not errors


@pytest.fixture
def harness(monkeypatch, tmp_path):
    selections, dialogs, workers, launches, widgets = [], [], [], [], []
    def choose(**kwargs):
        dialogs.append(kwargs)
        return selections.pop(0)
    def make(*args, **kwargs):
        widget = Widget(*args, **kwargs)
        widgets.append(widget)
        return widget
    fake_tk = SimpleNamespace(
        Tk=Root, StringVar=Variable, Text=make, TclError=RuntimeError,
        Toplevel=lambda parent: Root(),
        ttk=SimpleNamespace(Frame=make, Label=make, Progressbar=make, Button=make, Combobox=make, Scrollbar=make),
        filedialog=SimpleNamespace(askdirectory=choose),
        messagebox=SimpleNamespace(showerror=lambda *args, **kwargs: pytest.fail("invalid settings")),
    )
    monkeypatch.setitem(sys.modules, "tkinter", fake_tk)
    class Thread:
        def __init__(self, target, args=(), daemon=None):
            self.target, self.args = target, args
        def start(self):
            (launches if self.target.__name__ == "perform" else workers).append(self)
        def run(self):
            self.target(*self.args)
    monkeypatch.setattr(desktop, "threading", SimpleNamespace(
        Thread=Thread, Event=threading.Event, Lock=threading.Lock,
    ))
    app_data = tmp_path / "app"
    monkeypatch.setattr(desktop, "application_directory", lambda: app_data)
    config = DashboardConfig(
        workflow_filter=WORKFLOW, output_dir=app_data / "outputs",
        history_db_path=app_data / "history" / "workflow_history.sqlite",
    )
    root = Root()
    app = desktop.DesktopApp(root, config)
    chosen = tmp_path / "Exports with spaces — 学生"
    chosen.mkdir()
    dated = chosen / "2026-10-01_Thursday"
    result = {"records": 4314, "outputs": {
        "html": str(dated / "dashboard.html"), "excel": str(dated / "dashboard.xlsx"),
        "csv": str(dated / "records.csv"), "history_db": str(config.history_db_path),
    }}
    def success(*args, **kwargs):
        kwargs["progress"]("fetching")
        kwargs["progress"]("generating")
        dated.mkdir(exist_ok=True)
        Path(result["outputs"]["html"]).write_text("<html>Test</html>", encoding="utf-8")
        return result
    monkeypatch.setattr(desktop, "fetch_and_generate", success)
    return SimpleNamespace(
        app=app, root=root, config=config, chosen=chosen, result=result,
        selections=selections, dialogs=dialogs, workers=workers, launches=launches,
        widgets=widgets, app_data=app_data, fake_tk=fake_tk,
    )
