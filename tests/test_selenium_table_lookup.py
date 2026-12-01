import os
import shutil
from unittest.mock import Mock

import pytest
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.remote.command import Command

from Framework.Built_In_Automation.Shared_Resources import LocateElement


def test_locator_reuses_visibility_from_successful_poll(monkeypatch):
    hidden, visible = Mock(), Mock()
    hidden.is_displayed.return_value = False
    visible.is_displayed.return_value = True
    driver = Mock()
    driver.find_elements.side_effect = [[hidden], [hidden, visible]]
    monkeypatch.setattr(LocateElement, "generic_driver", driver)
    monkeypatch.setattr(LocateElement, "driver_type", "selenium")
    monkeypatch.setattr(LocateElement.CommonUtil, "ExecLog", Mock())

    assert LocateElement._get_xpath_or_css_element(".item", "css", [], element_wait=2) is visible
    assert hidden.is_displayed.call_count == 2
    visible.is_displayed.assert_called_once_with()


def test_appium_autoscroll_filters_new_matches(monkeypatch):
    driver, hidden, visible = Mock(), Mock(), Mock()
    driver.find_elements.return_value = []
    hidden.is_displayed.return_value = False
    visible.is_displayed.return_value = True
    monkeypatch.setattr(LocateElement, "generic_driver", driver)
    monkeypatch.setattr(LocateElement, "driver_type", "appium")
    monkeypatch.setattr(LocateElement, "auto_scroll_appium", lambda *_: [hidden, visible])
    monkeypatch.setattr(LocateElement.CommonUtil, "ExecLog", Mock())
    assert LocateElement._get_xpath_or_css_element("//item", "xpath", [], element_wait=0) is visible


def test_table_extraction_in_chrome(monkeypatch):
    chromedriver = shutil.which("chromedriver")
    if not chromedriver:
        pytest.skip("A local ChromeDriver is required")
    options = webdriver.ChromeOptions()
    options.add_argument("--headless")
    if os.environ.get("CHROME_BIN"):
        options.binary_location = os.environ["CHROME_BIN"]

    saved, logs = {}, []

    def save(name, value):
        saved[name] = value
        return "passed"

    monkeypatch.setattr(LocateElement.sr, "Test_Shared_Variables", lambda name: name == "dependency")
    settings = {"dependency": {"Browser": "Chrome"}, "element_wait": 0}
    monkeypatch.setattr(LocateElement.sr, "Get_Shared_Variables", settings.get)
    monkeypatch.setattr(LocateElement.sr, "Set_Shared_Variables", save)
    monkeypatch.setattr(LocateElement.CommonUtil, "ExecLog", lambda _, msg, level: logs.append(msg))
    monkeypatch.setattr(LocateElement, "generic_driver", None)
    monkeypatch.setattr(LocateElement, "driver_type", None)
    from Framework.Built_In_Automation.Web.Selenium import BuiltInFunctions as actions

    with webdriver.Chrome(service=Service(chromedriver), options=options) as driver:
        monkeypatch.setattr(actions, "selenium_driver", driver)
        driver.execute_script("""
            document.body.innerHTML = '<table><tbody id="report" title="a>b"><tr><th>header</th></tr>'
                + '<tr><td>\u0085value\u0085</td><td hidden>&#xfeff;hidden</td></tr>'
                + '<tr><td>outer<table><tr><td>inner</td></tr></table></td></tr></tbody></table>';
        """)
        data = [("css", "element parameter", "#report"), ("extract table data", "action", "values")]
        execute = Mock(wraps=driver.execute)
        monkeypatch.setattr(driver, "execute", execute)
        assert actions.Extract_Table_Data(data) == "passed"
        assert all(call.args[0] != Command.GET_ELEMENT_PROPERTY for call in execute.call_args_list)
        assert saved["values"] == [[], ["value", "\ufeffhidden"], ["outerinner", "inner"], ["inner"]]
        table = saved["zeuz_element"]
        assert table.get_attribute("outerHTML").split("<tr>")[0] in logs
        assert actions.Extract_Table_Data(data + [
            ("row", "optional parameter", "1"), ("column", "optional parameter", "1:")
        ]) == "passed"
        assert saved["values"] == [["\ufeffhidden"]]

        driver.implicitly_wait(2)
        driver.execute_script("""
            const table = document.getElementById('report');
            table.replaceChildren();
            setTimeout(() => {
                const row = table.insertRow();
                setTimeout(() => row.insertCell().textContent = 'late', 250);
            }, 250);
        """)
        assert actions.Extract_Table_Data(data + [("allow hidden", "optional parameter", "yes")]) == "passed"
        assert saved["values"] == [["late"]]
