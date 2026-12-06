import os
import shutil
import time

import pytest
from selenium import webdriver
from selenium.webdriver.chrome.service import Service

from Framework.Built_In_Automation.Sequential_Actions import common_functions
from Framework.Built_In_Automation.Shared_Resources import LocateElement


@pytest.fixture(scope="module")
def chrome():
    chromedriver = shutil.which("chromedriver")
    if not chromedriver:
        pytest.skip("A local ChromeDriver is required")
    options = webdriver.ChromeOptions()
    options.add_argument("--headless")
    if os.environ.get("CHROME_BIN"):
        options.binary_location = os.environ["CHROME_BIN"]
    with webdriver.Chrome(service=Service(chromedriver), options=options) as driver:
        driver.implicitly_wait(3)
        yield driver


@pytest.mark.parametrize(
    "setup,rows,timeout,expected,min_seconds",
    [
        ("", [("css", "element parameter", "#target")], 5, "passed", 0),
        ("", [("id", "unique parameter", "target")], 5, "passed", 0),
        ("setTimeout(() => target.remove(), 650)", [("id", "element parameter", "target")], 5, "passed", 0.6),
        ("setTimeout(() => target.hidden = true, 650)", [("id", "element parameter", "target")], 5, "passed", 0.6),
        ("target.hidden = false", [("id", "element parameter", "target")], 1, "zeuz_failed", 1),
        (
            "target.hidden = true",
            [("id", "element parameter", "target"), ("allow hidden", "optional parameter", "yes")],
            1, "zeuz_failed", 1,
        ),
    ],
    ids=["already-absent", "absent-unique-id", "removed-later", "hidden-later", "stays-visible", "allow-hidden"],
)
def test_selenium_wait_disable(chrome, monkeypatch, setup, rows, timeout, expected, min_seconds):
    settings = {"common_driver": chrome, "dependency": {"Browser": "Chrome"}}
    monkeypatch.setattr(common_functions.sr, "Test_Shared_Variables", settings.__contains__)
    monkeypatch.setattr(common_functions.sr, "Get_Shared_Variables", lambda name, **kwargs: settings.get(name))
    monkeypatch.setattr(common_functions.sr, "Set_Shared_Variables", lambda *args: "passed")
    monkeypatch.setattr(LocateElement, "generic_driver", None)
    monkeypatch.setattr(LocateElement, "driver_type", None)

    chrome.execute_script("document.body.replaceChildren()")
    if setup:
        chrome.execute_script("document.body.innerHTML = '<div id=target>Visible</div>';" + setup)
    data = [*rows, ("wait", "optional parameter", "5"), ("wait disable", "action", str(timeout))]
    start = time.monotonic()
    result = common_functions.Wait_For_Element(data)
    elapsed = time.monotonic() - start

    assert result == expected
    assert min_seconds <= elapsed < 2
    assert chrome.timeouts.implicit_wait == 3
